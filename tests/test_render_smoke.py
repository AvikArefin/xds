"""One end-to-end run through Blender and the real browser: render, audit and export the example."""

import json
import shutil
from pathlib import Path

import pytest

from xds import browser, export, migrate, scenefile
from xds import project as proj
from xds.api import STUDIO_DIST
from xds.models import SceneMeta, SlideMeasure

from .conftest import has_blender

EXAMPLE = Path(__file__).parent / "fixtures" / "example"   # a v4 project: migrating builds scene.blend

pytestmark = [pytest.mark.skipif(not (STUDIO_DIST / "index.html").exists(), reason="needs a built studio (npm run build)"),
              pytest.mark.skipif(not has_blender(), reason="needs Blender (the scene renderer)")]


@pytest.fixture(scope="module")
def example(tmp_path_factory):
    root = tmp_path_factory.mktemp("render") / "example"
    shutil.copytree(EXAMPLE, root, ignore=shutil.ignore_patterns("cache", "export"))
    if not all(proj.resolve_asset(root, f["path"]).exists()
               for f in json.loads((root / "project.json").read_text())["fonts"]):
        from xds import fonts
        try:
            for family in ("Satoshi", "General Sans"):
                fonts.fetch(root, family)
        except Exception as e:  # offline
            pytest.skip(f"the example's fonts could not be downloaded: {e}")
    assert migrate.run(root)["ok"]
    quick = root.parent / "quick.py"   # a quick final render
    quick.write_text("import bpy\nfor s in bpy.data.scenes:\n    s.cycles.samples = 8\nbpy.ops.wm.save_mainfile()\n")
    import subprocess
    from xds.render3d import find_blender
    subprocess.run([str(find_blender()), "-b", str(root / "scene.blend"), "--python", str(quick)], check=True)
    return root


def test_render_audit_export(example):
    result = browser.render(example)
    assert result.contact_sheet and result.contact_sheet.exists()
    for s in result.slides:
        assert s.png.exists()
        m = SlideMeasure.model_validate_json(s.measure.read_text())
        assert m.width > 0 and set(m.layers) == {"image", "type"}
        assert all((result.cache_dir / p).exists() for p in m.layers.values())

    # Blender rendered each slide's scene, with the phone's screen on it
    metas = [SceneMeta.model_validate_json(f.read_text()) for f in (example / "cache" / "scene").glob("*.json")
             if not f.name.startswith("info-")]
    assert {m.scene for m in metas} >= {"s1", "s2"} and all(m.screens for m in metas if m.scene in ("s1", "s2"))

    report = export.audit(example)
    assert set(report.slides) == {s.slide_id for s in result.slides}
    assert (result.cache_dir / "audit.json").exists()

    out = export.export(example, force=True)
    record = json.loads((Path(out["dir"]) / "export.json").read_text())
    assert record["sourceHash"] == result.hash and len(record["files"]) == len(result.slides)
    assert all(f.endswith(".png") for f in record["files"])

    pdf = export.export(example, force=True, format="pdf", out=Path(out["dir"]) / "pdf")
    assert len(pdf["files"]) == 1 and pdf["files"][0].endswith(".pdf") and Path(pdf["files"][0]).exists()
