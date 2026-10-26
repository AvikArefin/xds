import json
from pathlib import Path

import pytest

from xds import project as proj


@pytest.fixture
def blank(tmp_path: Path) -> Path:
    """A freshly scaffolded project."""
    return proj.init(tmp_path / "p", name="Test")


def has_blender() -> bool:
    from xds import render3d
    from xds.project import XdsError

    try:
        render3d.find_blender()
        return True
    except XdsError:
        return False


def edit(root: Path, fn) -> dict:
    """Apply `fn` to the raw project.json and write it back (like an agent editing the file)."""
    path = root / "project.json"
    doc = json.loads(path.read_text())
    fn(doc)
    path.write_text(json.dumps(doc, indent=2))
    return doc


def upgrade_raw(root: Path, until: int) -> tuple[dict, object]:
    """The project's raw document run through the migration steps up to schema `until`, without
    the conform pass (it knows only the current schema) and without writing anything: what a
    step made, before the next one changes it."""
    from xds import migrate
    from xds.migrate.conform import Report
    from xds.migrate.steps import registry

    raw = json.loads((root / "project.json").read_text())
    doc = migrate._with_side_files(root, raw)
    report = Report()
    version = doc.get("schemaVersion", 1)
    version = int(float(version)) if isinstance(version, str) else version
    steps = registry()
    for target in range(version + 1, until + 1):
        _, fn = steps[target]
        doc = fn(dict(doc), report)
        doc["schemaVersion"] = target
    return doc, report
