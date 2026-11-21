"""The built-in library: models (their conventions, linking one into a scene), logos, `xds:` paths."""

import pytest

from xds import library, models3d, screens
from xds import project as proj
from xds.project import XdsError

from .conftest import edit

IDS = {"iphone-17-pro", "macbook-pro-14"}


def test_models_follow_the_conventions():
    items = {m["id"]: m for m in library.models()}
    assert set(items) >= IDS
    for m in items.values():
        info = models3d.inspect_glb(library.DIR / "models" / m["id"] / "model.glb")
        assert info["ok"] and info["warnings"] == [], (m["id"], info["warnings"])
        found = {s["name"]: s for s in info["screens"]}
        for mesh, spec in m["screens"].items():
            dev = screens.DEVICES[spec["device"]]
            # the declared device preset fits the mesh, so `screen add --device` needs no tuning
            assert abs(dev["width"] / dev["height"] / found[mesh]["aspect"] - 1) < models3d.ASPECT_TOLERANCE
            assert found[mesh]["uv"]
        parts = {p["name"] for p in info["parts"]}
        assert set(m["parts"]) <= parts
    lid = next(p for p in models3d.inspect_glb(library.DIR / "models" / "macbook-pro-14" / "model.glb")["parts"]
               if p["name"] == "Lid")
    assert lid["limits"] == {"rotateX": [-25.0, 110.0]}


@pytest.mark.parametrize("bad", ["xds:", "xds:../pyproject.toml", "xds:/etc/passwd",
                                 "xds:models/../../cli.py"])
def test_resolve_stays_inside(bad):
    with pytest.raises(XdsError) as e:
        library.resolve(bad)
    assert e.value.code == "PATH_ESCAPE"


def test_check_reports_unknown_library_file(blank):
    library.add_logo(blank, "cortextech/full-logomark")
    edit(blank, lambda d: d["assets"][0].update(path="xds:brands/cortextech/missing.svg"))
    found = [(f.rule, f.message) for f in proj.load(blank).findings]
    assert len(found) == 1 and found[0][0] == "MISSING_FILE" and "ships with xds" in found[0][1]


def test_screen_aspect_counts_the_lean():
    # a 0.30 × 0.195 m screen leaning back 20°: y and z extents together make its height
    w, h = models3d.screen_aspect([0.30, 0.195 * 0.9397, 0.195 * 0.3420])
    assert w == pytest.approx(0.30) and h == pytest.approx(0.195, rel=1e-3)


def test_logos_are_listed_with_sizes_and_paths():
    logos = {l["id"]: l for l in library.logos()}
    # only the full logo is offered; the mark alone (brain-x) is never a logo on its own
    assert set(logos) == {"cortextech/full-logomark", "cortextech/full-logomark-white-bg"}
    for l in logos.values():
        assert library.resolve(l["path"]).is_file() and l["width"] and l["height"]
    assert logos["cortextech/full-logomark"]["path"] == "xds:brands/cortextech/full-logomark.svg"
    assert library.resolve("xds:brands/cortextech/brain-x.svg").is_file()   # old references resolve
    with pytest.raises(XdsError) as e:
        library.logo("nope/logo")
    assert e.value.code == "UNKNOWN_LIBRARY_LOGO"


def test_project_agents_md_lists_every_logo(blank):
    text = (blank / "AGENTS.md").read_text()
    for l in library.logos():
        assert f"`{l['id']}`" in text, l["id"]


def test_add_logo_by_reference(blank):
    r = library.add_logo(blank, "cortextech/full-logomark")
    assert r == {**r, "id": "cortextech-full-logomark", "added": True}
    again = library.add_logo(blank, "cortextech/full-logomark")
    assert again["id"] == r["id"] and not again["added"]
    with pytest.raises(XdsError) as e:
        library.add_logo(blank, "cortextech/full-logomark-white-bg", id="cortextech-full-logomark")
    assert e.value.code == "ASSET_EXISTS"
    edit(blank, lambda d: d["slides"][0]["nodes"].append(
        {"id": "logo", "layer": "image", "box": {"x": 6, "y": 91, "w": 22, "h": 3.9},
         "data": {"asset": "cortextech-full-logomark", "fit": "contain"}}))
    loaded = proj.load(blank)
    assert loaded.ok and not [f for f in loaded.findings if f.severity == "error"], loaded.findings
    assert not (blank / "assets").exists() or not any((blank / "assets").rglob("*.svg"))


def test_library_files_are_in_the_source_hash(blank, monkeypatch, tmp_path):
    before = proj.source_hash(blank)
    library.add_logo(blank, "cortextech/full-logomark")
    with_logo = proj.source_hash(blank)
    assert with_logo != before
    fake = tmp_path / "logo.svg"
    fake.write_text("<svg/>")
    monkeypatch.setattr(library, "resolve", lambda rel: fake)
    assert proj.source_hash(blank) != with_logo   # the shipped file changed → new hash
