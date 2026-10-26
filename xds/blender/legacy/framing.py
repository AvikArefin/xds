"""Auto-camera and per-object placement math of v4 (only the v4→v5 migration uses it, scene.md
§7), in plain Python.

The renderer (`worker.py`, inside Blender) and the tests both import this module, so it uses
nothing but the standard library. Everything here is in **xds space**: Y up, the floor is
y = 0, +Z faces the default camera (the glTF convention). The worker converts to Blender's Z-up
space only when it writes objects and the camera.

`frame` camera: the caller gives the subject as a cloud of world points (the corners of every
visible mesh's bounding box) and says where it should appear: center at (x, y) % of the canvas,
height = `height` % of the canvas height, viewed from yaw/pitch with a vertical fov. We

  1. look at the center of the points' bounding box from direction (yaw, pitch),
  2. start from the distance at which the bounding sphere fills `height`, then refine it so the
     projected points span exactly `height` (perspective makes size ∝ 1/distance),
  3. shift the projection (a shift lens) so the projected bounds' center lands on (x, y). The
     camera never moves sideways, so the perspective is the same wherever the subject sits.

`place`: one object's projected bounds put at (x, y) % with a height of `height` %, under a
camera that is already set. The object is scaled about its own center and moved on the plane
through the camera target that faces the camera, so several placed objects share one
perspective, like products photographed side by side.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable, Iterable, Sequence

Vec3 = tuple[float, float, float]

FRAME_DEFAULTS = {"x": 50.0, "y": 55.0, "height": 55.0, "yaw": 25.0, "pitch": 12.0, "fov": 30.0}
PLACE_DEFAULTS = {"x": 50.0, "y": 55.0, "height": 40.0}
MAX_PITCH = 89.0


# --- vectors ---------------------------------------------------------------------------------

def add(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def sub(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def scale(a: Vec3, s: float) -> Vec3:
    return (a[0] * s, a[1] * s, a[2] * s)


def dot(a: Vec3, b: Vec3) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def cross(a: Vec3, b: Vec3) -> Vec3:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def length(a: Vec3) -> float:
    return math.sqrt(dot(a, a))


def normalize(a: Vec3) -> Vec3:
    n = length(a) or 1.0
    return (a[0] / n, a[1] / n, a[2] / n)


# --- bounds ----------------------------------------------------------------------------------

@dataclass
class Bounds:
    min: Vec3
    max: Vec3

    @property
    def center(self) -> Vec3:
        return tuple((self.min[i] + self.max[i]) / 2 for i in range(3))  # type: ignore[return-value]

    @property
    def size(self) -> Vec3:
        return tuple(self.max[i] - self.min[i] for i in range(3))  # type: ignore[return-value]

    @property
    def radius(self) -> float:
        """Half the box's diagonal: the sphere around it."""
        return length(self.size) / 2

    def corners(self) -> list[Vec3]:
        return [(x, y, z) for x in (self.min[0], self.max[0]) for y in (self.min[1], self.max[1])
                for z in (self.min[2], self.max[2])]


def bounds_of(points: Iterable[Vec3]) -> Bounds | None:
    pts = list(points)
    if not pts:
        return None
    return Bounds(tuple(min(p[i] for p in pts) for i in range(3)),  # type: ignore[arg-type]
                  tuple(max(p[i] for p in pts) for i in range(3)))  # type: ignore[arg-type]


# --- the camera ------------------------------------------------------------------------------

def resolve_camera(camera: dict | None) -> dict:
    """The slide's camera with every default filled in (`mode` "frame" when absent)."""
    if camera and camera.get("mode") == "free":
        return {"mode": "free", "position": tuple(camera["position"]), "target": tuple(camera["target"]),
                "fov": float(camera["fov"])}
    out = {"mode": "frame", **FRAME_DEFAULTS}
    for k in FRAME_DEFAULTS:
        if camera and camera.get(k) is not None:
            out[k] = float(camera[k])
    return out


def resolve_place(place: dict | None) -> dict:
    out = dict(PLACE_DEFAULTS)
    for k in PLACE_DEFAULTS:
        if place and place.get(k) is not None:
            out[k] = float(place[k])
    return out


def yaw_pitch_to_direction(yaw: float, pitch: float) -> Vec3:
    """Unit vector from the subject toward the camera. yaw 0 / pitch 0 looks from +Z; +yaw is
    from the right (+X), +pitch from above."""
    p = math.radians(max(-MAX_PITCH, min(MAX_PITCH, pitch)))
    y = math.radians(yaw)
    return (math.sin(y) * math.cos(p), math.sin(p), math.cos(y) * math.cos(p))


def direction_to_yaw_pitch(d: Vec3) -> tuple[float, float]:
    x, y, z = normalize(d)
    return math.degrees(math.atan2(x, z)), math.degrees(math.asin(max(-1.0, min(1.0, y))))


@dataclass
class LookCamera:
    """A look-at perspective camera (up = +Y) with a projection shift.

    `offset` is the shift as a fraction of the view (x right, y down), the same numbers three.js
    takes as `setViewOffset(W, H, ox * W, oy * H, W, H)`: the image content moves by
    (−ox·W, −oy·H) px.
    """

    position: Vec3
    target: Vec3
    fov: float  # vertical, degrees
    aspect: float  # width / height
    offset: tuple[float, float] = (0.0, 0.0)
    near: float = 0.01
    far: float = 1000.0

    def basis(self) -> tuple[Vec3, Vec3, Vec3]:
        """(right, up, forward) unit vectors."""
        f = normalize(sub(self.target, self.position))
        r = cross(f, (0.0, 1.0, 0.0))
        if length(r) < 1e-9:
            r = (1.0, 0.0, 0.0)
        r = normalize(r)
        return r, cross(r, f), f

    def ndc(self, p: Vec3) -> tuple[float, float, float]:
        """NDC x, y in [-1, 1] (before the shift) and the view depth (> 0 in front)."""
        r, u, f = self.basis()
        v = sub(p, self.position)
        depth = dot(v, f)
        t = math.tan(math.radians(self.fov) / 2)
        d = max(depth, 1e-9)
        return dot(v, r) / (d * t * self.aspect), dot(v, u) / (d * t), depth

    def to_px(self, p: Vec3, width: float, height: float) -> tuple[float, float]:
        """Where a world point lands on the canvas, px (y down), the shift included."""
        x, y, _ = self.ndc(p)
        return ((x + 1) / 2 - self.offset[0]) * width, ((1 - y) / 2 - self.offset[1]) * height

    def ray(self, px: float, py: float, width: float, height: float) -> tuple[Vec3, Vec3]:
        """The world ray (origin, unit direction) through a canvas pixel."""
        nx = 2 * (px / width + self.offset[0]) - 1
        ny = 1 - 2 * (py / height + self.offset[1])
        r, u, f = self.basis()
        t = math.tan(math.radians(self.fov) / 2)
        d = add(f, add(scale(r, nx * t * self.aspect), scale(u, ny * t)))
        return self.position, normalize(d)


def projected_ndc_bounds(cam: LookCamera, points: Sequence[Vec3]) -> tuple[float, float, float, float]:
    xs, ys = [], []
    for p in points:
        x, y, _ = cam.ndc(p)
        xs.append(x)
        ys.append(y)
    return min(xs), max(xs), min(ys), max(ys)


def frame_subject(points: Sequence[Vec3], cam: dict, aspect: float) -> LookCamera | None:
    """Frame `points` per a resolved `frame` camera on a canvas of `aspect` (width / height).
    None for an empty point set."""
    b = bounds_of(points)
    if b is None:
        return None
    target = b.center
    radius = max(b.radius, 1e-4)
    direction = yaw_pitch_to_direction(cam["yaw"], cam["pitch"])
    h = max(0.01, cam["height"] / 100)
    t = math.tan(math.radians(cam["fov"]) / 2)

    # Start: the bounding sphere's diameter spans `h` of the view height.
    distance = max(radius / (h * t), radius * 1.05)
    min_distance = radius * 1.01
    for _ in range(12):
        look = LookCamera(add(target, scale(direction, distance)), target, cam["fov"], aspect)
        _, _, y0, y1 = projected_ndc_bounds(look, points)
        projected = (y1 - y0) / 2  # fraction of the view height
        if not projected > 0:
            break
        nxt = max(min_distance, distance * (projected / h))
        if abs(nxt - distance) < distance * 1e-5:
            distance = nxt
            break
        distance = nxt
    position = add(target, scale(direction, distance))
    look = LookCamera(position, target, cam["fov"], aspect)
    x0, x1, y0, y1 = projected_ndc_bounds(look, points)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    tx, ty = cam["x"] / 50 - 1, 1 - cam["y"] / 50
    look.offset = ((cx - tx) / 2, (ty - cy) / 2)
    look.near = max(1e-3, (distance - radius) * 0.1)
    look.far = (distance + radius) * 20
    return look


def default_frame(cam: dict, aspect: float) -> LookCamera:
    """Nothing to frame: a neutral camera looking at the origin from the requested direction."""
    d = yaw_pitch_to_direction(cam["yaw"], cam["pitch"])
    return LookCamera((d[0] * 5, d[1] * 5 + 0.5, d[2] * 5), (0.0, 0.5, 0.0), cam["fov"], aspect)


def free_camera(cam: dict, aspect: float, scene_radius: float = 10.0) -> LookCamera:
    dist = length(sub(cam["position"], cam["target"]))
    return LookCamera(tuple(cam["position"]), tuple(cam["target"]), cam["fov"], aspect,  # type: ignore[arg-type]
                      near=max(1e-3, min(0.1, dist / 100)), far=max(100.0, (dist + scene_radius) * 20))


# --- placement -------------------------------------------------------------------------------

@dataclass
class Placement:
    """world = position + scale · (p − center)"""

    position: Vec3
    scale: float
    center: Vec3 = field(default=(0.0, 0.0, 0.0))

    def apply(self, p: Vec3) -> Vec3:
        return add(self.position, scale(sub(p, self.center), self.scale))


def plane_hit(origin: Vec3, direction: Vec3, point: Vec3, normal: Vec3) -> Vec3 | None:
    denom = dot(direction, normal)
    if abs(denom) < 1e-12:
        return None
    t = dot(sub(point, origin), normal) / denom
    return add(origin, scale(direction, t)) if t > 0 else None


def place_object(points: Sequence[Vec3], target: dict, width: float, height: float,
                 project: Callable[[Vec3], tuple[float, float]],
                 to_plane: Callable[[float, float], Vec3 | None]) -> Placement | None:
    """The scale and position that put `points` (the object's world points at scale 1, unplaced)
    at `target` (x, y, height in canvas %). A few fixed-point steps: perspective makes the
    projected size and center depend slightly on where the object sits."""
    b = bounds_of(points)
    if b is None:
        return None
    tx, ty = target["x"] / 100 * width, target["y"] / 100 * height
    th = max(0.01, target["height"]) / 100 * height
    start = to_plane(tx, ty)
    if start is None:
        return None
    pl = Placement(start, 1.0, b.center)

    def screen() -> tuple[float, float, float]:
        xs, ys = zip(*(project(pl.apply(p)) for p in points))
        return (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, max(ys) - min(ys)

    aim = [tx, ty]
    for _ in range(8):
        cx, cy, h = screen()
        if not h > 1e-9 or not math.isfinite(cx):
            return None
        pl.scale *= th / h
        cx, cy, _ = screen()
        aim = [aim[0] + (tx - cx), aim[1] + (ty - cy)]
        p = to_plane(aim[0], aim[1])
        if p is None:
            return None
        pl.position = p
        cx, cy, h = screen()
        if abs(h - th) < 0.25 and abs(cx - tx) < 0.25 and abs(cy - ty) < 0.25:
            break
    return pl


def placer(cam: LookCamera, plane_point: Vec3, width: float, height: float):
    """`project` and `to_plane` for `place_object` under a camera: the placement plane goes
    through `plane_point` and faces the camera."""
    _, _, forward = cam.basis()

    def project(p: Vec3) -> tuple[float, float]:
        return cam.to_px(p, width, height)

    def to_plane(x: float, y: float) -> Vec3 | None:
        origin, d = cam.ray(x, y, width, height)
        return plane_hit(origin, d, plane_point, forward)

    return project, to_plane


# --- screen-space shapes ---------------------------------------------------------------------

def convex_hull(points: Iterable[tuple[float, float]]) -> list[tuple[float, float]]:
    """Andrew's monotone chain; counter-clockwise in y-down canvas px, no repeated end point."""
    pts = sorted(set(points))
    if len(pts) <= 2:
        return pts

    def turn(o, a, b) -> float:
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower: list[tuple[float, float]] = []
    for p in pts:
        while len(lower) >= 2 and turn(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    upper: list[tuple[float, float]] = []
    for p in reversed(pts):
        while len(upper) >= 2 and turn(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]
