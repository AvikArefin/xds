"""v3 → v4: the scene renderer draws the backdrop; the ground layer and its designs are gone.

v3 painted the canvas with SVG ground designs behind a transparent 3D layer. v4 renders the 3D
in Blender together with what it stands in front of (`project.backdrop`, `Slide.backdrop`): a
flat color or a studio sweep. For each slide this step:

- removes every pattern background outright: any design other than the plain starters
  (`solid`, `grain-solid`, `sweep`, `spotlight`) is a pattern, and nothing of it carries over,
  not even its colors; a slide that showed only a pattern takes the project's backdrop. The
  report names each slide and the pattern it lost;
- takes the plain background a slide showed (its back full-canvas plain ground node, else the
  master's, else its first plain ground node) and carries its color over as the slide's
  backdrop: the design's color param named like a wall or base (`wall`, `base…`, `bg`,
  `background…`, `sky…`, `ash…`, `color`), else its first color param, with the node's value
  over the design's default. `sweep` and `spotlight` become a `sweep` backdrop, `solid` and
  `grain-solid` a `solid` one (the grain and the spotlight's glow don't carry over). The most
  common backdrop becomes the project's, the others slide overrides;
- removes every ground node (slides and master), the relations that anchored to one, and the
  flow groups left empty;
- drops `layerOrder` (the order is fixed: scene, images, type) and `lighting.shadow` (shadows
  are real now; `shadow: "none"` turns into `backdrop.shadow: false`);
- moves a text block's `data.stack` (the older place) into `layout.stack`, variants included;
- moves `designs/` into the migration backup.

A project none of whose slides shows a plain background is left unwritten (`MIGRATION_UNRESOLVED`): set
`project.backdrop` by hand rather than have the step invent one.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from .m0003_ground_paints_canvas import covers_canvas

_META = re.compile(r'<metadata id="xds-design">(.*?)</metadata>', re.S)
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
# the color params of the starters, for a design whose file is missing
STARTERS = {"solid": ["color"], "grain-solid": ["color"], "sweep": ["wall"], "spotlight": ["wall"],
            "vignette-dark": ["base"], "aurora": ["base", "accent"], "split-tone": ["top", "bottom"]}
SWEEPS = ("sweep", "spotlight")
# the backgrounds that are a color (or a sweep); every other design is a pattern and is removed
PLAIN = ("solid", "grain-solid", *SWEEPS)
PREFERRED = (r"wall", r"base", r"bg|background", r"sky", r"ash", r"color", r"paper", r"top")


def _color_params(svg: str | None, design: str) -> list[tuple[str, Any]]:
    """[(name, default)] of a design's color params, in manifest order."""
    if svg:
        m = _META.search(svg)
        try:
            params = json.loads(m.group(1)).get("params", []) if m else []
            return [(p["name"], p.get("default")) for p in params if p.get("type") == "color"]
        except (ValueError, KeyError, TypeError, AttributeError):
            return []
    return [(name, None) for name in STARTERS.get(design, [])]


def _pick(params: list[tuple[str, Any]]) -> tuple[str, Any] | None:
    for pattern in PREFERRED:
        for name, default in params:
            if re.search(pattern, name, re.I):
                return name, default
    return params[0] if params else None


def _design(node: dict[str, Any]) -> str:
    return (node.get("data") or {}).get("design", "")


def _backdrop_of(node: dict[str, Any], designs: dict[str, str], tokens: set[str]) -> tuple[dict[str, Any], str] | None:
    data = node.get("data") or {}
    design = data.get("design", "")
    choice = _pick(_color_params(designs.get(design), design))
    if choice is None:
        return None
    name, default = choice
    value = (data.get("values") or {}).get(name, default)
    if not isinstance(value, str) or not (value in tokens or _HEX.match(value)):
        return None
    kind = "sweep" if design in SWEEPS else "solid"
    return {"kind": kind, "color": value}, f"{design}.{name} = {value}"


def _drop_relations(node: dict[str, Any], gone: set[str]) -> list[str]:
    """Remove the node's relations that anchor to a removed node; returns what went."""
    dropped = []
    layout = node.get("layout")
    if isinstance(layout, dict):
        st = layout.get("stack")
        if isinstance(st, dict) and any(st.get(k) in gone for k in ("below", "above", "rightOf", "leftOf")):
            layout.pop("stack")
            dropped.append("stack")
        if isinstance(layout.get("align"), list):
            keep = [a for a in layout["align"] if a.get("node") not in gone]
            if len(keep) != len(layout["align"]):
                dropped.append("align")
                if keep:
                    layout["align"] = keep
                else:
                    layout.pop("align")
        if not layout:
            node.pop("layout")
    return dropped


def _move_stack(node: dict[str, Any]) -> bool:
    """data.stack → layout.stack (an existing layout.stack wins, as it did when both were set)."""
    data = node.get("data")
    if not isinstance(data, dict) or "stack" not in data:
        return False
    stack = data.pop("stack")
    layout = node.setdefault("layout", {})
    if isinstance(layout, dict) and "stack" not in layout and stack is not None:
        layout["stack"] = stack
    return True


def upgrade(doc: dict[str, Any], report: Any) -> dict[str, Any]:
    designs = dict(doc.pop("__designs", None) or {})
    files = getattr(report, "files", None)
    if files is None:
        report.files = files = {}
    for rel in [r for r in files if r.startswith("designs/")]:  # an earlier step's designs
        designs[Path(rel).stem] = files.pop(rel)
    tokens = {c.get("name") for c in (doc.get("brand") or {}).get("colors") or [] if isinstance(c, dict)}

    master = doc.get("master") if isinstance(doc.get("master"), dict) else None
    master_nodes = (master or {}).get("nodes") or []
    master_grounds = [n for n in master_nodes if n.get("layer") == "ground"]
    slides = doc.get("slides") or []

    def default_shadow_off(lighting: Any) -> bool:
        return isinstance(lighting, dict) and lighting.get("shadow") == "none"

    project_shadow_off = default_shadow_off(doc.get("lighting"))
    per_slide: dict[str, dict[str, Any] | None] = {}
    lost: list[str] = []
    patterns: list[str] = []
    for s in slides:
        sid = s.get("id", "?")
        nodes = s.get("nodes") or []
        own = [n for n in nodes if n.get("layer") == "ground"]
        shows_master = s.get("master") is not False and master_grounds
        if shows_master and isinstance(s.get("master"), list):
            shows_master = [n for n in master_grounds if n.get("id") not in s["master"]]
        shown = own + (list(shows_master) if shows_master else [])
        dropped = sorted({_design(n) for n in shown if _design(n) not in PLAIN})
        if dropped:
            patterns.append(f"{sid} ({', '.join(dropped)})")
        own = [n for n in own if _design(n) in PLAIN]
        shows_master = [n for n in (shows_master or []) if _design(n) in PLAIN]
        candidates = own + shows_master
        back = next((n for n in own if covers_canvas(n)), None) \
            or next((n for n in shows_master if covers_canvas(n)), None) \
            or (candidates[0] if candidates else None)
        found = _backdrop_of(back, designs, tokens) if back is not None else None
        if found:
            backdrop, how = found
            per_slide[sid] = backdrop
            if _design(back) != "solid":
                lost.append(f"{sid} ({how})")
        else:
            per_slide[sid] = None
            if back is not None:
                lost.append(f"{sid} (no color found in design '{(back.get('data') or {}).get('design')}')")

    colors = [json.dumps(b, sort_keys=True) for b in per_slide.values() if b]
    existing = doc.get("backdrop")
    if colors:
        common = json.loads(Counter(colors).most_common(1)[0][0])
    elif (isinstance(existing, dict) and isinstance(existing.get("kind"), str)
          and isinstance(existing.get("color"), str)
          and (existing["color"] in tokens or _HEX.match(existing["color"]))):
        common = dict(existing)
    else:
        report.unresolve("backdrop", "no slide has a plain background (solid or sweep) with a color to carry "
                         "over as the backdrop; pattern backgrounds are removed, not converted; set `backdrop` (e.g. {\"kind\": \"solid\", \"color\": \"<token>\"}) in project.json")
        return doc
    doc["backdrop"] = dict(common)
    if project_shadow_off:
        doc["backdrop"]["shadow"] = False

    gone = {n.get("id") for n in master_grounds} | {n.get("id") for s in slides for n in s.get("nodes") or []
                                                    if n.get("layer") == "ground"}
    removed = len(gone)
    released: list[str] = []
    moved = 0
    for scope_nodes in [master_nodes, *[s.get("nodes") or [] for s in slides]]:
        for n in scope_nodes:
            moved += _move_stack(n)
            for variant in (n.get("variants") or {}).values():
                if isinstance(variant, dict) and _move_stack(variant):
                    moved += 1
            if n.get("id") not in gone:
                if _drop_relations(n, gone):
                    released.append(n.get("id", "?"))
    if master is not None:
        master["nodes"] = [n for n in master_nodes if n.get("layer") != "ground"]

    for s in slides:
        sid = s.get("id", "?")
        s["nodes"] = [n for n in s.get("nodes") or [] if n.get("layer") != "ground"]
        own = per_slide.get(sid)
        override = {k: v for k, v in (own or {}).items() if common.get(k) != v}
        lighting = s.get("lighting")
        if default_shadow_off(lighting) and not project_shadow_off:
            override["shadow"] = False
        elif isinstance(lighting, dict) and lighting.get("shadow") not in (None, "none") and project_shadow_off:
            override["shadow"] = True
        if isinstance(lighting, dict):
            lighting.pop("shadow", None)
            if not lighting:
                s.pop("lighting")
        if override:
            s["backdrop"] = override
        if isinstance(s.get("groups"), dict):
            used = {n.get("layout", {}).get("group") for n in s["nodes"] if isinstance(n.get("layout"), dict)}
            s["groups"] = {k: v for k, v in s["groups"].items() if k in used}
            if not s["groups"]:
                s.pop("groups")
    if isinstance(doc.get("lighting"), dict):
        doc["lighting"].pop("shadow", None)

    order = doc.pop("layerOrder", None)
    if order and order != ["ground", "render", "image", "type"]:
        report.notes.append(f"layerOrder {order} dropped: the order is fixed now (scene, images, type)")
    for design in sorted(designs):
        report.retire.append(f"designs/{design}.svg")

    report.notes.append(f"backdrop: {common['kind']} {common['color']} (the most common slide background)")
    others = [f"{sid}: {b['kind']} {b['color']}" for sid, b in per_slide.items() if b and b != common]
    if others:
        report.notes.append("slide backdrops: " + "; ".join(others))
    if patterns:
        report.notes.append("pattern backgrounds removed (their slides show the backdrop): " + "; ".join(patterns))
    if lost:
        report.notes.append("these slides' backgrounds became a plain backdrop (grain and glow don't carry "
                            "over): " + "; ".join(lost))
    if removed:
        report.notes.append(f"{removed} ground node(s) removed; designs/ moved into the backup")
    if released:
        report.notes.append(f"relations to a removed background released on: {', '.join(sorted(set(released)))}")
    if moved:
        report.notes.append(f"{moved} data.stack moved into layout.stack")
    return doc
