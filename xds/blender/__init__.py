"""The 3D side: Blender owns each slide's scene (scene.md), and this package is the code that
runs inside it.

- `worker.py`: the renderer, a long-lived `blender -b` that renders a .blend's scene at the
  format's size and shows the xds screens on the meshes that name one;
- `tool.py`: one-off changes xds makes to a .blend (copy a scene, add a model, run a script);
- `open.py`: Blender's window on a slide's scene; `library.py`: a library model's .blend;
- `libs.py`, `color.py`: shared helpers (relinking library models, the view transform's inverse);
- `legacy/`: the studio xds v4 built (looks, framing, backdrops), kept to turn v4 projects into
  their scene.blend (`xds/migrate/v4scene.py`) and to build the template's scene.

Nothing here may import pydantic or anything else Blender's Python lacks; `color` and
`legacy.framing`/`legacy.looks` are plain Python, so the tests import them directly.
"""
