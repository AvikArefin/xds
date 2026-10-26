"""Build a project's scene.blend from its v4 3D settings: runs inside Blender
(`blender -b --factory-startup --python build.py -- job.json`), for the v5 migration
(`xds/migrate/v4scene.py`) and for the template's starter scene.

Until v4, xds described each slide's 3D scene in project.json (render nodes with poses and
places, a lighting look, a backdrop, a frame or free camera) and rebuilt it in Blender for every
render. From v5 Blender owns the scene, so this turns those settings, once, into what xds used to
render: one Blender scene per slide, named after it, with

- the products: a project model imported (its mesh data shared by the slides that show it), a
  shared library model linked from `xds/library/models/<id>/model.blend` and overridden so it can
  be posed, a primitive as a mesh with its material; each under one empty named after the render
  node, posed and placed as xds placed it;
- the look's softboxes ("Key light", "Fill light", …) and its gray room (the world);
- the backdrop: a `solid` one is the world as the camera sees it, set so it renders exactly as
  its color, with a shadow catcher under the products; a `sweep` is the paper roll with its
  light-linked set lights;
- the camera, framed as xds framed it for the format's size;
- Cycles with the project's samples and denoising, Khronos PBR Neutral, the look's brightness
  as the exposure;
- `xds_screen` on each screen mesh that showed a page.

The job file: {"out": "/abs/scene.blend", "slides": [{"name": "slide-01", "spec": {...}}],
"samples": 128, "denoise": true}; each spec is what xds v4 handed its renderer (the slide's
canvas size, resolved backdrop and lighting, camera and render nodes in xds space, see
`xds/migrate/v4scene.py`). It answers one `@@xds {"ok": true, "scenes": [...]}` line.
"""

from __future__ import annotations

import json
import math
import os
import sys
import traceback

import bmesh
import bpy
from mathutils import Euler, Matrix, Vector

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))

from xds.blender import color, libs  # noqa: E402
from xds.blender.legacy import framing, looks  # noqa: E402

PREFIX = "@@xds "
SWEEP_BACK = 2.5  # the sweep's cove starts this many subject reaches behind the subject…
SWEEP_CURVE = 3.0  # …and curves up with this radius
WALL_LEVEL = 0.9  # the background light: the wall behind the subject at about 90 % of its color
FLOOR_LEVEL = 0.75  # the floor light: the floor at about 75 % of its color, darker than the wall

# xds space (Y up, +Z toward the default camera) → Blender (Z up): (x, y, z) → (x, −z, y)
C = Matrix(((1, 0, 0, 0), (0, 0, -1, 0), (0, 1, 0, 0), (0, 0, 0, 1)))
C_INV = C.inverted()


def say(msg: dict) -> None:
    sys.stdout.write(PREFIX + json.dumps(msg) + "\n")
    sys.stdout.flush()


def to_blender(p) -> Vector:
    return Vector((p[0], -p[2], p[1]))


def xds_matrix(position=(0, 0, 0), rotation=(0, 0, 0), scale=(1, 1, 1)) -> Matrix:
    """A pose in xds space; rotation is three.js Euler XYZ in degrees (= Blender 'ZYX')."""
    rot = Euler([math.radians(a) for a in rotation], "ZYX").to_matrix().to_4x4()
    return Matrix.Translation(Vector(position)) @ rot @ Matrix.Diagonal((*scale, 1.0))


def to_blender_matrix(m: Matrix) -> Matrix:
    return C @ m @ C_INV


class Studio:
    """One slide's scene while it is built."""

    def __init__(self, name: str, imports: dict, scene: bpy.types.Scene | None = None) -> None:
        self.scene = scene or bpy.data.scenes.new(name)
        self.scene.name = name
        self.col = self.scene.collection
        self.layer = self.scene.view_layers[0]
        cam = bpy.data.cameras.new(f"{name} camera")
        self.camera = bpy.data.objects.new("Camera", cam)
        self.col.objects.link(self.camera)
        self.scene.camera = self.camera
        self.world = bpy.data.worlds.new(f"{name} world")
        self.scene.world = self.world
        self.nodes: dict[str, Node] = {}
        self.imports = imports  # model path → the first import's objects, shared by later slides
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

    def update(self) -> None:
        self.layer.update()


# --- render nodes ----------------------------------------------------------------------------

class Node:
    """One render node: a `place` empty (identity unless placed) holding a `pose` empty that holds
    the model's objects (or one primitive mesh). `finish` folds the two into one empty."""

    def __init__(self, studio: Studio, spec: dict) -> None:
        self.id = spec["node"]
        self.place = bpy.data.objects.new(f"{self.id} place", None)
        self.pose = bpy.data.objects.new(spec.get("name") or spec.get("object") or self.id, None)
        self.pose.empty_display_size = 0.05
        studio.col.objects.link(self.place)
        studio.col.objects.link(self.pose)
        self.pose.parent = self.place
        self.parts: dict[str, bpy.types.Object] = {}  # the model's node name → object
        if spec["kind"] == "model" and libs.library_model(spec.get("library") or ""):
            self._link(studio, spec["library"])
        elif spec["kind"] == "model":
            self._import(studio, spec["path"])
        else:
            self._primitive(studio, spec)

    def _link(self, studio: Studio, blend: str) -> None:
        """A library model: link its collection and override it, so it can be posed here."""
        model_id = libs.library_model(blend)
        with bpy.data.libraries.load(blend, link=True) as (_src, dst):
            dst.collections = [model_id]
        col = dst.collections[0]
        if col is None:
            raise RuntimeError(f"{blend} has no collection '{model_id}'")
        inst = bpy.data.objects.new(f"{model_id} instance", None)
        inst.instance_type = "COLLECTION"
        inst.instance_collection = col
        studio.col.objects.link(inst)
        override = col.override_hierarchy_create(studio.scene, studio.layer, reference=inst, do_fully_editable=True)
        try:
            bpy.data.objects.remove(inst)
        except ReferenceError:
            pass  # the override replaced it
        for o in override.all_objects:
            ref = o.override_library.reference.name if o.override_library else o.name
            if ref == model_id:
                o.parent = self.pose
            else:
                self.parts[ref] = o

    def _import(self, studio: Studio, path: str) -> None:
        first = studio.imports.get(path)
        if first is None:
            before = set(bpy.data.objects)
            bpy.ops.import_scene.gltf(filepath=path)
            new = [o for o in bpy.data.objects if o not in before]
            # The look's softboxes are the only light: drop the file's lights and cameras.
            for o in [o for o in new if o.type in ("LIGHT", "CAMERA")]:
                new.remove(o)
                bpy.data.objects.remove(o)
            for o in new:
                for c in list(o.users_collection):
                    c.objects.unlink(o)
            first = studio.imports[path] = {
                "objects": {o.name: o for o in new},
                "rest": {o.name: o.matrix_basis.copy() for o in new},
                "parent": {o.name: o.parent.name if o.parent else None for o in new},
            }
            objs = dict(first["objects"])
        else:
            # another slide's import: copies of its objects at rest, sharing their mesh data
            objs = {name: o.copy() for name, o in first["objects"].items()}
            for name, o in objs.items():
                parent = first["parent"][name]
                o.parent = objs[parent] if parent else None
                o.matrix_basis = first["rest"][name].copy()
                o.hide_render = o.hide_viewport = False
                if o.animation_data:
                    o.animation_data_clear()
                if "xds_screen" in o:
                    del o["xds_screen"]
        for name, o in objs.items():
            self.parts[name] = o
            if o.parent is None:
                o.parent = self.pose
            studio.col.objects.link(o)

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
        mesh = bpy.data.meshes.new(spec["object"])
        bm.to_mesh(mesh)
        bm.free()
        obj = bpy.data.objects.new(spec["object"], mesh)
        obj.parent = self.pose
        studio.col.objects.link(obj)
        mat = spec.get("material") or {}
        m = bpy.data.materials.new(mat.get("name") or spec["object"])
        m.use_nodes = True
        bsdf = next(nd for nd in m.node_tree.nodes if nd.type == "BSDF_PRINCIPLED")
        bsdf.inputs["Base Color"].default_value = (*color.hex_to_linear(mat.get("color", "#c8c8c8")), 1)
        bsdf.inputs["Metallic"].default_value = mat.get("metalness", 0.0)
        bsdf.inputs["Roughness"].default_value = mat.get("roughness", 0.5)
        mesh.materials.append(m)
        self.parts[spec["object"]] = obj

    def apply(self, studio: Studio, spec: dict) -> None:
        """Pose, animation frame, parts and screens."""
        self.pose.matrix_basis = to_blender_matrix(xds_matrix(**_pose(spec.get("pose"))))
        self._animate(studio, spec.get("animation"))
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
        for mesh, screen_id in (spec.get("screens") or {}).items():
            o = self.parts.get(mesh)
            if o is not None and o.type == "MESH":
                o["xds_screen"] = screen_id

    def _animate(self, studio: Studio, anim: dict | None) -> None:
        """Freeze a glTF clip at `time`: evaluate it, keep the result, drop the action."""
        if not anim:
            return
        clip, t = anim["clip"], float(anim["time"])
        action = bpy.data.actions.get(clip) or next(
            (a for a in bpy.data.actions if a.name.startswith(clip)), None)
        if action is None:
            return
        scene = studio.scene
        fps = scene.render.fps / scene.render.fps_base
        for o in self.parts.values():
            if not o.animation_data:
                o.animation_data_create()
            ad = o.animation_data
            ad.action = action
            slots = getattr(action, "slots", None)
            if slots is not None and len(slots):
                match = next((s for s in slots if s.name_display == o.name.split(".")[0]), None)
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
        scene.frame_set(1)

    def world_points(self, studio: Studio) -> list[tuple[float, float, float]]:
        """The 8 corners of each visible mesh's bounding box, in xds world space."""
        studio.update()
        pts = []
        for o in self.parts.values():
            if o.type != "MESH" or o.hide_render:
                continue
            m = o.matrix_world
            pts += [(v.x, v.z, -v.y) for v in (m @ Vector(c) for c in o.bound_box)]
        return pts

    def finish(self, studio: Studio) -> None:
        """Fold place and pose into the one empty a person poses in Blender."""
        studio.update()
        m = self.pose.matrix_world.copy()
        self.pose.parent = None
        self.pose.matrix_world = m
        bpy.data.objects.remove(self.place)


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


# --- camera, lights, world, backdrop ---------------------------------------------------------

def set_camera(studio: Studio, look: framing.LookCamera, width: int, height: int) -> None:
    cam = studio.camera
    data = cam.data
    data.type = "PERSP"
    data.sensor_fit = "VERTICAL"
    data.lens_unit = "FOV"
    data.angle_y = math.radians(look.fov)
    data.clip_start = look.near
    data.clip_end = look.far
    # Blender's shift is in units of the larger frame side; the framing's offset is a fraction of
    # the view, y down.
    big = max(width, height)
    data.shift_x = look.offset[0] * width / big
    data.shift_y = -look.offset[1] * height / big
    pos = to_blender(look.position)
    rot = (to_blender(look.target) - pos).to_track_quat("-Z", "Y")
    cam.matrix_world = Matrix.Translation(pos) @ rot.to_matrix().to_4x4()


def set_lights(studio: Studio, rig: looks.Rig) -> None:
    for box in rig.lights:
        name = f"{box.role.capitalize()} light"
        data = bpy.data.lights.new(name, "AREA")
        data.shape = "RECTANGLE"
        data.size = box.width
        data.size_y = box.height
        power, rgb = box.blender_light()
        data.energy = power
        data.color = rgb
        o = bpy.data.objects.new(name, data)
        o.visible_camera = False
        pos = to_blender(box.position)
        rot = (to_blender(box.target) - pos).to_track_quat("-Z", "Y")
        o.matrix_world = Matrix.Translation(pos) @ rot.to_matrix().to_4x4()
        studio.col.objects.link(o)


def set_world(studio: Studio, env: tuple[float, float, float], camera_color: tuple[float, float, float] | None) -> None:
    """The room the product reflects (the look's gray) and, when given, what the camera sees."""
    w = studio.world
    w.use_nodes = True
    nt = w.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    out = nt.nodes.new("ShaderNodeOutputWorld")
    env_bg = nt.nodes.new("ShaderNodeBackground")
    env_bg.label = "Room"
    env_bg.inputs["Color"].default_value = (*env, 1)
    if camera_color is None:
        nt.links.new(env_bg.outputs["Background"], out.inputs["Surface"])
        return
    cam_bg = nt.nodes.new("ShaderNodeBackground")
    cam_bg.label = "Seen by the camera"
    cam_bg.inputs["Color"].default_value = (*camera_color, 1)
    path = nt.nodes.new("ShaderNodeLightPath")
    mix = nt.nodes.new("ShaderNodeMixShader")
    nt.links.new(path.outputs["Is Camera Ray"], mix.inputs["Fac"])
    nt.links.new(env_bg.outputs["Background"], mix.inputs[1])
    nt.links.new(cam_bg.outputs["Background"], mix.inputs[2])
    nt.links.new(mix.outputs["Shader"], out.inputs["Surface"])


def exact(hex_color: str, exposure: float) -> tuple[float, float, float]:
    """The linear color that renders as `hex_color` under PBR Neutral at `exposure`."""
    import numpy as np

    lin = color.inverse_neutral(np.array([color.hex_to_linear(hex_color)])) * (2.0 ** -exposure)
    return tuple(float(c) for c in lin[0])  # type: ignore[return-value]


def set_backdrop(studio: Studio, backdrop: dict, subject: framing.Bounds | None, look: framing.LookCamera) -> None:
    floor_y = subject.min[1] if subject else 0.0
    center = subject.center if subject else look.target
    radius = max(subject.radius if subject else 0.5, 1e-3)
    reach = max(radius, framing.length(framing.sub(look.position, center)) / 3)
    if backdrop["kind"] == "solid":
        # a camera under the floor would see the catcher from below, and it hides what is behind it
        above = look.position[1] > floor_y + 1e-4
        if backdrop.get("shadow", True) and subject is not None and above:
            bm = bmesh.new()
            bmesh.ops.create_grid(bm, x_segments=1, y_segments=1, size=60 * reach)
            mesh = bpy.data.meshes.new("Shadow catcher")
            bm.to_mesh(mesh)
            bm.free()
            o = bpy.data.objects.new("Shadow catcher", mesh)
            o.location = to_blender((center[0], floor_y, center[2]))
            o.is_shadow_catcher = True
            studio.col.objects.link(o)
        return
    # sweep: a seamless paper roll behind the subject, opposite the camera
    wall = color.hex_to_linear(backdrop["color"])
    floor = color.hex_to_linear(backdrop.get("floor") or backdrop["color"])
    toward = framing.sub(look.position, center)
    yaw = math.atan2(toward[0], toward[2])  # the sweep faces the camera's side
    o = _sweep(reach, yaw, center, floor_y, wall, floor)
    studio.col.objects.link(o)
    # The set's own lights, as in a photo studio: they light only the sweep (light linking), so
    # the product keeps the look's light, but the product still shadows the floor under them.
    receivers = bpy.data.collections.new(f"{studio.scene.name} backdrop lit")
    receivers.objects.link(o)
    away = Vector((-math.sin(yaw), math.cos(yaw), 0))  # Blender xy, from the camera's side to the wall
    base = to_blender((center[0], floor_y, center[2]))
    # background light: a wide panel just behind the subject, facing the wall; the wall behind
    # the subject gets irradiance π · WALL_LEVEL (P = π² · level · d² at distance d)
    d = (SWEEP_BACK + SWEEP_CURVE) * reach - 1.2 * radius
    wall_pos = to_blender(center) + away * (1.2 * radius)
    _set_light(studio, "Backdrop wall light", wall_pos, away, 2.5 * reach, 1.5 * reach,
               math.pi ** 2 * WALL_LEVEL * d * d, receivers)
    # floor light: a large panel high over the set, pointing down
    h = 4 * reach
    _set_light(studio, "Backdrop floor light", base + Vector((0, 0, h)) - away * (0.5 * reach), Vector((0, 0, -1)),
               4 * reach, 4 * reach, math.pi ** 2 * FLOOR_LEVEL * h * h, receivers)


def _set_light(studio: Studio, name: str, pos: Vector, direction: Vector, w: float, h: float, power: float,
               receivers: bpy.types.Collection) -> None:
    data = bpy.data.lights.new(name, "AREA")
    data.shape = "RECTANGLE"
    data.size = w
    data.size_y = h
    data.energy = power
    o = bpy.data.objects.new(name, data)
    o.visible_camera = False
    o.visible_glossy = False  # the product mustn't reflect the set's lights
    o.light_linking.receiver_collection = receivers
    up = "Y" if abs(direction.z) < 0.99 else "X"
    o.matrix_world = Matrix.Translation(pos) @ direction.to_track_quat("-Z", up).to_matrix().to_4x4()
    studio.col.objects.link(o)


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
    mesh = bpy.data.meshes.new("Backdrop")
    bm.to_mesh(mesh)
    bm.free()
    o = bpy.data.objects.new("Backdrop", mesh)
    # local +y points away from the camera: rotate about z so it does
    o.matrix_world = Matrix.Translation(to_blender((center[0], floor_y, center[2]))) @ Matrix.Rotation(yaw, 4, "Z")
    m = bpy.data.materials.new("Backdrop paper")
    m.use_nodes = True
    nt = m.node_tree
    bsdf = next(nd for nd in nt.nodes if nd.type == "BSDF_PRINCIPLED")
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


# --- one slide -------------------------------------------------------------------------------

def build_slide(name: str, spec: dict, imports: dict, render: dict, gpu: bool,
                scene: bpy.types.Scene | None = None) -> dict:
    studio = Studio(name, imports, scene)
    W, H = int(spec["width"]), int(spec["height"])
    aspect = W / H
    lighting = looks.resolve_lighting(spec.get("lighting"))

    for o in spec.get("objects", []):
        studio.nodes[o["node"]] = Node(studio, o)
        studio.nodes[o["node"]].apply(studio, o)
    studio.update()

    # camera: framed nodes set it; placed nodes are then moved and scaled onto their spots
    cam = framing.resolve_camera(spec.get("camera"))
    placed = [(studio.nodes[o["node"]], o["place"]) for o in spec.get("objects", []) if o.get("place")]
    framed = [studio.nodes[o["node"]] for o in spec.get("objects", []) if not o.get("place")]
    framed_pts = [p for n in framed for p in n.world_points(studio)]
    plane_point = (0.0, 0.0, 0.0)
    if cam["mode"] == "frame":
        if framed_pts or not placed:
            look = framing.frame_subject(framed_pts, cam, aspect) or framing.default_frame(cam, aspect)
            if framed_pts:
                plane_point = framing.bounds_of(framed_pts).center
        else:
            # all placed: look at the origin from far enough to show the largest one at its size
            big = max(placed, key=lambda p: framing.bounds_of(p[0].world_points(studio) or [(0, 0, 0)]).radius)
            b = framing.bounds_of(big[0].world_points(studio) or [(0, 0, 0)])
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
        pl = framing.place_object(node.world_points(studio), framing.resolve_place(target), W, H, project, to_plane)
        if pl is None:
            continue
        m = (Matrix.Translation(Vector(pl.position)) @ Matrix.Scale(pl.scale, 4)
             @ Matrix.Translation(-Vector(pl.center)))
        node.place.matrix_basis = to_blender_matrix(m)
    studio.update()
    set_camera(studio, look, W, H)

    # subject bounds drive everything size-dependent: lights, shadow floor, backdrop
    all_pts = [p for n in studio.nodes.values() for p in n.world_points(studio)]
    subject = framing.bounds_of(all_pts)
    center = subject.center if subject else look.target
    radius = subject.radius if subject else max(0.25, framing.length(framing.sub(look.position, look.target)) / 6)
    rig = looks.build_rig(lighting, center, radius)
    set_lights(studio, rig)
    backdrop = spec["backdrop"]
    exposure = float(lighting["brightness"])
    if backdrop["kind"] == "solid":
        set_world(studio, rig.world, exact(backdrop["color"], exposure))
    else:
        set_world(studio, rig.world, color.hex_to_linear(backdrop["color"]))
    set_backdrop(studio, backdrop, subject, look)
    for node in studio.nodes.values():
        node.finish(studio)

    s = studio.scene
    s.view_settings.exposure = exposure
    s.render.resolution_x, s.render.resolution_y = W, H
    s.render.film_transparent = False
    s.render.engine = "CYCLES"
    s.cycles.device = "GPU" if gpu else "CPU"
    s.cycles.samples = int(render.get("samples", 128))
    s.cycles.use_adaptive_sampling = True
    s.cycles.adaptive_threshold = 0.01
    s.cycles.use_denoising = bool(render.get("denoise", True))
    s.cycles.denoiser = "OPENIMAGEDENOISE"
    s.cycles.max_bounces = 8
    screens = {o.name: o["xds_screen"] for o in s.objects if o.get("xds_screen")}
    return {"name": s.name, "objects": len(s.objects), "screens": screens}


def has_gpu() -> bool:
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
        if any(d.type == kind for d in prefs.devices):
            return True
    return False


def main() -> None:
    with open(sys.argv[sys.argv.index("--") + 1], encoding="utf-8") as f:
        job = json.load(f)
    try:
        start = bpy.context.scene
        for o in list(bpy.data.objects):
            bpy.data.objects.remove(o)
        imports: dict = {}
        gpu = has_gpu()
        if not job["slides"]:
            raise RuntimeError("no slides to build")
        # the first slide is built into Blender's start scene: the one the file opens on
        built = [build_slide(s["name"], s["spec"], imports, job, gpu, start if i == 0 else None)
                 for i, s in enumerate(job["slides"])]
        bpy.data.orphans_purge(do_recursive=True)
        # absolute paths: a library model is found by its path (libs.relink fixes a moved one)
        bpy.ops.wm.save_as_mainfile(filepath=job["out"], compress=False, relative_remap=False)
        say({"ok": True, "scenes": built})
    except Exception as e:
        say({"ok": False, "error": f"{type(e).__name__}: {e}", "trace": traceback.format_exc()[-3000:]})


if __name__ == "__main__":
    main()
