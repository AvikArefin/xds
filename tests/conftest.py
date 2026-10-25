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
