"""The scene renderer: the slide's spec and its cache key, the view transform's inverse for
screens, latest-wins, and (with Blender) a real render of the template's scene. Also the plain
math of the legacy studio the v5 migration builds scenes with (framing, placement, the rig)."""

import json
import math
import threading
import time

import numpy as np
import pytest

from xds import project as proj, render3d, scene
from xds.blender import color
from xds.blender.legacy import framing, looks

from .conftest import edit, has_blender


def box_points(cx=0.0, cy=0.5, cz=0.0, w=0.4, h=1.0, d=0.2):
    return framing.Bounds((cx - w / 2, cy - h / 2, cz - d / 2), (cx + w / 2, cy + h / 2, cz + d / 2)).corners()


# --- framing -------------------------------------------------------------------------------------

def test_frame_puts_the_subject_where_the_camera_says():
    pts = box_points()
    cam = framing.resolve_camera({"mode": "frame", "x": 30, "y": 60, "height": 50})
    look = framing.frame_subject(pts, cam, 1080 / 1350)
    xs, ys = zip(*(look.to_px(p, 1080, 1350) for p in pts))
    assert (min(ys) + max(ys)) / 2 == pytest.approx(0.6 * 1350, abs=0.5)
    assert (min(xs) + max(xs)) / 2 == pytest.approx(0.3 * 1080, abs=0.5)
    assert max(ys) - min(ys) == pytest.approx(0.5 * 1350, abs=1)
    # the defaults: yaw 25, pitch 12 → the camera is to the right (+x), above, in front (+z)
    assert look.position[0] > 0 and look.position[1] > 0.5 and look.position[2] > 0


def test_a_ray_through_a_projected_point_goes_back_through_it():
    look = framing.frame_subject(box_points(), framing.resolve_camera(None), 1.0)
    p = (0.1, 0.8, 0.05)
    x, y = look.to_px(p, 1000, 1000)
    origin, d = look.ray(x, y, 1000, 1000)
    # the closest approach of the ray to p is (almost) zero
    v = framing.sub(p, origin)
    along = framing.dot(v, d)
    closest = framing.add(origin, framing.scale(d, along))
    assert framing.length(framing.sub(closest, p)) < 1e-6


def test_place_puts_an_object_at_its_spot_and_size():
    look = framing.frame_subject(box_points(), framing.resolve_camera(None), 1080 / 1350)
    project, to_plane = framing.placer(look, (0, 0.5, 0), 1080, 1350)
    pts = box_points(w=0.1, h=0.2, d=0.05)
    pl = framing.place_object(pts, {"x": 75, "y": 30, "height": 20}, 1080, 1350, project, to_plane)
    xs, ys = zip(*(project(pl.apply(p)) for p in pts))
    assert (min(xs) + max(xs)) / 2 == pytest.approx(810, abs=0.5)
    assert (min(ys) + max(ys)) / 2 == pytest.approx(405, abs=0.5)
    assert max(ys) - min(ys) == pytest.approx(270, abs=0.5)


def test_convex_hull():
    pts = [(0, 0), (10, 0), (10, 10), (0, 10), (5, 5), (3, 7)]
    assert sorted(framing.convex_hull(pts)) == [(0, 0), (0, 10), (10, 0), (10, 10)]


# --- light ---------------------------------------------------------------------------------------

def test_every_look_spends_the_same_energy():
    for look in looks.LOOKS:
        energy = sum(i * w * h for _, _, _, w, h, i in looks.normalized(look))
        assert energy == pytest.approx(looks.ENERGY_BUDGET)


def test_the_rig_scales_with_the_subject():
    small = looks.build_rig(looks.resolve_lighting(None), (0, 0, 0), 0.05)
    big = looks.build_rig(looks.resolve_lighting(None), (0, 0, 0), 2.0)
    for a, b in zip(small.lights, big.lights):
        assert framing.length(b.position) == pytest.approx(40 * framing.length(a.position))
        assert b.radiance == a.radiance                  # the same light on the subject…
        assert b.blender_light()[0] == pytest.approx(1600 * a.blender_light()[0])  # …from a bigger panel


def test_angle_turns_the_key_and_tint_colors_the_fill():
    rig = looks.build_rig(looks.resolve_lighting({"angle": 90, "elevation": 0}), (0, 0, 0), 1)
    key = next(l for l in rig.lights if l.role == "key")
    assert key.position[0] == pytest.approx(looks.DIST) and abs(key.position[2]) < 1e-9   # from +X
    tinted = looks.build_rig(looks.resolve_lighting({"tint": "#ff0000"}), (0, 0, 0), 1)
    fill = next(l for l in tinted.lights if l.role == "fill")
    assert fill.radiance[0] > fill.radiance[1] == fill.radiance[2]


def _srgb(c):
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * np.power(np.clip(c, 0, None), 1 / 2.4) - 0.055)


def _lin(c):
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def test_screens_come_through_the_view_transform_as_designed():
    colors = np.array([[255, 255, 255], [0, 0, 0], [128, 128, 128], [250, 250, 245], [200, 40, 40],
                       [30, 144, 255], [17, 17, 17], [255, 0, 0]]) / 255
    back = np.array([color.pbr_neutral(tuple(x)) for x in color.inverse_neutral(_lin(colors))])
    got = np.round(_srgb(back) * 255)
    want = np.round(colors * 255)
    assert np.abs(got[:5] - want[:5]).max() <= 1                     # exact (whites within a step)
    blue = got[5]
    assert abs(blue[2] / blue[1] - 255 / 144) < 0.05                 # out of reach: the hue holds
    red = got[7]
    assert red[1] == red[2] == 0 and red[0] > 200                    # saturated red stays red, not pink


# --- the spec and its key ------------------------------------------------------------------------

INFO = {"scenes": [{"name": "s1", "camera": "Camera", "engine": "CYCLES", "screens": {"Phone screen": "home"}},
                   {"name": "s2", "camera": "Camera.001", "engine": "CYCLES", "screens": {}}],
        "libraries": [], "missing": []}


def with_text(root):
    def fn(d):
        d["slides"][0]["nodes"] = [
            {"id": "t", "layer": "type", "box": {"x": 5, "y": 5, "w": 50, "h": 10}, "data": {"text": "Hi", "role": "body"}},
        ]
        d["brand"]["typography"] = {"body": {"level": "body", "font": "Inter"}}
        d["fonts"] = [{"family": "Inter", "path": "fonts/Inter.woff2"}]
        d["screens"] = [{"id": "home", "path": "screens/home/index.html", "width": 393, "height": 852}]
    (root / "fonts").mkdir(exist_ok=True)
    (root / "fonts" / "Inter.woff2").write_bytes(b"")
    (root / "screens" / "home").mkdir(parents=True, exist_ok=True)
    (root / "screens" / "home" / "index.html").write_text("<body>home</body>")
    edit(root, fn)
    return proj.load(root).require()


def spec_of(root, p, pngs=None):
    png = root / "home.png"
    if not png.exists():
        png.write_bytes(b"page v1")
    return scene.slide_spec(root, p, p.slides[0], INFO, root / "scene.blend", pngs or {"home": png})


def test_the_spec_is_what_blender_needs(blank):
    p = with_text(blank)
    spec = spec_of(blank, p)
    assert spec["file"] == str(blank / "scene.blend") and spec["scene"] == "s1"
    assert (spec["width"], spec["height"]) == (1080, 1350)
    assert spec["screens"] == {"home": {"png": str(blank / "home.png"), "orientation": "portrait"}}
    assert "nodes" not in spec                                                    # no text in it


def test_a_slide_names_a_scene_the_file_has(blank):
    p = with_text(blank)
    edit(blank, lambda d: d["slides"][0].update(scene="nope"))
    p = proj.load(blank).require()
    with pytest.raises(proj.XdsError) as e:
        spec_of(blank, p)
    assert e.value.code == "UNKNOWN_SCENE" and "s1, s2" in e.value.message


def test_the_key_follows_the_scene_not_the_text(blank):
    p = with_text(blank)
    q = scene.quality("final")
    key = scene.scene_key(spec_of(blank, p), q)
    edit(blank, lambda d: d["slides"][0]["nodes"][0]["data"].update(text="A new headline"))
    p = proj.load(blank).require()
    assert scene.scene_key(spec_of(blank, p), q) == key
    (blank / "scene.blend").write_bytes(b"saved in Blender")                     # the file changed
    assert scene.scene_key(spec_of(blank, p), q) != key
    key = scene.scene_key(spec_of(blank, p), q)
    (blank / "home.png").write_bytes(b"page v2")                                  # the screen changed
    assert scene.scene_key(spec_of(blank, p), q) != key
    spec = spec_of(blank, p)
    assert scene.scene_key(spec, scene.quality("preview", spec)) != scene.scene_key(spec, q)


def test_a_newer_request_on_a_slide_supersedes_a_waiting_one(blank, monkeypatch):
    """Latest wins: while one preview renders, a second and a third queue; the second is dropped."""
    p = with_text(blank)
    spec = spec_of(blank, p)
    q = scene.quality("preview", spec)
    started, release = threading.Event(), threading.Event()

    class FakeWorker:
        alive = True

        def render(self, spec, quality, out, progress=None):
            started.set()
            release.wait(5)
            for ext, body in ((".png", b"png"), (".json", json.dumps({"ok": True}).encode())):
                with open(f"{out}{ext}", "wb") as f:
                    f.write(body)
            return {"ok": True}

        def close(self):
            pass

    r = render3d.SceneRenderer()
    monkeypatch.setattr(r, "_worker", lambda quality: FakeWorker())
    monkeypatch.setattr(r, "_respawn", lambda quality: None)
    results = {}

    def ask(name, s):
        results[name] = r.render(blank, s, "preview", q, channel="s1")

    def variant(i):
        return {**spec, "scene": f"s{i}"}

    first = threading.Thread(target=ask, args=("first", variant(1)))
    first.start()
    assert started.wait(5)
    second = threading.Thread(target=ask, args=("second", variant(2)))
    second.start()
    for _ in range(500):  # the second is queued before the third asks
        if r.seq >= 2:
            break
        time.sleep(0.01)
    third = threading.Thread(target=ask, args=("third", variant(3)))
    third.start()
    release.set()
    for t in (first, second, third):
        t.join(5)
    assert results["first"] is not None and results["second"] is None and results["third"] is not None
    # and a repeat of a rendered state is served from cache/scene/ without a render
    again = r.render(blank, variant(3), "preview", q, channel="s1")
    assert again is not None and again.cached


# --- with Blender --------------------------------------------------------------------------------

blender = pytest.mark.skipif(not has_blender(), reason="needs Blender")


@blender
def test_the_template_scene_renders(blank):
    """A new project's scene: the paper studio, rendered as a preview and described."""
    from PIL import Image

    p = proj.load(blank).require()
    r = render3d.SceneRenderer()
    try:
        spec = r.prepare(blank, p, p.slides[0])
        assert spec["scene"] == "s1" and spec["screens"] == {}
        res = r.render(blank, spec, "preview", scene.quality("preview", spec))
        info = r.describe(blank, blank / "scene.blend")
    finally:
        r.close()
    assert [s["name"] for s in info["scenes"]] == ["s1"] and info["scenes"][0]["camera"]
    assert res.meta["engine"] == "eevee" and res.meta["scene"] == "s1" and not res.meta["transparent"]
    im = Image.open(res.png).convert("RGB")
    assert im.size == (640, 800)
    r_, g, b = im.getpixel((320, 400))
    assert abs(r_ - 0xF2) <= 2 and abs(g - 0xF1) <= 2 and abs(b - 0xEE) <= 2  # paper, exactly
