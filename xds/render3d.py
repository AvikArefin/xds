"""Blender processes that render scenes (architecture §4). The browser never draws 3D.

`find_blender` locates the binary; `Worker` is one long-lived `blender -b` running
`xds/blender/worker.py`, talking JSON lines; `SceneRenderer` keeps one worker per quality
(EEVEE previews and Cycles finals render side by side) and the scene cache:

- a request whose key is already in `cache/scene/` is answered from it, without Blender;
- requests on one `channel` (the editor's slide) are latest-wins: a request that is still
  waiting when a newer one arrives is dropped (`None`), and a Cycles render that is running for
  an older state of that slide is stopped, because nobody will look at it.

The CLI makes one renderer per command; the API keeps one for the life of the editor.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from . import scene as scenes
from .project import XdsError

WORKER = Path(__file__).parent / "blender" / "worker.py"
PREFIX = "@@xds "
START_TIMEOUT = 90.0
RENDER_TIMEOUT = 900.0
MIN_VERSION = (4, 2)

Progress = Callable[[float], None]


def find_blender() -> Path:
    """`XDS_BLENDER`, then `blender` on PATH, then the usual install places."""
    env = os.environ.get("XDS_BLENDER")
    if env:
        p = Path(env).expanduser()
        if p.is_file():
            return p
        raise XdsError("BLENDER_MISSING", f"XDS_BLENDER is set to {env}, which is not a file", status=500)
    found = shutil.which("blender")
    if found:
        return Path(found)
    candidates = [Path("/Applications/Blender.app/Contents/MacOS/Blender"),
                  Path.home() / "Applications/Blender.app/Contents/MacOS/Blender",
                  Path("/usr/bin/blender"), Path("/snap/bin/blender")]
    for base in (Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Blender Foundation",):
        if base.is_dir():
            candidates += sorted(base.glob("Blender*/blender.exe"), reverse=True)
    for c in candidates:
        if c.is_file():
            return c
    raise XdsError("BLENDER_MISSING", "XDS renders its 3D scenes with Blender (4.2 or newer), and none "
                   "was found. Install it from https://www.blender.org/download/ (macOS: `brew install "
                   "--cask blender`), or set XDS_BLENDER to its executable.", status=500)


class Superseded(Exception):
    """A newer request on the same channel replaced this one."""


class Worker:
    """One `blender -b … worker.py` process."""

    def __init__(self, blender: Path, *, warm: bool = False) -> None:
        """`warm`: load the Cycles kernels before saying ready (for the final worker)."""
        self.proc = subprocess.Popen(
            [str(blender), "-b", "--factory-startup", "--python", str(WORKER), "--", *(["--warm"] if warm else [])],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, bufsize=1, encoding="utf-8", errors="replace")
        self.log: deque[str] = deque(maxlen=60)
        self.replies: dict[Any, dict[str, Any]] = {}
        self.progress: dict[Any, Progress] = {}
        self.cond = threading.Condition()
        self.info: dict[str, Any] | None = None
        self.next_id = 0
        self.killed = False
        threading.Thread(target=self._read, daemon=True).start()
        with self.cond:
            if not self.cond.wait_for(lambda: self.info is not None or not self.alive, timeout=START_TIMEOUT):
                self.kill()
        if self.info is None:
            raise XdsError("BLENDER_FAILED", "Blender did not start the scene renderer:\n"
                           + "\n".join(self.log), status=500)
        version = tuple(int(x) for x in str(self.info.get("blender", "0.0")).split()[0].split(".")[:2])
        if version < MIN_VERSION:
            self.kill()
            raise XdsError("BLENDER_TOO_OLD", f"XDS needs Blender {MIN_VERSION[0]}.{MIN_VERSION[1]} or newer; "
                           f"found {self.info.get('blender')}", status=500)

    @property
    def alive(self) -> bool:
        return self.proc.poll() is None

    def _read(self) -> None:
        assert self.proc.stdout is not None
        for line in self.proc.stdout:
            if not line.startswith(PREFIX):
                self.log.append(line.rstrip())
                continue
            try:
                msg = json.loads(line[len(PREFIX):])
            except ValueError:
                continue
            with self.cond:
                if msg.get("ready"):
                    self.info = msg
                elif "progress" in msg:
                    callback = self.progress.get(msg.get("id"))
                    if callback is not None:
                        try:
                            callback(float(msg["progress"]))
                        except Exception:
                            pass
                else:
                    self.replies[msg.get("id")] = msg
                self.cond.notify_all()
        with self.cond:
            self.cond.notify_all()

    def render(self, spec: dict[str, Any], quality: dict[str, Any], out: Path,
               progress: Progress | None = None) -> dict[str, Any]:
        with self.cond:
            self.next_id += 1
            cid = self.next_id
            if progress:
                self.progress[cid] = progress
        cmd = {"id": cid, "spec": spec, "quality": quality, "out": str(out)}
        try:
            assert self.proc.stdin is not None
            self.proc.stdin.write(json.dumps(cmd) + "\n")
            self.proc.stdin.flush()
        except (BrokenPipeError, OSError) as e:
            raise XdsError("BLENDER_FAILED", f"the scene renderer stopped: {e}\n" + "\n".join(self.log),
                           status=500) from e
        with self.cond:
            done = self.cond.wait_for(lambda: cid in self.replies or not self.alive, timeout=RENDER_TIMEOUT)
            self.progress.pop(cid, None)
            reply = self.replies.pop(cid, None)
        if reply is None:
            if self.killed:
                raise Superseded()
            if done:
                raise XdsError("BLENDER_FAILED", "Blender exited while rendering:\n" + "\n".join(self.log),
                               status=500)
            self.kill()
            raise XdsError("RENDER_TIMEOUT", f"the scene render took longer than {RENDER_TIMEOUT:.0f}s",
                           status=500)
        if not reply.get("ok"):
            raise XdsError("SCENE_RENDER_FAILED", f"Blender could not render the scene: {reply.get('error')}",
                           status=500, details={"trace": reply.get("trace")})
        return reply["meta"]

    def kill(self) -> None:
        self.killed = True
        if self.alive:
            self.proc.kill()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass

    def close(self) -> None:
        if self.alive:
            try:
                assert self.proc.stdin is not None
                self.proc.stdin.write(json.dumps({"cmd": "quit"}) + "\n")
                self.proc.stdin.flush()
                self.proc.wait(timeout=5)
            except Exception:
                self.kill()


@dataclass
class SceneResult:
    key: str
    png: Path | None  # None: a flat backdrop, nothing to draw but its color
    meta: dict[str, Any]
    cached: bool


class SceneRenderer:
    """Renders scenes into a project's `cache/scene/`, one worker per quality."""

    def __init__(self) -> None:
        self.blender: Path | None = None
        self.workers: dict[str, Worker] = {}
        self.locks = {"preview": threading.Lock(), "final": threading.Lock()}
        self.guard = threading.Lock()
        self.spawning: dict[str, threading.Thread] = {}
        self.latest: dict[str, int] = {}  # channel → newest request number
        self.running: dict[str, tuple[str, str]] = {}  # quality → (channel, key) rendering now
        self.seq = 0

    def _worker(self, quality: str) -> Worker:
        pending = self.spawning.get(quality)
        if pending is not None:
            pending.join()
        w = self.workers.get(quality)
        if w is None or not w.alive:
            if self.blender is None:
                self.blender = find_blender()
            w = self.workers[quality] = Worker(self.blender, warm=quality == "final")
        return w

    def _respawn(self, quality: str) -> None:
        """Start a replacement worker now, in the background, so it is warm when it's needed."""
        def run() -> None:
            try:
                if self.blender is None:
                    self.blender = find_blender()
                self.workers[quality] = Worker(self.blender, warm=quality == "final")
            except XdsError:
                pass  # the next render reports it
            finally:
                self.spawning.pop(quality, None)

        t = threading.Thread(target=run, daemon=True)
        self.spawning[quality] = t
        t.start()

    def render(self, root: Path, spec: dict[str, Any], quality: str, q: dict[str, Any], *,
               channel: str | None = None, progress: Progress | None = None) -> SceneResult | None:
        """The scene's PNG and meta, from the cache or Blender. None: superseded on `channel`."""
        key = scenes.scene_key(spec, q)
        if not scenes.needs_render(spec):
            return SceneResult(key, None, scenes.flat_meta(spec), True)
        meta = scenes.cached(root, key)
        if meta is not None:
            return SceneResult(key, scenes.scene_files(root, key)[0], meta, True)
        with self.guard:
            if quality == "preview" and "final" not in self.spawning and not (
                    self.workers.get("final") and self.workers["final"].alive):
                self._respawn("final")  # the final follows the previews: have Cycles warm by then
            self.seq += 1
            mine = self.seq
            if channel:
                self.latest[channel] = mine
                # a final still rendering an older state of this slide is wasted work: stop it
                running = self.running.get("final")
                if running and running[0] == channel and running[1] != key:
                    w = self.workers.get("final")
                    if w is not None and w.alive:
                        w.kill()
                        self._respawn("final")
        with self.locks[quality]:
            if channel and self.latest.get(channel) != mine:
                return None
            meta = scenes.cached(root, key)  # rendered while we waited
            if meta is not None:
                return SceneResult(key, scenes.scene_files(root, key)[0], meta, True)
            png, meta_file = scenes.scene_files(root, key)
            png.parent.mkdir(parents=True, exist_ok=True)
            tmp = png.with_name(f".{key}-{os.getpid()}-{threading.get_ident()}")  # the worker adds .png/.json
            with self.guard:
                self.running[quality] = (channel or "", key)
            try:
                meta = self._worker(quality).render(spec, q, tmp, progress)
            except Superseded:
                return None
            finally:
                with self.guard:
                    self.running.pop(quality, None)
            os.replace(f"{tmp}.png", png)
            os.replace(f"{tmp}.json", meta_file)
            return SceneResult(key, png, meta, False)

    def close(self) -> None:
        for w in self.workers.values():
            w.close()
        self.workers.clear()


def render_slides(root: Path, project: Any, slide_ids: list[str], *,
                  progress: Callable[[str], None] = lambda s: None,
                  renderer: SceneRenderer | None = None) -> dict[str, SceneResult]:
    """The final scene of each slide (screens rendered first), for render, audit and export."""
    from . import screens

    own = renderer is None
    renderer = renderer or SceneRenderer()
    out: dict[str, SceneResult] = {}
    try:
        for i, sid in enumerate(slide_ids, 1):
            slide = project.slide(sid)
            pngs = screens.ensure(root, project, scenes.screens_used(project, slide))
            spec = scenes.slide_spec(root, project, slide, pngs)
            q = scenes.quality("final", project, spec)
            t0 = time.monotonic()
            last = [0.0]

            def report(f: float, sid: str = sid) -> None:
                if f - last[0] >= 0.25 or f >= 1:
                    last[0] = f
                    progress(f"scene {sid}: {round(f * 100)}%")

            res = renderer.render(root, spec, "final", q, progress=report)
            assert res is not None
            what = "flat backdrop" if res.png is None else "cached" if res.cached else \
                f"rendered in {time.monotonic() - t0:.1f}s"
            progress(f"scene {i}/{len(slide_ids)}: {sid} {what}")
            out[sid] = res
    finally:
        if own:
            renderer.close()
    return out

