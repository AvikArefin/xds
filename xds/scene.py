"""A slide's scene as the renderer needs it, and the cache key of its render (scene.md §2).

Blender owns the 3D scene: a slide names a scene in the project's .blend (`Slide.scene`, the
file `Slide.blend` or `Project.blend`). xds tells the renderer only what belongs to the slide:
the format's size, and the pages of the device screens the scene shows (its objects'
`xds_screen` property names them). Text, images and ornaments are not in it: the browser draws
those over the scene, so editing a headline never re-renders the 3D.

`describe` asks Blender what a .blend holds (its scenes, each one's camera and screens, the
library files it links) and caches the answer under the file's content hash, so it costs one
Blender call per saved version of the file. `scene_key` hashes exactly what a render depends
on: the .blend and the files it links by content, the scene's name, the size, the screen pages,
the quality and the renderer's own code. Renders live in `cache/scene/` under that key, so a
slide whose scene did not change reuses its render across edits, formats with the same size,
and commands, and a save in Blender re-renders exactly the slides whose file changed.
"""

from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable

from .models import Project, Slide
from .project import XdsError, file_hash, resolve_inside

SCENE_DIR = Path("cache") / "scene"
RENDERER = Path(__file__).parent / "blender"
PREVIEW_MAX_SIDE = 800  # px: previews render at most this large, then scale up on the canvas


@lru_cache(maxsize=1)
def renderer_version() -> str:
    """Changes whenever the renderer's code does, so old renders are never served."""
    h = hashlib.sha256()
    for name in ("worker.py", "color.py", "libs.py"):
        h.update((RENDERER / name).read_bytes())
    return h.hexdigest()[:12]


_fingerprints: dict[tuple[str, int, int], str] = {}


def fingerprint(path: Path) -> str:
    """A file's content hash, memoized by path, size and mtime (scenes are megabytes)."""
    st = path.stat()
    key = (str(path), st.st_size, st.st_mtime_ns)
    if key not in _fingerprints:
        _fingerprints[key] = file_hash(path)[:16]
    return _fingerprints[key]


def blend_path(root: Path, project: Project, slide: Slide) -> Path:
    rel = project.slide_blend(slide)
    if rel is None:
        raise XdsError("NO_SCENE_FILE", f"slide '{slide.id}' names no .blend and the project has none: "
                       "set `blend` in project.json", status=422)
    path = resolve_inside(root, rel)
    if not path.is_file():
        raise XdsError("MISSING_FILE", f"the scene file '{rel}' does not exist", status=422, path=rel)
    return path


Describe = Callable[[Path], dict[str, Any]]


def describe(root: Path, blend: Path, ask: Describe) -> dict[str, Any]:
    """What `blend` holds (see worker.py `info`), from `cache/scene/info-<hash>.json` or by
    asking Blender (`ask`)."""
    cache = root / SCENE_DIR / f"info-{fingerprint(blend)}-{renderer_version()}.json"
    if cache.is_file():
        try:
            return json.loads(cache.read_text())
        except ValueError:
            pass
    info = ask(blend)
    cache.parent.mkdir(parents=True, exist_ok=True)
    tmp = cache.with_name(f".{cache.name}.tmp")
    tmp.write_text(json.dumps(info))
    tmp.replace(cache)
    return info


def scene_info(info: dict[str, Any], name: str, blend: Path) -> dict[str, Any]:
    scene = next((s for s in info["scenes"] if s["name"] == name), None)
    if scene is None:
        raise XdsError("UNKNOWN_SCENE", f"{blend.name} has no scene '{name}' (it has: "
                       f"{', '.join(s['name'] for s in info['scenes'])})", status=422,
                       details={"scenes": [s["name"] for s in info["scenes"]]})
    if info.get("missing"):
        raise XdsError("MISSING_FILE", f"{blend.name} links files that do not exist: {', '.join(info['missing'])}",
                       status=422)
    return scene


def screens_used(info: dict[str, Any], name: str) -> list[str]:
    scene = next((s for s in info["scenes"] if s["name"] == name), None)
    return sorted(set((scene or {}).get("screens", {}).values()))


def slide_spec(root: Path, project: Project, slide: Slide, info: dict[str, Any], blend: Path,
               screen_pngs: dict[str, Path]) -> dict[str, Any]:
    """The render command's subject for one slide (worker.py `render`)."""
    scene = scene_info(info, slide.scene, blend)
    pages = {}
    for sid in sorted(set(scene["screens"].values())):
        screen = project.screen(sid)
        if screen is None:
            objs = [o for o, s in scene["screens"].items() if s == sid]
            raise XdsError("UNKNOWN_SCREEN", f"scene '{slide.scene}': {', '.join(objs)} shows screen '{sid}', "
                           "which the project does not have", status=422)
        pages[sid] = {"png": str(screen_pngs[sid]), "orientation": screen.orientation or "portrait"}
    return {"file": str(blend), "scene": slide.scene, "width": project.format.width,
            "height": project.format.height, "screens": pages, "libraries": info.get("libraries", [])}


def quality(name: str, spec: dict[str, Any] | None = None) -> dict[str, Any]:
    """`preview`: EEVEE at most PREVIEW_MAX_SIDE px, for while the editor waits. `final`: the
    scene's own engine and settings at full size, for the canvas at rest, the audit and the
    export."""
    if name == "preview":
        side = max(spec["width"], spec["height"]) if spec else PREVIEW_MAX_SIDE
        return {"preview": True, "scale": round(min(1.0, PREVIEW_MAX_SIDE / side), 4)}
    if name == "final":
        return {"preview": False, "scale": 1.0}
    raise XdsError("BAD_REQUEST", f"unknown scene quality '{name}' (preview or final)", status=422)


def scene_key(spec: dict[str, Any], q: dict[str, Any]) -> str:
    """Everything the render depends on, files by content."""
    doc = {
        "file": fingerprint(Path(spec["file"])),
        "libraries": sorted(fingerprint(Path(p)) for p in spec.get("libraries", []) if Path(p).is_file()),
        "scene": spec["scene"], "width": spec["width"], "height": spec["height"],
        "screens": {sid: {"png": fingerprint(Path(s["png"])), "orientation": s["orientation"]}
                    for sid, s in spec["screens"].items()},
        "quality": q, "renderer": renderer_version(),
    }
    return hashlib.sha256(json.dumps(doc, sort_keys=True).encode()).hexdigest()[:24]


def scene_files(root: Path, key: str) -> tuple[Path, Path]:
    base = root / SCENE_DIR / key
    return base.with_suffix(".png"), base.with_suffix(".json")


def cached(root: Path, key: str) -> dict[str, Any] | None:
    png, meta = scene_files(root, key)
    if png.is_file() and meta.is_file():
        try:
            return json.loads(meta.read_text())
        except ValueError:
            return None
    return None
