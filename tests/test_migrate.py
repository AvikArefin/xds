import json

from pydantic import AliasChoices, Field

from xds import migrate
from xds import project as proj
from xds.migrate import conform as conform_mod
from xds.migrate.steps import registry
from xds.models import Model

from .conftest import edit


def test_canonical_project_is_unchanged(blank):
    before = (blank / "project.json").read_text()
    rep = migrate.run(blank)
    assert rep["ok"] and not rep["changed"] and not rep["written"] and rep["backup"] is None
    assert (blank / "project.json").read_text() == before


def test_conform_renames_fills_and_drops(blank):
    def mess(d):
        d["created_at"] = d.pop("createdAt")
        d["legacy"] = {"a": 1}
        d["lighting"] = {"look": "rim"}
        d["slides"][0]["nodes"].append({"id": "g", "layer": "image",
                                        "box": {"x": 0, "y": 0, "w": 10, "h": 10, "skew": 3},
                                        "data": {"shape": "rect", "stroke": {"width": 0.5}}})
    edit(blank, mess)
    rep = migrate.run(blank)
    assert rep["ok"] and rep["written"]
    assert {"from": "created_at", "to": "createdAt"} in rep["renamed"]
    assert {"path": "legacy", "value": {"a": 1}} in rep["dropped"]
    assert {"path": "slides[0].nodes[0].box.skew", "value": 3} in rep["dropped"]
    assert {"path": "lighting", "value": {"look": "rim"}} in rep["dropped"]
    assert "-  \"legacy\"" in rep["diff"] or "legacy" in rep["diff"]
    backup = blank / rep["backup"]
    assert "legacy" in backup.read_text()
    doc = json.loads((blank / "project.json").read_text())
    assert "lighting" not in doc and "legacy" not in doc
    proj.Project.model_validate(doc)


def test_dry_run_writes_nothing(blank):
    edit(blank, lambda d: d.update(junk=True))
    before = (blank / "project.json").read_text()
    rep = migrate.run(blank, dry_run=True)
    assert rep["changed"] and not rep["written"] and "junk" in rep["diff"]
    assert (blank / "project.json").read_text() == before
    assert not (blank / ".migrate-backup").exists()


def test_unresolved_is_not_written(blank):
    edit(blank, lambda d: (d.pop("name"), d["slides"][0].update(name=42)))
    before = (blank / "project.json").read_text()
    rep = migrate.run(blank)
    assert not rep["ok"] and not rep["written"]
    paths = {u["path"] for u in rep["unresolved"]}
    assert "name" in paths and "slides[0].name" in paths
    assert all(u["rule"] == "MIGRATION_UNRESOLVED" for u in rep["unresolved"])
    assert (blank / "project.json").read_text() == before


def test_unknown_version_is_unresolved(blank):
    edit(blank, lambda d: d.update(schemaVersion="beta"))
    rep = migrate.run(blank)
    assert not rep["ok"] and "not a positive integer" in rep["unresolved"][0]["message"]
    assert set(registry()) == {2, 3, 4, 5}
    rep = migrate.run(blank, conform_only=True)
    assert not rep["ok"]


def test_steps_are_applied_in_order(blank, monkeypatch):
    def step(doc, report):
        report.notes.append("renamed title → name")
        doc["name"] = doc.pop("title")
        return doc

    monkeypatch.setattr(migrate, "registry",
                        lambda: {2: ("m0002_test", step), 3: ("m0003_test", lambda d, r: d),
                                 4: ("m0004_test", lambda d, r: d), 5: ("m0005_test", lambda d, r: d)})
    edit(blank, lambda d: (d.update(schemaVersion=1, title=d.pop("name"))))
    rep = migrate.run(blank)
    assert rep["ok"] and rep["steps"] == ["m0002_test", "m0003_test", "m0004_test", "m0005_test"] and rep["fromVersion"] == 1
    assert json.loads((blank / "project.json").read_text())["schemaVersion"] == 5


def test_alias_choices_rename():
    class Thing(Model):
        box: int = Field(validation_alias=AliasChoices("box", "transform"))
        label: str = "x"

    report = conform_mod.Report()
    out = conform_mod.conform_model({"transform": 3, "extra": 1}, Thing, "t", report)
    assert out == {"box": 3, "label": "x"}
    assert report.renamed == [{"from": "t.transform", "to": "t.box"}]
    assert report.dropped == [{"path": "t.extra", "value": 1}]


def test_run_all(tmp_path):
    a = proj.init(tmp_path / "a", name="A")
    proj.init(tmp_path / "b", name="B")
    (tmp_path / "not-a-project").mkdir()
    edit(a, lambda d: d.update(junk=1))
    reports = migrate.run_all(tmp_path, dry_run=True)
    assert [r["changed"] for r in reports] == [True, False]


def test_an_outdated_agents_md_is_refreshed(blank):
    agents = blank / "AGENTS.md"
    current = agents.read_text()
    assert migrate.agents_md_current(blank)
    agents.write_text("# an older guide\n")
    assert not migrate.agents_md_current(blank)

    dry = migrate.run(blank, dry_run=True)
    assert "AGENTS.md would be updated to this version's guide" in dry["notes"]
    assert agents.read_text() == "# an older guide\n"

    r = migrate.run(blank)
    assert agents.read_text() == current and not r["changed"]  # project.json itself is untouched
    backups = list((blank / ".migrate-backup").glob("*/AGENTS.md"))
    assert len(backups) == 1 and backups[0].read_text() == "# an older guide\n"
    assert migrate.run(blank)["notes"] == []  # nothing more to do
