"""Color for the renderer: sRGB ↔ linear, and Khronos PBR Neutral (the view transform the
legacy studio used, and the one most product scenes keep) with its inverse.

Device screens are UI: their pixels must come out as designed whatever the scene's light. The
worker feeds a screen's texture through the inverse of the scene's view transform, so the
transform gives the page's own colors back.

Pure Python (numpy for the inverse): the worker imports it inside Blender, the tests directly.
"""

from __future__ import annotations


def srgb_to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def hex_to_linear(hex_color: str) -> tuple[float, float, float]:
    h = hex_color.lstrip("#")
    return tuple(srgb_to_linear(int(h[i:i + 2], 16) / 255) for i in (0, 2, 4))  # type: ignore[return-value]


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
