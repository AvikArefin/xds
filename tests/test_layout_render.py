"""Through Blender and the real browser: stacked text, `xds measure`, and a landscape screen on a
phone turned in its Blender scene."""

import json
import shutil
from pathlib import Path

import pytest
from PIL import Image

from xds import browser, layout, migrate, scenefile, screens
from xds import project as proj
from xds.api import STUDIO_DIST
from xds.models import SlideMeasure

from .conftest import edit, has_blender

EXAMPLE = Path(__file__).parent / "fixtures" / "example"   # a v4 project: migrating builds scene.blend
U = 8  # the spacing unit at 1080 px wide

pytestmark = [pytest.mark.skipif(not (STUDIO_DIST / "index.html").exists(), reason="needs a built studio (npm run build)"),
              pytest.mark.skipif(not has_blender(), reason="needs Blender (the scene renderer)")]

LANDSCAPE_PAGE = """<!doctype html><html><body style="margin:0">
<div style="position:absolute;left:0;top:0;bottom:0;width:50%;background:#ff0000"></div>
<div style="position:absolute;right:0;top:0;bottom:0;width:50%;background:#0000ff"></div>
</body></html>"""

# in scene s2: the phone turned a quarter counter-clockwise as the camera sees it (its top to the
# left), its screen showing `cam`; every scene renders with few samples
TURN = """
import math
import bpy
from mathutils import Matrix
for sc in bpy.data.scenes:
    sc.cycles.samples = 8
s2 = bpy.data.scenes["s2"]
screen = next(o for o in s2.objects if "xds_screen" in o)
screen["xds_screen"] = "cam"
phone = screen.parent
axis = s2.camera.matrix_world.to_3x3().col[2]
at = phone.matrix_world.translation.copy()
phone.matrix_world = Matrix.Translation(at) @ Matrix.Rotation(math.radians(90), 4, axis) @ Matrix.Translation(-at) @ phone.matrix_world
"""


def node(doc, slide_id, node_id):
    slide = next(s for s in doc["slides"] if s["id"] == slide_id)
    return next(n for n in slide["nodes"] if n["id"] == node_id)


@pytest.fixture(scope="module")
def example(tmp_path_factory):
    root = tmp_path_factory.mktemp("layout") / "example"
    shutil.copytree(EXAMPLE, root, ignore=shutil.ignore_patterns("cache", "export"))
    if not all(proj.resolve_asset(root, f["path"]).exists()
               for f in json.loads((root / "project.json").read_text())["fonts"]):
        from xds import fonts
        try:
            for family in ("Satoshi", "General Sans"):
                fonts.fetch(root, family)
        except Exception as e:  # offline
            pytest.skip(f"the example's fonts could not be downloaded: {e}")
    rep = migrate.run(root)
    assert rep["ok"] and rep["blend"] == "scene.blend", rep

    screens.add(root, "cam", width=852, height=393, scale=2, orientation="landscape-left")
    (root / "screens" / "cam" / "index.html").write_text(LANDSCAPE_PAGE)
    script = root.parent / "turn.py"
    script.write_text(TURN + "\nbpy.ops.wm.save_mainfile()\n")
    import subprocess
    from xds.render3d import find_blender
    subprocess.run([str(find_blender()), "-b", str(root / "scene.blend"), "--python", str(script)], check=True)

    def change(d):
        b2 = node(d, "s2", "b2")
        b2["box"]["y"] = 0
        b2["layout"] = {"stack": {"below": "h2", "gap": 3}}
    edit(root, change)
    assert proj.load(root).ok, proj.load(root).findings
    return root


def ink(measured_node):
    lines = measured_node.lines
    return min(r.rect.y for r in lines), max(r.rect.y + r.rect.h for r in lines)


def test_measure_places_a_stacked_block_ink_to_ink(example):
    report = layout.measure(example, slide_ids=["s2"])
    rows = {n["id"]: n for n in report["slides"][0]["nodes"]}
    assert rows["b2"]["stack"] == {"below": "h2", "gap": 3, "y": rows["b2"]["box"]["y"]}
    gap_px = (rows["b2"]["ink"]["px"]["y"]) - (rows["h2"]["ink"]["px"]["y"] + rows["h2"]["ink"]["px"]["h"])
    assert gap_px == pytest.approx(3 * U, abs=1)
    assert rows["b2"]["lineCount"] == len(rows["b2"]["lines"]) >= 1 and rows["b2"]["fitH"] > 0
    assert rows["b2"]["contrast"]["lcMin"] in (45, 60, 75)
    assert set(report["checks"]) >= {"WIDOW", "TEXT_CLIPPED", "SPACING_INCONSISTENT"}
    assert "LOW_CONTRAST" not in set(report["checks"])


def test_render_matches_measure_and_turns_a_landscape_screen(example):
    text_only = layout.measure(example, slide_ids=["s2"])["slides"][0]["nodes"]
    result = browser.render(example)
    by_id = {s.slide_id: SlideMeasure.model_validate_json(s.measure.read_text()) for s in result.slides}
    H = by_id["s2"].height

    # the full render puts the stacked block exactly where `xds measure` said
    b2 = next(n for n in by_id["s2"].nodes if n.id == "b2")
    expected_y = next(n for n in text_only if n["id"] == "b2")["box"]["y"]
    assert 100 * b2.box.y / H == pytest.approx(expected_y, abs=0.05)
    h2 = next(n for n in by_id["s2"].nodes if n.id == "h2")
    assert ink(b2)[0] - ink(h2)[1] == pytest.approx(3 * U, abs=1)

    # a landscape page is drawn upright on the phone turned with its top to the left: the
    # page's red half left of its blue half, side by side
    png = Image.open(result.slides[1].png).convert("RGB")
    red, blue = [], []
    for y in range(0, png.height, 4):
        for x in range(0, png.width, 4):
            r, g, b = png.getpixel((x, y))
            if r > 180 and g < 70 and b < 70:
                red.append((x, y))
            elif b > 180 and r < 70 and g < 90:
                blue.append((x, y))
    assert len(red) > 200 and len(blue) > 200, (len(red), len(blue))
    mean = lambda pts, i: sum(p[i] for p in pts) / len(pts)
    assert mean(blue, 0) - mean(red, 0) > 40                       # red left, blue right
    assert abs(mean(blue, 1) - mean(red, 1)) < mean(blue, 0) - mean(red, 0)   # side by side
