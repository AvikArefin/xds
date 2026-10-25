/**
 * Relations as a person works with them (human-interaction §4 "Attach"): what holds a block, as
 * a list of sentences; attaching a block to a line or another block **where it already is**;
 * and keeping relations true while blocks are dragged.
 *
 * The file format is `Layout` (data-models §2.5a): `pin`, `align`, `stack`, `fit`, `group`. This
 * module is the one place the editor turns gestures into those fields:
 *
 * - `relationsOf` / `relationLabel` / `withoutRelation`: the inspector's list and its × buttons;
 * - `pinHere`, `stackHere`, `alignHere`: a relation whose offset or gap is measured from the
 *   current geometry, so attaching never moves anything;
 * - `connectorIntent`: what dragging one of a block's edge knobs onto something means (a stack
 *   onto a block beyond that edge, an align onto a block beside it, a pin onto a format line);
 * - `followEdit`: after an edit moved or resized related blocks, the relation knobs (a gap, an
 *   offset, a group's pins, a group's order) that make the layout put them there.
 */
import type { AlignTo, Group, Layout, Node, Pin, Pins, Stack } from "@xds/protocol";
import { boxToPx, type Rect } from "./box";
import {
  axisOf,
  gapForPosition,
  lineFor,
  offsetFor,
  pinnedEdgeValue,
  safeInsets,
  type Edge,
  type Ink,
  type LayoutGuide,
  type LayoutPlacement,
} from "./layout";

type BoxNode = Exclude<Node, { layer: "render" }>;
export type StackDir = "below" | "above" | "rightOf" | "leftOf";
export type Side = "top" | "bottom" | "left" | "right";
export type PinLine = Pin["to"];

export type Relation =
  | { kind: "pin"; edge: Edge; to: PinLine; offset: number }
  | { kind: "align"; edge: AlignTo["edge"]; node: string; offset: number }
  | { kind: "stack"; dir: StackDir; node: string; gap: number }
  | { kind: "fit" }
  | { kind: "group"; name: string };

export const PIN_LINES: PinLine[] = ["margin", "edge", "safe", "center", "third", "two-thirds"];
export const STACK_DIRS: StackDir[] = ["below", "above", "rightOf", "leftOf"];

const LINE_WORDS: Record<PinLine, string> = {
  margin: "the margin",
  edge: "the canvas edge",
  safe: "the safe zone",
  center: "the center line",
  third: "the first third",
  "two-thirds": "the second third",
};
const EDGE_WORDS: Record<Edge, string> = { left: "Left", right: "Right", top: "Top", bottom: "Bottom", cx: "Center", cy: "Middle" };
const DIR_WORDS: Record<StackDir, string> = { below: "below", above: "above", rightOf: "right of", leftOf: "left of" };

export function lineLabel(to: PinLine): string {
  return LINE_WORDS[to];
}

const round2 = (v: number) => Math.round(v * 100) / 100;
const fmtU = (v: number) => `${Number.isInteger(v) ? v : round2(v)}u`;

/** Every relation that holds a 2D node, in the order a person reads them. */
export function relationsOf(n: Node): Relation[] {
  if (n.layer === "render" || !n.layout) return [];
  const l = n.layout;
  const out: Relation[] = [];
  if (l.group) out.push({ kind: "group", name: l.group });
  const st = l.stack;
  if (st) {
    const dir = STACK_DIRS.find((d) => st[d]);
    if (dir) out.push({ kind: "stack", dir, node: st[dir]!, gap: st.gap ?? 2 });
  }
  for (const a of l.align ?? []) out.push({ kind: "align", edge: a.edge, node: a.node, offset: a.offset ?? 0 });
  for (const e of ["top", "bottom", "left", "right", "cx", "cy"] as Edge[]) {
    const p = l.pin?.[e];
    if (p) out.push({ kind: "pin", edge: e, to: p.to, offset: p.offset ?? 0 });
  }
  if (l.fit === "text") out.push({ kind: "fit" });
  return out;
}

/** A relation as a sentence: "2u below Headline", "Left on the margin, +1u". */
export function relationLabel(r: Relation, name: (id: string) => string): string {
  switch (r.kind) {
    case "stack":
      return `${fmtU(r.gap)} ${DIR_WORDS[r.dir]} ${name(r.node)}`;
    case "align": {
      const off = r.offset ? `, ${r.offset > 0 ? "+" : ""}${fmtU(r.offset)}` : "";
      return `${r.edge[0].toUpperCase() + r.edge.slice(1)} edge with ${name(r.node)}${off}`;
    }
    case "pin": {
      const off = r.offset ? `, ${r.offset > 0 ? "+" : ""}${fmtU(r.offset)}` : "";
      return `${EDGE_WORDS[r.edge]} on ${LINE_WORDS[r.to]}${off}`;
    }
    case "fit":
      return "Height fits the text";
    case "group":
      return `In group ${r.name}`;
  }
}

/** A stable key per relation (one pin per edge, one align per axis, one stack). */
export function relationKey(r: Relation): string {
  return r.kind === "pin" ? `pin:${r.edge}` : r.kind === "align" ? `align:${axisOf(r.edge)}` : r.kind;
}

function clean(l: Layout): Layout | undefined {
  const out = Object.fromEntries(Object.entries(l).filter(([, v]) => v !== undefined && v !== null)) as Layout;
  if (out.pin && !Object.values(out.pin).some(Boolean)) delete out.pin;
  if (out.align && !out.align.length) delete out.align;
  return Object.keys(out).length ? out : undefined;
}

/** The layout without one relation; undefined when nothing is left. */
export function withoutRelation(layout: Layout | null | undefined, r: Relation): Layout | undefined {
  const l: Layout = { ...(layout ?? {}) };
  if (r.kind === "pin") {
    const pin = { ...(l.pin ?? {}) } as Pins;
    delete pin[r.edge];
    l.pin = pin;
  } else if (r.kind === "align") l.align = (l.align ?? []).filter((a) => axisOf(a.edge) !== axisOf(r.edge)) as Layout["align"];
  else if (r.kind === "stack") delete l.stack;
  else if (r.kind === "fit") delete l.fit;
  else delete l.group;
  return clean(l);
}

/** The layout with a relation set (replacing the one it conflicts with). */
export function withRelation(layout: Layout | null | undefined, r: Relation): Layout | undefined {
  const l: Layout = { ...(layout ?? {}) };
  if (r.kind === "pin") {
    const pin = { ...(l.pin ?? {}) } as Pins;
    pin[r.edge] = { to: r.to, offset: r.offset };
    // a center pin and an edge pin on one axis can't both hold
    if (r.edge === "cx") delete pin.left, delete pin.right;
    if (r.edge === "cy") delete pin.top, delete pin.bottom;
    if (r.edge === "left" || r.edge === "right") delete pin.cx;
    if (r.edge === "top" || r.edge === "bottom") delete pin.cy;
    l.pin = pin;
    // a stack or align on that axis would override the pin: the pin is what was asked for
    const axis = axisOf(r.edge);
    if (l.stack && stackAxisOf(l.stack) === axis) delete l.stack;
    l.align = (l.align ?? []).filter((a) => axisOf(a.edge) !== axis) as Layout["align"];
  } else if (r.kind === "align") {
    const axis = axisOf(r.edge);
    l.align = [...(l.align ?? []).filter((a) => axisOf(a.edge) !== axis), { node: r.node, edge: r.edge, offset: r.offset }] as Layout["align"];
    if (l.stack && stackAxisOf(l.stack) === axis) delete l.stack; // LAYOUT_CONFLICT otherwise
  } else if (r.kind === "stack") {
    const stack = { [r.dir]: r.node, gap: r.gap } as Stack;
    l.stack = stack;
    const axis = stackAxisOf(stack);
    l.align = (l.align ?? []).filter((a) => axisOf(a.edge) !== axis) as Layout["align"];
  } else if (r.kind === "fit") l.fit = "text";
  else l.group = r.name;
  return clean(l);
}

export function stackAxisOf(s: Stack): "x" | "y" {
  return s.rightOf || s.leftOf ? "x" : "y";
}

// --- attaching where things are --------------------------------------------------------------

const roundTo = (v: number, step: number) => (step > 0 ? Math.round(v / step) * step : round2(v));

/** The format lines an edge can pin to, with their px (before an offset). */
export function pinCandidates(edge: Edge, guide: LayoutGuide): { to: PinLine; px: number }[] {
  const safe = safeInsets(guide);
  const hasSafe = safe.left || safe.right || safe.top || safe.bottom;
  // a center edge sits on the center or a third; edge, safe and margin all mean the middle for it
  const center = edge === "cx" || edge === "cy";
  return PIN_LINES.filter((to) => (center ? ["center", "third", "two-thirds"].includes(to) : to !== "safe" || hasSafe)).map(
    (to) => ({ to, px: lineFor(edge, to, guide) }),
  );
}

/** The pin that keeps `edge` of `rect` where it is, on the nearest format line (or on `to`). */
export function pinHere(edge: Edge, rect: Rect, guide: LayoutGuide, opts: { to?: PinLine; round?: number } = {}): Relation & { kind: "pin" } {
  const at = pinnedEdgeValue(rect, edge);
  const lines = pinCandidates(edge, guide);
  const pick = opts.to
    ? lines.find((l) => l.to === opts.to) ?? { to: opts.to, px: lineFor(edge, opts.to, guide) }
    : lines.reduce((a, b) => (Math.abs(b.px - at) < Math.abs(a.px - at) ? b : a));
  return { kind: "pin", edge, to: pick.to, offset: offsetFor(at, pick.px, guide.u, opts.round ?? 0) };
}

/** The ink box of a block on the canvas (its box when there is no ink). */
export function inkRect(rect: Rect, ink?: Ink | null): Rect {
  if (!ink) return rect;
  const left = ink.left ?? 0;
  const right = ink.right ?? rect.w;
  return { x: rect.x + left, y: rect.y + ink.top, w: right - left, h: ink.bottom - ink.top };
}

/** Where a block sits relative to another: the stack direction that describes it. */
export function naturalStackDir(node: Rect, anchor: Rect): StackDir {
  const dy = node.y + node.h / 2 - (anchor.y + anchor.h / 2);
  const dx = node.x + node.w / 2 - (anchor.x + anchor.w / 2);
  const vOverlap = Math.min(node.y + node.h, anchor.y + anchor.h) - Math.max(node.y, anchor.y);
  const hOverlap = Math.min(node.x + node.w, anchor.x + anchor.w) - Math.max(node.x, anchor.x);
  // side by side (overlapping rows) → a horizontal stack; otherwise the larger offset decides
  if (vOverlap > 0 && hOverlap <= 0) return dx >= 0 ? "rightOf" : "leftOf";
  if (hOverlap > 0 && vOverlap <= 0) return dy >= 0 ? "below" : "above";
  return Math.abs(dy) >= Math.abs(dx) ? (dy >= 0 ? "below" : "above") : dx >= 0 ? "rightOf" : "leftOf";
}

/** The stack that keeps the node where it is, `dir` its anchor (ink to ink), gap in u. */
export function stackHere(
  dir: StackDir,
  anchorId: string,
  node: { rect: Rect; ink?: Ink | null },
  anchor: { rect: Rect; ink?: Ink | null },
  u: number,
  round = 0,
): Relation & { kind: "stack" } {
  const a = inkRect(anchor.rect, anchor.ink);
  const n = inkRect(node.rect, node.ink);
  const px = dir === "below" ? n.y - (a.y + a.h) : dir === "above" ? a.y - (n.y + n.h) : dir === "rightOf" ? n.x - (a.x + a.w) : a.x - (n.x + n.w);
  return { kind: "stack", dir, node: anchorId, gap: roundTo(px / (u || 1), round) };
}

/** The align that keeps the node where it is, sharing `edge` with the anchor, offset in u. */
export function alignHere(edge: AlignTo["edge"], anchorId: string, node: Rect, anchor: Rect, u: number, round = 0): Relation & { kind: "align" } {
  const v = (r: Rect) =>
    edge === "left" ? r.x : edge === "center" ? r.x + r.w / 2 : edge === "right" ? r.x + r.w : edge === "top" ? r.y : edge === "middle" ? r.y + r.h / 2 : r.y + r.h;
  return { kind: "align", edge, node: anchorId, offset: roundTo((v(node) - v(anchor)) / (u || 1), round) };
}

export type ConnectorIntent =
  | { kind: "stack"; dir: StackDir; anchor: string }
  | { kind: "align"; edge: AlignTo["edge"]; anchor: string }
  | { kind: "pin"; edge: Edge; to: PinLine; px: number };

const SIDE_ALIGN: Record<Side, AlignTo["edge"]> = { top: "top", bottom: "bottom", left: "left", right: "right" };

/**
 * What dragging a block's `side` knob means where the pointer is:
 * - over another block that lies beyond that side (e.g. above, for the top knob): stack against
 *   it on that side ("below it" for the top knob);
 * - over a block beside it: share that edge (align);
 * - over the canvas: pin that side to the format line nearest the pointer on its axis.
 */
export function connectorIntent(
  side: Side,
  node: Rect,
  pointer: { x: number; y: number },
  targets: { id: string; rect: Rect }[],
  guide: LayoutGuide,
): ConnectorIntent {
  const hit = [...targets].reverse().find((t) => pointer.x >= t.rect.x && pointer.x <= t.rect.x + t.rect.w && pointer.y >= t.rect.y && pointer.y <= t.rect.y + t.rect.h);
  if (hit) {
    const t = hit.rect;
    const beyond =
      side === "top" ? t.y + t.h / 2 < node.y : side === "bottom" ? t.y + t.h / 2 > node.y + node.h : side === "left" ? t.x + t.w / 2 < node.x : t.x + t.w / 2 > node.x + node.w;
    if (beyond) {
      const dir: StackDir = side === "top" ? "below" : side === "bottom" ? "above" : side === "left" ? "rightOf" : "leftOf";
      return { kind: "stack", dir, anchor: hit.id };
    }
    return { kind: "align", edge: SIDE_ALIGN[side], anchor: hit.id };
  }
  const edge = side as Edge;
  const at = side === "left" || side === "right" ? pointer.x : pointer.y;
  const best = pinCandidates(edge, guide).reduce((a, b) => (Math.abs(b.px - at) < Math.abs(a.px - at) ? b : a));
  return { kind: "pin", edge, to: best.to, px: best.px };
}

/** The relation an intent makes, measured from where the node is now (nothing moves). */
export function relationForIntent(
  intent: ConnectorIntent,
  node: { rect: Rect; ink?: Ink | null },
  anchor: { rect: Rect; ink?: Ink | null } | null,
  guide: LayoutGuide,
  round = 0,
): Relation | null {
  if (intent.kind === "pin") return pinHere(intent.edge, node.rect, guide, { to: intent.to, round });
  if (!anchor) return null;
  if (intent.kind === "stack") return stackHere(intent.dir, intent.anchor, node, anchor, guide.u, round);
  return alignHere(intent.edge, intent.anchor, node.rect, anchor.rect, guide.u, round);
}

/** Would `node` depend on itself through `anchor` (a relation loop)? */
export function wouldLoop(nodeId: string, anchorId: string, nodes: Node[]): boolean {
  const deps = new Map<string, string[]>();
  for (const n of nodes) {
    if (n.layer === "render" || !n.layout) continue;
    const out: string[] = [];
    const st = n.layout.stack;
    if (st) out.push(...STACK_DIRS.map((d) => st[d]).filter((x): x is string => !!x));
    for (const a of n.layout.align ?? []) out.push(a.node);
    deps.set(n.id, out);
  }
  const seen = new Set<string>();
  const stack = [anchorId];
  while (stack.length) {
    const id = stack.pop()!;
    if (id === nodeId) return true;
    if (seen.has(id)) continue;
    seen.add(id);
    stack.push(...(deps.get(id) ?? []));
  }
  return false;
}

/** The blocks that move when `id` moves: everything stacked or aligned to it, transitively. */
export function followersOf(id: string, nodes: Node[]): string[] {
  const out: string[] = [];
  const frontier = [id];
  while (frontier.length) {
    const cur = frontier.pop()!;
    for (const n of nodes) {
      if (n.layer === "render" || !n.layout || out.includes(n.id) || n.id === id) continue;
      const st = n.layout.stack;
      const on = (st && STACK_DIRS.some((d) => st[d] === cur)) || (n.layout.align ?? []).some((a) => a.node === cur);
      if (on) {
        out.push(n.id);
        frontier.push(n.id);
      }
    }
  }
  return out;
}

// --- keeping relations true while dragging ---------------------------------------------------

export interface FollowContext {
  width: number;
  height: number;
  u: number;
  /** Round gaps and offsets to this many u (1 while Snap is on), 0 for exact. */
  round: number;
  /** Where the layout put each related node (the stage's resolution, before this edit). */
  placements: Record<string, LayoutPlacement>;
  groups?: Record<string, Group>;
}

export interface FollowResult {
  /** Nodes whose relation knobs (or box, put back) changed. */
  nodes: Map<string, BoxNode>;
  /** A group member dragged past a neighbor: [member, the neighbor it passed]. */
  reorders: [string, string][];
  /** Groups dragged as a whole: their new pins. */
  groupPins: Map<string, Pins>;
}

/**
 * After an edit moved or resized 2D nodes (`before` → `after`, the slide's effective nodes), the
 * relations of the related ones, so the layout puts them where they were dragged: a stack's gap,
 * a pin's or an align's offset (when the anchor moved in the same edit, only the difference
 * counts, so blocks moved together keep their gap). A field the layout sizes (both edges pinned,
 * fit to text) snaps back. A flow group's member dragged along the flow reorders when it passes
 * a neighbor's center; all members dragged together move the group (a pinned group's pins).
 * Null when nothing needs to change.
 */
export function followEdit(before: Node[], after: Node[], ctx: FollowContext): FollowResult | null {
  const { width: W, height: H, u, round } = ctx;
  const size = { width: W, height: H };
  const old = new Map(before.map((n) => [n.id, n]));
  const px = (n: BoxNode) => boxToPx(n.box, size);
  const shift = (id: string, axis: "x" | "y"): number => {
    const a = old.get(id);
    const b = after.find((n) => n.id === id);
    if (!a || !b || a.layer === "render" || b.layer === "render") return 0;
    return axis === "x" ? ((b.box.x - a.box.x) / 100) * W : ((b.box.y - a.box.y) / 100) * H;
  };
  const edgeOf = (r: Rect, edge: string) =>
    edge === "left" ? r.x : edge === "center" ? r.x + r.w / 2 : edge === "right" ? r.x + r.w : edge === "top" ? r.y : edge === "middle" ? r.y + r.h / 2 : r.y + r.h;

  const nodes = new Map<string, BoxNode>();
  const reorders: [string, string][] = [];
  const groupPins = new Map<string, Pins>();

  for (const n of after) {
    const was = old.get(n.id);
    const place = ctx.placements[n.id];
    if (n.layer === "render" || !was || was.layer === "render" || !place) continue;
    const spec = n.layout;
    if (!spec || JSON.stringify(spec) !== JSON.stringify(was.layout)) continue; // the relation itself was edited
    const r0 = px(was);
    const r1 = px(n);
    if (r0.x === r1.x && r0.y === r1.y && r0.w === r1.w && r0.h === r1.h) continue;
    let layout: Layout = { ...spec };
    const box = { ...n.box };
    let touched = false;
    for (const axis of ["x", "y"] as const) {
      const sz = axis === "x" ? "w" : "h";
      const moved = r1[axis] !== r0[axis];
      const d = place.decided[axis];
      if (d === "stack" && place.stack?.axis === axis && moved && layout.stack) {
        const gap = gapForPosition(place.stack, r1[axis] - shift(place.stack.anchor, axis), u, round);
        if (gap !== (layout.stack.gap ?? 2)) {
          layout = { ...layout, stack: { ...layout.stack, gap } };
          touched = true;
        }
      } else if (d === "align" && place.align?.[axis] && moved) {
        const al = place.align[axis]!;
        const offset = offsetFor(edgeOf(r1, al.edge) - shift(al.anchor, axis), al.at, u, round);
        layout = { ...layout, align: (layout.align ?? []).map((a) => (a.node === al.anchor && a.edge === al.edge ? { ...a, offset } : a)) as Layout["align"] };
        touched = true;
      } else if (d === "pin") {
        if (place.decided[sz] === "pin") {
          box[axis] = was.box[axis];
          box[sz] = was.box[sz];
          touched = true;
        } else if (moved && place.pins && layout.pin) {
          const edge = (axis === "x" ? ["left", "right", "cx"] : ["top", "bottom", "cy"]).find((e) => place.pins![e as Edge] !== undefined) as Edge | undefined;
          const pin = edge && layout.pin[edge];
          if (edge && pin) {
            const offset = offsetFor(pinnedEdgeValue(r1, edge), place.pins[edge]!, u, round);
            layout = { ...layout, pin: { ...layout.pin, [edge]: { ...pin, offset } } };
            touched = true;
          }
        }
      }
      if (place.decided[sz] === "fit" && r1[sz] !== r0[sz]) {
        box[sz] = was.box[sz];
        touched = true;
      }
    }
    if (place.group) {
      const grp = place.group;
      const axis = grp.axis;
      const members = after.filter((m): m is BoxNode => m.layer !== "render" && m.layout?.group === grp.name);
      const delta = { x: r1.x - r0.x, y: r1.y - r0.y };
      const together =
        members.length > 1 &&
        members.every((m) => {
          const a = old.get(m.id);
          if (!a || a.layer === "render") return false;
          const ra = px(a);
          const rb = px(m);
          return Math.abs(rb.x - ra.x - delta.x) < 0.01 && Math.abs(rb.y - ra.y - delta.y) < 0.01;
        });
      if (together) {
        const gspec = ctx.groups?.[grp.name];
        if (grp.pins && gspec?.pin) {
          if (!groupPins.has(grp.name)) {
            const moved = { ...grp.box, x: grp.box.x + delta.x, y: grp.box.y + delta.y };
            const pin: Pins = { ...gspec.pin };
            for (const ax of ["x", "y"] as const) {
              if (!delta[ax]) continue;
              const edge = (ax === "x" ? ["left", "right", "cx"] : ["top", "bottom", "cy"]).find((e) => grp.pins![e as Edge] !== undefined) as Edge | undefined;
              const pv = edge && pin[edge];
              if (edge && pv) pin[edge] = { ...pv, offset: offsetFor(pinnedEdgeValue(moved, edge), grp.pins[edge]!, u, round) };
            }
            groupPins.set(grp.name, pin);
          }
          box.x = was.box.x;
          box.y = was.box.y;
          touched = true;
        }
      } else if (delta.x || delta.y) {
        const extent = (r: Rect) => (axis === "x" ? r.w : r.h);
        const c0 = r0[axis] + extent(r0) / 2;
        const c1 = r1[axis] + extent(r1) / 2;
        const centerOf = (m: BoxNode) => {
          const r = ctx.placements[m.id]?.rect ?? px(m);
          return r[axis] + extent(r) / 2;
        };
        const others = members.filter((m) => m.id !== n.id && m.layer === n.layer);
        const crossed =
          c1 > c0 ? others.filter((m) => centerOf(m) < c1 && centerOf(m) > c0).pop() : others.filter((m) => centerOf(m) > c1 && centerOf(m) < c0)[0];
        if (crossed) reorders.push([n.id, crossed.id]);
        box.x = was.box.x;
        box.y = was.box.y;
        touched = true;
      }
    }
    if (touched) nodes.set(n.id, { ...n, layout, box } as BoxNode);
  }
  return nodes.size || reorders.length || groupPins.size ? { nodes, reorders, groupPins } : null;
}
