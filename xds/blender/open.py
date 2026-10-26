"""Blender's window on a project's scene file: runs inside Blender
(`blender scene.blend --python open.py -- <scene> <xds library models dir>`).

It points moved library-model links at this xds's library (libs.relink), shows the slide's
scene, and offers the xds model library in the asset browser ("xds models"), so a device can be
dragged in (linked, then made a library override to pose it).
"""

from __future__ import annotations

import os
import sys

import bpy

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from xds.blender import libs  # noqa: E402

LIBRARY_NAME = "xds models"


def main() -> None:
    scene_name, models = (sys.argv[sys.argv.index("--") + 1:] + ["", ""])[:2]
    libs.relink()
    if models and os.path.isdir(models):
        paths = bpy.context.preferences.filepaths
        if not any(os.path.normpath(lib.path) == os.path.normpath(models) for lib in paths.asset_libraries):
            lib = paths.asset_libraries.new(name=LIBRARY_NAME, directory=models)
            lib.import_method = "LINK"

    def show() -> None:
        scene = bpy.data.scenes.get(scene_name)
        if scene is not None:
            for window in bpy.context.window_manager.windows:
                window.scene = scene
        return None

    bpy.app.timers.register(show, first_interval=0.2)


main()
