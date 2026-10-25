import { describe, expect, it } from "vitest";
import type { Node, TypeNode } from "@xds/protocol";
import { boxToPx } from "./box";
import { fallbackGuide, resolveLayout, type LayoutItem } from "./layout";
import {
  alignHere,
  connectorIntent,
  followEdit,
  followersOf,
  naturalStackDir,
  pinHere,
  relationForIntent,
  relationLabel,
  relationsOf,
  stackHere,
  withRelation,
  withoutRelation,
  wouldLoop,
} from "./relations";

const W = 1080;
const H = 1350;
const guide = fallbackGuide(W, H); // u = 8, margin 64
const size = { width: W, height: H };

function text(id: string, x: number, y: number, w = 40, h = 6, layout?: TypeNode["layout"]): TypeNode {
  return { id, layer: "type", box: { x, y, w, h }, data: { text: id, role: "body" }, ...(layout ? { layout } : {}) };
}

/** Where the layout puts every node (no ink: boxes stand for the ink). */
function resolve(nodes: Node[], groups = {}) {
  const items: LayoutItem[] = nodes.map((n) => {
    const r = boxToPx((n as TypeNode).box, size);
    return { id: n.id, rect: { x: r.x, y: r.y, w: r.w, h: r.h }, layout: (n as TypeNode).layout ?? null };
  });
  return resolveLayout(items, guide, groups);
}

const name = (id: string) => id.toUpperCase();

describe("reading relations", () => {
  it("lists what holds a block as sentences", () => {
    const n = text("sub", 5, 20, 40, 6, {
      stack: { below: "title", gap: 2 },
      pin: { left: { to: "margin", offset: 1 } },
      fit: "text",
      group: "intro",
    });
    expect(relationsOf(n).map((r) => relationLabel(r, name))).toEqual([
      "In group intro",
      "2u below TITLE",
      "Left on the margin, +1u",
      "Height fits the text",
    ]);
  });

  it("sets one relation, replacing what it conflicts with, and removes one", () => {
    let l = withRelation(undefined, { kind: "pin", edge: "left", to: "margin", offset: 0 });
    l = withRelation(l, { kind: "pin", edge: "cx", to: "center", offset: 0 }); // a center pin drops left/right
    expect(l).toEqual({ pin: { cx: { to: "center", offset: 0 } } });
    l = withRelation(l, { kind: "align", edge: "top", node: "a", offset: 0 });
    l = withRelation(l, { kind: "stack", dir: "below", node: "b", gap: 3 }); // a stack wins its axis over an align
    expect(l).toEqual({ pin: { cx: { to: "center", offset: 0 } }, stack: { below: "b", gap: 3 } });
    l = withRelation(l, { kind: "pin", edge: "top", to: "margin", offset: 0 }); // a pin on that axis is what was asked for
    expect(l?.stack).toBeUndefined();
    expect(withoutRelation(l, { kind: "pin", edge: "cx", to: "center", offset: 0 })).toEqual({ pin: { top: { to: "margin", offset: 0 } } });
    expect(withoutRelation({ fit: "text" }, { kind: "fit" })).toBeUndefined();
  });
});

describe("attaching where things are", () => {
  it("pins an edge to the nearest line, measured so the block doesn't move", () => {
    const rect = { x: 72, y: 300, w: 400, h: 80 };
    const p = pinHere("left", rect, guide);
    expect(p).toEqual({ kind: "pin", edge: "left", to: "margin", offset: 1 }); // 72 = margin 64 + 1u
    const placed = resolve([text("t", (72 / W) * 100, (300 / H) * 100, (400 / W) * 100, (80 / H) * 100, withRelation(undefined, p))]);
    expect(placed.get("t")!.rect.x).toBeCloseTo(72);
    expect(pinHere("right", { x: 600, y: 0, w: 416, h: 10 }, guide).to).toBe("margin"); // 1016 = 1080 - 64
    expect(pinHere("cx", { x: 340, y: 0, w: 400, h: 10 }, guide)).toMatchObject({ to: "center", offset: 0 });
    expect(pinHere("top", { x: 0, y: 460, w: 10, h: 10 }, guide)).toMatchObject({ to: "third", offset: 1.25 }); // 450 + 10
    expect(pinHere("left", rect, guide, { round: 1, to: "edge" })).toMatchObject({ to: "edge", offset: 9 });
  });

  it("stacks ink to ink and aligns edges, measured from the current geometry", () => {
    const anchor = { rect: { x: 64, y: 100, w: 400, h: 100 }, ink: { top: 10, bottom: 90 } };
    const node = { rect: { x: 64, y: 210, w: 400, h: 60 }, ink: { top: 6, bottom: 50 } };
    // ink: anchor ends at 190, node starts at 216 → 26 px = 3.25u
    expect(stackHere("below", "a", node, anchor, 8)).toEqual({ kind: "stack", dir: "below", node: "a", gap: 3.25 });
    expect(stackHere("below", "a", node, anchor, 8, 1).gap).toBe(3);
    expect(alignHere("center", "a", { x: 100, y: 0, w: 200, h: 10 }, { x: 64, y: 0, w: 400, h: 10 }, 8)).toMatchObject({ offset: -8 }); // centers 200 vs 264
    expect(naturalStackDir(node.rect, anchor.rect)).toBe("below");
    expect(naturalStackDir({ x: 600, y: 120, w: 100, h: 40 }, anchor.rect)).toBe("rightOf");
  });

  it("reads what a connector drag means", () => {
    const me = { x: 100, y: 500, w: 300, h: 100 };
    const above = { id: "above", rect: { x: 100, y: 300, w: 300, h: 100 } };
    const beside = { id: "beside", rect: { x: 600, y: 480, w: 200, h: 100 } };
    const targets = [above, beside];
    // the top knob onto a block above: stack below it
    expect(connectorIntent("top", me, { x: 200, y: 350 }, targets, guide)).toEqual({ kind: "stack", dir: "below", anchor: "above" });
    // the top knob onto a block beside: share the top edge
    expect(connectorIntent("top", me, { x: 700, y: 500 }, targets, guide)).toEqual({ kind: "align", edge: "top", anchor: "beside" });
    // the right knob onto the block to the right: stack left of it
    expect(connectorIntent("right", me, { x: 700, y: 520 }, targets, guide)).toEqual({ kind: "stack", dir: "leftOf", anchor: "beside" });
    // onto empty canvas: the nearest line on that edge's axis
    expect(connectorIntent("left", me, { x: 70, y: 900 }, targets, guide)).toMatchObject({ kind: "pin", edge: "left", to: "margin" });
    expect(connectorIntent("bottom", me, { x: 300, y: 900 }, targets, guide)).toMatchObject({ kind: "pin", edge: "bottom", to: "two-thirds" });
    // and the relation it makes keeps the block where it is
    const r = relationForIntent({ kind: "stack", dir: "below", anchor: "above" }, { rect: me }, { rect: above.rect }, guide);
    expect(r).toEqual({ kind: "stack", dir: "below", node: "above", gap: 12.5 });
  });

  it("refuses loops and finds the followers", () => {
    const nodes: Node[] = [
      text("a", 5, 5),
      text("b", 5, 15, 40, 6, { stack: { below: "a", gap: 2 } }),
      text("c", 5, 25, 40, 6, { align: [{ node: "b", edge: "left", offset: 0 }] }),
    ];
    expect(wouldLoop("a", "c", nodes)).toBe(true); // a below c, c holds on b, b on a
    expect(wouldLoop("c", "a", nodes)).toBe(false);
    expect(followersOf("a", nodes).sort()).toEqual(["b", "c"]);
  });
});

describe("following a drag", () => {
  const ctx = (nodes: Node[], groups = {}) => ({
    width: W,
    height: H,
    u: 8,
    round: 1,
    placements: Object.fromEntries(resolve(nodes, groups)),
    groups,
  });
  const move = (n: TypeNode, dyPx: number, dxPx = 0): TypeNode => ({
    ...n,
    box: { ...n.box, x: n.box.x + (100 * dxPx) / W, y: n.box.y + (100 * dyPx) / H },
  });

  it("dragging a stacked block changes its gap", () => {
    const a = text("a", 5, 10);
    const b = text("b", 5, 30, 40, 6, { stack: { below: "a", gap: 2 } });
    const before: Node[] = [a, b];
    const placed = ctx(before);
    const atRest = { ...b, box: { ...b.box, y: (100 * placed.placements.b.rect.y) / H } };
    const r = followEdit([a, atRest], [a, move(atRest, 16)], placed)!;
    expect((r.nodes.get("b") as TypeNode).layout?.stack).toEqual({ below: "a", gap: 4 });
  });

  it("blocks moved together keep their gap; a pin's offset follows", () => {
    const a = text("a", 5, 10, 40, 6, { pin: { top: { to: "margin", offset: 0 } } });
    const b = text("b", 5, 30, 40, 6, { stack: { below: "a", gap: 2 } });
    const placed = ctx([a, b]);
    const at = (n: TypeNode) => ({ ...n, box: { ...n.box, y: (100 * placed.placements[n.id].rect.y) / H } });
    const r = followEdit([at(a), at(b)], [move(at(a), 24), move(at(b), 24)], placed)!;
    expect((r.nodes.get("a") as TypeNode).layout?.pin?.top).toEqual({ to: "margin", offset: 3 });
    expect(r.nodes.has("b")).toBe(false); // its gap is unchanged
  });

  it("in a flow group, dragging past a neighbor reorders; dragging all moves the group", () => {
    const groups = { intro: { direction: "column" as const, gap: 2, pin: { top: { to: "margin" as const, offset: 0 }, left: { to: "margin" as const, offset: 0 } } } };
    const a = text("a", 5, 5, 40, 6, { group: "intro" });
    const b = text("b", 5, 20, 40, 6, { group: "intro" });
    const placed = ctx([a, b], groups);
    const at = (n: TypeNode) => {
      const r = placed.placements[n.id].rect;
      return { ...n, box: { ...n.box, x: (100 * r.x) / W, y: (100 * r.y) / H } };
    };
    const past = followEdit([at(a), at(b)], [move(at(a), 200), at(b)], placed)!;
    expect(past.reorders).toEqual([["a", "b"]]);
    const all = followEdit([at(a), at(b)], [move(at(a), 40, 16), move(at(b), 40, 16)], placed)!;
    expect(all.groupPins.get("intro")).toEqual({ top: { to: "margin", offset: 5 }, left: { to: "margin", offset: 2 } });
  });

  it("nothing related: nothing to do", () => {
    const a = text("a", 5, 10);
    expect(followEdit([a], [move(a, 10)], ctx([a]))).toBeNull();
  });
});
