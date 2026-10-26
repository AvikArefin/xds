"""Blender processes that render scenes (scene.md §2). The browser never draws 3D.

`find_blender` locates the binary; `run_blender` runs a script in a one-off Blender; `Worker` is
one long-lived `blender -b` running `xds/blender/worker.py`, talking JSON lines;
`SceneRenderer` keeps one worker per quality (EEVEE previews and finals render side by side),
asks what a .blend holds (`describe`) and keeps the scene cache:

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


def run_blender(script: Path, args: list[str], *, file: Path | None = None,
                timeout: float = RENDER_TIMEOUT) -> list[dict[str, Any]]:
    """Run `script` in a one-off `blender -b` (on `file`, if given) and return the `@@xds` lines
    it printed. A crash, a timeout or a `{"ok": false}` line raises BLENDER_FAILED."""
    cmd = [str(find_blender()), "-b", *([str(file)] if file else []), "--factory-startup", "--python-exit-code", "1",
           "--python", str(script), "--", *args]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=timeout)
    except subprocess.TimeoutExpired as e:
        raise XdsError("RENDER_TIMEOUT", f"Blender took longer than {timeout:.0f}s ({script.name})",
                       status=500) from e
    out = []
    for line in proc.stdout.splitlines():
        if line.startswith(PREFIX):
            try:
                out.append(json.loads(line[len(PREFIX):]))
            except ValueError:
                pass
    failed = next((m for m in out if m.get("ok") is False), None)
    if proc.returncode != 0 or failed is not None:
        tail = "\n".join((proc.stdout + proc.stderr).splitlines()[-30:])
        error = failed.get("error") if failed else f"exit code {proc.returncode}"
        raise XdsError("BLENDER_FAILED", f"Blender failed running {script.name}: {error}", status=500,
                       details={"log": tail, "trace": (failed or {}).get("trace")})
    return out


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
        self.hello: dict[str, Any] | None = None
        self.next_id = 0
        self.killed = False
        threading.Thread(target=self._read, daemon=True).start()
        with self.cond:
            if not self.cond.wait_for(lambda: self.hello is not None or not self.alive, timeout=START_TIMEOUT):
                self.kill()
        if self.hello is None:
            raise XdsError("BLENDER_FAILED", "Blender did not start the scene renderer:\n"
                           + "\n".join(self.log), status=500)
        version = tuple(int(x) for x in str(self.hello.get("blender", "0.0")).split()[0].split(".")[:2])
        if version < MIN_VERSION:
            self.kill()
            raise XdsError("BLENDER_TOO_OLD", f"XDS needs Blender {MIN_VERSION[0]}.{MIN_VERSION[1]} or newer; "
                           f"found {self.hello.get('blender')}", status=500)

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
                    self.hello = msg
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

    def info(self, blend: Path) -> dict[str, Any]:
        """What a .blend holds: its scenes (camera, engine, screens) and linked libraries."""
        return self.call({"cmd": "info", "file": str(blend)})["info"]

    def render(self, spec: dict[str, Any], quality: dict[str, Any], out: Path,
               progress: Progress | None = None) -> dict[str, Any]:
        cmd = {"cmd": "render", "file": spec["file"], "scene": spec["scene"], "width": spec["width"],
               "height": spec["height"], "screens": spec["screens"], "quality": quality, "out": str(out)}
        return self.call(cmd, progress)["meta"]

    def call(self, cmd: dict[str, Any], progress: Progress | None = None) -> dict[str, Any]:
        with self.cond:
            self.next_id += 1
            cid = self.next_id
            if progress:
                self.progress[cid] = progress
        cmd = {"id": cid, **cmd}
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
        return reply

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
    png: Path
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

    def describe(self, root: Path, blend: Path) -> dict[str, Any]:
        """What `blend` holds (scene.describe), asking the preview worker on a cache miss."""
        def ask(path: Path) -> dict[str, Any]:
            from . import library

            library.ensure_blends()  # a fresh xds has not built its library files yet
            with self.locks["preview"]:
                return self._worker("preview").info(path)

        return scenes.describe(root, blend, ask)

    def prepare(self, root: Path, project: Any, slide: Any) -> dict[str, Any]:
        """A slide's render spec: its scene's file and name, the size, the screen pages."""
        from . import screens

        blend = scenes.blend_path(root, project, slide)
        info = self.describe(root, blend)
        scenes.scene_info(info, slide.scene, blend)
        pngs = screens.ensure(root, project, [s for s in scenes.screens_used(info, slide.scene)
                                              if project.screen(s) is not None])
        return scenes.slide_spec(root, project, slide, info, blend, pngs)

    def render(self, root: Path, spec: dict[str, Any], quality: str, q: dict[str, Any], *,
               channel: str | None = None, progress: Progress | None = None) -> SceneResult | None:
        """The scene's PNG and meta, from the cache or Blender. None: superseded on `channel`."""
        key = scenes.scene_key(spec, q)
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
    own = renderer is None
    renderer = renderer or SceneRenderer()
    out: dict[str, SceneResult] = {}
    try:
        for i, sid in enumerate(slide_ids, 1):
            spec = renderer.prepare(root, project, project.slide(sid))
            q = scenes.quality("final", spec)
            t0 = time.monotonic()
            last = [0.0]

            def report(f: float, sid: str = sid) -> None:
                if f - last[0] >= 0.25 or f >= 1:
                    last[0] = f
                    progress(f"scene {sid}: {round(f * 100)}%")

            res = renderer.render(root, spec, "final", q, progress=report)
            assert res is not None
            what = "cached" if res.cached else f"rendered in {time.monotonic() - t0:.1f}s"
            progress(f"scene {i}/{len(slide_ids)}: {sid} {what}")
            out[sid] = res
    finally:
        if own:
            renderer.close()
    return out

