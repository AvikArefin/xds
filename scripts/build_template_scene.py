"""Build the project template's starter scene, xds/resources/template/scene.blend.

The template's one slide (`s1`) gets the studio xds v4 rendered by default: the `softbox` look
on a solid paper backdrop (#F2F1EE, the template's `paper`), framed for 1080 × 1350, Cycles at
128 samples. It is built by the same code that migrates v4 projects (`xds/migrate/v4scene.py`),
so a new project starts where a migrated one does.

    uv run python scripts/build_template_scene.py
"""

from __future__ import annotations

from pathlib import Path

from xds.migrate import v4scene

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "xds" / "resources" / "template" / "scene.blend"

V4_TEMPLATE = {
    "format": {"width": 1080, "height": 1350},
    "brand": {"colors": [{"name": "paper", "hex": "#F2F1EE"}]},
    "backdrop": {"kind": "solid", "color": "paper"},
    "slides": [{"id": "s1", "nodes": []}],
}

if __name__ == "__main__":
    scenes = v4scene.build(ROOT, V4_TEMPLATE, OUT)
    print(f"wrote {OUT.relative_to(ROOT)} ({OUT.stat().st_size / 1e3:.0f} kB): "
          + ", ".join(s["name"] for s in scenes))
