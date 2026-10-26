# Device models

`iphone-17-pro` and `macbook-pro-14` ship with xds. Both are CC BY 4.0 by their authors (sources
and credits in `NOTICE`), so keep the credit when you use or redistribute them. Each folder holds:

| File | What it is |
| --- | --- |
| `model.glb` | the normalized model, built by `scripts/build_library_models.py` (committed) |
| `model.json` | `name`, `description`, `screens` (`{ "<mesh>": { "device": "<preset>" } }`) and `parts` (`{ "<object>": "what it is / how it moves" }`) (committed) |
| `model.blend` | the Blender library projects link the model from; built from the other two on demand, not committed (`.gitignore`) |

## The Blender library (`model.blend`)

Projects never copy a library model: `xds scene add-model PROJECT SCENE --library <id>` (or the
"xds models" asset library in Blender) links it into the slide's scene and makes a library
override of it, so it can be posed while its meshes and materials stay here. `xds/library.py`
(`blend`) builds `model.blend` with `xds/blender/library.py` when it is missing or older than
`model.glb` or `model.json`. The file holds:

- one collection named after the model id, marked as an asset (its description from `model.json`);
- a root empty named after the model id, parenting the model's parts (the glTF's lights and
  cameras are dropped);
- on each mesh `model.json` lists under `screens`, a custom property `xds_screen` (empty), marked
  overridable, so a project's scene can name the xds screen it shows.

A project's .blend links `model.blend` by absolute path; when it moves to another machine,
`xds/blender/libs.py` relinks it to that xds's copy. A changed `model.glb` or `model.json` is
newer than `model.blend`, so the next use rebuilds it.

## Rebuilding or adding one

`scripts/build_library_models.py` turns a raw download into the library conventions (a separate
`Screen` mesh with 0–1 UVs facing +Z, origin at the bottom center, the MacBook `Lid` pivoted on
its hinge with joint limits, WebP textures and Draco geometry). It runs inside Blender:

```bash
blender -b --factory-startup -P scripts/build_library_models.py -- iphone-17-pro SRC.glb xds/library/models/iphone-17-pro/model.glb
blender -b --factory-startup -P scripts/build_library_models.py -- macbook-pro-14 SRC.glb xds/library/models/macbook-pro-14/model.glb
```

The script was written for the sources in `NOTICE`; another source may name its meshes
differently, so read the script and adapt the mesh selection. Use only models whose license
allows redistribution (CC0 or CC BY), and add the source, author and license to `NOTICE`. A new
model also needs its `model.json`.

Then check:

```bash
uv run xds model inspect xds/library/models/<id>/model.glb   # ok, no warnings, a Screen with UVs
uv run pytest tests/test_library.py                           # the conventions, and linking into a scene
```

The `Screen` aspect must match the device preset in `xds/screens.py` (`iphone-17-pro`, `macbook`),
every part named in `model.json` must exist, and every mesh under `screens` must exist (the
`model.blend` build fails otherwise).
