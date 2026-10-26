"""A project's scene files: what they hold, and the few changes xds makes to them (scene.md §6).

Blender owns the 3D scene. You change a scene in Blender (`open` starts it on the slide's scene),
and xds re-renders when the file is saved. For an agent, or to save a few clicks, xds can also
change a .blend itself, each change one Blender run that saves the file (`xds/blender/tool.py`):

- `new_scene`: a copy of a scene, for a new slide;
- `add_model`: a model into a scene, a project file (imported) or a library model (linked);
- `run`: any Python script, with the file open.

A .blend that is open in Blender while xds changes it: reload it there (File ▸ Revert) before
saving, or Blender's save overwrites the change.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from .models import Project
from .project import XdsError, resolve_inside

TOOL = Path(__file__).parent / "blender" / "tool.py"
OPEN_SCRIPT = Path(__file__).parent / "blender" / "open.py"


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


def _tool(root: Path, project: Project, blend: str | None, cmd: dict[str, Any]) -> dict[str, Any]:
    from . import library
    from .render3d import run_blender

    library.ensure_blends()
    out = run_blender(TOOL, [json.dumps(cmd)], file=_blend(root, project, blend))
    return next(m for m in out if m.get("ok"))


def new_scene(root: Path, project: Project, name: str, *, source: str, blend: str | None = None) -> dict[str, Any]:
    """A full copy of the scene `source` named `name` (its own objects, lights and camera; the
    meshes and materials shared)."""
    return _tool(root, project, blend, {"cmd": "new-scene", "name": name, "from": source})


def add_model(root: Path, project: Project, scene: str, *, name: str, file: Path | None = None,
              library_id: str | None = None, screen: str | None = None, blend: str | None = None,
              **prepare: Any) -> dict[str, Any]:
    """Put a model into `scene`, at the origin under an empty called `name`. A project file is
    converted and checked (`models3d.prepare`), kept in assets/models/ and imported; a library
    model is linked from the xds library (never copied). `screen` shows that xds screen on the
    model's screen meshes."""
    from . import library, models3d

    if screen is not None and project.screen(screen) is None:
        raise XdsError("UNKNOWN_SCREEN", f"No screen '{screen}'. Create it first with `xds screen add`.", status=404)
    cmd: dict[str, Any] = {"cmd": "add-model", "scene": scene, "name": name}
    result: dict[str, Any] = {}
    if library_id:
        meta = library.model(library_id)
        cmd["library"] = str(library.blend(library_id))
        cmd["screens"] = list(meta.get("screens") or {})
        result["library"] = library_id
    elif file is not None:
        prepared = models3d.prepare(root, file, **prepare)
        cmd["glb"] = str(prepared.pop("path"))
        result.update(prepared)
    else:
        raise XdsError("BAD_REQUEST", "add a model file or a library model (--library)", status=422)
    if screen:
        cmd["screen"] = screen
    result.update(_tool(root, project, blend, cmd))
    return result


def run(root: Path, project: Project, script: Path, *, save: bool, blend: str | None = None) -> dict[str, Any]:
    script = Path(script).expanduser().resolve()
    if not script.is_file():
        raise XdsError("MISSING_FILE", f"'{script}' does not exist", status=404)
    return _tool(root, project, blend, {"cmd": "run", "script": str(script), "save": save})


def open_in_blender(root: Path, project: Project, slide_id: str | None = None) -> dict[str, Any]:
    """Start Blender's window on the slide's scene (or the project's file), with the xds model
    library offered in its asset browser. It runs on its own; save there and xds re-renders."""
    from . import library
    from .render3d import find_blender

    slide = project.slide(slide_id) if slide_id else None
    if slide_id and slide is None:
        raise XdsError("UNKNOWN_SLIDE", f"No slide '{slide_id}'.", status=404)
    rel = project.slide_blend(slide) if slide else project.blend
    path = _blend(root, project, rel)
    library.ensure_blends()
    args = [str(find_blender()), str(path), "--python", str(OPEN_SCRIPT), "--",
            slide.scene if slide else "", str(library.DIR / "models")]
    subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return {"blend": rel, "scene": slide.scene if slide else None}

