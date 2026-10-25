"""The 3D renderer: Blender, driven by `worker.py` (lighting-and-backdrops.md §1, architecture §4).

`framing` and `looks` are plain Python, so both the worker inside Blender and the tests import
them; nothing in this package may import pydantic or anything else Blender's Python lacks.
"""
