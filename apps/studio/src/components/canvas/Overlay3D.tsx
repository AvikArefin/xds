/**
 * The Scene mode's interaction layer (human-interaction §3 "Scene"). There is no 3D engine in
 * the browser: Blender renders the scene, and its meta says where each render node landed (a
 * convex hull and bounds in canvas px). This layer picks and outlines objects with those hulls
 * and turns drags into the numbers the file holds:
 *
 * - drag an object: Move → `place.x/y` of a placed object, or the frame camera's `x/y` for the
 *   framed subject; Turn → its `pose.rotation` (sideways spins it, up and down tilts it); Size →
 *   `place.height` or the camera's `height`. Alt-drag turns in any tool;
 * - drag the empty canvas: left orbits the camera (`yaw`/`pitch`), right pans it (`x`/`y`),
 *   `L` + drag swings the light (`angle`/`elevation`); the wheel sizes (the placed object under
 *   the pointer, else the subject);
 * - while a drag runs, the scene renders EEVEE previews (store/scene.ts) and a ghost outline
 *   follows the pointer at once; the Cycles final comes when you let go.
 *
 * A drag is one gesture: one undo step.
 */
import { useEffect, useRef, useState } from "react";
import type { FrameCamera, FreeCamera, Pose, RenderNode, SceneOutline, Vec3 } from "@xds/protocol";
import { directionToYawPitch, renderNodePose, resolvePlace, wrapDegrees, yawPitchToDirection } from "@xds/editor-core";
import { effectiveCamera, effectiveLighting, getSlide, nodeLabel, nodesOf, useActiveSlide, useStudio } from "../../store";

/** Keys held right now (for L + drag). */
const held = new Set<string>();
if (typeof window !== "undefined") {
  window.addEventListener("keydown", (e) => {
    const t = e.target as HTMLElement | null;
    if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.isContentEditable)) return;
    held.add(e.key.toLowerCase());
  });
  window.addEventListener("keyup", (e) => held.delete(e.key.toLowerCase()));
  window.addEventListener("blur", () => held.clear());
}

type Pt = [number, number];

function inHull(p: Pt, hull: Pt[]): boolean {
  let inside = false;
  for (let i = 0, j = hull.length - 1; i < hull.length; j = i++) {
    const [xi, yi] = hull[i];
    const [xj, yj] = hull[j];
    if (yi > p[1] !== yj > p[1] && p[0] < ((xj - xi) * (p[1] - yi)) / (yj - yi || 1e-9) + xi) inside = !inside;
  }
  return inside;
}

const hullArea = (o: SceneOutline) => o.rect.w * o.rect.h;
const r1 = (v: number) => Math.round(v * 10) / 10;
const r2 = (v: number) => Math.round(v * 100) / 100;
const r4 = (v: number) => Math.round(v * 1e4) / 1e4;

type Kind = "move" | "turn" | "size" | "orbit" | "pan" | "light";

interface Drag {
  kind: Kind;
  x: number;
  y: number;
  moved: boolean;
  ids: string[];
  /** What the gesture started from. */
  camera: Required<FrameCamera> | FreeCamera;
  light: { angle: number; elevation: number };
  places: Record<string, { x: number; y: number; height: number } | null>;
  poses: Record<string, Required<Pose>>;
  /** The outlines at the start, for the ghost. */
  outlines: Record<string, SceneOutline>;
}

export function Overlay3D({ W, H, zoom }: { W: number; H: number; zoom: number }) {
  const slide = useActiveSlide();
  const project = useStudio((s) => s.project)!;
  const selectedIds = useStudio((s) => s.selectedIds);
  const locked = useStudio((s) => s.locked);
  const readOnly = useStudio((s) => s.readOnly);
  const tool = useStudio((s) => s.transformMode);
  const scene = useStudio((s) => s.scenes[s.activeSlideId]);
  const ref = useRef<HTMLDivElement>(null);
  const drag = useRef<Drag | null>(null);
  const [ghost, setGhost] = useState<{ ids: string[]; outlines: Record<string, SceneOutline>; dx: number; dy: number; scale: number } | null>(null);
  const [hover, setHover] = useState<string | null>(null);

  const nodes = nodesOf(slide).filter((n): n is RenderNode => n.layer === "render" && !n.hidden);
  const meta = scene?.image?.meta;
  const outlines: Record<string, SceneOutline> = {};
  for (const n of nodes) {
    const o = meta?.nodes?.[n.id];
    if (o) outlines[n.id] = { rect: o.rect, hull: o.hull as Pt[] };
  }

  const toCanvas = (e: { clientX: number; clientY: number }): Pt => {
    const r = ref.current!.getBoundingClientRect();
    return [(e.clientX - r.left) / zoom, (e.clientY - r.top) / zoom];
  };
  const pick = (p: Pt): string | null => {
    const hits = nodes.filter((n) => outlines[n.id] && !locked[n.id] && inHull(p, outlines[n.id].hull as Pt[]));
    if (!hits.length) return null;
    return hits.sort((a, b) => hullArea(outlines[a.id]) - hullArea(outlines[b.id]))[0].id;
  };

  const start = (kind: Kind, e: React.PointerEvent, ids: string[]) => {
    const st = useStudio.getState();
    const sl = getSlide(st.project, st.activeSlideId);
    const light = effectiveLighting(st.project!, sl);
    const places: Drag["places"] = {};
    const poses: Drag["poses"] = {};
    for (const n of nodesOf(sl)) {
      if (n.layer !== "render" || !ids.includes(n.id)) continue;
      places[n.id] = n.data.place ? resolvePlace(n.data.place) : null;
      poses[n.id] = renderNodePose(st.project!, n);
    }
    drag.current = {
      kind,
      x: e.clientX,
      y: e.clientY,
      moved: false,
      ids,
      camera: effectiveCamera(sl),
      light: { angle: light.angle, elevation: light.elevation },
      places,
      poses,
      outlines: Object.fromEntries(ids.filter((id) => outlines[id]).map((id) => [id, outlines[id]])),
    };
    ref.current!.setPointerCapture(e.pointerId);
  };

  const onPointerDown = (e: React.PointerEvent) => {
    if (e.button !== 0 && e.button !== 2) return;
    const st = useStudio.getState();
    const p = toCanvas(e);
    const hit = e.button === 0 && !held.has("l") ? pick(p) : null;
    if (hit) {
      const additive = e.shiftKey || e.metaKey;
      let ids = st.selectedIds;
      if (additive) {
        st.select([hit], { toggle: true });
        ids = useStudio.getState().selectedIds;
      } else if (!ids.includes(hit)) {
        st.select([hit]);
        ids = [hit];
      }
      if (readOnly || !ids.includes(hit)) return;
      const kind: Kind = e.altKey ? "turn" : tool === "rotate" ? "turn" : tool === "scale" ? "size" : "move";
      start(kind, e, ids.filter((id) => !locked[id]));
      return;
    }
    start(held.has("l") ? "light" : e.button === 2 ? "pan" : "orbit", e, []);
  };

  const onPointerMove = (e: React.PointerEvent) => {
    const d = drag.current;
    if (!d) {
      setHover(pick(toCanvas(e)));
      return;
    }
    const dx = e.clientX - d.x;
    const dy = e.clientY - d.y;
    const st = useStudio.getState();
    if (!d.moved) {
      if (Math.hypot(dx, dy) < 3 || st.readOnly) return;
      const free = d.camera.mode === "free";
      if (free && (d.kind === "pan" || (d.kind === "move" && d.ids.some((id) => !d.places[id])) || (d.kind === "size" && d.ids.some((id) => !d.places[id])))) {
        st.notify("info", "The camera is in Free mode: switch it to Frame in the inspector to move or size the subject on the canvas.");
        drag.current = null;
        return;
      }
      d.moved = true;
      st.beginGesture();
    }
    const pctX = (dx / (W * zoom)) * 100;
    const pctY = (dy / (H * zoom)) * 100;
    const cam = d.camera;
    if (d.kind === "move" || d.kind === "size") {
      const f = d.kind === "size" ? Math.exp(-dy * 0.005) : 1;
      let camDone = false;
      for (const id of d.ids) {
        const place = d.places[id];
        if (place) {
          const next = d.kind === "move" ? { ...place, x: r1(place.x + pctX), y: r1(place.y + pctY) } : { ...place, height: r1(Math.max(1, Math.min(200, place.height * f))) };
          st.patchData([id], { place: next });
        } else if (!camDone && cam.mode === "frame") {
          camDone = true;
          st.patchCamera(d.kind === "move" ? { x: r1(cam.x + pctX), y: r1(cam.y + pctY) } : { height: r1(Math.max(5, Math.min(150, cam.height * f))) });
        }
      }
      setGhost({ ids: d.ids, outlines: d.outlines, dx: d.kind === "move" ? dx / zoom : 0, dy: d.kind === "move" ? dy / zoom : 0, scale: f });
    } else if (d.kind === "turn") {
      const poses: Record<string, Pose> = {};
      for (const id of d.ids) {
        const r = d.poses[id].rotation;
        poses[id] = { rotation: [r2(Math.max(-89, Math.min(89, r[0] + dy * 0.3))), r2(wrapDegrees(r[1] + dx * 0.4)), r[2]] as Vec3 };
      }
      st.commitPoses(poses);
    } else if (d.kind === "orbit") {
      if (cam.mode === "frame") st.patchCamera({ yaw: r1(cam.yaw - dx * 0.35), pitch: r1(Math.max(-60, Math.min(85, cam.pitch + dy * 0.25))) });
      else {
        // a free camera orbits its target
        const off: Vec3 = [cam.position[0] - cam.target[0], cam.position[1] - cam.target[1], cam.position[2] - cam.target[2]];
        const dist = Math.hypot(...off);
        const yp = directionToYawPitch(off);
        const dir = yawPitchToDirection(yp.yaw - dx * 0.35, Math.max(-85, Math.min(85, yp.pitch + dy * 0.25)));
        const position = cam.target.map((t, i) => r4(t + dir[i] * dist)) as Vec3;
        st.setCamera({ ...cam, position });
      }
    } else if (d.kind === "pan") {
      if (cam.mode === "frame") st.patchCamera({ x: r1(cam.x + pctX), y: r1(cam.y + pctY) });
    } else {
      let angle = (d.light.angle + dx * 0.5) % 360;
      if (angle < 0) angle += 360;
      st.patchLighting({ angle: Math.round(angle), elevation: Math.round(Math.max(0, Math.min(80, d.light.elevation - dy * 0.3))) });
    }
  };

  const onPointerUp = (e: React.PointerEvent) => {
    const d = drag.current;
    drag.current = null;
    setGhost(null);
    if (!d) return;
    const st = useStudio.getState();
    if (d.moved) st.endGesture();
    else if (e.button === 0 && d.kind === "orbit" && !e.shiftKey) st.clearSelection();
  };

  // the wheel sizes: the placed object under the pointer, else the framed subject
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    let timer = 0;
    const onWheel = (e: WheelEvent) => {
      if (e.ctrlKey || e.metaKey) return; // the viewport zooms
      const st = useStudio.getState();
      if (st.readOnly) return;
      e.preventDefault();
      const sl = getSlide(st.project, st.activeSlideId);
      const r = el.getBoundingClientRect();
      const p: Pt = [(e.clientX - r.left) / zoom, (e.clientY - r.top) / zoom];
      const meta = st.scenes[st.activeSlideId]?.image?.meta;
      const f = Math.exp(-e.deltaY * 0.0015);
      const placed = nodesOf(sl).find(
        (n): n is RenderNode => n.layer === "render" && !!n.data.place && !!meta?.nodes?.[n.id] && inHull(p, meta!.nodes[n.id]!.hull as Pt[]),
      );
      st.beginGesture();
      if (placed) {
        const pl = resolvePlace(placed.data.place);
        st.select([placed.id]);
        st.patchData([placed.id], { place: { ...pl, height: r1(Math.max(1, Math.min(200, pl.height * f))) } });
      } else {
        const cam = effectiveCamera(sl);
        if (cam.mode === "frame") st.patchCamera({ height: r1(Math.max(5, Math.min(150, cam.height * f))) });
        else {
          const k = 1 / f;
          const position = cam.target.map((t, i) => r4(t + (cam.position[i] - t) * k)) as Vec3;
          st.setCamera({ ...cam, position });
        }
      }
      // one undo step per burst of wheel events
      window.clearTimeout(timer);
      timer = window.setTimeout(() => useStudio.getState().endGesture(), 350);
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, [zoom]);

  const z = zoom;
  const path = (o: SceneOutline, dx = 0, dy = 0, scale = 1) => {
    const cx = o.rect.x + o.rect.w / 2;
    const cy = o.rect.y + o.rect.h / 2;
    return (
      (o.hull as Pt[])
        .map(([x, y], i) => `${i ? "L" : "M"}${(cx + (x - cx) * scale + dx) * z},${(cy + (y - cy) * scale + dy) * z}`)
        .join(" ") + " Z"
    );
  };
  const hovered = hover && !selectedIds.includes(hover) ? outlines[hover] : null;

  return (
    <div
      ref={ref}
      className="overlay interact scene-interact"
      style={{ width: W * z, height: H * z }}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onPointerCancel={onPointerUp}
      onPointerLeave={() => setHover(null)}
      onContextMenu={(e) => e.preventDefault()}
    >
      <svg width={W * z} height={H * z} className="scene-outlines">
        {hovered && <path className="obj-hover" d={path(hovered)} />}
        {!ghost &&
          selectedIds.map((id) =>
            outlines[id] ? <path key={id} className={`obj-selected${locked[id] ? " locked" : ""}`} d={path(outlines[id])} /> : null,
          )}
        {ghost &&
          ghost.ids.map((id) => (ghost.outlines[id] ? <path key={id} className="obj-ghost" d={path(ghost.outlines[id], ghost.dx, ghost.dy, ghost.scale)} /> : null))}
      </svg>
      {selectedIds.length === 1 && outlines[selectedIds[0]] && !ghost && (
        <div className="obj-label" style={{ left: outlines[selectedIds[0]].rect.x * z, top: outlines[selectedIds[0]].rect.y * z - 22 }}>
          {(() => {
            const n = nodes.find((x) => x.id === selectedIds[0]);
            return n ? `${nodeLabel(n, project)}${n.data.place ? " · placed" : ""}` : "";
          })()}
        </div>
      )}
    </div>
  );
}
