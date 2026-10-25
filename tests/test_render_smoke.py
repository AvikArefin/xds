"""One end-to-end run through Blender and the real browser: render, audit and export the example."""

import json
import shutil
from pathlib import Path

import pytest

from xds import browser, export
from xds import project as proj
from xds.api import STUDIO_DIST
from xds.models import SlideMeasure

from .conftest import edit, has_blender

EXAMPLE = Path(__file__).parent / "fixtures" / "example"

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
    edit(root, lambda d: d.update(render={"samples": 8}))   # a quick final render
    return root


def test_render_audit_export(example):
    result = browser.render(example)
    assert result.contact_sheet and result.contact_sheet.exists()
    for s in result.slides:
        assert s.png.exists()
        m = SlideMeasure.model_validate_json(s.measure.read_text())
        assert m.width > 0 and set(m.layers) == {"image", "type"}
        assert any(n.layer == "render" for n in m.nodes)   # where Blender put the products
        assert all((result.cache_dir / p).exists() for p in m.layers.values())

    report = export.audit(example)
    assert set(report.slides) == {s.slide_id for s in result.slides}
    assert (result.cache_dir / "audit.json").exists()

    out = export.export(example, force=True)
    record = json.loads((Path(out["dir"]) / "export.json").read_text())
    assert record["sourceHash"] == result.hash and len(record["files"]) == len(result.slides)
    assert all(f.endswith(".png") for f in record["files"])

    pdf = export.export(example, force=True, format="pdf", out=Path(out["dir"]) / "pdf")
    assert len(pdf["files"]) == 1 and pdf["files"][0].endswith(".pdf") and Path(pdf["files"][0]).exists()
