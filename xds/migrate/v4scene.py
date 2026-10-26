"""v4 → v5: the 3D settings of a v4 project become its scene.blend (m0005, scene.md §7).

v4 described each slide's scene in project.json (render nodes, the lighting look, the backdrop,
the camera, the render settings) and rebuilt it in Blender for every render. v5 renders a
.blend that Blender owns. `build` turns the v4 settings into that file, once, with the same
code v4 rendered with (`xds/blender/legacy/build.py`): a Blender scene per slide that looks as
the slide did.

`specs` reads the raw v4 document (the v4 schema classes are gone): each slide's resolved
backdrop and lighting, its camera, and its visible render nodes with their objects, poses,
places, parts, animation frame and screen meshes, models as absolute paths.
"""

from __future__ import annotations

import json
import re
import tempfile
from pathlib import Path
from typing import Any

from ..models import merge_variant, orientation_of
from ..project import XdsError, resolve_asset

BUILDER = Path(__file__).resolve().parent.parent / "blender" / "legacy" / "build.py"
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
_LIBRARY_MODEL = re.compile(r"^xds:models/([^/]+)/model\.glb$")


def _color(doc: dict[str, Any], value: Any, what: str) -> str | None:
    if value is None:
        return None
    if isinstance(value, str) and _HEX.match(value):
        return value.lower()
    for c in (doc.get("brand") or {}).get("colors") or []:
        if c.get("name") == value:
            return str(c["hex"]).lower()
    raise XdsError("UNKNOWN_COLOR", f"{what} '{value}' is not a brand color or #rrggbb", status=422)


def _variant(node: dict[str, Any], orientation: str) -> dict[str, Any]:
    patch = (node.get("variants") or {}).get(orientation)
    if not patch:
        return node
    return merge_variant(node, {k: v for k, v in patch.items() if k in ("data", "hidden", "name")})


def render_nodes(doc: dict[str, Any], slide: dict[str, Any]) -> list[dict[str, Any]]:
    """The visible render nodes a slide showed: its master's (unless left off), then its own."""
    fmt = doc.get("format") or {}
    orientation = orientation_of(fmt.get("width", 1080), fmt.get("height", 1350))
    master = (doc.get("master") or {}).get("nodes") or []
    shown = slide.get("master")
    if shown is False:
        master = []
    elif isinstance(shown, list):
        master = [n for n in master if n.get("id") not in shown]
    nodes = [_variant(n, orientation) for n in [*master, *(slide.get("nodes") or [])]]
    return [n for n in nodes if n.get("layer") == "render" and not n.get("hidden")]


def _pose(catalog: dict[str, Any] | None, override: dict[str, Any] | None) -> dict[str, list[float]]:
    defaults = {"position": [0, 0, 0], "rotation": [0, 0, 0], "scale": [1, 1, 1]}
    out = {}
    for k, d in defaults.items():
        v = (override or {}).get(k)
        out[k] = list(v if v is not None else (catalog or {}).get(k, d))
    return out


def slide_spec(root: Path, doc: dict[str, Any], slide: dict[str, Any]) -> dict[str, Any]:
    sid = slide.get("id", "?")
    backdrop = {"kind": "solid", "shadow": None, "floor": None, **(doc.get("backdrop") or {})}
    backdrop.update({k: v for k, v in (slide.get("backdrop") or {}).items() if v is not None})
    if not backdrop.get("color"):
        raise XdsError("MIGRATION_UNRESOLVED", f"slide '{sid}' has no backdrop color", status=422)
    lighting = dict(doc.get("lighting") or {})
    lighting.update({k: v for k, v in (slide.get("lighting") or {}).items() if v is not None})
    objects_by_id = {o.get("id"): o for o in doc.get("objects") or []}
    assets = {a.get("id"): a for a in doc.get("assets") or []}
    materials = {m.get("id"): m for m in doc.get("materials") or []}

    objects = []
    for node in render_nodes(doc, slide):
        data = node.get("data") or {}
        obj = objects_by_id.get(data.get("object"))
        if obj is None:
            raise XdsError("UNKNOWN_OBJECT", f"render node '{node.get('id')}': no object '{data.get('object')}'",
                           status=422)
        item: dict[str, Any] = {"node": node["id"], "name": node.get("name") or obj.get("name") or obj["id"],
                                "object": obj["id"], "kind": obj.get("kind", "model"),
                                "pose": _pose(obj.get("pose"), data.get("pose"))}
        if data.get("place"):
            item["place"] = {"x": 50, "y": 55, "height": 40, **data["place"]}
        if item["kind"] == "model":
            asset = assets.get(obj.get("asset"))
            if asset is None:
                raise XdsError("UNKNOWN_ASSET", f"object '{obj['id']}': no asset '{obj.get('asset')}'", status=422)
            lib = _LIBRARY_MODEL.match(asset.get("path", ""))
            if lib:
                from .. import library

                item["library"] = str(library.blend(lib.group(1)))
            else:
                path = resolve_asset(root, asset["path"])
                if not path.is_file():
                    raise XdsError("MISSING_FILE", f"model '{asset['path']}' does not exist", status=422)
                item["path"] = str(path)
            for k in ("parts", "animation", "screens"):
                if data.get(k):
                    item[k] = data[k]
        else:
            item["params"] = dict(obj.get("params") or {})
            mat = materials.get(obj.get("material"))
            if mat is not None:
                item["material"] = {"name": mat.get("name"), "color": mat.get("color", "#c8c8c8"),
                                    "metalness": mat.get("metalness", 0), "roughness": mat.get("roughness", 0.5)}
        objects.append(item)

    fmt = doc.get("format") or {}
    return {
        "width": fmt.get("width"),
        "height": fmt.get("height"),
        "backdrop": {"kind": backdrop["kind"], "color": _color(doc, backdrop["color"], f"slide '{sid}': backdrop"),
                     "floor": _color(doc, backdrop.get("floor"), f"slide '{sid}': backdrop floor"),
                     "shadow": backdrop.get("shadow") is not False},
        "lighting": {**lighting, "tint": _color(doc, lighting.get("tint"), f"slide '{sid}': lighting tint")},
        "camera": slide.get("camera"),
        "objects": objects,
    }


def build(root: Path, doc: dict[str, Any], out: Path) -> list[dict[str, Any]]:
    """Write `out`, a .blend with one Blender scene per slide of the v4 document `doc`; returns
    what each scene got ({name, objects, screens})."""
    from ..render3d import run_blender

    render = doc.get("render") or {}
    job = {"out": str(out), "samples": render.get("samples", 128), "denoise": render.get("denoise", True),
           "slides": [{"name": s["id"], "spec": slide_spec(root, doc, s)} for s in doc.get("slides") or []]}
    with tempfile.TemporaryDirectory(prefix="xds-migrate-") as tmp:
        job_file = Path(tmp) / "job.json"
        job_file.write_text(json.dumps(job), encoding="utf-8")
        lines = run_blender(BUILDER, [str(job_file)])
    done = next((m for m in lines if m.get("ok")), None)
    if done is None or not out.is_file():
        raise XdsError("BLENDER_FAILED", "Blender did not write the scene file", status=500)
    return done["scenes"]
