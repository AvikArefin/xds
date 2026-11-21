"""A project's scene files: read-only inspection of what they hold.

Blender owns the 3D scene. xds reads and renders `.blend` files without modifying them.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .models import Project
from .project import XdsError, resolve_inside


def blend_files(root: Path, project: Project) -> list[str]:
    """Every .blend the project's slides use (project-relative), the project's first."""
    out = [project.blend] if project.blend else []
    for s in project.slides:
        rel = project.slide_blend(s)
        if rel and rel not in out:
            out.append(rel)
    return out


def _blend(root: Path, project: Project, rel: str | None) -> Path:
    rel = rel or project.blend
    if rel is None:
        raise XdsError("NO_SCENE_FILE", "the project names no .blend: set `blend` in project.json", status=422)
    path = resolve_inside(root, rel)
    if not path.is_file():
        raise XdsError("MISSING_FILE", f"the scene file '{rel}' does not exist", status=404, path=rel)
    return path


def list_scenes(root: Path, project: Project, renderer: Any) -> list[dict[str, Any]]:
    """Each scene file with its scenes (camera, engine, screens) and the slides that use each."""
    out = []
    for rel in blend_files(root, project):
        path = _blend(root, project, rel)
        info = renderer.describe(root, path)
        used: dict[str, list[str]] = {}
        for s in project.slides:
            if project.slide_blend(s) == rel:
                used.setdefault(s.scene, []).append(s.id)
        out.append({"blend": rel, "libraries": info.get("libraries", []), "missing": info.get("missing", []),
                    "scenes": [{**sc, "slides": used.get(sc["name"], [])} for sc in info["scenes"]],
                    "unknown": sorted(set(used) - {sc["name"] for sc in info["scenes"]})})
    return out

