"""Library models in a project's .blend (runs inside Blender; scene.md §4).

A scene links a shared model from `xds/library/models/<id>/model.blend` by absolute path. When
the project moves to another machine, or xds to another folder, that path no longer exists:
`relink` points every such library at this xds's copy of the same model.
"""

from __future__ import annotations

import os
import re

import bpy

MODELS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "library", "models")
_LIBRARY_MODEL = re.compile(r"[/\\]library[/\\]models[/\\]([^/\\]+)[/\\]model\.blend$")


def library_model(path: str) -> str | None:
    """The id of the library model a .blend path is, if it is one."""
    m = _LIBRARY_MODEL.search(path)
    return m.group(1) if m else None


def model_blend(model_id: str) -> str:
    return os.path.join(MODELS, model_id, "model.blend")


def relink() -> list[str]:
    """Point missing library-model links at this xds's library; returns the libraries' paths."""
    paths = []
    for lib in bpy.data.libraries:
        path = bpy.path.abspath(lib.filepath)
        model_id = library_model(path)
        if model_id and not os.path.isfile(path):
            here = model_blend(model_id)
            if os.path.isfile(here):
                lib.filepath = here
                lib.reload()
                path = here
        paths.append(os.path.normpath(path))
    return paths


def missing() -> list[str]:
    return [lib.filepath for lib in bpy.data.libraries if not os.path.isfile(bpy.path.abspath(lib.filepath))]
