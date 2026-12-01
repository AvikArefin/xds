/**
 * The 2D interaction layer (Text / 2D modes): hit-testing, selection handles, drag to move
 * (snapped), resize, rotate and marquee, flow groups, and the connector knobs that attach a
 * block. Coordinates: canvas px × zoom.
 *
 * - A flow group selects as one: clicking a member selects every member on this layer, and
 *   dragging moves the group. Double-click a member to work on it alone (until you click
 *   outside the group).
 * - A single selected block shows a knob on each edge. Drag a knob onto another block to stack
 *   against it (a block beyond that edge) or share the edge (a block beside it), or onto the
 *   canvas to pin the edge to the nearest format line: the relation is measured where the block
 *   is, so nothing moves (editor-core `connectorIntent`).
 *
 * A drag is one gesture: the store's history is paused while it runs and gets one undo step at
 * the end.
 */
import { useEffect, useRef, useState } from "react";
import type { Box, Layer, Node, TypeNode } from "@xds/protocol";
import {
  connectorIntent,
  pxRectToBox,
  rectsBounds,
  relationForIntent,
  relationLabel,
  snapMove,
  snapResize,
  snapTargets,
  type ConnectorIntent,
  type PxRect,
  type Side,
  type SnapLine,
} from "@xds/editor-core";
import { boxBoundsPx, boxPx, nodeLabel, pointInBox, slideNodes, useActiveSlide, useStudio } from "../../store";
import { layoutGuide } from "../../stage/SlideStage";
import { typeTextStyle } from "../../stage/TypeLayer";
import { effectiveTypeStyle } from "../../stage/typeStyle";
import { GapReadouts } from "./GapReadouts";
import { SnapLinesOverlay } from "./Overlays";
import { GroupOverlay } from "./GroupOverlay";
import { RelationsOverlay } from "./RelationsOverlay";

type BoxNode = Node;
type Handle = "nw" | "n" | "ne" | "e" | "se" | "s" | "sw" | "w";
const HANDLES: Handle[] = ["nw", "n", "ne", "e", "se", "s", "sw", "w"];

const SIDES: Side[] = ["top", "right", "bottom", "left"];

type Drag =
  | { kind: "move"; x0: number; y0: number; boxes: Record<string, Box>; moved: boolean; hitId: string | null; shift: boolean }
  | { kind: "connect"; id: string; side: Side; x: number; y: number; intent: ConnectorIntent | null }
  | { kind: "resize"; id: string; handle: Handle; x0: number; y0: number; box: Box }
  | { kind: "rotate"; id: string; cx: number; cy: number; box: Box }
  | { kind: "marquee"; x0: number; y0: number; x1: number; y1: number; additive: boolean; base: string[] }
  | { kind: "createText"; x0: number; y0: number; x1: number; y1: number };

export function Overlay2D({
  layer,
  W,
  H,
  zoom,
  editingNodeId,
  onEditingNodeChange,
}: {
  layer: Layer;
  W: number;
  H: number;
  zoom: number;
  editingNodeId?: string | null;
  onEditingNodeChange?: (id: string | null) => void;
}) {
  const slide = useActiveSlide();
  const selectedIds = useStudio((s) => s.selectedIds);
  const locked = useStudio((s) => s.locked);
  const snap = useStudio((s) => s.snap);
  const guide = useStudio((s) => s.guide);
  const readOnly = useStudio((s) => s.readOnly);
  const textTool = useStudio((s) => s.textTool);
  const ref = useRef<HTMLDivElement>(null);
  const drag = useRef<Drag | null>(null);
  const [marquee, setMarquee] = useState<PxRect | null>(null);
  const [createRect, setCreateRect] = useState<PxRect | null>(null);
  const [snapLines, setSnapLines] = useState<SnapLine[]>([]);
  /** The block being moved or resized, for the gap readouts. */
  const [dragRect, setDragRect] = useState<{ rect: PxRect; others: PxRect[] } | null>(null);
  const [hoverId, setHoverId] = useState<string | null>(null);
  /** The flow group being worked inside (double-click a member), or null. */
  const [entered, setEntered] = useState<string | null>(null);
  const [connect, setConnect] = useState<{ id: string; side: Side; x: number; y: number; intent: ConnectorIntent | null } | null>(null);
  const layout = useStudio((s) => s.layout);

  const project = useStudio((s) => s.project);
  const all: BoxNode[] = slideNodes(project, slide);
  const layerHidden = useStudio((s) => s.hiddenLayers.includes(layer));
  // a layer switched off on the canvas can't be clicked or marquee-selected
  const layerNodes = layerHidden ? [] : all.filter((n) => n.layer === layer);
  const selected = layerNodes.filter((n) => selectedIds.includes(n.id));

  const toCanvas = (e: React.PointerEvent | PointerEvent) => {
    const r = ref.current!.getBoundingClientRect();
    return { x: (e.clientX - r.left) / zoom, y: (e.clientY - r.top) / zoom };
  };
  const hitTest = (x: number, y: number): BoxNode | null => {
    for (let i = layerNodes.length - 1; i >= 0; i--) {
      const n = layerNodes[i];
      if (n.hidden || locked[n.id]) continue;
      if (pointInBox(x, y, n.box, W, H)) return n;
    }
    return null;
  };
  const othersFor = (exclude: Set<string>): PxRect[] =>
    all.filter((n) => !exclude.has(n.id) && !n.hidden).map((n) => boxBoundsPx(n.box, W, H));
  const targetsFor = (exclude: Set<string>) =>
    snapTargets({
      width: W,
      height: H,
      margins: guide?.margins,
      u: guide?.u,
      others: othersFor(exclude),
    });
  const threshold = 6 / zoom;
  const groups = slide?.groups ?? {};
  /** A node's flow group, when the slide declares it. */
  const groupOf = (n: BoxNode) => (n.layout?.group && groups[n.layout.group] ? n.layout.group : null);
  /** Clicking a member of a group (not entered) means the group: its members on this layer. */
  const unitOf = (n: BoxNode): string[] => {
    const g = groupOf(n);
    if (!g || g === entered) return [n.id];
    return layerNodes.filter((m) => m.layout?.group === g && !m.hidden && !locked[m.id]).map((m) => m.id);
  };
  const rectOf = (n: BoxNode): PxRect => layout[n.id]?.rect ?? boxPx(n.box, W, H);

  const onPointerDown = (e: React.PointerEvent) => {
    if (e.button !== 0) return;
    const st = useStudio.getState();
    const p = toCanvas(e);
    const target = e.target as HTMLElement;
    const handle = target.dataset.handle as Handle | "rot" | undefined;
    const knob = target.dataset.knob as Side | undefined;
    ref.current!.setPointerCapture(e.pointerId);
    if (layer === "type" && textTool && !readOnly) {
      drag.current = { kind: "createText", x0: p.x, y0: p.y, x1: p.x, y1: p.y };
      return;
    }
    if (knob && selected.length === 1 && !readOnly && !locked[selected[0].id]) {
      drag.current = { kind: "connect", id: selected[0].id, side: knob, x: p.x, y: p.y, intent: null };
      return;
    }
    if (handle && selected.length === 1 && !readOnly && !locked[selected[0].id]) {
      const n = selected[0];
      st.beginGesture();
      if (handle === "rot") {
        const r = boxPx(n.box, W, H);
        drag.current = { kind: "rotate", id: n.id, cx: r.x + r.w / 2, cy: r.y + r.h / 2, box: n.box };
      } else drag.current = { kind: "resize", id: n.id, handle, x0: p.x, y0: p.y, box: n.box };
      return;
    }
    const hit = hitTest(p.x, p.y);
    if (entered && (!hit || groupOf(hit) !== entered)) setEntered(null);
    if (hit) {
      const additive = e.shiftKey || e.metaKey || e.ctrlKey;
      const unit = hit && groupOf(hit) !== entered ? unitOf(hit) : [hit.id];
      let ids = selectedIds;
      if (additive) {
        st.select(unit, unit.every((id) => selectedIds.includes(id)) ? { toggle: true } : { additive: true });
        ids = useStudio.getState().selectedIds;
      } else if (!unit.every((id) => selectedIds.includes(id)) || (unit.length === 1 && !selectedIds.includes(hit.id))) {
        st.select(unit);
        ids = unit;
      }
      if (readOnly || !ids.includes(hit.id)) return;
      const boxes: Record<string, Box> = {};
      for (const n of layerNodes) if (ids.includes(n.id) && !locked[n.id]) boxes[n.id] = n.box;
      drag.current = { kind: "move", x0: p.x, y0: p.y, boxes, moved: false, hitId: hit.id, shift: additive };
      return;
    }
    const additive = e.shiftKey || e.metaKey || e.ctrlKey;
    drag.current = { kind: "marquee", x0: p.x, y0: p.y, x1: p.x, y1: p.y, additive, base: additive ? selectedIds : [] };
  };

  const onPointerMove = (e: React.PointerEvent) => {
    const d = drag.current;
    const p = toCanvas(e);
    if (!d) {
      const hit = hitTest(p.x, p.y);
      setHoverId(hit?.id ?? null);
      return;
    }
    const st = useStudio.getState();
    const useSnap = snap !== e.altKey; // Alt inverts snapping
    if (d.kind === "connect") {
      const node = layerNodes.find((n) => n.id === d.id) ?? all.find((n) => n.id === d.id);
      if (!node) return;
      const targets = all.filter((n) => n.id !== d.id && !n.hidden).map((n) => ({ id: n.id, rect: rectOf(n) }));
      d.intent = connectorIntent(d.side, rectOf(node), p, targets, layoutGuide(project!, guide));
      setConnect({ id: d.id, side: d.side, x: p.x, y: p.y, intent: d.intent });
      return;
    }
    if (d.kind === "move") {
      let dx = p.x - d.x0;
      let dy = p.y - d.y0;
      if (!d.moved && Math.hypot(dx, dy) * zoom < 3) return;
      if (!d.moved) {
        d.moved = true;
        st.beginGesture();
      }
      if (e.shiftKey) {
        if (Math.abs(dx) > Math.abs(dy)) dy = 0;
        else dx = 0;
      }
      const ids = Object.keys(d.boxes);
      const rects = ids.map((id) => boxPx(d.boxes[id], W, H));
      const group = rectsBounds(rects);
      let lines: SnapLine[] = [];
      if (useSnap) {
        const moved = { ...group, x: group.x + dx, y: group.y + dy };
        const res = snapMove(moved, targetsFor(new Set(ids)), threshold);
        dx += res.rect.x - moved.x;
        dy += res.rect.y - moved.y;
        lines = res.guides;
      }
      setSnapLines(lines);
      setDragRect({ rect: { ...group, x: group.x + dx, y: group.y + dy }, others: othersFor(new Set(ids)) });
      const boxes: Record<string, Box> = {};
      ids.forEach((id, i) => {
        boxes[id] = pxRectToBox({ ...rects[i], x: rects[i].x + dx, y: rects[i].y + dy }, W, H, d.boxes[id]);
      });
      st.setBoxes(boxes);
    } else if (d.kind === "resize") {
      const r0 = boxPx(d.box, W, H);
      const rot = ((d.box.rotation ?? 0) * Math.PI) / 180;
      // pointer delta in the box's local frame
      const gx = p.x - d.x0;
      const gy = p.y - d.y0;
      const lx = gx * Math.cos(-rot) - gy * Math.sin(-rot);
      const ly = gx * Math.sin(-rot) + gy * Math.cos(-rot);
      const h = d.handle;
      let left = 0;
      let right = r0.w;
      let top = 0;
      let bottom = r0.h;
      if (h.includes("w")) left += lx;
      if (h.includes("e")) right += lx;
      if (h.includes("n")) top += ly;
      if (h.includes("s")) bottom += ly;
      if (e.shiftKey && h.length === 2) {
        const ratio = r0.w / r0.h;
        const w = right - left;
        const hh = bottom - top;
        if (Math.abs(w / ratio) > Math.abs(hh)) {
          const nh = w / ratio;
          if (h.includes("n")) top = bottom - nh;
          else bottom = top + nh;
        } else {
          const nw = hh * ratio;
          if (h.includes("w")) left = right - nw;
          else right = left + nw;
        }
      }
      const min = 4;
      if (right - left < min) {
        if (h.includes("w")) left = right - min;
        else right = left + min;
      }
      if (bottom - top < min) {
        if (h.includes("n")) top = bottom - min;
        else bottom = top + min;
      }
      let rect: PxRect;
      let lines: SnapLine[] = [];
      if (!rot) {
        rect = { x: r0.x + left, y: r0.y + top, w: right - left, h: bottom - top };
        if (useSnap) {
          const res = snapResize(
            rect,
            { left: h.includes("w"), right: h.includes("e"), top: h.includes("n"), bottom: h.includes("s") },
            targetsFor(new Set([d.id])),
            threshold,
            min,
          );
          rect = res.rect;
          lines = res.guides;
        }
      } else {
        // keep the opposite edge fixed in world space: move the center by the rotated local shift
        const cxl = (left + right) / 2 - r0.w / 2;
        const cyl = (top + bottom) / 2 - r0.h / 2;
        const cx = r0.x + r0.w / 2 + cxl * Math.cos(rot) - cyl * Math.sin(rot);
        const cy = r0.y + r0.h / 2 + cxl * Math.sin(rot) + cyl * Math.cos(rot);
        const w = right - left;
        const hh = bottom - top;
        rect = { x: cx - w / 2, y: cy - hh / 2, w, h: hh };
      }
      setSnapLines(lines);
      setDragRect({ rect, others: othersFor(new Set([d.id])) });
      st.setBoxes({ [d.id]: pxRectToBox(rect, W, H, d.box) });
    } else if (d.kind === "rotate") {
      let a = (Math.atan2(p.y - d.cy, p.x - d.cx) * 180) / Math.PI + 90;
      if (a > 180) a -= 360;
      if (e.shiftKey || useSnap) {
        const step = e.shiftKey ? 15 : 1;
        a = Math.round(a / step) * step;
        if (!e.shiftKey && Math.abs(a % 90) <= 2) a = Math.round(a / 90) * 90;
      }
      const box: Box = { ...d.box, rotation: Math.round(a * 100) / 100 };
      if (!box.rotation) delete box.rotation;
      st.setBoxes({ [d.id]: box });
    } else if (d.kind === "marquee") {
      d.x1 = p.x;
      d.y1 = p.y;
      const r = { x: Math.min(d.x0, d.x1), y: Math.min(d.y0, d.y1), w: Math.abs(d.x1 - d.x0), h: Math.abs(d.y1 - d.y0) };
      setMarquee(r);
      if (r.w * zoom > 3 || r.h * zoom > 3) {
        const inside = layerNodes
          .filter((n) => !n.hidden && !locked[n.id])
          .filter((n) => {
            const b = boxBoundsPx(n.box, W, H);
            return b.x < r.x + r.w && b.x + b.w > r.x && b.y < r.y + r.h && b.y + b.h > r.y;
          })
          .map((n) => n.id);
        st.select([...new Set([...d.base, ...inside])]);
      }
    } else if (d.kind === "createText") {
      d.x1 = p.x;
      d.y1 = p.y;
      const w = Math.abs(d.x1 - d.x0);
      if (w * zoom > 6) {
        setCreateRect({ x: Math.min(d.x0, d.x1), y: Math.min(d.y0, d.y1), w, h: Math.max(32, Math.abs(d.y1 - d.y0)) });
      } else {
        setCreateRect(null);
      }
    }
  };

  const onPointerUp = () => {
    const d = drag.current;
    drag.current = null;
    setSnapLines([]);
    setDragRect(null);
    setMarquee(null);
    setCreateRect(null);
    setConnect(null);
    if (!d) return;
    const st = useStudio.getState();
    if (d.kind === "createText") {
      const w = Math.abs(d.x1 - d.x0);
      if (w >= 24) st.addTextAt(Math.min(d.x0, d.x1), Math.min(d.y0, d.y1), w);
      else st.addTextAt(d.x0, d.y0);
      return;
    }
    if (d.kind === "connect") {
      const node = all.find((n) => n.id === d.id);
      const intent = d.intent;
      if (!node || !intent) return;
      const anchor = intent.kind === "pin" ? null : all.find((n) => n.id === intent.anchor) ?? null;
      const ink = st.ink;
      const r = relationForIntent(
        intent,
        { rect: rectOf(node), ink: ink[node.id] ?? null },
        anchor ? { rect: rectOf(anchor), ink: ink[anchor.id] ?? null } : null,
        layoutGuide(project!, guide),
        snap ? 1 : 0,
      );
      if (r) st.attach(node.id, r);
      return;
    }
    if (d.kind === "move") {
      if (d.moved) st.endGesture();
      else if (!d.shift && d.hitId && st.selectedIds.length > 1) st.select([d.hitId]);
    } else if (d.kind === "resize" || d.kind === "rotate") st.endGesture();
    else if (d.kind === "marquee") {
      if (Math.abs(d.x1 - d.x0) * zoom <= 3 && Math.abs(d.y1 - d.y0) * zoom <= 3 && !d.additive) st.clearSelection();
    }
  };

  const z = zoom;
  const groupRect = selected.length > 1 ? rectsBounds(selected.map((n) => boxBoundsPx(n.box, W, H))) : null;
  const hover = hoverId && !selectedIds.includes(hoverId) ? layerNodes.find((n) => n.id === hoverId) : null;
  const editingNode =
    layer === "type" && !readOnly && editingNodeId
      ? (layerNodes.find((n): n is TypeNode => n.id === editingNodeId && n.layer === "type" && !locked[n.id]) ?? null)
      : null;

  // Exit inline editing if the node is deselected, deleted, locked, or we leave text mode.
  useEffect(() => {
    if (editingNodeId && (!editingNode || !selectedIds.includes(editingNodeId))) {
      onEditingNodeChange?.(null);
    }
  }, [editingNodeId, editingNode, selectedIds, onEditingNodeChange]);

  // Press Enter when a single unlocked text node is selected to edit its text directly on the canvas.
  useEffect(() => {
    if (layer !== "type" || readOnly || editingNode) return;
    if (selected.length !== 1 || selected[0].layer !== "type" || locked[selected[0].id]) return;
    const id = selected[0].id;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Enter" || e.metaKey || e.ctrlKey || e.altKey || e.shiftKey) return;
      const el = document.activeElement as HTMLElement | null;
      if (el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.isContentEditable)) return;
      e.preventDefault();
      onEditingNodeChange?.(id);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [layer, readOnly, editingNode, selected, locked, onEditingNodeChange]);

  const outline = (n: BoxNode, cls: string, withHandles: boolean) => {
    const r = boxPx(n.box, W, H);
    return (
      <div
        key={`${cls}-${n.id}`}
        className={cls}
        style={{
          left: r.x * z,
          top: r.y * z,
          width: r.w * z,
          height: r.h * z,
          transform: n.box.rotation ? `rotate(${n.box.rotation}deg)` : undefined,
        }}
      >
        {withHandles && (
          <>
            {HANDLES.map((h) => (
              <span key={h} className={`handle h-${h}`} data-handle={h} />
            ))}
            <span className="rot-stem" />
            <span className="handle rot" data-handle="rot" title="Rotate (Shift: 15°)" />
          </>
        )}
      </div>
    );
  };

  return (
    <div
      ref={ref}
      className={`overlay interact${layer === "type" && textTool && !readOnly ? " tool-text" : ""}`}
      style={{ width: W * z, height: H * z }}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onPointerCancel={onPointerUp}
      onPointerLeave={() => setHoverId(null)}
      onDoubleClick={(e) => {
        const p = toCanvas(e as unknown as React.PointerEvent);
        const hit = hitTest(p.x, p.y);
        if (!hit) return;
        const g = groupOf(hit);
        if (g && g !== entered) {
          setEntered(g);
          useStudio.getState().select([hit.id]);
          return;
        }
        if (hit.layer === "type" && !readOnly && !locked[hit.id]) {
          useStudio.getState().select([hit.id]);
          onEditingNodeChange?.(hit.id);
        }
      }}
    >
      <SnapLinesOverlay lines={snapLines} W={W} H={H} zoom={z} />
      {dragRect && <GapReadouts rect={dragRect.rect} others={dragRect.others} u={guide?.u ?? 8} W={W} H={H} zoom={z} />}
      {selected.length > 0 && <RelationsOverlay ids={selected.map((n) => n.id)} W={W} H={H} zoom={z} />}
      {selected.length > 0 && <GroupOverlay ids={selected.map((n) => n.id)} W={W} H={H} zoom={z} />}
      {hover && outline(hover, "hover-box", false)}
      {selected.map((n) =>
        outline(
          n,
          `sel-box${locked[n.id] ? " locked" : ""}${editingNode?.id === n.id ? " editing" : ""}`,
          selected.length === 1 && !readOnly && !locked[n.id] && editingNode?.id !== n.id,
        ),
      )}
      {groupRect && (
        <div className="group-box" style={{ left: groupRect.x * z, top: groupRect.y * z, width: groupRect.w * z, height: groupRect.h * z }} />
      )}
      {selected.length === 1 && !readOnly && !locked[selected[0].id] && !connect && !editingNode && (
        <Knobs rect={rectOf(selected[0])} rotation={selected[0].box.rotation ?? 0} zoom={z} />
      )}
      {editingNode && project && (
        <InlineTextEditor
          node={editingNode}
          rect={rectOf(editingNode)}
          zoom={z}
          onClose={() => onEditingNodeChange?.(null)}
        />
      )}
      {connect && (
        <ConnectPreview
          connect={connect}
          from={rectOf(all.find((n) => n.id === connect.id)!)}
          target={connect.intent && connect.intent.kind !== "pin" ? all.find((n) => n.id === (connect.intent as { anchor: string }).anchor) : undefined}
          targetRect={(n) => rectOf(n)}
          label={(id) => {
            const n = all.find((x) => x.id === id);
            return n ? nodeLabel(n) : id;
          }}
          W={W}
          H={H}
          zoom={z}
        />
      )}
      {entered && groupRect === null && <div className="entered-tag" style={{ left: 8, top: 8 }}>Inside group {entered} · click outside to leave</div>}
      {marquee && (
        <div className="marquee" style={{ left: marquee.x * z, top: marquee.y * z, width: marquee.w * z, height: marquee.h * z }} />
      )}
      {createRect && (
        <div
          className="create-text-preview"
          style={{ left: createRect.x * z, top: createRect.y * z, width: createRect.w * z, height: createRect.h * z }}
        />
      )}
    </div>
  );
}

/** Inline text editor positioned directly over a TypeNode on the canvas. */
function InlineTextEditor({
  node,
  rect,
  zoom,
  onClose,
}: {
  node: TypeNode;
  rect: PxRect;
  zoom: number;
  onClose: () => void;
}) {
  const project = useStudio((s) => s.project)!;
  const guide = useStudio((s) => s.guide);
  const fitted = useStudio((s) => s.fitted[node.id]);
  const [text, setText] = useState(node.data.text);
  const ref = useRef<HTMLTextAreaElement>(null);
  const committed = useRef(false);

  const base = effectiveTypeStyle(node.data, project, null, guide);
  const style = fitted !== undefined ? { ...base, size: fitted } : base;
  const textCss = typeTextStyle(style, node.data.align);
  const v = node.data.valign ?? "top";

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.focus();
    el.select();
  }, []);

  const commit = (val: string) => {
    if (committed.current) return;
    committed.current = true;
    const st = useStudio.getState();
    if (!node.data.text && !val.trim()) {
      st.select([node.id]);
      st.deleteSelection();
    } else if (val !== node.data.text) {
      st.patchData([node.id], { text: val });
    }
    onClose();
  };

  return (
    <div
      className="inline-text-wrap"
      style={{
        left: rect.x * zoom,
        top: rect.y * zoom,
        width: rect.w,
        height: rect.h,
        transform: `scale(${zoom})${node.box.rotation ? ` rotate(${node.box.rotation}deg)` : ""}`,
        justifyContent: v === "middle" ? "center" : v === "bottom" ? "flex-end" : "flex-start",
      }}
      onPointerDown={(e) => e.stopPropagation()}
      onDoubleClick={(e) => e.stopPropagation()}
    >
      <textarea
        ref={ref}
        className="inline-text-editor"
        value={text}
        placeholder="Type text…"
        spellCheck={false}
        style={{
          ...textCss,
          whiteSpace: node.data.fitWidth ? "pre" : "pre-wrap",
          caretColor: style.color,
        }}
        onChange={(e) => setText(e.target.value)}
        onBlur={() => commit(text)}
        onKeyDown={(e) => {
          if (e.key === "Escape") {
            e.preventDefault();
            e.stopPropagation();
            committed.current = true;
            if (!node.data.text) {
              const st = useStudio.getState();
              st.select([node.id]);
              st.deleteSelection();
            }
            onClose();
          } else if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
            e.preventDefault();
            e.stopPropagation();
            commit(text);
          }
        }}
      />
    </div>
  );
}

/** The four edge knobs of the selected block: drag one to attach that edge. */
function Knobs({ rect, rotation, zoom }: { rect: PxRect; rotation: number; zoom: number }) {
  if (rotation) return null; // a rotated block's edges aren't the format's axes
  const z = zoom;
  const at: Record<Side, [number, number]> = {
    top: [rect.x + rect.w / 2, rect.y],
    bottom: [rect.x + rect.w / 2, rect.y + rect.h],
    left: [rect.x, rect.y + rect.h / 2],
    right: [rect.x + rect.w, rect.y + rect.h / 2],
  };
  const out = 14; // screen px beyond the edge, clear of the resize handles
  const shift: Record<Side, [number, number]> = { top: [0, -out], bottom: [0, out], left: [-out, 0], right: [out, 0] };
  return (
    <>
      {SIDES.map((s) => (
        <span
          key={s}
          className={`knob knob-${s}`}
          data-knob={s}
          title={`Drag to attach the ${s} edge: onto a block, or onto a line of the format`}
          style={{ left: at[s][0] * z + shift[s][0], top: at[s][1] * z + shift[s][1] }}
        />
      ))}
    </>
  );
}

/** While a knob is dragged: a line to the pointer, the target highlighted, and what releasing makes. */
function ConnectPreview({
  connect,
  from,
  target,
  targetRect,
  label,
  W,
  H,
  zoom,
}: {
  connect: { side: Side; x: number; y: number; intent: ConnectorIntent | null };
  from: PxRect;
  target?: BoxNode;
  targetRect: (n: BoxNode) => PxRect;
  label: (id: string) => string;
  W: number;
  H: number;
  zoom: number;
}) {
  const z = zoom;
  const s = connect.side;
  const start = s === "top" ? [from.x + from.w / 2, from.y] : s === "bottom" ? [from.x + from.w / 2, from.y + from.h] : s === "left" ? [from.x, from.y + from.h / 2] : [from.x + from.w, from.y + from.h / 2];
  const it = connect.intent;
  const words: Record<string, string> = { below: "below", above: "above", rightOf: "right of", leftOf: "left of" };
  const text = !it
    ? ""
    : it.kind === "pin"
      ? relationLabel({ kind: "pin", edge: it.edge, to: it.to, offset: 0 }, label).replace(/, .*$/, "")
      : it.kind === "stack"
        ? `Stack ${words[it.dir]} ${label(it.anchor)}`
        : `Share the ${it.edge} edge with ${label(it.anchor)}`;
  const tr = target ? targetRect(target) : null;
  const vertical = it?.kind === "pin" && (it.edge === "left" || it.edge === "right" || it.edge === "cx");
  return (
    <>
      <svg className="overlay connect" viewBox={`0 0 ${W} ${H}`} width={W * z} height={H * z} preserveAspectRatio="none">
        {tr && <rect className="connect-target" x={tr.x} y={tr.y} width={tr.w} height={tr.h} />}
        {it?.kind === "pin" &&
          (vertical ? (
            <line className="connect-line-target" x1={it.px} x2={it.px} y1={0} y2={H} />
          ) : (
            <line className="connect-line-target" x1={0} x2={W} y1={it.px} y2={it.px} />
          ))}
        <line className="connect-wire" x1={start[0]} y1={start[1]} x2={connect.x} y2={connect.y} />
      </svg>
      {text && (
        <div className="connect-label" style={{ left: connect.x * z + 12, top: connect.y * z + 12 }}>
          {text}
        </div>
      )}
    </>
  );
}
