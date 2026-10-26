"""The scene renderer: runs inside Blender (`blender -b --factory-startup --python worker.py`).

Blender owns the 3D scene (scene.md): a project's `.blend` holds one Blender scene per slide,
with its products, lights, world, set and camera, and the worker renders it as it is. xds sets
only what belongs to the slide, not to the scene: the output size (the format's), the preview
engine, and the device screens' pages.

It reads one JSON command per line on stdin and answers on stdout with lines that start with
`@@xds ` (Blender prints its own noise there too):

    {"id": 1, "cmd": "info", "file": "/abs/scene.blend"}
        → {"id": 1, "ok": true, "info": {"scenes": [{"name", "camera", "engine", "screens":
           {object: screen id}}], "libraries": [abs paths], "missing": [paths]}}
    {"id": 2, "cmd": "render", "file": ..., "scene": "slide-01", "width": 1080, "height": 1350,
     "quality": {"preview": true, "scale": 0.6} | {"preview": false},
     "screens": {"home": {"png": "/abs/home.png", "orientation": "portrait"}},
     "out": "/abs/path/without/extension"}
        → {"id": 2, "ok": true, "meta": {...}} after <out>.png and <out>.json are written

While Cycles samples, `{"id": 2, "progress": 0.4}` lines report how far it is. The file stays
loaded between commands and is opened again when it changes on disk.

- **Preview**: EEVEE, 16 samples, at most 800 px on the long side (`quality.scale`). EEVEE
  draws a shadow catcher as a plain surface, so in a preview the camera doesn't see it; the
  products still reflect it, as in Cycles (a glossy product gets much of its look from the
  floor).
- **Final**: the scene's own engine and settings, at the format's size. Cycles runs on the GPU
  when the scene asks for it and there is one.
- **Screens**: every object in the scene whose `xds_screen` custom property names a screen shows
  that page as light. The page goes through the inverse of the scene's view transform (Standard
  and Khronos PBR Neutral are invertible) and its exposure, so its colors come out as designed.
"""

from __future__ import annotations

import json
import math
import os
import re
import sys
import time
import traceback

import bpy
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from xds.blender import color, libs  # noqa: E402

PREFIX = "@@xds "
SCREEN_PROP = "xds_screen"
PREVIEW_SAMPLES = 16
INVERTIBLE = ("Standard", "Khronos PBR Neutral")


def say(msg: dict) -> None:
    sys.stdout.write(PREFIX + json.dumps(msg) + "\n")
    sys.stdout.flush()


class State:
    def __init__(self) -> None:
        self.file: str | None = None
        self.stamp: tuple[int, int] | None = None
        self.libraries: list[str] = []
        self.images: dict[str, bpy.types.Image] = {}
        self.progress_id: int | None = None
        self.gpu = setup_devices()

    def open(self, path: str) -> None:
        """Load `path` unless it is already loaded and unchanged on disk."""
        st = os.stat(path)
        stamp = (st.st_mtime_ns, st.st_size)
        if self.file == path and self.stamp == stamp:
            return
        bpy.ops.wm.open_mainfile(filepath=path, load_ui=False)
        self.libraries = libs.relink()
        gone = libs.missing()
        if gone:
            raise RuntimeError("the scene links files that do not exist: " + ", ".join(gone))
        self.file, self.stamp, self.images = path, stamp, {}


STATE: State | None = None


def setup_devices() -> bool:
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


@bpy.app.handlers.persistent
def _stats(*args) -> None:
    if STATE is None or STATE.progress_id is None or not args or not isinstance(args[0], str):
        return
    m = re.search(r"Sample (\d+)/(\d+)", args[0])
    if m and int(m.group(2)):
        say({"id": STATE.progress_id, "progress": round(int(m.group(1)) / int(m.group(2)), 3)})


def eevee_engine() -> str:
    names = [i.identifier for i in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items]
    for name in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE"):
        if name in names:
            return name
    raise RuntimeError(f"this Blender has no EEVEE (engines: {', '.join(names)})")


def scene_screens(scene: bpy.types.Scene) -> dict[str, str]:
    """Object name → screen id, for the objects of `scene` that show a screen."""
    out = {}
    for o in scene.objects:
        sid = o.get(SCREEN_PROP)
        if isinstance(sid, str) and sid:
            out[o.name] = sid
    return out


def info() -> dict:
    scenes = []
    for s in bpy.data.scenes:
        scenes.append({"name": s.name, "camera": s.camera.name if s.camera else None,
                       "engine": s.render.engine, "screens": scene_screens(s)})
    return {"scenes": scenes, "libraries": STATE.libraries, "missing": libs.missing()}


# --- device screens --------------------------------------------------------------------------

def screen_image(png: str, view: str, exposure: float) -> bpy.types.Image:
    """The page as linear light that the scene's view transform turns back into its pixels."""
    key = f"{png}:{os.path.getmtime(png)}:{view}:{exposure}"
    img = STATE.images.get(key)
    if img is not None:
        return img
    src = bpy.data.images.load(png)
    w, h = src.size
    px = np.empty(w * h * 4, dtype=np.float32)
    src.pixels.foreach_get(px)  # an 8-bit image's stored values: sRGB-encoded
    px = px.reshape(-1, 4)
    enc = px[:, :3].astype(np.float64)
    lin = np.where(enc <= 0.04045, enc / 12.92, ((enc + 0.055) / 1.055) ** 2.4)
    if view == "Khronos PBR Neutral":
        lin = color.inverse_neutral(lin)
    px[:, :3] = (lin * (2.0 ** -exposure)).astype(np.float32)
    img = bpy.data.images.new(f"xds screen {os.path.basename(png)}", w, h, alpha=True, float_buffer=True)
    img.colorspace_settings.name = "Linear Rec.709"
    img.pixels.foreach_set(px.ravel())
    bpy.data.images.remove(src)
    STATE.images[key] = img
    return img


def screen_material(img: bpy.types.Image, orientation: str | None) -> bpy.types.Material:
    name = f"xds screen {img.name} {orientation}"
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


def apply_screens(scene: bpy.types.Scene, pages: dict, warnings: list[str]) -> None:
    view = scene.view_settings.view_transform
    if scene_screens(scene) and view not in INVERTIBLE:
        warnings.append(f"the scene's view transform is {view}: device screens come out exact only under "
                        f"{' or '.join(INVERTIBLE)}")
    for name, sid in scene_screens(scene).items():
        page = pages.get(sid)
        if page is None:
            raise RuntimeError(f"object '{name}' shows screen '{sid}', which the project does not have")
        mat = screen_material(screen_image(page["png"], view, scene.view_settings.exposure), page.get("orientation"))
        o = scene.objects[name]
        if o.type != "MESH":
            raise RuntimeError(f"object '{name}' shows a screen but is not a mesh")
        if not o.material_slots:
            o.data.materials.append(mat)
        for slot in o.material_slots:
            slot.link = "OBJECT"
            slot.material = mat


# --- one render ------------------------------------------------------------------------------

def render(cmd: dict, cid) -> dict:
    t0 = time.time()
    STATE.open(cmd["file"])
    scene = bpy.data.scenes.get(cmd["scene"])
    if scene is None:
        raise RuntimeError(f"{os.path.basename(cmd['file'])} has no scene '{cmd['scene']}' "
                           f"(it has: {', '.join(s.name for s in bpy.data.scenes)})")
    if scene.camera is None:
        raise RuntimeError(f"scene '{scene.name}' has no active camera")
    warnings: list[str] = []
    apply_screens(scene, cmd.get("screens") or {}, warnings)
    q = cmd.get("quality") or {}
    preview = bool(q.get("preview"))
    W, H = int(cmd["width"]), int(cmd["height"])
    scale = float(q.get("scale", 1.0))
    r = scene.render
    saved = {"engine": r.engine, "x": r.resolution_x, "y": r.resolution_y, "pct": r.resolution_percentage,
             "path": r.filepath}
    hidden = []
    r.resolution_x, r.resolution_y = max(1, round(W * scale)), max(1, round(H * scale))
    r.resolution_percentage = 100
    r.image_settings.file_format = "PNG"
    r.image_settings.color_mode = "RGBA"
    r.image_settings.color_depth = "8"
    if preview:
        r.engine = eevee_engine()
        scene.eevee.taa_render_samples = PREVIEW_SAMPLES
        for o in scene.objects:
            if getattr(o, "is_shadow_catcher", False) and o.visible_camera:
                o.visible_camera = False
                hidden.append(o)
    elif r.engine == "CYCLES" and scene.cycles.device == "GPU" and not STATE.gpu:
        warnings.append("the scene asks for the GPU and there is none: rendered on the CPU")
    r.filepath = cmd["out"] + ".png"
    STATE.progress_id = cid
    try:
        bpy.ops.render.render(write_still=True, scene=scene.name)
    finally:
        STATE.progress_id = None
        for o in hidden:
            o.visible_camera = True
        r.engine, r.resolution_x, r.resolution_y = saved["engine"], saved["x"], saved["y"]
        r.resolution_percentage, r.filepath = saved["pct"], saved["path"]
    meta = {"width": W, "height": H, "scene": scene.name, "engine": "eevee" if preview else engine_name(scene),
            "scale": scale, "seconds": round(time.time() - t0, 3), "transparent": bool(r.film_transparent),
            "screens": scene_screens(scene), "warnings": warnings}
    with open(cmd["out"] + ".json", "w") as f:
        json.dump(meta, f)
    return meta


def engine_name(scene: bpy.types.Scene) -> str:
    e = scene.render.engine
    return "cycles" if e == "CYCLES" else "eevee" if "EEVEE" in e else e.lower()


def warm_up() -> None:
    """A tiny Cycles render, so the GPU kernels are loaded before the first real one (on Metal
    that is most of a cold render's time)."""
    s = bpy.context.scene
    s.render.engine = "CYCLES"
    s.cycles.device = "GPU" if STATE.gpu else "CPU"
    s.cycles.samples = 1
    s.render.resolution_x = s.render.resolution_y = 32
    s.render.film_transparent = True
    bpy.ops.render.render(write_still=False)


def main() -> None:
    global STATE
    STATE = State()
    bpy.app.handlers.render_stats.append(_stats)
    if "--warm" in sys.argv:
        warm_up()
    say({"ready": True, "blender": bpy.app.version_string, "gpu": STATE.gpu})
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            cmd = json.loads(line)
        except ValueError:
            say({"ok": False, "error": f"not JSON: {line[:80]}"})
            continue
        what = cmd.get("cmd", "render")
        if what == "quit":
            break
        cid = cmd.get("id")
        try:
            if what == "info":
                STATE.open(cmd["file"])
                say({"id": cid, "ok": True, "info": info()})
            else:
                say({"id": cid, "ok": True, "meta": render(cmd, cid)})
        except Exception as e:  # report and keep serving
            say({"id": cid, "ok": False, "error": f"{type(e).__name__}: {e}",
                 "trace": traceback.format_exc()[-2000:]})


if __name__ == "__main__":
    main()
