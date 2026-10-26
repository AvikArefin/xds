import json

import pytest

from xds import project as proj
from xds.models import Project
from xds.project import XdsError

from .conftest import edit


def codes(loaded):
    return sorted({f.rule for f in loaded.findings})


def test_init_is_valid_and_content_neutral(blank):
    loaded = proj.load(blank)
    assert loaded.ok, loaded.findings
    p = loaded.project
    assert len(p.slides) == 1 and p.slides[0].nodes == []
    assert p.blend == "scene.blend" and p.slides[0].scene == "s1"  # Blender's scene, behind the 2D
    assert (blank / "scene.blend").read_bytes() == (proj.RESOURCES / "template" / "scene.blend").read_bytes()
    assert not (blank / "designs").exists()
    assert p.brand.typography == {}
    assert (blank / "AGENTS.md").exists()


def test_hash_changes_with_any_source_file(blank):
    h1 = proj.source_hash(blank)
    (blank / "cache").mkdir()
    (blank / "cache" / "x").write_text("derived")
    (blank / "sources").mkdir(exist_ok=True)
    (blank / "sources" / "a.blend").write_text("ignored")
    (blank / "scene.blend1").write_text("Blender's backup")
    assert proj.source_hash(blank) == h1
    (blank / "assets" / "a.png").write_bytes(b"x")
    h2 = proj.source_hash(blank)
    assert h2 != h1
    with (blank / "scene.blend").open("ab") as f:  # saved in Blender
        f.write(b"x")
    assert proj.source_hash(blank) != h2
    assert proj.is_source_path(blank, blank / "scene.blend") and proj.is_source_path(blank, blank / "scenes" / "a.blend")
    assert not proj.is_source_path(blank, blank / "scene.blend1")


def test_unknown_fields_are_rejected(blank):
    edit(blank, lambda d: d.update(canvas={"width": 1}))
    loaded = proj.load(blank)
    assert not loaded.ok and codes(loaded) == ["SCHEMA_INVALID"]
    assert loaded.findings[0].path == "canvas"


def test_old_schema_version_needs_migration(blank):
    edit(blank, lambda d: d.update(schemaVersion="1.0"))
    assert codes(proj.load(blank)) == ["MIGRATION_NEEDED"]


def test_reference_checks(blank):
    def add(d):
        d["brand"]["typography"]["headline"] = {"level": "headline", "font": "Nope"}
        d["slides"][0]["nodes"] = [
            {"id": "t", "name": "T", "layer": "type", "box": {"x": 0, "y": 0, "w": 10, "h": 10},
             "data": {"text": "Hi", "role": "kicker", "color": "red"}},
            {"id": "i", "name": "I", "layer": "image", "box": {"x": 0, "y": 0, "w": 10, "h": 10},
             "data": {"asset": "nope"}},
        ]
        d["assets"] = [{"id": "esc", "path": "../x.png", "kind": "image"}]
        d["slides"].append({"id": "s2", "scene": "s2", "blend": "scenes/missing.blend", "nodes": []})
    edit(blank, add)
    assert set(codes(proj.load(blank))) >= {
        "UNKNOWN_FONT", "UNKNOWN_COLOR", "UNKNOWN_ROLE", "UNKNOWN_ASSET", "PATH_ESCAPE", "MISSING_FILE"}
    paths = {f.path for f in proj.load(blank).findings if f.rule == "MISSING_FILE"}
    assert paths == {"slides[1].blend"}


def test_scene_files(blank):
    edit(blank, lambda d: d.pop("blend"))
    assert [(f.rule, f.path) for f in proj.load(blank).findings] == [("NO_SCENE_FILE", "slides[0].scene")]
    edit(blank, lambda d: d.update(blend="scene.png"))
    assert codes(proj.load(blank)) == ["SCENE_FILE"]
    edit(blank, lambda d: d.update(blend="../elsewhere.blend"))
    assert codes(proj.load(blank)) == ["PATH_ESCAPE"]


def test_scene_names_are_checked_against_what_blender_reported(blank):
    """No Blender in the gate: it reads the description the renderer cached for this file."""
    from xds import scene

    edit(blank, lambda d: d["slides"][0].update(scene="nope"))
    assert proj.load(blank).ok  # nothing known about the file yet
    blend = blank / "scene.blend"
    cache = blank / scene.SCENE_DIR / f"info-{scene.fingerprint(blend)}-{scene.renderer_version()}.json"
    cache.parent.mkdir(parents=True)
    cache.write_text(json.dumps({"scenes": [{"name": "s1", "camera": "Camera", "engine": "CYCLES",
                                             "screens": {"Phone": "home"}}], "libraries": [], "missing": []}))
    assert codes(proj.load(blank)) == ["UNKNOWN_SCENE"]
    edit(blank, lambda d: d["slides"][0].update(scene="s1"))
    assert codes(proj.load(blank)) == ["UNKNOWN_SCREEN"]


def test_structural_rules_cannot_be_waived(blank):
    edit(blank, lambda d: d["slides"][0].update(exceptions=[{"rule": "UNKNOWN_ROLE", "reason": "x"}]))
    assert "NOT_WAIVABLE" in codes(proj.load(blank))


def test_save_round_trip_and_conflict(blank):
    loaded = proj.load(blank)
    doc = loaded.raw
    doc["name"] = "Renamed"
    result = proj.save(blank, doc, loaded.file_hash)
    saved = json.loads((blank / "project.json").read_text())
    assert saved["name"] == "Renamed"
    assert list(saved)[:4] == ["schemaVersion", "id", "name", "description"]
    assert result["fileHash"] == proj.project_file_hash(blank)
    with pytest.raises(XdsError) as e:
        proj.save(blank, doc, loaded.file_hash)  # stale baseHash
    assert e.value.status == 409 and e.value.code == "SAVE_CONFLICT"


def test_save_rejects_invalid_without_touching_the_file(blank):
    before = (blank / "project.json").read_text()
    doc = json.loads(before)
    doc["slides"] = []
    with pytest.raises(XdsError) as e:
        proj.save(blank, doc, None)
    assert e.value.status == 422
    assert (blank / "project.json").read_text() == before
    assert not (blank / "project.json.tmp").exists()


def test_the_3d_scene_is_not_in_the_file(blank):
    """Blender owns it: lighting, backdrop, camera and render nodes are not fields any more."""
    for patch in ({"lighting": {"look": "rim"}}, {"backdrop": {"kind": "solid", "color": "paper"}}, {"objects": []}):
        doc = json.loads((blank / "project.json").read_text())
        doc.update(patch)
        with pytest.raises(Exception):
            Project.model_validate(doc)
    doc = json.loads((blank / "project.json").read_text())
    doc["slides"][0]["nodes"] = [{"id": "r", "layer": "render", "data": {"object": "box"}}]
    with pytest.raises(Exception):
        Project.model_validate(doc)


def test_paths_stay_inside(blank):
    for bad in ["../x", "/etc/passwd", "assets/../../x"]:
        with pytest.raises(XdsError):
            proj.resolve_inside(blank, bad)
    assert proj.resolve_inside(blank, "assets/x.png") == (blank / "assets" / "x.png").resolve()


def test_project_agents_md_is_self_contained(blank):
    """Agents in a project read only its AGENTS.md and xds output, never the repo's docs."""
    text = (blank / "AGENTS.md").read_text()
    assert "docs/" not in text and ".md)" not in text and "uv run" not in text
    for must in ("xds guide", "xds model library", "xds screen add", "xds fonts fetch",
                 "xds scene add-model", "xds scene open", "\"scene\""):
        assert must in text, must
    assert not (blank / "fonts").exists()  # fonts come from the xds font library


def test_init_with_a_custom_size(tmp_path):
    root = proj.init(tmp_path / "deck", name="Deck", size=(1440, 1080))
    fmt = json.loads((root / "project.json").read_text())["format"]
    assert fmt == {"width": 1440, "height": 1080} and proj.load(root).ok


def _text(id, stack=None, **data):
    n = {"id": id, "name": id, "layer": "type", "box": {"x": 5, "y": 0, "w": 50, "h": 10},
         "data": {"text": id, "role": "body", **data}}
    if stack:
        n["layout"] = {"stack": stack}
    return n


def _shape(id):
    return {"id": id, "name": id, "layer": "image", "box": {"x": 5, "y": 0, "w": 10, "h": 10},
            "data": {"shape": "rect", "stroke": {"width": 0.5}}}


def test_stack_anchors_and_cycles(blank):
    def add(d, nodes):
        d["brand"]["typography"]["body"] = {"level": "body", "font": "Satoshi"}
        d["fonts"] = [{"family": "Satoshi", "path": "xds:fonts/Satoshi/x.woff2"}]
        d["slides"][0]["nodes"] = nodes

    edit(blank, lambda d: add(d, [_text("h1"), _text("sub", stack={"below": "h1", "gap": 3}),
                                  _text("kicker", stack={"above": "h1"})]))
    assert {"STACK_ANCHOR", "STACK_CYCLE"}.isdisjoint(codes(proj.load(blank)))

    edit(blank, lambda d: add(d, [_shape("logo"), _text("a", stack={"below": "gone"}),
                                  _text("b", stack={"below": "logo"}),
                                  _text("c", stack={"below": "c"})]))
    found = [f for f in proj.load(blank).findings if f.rule == "STACK_ANCHOR"]
    assert sorted(f.nodes[0] for f in found) == ["a", "c"]  # an image or shape is a fine anchor (2D node)
    assert "is not on this slide" in found[0].message and found[0].path.endswith("layout.stack.below")

    edit(blank, lambda d: add(d, [_text("p", stack={"below": "q"}), _text("q", stack={"below": "r"}),
                                  _text("r", stack={"below": "p"})]))
    cycles = [f for f in proj.load(blank).findings if f.rule == "STACK_CYCLE"]
    assert len(cycles) == 1 and "p → q → r → p" in cycles[0].message


def test_layout_relations_gate(blank):
    """`layout`: stacks on either axis, align targets, cycles across both, stack-vs-align
    conflicts and unknown groups."""
    def add(d, nodes, groups=None):
        d["brand"]["typography"]["body"] = {"level": "body", "font": "Satoshi"}
        d["fonts"] = [{"family": "Satoshi", "path": "xds:fonts/Satoshi/x.woff2"}]
        d["slides"][0]["nodes"] = [_shape("mark"), *nodes]
        if groups is not None:
            d["slides"][0]["groups"] = groups

    def node(i, **layout):
        n = _text(i)
        if layout:
            n["layout"] = layout
        return n

    good = [node("h1", pin={"left": {"to": "margin"}, "top": {"to": "margin", "offset": 2}}),
            node("sub", stack={"below": "h1", "gap": 3}, align=[{"node": "h1", "edge": "left"}]),
            node("logo", stack={"rightOf": "h1"}),
            node("cta", align=[{"node": "mark", "edge": "bottom", "offset": -4}], fit="text",
                 group="intro")]
    edit(blank, lambda d: add(d, good, {"intro": {"direction": "column", "gap": 2}}))
    loaded = proj.load(blank)
    assert {"STACK_ANCHOR", "ALIGN_TARGET", "STACK_CYCLE", "LAYOUT_CONFLICT", "GROUP_UNKNOWN"}.isdisjoint(codes(loaded)), loaded.findings

    bad = [node("a", stack={"leftOf": "gone"}),
           node("b", align=[{"node": "nope", "edge": "top"}]),
           node("c", stack={"below": "d"}, align=[{"node": "d", "edge": "bottom"}]),
           node("d", align=[{"node": "c", "edge": "left"}]),
           node("e", group="missing")]
    edit(blank, lambda d: add(d, bad, {}))
    found = proj.load(blank).findings
    by = {f.rule: f for f in found}
    assert by["STACK_ANCHOR"].path.endswith("layout.stack.leftOf") and "is not on this slide" in by["STACK_ANCHOR"].message
    assert by["ALIGN_TARGET"].nodes == ["b"] and by["ALIGN_TARGET"].path.endswith("layout.align[0].node")
    assert by["LAYOUT_CONFLICT"].nodes == ["c"] and "y axis" in by["LAYOUT_CONFLICT"].message
    assert sorted(by["STACK_CYCLE"].nodes) == ["c", "d"]
    assert by["GROUP_UNKNOWN"].nodes == ["e"] and "(none declared)" in by["GROUP_UNKNOWN"].fix
    assert [f.rule for f in found].count("STACK_CYCLE") == 1


def test_a_stack_names_exactly_one_anchor(blank):
    edit(blank, lambda d: d["slides"][0]["nodes"].append(_text("x", stack={"below": "a", "above": "b"})))
    assert "SCHEMA_INVALID" in codes(proj.load(blank))


def test_shape_reference_checks(blank):
    def add(d):
        d["slides"][0]["nodes"] += [
            {"id": "ok", "layer": "image", "box": {"x": 10, "y": 10, "w": 10, "h": 10},
             "data": {"shape": "rings", "stroke": {"width": 0.5, "color": "paper"}, "params": {"count": 4}}},
            {"id": "badcolor", "layer": "image", "box": {"x": 10, "y": 10, "w": 10, "h": 10},
             "data": {"shape": "star-8", "stroke": {"width": 0.5, "color": "nope"}, "fill": "nope2"}},
            {"id": "ghost", "layer": "image", "box": {"x": 10, "y": 10, "w": 10, "h": 10},
             "data": {"shape": "ring", "fill": "none"}},
            {"id": "knob", "layer": "image", "box": {"x": 10, "y": 10, "w": 10, "h": 10},
             "data": {"shape": "line", "stroke": {"width": 1}, "params": {"sweep": 90}}},
        ]
    edit(blank, add)
    loaded = proj.load(blank)
    by_rule = {}
    for f in loaded.findings:
        by_rule.setdefault(f.rule, []).append(f)
    assert sorted(f.path for f in by_rule["UNKNOWN_COLOR"]) == [
        "slides[0].nodes[1].data.fill", "slides[0].nodes[1].data.stroke.color"]
    assert [f.nodes for f in by_rule["SHAPE_INVISIBLE"]] == [["ghost"]]
    assert by_rule["SHAPE_INVISIBLE"][0].severity == "warn"
    assert by_rule["SHAPE_PARAM_UNKNOWN"][0].path == "slides[0].nodes[3].data.params.sweep"
    assert "angle" in by_rule["SHAPE_PARAM_UNKNOWN"][0].fix
    assert not loaded.ok   # the unknown colors are errors
    # warnings alone keep the project valid
    edit(blank, lambda d: d["slides"][0]["nodes"].pop(1))
    loaded = proj.load(blank)
    assert loaded.ok and {f.rule for f in loaded.findings} == {"SHAPE_INVISIBLE", "SHAPE_PARAM_UNKNOWN"}


def test_master_nodes_are_checked_and_shown(blank):
    """Master nodes (data-models §2.11): reference-checked like a slide's, relate to masters only,
    and show on every slide unless left off."""
    def add(d):
        d["brand"]["typography"]["body"] = {"level": "body", "font": "Satoshi"}
        d["fonts"] = [{"family": "Satoshi", "path": "xds:fonts/Satoshi/x.woff2"}]
        bg = _shape("frame")
        d["master"] = {"nodes": [
            bg,
            {"id": "footer", "layer": "type", "box": {"x": 5, "y": 90, "w": 50, "h": 5},
             "layout": {"pin": {"left": {"to": "margin"}}, "align": [{"node": bg["id"], "edge": "bottom"}]},
             "data": {"text": "cortextech", "role": "body"}},
            {"id": "bad", "layer": "type", "box": {"x": 5, "y": 80, "w": 50, "h": 5},
             "layout": {"stack": {"below": "t-on-slide"}, "group": "g"},
             "data": {"text": "x", "role": "nope", "color": "red"}},
        ]}
        d["slides"][0]["nodes"].append({"id": "t-on-slide", "layer": "type", "box": {"x": 5, "y": 10, "w": 50, "h": 5},
                                        "data": {"text": "Hi", "role": "body"}})
        d["slides"].append({"id": "s2", "scene": "s1", "nodes": [], "master": False})
    edit(blank, add)
    loaded = proj.load(blank)
    found = {(f.rule, f.path) for f in loaded.findings}
    assert ("UNKNOWN_ROLE", "master.nodes[2].data.role") in found
    assert ("UNKNOWN_COLOR", "master.nodes[2].data.color") in found
    assert ("STACK_ANCHOR", "master.nodes[2].layout.stack.below") in found   # a master anchors to masters only
    assert ("GROUP_UNKNOWN", "master.nodes[2].layout.group") in found
    assert not any(f.rule == "ALIGN_TARGET" for f in loaded.findings)       # footer aligns with the master frame
    p = Project.model_validate(loaded.raw)
    assert [n.id for n in p.effective_nodes(p.slides[0])] == ["frame", "footer", "bad", "t-on-slide"]
    assert p.effective_nodes(p.slides[1]) == []
    p.slides[1].master = ["footer"]
    assert [n.id for n in p.effective_nodes(p.slides[1])] == ["frame", "bad"]


def test_master_ids_must_be_unique_across_slides(blank):
    def add(d):
        d["slides"][0]["nodes"] = [_shape("mark")]
        d["master"] = {"nodes": [_shape("mark")]}
    edit(blank, add)
    assert codes(proj.load(blank)) == ["SCHEMA_INVALID"]
