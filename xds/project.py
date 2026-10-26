"""Load, check, hash, save and watch a project directory.

The gate: every load, save, audit and export validates `project.json` with the Pydantic models
and then checks references between its parts (roles, assets, screens, colors, paths, the
scene files).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from .models import (
    SCHEMA_VERSION,
    VARIANT_KEYS,
    Finding,
    ImageNode,
    Project,
    ShapeData,
    TypeNode,
    apply_variant,
    now,
)

# The knobs each ornament reads from `ShapeData.params` (apps/studio/src/stage/shapes.tsx draws them).
SHAPE_PARAMS: dict[str, tuple[str, ...]] = {
    "star-4": ("points", "inner"), "star-8": ("points", "inner"), "sparkle": ("points", "inner"),
    "ring": (), "rings": ("count", "spread", "angle"), "lens": ("count",), "ellipse": (),
    "rect": ("radius",), "line": ("angle",), "plus": (), "arc": ("angle", "sweep"), "grid": ("count",),
}

PROJECT_FILE = "project.json"
SOURCE_DIRS = ("screens", "assets", "fonts")
SCENES_DIR = "scenes"  # a slide's own .blend lives here; the project's is at the root
HASH_LENGTH = 16
RESOURCES = Path(__file__).parent / "resources"

# The gate's codes (design-rules §4.7). Always errors; an exception can't waive them.
STRUCTURAL_RULES = frozenset({
    "INVALID_JSON", "SCHEMA_INVALID", "MIGRATION_NEEDED", "PATH_ESCAPE", "PATH_LOCATION",
    "MISSING_FILE", "UNKNOWN_FORMAT", "UNKNOWN_FONT", "UNKNOWN_COLOR", "UNKNOWN_ROLE",
    "UNKNOWN_ASSET", "UNKNOWN_SCREEN", "UNKNOWN_RULE", "UNKNOWN_THRESHOLD", "NOT_WAIVABLE",
    "SCENE_FILE", "NO_SCENE_FILE", "UNKNOWN_SCENE", "STACK_ANCHOR", "STACK_CYCLE", "VARIANT_INVALID",
})


class XdsError(Exception):
    """An error with a stable code. The API maps it to `{ ok: false, error }`."""

    def __init__(self, code: str, message: str, *, status: int = 400, path: str | None = None,
                 details: Any = None):
        super().__init__(message)
        self.code, self.message, self.status, self.path, self.details = (
            code, message, status, path, details)

    def to_json(self) -> dict[str, Any]:
        err: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.path is not None:
            err["path"] = self.path
        if self.details is not None:
            err["details"] = self.details
        return err


# --- paths -----------------------------------------------------------------------------------

def resolve_inside(root: Path, rel: str) -> Path:
    """Resolve a project-relative path, refusing anything that leaves the project."""
    if not rel or rel.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", rel) or ".." in Path(rel).parts:
        raise XdsError("PATH_ESCAPE", f"'{rel}' must be a project-relative path without '..'",
                       status=400, path=rel)
    root = root.resolve()
    target = (root / rel).resolve()
    if target != root and root not in target.parents:
        raise XdsError("PATH_ESCAPE", f"'{rel}' resolves outside the project", status=400, path=rel)
    return target


def resolve_asset(root: Path, rel: str) -> Path:
    """Resolve an asset path: `xds:` paths name a file in the xds library (see library.py),
    anything else is project-relative."""
    from . import library

    return library.resolve(rel) if library.is_library_path(rel) else resolve_inside(root, rel)


# --- hashing ---------------------------------------------------------------------------------

def source_files(root: Path) -> list[Path]:
    """The files the source hash covers: project.json, screens/, assets/, fonts/, and the scene
    files (`*.blend` at the root and in scenes/; Blender's `.blend1` backups are not sources)."""
    files = [root / PROJECT_FILE] if (root / PROJECT_FILE).exists() else []
    for d in SOURCE_DIRS:
        base = root / d
        if base.is_dir():
            files += [p for p in base.rglob("*") if p.is_file() and not p.name.startswith(".")]
    files += [p for p in root.glob("*.blend") if p.is_file()]
    if (root / SCENES_DIR).is_dir():
        files += [p for p in (root / SCENES_DIR).rglob("*.blend") if p.is_file() and not p.name.startswith(".")]
    return sorted(files, key=lambda p: p.relative_to(root).as_posix())


_hashes: dict[tuple[str, int, int], str] = {}


def file_hash(path: Path) -> str:
    """sha256 of a file, memoized by path, size and mtime (scene files are megabytes)."""
    st = path.stat()
    key = (str(path), st.st_size, st.st_mtime_ns)
    if key not in _hashes:
        _hashes[key] = _sha256(path)
    return _hashes[key]


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def library_refs(raw: Any) -> list[str]:
    """`xds:path:sha256` for every library file (logo, model, font) that project.json references,
    so editing a shipped file invalidates the renders that use it."""
    from . import library

    found: set[str] = set()

    def walk(v: Any) -> None:
        if isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)
        elif isinstance(v, str) and library.is_library_path(v):
            found.add(v)

    walk(raw)
    out = []
    for rel in sorted(found):
        try:
            path = library.resolve(rel)
        except XdsError:
            continue
        if path.is_file():
            out.append(f"{rel}:{file_hash(path)}")
    return out


def _raw_or_none(root: Path) -> Any:
    try:
        return json.loads((root / PROJECT_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def source_hash(root: Path) -> str:
    """sha256 over `path:sha256` lines of every source file, sorted by path, plus the library
    files project.json references (dataflow §8)."""
    lines = [f"{p.relative_to(root).as_posix()}:{file_hash(p)}" for p in source_files(root)]
    lines += library_refs(_raw_or_none(root))
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()[:HASH_LENGTH]


def scene_hash(root: Path) -> str:
    """Hash of what the slides' scenes are drawn from besides project.json: the scene files and
    the screen pages. The editor re-renders the scene when it changes (Blender saved a file)."""
    files = [p for p in source_files(root) if p.suffix == ".blend" or p.relative_to(root).parts[0] == "screens"]
    lines = [f"{p.relative_to(root).as_posix()}:{file_hash(p)}" for p in files]
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()[:HASH_LENGTH]


def project_file_hash(root: Path) -> str:
    """Hash of project.json alone; a save's `baseHash` is compared against this."""
    p = root / PROJECT_FILE
    return file_hash(p)[:HASH_LENGTH] if p.exists() else ""


# --- loading ---------------------------------------------------------------------------------

def _json_path(loc: tuple[Any, ...], raw: Any) -> str:
    """Turn a Pydantic error location into a JSON path over the raw document (camelCase)."""
    parts: list[str] = []
    for item in loc:
        if isinstance(item, int):
            parts.append(f"[{item}]")
        elif item in ("image", "type", "render", "frame", "free") and parts:
            continue  # discriminated-union tags, not keys
        else:
            parts.append(("." if parts else "") + str(item))
    return "".join(parts) or "$"


def schema_findings(err: ValidationError, raw: Any) -> list[Finding]:
    out = []
    for e in err.errors(include_url=False):
        path = _json_path(e["loc"], raw)
        out.append(Finding(rule="SCHEMA_INVALID", family="check", severity="error",
                           path=path, message=f"{path}: {e['msg']}",
                           fix="Correct the value to match the schema (docs/data-models.md)."))
    return out


@dataclass
class Loaded:
    root: Path
    raw: dict[str, Any] | None
    project: Project | None
    hash: str  # source hash (all source files)
    file_hash: str  # project.json only (the save guard)
    findings: list[Finding] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.project is not None and not any(f.severity == "error" for f in self.findings)

    def require(self) -> Project:
        """The validated project, or an XdsError listing the gate's findings."""
        if not self.ok or self.project is None:
            raise XdsError("CHECK_FAILED", f"{len(self.findings)} structural problem(s) in "
                           f"{self.root}", status=422,
                           details=[f.model_dump(mode="json", by_alias=True, exclude_none=True)
                                    for f in self.findings])
        return self.project


def find_root(path: str | Path) -> Path:
    root = Path(path).expanduser().resolve()
    if root.is_file() and root.name == PROJECT_FILE:
        root = root.parent
    if not (root / PROJECT_FILE).exists():
        raise XdsError("NOT_A_PROJECT", f"no {PROJECT_FILE} in {root}", status=404)
    return root


def read_raw(root: Path) -> dict[str, Any]:
    try:
        return json.loads((root / PROJECT_FILE).read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise XdsError("INVALID_JSON", f"project.json is not valid JSON: {e}", status=422) from e


def load(path: str | Path, *, deep: bool = True) -> Loaded:
    """Read and validate a project. Never raises for content problems: they become findings.

    `deep` also runs the checks that open other files (GLB models, screens).
    """
    root = find_root(path)
    shash, fhash = source_hash(root), project_file_hash(root)
    try:
        raw = read_raw(root)
    except XdsError as e:
        return Loaded(root, None, None, shash, fhash, [Finding(
            rule="INVALID_JSON", family="check", severity="error", message=e.message)])

    version = raw.get("schemaVersion") if isinstance(raw, dict) else None
    if version != SCHEMA_VERSION:
        return Loaded(root, raw, None, shash, fhash, [Finding(
            rule="MIGRATION_NEEDED", family="check", severity="error", path="schemaVersion",
            message=f"schemaVersion is {version!r}; this XDS reads {SCHEMA_VERSION}.",
            fix=f"Run `xds migrate {root}`.")])
    try:
        project = Project.model_validate(raw)
    except ValidationError as e:
        return Loaded(root, raw, None, shash, fhash, schema_findings(e, raw))

    return Loaded(root, raw, project, shash, fhash, check_references(root, project, deep=deep))


# --- reference checks ------------------------------------------------------------------------

def _f(rule: str, path: str, message: str, fix: str = "", nodes: list[str] | None = None,
       slide_id: str | None = None, severity: str = "error") -> Finding:
    return Finding(rule=rule, family="check", severity=severity, path=path, message=message,  # type: ignore[arg-type]
                   fix=fix, nodes=nodes or [], slide_id=slide_id)


def check_references(root: Path, p: Project, *, deep: bool = True) -> list[Finding]:
    """Every cross-reference and file in the project. Structural: always errors, never waivable."""
    from . import formats

    out: list[Finding] = []
    colors = {c.name for c in p.brand.colors}
    families = {f.family for f in p.fonts}
    assets = {a.id: a for a in p.assets}

    def color(token: str | None, path: str, **kw: Any) -> None:
        if token is not None and token not in colors:
            out.append(_f("UNKNOWN_COLOR", path, f"'{token}' is not a brand color.",
                          f"Use one of: {', '.join(sorted(colors))}.", **kw))

    def file(rel: str, path: str, under: str | None = None) -> Path | None:
        library = under in ("assets", "fonts") and rel.startswith("xds:")
        try:
            target = resolve_asset(root, rel) if library else resolve_inside(root, rel)
        except XdsError as e:
            out.append(_f("PATH_ESCAPE", path, e.message))
            return None
        if under and not library and not rel.replace("\\", "/").startswith(under + "/"):
            out.append(_f("PATH_LOCATION", path, f"'{rel}' must be under {under}/."))
        if not target.exists():
            out.append(_f("MISSING_FILE", path, f"'{rel}' does not exist."
                          + ((" Run `xds fonts fetch` to download it into the font library."
                              if under == "fonts" else
                              " That file ships with xds; reinstall xds.") if library else "")))
            return None
        return target

    if p.format.preset and p.format.preset not in formats.CATALOG:
        out.append(_f("UNKNOWN_FORMAT", "format.preset", f"'{p.format.preset}' is not a format preset.",
                      f"Use one of: {', '.join(formats.CATALOG)} (or omit it for a custom size)."))

    for name, role in p.brand.typography.items():
        if role.font not in families:
            out.append(_f("UNKNOWN_FONT", f"brand.typography.{name}.font",
                          f"Role '{name}' uses font '{role.font}', which has no file in `fonts`.",
                          "Register the font (`xds fonts fetch`) or pick a registered family."))
        color(role.color, f"brand.typography.{name}.color")

    for i, f in enumerate(p.fonts):
        file(f.path, f"fonts[{i}].path", "fonts")
    for i, a in enumerate(p.assets):
        file(a.path, f"assets[{i}].path", "assets")
    for i, s in enumerate(p.screens):
        file(s.path, f"screens[{i}].path", "screens")
    def blend(rel: str, path: str, **kw: Any) -> None:
        if not rel.lower().endswith(".blend"):
            out.append(_f("SCENE_FILE", path, f"'{rel}' is not a .blend file.", **kw))
            return
        try:
            target = resolve_inside(root, rel)
        except XdsError as e:
            out.append(_f("PATH_ESCAPE", path, e.message, **kw))
            return
        if not target.is_file():
            out.append(_f("MISSING_FILE", path, f"The scene file '{rel}' does not exist.",
                          "Point it at the project's .blend (`xds scene list` shows what it holds).", **kw))

    if p.blend:
        blend(p.blend, "blend")
    for si, slide in enumerate(p.slides):
        if slide.blend:
            blend(slide.blend, f"slides[{si}].blend", slide_id=slide.id)
        elif not p.blend:
            out.append(_f("NO_SCENE_FILE", f"slides[{si}].scene",
                          f"Slide '{slide.id}' names scene '{slide.scene}' but no .blend holds it.",
                          "Set `blend` on the project (or on the slide).", slide_id=slide.id))
    out += _check_scenes(root, p)

    from .audit import registry  # rule names, for exceptions and rules overrides

    known_rules = registry.rule_names()
    structural = STRUCTURAL_RULES

    def exceptions(excs: list[Any] | None, path: str, **kw: Any) -> None:
        for j, e in enumerate(excs or []):
            if e.rule in structural:
                out.append(_f("NOT_WAIVABLE", f"{path}[{j}].rule",
                              f"'{e.rule}' is structural and can't be waived.", **kw))
            elif known_rules and e.rule not in known_rules:
                out.append(_f("UNKNOWN_RULE", f"{path}[{j}].rule", f"No audit rule '{e.rule}'.",
                              "See `xds rules` for the names.", **kw))

    if p.rules:
        for key in p.rules.off:
            if known_rules and key not in known_rules:
                out.append(_f("UNKNOWN_RULE", "rules.off", f"No audit rule '{key}'."))
        known_keys = registry.threshold_keys()
        for key in p.rules.set:
            if known_keys and key not in known_keys:
                out.append(_f("UNKNOWN_THRESHOLD", f"rules.set.{key}", f"No threshold '{key}'.",
                              "See `xds rules --json` for the names."))

    scopes: list[tuple[str, Any, list[Any]]] = [(f"slides[{si}]", s, s.nodes) for si, s in enumerate(p.slides)]
    if p.master and p.master.nodes:
        # master nodes (data-models §2.11): checked like a slide's; they relate to each other only
        scopes.append(("master", None, p.master.nodes))
        out += _check_layout(p.master.nodes, "master", None, None)
    for sp, slide, nodes in scopes:
        out += _check_variants(nodes, sp, slide.id if slide is not None else None)
        if slide is not None:
            out += _check_layout(slide.nodes, sp, slide.id, slide.groups)
            exceptions(slide.exceptions, f"{sp}.exceptions", slide_id=slide.id)
        for ni, node in enumerate(nodes):
            np_ = f"{sp}.nodes[{ni}]"
            kw = {"nodes": [node.id], "slide_id": slide.id if slide is not None else None}
            exceptions(node.exceptions, f"{np_}.exceptions", **kw)
            if isinstance(node, TypeNode):
                if node.data.role not in p.brand.typography:
                    out.append(_f("UNKNOWN_ROLE", f"{np_}.data.role",
                                  f"'{node.data.role}' is not a type role.",
                                  "Declare it under brand.typography (with a level).", **kw))
                color(node.data.color, f"{np_}.data.color", **kw)
            elif isinstance(node, ImageNode) and isinstance(node.data, ShapeData):
                d = node.data
                if d.stroke is not None:
                    color(d.stroke.color, f"{np_}.data.stroke.color", **kw)
                if d.fill is not None and d.fill != "none":
                    color(d.fill, f"{np_}.data.fill", **kw)
                if d.fill == "none" and d.stroke is None:
                    out.append(_f("SHAPE_INVISIBLE", f"{np_}.data",
                                  f"Shape '{node.id}' has no fill and no stroke: nothing is drawn.",
                                  "Give it a stroke (width in u) or a fill token.", severity="warn", **kw))
                known = SHAPE_PARAMS.get(d.shape, ())
                for key in d.params or {}:
                    if key not in known:
                        out.append(_f("SHAPE_PARAM_UNKNOWN", f"{np_}.data.params.{key}",
                                      f"'{d.shape}' has no knob '{key}'.",
                                      f"Its knobs: {', '.join(known) or '(none)'}.", severity="warn", **kw))
            elif isinstance(node, ImageNode):
                a = assets.get(node.data.asset)
                if a is None or a.kind not in ("image", "svg"):
                    out.append(_f("UNKNOWN_ASSET", f"{np_}.data.asset",
                                  f"'{node.data.asset}' is not an image or svg asset.", **kw))

    return out


def _check_scenes(root: Path, p: Project) -> list[Finding]:
    """Each slide's scene and the screens it shows, against what Blender last reported about the
    .blend (`scene.describe`'s cache). Without that report (the file was never rendered in this
    version) the render checks it instead: the gate never starts Blender."""
    from .scene import SCENE_DIR, fingerprint, renderer_version

    out: list[Finding] = []
    screens = {s.id for s in p.screens}
    infos: dict[Path, Any] = {}
    for si, slide in enumerate(p.slides):
        rel = p.slide_blend(slide)
        if rel is None:
            continue
        try:
            path = resolve_inside(root, rel)
        except XdsError:
            continue
        if not path.is_file():
            continue
        if path not in infos:
            cache = root / SCENE_DIR / f"info-{fingerprint(path)}-{renderer_version()}.json"
            try:
                infos[path] = json.loads(cache.read_text()) if cache.is_file() else None
            except ValueError:
                infos[path] = None
        info = infos[path]
        if info is None:
            continue
        scene = next((s for s in info["scenes"] if s["name"] == slide.scene), None)
        if scene is None:
            out.append(_f("UNKNOWN_SCENE", f"slides[{si}].scene", f"{rel} has no scene '{slide.scene}'.",
                          f"Its scenes: {', '.join(s['name'] for s in info['scenes'])}.", slide_id=slide.id))
            continue
        for obj, sid in scene["screens"].items():
            if sid not in screens:
                out.append(_f("UNKNOWN_SCREEN", f"slides[{si}].scene",
                              f"In scene '{slide.scene}', object '{obj}' shows screen '{sid}', which the "
                              "project does not have.",
                              "Add it with `xds screen add`, or change the object's xds_screen property "
                              "in Blender.", slide_id=slide.id))
    return out


def _check_variants(nodes: list[Any], sp: str, slide_id: str | None) -> list[Finding]:
    """Every orientation variant (data-models §2.5c) must merge into a valid node: unknown keys,
    bad values and keys a variant may not change (`id`, `layer`, `variants`) are VARIANT_INVALID."""
    out: list[Finding] = []
    for ni, node in enumerate(nodes):
        for orientation, patch in (node.variants or {}).items():
            vp = f"{sp}.nodes[{ni}].variants.{orientation}"
            kw = {"nodes": [node.id], "slide_id": slide_id}
            bad = sorted(k for k in patch if k not in VARIANT_KEYS)
            if bad:
                out.append(_f("VARIANT_INVALID", f"{vp}.{bad[0]}",
                              f"A variant can't set '{bad[0]}'.",
                              f"A variant overrides {', '.join(VARIANT_KEYS)} only.", **kw))
                continue
            try:
                apply_variant(node, orientation)
            except ValidationError as e:
                first = e.errors()[0] if e.errors() else {}
                # the union's tag sits first in the location ("type", "data", "size"): drop it
                loc = ".".join(str(x) for x in list(first.get("loc", ()))[1:])
                out.append(_f("VARIANT_INVALID", f"{vp}.{loc}" if loc else vp,
                              f"The {orientation} variant of '{node.id}' does not make a valid node: "
                              f"{first.get('msg', 'invalid')}.",
                              "Give the variant the same shape as the node's own fields.", **kw))
    return out


def _check_layout(nodes: list[Any], sp: str, slide_id: str | None, groups: dict[str, Any] | None) -> list[Finding]:
    """Layout relations (data-models §2.5a): stack and align anchors are 2D nodes on the same
    slide (STACK_ANCHOR, ALIGN_TARGET), they don't loop (STACK_CYCLE), a node doesn't both stack
    and align on one axis (LAYOUT_CONFLICT), and `layout.group` names one of the slide's groups
    (GROUP_UNKNOWN). Master nodes (`sp == "master"`) relate to master nodes only."""
    out: list[Finding] = []
    by_id = {n.id: n for n in nodes}
    two_d = (TypeNode, ImageNode)
    where = "in the master" if slide_id is None else "on this slide"
    # every relation that makes `a` depend on `b`, for the cycle check
    edges: dict[str, set[str]] = {}
    for ni, node in enumerate(nodes):
        layout = node.layout
        stack = layout.stack if layout else None
        stack_path = f"{sp}.nodes[{ni}].layout.stack"
        kw = {"nodes": [node.id], "slide_id": slide_id}
        candidates = ", ".join(n.id for n in nodes if n.id != node.id and isinstance(n, two_d)) or "(none)"

        def bad_target(target_id: str) -> str | None:
            target = by_id.get(target_id)
            if target is node:
                return "is itself"
            if target is None:
                return f"is not {where}"
            if not isinstance(target, two_d):
                return f"is a {target.layer} node"
            return None

        if stack is not None:
            key = "below" if stack.below else "above" if stack.above else "rightOf" if stack.right_of else "leftOf"
            why = bad_target(stack.anchor)
            if why:
                out.append(_f("STACK_ANCHOR", f"{stack_path}.{key}",
                              f"'{node.id}' stacks {key} '{stack.anchor}', which {why}.",
                              f"Anchor it to a text or image node {where}: {candidates}.", **kw))
            else:
                edges.setdefault(node.id, set()).add(stack.anchor)
        if layout and layout.align:
            for ai, al in enumerate(layout.align):
                why = bad_target(al.node)
                if why:
                    out.append(_f("ALIGN_TARGET", f"{sp}.nodes[{ni}].layout.align[{ai}].node",
                                  f"'{node.id}' aligns its {al.edge} with '{al.node}', which {why}.",
                                  f"Align it with a text or image node {where}: {candidates}.", **kw))
                    continue
                edges.setdefault(node.id, set()).add(al.node)
                if stack is not None:
                    axis = "x" if al.edge in ("left", "center", "right") else "y"
                    if axis == stack.axis:
                        out.append(_f("LAYOUT_CONFLICT", f"{sp}.nodes[{ni}].layout.align[{ai}]",
                                      f"'{node.id}' both stacks and aligns on the {axis} axis; the stack wins.",
                                      "Keep one: remove the align on that axis, or the stack.", **kw))
        if layout and layout.group and layout.group not in (groups or {}):
            names = ", ".join(sorted(groups or {})) or "(none declared)"
            what = "the master has no groups" if slide_id is None else "this slide does not declare"
            out.append(_f("GROUP_UNKNOWN", f"{sp}.nodes[{ni}].layout.group",
                          f"'{node.id}' joins group '{layout.group}', which {what}.",
                          f"Declare it in the slide's `groups`, or pick one of: {names}.", **kw))
    reported: set[frozenset[str]] = set()
    for start in edges:
        path, cur = [start], start
        while True:
            nexts = edges.get(cur)
            if not nexts:
                break
            cur = min(nexts)
            if cur in path:
                cycle = path[path.index(cur):]
                key = frozenset(cycle)
                if key not in reported:
                    reported.add(key)
                    out.append(_f("STACK_CYCLE", f"{sp}.nodes", "Related blocks anchor to each other in a "
                                  f"circle: {' → '.join(cycle + [cur])}.",
                                  "Give one of them a fixed position: remove its stack or align and set its box.",
                                  nodes=cycle, slide_id=slide_id))
                break
            path.append(cur)
    return out


# --- saving ----------------------------------------------------------------------------------

def dumps(doc: dict[str, Any]) -> str:
    return json.dumps(doc, indent=2, ensure_ascii=False) + "\n"


def write_atomic(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def save(path: str | Path, doc: dict[str, Any], base_hash: str | None) -> dict[str, Any]:
    """Validate, guard against outside changes, stamp `updatedAt`, and replace project.json.
    A big change (see `snapshots.big_change`) snapshots the current file first.

    Returns `{ hash, fileHash, snapshot? }`. Raises `XdsError` 422 (invalid) or 409 (`SAVE_CONFLICT`).
    """
    root = find_root(path)
    try:
        project = Project.model_validate(doc)
    except ValidationError as e:
        raise XdsError("VALIDATION_FAILED", "the project does not match the schema", status=422,
                       details=[f.model_dump(mode="json", by_alias=True, exclude_none=True)
                                for f in schema_findings(e, doc)]) from e
    current = project_file_hash(root)
    if base_hash is not None and base_hash != current:
        raise XdsError("SAVE_CONFLICT", "project.json changed on disk since it was loaded",
                       status=409, details={"hash": current})
    from . import snapshots

    snapshot = snapshots.before_save(root, _raw_or_none(root), doc)
    project.updated_at = now()
    write_atomic(root / PROJECT_FILE, dumps(project.to_json()))
    out = {"hash": source_hash(root), "fileHash": project_file_hash(root)}
    if snapshot:
        out["snapshot"] = snapshot
    return out


def write_project(root: Path, project: Project) -> None:
    """Write a project from Python code (CLI commands that register things)."""
    project.updated_at = now()
    write_atomic(root / PROJECT_FILE, dumps(project.to_json()))


# --- scaffolding -----------------------------------------------------------------------------

def init(path: str | Path, *, name: str | None = None, preset: str = "instagram-portrait",
         size: tuple[int, int] | None = None) -> Path:
    """Copy the content-neutral template and fill in the id, name and format (`size`: a custom
    width × height with no preset)."""
    from . import formats

    root = Path(path).expanduser().resolve()
    if (root / PROJECT_FILE).exists():
        raise XdsError("PROJECT_EXISTS", f"{root} already has a project.json", status=409)
    if preset not in formats.CATALOG:
        raise XdsError("UNKNOWN_FORMAT", f"'{preset}' is not a format preset", status=422)
    root.mkdir(parents=True, exist_ok=True)
    template = RESOURCES / "template"
    for src in template.rglob("*"):
        rel = src.relative_to(template)
        dst = root / rel
        if src.is_dir():
            dst.mkdir(parents=True, exist_ok=True)
        elif not dst.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
    for d in ("screens", "assets", "sources"):  # fonts come from the xds font library
        (root / d).mkdir(exist_ok=True)

    doc = json.loads((template / PROJECT_FILE).read_text())
    slug = re.sub(r"[^a-z0-9]+", "-", (name or root.name).lower()).strip("-") or "project"
    prof = formats.CATALOG[preset]
    fmt = ({"width": size[0], "height": size[1]} if size else
           {"preset": preset, "width": prof.width, "height": prof.height})
    doc.update(id=slug, name=name or root.name, format=fmt)
    stamp = now()
    project = Project.model_validate(doc)
    project.created_at = project.updated_at = stamp
    write_atomic(root / PROJECT_FILE, dumps(project.to_json()))
    return root


# --- watching --------------------------------------------------------------------------------

def is_source_path(root: Path, path: Path) -> bool:
    try:
        rel = path.resolve().relative_to(root.resolve())
    except ValueError:
        return False
    if not rel.parts or rel.name.endswith(".tmp"):
        return False
    if rel.suffix == ".blend":
        return len(rel.parts) == 1 or rel.parts[0] == SCENES_DIR
    return rel.as_posix() == PROJECT_FILE or rel.parts[0] in SOURCE_DIRS


async def watch(root: Path, stop: Any = None) -> AsyncIterator[str]:
    """Yield the new source hash whenever a source file changes on disk."""
    from watchfiles import awatch

    last = source_hash(root)
    async for changes in awatch(root, stop_event=stop, debounce=150, recursive=True):
        if not any(is_source_path(root, Path(p)) for _, p in changes):
            continue
        h = source_hash(root)
        if h != last:
            last = h
            yield h
