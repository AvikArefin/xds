"""Changes to a project's .blend that xds makes for you: runs inside Blender
(`blender -b scene.blend --factory-startup --python tool.py -- '<json command>'`), one command
per run, and saves the file (Blender keeps the previous version as `scene.blend1`).

    {"cmd": "add-model", "scene": "slide-01", "name": "Phone", "glb": "/abs/model.glb"}
    {"cmd": "add-model", "scene": "slide-01", "name": "Phone", "library": "/abs/.../model.blend",
     "screen": "home"}
        a project model is imported (into the file); a library model is linked from the xds
        library and overridden, so it can be posed. Either goes under one empty named `name` at
        the origin; `screen` sets `xds_screen` on the model's screen meshes.
    {"cmd": "new-scene", "name": "slide-06", "from": "slide-05"}
        a full copy of a scene (its own objects, sharing mesh data), for a new slide.
    {"cmd": "run", "script": "/abs/script.py", "save": true}
        any Python, with `bpy` and the scenes loaded (library models relinked); what it prints
        comes back as `output`.

It answers one `@@xds {"ok": true, ...}` line.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import traceback

import bpy

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from xds.blender import libs  # noqa: E402

PREFIX = "@@xds "


def say(msg: dict) -> None:
    sys.stdout.write(PREFIX + json.dumps(msg) + "\n")
    sys.stdout.flush()


def scene_named(name: str) -> bpy.types.Scene:
    s = bpy.data.scenes.get(name)
    if s is None:
        raise RuntimeError(f"no scene '{name}' (scenes: {', '.join(x.name for x in bpy.data.scenes)})")
    return s


def add_model(cmd: dict) -> dict:
    scene = scene_named(cmd["scene"])
    layer = scene.view_layers[0]
    root = bpy.data.objects.new(cmd["name"], None)
    root.empty_display_size = 0.05
    scene.collection.objects.link(root)
    parts: list[bpy.types.Object] = []
    if cmd.get("library"):
        blend = cmd["library"]
        model_id = libs.library_model(blend)
        with bpy.data.libraries.load(blend, link=True) as (_src, dst):
            dst.collections = [model_id]
        col = dst.collections[0]
        inst = bpy.data.objects.new(f"{model_id} instance", None)
        inst.instance_type = "COLLECTION"
        inst.instance_collection = col
        scene.collection.objects.link(inst)
        override = col.override_hierarchy_create(scene, layer, reference=inst, do_fully_editable=True)
        try:
            bpy.data.objects.remove(inst)
        except ReferenceError:
            pass
        for o in override.all_objects:
            ref = o.override_library.reference.name if o.override_library else o.name
            if ref == model_id:
                o.parent = root
            else:
                parts.append(o)
    else:
        before = set(bpy.data.objects)
        bpy.ops.import_scene.gltf(filepath=cmd["glb"])
        new = [o for o in bpy.data.objects if o not in before]
        for o in [o for o in new if o.type in ("LIGHT", "CAMERA")]:  # the scene has its own
            new.remove(o)
            bpy.data.objects.remove(o)
        for o in new:
            for c in list(o.users_collection):
                c.objects.unlink(o)
            scene.collection.objects.link(o)
            if o.parent is None:
                o.parent = root
        parts = new
    screens = []
    if cmd.get("screen"):
        meshes = set(cmd.get("screens") or [])
        for o in parts:
            ref = o.override_library.reference.name if o.override_library else o.name
            if o.type == "MESH" and (ref in meshes or (not meshes and ref.split(".")[0].lower().endswith("screen"))):
                o["xds_screen"] = cmd["screen"]
                screens.append(o.name)
        if not screens:
            raise RuntimeError("the model has no screen mesh to show the screen on")
    return {"object": root.name, "parts": sorted(o.name for o in parts), "screens": screens}


def new_scene(cmd: dict) -> dict:
    if bpy.data.scenes.get(cmd["name"]) is not None:
        raise RuntimeError(f"there already is a scene '{cmd['name']}'")
    src = scene_named(cmd["from"])
    before = set(bpy.data.scenes)
    # the copy gets its own objects, lights and camera, and shares the meshes and materials
    edit = bpy.context.preferences.edit
    for prop in edit.bl_rna.properties:
        if prop.identifier.startswith("use_duplicate_"):
            setattr(edit, prop.identifier, prop.identifier in ("use_duplicate_light", "use_duplicate_camera",
                                                                "use_duplicate_lightprobe"))
    with bpy.context.temp_override(scene=src):
        bpy.ops.scene.new(type="FULL_COPY")
    copy = next(iter(set(bpy.data.scenes) - before))
    copy.name = cmd["name"]
    return {"scene": copy.name, "objects": len(copy.objects)}


def run(cmd: dict) -> dict:
    code = open(cmd["script"], encoding="utf-8").read()
    env = {"bpy": bpy, "__name__": "__xds_scene_run__", "__file__": cmd["script"]}
    for scene in bpy.data.scenes:  # world matrices are current only in an evaluated scene
        for layer in scene.view_layers:
            layer.update()
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        exec(compile(code, cmd["script"], "exec"), env)
    return {"output": printed.getvalue()}


def main() -> None:
    try:
        cmd = json.loads(sys.argv[sys.argv.index("--") + 1])
        libs.relink()
        gone = libs.missing()
        if gone:
            raise RuntimeError("the scene links files that do not exist: " + ", ".join(gone))
        before = {s.name for s in bpy.data.scenes}
        result = {"add-model": add_model, "new-scene": new_scene, "run": run}[cmd["cmd"]](cmd)
        if cmd["cmd"] != "run" or cmd.get("save"):
            bpy.ops.wm.save_mainfile(compress=False, relative_remap=False)
        result["scenes"] = [s.name for s in bpy.data.scenes]
        result["added"] = sorted({s.name for s in bpy.data.scenes} - before)
        say({"ok": True, **result})
    except Exception as e:
        say({"ok": False, "error": f"{type(e).__name__}: {e}", "trace": traceback.format_exc()[-3000:]})


if __name__ == "__main__":
    main()
