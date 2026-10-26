"""A library model as a Blender library: runs inside Blender
(`blender -b --factory-startup --python library.py -- model.json model.glb model.blend <id>`).

Shared models (xds/library/models/<id>/) stay with xds: projects link them from this
`model.blend` instead of importing a copy (scene.md §4). The file holds one collection named
`<id>`, marked as an asset, with a root empty `<id>` that parents the model's parts; a scene
links the collection and makes a library override of it, so the model can be posed (and its
parts moved) in the project while its meshes and materials stay in the library.

Each mesh `model.json` lists under `screens` gets an `xds_screen` custom property, overridable,
so a project's scene can name the xds screen it shows (scene.md §5).

`xds/library.py` (`blend`) runs this when `model.blend` is missing or older than `model.glb`.
"""

from __future__ import annotations

import json
import sys

import bpy


def build(manifest_path: str, glb: str, out: str, model_id: str) -> None:
    with open(manifest_path, encoding="utf-8") as f:
        manifest = json.load(f)
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o)
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=glb)
    new = [o for o in bpy.data.objects if o not in before]
    for o in [o for o in new if o.type in ("LIGHT", "CAMERA")]:
        new.remove(o)
        bpy.data.objects.remove(o)
    col = bpy.data.collections.new(model_id)
    bpy.context.scene.collection.children.link(col)
    root = bpy.data.objects.new(model_id, None)
    root.empty_display_size = 0.05
    col.objects.link(root)
    for o in new:
        if o.parent is None:
            o.parent = root
        for c in list(o.users_collection):
            c.objects.unlink(o)
        col.objects.link(o)
    for mesh in manifest.get("screens") or {}:
        o = bpy.data.objects.get(mesh)
        if o is None:
            raise RuntimeError(f"model.json names screen mesh '{mesh}', which the model does not have")
        o["xds_screen"] = ""
        o.property_overridable_library_set('["xds_screen"]', True)
    col.asset_mark()
    col.asset_data.description = manifest.get("description", "")
    bpy.ops.wm.save_as_mainfile(filepath=out, compress=False)


if __name__ == "__main__":
    build(*sys.argv[sys.argv.index("--") + 1:][:4])
