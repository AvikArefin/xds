"""3D models: inspect GLB files, convert .gltf to .glb, normalize them, and prepare one for a
project's Blender scene (`prepare`; `xds scene add-model` imports it).

Inspection uses the standard library only: it reads the GLB header and JSON chunk (never the
binary chunk), so it works on Draco- and Meshopt-compressed files too. Everything it reports
comes from the glTF JSON:

- **bounds**: each mesh primitive's `POSITION` accessor `min`/`max`, transformed by the node's
  world matrix (all 8 corners), unioned over the default scene;
- **triangles**: index (or vertex) counts per primitive, per node instance;
- **parts**: every named node, with its parent, pivot (= local translation) and joint limits from
  `extras.xds.limits` (also accepted: `extras["xds.limits"]`, or either as a JSON string);
- **clips**: animations with durations (the largest sampler input `max`); unnamed clips are named
  `animation_<i>`;
- **screens**: nodes with a mesh whose name (before any `.suffix`) ends in "screen"
  (`Screen`, `Screen.001`, `CoverScreen`), with the aspect ratio of their world bounds and the
  closest device preset resized to that aspect.

Conversion (`prepare`, `inspect` of a .gltf) shells out to `npx --no-install gltf-transform copy`.
Collada (.dae) is not accepted: Blender, the scene renderer, dropped it in version 5.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parent.parent  # where node_modules lives

# What the scene renderer's glTF importer (Blender 5.2's io_scene_gltf2) decodes. AVIF and
# KHR_texture_basisu (KTX2) textures are not among them.
SUPPORTED_EXTENSIONS = {
    "KHR_draco_mesh_compression", "EXT_meshopt_compression", "KHR_meshopt_compression",
    "KHR_mesh_quantization", "KHR_texture_transform", "KHR_materials_unlit",
    "KHR_materials_emissive_strength", "KHR_materials_clearcoat", "KHR_materials_ior",
    "KHR_materials_sheen", "KHR_materials_specular", "KHR_materials_transmission",
    "KHR_materials_volume", "KHR_materials_iridescence", "KHR_materials_anisotropy",
    "KHR_materials_dispersion", "KHR_materials_variants", "KHR_lights_punctual",
    "KHR_animation_pointer", "EXT_texture_webp", "EXT_mesh_gpu_instancing",
}

MAX_BYTES = 20 * 1024 * 1024
MAX_TRIANGLES = 500_000
ASPECT_TOLERANCE = 0.02
_COMPONENT_MAX = {5120: 127, 5121: 255, 5122: 32767, 5123: 65535}
_CACHE: dict[str, dict[str, Any]] = {}


class ModelError(ValueError):
    pass


# --- reading the glTF JSON -------------------------------------------------------------------

def read_gltf_json(path: Path) -> dict[str, Any]:
    """The glTF JSON of a .glb (header + first chunk) or a .gltf file."""
    data = path.read_bytes()
    if path.suffix.lower() == ".gltf":
        try:
            return json.loads(data)
        except json.JSONDecodeError as e:
            raise ModelError(f"not valid glTF JSON: {e}") from e
    if len(data) < 20:
        raise ModelError("file too short to be a GLB")
    magic, version, length = struct.unpack_from("<4sII", data, 0)
    if magic != b"glTF":
        raise ModelError("not a GLB file (bad magic)")
    if version != 2:
        raise ModelError(f"GLB container version {version}; only glTF 2.0 is supported")
    chunk_len, chunk_type = struct.unpack_from("<I4s", data, 12)
    if chunk_type != b"JSON":
        raise ModelError("the first GLB chunk is not JSON")
    try:
        return json.loads(data[20:20 + chunk_len])
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise ModelError(f"GLB JSON chunk does not parse: {e}") from e


# --- matrices (row-major 4×4 lists) ----------------------------------------------------------

def _matmul(a: list[list[float]], b: list[list[float]]) -> list[list[float]]:
    return [[sum(a[i][k] * b[k][j] for k in range(4)) for j in range(4)] for i in range(4)]


def _identity() -> list[list[float]]:
    return [[1.0 if i == j else 0.0 for j in range(4)] for i in range(4)]


def local_matrix(node: dict[str, Any]) -> list[list[float]]:
    if "matrix" in node:  # column-major in glTF
        m = node["matrix"]
        return [[m[c * 4 + r] for c in range(4)] for r in range(4)]
    tx, ty, tz = node.get("translation", [0, 0, 0])
    x, y, z, w = node.get("rotation", [0, 0, 0, 1])
    sx, sy, sz = node.get("scale", [1, 1, 1])
    r = [[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
         [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
         [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]]
    return [[r[0][0] * sx, r[0][1] * sy, r[0][2] * sz, tx],
            [r[1][0] * sx, r[1][1] * sy, r[1][2] * sz, ty],
            [r[2][0] * sx, r[2][1] * sy, r[2][2] * sz, tz],
            [0.0, 0.0, 0.0, 1.0]]


def _transform_box(m: list[list[float]], lo: list[float], hi: list[float]
                   ) -> tuple[list[float], list[float]]:
    pts = [[m[i][0] * x + m[i][1] * y + m[i][2] * z + m[i][3] for i in range(3)]
           for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]
    return ([min(p[i] for p in pts) for i in range(3)], [max(p[i] for p in pts) for i in range(3)])


class Bounds:
    def __init__(self) -> None:
        self.min = [math.inf] * 3
        self.max = [-math.inf] * 3

    def add(self, lo: list[float], hi: list[float]) -> None:
        self.min = [min(a, b) for a, b in zip(self.min, lo)]
        self.max = [max(a, b) for a, b in zip(self.max, hi)]

    @property
    def empty(self) -> bool:
        return self.min[0] == math.inf

    @property
    def size(self) -> list[float]:
        return [0.0] * 3 if self.empty else [b - a for a, b in zip(self.min, self.max)]

    def to_json(self) -> dict[str, Any] | None:
        if self.empty:
            return None
        r = lambda v: [round(x, 6) for x in v]  # noqa: E731
        center = [(a + b) / 2 for a, b in zip(self.min, self.max)]
        return {"min": r(self.min), "max": r(self.max), "size": r(self.size), "center": r(center)}


# --- inspection ------------------------------------------------------------------------------

def _position_box(doc: dict[str, Any], acc_index: int) -> tuple[list[float], list[float]] | None:
    acc = doc.get("accessors", [])[acc_index]
    lo, hi = acc.get("min"), acc.get("max")
    if not lo or not hi or len(lo) < 3:
        return None
    if acc.get("normalized") and acc.get("componentType") in _COMPONENT_MAX:
        d = _COMPONENT_MAX[acc["componentType"]]
        lo, hi = [max(v / d, -1.0) for v in lo], [v / d for v in hi]
    return list(lo[:3]), list(hi[:3])


def _primitive_triangles(doc: dict[str, Any], prim: dict[str, Any]) -> int:
    accessors = doc.get("accessors", [])
    if "indices" in prim:
        count = accessors[prim["indices"]].get("count", 0)
    elif "POSITION" in prim.get("attributes", {}):
        count = accessors[prim["attributes"]["POSITION"]].get("count", 0)
    else:
        return 0
    mode = prim.get("mode", 4)
    return count // 3 if mode == 4 else max(count - 2, 0) if mode in (5, 6) else 0


def _limits(node: dict[str, Any]) -> dict[str, list[float]] | None:
    extras = node.get("extras") or {}
    raw = None
    if isinstance(extras.get("xds"), dict):
        raw = extras["xds"].get("limits")
    raw = raw if raw is not None else extras.get("xds.limits")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            return None
    if not isinstance(raw, dict):
        return None
    out = {}
    for k, v in raw.items():
        if re.fullmatch(r"(rotate|move)[XYZ]", k) and isinstance(v, list) and len(v) == 2:
            out[k] = [float(v[0]), float(v[1])]
    return out or None


def is_screen_name(name: str | None) -> bool:
    return bool(name) and name.split(".")[0].lower().endswith("screen")  # type: ignore[union-attr]


def screen_aspect(size: list[float]) -> tuple[float, float]:
    """(width, height) of a flat screen from its world extents. The screen may lean about the X
    axis (a laptop lid, a phone lying flat): width is the x extent and height spans y and z
    together. A screen facing ±X (the thinnest axis is x) is z wide instead."""
    ex, ey, ez = size
    if min(range(3), key=lambda i: size[i]) == 0:
        return ez, math.hypot(ey, ex)
    return ex, math.hypot(ey, ez)


def recommend_screen(aspect: float) -> dict[str, Any]:
    """The device preset closest in aspect, with its height adjusted to match exactly."""
    from .screens import DEVICES

    name, dev = min(DEVICES.items(), key=lambda kv: abs(math.log(
        (kv[1]["width"] / kv[1]["height"]) / aspect)))
    return {"device": name, "width": dev["width"], "height": round(dev["width"] / aspect),
            "scale": dev["scale"]}


def inspect_json(doc: dict[str, Any], *, file_size: int = 0) -> dict[str, Any]:
    """Inspect parsed glTF JSON. Never raises: problems become `errors` (→ ok: false)."""
    errors: list[str] = []
    version = str((doc.get("asset") or {}).get("version", ""))
    if not version.startswith("2."):
        errors.append(f"asset.version is {version or 'missing'}; glTF 2.0 is required")
    required = list(doc.get("extensionsRequired") or [])
    used = list(doc.get("extensionsUsed") or [])
    unsupported_required = [e for e in required if e not in SUPPORTED_EXTENSIONS]
    unsupported_optional = [e for e in used if e not in SUPPORTED_EXTENSIONS and e not in required]
    if unsupported_required:
        errors.append("required extensions the scene renderer (Blender) can't load: "
                      + ", ".join(unsupported_required))

    nodes = doc.get("nodes") or []
    meshes = doc.get("meshes") or []
    scenes = doc.get("scenes") or []
    if scenes:
        roots = scenes[doc.get("scene", 0)].get("nodes", []) if doc.get("scene", 0) < len(scenes) else []
    else:
        children = {c for n in nodes for c in n.get("children", [])}
        roots = [i for i in range(len(nodes)) if i not in children]

    bounds, triangles = Bounds(), 0
    parts: list[dict[str, Any]] = []
    screens: list[dict[str, Any]] = []

    def visit(i: int, parent_m: list[list[float]], parent: str | None, depth: int) -> None:
        nonlocal triangles
        if depth > 64 or i >= len(nodes):
            return
        node = nodes[i]
        local = local_matrix(node)
        world = _matmul(parent_m, local)
        name = node.get("name")
        mesh_bounds = Bounds()
        if "mesh" in node and node["mesh"] < len(meshes):
            for prim in meshes[node["mesh"]].get("primitives", []):
                triangles += _primitive_triangles(doc, prim)
                pos = prim.get("attributes", {}).get("POSITION")
                box = _position_box(doc, pos) if pos is not None else None
                if box:
                    mesh_bounds.add(*_transform_box(world, *box))
            if not mesh_bounds.empty:
                bounds.add(mesh_bounds.min, mesh_bounds.max)
        if name:
            part: dict[str, Any] = {
                "name": name, "parent": parent, "depth": depth,
                "pivot": [round(local[r][3], 6) for r in range(3)],
                "mesh": "mesh" in node}
            if limits := _limits(node):
                part["limits"] = limits
            parts.append(part)
            if "mesh" in node and is_screen_name(name) and not mesh_bounds.empty:
                w, h = screen_aspect(mesh_bounds.size)
                if w > 0 and h > 0:
                    has_uv = all("TEXCOORD_0" in prim.get("attributes", {})
                                 for prim in meshes[node["mesh"]].get("primitives", []))
                    screens.append({"name": name, "aspect": round(w / h, 4),
                                    "size": [round(w, 6), round(h, 6)], "uv": has_uv,
                                    "recommended": recommend_screen(w / h)})
        for c in node.get("children", []):
            visit(c, world, name or parent, depth + 1)

    for r in roots:
        visit(r, _identity(), None, 0)

    clips = []
    for i, anim in enumerate(doc.get("animations") or []):
        duration = 0.0
        for s in anim.get("samplers", []):
            acc = (doc.get("accessors") or [])[s.get("input", 0)]
            duration = max(duration, float((acc.get("max") or [0])[0]))
        clips.append({"name": anim.get("name") or f"animation_{i}", "duration": round(duration, 6)})

    result: dict[str, Any] = {
        "ok": not errors, "errors": errors, "version": version,
        "extensionsUsed": used, "extensionsRequired": required,
        "bounds": bounds.to_json(), "triangles": triangles, "bytes": file_size,
        "parts": parts, "clips": clips, "screens": screens, "warnings": [],
    }
    result["warnings"] = _warnings(result, bounds, unsupported_required, unsupported_optional)
    return result


def _warn(code: str, message: str, severity: str = "warn", **measured: Any) -> dict[str, Any]:
    return {"code": code, "severity": severity, "message": message, "measured": measured}


def _warnings(r: dict[str, Any], b: Bounds, bad_required: list[str],
              bad_optional: list[str]) -> list[dict[str, Any]]:
    out = []
    if bad_required:
        out.append(_warn("MODEL_UNSUPPORTED_EXTENSION", "Required extensions the scene renderer can't "
                         f"load: {', '.join(bad_required)}. Re-export without them.", "error",
                         extensions=bad_required))
    if bad_optional:
        out.append(_warn("MODEL_UNSUPPORTED_EXTENSION", "Optional extensions that will be "
                         f"ignored: {', '.join(bad_optional)}.", extensions=bad_optional))
    if not b.empty:
        size = b.size
        largest = max(size)
        if largest < 0.01 or largest > 10:
            out.append(_warn("MODEL_UNITS_SUSPECT", f"The model is {largest:.4g} m at its largest; "
                             "models should be in real-world meters (1 cm – 10 m). Check the "
                             "export units.", largest=round(largest, 6)))
        if abs(b.min[1]) > max(0.002, 0.02 * size[1]):
            out.append(_warn("MODEL_NOT_GROUNDED", f"The lowest point is at y = {b.min[1]:.4g} m, "
                             "not on the floor (y = 0). Put the origin at the bottom center.",
                             minY=round(b.min[1], 6)))
        cx, cz = (b.min[0] + b.max[0]) / 2, (b.min[2] + b.max[2]) / 2
        if max(abs(cx), abs(cz)) > max(0.005, 0.1 * max(size[0], size[2])):
            out.append(_warn("MODEL_OFF_CENTER", f"The footprint center is at x = {cx:.4g}, "
                             f"z = {cz:.4g} m, not at the origin. Center the origin under the "
                             "model.", centerX=round(cx, 6), centerZ=round(cz, 6)))
    heavy = r["bytes"] > MAX_BYTES or r["triangles"] > MAX_TRIANGLES
    for scr in r["screens"]:
        if not scr.get("uv", True):
            out.append(_warn("MODEL_SCREEN_NO_UV", f"Screen mesh '{scr['name']}' has no UVs "
                             "(TEXCOORD_0), so a screen texture can't be mapped onto it; "
                             "unwrap it to fill 0–1 and re-export."))
    if heavy:
        out.append(_warn("MODEL_HEAVY", f"{r['bytes'] / 1e6:.1f} MB, {r['triangles']:,} triangles; "
                         "keep models ≤ 20 MB and ≤ 500k triangles (decimate, compress textures, "
                         "or use `gltf-transform optimize`).", bytes=r["bytes"],
                         triangles=r["triangles"]))
    names = [p["name"] for p in r["parts"]]
    dupes = sorted({n for n in names if names.count(n) > 1})
    if dupes:
        out.append(_warn("MODEL_DUPLICATE_PART_NAMES", f"Duplicate node names: {', '.join(dupes)}. "
                         "Parts must have unique names to be posed.", names=dupes))
    return out


def file_sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inspect_glb(path: Path) -> dict[str, Any]:
    """Inspect a .glb (cached in-process by file hash)."""
    key = file_sha(path)
    if key not in _CACHE:
        try:
            doc = read_gltf_json(path)
        except ModelError as e:
            _CACHE[key] = {"ok": False, "errors": [str(e)], "parts": [], "clips": [],
                           "screens": [], "warnings": [], "bounds": None, "triangles": 0,
                           "bytes": path.stat().st_size}
        else:
            _CACHE[key] = inspect_json(doc, file_size=path.stat().st_size)
    return json.loads(json.dumps(_CACHE[key]))  # a copy callers may modify


def inspect(path: Path) -> dict[str, Any]:
    """`xds model inspect`: steps 0–2 (convert if needed, inspect, warn); changes nothing."""
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix == ".glb":
        return {"file": str(path), **inspect_glb(path)}
    with tempfile.TemporaryDirectory() as tmp:
        glb, notes = convert(path, Path(tmp) / "model.glb")
        result = inspect_glb(glb)
        result["warnings"] = notes + result["warnings"]
        result["converted"] = suffix
        return {"file": str(path), **result}


# --- conversion ------------------------------------------------------------------------------

def convert(src: Path, out: Path) -> tuple[Path, list[dict[str, Any]]]:
    """Convert a .gltf file into `out` (.glb) (a .glb is copied). Returns the path and any warnings."""
    from .project import XdsError

    suffix = src.suffix.lower()
    if suffix == ".glb":
        shutil.copyfile(src, out)
        return out, []
    if suffix == ".gltf":
        return _convert_gltf(src, out), []
    if suffix == ".dae":
        raise XdsError("MODEL_FORMAT", f"'{src.name}': Collada (.dae) can't be imported: the scene renderer is "
                       "Blender, and Blender 5 dropped Collada. Export glTF (.glb) from the source tool "
                       "(Blender 4.x still imports .dae and exports .glb).", status=422)
    raise XdsError("MODEL_FORMAT", f"'{src.name}': models must be .glb or .gltf", status=422)


def _convert_gltf(src: Path, out: Path) -> Path:
    from .project import XdsError

    cmd = ["npx", "--no-install", "gltf-transform", "copy", str(src.resolve()), str(out.resolve())]
    proc = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, timeout=300)
    if proc.returncode != 0 or not out.exists():
        raise XdsError("MODEL_CONVERT_FAILED", f"gltf-transform copy failed: "
                       f"{(proc.stderr or proc.stdout).strip()[-800:]}", status=422)
    return out


def _gltf_dependencies(src: Path) -> list[Path]:
    """The .bin and texture files a .gltf references by relative URI."""
    try:
        doc = json.loads(src.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    from urllib.parse import unquote

    uris = [b.get("uri") for b in doc.get("buffers", [])] + [i.get("uri") for i in doc.get("images", [])]
    return [src.parent / unquote(u) for u in uris
            if u and not u.startswith("data:") and (src.parent / unquote(u)).is_file()]


# --- normalizing ----------------------------------------------------------------------------

# Rotation (quaternion x, y, z, w) that turns a model whose front faces `key` to face +Z.
_H = math.sqrt(0.5)
FRONTS: dict[str, list[float]] = {
    "+z": [0.0, 0.0, 0.0, 1.0],
    "-z": [0.0, 1.0, 0.0, 0.0],  # 180° about Y
    "+x": [0.0, -_H, 0.0, _H],   # −90° about Y
    "-x": [0.0, _H, 0.0, _H],    # +90° about Y
    "+y": [_H, 0.0, 0.0, _H],    # +90° about X: a model lying on its back
    "-y": [-_H, 0.0, 0.0, _H],   # −90° about X: a model lying on its face
}


def _read_glb(data: bytes) -> tuple[dict[str, Any], bytes | None]:
    if len(data) < 20 or data[:4] != b"glTF":
        raise ModelError("not a GLB file (bad magic)")
    json_len, json_type = struct.unpack_from("<I4s", data, 12)
    if json_type != b"JSON":
        raise ModelError("the first GLB chunk is not JSON")
    doc = json.loads(data[20:20 + json_len])
    off = 20 + json_len
    binary = None
    if off + 8 <= len(data):
        bin_len, bin_type = struct.unpack_from("<I4s", data, off)
        if bin_type == b"BIN\x00":
            binary = data[off + 8:off + 8 + bin_len]
    return doc, binary


def _write_glb(doc: dict[str, Any], binary: bytes | None) -> bytes:
    js = json.dumps(doc, separators=(",", ":")).encode()
    js += b" " * (-len(js) % 4)
    chunks = struct.pack("<I4s", len(js), b"JSON") + js
    if binary is not None:
        b = binary + b"\x00" * (-len(binary) % 4)
        chunks += struct.pack("<I4s", len(b), b"BIN\x00") + b
    return struct.pack("<4sII", b"glTF", 2, 12 + len(chunks)) + chunks


def normalize(src: Path, dst: Path, *, front: str | None = None, height: float | None = None,
              scale: float | None = None) -> dict[str, Any]:
    """Bring a GLB to the conventions without Blender: turn its front to +Z (`front` names the
    axis it faces now), scale it to `height` meters (or by `scale`), and put its origin at the
    bottom center, resting on the floor. The scene's roots are wrapped in one unnamed node that
    carries the transform; meshes, materials, parts and clips are untouched."""
    from .project import XdsError

    if front is not None and front not in FRONTS:
        raise XdsError("USAGE", f"--front must be one of {', '.join(FRONTS)}", status=2)
    if height is not None and scale is not None:
        raise XdsError("USAGE", "Give --height or --scale, not both.", status=2)
    if (height is not None and height <= 0) or (scale is not None and scale <= 0):
        raise XdsError("USAGE", "--height and --scale must be positive.", status=2)
    try:
        doc, binary = _read_glb(Path(src).read_bytes())
    except (ModelError, ValueError) as e:
        raise XdsError("MODEL_INVALID", f"can't normalize '{src}': {e}", status=422) from e
    before = inspect_json(doc)["bounds"]

    scenes = doc.setdefault("scenes", [{"nodes": []}])
    si = doc.get("scene", 0) if doc.get("scene", 0) < len(scenes) else 0
    nodes = doc.setdefault("nodes", [])
    wrapper: dict[str, Any] = {"children": list(scenes[si].get("nodes", [])),
                               "rotation": FRONTS[front or "+z"]}
    nodes.append(wrapper)
    scenes[si]["nodes"] = [len(nodes) - 1]

    turned = inspect_json(doc)["bounds"]
    if turned is None:
        raise XdsError("MODEL_INVALID", f"'{src}' has no geometry to normalize", status=422)
    k = scale if scale is not None else (height / turned["size"][1] if height is not None else 1.0)
    cx, cz = turned["center"][0], turned["center"][2]
    wrapper["translation"] = [-k * cx, -k * turned["min"][1], -k * cz]
    if k != 1.0:
        wrapper["scale"] = [k, k, k]
    if wrapper["rotation"] == FRONTS["+z"]:
        del wrapper["rotation"]
    Path(dst).write_bytes(_write_glb(doc, binary))
    after = inspect_json(doc)["bounds"]
    return {"front": front or "+z", "scale": round(k, 6), "before": before, "after": after}


# --- into a project ---------------------------------------------------------------------------

def prepare(root: Path, file: Path, *, id: str, front: str | None = None, height: float | None = None,
            scale: float | None = None, replace: bool = False) -> dict[str, Any]:
    """Convert (a .gltf), normalize (`front`/`height`/`scale`) and inspect a model, and copy it to
    assets/models/<id>.glb, where `xds scene add-model` imports it from into a Blender scene."""
    from .project import XdsError

    root, file = Path(root).resolve(), Path(file).expanduser().resolve()
    if not file.is_file():
        raise XdsError("MISSING_FILE", f"'{file}' does not exist", status=404)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", id):
        raise XdsError("INVALID_ID", f"'{id}' is not a valid id (letters, digits, _ . -)", status=422)
    dest = root / "assets" / "models" / f"{id}.glb"
    if dest.exists() and not replace:
        raise XdsError("MODEL_EXISTS", f"assets/models/{id}.glb already exists; pass --replace to swap it "
                       "(scenes that imported it keep their copy until you import it again)", status=409)
    dest.parent.mkdir(parents=True, exist_ok=True)
    normalized = None
    with tempfile.TemporaryDirectory() as tmp:
        glb, notes = convert(file, Path(tmp) / f"{id}.glb")
        if front is not None or height is not None or scale is not None:
            normalized = normalize(glb, glb, front=front, height=height, scale=scale)
        info = inspect_glb(glb)
        if not info["ok"]:
            raise XdsError("MODEL_INVALID", "; ".join(info["errors"]), status=422, details=info["warnings"])
        shutil.copyfile(glb, dest)
    source = _keep_source(root, file, id) if file.suffix.lower() == ".gltf" else None
    return {"id": id, "path": dest, "asset": dest.relative_to(root).as_posix(), "source": source,
            "converted": file.suffix.lower() != ".glb", "normalized": normalized,
            "warnings": notes + info["warnings"], "inspection": info}


def _keep_source(root: Path, file: Path, id: str) -> str | None:
    """Copy an original .gltf (with its .bin and textures) into sources/<id>/."""
    sources = root / "sources"
    if sources.resolve() in file.parents:
        return file.relative_to(root).as_posix()
    target = sources / id
    target.mkdir(parents=True, exist_ok=True)
    files = [file] + (_gltf_dependencies(file) if file.suffix.lower() == ".gltf" else [])
    for f in files:
        rel = f.relative_to(file.parent) if file.parent in f.parents or f.parent == file.parent \
            else Path(f.name)
        (target / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(f, target / rel)
    return (target / file.name).relative_to(root).as_posix()
