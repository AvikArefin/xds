"""v3 → v4: the scene renderer draws the backdrop; ground nodes and designs go (m0004). What the
step makes is checked on the raw v4 document (`upgrade_raw`); a full `xds migrate` goes on to v5
and has Blender build scene.blend from it."""

import json

import pytest

from xds import migrate
from xds import project as proj

from .conftest import has_blender, upgrade_raw

blender = pytest.mark.skipif(not has_blender(), reason="needs Blender: the migration builds scene.blend")


def design(name: str, params: list[tuple[str, str, str]]) -> str:
    """A minimal design SVG with a manifest of (name, type, default) params."""
    manifest = {"name": name, "params": [{"name": n, "type": t, "default": d} for n, t, d in params]}
    return (f'<svg xmlns="http://www.w3.org/2000/svg"><metadata id="xds-design">{json.dumps(manifest)}'
            '</metadata><rect width="10" height="10"/></svg>')


FULL = {"x": 0, "y": 0, "w": 100, "h": 100}


def ground(id: str, design_id: str, values: dict | None = None, box: dict | None = None) -> dict:
    n = {"id": id, "name": "Background", "layer": "ground", "box": box or FULL, "data": {"design": design_id}}
    if values:
        n["data"]["values"] = values
    return n


def text(id: str, **extra) -> dict:
    return {"id": id, "layer": "type", "box": {"x": 5, "y": 5, "w": 50, "h": 10},
            "data": {"text": id, "role": "body"}, **extra}


def v3(root, slides, designs, **project):
    """Write a v3 project.json (and its designs/) over the blank v4 template."""
    doc = json.loads((root / "project.json").read_text())
    doc.pop("blend")
    doc["schemaVersion"] = 3
    doc["layerOrder"] = ["ground", "render", "image", "type"]
    doc["brand"]["colors"] += [{"name": "night", "hex": "#101010"}, {"name": "moss", "hex": "#1d2620"}]
    doc["brand"]["typography"] = {"body": {"level": "body", "font": "Inter"}}
    doc["fonts"] = [{"family": "Inter", "path": "fonts/Inter.woff2"}]
    (root / "fonts").mkdir(exist_ok=True)
    (root / "fonts" / "Inter.woff2").write_bytes(b"")
    doc["slides"] = slides
    doc.update(project)
    (root / "project.json").write_text(json.dumps(doc))
    (root / "scene.blend").unlink()  # v3 had none
    (root / "designs").mkdir(exist_ok=True)
    for name, svg in designs.items():
        (root / "designs" / f"{name}.svg").write_text(svg)


def test_backgrounds_become_backdrops(blank):
    v3(blank, [
        {"id": "a", "nodes": [ground("a-bg", "solid", {"color": "night"}), text("t1")]},
        {"id": "b", "nodes": [ground("b-bg", "solid", {"color": "night"})]},
        {"id": "c", "nodes": [ground("c-bg", "stage", {"glow": "paper"})]},       # a pattern, nothing else
        {"id": "d", "nodes": [ground("d-bg", "sweep", {"wall": "#e9e6e1"})]},
        {"id": "e", "nodes": [ground("e-bg", "solid", {"color": "moss"}),
                              ground("e-dots", "stage", {"base": "paper"}, {**FULL, "h": 40})]},
        {"id": "f", "nodes": [ground("f-bg", "stage", {"base": "paper"}),          # the pattern is in front
                              ground("f-solid", "solid", {"color": "moss"})]},
    ], {
        "solid": design("Solid", [("color", "color", "#ffffff")]),
        "stage": design("Stage", [("glow", "color", "paper"), ("base", "color", "moss"), ("halo", "number", 0.2)]),
        "sweep": design("Sweep", [("wall", "color", "#e9e6e1")]),
    })
    doc, report = upgrade_raw(blank, 4)
    assert not report.unresolved
    assert doc["backdrop"] == {"kind": "solid", "color": "night"}            # the most common
    slides = {s["id"]: s for s in doc["slides"]}
    assert "backdrop" not in slides["a"] and "backdrop" not in slides["b"]
    assert "backdrop" not in slides["c"]                                      # the pattern's colors don't carry
    assert slides["d"]["backdrop"] == {"kind": "sweep", "color": "#e9e6e1"}    # the sweep starter stays a sweep
    assert slides["e"]["backdrop"] == {"color": "moss"}                        # the solid under the pattern
    assert slides["f"]["backdrop"] == {"color": "moss"}
    assert all(n["layer"] != "ground" for s in doc["slides"] for n in s["nodes"])
    assert "layerOrder" not in doc
    assert "designs/stage.svg" in report.retire                                # into the backup
    note = next(n for n in report.notes if n.startswith("pattern backgrounds removed"))
    assert all(f"{sid} (stage)" in note for sid in "cef") and "a (" not in note  # each loss, said


def test_relations_shadows_stacks_and_masters(blank):
    v3(blank, [
        {"id": "a", "lighting": {"look": "rim", "shadow": "none"}, "groups": {"g": {"direction": "column"}},
         "nodes": [
             ground("a-bg", "solid", {"color": "night"}),
             text("h1", layout={"align": [{"node": "a-bg", "edge": "left"}]}),
             text("sub", data={"text": "sub", "role": "body", "stack": {"below": "h1", "gap": 3}}),
             {**ground("half", "solid", {"color": "paper"}, {**FULL, "h": 50}), "layout": {"group": "g"}},
         ]},
        {"id": "b", "master": False, "nodes": [text("t2", data={"text": "t2", "role": "body", "stack": {"below": "a-bg"}})]},
    ], {"solid": design("Solid", [("color", "color", "#ffffff")])},
       lighting={"look": "softbox", "shadow": "soft"},
       master={"nodes": [ground("m-bg", "solid", {"color": "paper"})]})
    doc, report = upgrade_raw(blank, 4)
    assert not report.unresolved
    a, b = doc["slides"]
    assert doc["master"]["nodes"] == [] and "shadow" not in doc["lighting"]
    assert a["lighting"] == {"look": "rim"} and a["backdrop"] == {"shadow": False}  # shadow none → no shadow
    nodes = {n["id"]: n for n in a["nodes"]}
    assert set(nodes) == {"h1", "sub"} and "layout" not in nodes["h1"]          # the align to the background went
    assert nodes["sub"]["layout"] == {"stack": {"below": "h1", "gap": 3}} and "stack" not in nodes["sub"]["data"]
    assert "groups" not in a                                                    # its only member was a ground
    assert "layout" not in b["nodes"][0]                                        # anchored to a removed node
    assert doc["backdrop"]["color"] in ("night", "paper")


def test_no_color_anywhere_is_unresolved(blank):
    v3(blank, [{"id": "a", "nodes": [ground("a-bg", "noise", {})]}],
       {"noise": design("Noise", [("amount", "number", 0.5)])})
    before = (blank / "project.json").read_text()
    rep = migrate.run(blank)
    assert not rep["ok"] and rep["unresolved"][0]["path"] == "backdrop"
    assert (blank / "project.json").read_text() == before                     # nothing invented, nothing written


def test_only_patterns_is_unresolved(blank):
    """A pattern's colors are never taken for the backdrop, even when nothing else has one."""
    v3(blank, [{"id": "a", "nodes": [ground("a-bg", "stage", {"base": "moss"})]}],
       {"stage": design("Stage", [("base", "color", "moss")])})
    before = (blank / "project.json").read_text()
    rep = migrate.run(blank)
    assert not rep["ok"] and rep["unresolved"][0]["path"] == "backdrop"
    assert "pattern" in rep["unresolved"][0]["message"]
    assert (blank / "project.json").read_text() == before


def test_only_patterns_with_explicit_backdrop_migrates(blank):
    """Setting project.backdrop by hand lets a pattern-only v3 project migrate cleanly."""
    v3(blank, [{"id": "a", "nodes": [ground("a-bg", "stage", {"base": "moss"}), text("t1")]}],
       {"stage": design("Stage", [("base", "color", "moss")])},
       backdrop={"kind": "solid", "color": "night"})
    doc, report = upgrade_raw(blank, 4)
    assert not report.unresolved
    assert doc["backdrop"] == {"kind": "solid", "color": "night"}
    assert all(n["layer"] != "ground" for s in doc["slides"] for n in s["nodes"])


@blender
def test_v2_files_go_all_the_way(blank):
    """A v2 page color becomes a solid ground (m0003), the backdrop (m0004), and the world of the
    slide's scene in scene.blend (m0005), rendering exactly as that color."""
    from PIL import Image

    from xds import render3d, scene

    doc = json.loads((blank / "project.json").read_text())
    doc.pop("blend")
    doc["schemaVersion"] = 2
    doc["brand"]["colors"].append({"name": "night", "hex": "#101010"})
    doc["slides"] = [{"id": "a", "background": "night", "nodes": []}]
    (blank / "project.json").write_text(json.dumps(doc))
    (blank / "scene.blend").unlink()
    rep = migrate.run(blank)
    assert rep["ok"] and rep["steps"] == ["m0003_ground_paints_canvas", "m0004_scene_paints_backdrop",
                                          "m0005_blender_owns_the_scene"]
    out = json.loads((blank / "project.json").read_text())
    assert out["blend"] == "scene.blend" and out["slides"][0]["scene"] == "a"
    assert "backdrop" not in out and not (blank / "designs").exists()
    p = proj.load(blank).require()
    r = render3d.SceneRenderer()
    try:
        spec = r.prepare(blank, p, p.slides[0])
        res = r.render(blank, spec, "preview", scene.quality("preview", spec))
    finally:
        r.close()
    assert Image.open(res.png).convert("RGB").getpixel((10, 10)) == (0x10, 0x10, 0x10)


@blender
def test_designs_and_the_old_guide_go_into_the_backup(blank):
    v3(blank, [{"id": "a", "nodes": [ground("a-bg", "solid", {"color": "night"})]},
               {"id": "b", "nodes": [ground("b-bg", "stage", {"base": "moss"})]}],
       {"solid": design("Solid", [("color", "color", "#ffffff")]),
        "stage": design("Stage", [("base", "color", "moss")])})
    rep = migrate.run(blank)
    assert rep["ok"], rep["unresolved"]
    bdir = (blank / rep["backup"]).parent
    assert not (blank / "designs").exists() and (bdir / "designs" / "stage.svg").exists()
    assert (blank / "scene.blend").is_file() and proj.load(blank).ok


@blender
def test_migration_refreshes_agents_md(blank):
    v3(blank, [{"id": "a", "nodes": [ground("a-bg", "solid", {"color": "night"})]}],
       {"solid": design("Solid", [("color", "color", "#ffffff")])})
    (blank / "AGENTS.md").write_text("# the v3 guide")
    rep = migrate.run(blank)
    bdir = (blank / rep["backup"]).parent
    assert (bdir / "AGENTS.md").read_text() == "# the v3 guide"
    assert (blank / "AGENTS.md").read_text() == (proj.RESOURCES / "template" / "AGENTS.md").read_text()
    assert migrate.run(blank)["changed"] is False  # nothing left to do
