"""A slide's scene, as Blender needs it, and the cache key of its render (architecture §4).

`slide_spec` turns a slide into the spec `xds/blender/worker.py` renders: canvas size, the
resolved backdrop and lighting, the camera, and the visible render nodes with absolute file
paths (models, screen textures). Text, images and ornaments are not in it: the browser draws
those over the scene, so editing a headline never re-renders the 3D.

`scene_key` hashes exactly what the render depends on: the spec with every file replaced by its
content hash, the quality, and the renderer's own code. Renders live in `cache/scene/` under
that key, independent of the source hash, so a slide whose scene did not change reuses its
render across edits, formats with the same size, and commands.
"""

from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from .models import Project, RenderNode, Slide
from .project import XdsError, file_hash, resolve_asset

SCENE_DIR = Path("cache") / "scene"
RENDERER = Path(__file__).parent / "blender"
PREVIEW_MAX_SIDE = 800  # px: previews render at most this large, then scale up on the canvas


@lru_cache(maxsize=1)
def renderer_version() -> str:
    """Changes whenever the renderer's code does, so old renders are never served."""
    h = hashlib.sha256()
    for name in ("worker.py", "framing.py", "looks.py"):
        h.update((RENDERER / name).read_bytes())
    return h.hexdigest()[:12]


_fingerprints: dict[tuple[str, int, int], str] = {}


def fingerprint(path: Path) -> str:
    """A file's content hash, memoized by path, size and mtime (models are megabytes)."""
    st = path.stat()
    key = (str(path), st.st_size, st.st_mtime_ns)
    if key not in _fingerprints:
        _fingerprints[key] = file_hash(path)[:16]
    return _fingerprints[key]


def resolve_pose(catalog: Any, override: Any) -> dict[str, list[float]]:
    """A render node's pose over its object's catalog pose, field by field (as the editor does)."""
    out = {}
    for k in ("position", "rotation", "scale"):
        v = getattr(override, k, None) if override is not None and k in override.model_fields_set else None
        out[k] = list(v if v is not None else getattr(catalog, k))
    return out


def render_nodes(project: Project, slide: Slide) -> list[RenderNode]:
    return [n for n in project.effective_nodes(slide) if isinstance(n, RenderNode) and not n.hidden]


def screens_used(project: Project, slide: Slide) -> list[str]:
    return sorted({sid for n in render_nodes(project, slide) for sid in (n.data.screens or {}).values()
                   if project.screen(sid) is not None})


def slide_spec(root: Path, project: Project, slide: Slide, screen_pngs: dict[str, Path]) -> dict[str, Any]:
    """The scene of one slide (xds space; see worker.py). `screen_pngs` maps the slide's screen ids
    to their rendered textures (`screens.ensure`)."""
    backdrop = project.slide_backdrop(slide)
    lighting = project.slide_lighting(slide)

    def color(value: str | None, what: str) -> str | None:
        if value is None:
            return None
        hex_ = project.color_hex(value)
        if hex_ is None:
            raise XdsError("UNKNOWN_COLOR", f"slide '{slide.id}': {what} '{value}' is not a brand color "
                           "or #rrggbb", status=422)
        return hex_

    objects = []
    for node in render_nodes(project, slide):
        obj = project.object(node.data.object)
        if obj is None:
            raise XdsError("UNKNOWN_OBJECT", f"render node '{node.id}': no object '{node.data.object}'",
                           status=422)
        item: dict[str, Any] = {"node": node.id, "object": obj.id, "kind": obj.kind,
                                "pose": resolve_pose(obj.pose, node.data.pose)}
        if node.data.place is not None:
            item["place"] = node.data.place.model_dump()
        if obj.kind == "model":
            asset = project.asset(obj.asset or "")
            if asset is None:
                raise XdsError("UNKNOWN_ASSET", f"object '{obj.id}': no asset '{obj.asset}'", status=422)
            path = resolve_asset(root, asset.path)
            if not path.is_file():
                raise XdsError("MISSING_FILE", f"model '{asset.path}' does not exist", status=422)
            item["path"] = str(path)
            item["mtime"] = fingerprint(path)
            if node.data.parts:
                item["parts"] = {k: v.model_dump(exclude_none=True) for k, v in node.data.parts.items()}
            if node.data.animation:
                item["animation"] = node.data.animation.model_dump()
            shown = {}
            for mesh, sid in (node.data.screens or {}).items():
                screen = project.screen(sid)
                if screen is None or sid not in screen_pngs:
                    continue
                shown[mesh] = {"png": str(screen_pngs[sid]), "orientation": screen.orientation or "portrait"}
            if shown:
                item["screens"] = shown
        else:
            item["params"] = dict(obj.params or {})
            mat = next((m for m in project.materials if m.id == obj.material), None)
            if mat is not None:
                item["material"] = {"color": mat.color, "metalness": mat.metalness, "roughness": mat.roughness}
        objects.append(item)

    return {
        "width": project.format.width,
        "height": project.format.height,
        "backdrop": {"kind": backdrop.kind, "color": color(backdrop.color, "backdrop color"),
                     "floor": color(backdrop.floor, "backdrop floor"),
                     "shadow": backdrop.shadow is not False},
        "lighting": {"look": lighting.look, "angle": lighting.angle, "elevation": lighting.elevation,
                     "brightness": lighting.brightness, "tint": color(lighting.tint, "lighting tint")},
        "camera": slide.camera.model_dump(exclude_none=True) if slide.camera else None,
        "objects": objects,
    }


def needs_render(spec: dict[str, Any]) -> bool:
    """A flat backdrop with nothing in front of it is just its color: no render at all."""
    return bool(spec["objects"]) or spec["backdrop"]["kind"] != "solid"


def quality(name: str, project: Project | None = None, spec: dict[str, Any] | None = None) -> dict[str, Any]:
    """`preview`: EEVEE at most PREVIEW_MAX_SIDE px, for while you edit. `final`: Cycles at full
    size with the project's samples, for the canvas at rest, the audit and the export."""
    if name == "preview":
        side = max(spec["width"], spec["height"]) if spec else PREVIEW_MAX_SIDE
        return {"engine": "eevee", "samples": 16, "scale": round(min(1.0, PREVIEW_MAX_SIDE / side), 4)}
    if name == "final":
        settings = project.render if project and project.render else None
        return {"engine": "cycles", "scale": 1.0, "samples": settings.samples if settings else 128,
                "denoise": settings.denoise if settings else True}
    raise XdsError("BAD_REQUEST", f"unknown scene quality '{name}' (preview or final)", status=422)


def scene_key(spec: dict[str, Any], q: dict[str, Any]) -> str:
    """Everything the render depends on, files by content."""
    doc = json.loads(json.dumps(spec))
    for o in doc["objects"]:
        o.pop("path", None)  # `mtime` holds the model's content hash
        for s in (o.get("screens") or {}).values():
            s["png"] = fingerprint(Path(s["png"]))
    doc["quality"] = q
    doc["renderer"] = renderer_version()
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


def flat_meta(spec: dict[str, Any]) -> dict[str, Any]:
    """The meta of a scene that needs no render (a solid backdrop, no objects)."""
    return {"width": spec["width"], "height": spec["height"], "engine": "none", "scale": 1.0,
            "seconds": 0.0, "camera": None, "nodes": {}, "floor": None}
