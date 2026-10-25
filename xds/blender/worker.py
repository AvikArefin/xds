"""The scene renderer: runs inside Blender (`blender -b --factory-startup --python worker.py`).

It reads one JSON command per line on stdin and answers on stdout with lines that start with
`@@xds ` (Blender prints its own noise there too). A command is

    {"id": 7, "spec": {...}, "quality": {"engine": "eevee" | "cycles", "scale": 0.5,
     "samples": 128, "denoise": true}, "out": "/abs/path/without/extension"}

and the answer `{"id": 7, "ok": true, "meta": {...}}` after `<out>.png` is written (or
`{"id": 7, "ok": false, "error": "..."}`). While Cycles samples, `{"id": 7, "progress": 0.4}`
lines report how far it is.

The spec (xds/scene.py builds it) is the slide as Blender needs it: canvas size, backdrop,
lighting, camera and the render nodes with absolute file paths. Everything in it is in xds
space (Y up, +Z toward the default camera, the glTF convention); this module converts to
Blender's Z-up space when it writes a transform. The worker keeps imported models between
commands, so dragging in the editor re-renders without re-importing.

The meta reports where each render node landed on the canvas (bounds and convex hull, px),
the camera it used, and the subject's floor line, so the editor can pick and outline objects
without a 3D engine of its own.
"""

from __future__ import annotations

import json
import math
import os
import re
import sys
import time
import traceback

import bmesh
import bpy
import numpy as np
from mathutils import Euler, Matrix, Vector

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from xds.blender import framing, looks  # noqa: E402

PREFIX = "@@xds "
SWEEP_BACK = 2.5  # the sweep's cove starts this many subject reaches behind the subject…
SWEEP_CURVE = 3.0  # …and curves up with this radius
WALL_LEVEL = 0.9  # the background light: the wall behind the subject at about 90 % of its color
FLOOR_LEVEL = 0.75  # the floor light: the floor at about 75 % of its color, darker than the wall
NS = "xds§"  # every object the worker names starts with this, so glTF names never collide

# xds space (Y up) → Blender space (Z up): (x, y, z) → (x, −z, y)
C = Matrix(((1, 0, 0, 0), (0, 0, -1, 0), (0, 1, 0, 0), (0, 0, 0, 1)))
C_INV = C.inverted()


def say(msg: dict) -> None:
    sys.stdout.write(PREFIX + json.dumps(msg) + "\n")
    sys.stdout.flush()


def to_blender(p) -> Vector:
    return Vector((p[0], -p[2], p[1]))


def to_xds(v) -> tuple[float, float, float]:
    return (v[0], v[2], -v[1])


def xds_matrix(position=(0, 0, 0), rotation=(0, 0, 0), scale=(1, 1, 1)) -> Matrix:
    """T · R · S in xds space, with three.js Euler XYZ degrees (R = Rx · Ry · Rz, which is
    Blender's 'ZYX' order)."""
    r = Euler([math.radians(a) for a in rotation], "ZYX").to_matrix().to_4x4()
    s = Matrix.Diagonal((*[v if v != 0 else 1e-6 for v in scale], 1.0))
    return Matrix.Translation(Vector(position)) @ r @ s


def to_blender_matrix(m: Matrix) -> Matrix:
    return C @ m @ C_INV


# --- scene setup -----------------------------------------------------------------------------

class Studio:
    """The one scene the worker renders, with its camera, world, lights and backdrop."""

    def __init__(self) -> None:
        for o in list(bpy.data.objects):
            bpy.data.objects.remove(o)
        self.scene = bpy.context.scene
        self.scene.name = NS + "scene"
        self.col = self.scene.collection
        cam = bpy.data.cameras.new(NS + "camera")
        self.camera = bpy.data.objects.new(NS + "camera", cam)
        self.col.objects.link(self.camera)
        self.scene.camera = self.camera
        self.world = bpy.data.worlds.new(NS + "world")
        self.scene.world = self.world
        self.lights: list[bpy.types.Object] = []
        self.backdrop: list[bpy.types.Object] = []
        self.nodes: dict[str, Node] = {}
        self.screen_images: dict[str, bpy.types.Image] = {}
        self.gpu = self._setup_devices()
        vs = self.scene.view_settings
        vs.view_transform = "Khronos PBR Neutral"
        vs.look = "None"
        vs.gamma = 1.0
        self.scene.display_settings.display_device = "sRGB"
        r = self.scene.render
        r.image_settings.file_format = "PNG"
        r.image_settings.color_mode = "RGBA"
        r.image_settings.color_depth = "8"
        r.resolution_percentage = 100
        r.use_persistent_data = True
        self.progress_id: int | None = None
        bpy.app.handlers.render_stats.append(self._stats)

    def _setup_devices(self) -> bool:
        try:
            prefs = bpy.context.preferences.addons["cycles"].preferences
        except KeyError:
            return False
        for kind in ("METAL", "OPTIX", "CUDA", "HIP", "ONEAPI"):
            try:
                prefs.compute_device_type = kind
            except TypeError:
                continue
            prefs.get_devices()
            gpus = [d for d in prefs.devices if d.type == kind]
            if gpus:
                for d in prefs.devices:
                    d.use = d.type == kind
                return True
        return False

    def _stats(self, *args) -> None:
        if self.progress_id is None or not args or not isinstance(args[0], str):
            return
        m = re.search(r"Sample (\d+)/(\d+)", args[0])
        if m and int(m.group(2)):
            say({"id": self.progress_id, "progress": round(int(m.group(1)) / int(m.group(2)), 3)})


# --- render nodes ----------------------------------------------------------------------------

class Node:
    """One render node: a `place` wrapper (identity unless placed) holding a `pose` empty that
    holds the model's imported objects (or one primitive mesh)."""

    def __init__(self, studio: Studio, spec: dict) -> None:
        self.id = spec["node"]
        self.key = self.identity(spec)
        self.place = bpy.data.objects.new(f"{NS}place:{self.id}", None)
        self.pose = bpy.data.objects.new(f"{NS}pose:{self.id}", None)
        studio.col.objects.link(self.place)
        studio.col.objects.link(self.pose)
        self.pose.parent = self.place
        self.parts: dict[str, bpy.types.Object] = {}  # glTF node name → object
        self.rest: dict[str, Matrix] = {}
        self.materials: dict[str, list] = {}  # mesh name → original material slots
        if spec["kind"] == "model":
            self._import(studio, spec["path"])
        else:
            self._primitive(studio, spec)

    @staticmethod
    def identity(spec: dict) -> str:
        """What the imported objects depend on; a change rebuilds the node."""
        if spec["kind"] == "model":
            return f"model:{spec['path']}:{spec.get('mtime')}"
        return f"{spec['kind']}:{json.dumps(spec.get('params') or {}, sort_keys=True)}"

    def _import(self, studio: Studio, path: str) -> None:
        before = set(bpy.data.objects)
        bpy.ops.import_scene.gltf(filepath=path)
        new = [o for o in bpy.data.objects if o not in before]
        # The studio rig is the only light: drop the file's lights and cameras.
        for o in [o for o in new if o.type in ("LIGHT", "CAMERA")]:
            new.remove(o)
            bpy.data.objects.remove(o)
        for o in new:
            name = o.name
            self.parts[name] = o
            o.name = f"{NS}{self.id}/{name}"
            self.rest[name] = o.matrix_basis.copy()
            if o.parent is None:
                o.parent = self.pose
            for c in list(o.users_collection):
                c.objects.unlink(o)
            studio.col.objects.link(o)
            if o.type == "MESH":
                self.materials[name] = [s.material for s in o.material_slots]

    def _primitive(self, studio: Studio, spec: dict) -> None:
        p = spec.get("params") or {}

        def n(k: str, d: float) -> float:
            v = p.get(k)
            return v if isinstance(v, (int, float)) and v > 0 else d

        bm = bmesh.new()
        kind = spec["kind"]
        if kind == "box":
            bmesh.ops.create_cube(bm, size=1.0)
            bmesh.ops.scale(bm, vec=(n("width", 1), n("depth", 1), n("height", 1)), verts=bm.verts)
        elif kind == "sphere":
            bmesh.ops.create_uvsphere(bm, u_segments=64, v_segments=32, radius=n("radius", 0.5))
        elif kind == "cylinder":
            r = n("radius", 0.5)
            bmesh.ops.create_cone(bm, cap_ends=True, segments=int(n("radialSegments", 96)),
                                  radius1=n("radiusBottom", r), radius2=n("radiusTop", r), depth=n("height", 1))
        elif kind == "torus":
            _torus(bm, n("radius", 0.4), n("tube", 0.1))
        else:  # plane: upright, facing the default camera (+Z in xds, −Y in Blender)
            bmesh.ops.create_grid(bm, x_segments=1, y_segments=1, size=0.5)
            bmesh.ops.scale(bm, vec=(n("width", 1), n("height", 1), 1), verts=bm.verts)
            bmesh.ops.rotate(bm, cent=(0, 0, 0), matrix=Matrix.Rotation(math.radians(90), 3, "X"), verts=bm.verts)
        # Same convention as models: origin at the bottom center, so y = 0 stands on the floor.
        zmin = min(v.co.z for v in bm.verts)
        bmesh.ops.translate(bm, vec=(0, 0, -zmin), verts=bm.verts)
        for f in bm.faces:
            f.smooth = kind in ("sphere", "cylinder", "torus")
        mesh = bpy.data.meshes.new(f"{NS}{self.id}")
        bm.to_mesh(mesh)
        bm.free()
        obj = bpy.data.objects.new(f"{NS}{self.id}/{spec['object']}", mesh)
        obj.parent = self.pose
        studio.col.objects.link(obj)
        mat = spec.get("material") or {}
        m = bpy.data.materials.new(f"{NS}{self.id}")
        m.use_nodes = True
        bsdf = m.node_tree.nodes["Principled BSDF"]
        bsdf.inputs["Base Color"].default_value = (*looks.hex_to_linear(mat.get("color", "#c8c8c8")), 1)
        bsdf.inputs["Metallic"].default_value = mat.get("metalness", 0.0)
        bsdf.inputs["Roughness"].default_value = mat.get("roughness", 0.5)
        mesh.materials.append(m)
        self.parts[spec["object"]] = obj
        self.rest[spec["object"]] = obj.matrix_basis.copy()

    # -- per-render state --------------------------------------------------------------------
    def objects(self) -> list[bpy.types.Object]:
        return list(self.parts.values())

    def apply(self, studio: Studio, spec: dict) -> None:
        """Pose, animation frame, parts and screens, from the rest state every time."""
        self.pose.matrix_basis = to_blender_matrix(xds_matrix(**_pose(spec.get("pose"))))
        self.place.matrix_basis = Matrix.Identity(4)
        for name, o in self.parts.items():
            o.matrix_basis = self.rest[name].copy()
            o.hide_render = False
            o.hide_viewport = False
        self._animate(spec.get("animation"))
        for name, part in (spec.get("parts") or {}).items():
            o = self.parts.get(name)
            if o is None:
                continue
            if part.get("rotate") or part.get("move"):
                local = C_INV @ o.matrix_basis @ C  # the part's local transform in xds space
                loc, rot, sca = local.decompose()
                e = rot.to_euler("ZYX")  # three.js XYZ
                if part.get("rotate"):
                    e = Euler([e[i] + math.radians(part["rotate"][i]) for i in range(3)], "ZYX")
                if part.get("move"):
                    loc = loc + Vector(part["move"])
                o.matrix_basis = to_blender_matrix(
                    Matrix.Translation(loc) @ e.to_matrix().to_4x4() @ Matrix.Diagonal((*sca, 1.0)))
            if part.get("hidden"):
                for c in [o, *o.children_recursive]:
                    c.hide_render = True
                    c.hide_viewport = True
        self._screens(studio, spec.get("screens") or {}, spec.get("brightness", 0.0))

    def _animate(self, anim: dict | None) -> None:
        """Freeze a glTF clip at `time`: evaluate it, keep the result, drop the action (so parts
        apply on top and the render doesn't re-evaluate it)."""
        if not anim:
            return
        clip, t = anim["clip"], float(anim["time"])
        action = bpy.data.actions.get(clip) or next(
            (a for a in bpy.data.actions if a.name.startswith(clip)), None)
        if action is None:
            return
        scene = bpy.context.scene
        fps = scene.render.fps / scene.render.fps_base
        for o in self.parts.values():
            if not o.animation_data:
                o.animation_data_create()
            ad = o.animation_data
            ad.action = action
            slots = getattr(action, "slots", None)
            if slots is not None and len(slots):
                match = next((s for s in slots if s.name_display in (o.name, o.name.split("/", 1)[-1])), None)
                if match is None:
                    ad.action = None
                    continue
                ad.action_slot = match
        scene.frame_set(int(math.floor(t * fps)), subframe=(t * fps) % 1)
        for o in self.parts.values():
            if o.animation_data and o.animation_data.action:
                m = o.matrix_basis.copy()
                o.animation_data.action = None
                o.matrix_basis = m

    def _screens(self, studio: Studio, screens: dict, brightness: float) -> None:
        for name, slots in self.materials.items():
            o = self.parts[name]
            for i, mat in enumerate(slots):
                if i < len(o.material_slots):
                    o.material_slots[i].material = mat
        for mesh, screen in screens.items():
            o = self.parts.get(mesh)
            if o is None:
                continue
            mat = screen_material(studio, screen["png"], screen.get("orientation"), brightness)
            for target in [o, *o.children_recursive]:
                if target.type != "MESH":
                    continue
                if not target.material_slots:
                    target.data.materials.append(mat)
                for s in target.material_slots:
                    s.link = "OBJECT"
                    s.material = mat

    def world_points(self) -> list[tuple[float, float, float]]:
        """The 8 corners of each visible mesh's bounding box, in xds world space."""
        bpy.context.view_layer.update()
        pts = []
        for o in self.objects():
            if o.type != "MESH" or o.hide_render:
                continue
            m = o.matrix_world
            pts += [to_xds(m @ Vector(c)) for c in o.bound_box]
        return pts

    def remove(self) -> None:
        for o in [*self.parts.values(), self.pose, self.place]:
            try:
                bpy.data.objects.remove(o)
            except ReferenceError:
                pass


def _pose(p: dict | None) -> dict:
    p = p or {}
    return {"position": p.get("position", (0, 0, 0)), "rotation": p.get("rotation", (0, 0, 0)),
            "scale": p.get("scale", (1, 1, 1))}


def _torus(bm: bmesh.types.BMesh, radius: float, tube: float, major: int = 128, minor: int = 48) -> None:
    """A torus standing upright like three's TorusGeometry: the ring faces the default camera."""
    rings = []
    for i in range(major):
        a = 2 * math.pi * i / major
        ring = []
        for j in range(minor):
            b = 2 * math.pi * j / minor
            x = (radius + tube * math.cos(b)) * math.cos(a)
            z = (radius + tube * math.cos(b)) * math.sin(a)
            y = tube * math.sin(b)
            ring.append(bm.verts.new((x, y, z)))
        rings.append(ring)
    for i in range(major):
        for j in range(minor):
            a, b = rings[i], rings[(i + 1) % major]
            bm.faces.new((a[j], b[j], b[(j + 1) % minor], a[(j + 1) % minor]))


# --- device screens --------------------------------------------------------------------------

def screen_material(studio: Studio, png: str, orientation: str | None, brightness: float) -> bpy.types.Material:
    key = f"{png}:{os.path.getmtime(png)}:{brightness}"
    img = studio.screen_images.get(key)
    if img is None:
        src = bpy.data.images.load(png)
        w, h = src.size
        px = np.empty(w * h * 4, dtype=np.float32)
        src.pixels.foreach_get(px)  # an 8-bit image's stored values: sRGB-encoded
        px = px.reshape(-1, 4)
        enc = px[:, :3].astype(np.float64)
        lin = np.where(enc <= 0.04045, enc / 12.92, ((enc + 0.055) / 1.055) ** 2.4)
        rgb = looks.inverse_neutral(lin) * (2.0 ** -brightness)  # undo the exposure, too
        px[:, :3] = rgb.astype(np.float32)
        img = bpy.data.images.new(f"{NS}screen:{os.path.basename(png)}", w, h, alpha=True, float_buffer=True)
        img.colorspace_settings.name = "Linear Rec.709"
        img.pixels.foreach_set(px.ravel())
        bpy.data.images.remove(src)
        studio.screen_images[key] = img
    name = f"{NS}screen:{key}:{orientation}"
    mat = bpy.data.materials.get(name)
    if mat is not None:
        return mat
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    emit = nt.nodes.new("ShaderNodeEmission")
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = img
    tex.interpolation = "Cubic"
    coord = nt.nodes.new("ShaderNodeTexCoord")
    mapping = nt.nodes.new("ShaderNodeMapping")
    # A landscape page on a portrait screen mesh is turned about the UV center.
    angle = {"landscape-left": math.pi / 2, "landscape-right": -math.pi / 2}.get(orientation or "", 0.0)
    mapping.inputs["Rotation"].default_value = (0, 0, angle)
    c, s = math.cos(angle), math.sin(angle)
    mapping.inputs["Location"].default_value = (0.5 - (c * 0.5 - s * 0.5), 0.5 - (s * 0.5 + c * 0.5), 0)
    nt.links.new(coord.outputs["UV"], mapping.inputs["Vector"])
    nt.links.new(mapping.outputs["Vector"], tex.inputs["Vector"])
    nt.links.new(tex.outputs["Color"], emit.inputs["Color"])
    emit.inputs["Strength"].default_value = 1.0
    nt.links.new(emit.outputs["Emission"], out.inputs["Surface"])
    return mat


# --- camera, lights, backdrop ----------------------------------------------------------------

def set_camera(studio: Studio, look: framing.LookCamera, width: int, height: int) -> None:
    cam = studio.camera
    data = cam.data
    data.type = "PERSP"
    data.sensor_fit = "VERTICAL"
    data.lens_unit = "FOV"
    data.angle_y = math.radians(look.fov)
    data.clip_start = look.near
    data.clip_end = look.far
    # Blender's shift is in units of the larger frame side; three's offset is a fraction of the
    # view, y down.
    big = max(width, height)
    data.shift_x = look.offset[0] * width / big
    data.shift_y = -look.offset[1] * height / big
    pos = to_blender(look.position)
    target = to_blender(look.target)
    rot = (target - pos).to_track_quat("-Z", "Y")
    cam.matrix_world = Matrix.Translation(pos) @ rot.to_matrix().to_4x4()


def set_lights(studio: Studio, rig: looks.Rig) -> None:
    for o in studio.lights:
        bpy.data.objects.remove(o)
    studio.lights = []
    for i, box in enumerate(rig.lights):
        data = bpy.data.lights.new(f"{NS}light:{i}:{box.role}", "AREA")
        data.shape = "RECTANGLE"
        data.size = box.width
        data.size_y = box.height
        power, color = box.blender_light()
        data.energy = power
        data.color = color
        o = bpy.data.objects.new(data.name, data)
        o.visible_camera = False
        pos = to_blender(box.position)
        rot = (to_blender(box.target) - pos).to_track_quat("-Z", "Y")
        o.matrix_world = Matrix.Translation(pos) @ rot.to_matrix().to_4x4()
        studio.col.objects.link(o)
        studio.lights.append(o)


def set_world(studio: Studio, env: tuple[float, float, float], camera_color: tuple[float, float, float] | None) -> None:
    """The environment the product reflects (the look's gray) and, for a sweep, what the camera
    sees past the backdrop."""
    w = studio.world
    w.use_nodes = True
    nt = w.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    out = nt.nodes.new("ShaderNodeOutputWorld")
    env_bg = nt.nodes.new("ShaderNodeBackground")
    env_bg.inputs["Color"].default_value = (*env, 1)
    if camera_color is None:
        nt.links.new(env_bg.outputs["Background"], out.inputs["Surface"])
        return
    cam_bg = nt.nodes.new("ShaderNodeBackground")
    cam_bg.inputs["Color"].default_value = (*camera_color, 1)
    path = nt.nodes.new("ShaderNodeLightPath")
    mix = nt.nodes.new("ShaderNodeMixShader")
    nt.links.new(path.outputs["Is Camera Ray"], mix.inputs["Fac"])
    nt.links.new(env_bg.outputs["Background"], mix.inputs[1])
    nt.links.new(cam_bg.outputs["Background"], mix.inputs[2])
    nt.links.new(mix.outputs["Shader"], out.inputs["Surface"])


def set_backdrop(studio: Studio, backdrop: dict, subject: framing.Bounds | None, look: framing.LookCamera,
                 cycles: bool) -> None:
    for o in studio.backdrop:
        bpy.data.objects.remove(o)
    studio.backdrop = []
    floor_y = subject.min[1] if subject else 0.0
    center = subject.center if subject else look.target
    radius = max(subject.radius if subject else 0.5, 1e-3)
    reach = max(radius, framing.length(framing.sub(look.position, center)) / 3)
    if backdrop["kind"] == "solid":
        studio.scene.render.film_transparent = True
        # a camera under the floor would see the catcher from below, and it hides what is behind it
        above = look.position[1] > floor_y + 1e-4
        if backdrop.get("shadow", True) and subject is not None and cycles and above:
            bm = bmesh.new()
            bmesh.ops.create_grid(bm, x_segments=1, y_segments=1, size=60 * reach)
            mesh = bpy.data.meshes.new(NS + "catcher")
            bm.to_mesh(mesh)
            bm.free()
            o = bpy.data.objects.new(NS + "catcher", mesh)
            o.location = to_blender((center[0], floor_y, center[2]))
            o.is_shadow_catcher = True
            studio.col.objects.link(o)
            studio.backdrop.append(o)
        return
    # sweep: a seamless paper roll behind the subject, opposite the camera
    studio.scene.render.film_transparent = False
    wall = looks.hex_to_linear(backdrop["color"])
    floor = looks.hex_to_linear(backdrop.get("floor") or backdrop["color"])
    toward = framing.sub(look.position, center)
    yaw = math.atan2(toward[0], toward[2])  # the sweep faces the camera's side
    o = _sweep(reach, yaw, center, floor_y, wall, floor)
    studio.col.objects.link(o)
    studio.backdrop.append(o)
    # The set's own lights, as in a photo studio: they light only the sweep (light linking), so
    # the product keeps the look's light, but the product still shadows the floor under them.
    receivers = bpy.data.collections.get(NS + "sweep") or bpy.data.collections.new(NS + "sweep")
    for x in list(receivers.objects):
        receivers.objects.unlink(x)
    receivers.objects.link(o)
    away = Vector((-math.sin(yaw), math.cos(yaw), 0))  # Blender xy, from the camera's side to the wall
    base = to_blender((center[0], floor_y, center[2]))
    # background light: a wide panel just behind the subject, facing the wall; the wall behind
    # the subject gets irradiance π · WALL_LEVEL (P = π² · level · d² at distance d)
    d = (SWEEP_BACK + SWEEP_CURVE) * reach - 1.2 * radius
    wall_pos = to_blender(center) + away * (1.2 * radius)
    _set_light(studio, "wall", wall_pos, away, 2.5 * reach, 1.5 * reach, math.pi ** 2 * WALL_LEVEL * d * d, receivers)
    # floor light: a large panel high over the set, pointing down
    h = 4 * reach
    _set_light(studio, "floor", base + Vector((0, 0, h)) - away * (0.5 * reach), Vector((0, 0, -1)),
               4 * reach, 4 * reach, math.pi ** 2 * FLOOR_LEVEL * h * h, receivers)


def _set_light(studio: Studio, name: str, pos: Vector, direction: Vector, w: float, h: float, power: float,
               receivers: bpy.types.Collection) -> None:
    data = bpy.data.lights.new(f"{NS}light:{name}", "AREA")
    data.shape = "RECTANGLE"
    data.size = w
    data.size_y = h
    data.energy = power
    o = bpy.data.objects.new(data.name, data)
    o.visible_camera = False
    o.visible_glossy = False  # the product mustn't reflect the set's lights
    o.light_linking.receiver_collection = receivers
    up = "Y" if abs(direction.z) < 0.99 else "X"
    o.matrix_world = Matrix.Translation(pos) @ direction.to_track_quat("-Z", up).to_matrix().to_4x4()
    studio.col.objects.link(o)
    studio.backdrop.append(o)


def _sweep(reach: float, yaw: float, center, floor_y: float, wall, floor) -> bpy.types.Object:
    """Floor → quarter-circle cove → wall. Local frame (Blender): x across, −y toward the camera,
    z up; the cove starts `back` behind the subject."""
    back, curve = SWEEP_BACK * reach, SWEEP_CURVE * reach
    height, width, front = 40.0 * reach, 80.0 * reach, 40.0 * reach
    profile = [(-front, 0.0)]
    steps = 32
    for i in range(steps + 1):
        a = math.pi / 2 * i / steps
        profile.append((back + curve * math.sin(a), curve * (1 - math.cos(a))))
    profile.append((back + curve, height))
    bm = bmesh.new()
    left = [bm.verts.new((-width / 2, d, z)) for d, z in profile]
    right = [bm.verts.new((width / 2, d, z)) for d, z in profile]
    for i in range(len(profile) - 1):
        f = bm.faces.new((left[i], right[i], right[i + 1], left[i + 1]))
        f.smooth = True
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new(NS + "sweep")
    bm.to_mesh(mesh)
    bm.free()
    o = bpy.data.objects.new(NS + "sweep", mesh)
    # local +y points away from the camera: rotate about z so it does
    o.matrix_world = Matrix.Translation(to_blender((center[0], floor_y, center[2]))) @ Matrix.Rotation(yaw, 4, "Z")
    m = bpy.data.materials.new(NS + "sweep")
    m.use_nodes = True
    nt = m.node_tree
    bsdf = nt.nodes["Principled BSDF"]
    bsdf.inputs["Roughness"].default_value = 0.9
    bsdf.inputs["Specular IOR Level"].default_value = 0.2
    # floor color on the floor, blending into the wall color up the cove
    geo = nt.nodes.new("ShaderNodeTexCoord")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    ramp = nt.nodes.new("ShaderNodeMapRange")
    ramp.inputs["From Min"].default_value = 0.0
    ramp.inputs["From Max"].default_value = curve
    mix = nt.nodes.new("ShaderNodeMix")
    mix.data_type = "RGBA"
    sock = lambda socks, name: next(x for x in socks if x.name == name and x.type in ("RGBA", "VALUE") and x.enabled)
    sock(mix.inputs, "A").default_value = (*floor, 1)
    sock(mix.inputs, "B").default_value = (*wall, 1)
    nt.links.new(geo.outputs["Object"], sep.inputs["Vector"])
    nt.links.new(sep.outputs["Z"], ramp.inputs["Value"])
    nt.links.new(ramp.outputs["Result"], sock(mix.inputs, "Factor"))
    nt.links.new(sock(mix.outputs, "Result"), bsdf.inputs["Base Color"])
    mesh.materials.append(m)
    return o


# --- one render ------------------------------------------------------------------------------

def render(studio: Studio, spec: dict, quality: dict, out: str) -> dict:
    t0 = time.time()
    W, H = int(spec["width"]), int(spec["height"])
    aspect = W / H
    cycles = quality.get("engine") == "cycles"
    lighting = looks.resolve_lighting(spec.get("lighting"))

    # nodes: drop the gone, rebuild the changed, keep the rest
    wanted = {o["node"]: o for o in spec.get("objects", [])}
    for nid in list(studio.nodes):
        if nid not in wanted or studio.nodes[nid].key != Node.identity(wanted[nid]):
            studio.nodes.pop(nid).remove()
    for nid, o in wanted.items():
        if nid not in studio.nodes:
            studio.nodes[nid] = Node(studio, o)
        studio.nodes[nid].apply(studio, {**o, "brightness": lighting["brightness"]})
    bpy.context.view_layer.update()

    # camera: framed nodes set it; placed nodes are then moved and scaled onto their spots
    cam = framing.resolve_camera(spec.get("camera"))
    placed = [(studio.nodes[o["node"]], o["place"]) for o in spec.get("objects", []) if o.get("place")]
    framed = [studio.nodes[o["node"]] for o in spec.get("objects", []) if not o.get("place")]
    framed_pts = [p for n in framed for p in n.world_points()]
    plane_point = (0.0, 0.0, 0.0)
    if cam["mode"] == "frame":
        if framed_pts or not placed:
            look = framing.frame_subject(framed_pts, cam, aspect) or framing.default_frame(cam, aspect)
            if framed_pts:
                plane_point = framing.bounds_of(framed_pts).center
        else:
            # all placed: look at the origin from far enough to show the largest one at its size
            big = max(placed, key=lambda p: framing.bounds_of(p[0].world_points() or [(0, 0, 0)]).radius)
            b = framing.bounds_of(big[0].world_points() or [(0, 0, 0)])
            h = max(1e-4, *b.size)
            cube = framing.Bounds((-h / 2, -h / 2, -h / 2), (h / 2, h / 2, h / 2)).corners()
            target = framing.resolve_place(big[1])
            look = framing.frame_subject(cube, {**cam, "x": 50, "y": 50, "height": target["height"]}, aspect)
    else:
        b = framing.bounds_of(framed_pts)
        look = framing.free_camera(cam, aspect, b.radius if b else 10.0)
        plane_point = tuple(cam["target"])
    project, to_plane = framing.placer(look, plane_point, W, H)
    for node, target in placed:
        pts = node.world_points()
        pl = framing.place_object(pts, framing.resolve_place(target), W, H, project, to_plane)
        if pl is None:
            continue
        m = (Matrix.Translation(Vector(pl.position)) @ Matrix.Scale(pl.scale, 4)
             @ Matrix.Translation(-Vector(pl.center)))
        node.place.matrix_basis = to_blender_matrix(m)
    bpy.context.view_layer.update()
    set_camera(studio, look, W, H)

    # subject bounds drive everything size-dependent: lights, shadow floor, backdrop
    all_pts = [p for n in studio.nodes.values() for p in n.world_points()]
    subject = framing.bounds_of(all_pts)
    center = subject.center if subject else look.target
    radius = subject.radius if subject else max(0.25, framing.length(framing.sub(look.position, look.target)) / 6)
    rig = looks.build_rig(lighting, center, radius)
    set_lights(studio, rig)
    backdrop = spec["backdrop"]
    set_world(studio, rig.world, looks.hex_to_linear(backdrop["color"]) if backdrop["kind"] == "sweep" else None)
    set_backdrop(studio, backdrop, subject, look, cycles)
    studio.scene.view_settings.exposure = float(lighting["brightness"])

    # engine and size
    s = studio.scene
    scale = float(quality.get("scale", 1.0))
    s.render.resolution_x = max(1, round(W * scale))
    s.render.resolution_y = max(1, round(H * scale))
    if cycles:
        s.render.engine = "CYCLES"
        s.cycles.device = "GPU" if studio.gpu else "CPU"
        s.cycles.samples = int(quality.get("samples", 128))
        s.cycles.use_adaptive_sampling = True
        s.cycles.adaptive_threshold = 0.01
        s.cycles.use_denoising = bool(quality.get("denoise", True))
        s.cycles.denoiser = "OPENIMAGEDENOISE"
        s.cycles.max_bounces = 8
    else:
        s.render.engine = "BLENDER_EEVEE"
        s.eevee.taa_render_samples = int(quality.get("samples", 16))
    s.render.filepath = out + ".png"
    if quality.get("blend"):  # debugging: the scene as built, to open in Blender
        bpy.ops.wm.save_as_mainfile(filepath=quality["blend"], copy=True)
    studio.progress_id = quality.get("_id")
    try:
        bpy.ops.render.render(write_still=True)
    finally:
        studio.progress_id = None

    meta = {
        "width": W, "height": H, "engine": "cycles" if cycles else "eevee", "scale": scale,
        "seconds": round(time.time() - t0, 3),
        "camera": {"position": look.position, "target": look.target, "fov": look.fov, "offset": look.offset},
        "nodes": {nid: _outline(n, look, W, H) for nid, n in studio.nodes.items()},
        "floor": None,
    }
    if subject is not None:
        meta["floor"] = round(look.to_px((center[0], subject.min[1], center[2]), W, H)[1], 2)
    with open(out + ".json", "w") as f:
        json.dump(meta, f)
    return meta


def _outline(node: Node, look: framing.LookCamera, W: int, H: int) -> dict | None:
    """Where the node landed on the canvas: its vertices projected (subsampled), as bounds and
    a convex hull, px."""
    deps = bpy.context.evaluated_depsgraph_get()
    pts: list[np.ndarray] = []
    for o in node.objects():
        if o.type != "MESH" or o.hide_render:
            continue
        ev = o.evaluated_get(deps)
        mesh = ev.to_mesh()
        n = len(mesh.vertices)
        if n:
            co = np.empty(n * 3, dtype=np.float64)
            mesh.vertices.foreach_get("co", co)
            co = co.reshape(-1, 3)[:: max(1, n // 4000)]
            m = np.array(o.matrix_world)
            world = co @ m[:3, :3].T + m[:3, 3]
            pts.append(np.stack([world[:, 0], world[:, 2], -world[:, 1]], axis=1))  # → xds
        ev.to_mesh_clear()
    if not pts:
        return None
    allp = np.concatenate(pts)
    r, u, f = (np.array(v) for v in look.basis())
    v = allp - np.array(look.position)
    depth = np.maximum(v @ f, 1e-9)
    t = math.tan(math.radians(look.fov) / 2)
    x = (v @ r) / (depth * t * look.aspect)
    y = (v @ u) / (depth * t)
    px = ((x + 1) / 2 - look.offset[0]) * W
    py = ((1 - y) / 2 - look.offset[1]) * H
    hull = framing.convex_hull(zip(np.round(px, 1).tolist(), np.round(py, 1).tolist()))
    x0, x1, y0, y1 = float(px.min()), float(px.max()), float(py.min()), float(py.max())
    return {"rect": {"x": round(x0, 2), "y": round(y0, 2), "w": round(x1 - x0, 2), "h": round(y1 - y0, 2)},
            "hull": [[round(a, 1), round(b, 1)] for a, b in hull]}


def warm_up(studio: Studio) -> None:
    """A tiny Cycles render, so the GPU kernels are loaded before the first real one (on Metal
    that is most of a cold render's time)."""
    s = studio.scene
    s.render.engine = "CYCLES"
    s.cycles.device = "GPU" if studio.gpu else "CPU"
    s.cycles.samples = 1
    s.render.resolution_x = s.render.resolution_y = 32
    s.render.film_transparent = True
    bpy.ops.render.render(write_still=False)


def main() -> None:
    studio = Studio()
    if "--warm" in sys.argv:
        warm_up(studio)
    say({"ready": True, "blender": bpy.app.version_string, "gpu": studio.gpu})
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            cmd = json.loads(line)
        except ValueError:
            say({"ok": False, "error": f"not JSON: {line[:80]}"})
            continue
        if cmd.get("cmd") == "quit":
            break
        cid = cmd.get("id")
        try:
            meta = render(studio, cmd["spec"], {**cmd.get("quality", {}), "_id": cid}, cmd["out"])
            say({"id": cid, "ok": True, "meta": meta})
        except Exception as e:  # report and keep serving
            say({"id": cid, "ok": False, "error": f"{type(e).__name__}: {e}",
                 "trace": traceback.format_exc()[-2000:]})
        if len(bpy.data.meshes) > 400:
            bpy.data.orphans_purge(do_recursive=True)


if __name__ == "__main__":
    main()
