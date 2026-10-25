"""Lighting looks (lighting-and-backdrops.md §2): fixed arrangements of softboxes around the
subject, as data. Read each table as a lighting diagram seen from above:

    az     azimuth in degrees around the subject, relative to the key (the rig's `angle` is
           added; 0 = where the key is, +90 = a quarter turn counter-clockwise seen from above)
    el     elevation in degrees above the horizon (the key's comes from the `elevation` knob)
    w, h   size of the softbox at the reference distance `DIST` (5 subject units)
    power  relative strength before normalization

Every look is normalized to the same energy budget (Σ intensity × area), so switching looks
changes the character of the light, not its overall level. The world behind the softboxes is
the look's `backdrop` gray: never black, so nothing goes fully dark.

The rig is built in subject units, so it is the same for a 3 cm ring and a 2 m chair: a softbox
sits `DIST` subject radii from the subject's center and keeps its solid angle, and its power
follows its area (P = L · π · A for an area light of radiance L).

Pure Python: the worker imports it inside Blender, the tests import it directly.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .framing import Vec3

ENERGY_BUDGET = 48.0
DIST = 5.0  # reference distance the sizes are given at

# (role, az, el, w, h, power)
RAW: dict[str, dict] = {
    "softbox": {"backdrop": 0.42, "lights": [
        ("key", 0, 30, 4, 4, 1.0), ("fill", -100, 15, 5, 4, 0.3), ("top", 0, 89, 5, 5, 0.45),
        ("rim", 160, 20, 1, 4, 0.8)]},
    "contrast": {"backdrop": 0.30, "lights": [
        ("key", 0, 30, 2.5, 4, 1.4), ("fill", -100, 15, 4, 4, 0.2), ("strip", 125, 10, 0.6, 6, 2.4),
        ("strip", -135, 10, 0.6, 6, 2.4)]},
    "rim": {"backdrop": 0.24, "lights": [
        ("key", 0, 30, 3, 3, 0.25), ("strip", 150, 15, 1, 6, 3.0), ("strip", -150, 15, 1, 6, 3.0),
        ("top", 0, 89, 3, 3, 0.3)]},
    "bright": {"backdrop": 0.62, "lights": [
        ("key", 0, 30, 6, 6, 1.0), ("fill", -100, 15, 6, 5, 0.7), ("top", 0, 89, 7, 7, 0.6),
        ("fill", 120, 10, 5, 4, 0.5)]},
}
LOOKS = tuple(RAW)

LIGHTING_DEFAULTS = {"look": "softbox", "angle": 35.0, "elevation": 30.0, "brightness": 0.0, "tint": None}


@dataclass
class Softbox:
    role: str
    position: Vec3  # xds space
    target: Vec3
    width: float  # m
    height: float  # m
    radiance: tuple[float, float, float]  # linear RGB

    def blender_light(self) -> tuple[float, tuple[float, float, float]]:
        """(power in W, color) of a Blender area light this size that emits `radiance`:
        Cycles' area light has radiance P / (π · A)."""
        peak = max(self.radiance) or 1.0
        return math.pi * self.width * self.height * peak, tuple(c / peak for c in self.radiance)  # type: ignore[return-value]


@dataclass
class Rig:
    lights: list[Softbox]
    world: tuple[float, float, float]  # the environment's radiance (linear RGB)


def srgb_to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def hex_to_linear(hex_color: str) -> tuple[float, float, float]:
    h = hex_color.lstrip("#")
    return tuple(srgb_to_linear(int(h[i:i + 2], 16) / 255) for i in (0, 2, 4))  # type: ignore[return-value]


def resolve_lighting(*layers: dict | None) -> dict:
    """project.lighting, overridden field by field by slide.lighting (None = inherit)."""
    out = dict(LIGHTING_DEFAULTS)
    for layer in layers:
        for k, v in (layer or {}).items():
            if v is not None and k in out:
                out[k] = v
    if out["look"] not in RAW:
        out["look"] = "softbox"
    return out


def normalized(look: str) -> list[tuple[str, float, float, float, float, float]]:
    """The look's softboxes with `power` replaced by intensity (the energy budget applied)."""
    lights = RAW[look]["lights"]
    energy = sum(p * w * h for _, _, _, w, h, p in lights)
    k = ENERGY_BUDGET / energy
    return [(role, az, el, w, h, p * k) for role, az, el, w, h, p in lights]


def _lerp(a: tuple[float, ...], b: tuple[float, ...], t: float) -> tuple[float, float, float]:
    return tuple(x + (y - x) * t for x, y in zip(a, b))  # type: ignore[return-value]


def build_rig(lighting: dict, center: Vec3, radius: float) -> Rig:
    """The softboxes for a resolved lighting around a subject (xds space), and the world."""
    look = lighting["look"]
    gray = srgb_to_linear(RAW[look]["backdrop"])
    world = (gray, gray, gray)
    fill = (1.0, 1.0, 1.0)
    tint = lighting.get("tint")
    if tint:
        t = hex_to_linear(tint)
        world = _lerp(world, tuple(c * RAW[look]["backdrop"] * 1.6 for c in t), 0.35)
        fill = _lerp(fill, t, 0.45)
    r = max(radius, 1e-3)
    dist = DIST * r
    lights = []
    for role, az, el, w, h, intensity in normalized(look):
        e = math.radians(lighting["elevation"] if role == "key" else el)
        a = math.radians(lighting["angle"] + az)
        offset = (math.sin(a) * math.cos(e) * dist, math.sin(e) * dist, math.cos(a) * math.cos(e) * dist)
        color = fill if role == "fill" else (1.0, 1.0, 1.0)
        lights.append(Softbox(
            role=role, position=(center[0] + offset[0], center[1] + offset[1], center[2] + offset[2]),
            target=center, width=w * r, height=h * r,
            radiance=tuple(c * intensity for c in color)))  # type: ignore[arg-type]
    return Rig(lights, world)


# --- Khronos PBR Neutral (the view transform) and its inverse ---------------------------------
# Device screens are UI: their pixels must come out as designed. The worker feeds a screen's
# texture through the inverse of the view transform, so the transform gives the page's own colors
# back. Everything below the compression knee comes back exactly, whites to within 0.5 %. A
# bright saturated color (#ff0000) is out of the transform's reach, since it desaturates every
# highlight: it comes back with its hue and saturation and a lower brightness, the closest color
# the transform can make, instead of a washed-out pastel.

START = 0.8 - 0.04
DESAT = 0.15


def pbr_neutral(rgb: tuple[float, float, float]) -> tuple[float, float, float]:
    r, g, b = rgb
    x = min(r, g, b)
    offset = x - 6.25 * x * x if x < 0.08 else 0.04
    r, g, b = r - offset, g - offset, b - offset
    peak = max(r, g, b)
    if peak < START:
        return (r, g, b)
    d = 1 - START
    new_peak = 1 - d * d / (peak + d - START)
    k = new_peak / peak
    r, g, b = r * k, g * k, b * k
    t = 1 - 1 / (DESAT * (peak - new_peak) + 1)
    return (r + (new_peak - r) * t, g + (new_peak - g) * t, b + (new_peak - b) * t)


def _compress(p):
    """(new peak, desaturation) the transform applies to an input peak above the knee."""
    d = 1 - START
    new_peak = 1 - d * d / (p + d - START)
    return new_peak, 1 - 1 / (DESAT * (p - new_peak) + 1)


def inverse_neutral(rgb):
    """Linear RGB (N×3 numpy array) that `pbr_neutral` maps to `rgb` (linear), or the closest
    reachable color with the same hue and saturation."""
    import numpy as np

    o = np.clip(np.asarray(rgb, dtype=np.float64), 0.0, 0.995)
    out = o.copy()
    peak = o.max(axis=1)
    low = o.min(axis=1)
    hi = peak >= START
    if hi.any():
        P, m, c = peak[hi], low[hi], o[hi]
        d = 1 - START
        p = d * d / (1 - P) - d + START            # the input peak that compresses to P
        _, t = _compress(p)
        sat = np.where(P > 0, m / np.maximum(P, 1e-9), 1.0)
        bad = t > sat + 1e-9                       # would need negative light: out of reach
        if bad.any():
            # the largest input peak whose desaturation keeps the color's saturation, by bisection
            lo_p, hi_p = np.full(bad.sum(), START), p[bad]
            for _ in range(40):
                mid = (lo_p + hi_p) / 2
                np_mid, t_mid = _compress(mid)
                ok = t_mid <= sat[bad]
                lo_p, hi_p = np.where(ok, mid, lo_p), np.where(ok, hi_p, mid)
            p[bad] = lo_p
            new_peak, _ = _compress(lo_p)
            c[bad] = c[bad] * (new_peak / P[bad])[:, None]   # the same chromaticity, dimmer
        new_peak, t = _compress(p)
        lin = (c - (t * new_peak)[:, None]) / (1 - t)[:, None]
        out[hi] = np.clip(lin, 0.0, None) * (p / new_peak)[:, None]
    m = out.min(axis=1)
    x0 = np.where(m < 0.04, np.sqrt(np.clip(m, 0, None) / 6.25), m + 0.04)
    offset = np.where(m < 0.04, x0 - m, 0.04)
    return out + offset[:, None]
