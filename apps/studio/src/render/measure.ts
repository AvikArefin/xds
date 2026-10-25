/**
 * measure(): the geometry the audit reads (data-models §5.1). The browser laid the 2D out, so
 * the browser measures it:
 * - 2D nodes: DOM bounds after rotation; type lines from Range.getClientRects merged per visual
 *   line, with the ink extent from canvas text metrics; the computed style; overflow;
 * - render nodes: where the scene renderer says each one landed (its scene meta), when given.
 * `layers`, `backgroundOnly` and `slidePng` are filled in by Python.
 */
import type { MeasuredNode, MeasuredStyle, Project, SceneMeta, SlideMeasure, TypeNode } from "@xds/protocol";
import { effectiveNodes } from "@xds/editor-core";
import { boxToPx, hasTreatment, transformedCorners, treatedExtent, type Point } from "@xds/editor-core";
import { toHex } from "../stage/color";
import { inkExtent, measureLines, rect } from "../stage/ink";
import { stackUnit } from "../stage/TypeLayer";
import type { StageHandle } from "../stage/SlideStage";

const r2 = (v: number) => Math.round(v * 100) / 100;

// --- type -------------------------------------------------------------------------------------

function measureType(node: TypeNode, el: HTMLElement, origin: DOMRect, project: Project, canvas: { w: number; h: number }): Partial<MeasuredNode> {
  const textEl = (el.querySelector("[data-xds-text]") as HTMLElement) ?? el;
  const cs = getComputedStyle(textEl);
  const size = parseFloat(cs.fontSize) || 0;
  const uppercase = cs.textTransform === "uppercase";
  const style: MeasuredStyle = {
    font: cs.fontFamily.split(",")[0].trim().replace(/^["']|["']$/g, ""),
    size: r2(size),
    weight: parseInt(cs.fontWeight, 10) || 400,
    lineHeight: r2(cs.lineHeight === "normal" ? size * 1.2 : parseFloat(cs.lineHeight)),
    letterSpacing: cs.letterSpacing === "normal" || !size ? 0 : Math.round((parseFloat(cs.letterSpacing) / size) * 10000) / 10000,
    color: toHex(cs.color) ?? "#000000",
    uppercase,
    italic: cs.fontStyle === "italic" || cs.fontStyle.startsWith("oblique"),
  };
  const lines = measureLines(textEl, origin);
  const boxOverflow = textEl.offsetHeight > el.clientHeight + 0.5 || textEl.scrollWidth > el.clientWidth + 0.5;
  const canvasOverflow = lines.some(
    (l) => l.rect.x < -0.5 || l.rect.y < -0.5 || l.rect.x + l.rect.w > canvas.w + 0.5 || l.rect.y + l.rect.h > canvas.h + 0.5,
  );
  const role = project.brand?.typography?.[node.data.role];
  const out: Partial<MeasuredNode> = {
    lines,
    style,
    overflow: boxOverflow || canvasOverflow,
    contentHeight: textEl.offsetHeight,
    role: node.data.role,
    align: node.data.align ?? "left",
    decorative: node.data.decorative ?? false,
  };
  if (role?.level) out.level = role.level;
  if (node.data.group) out.group = node.data.group;
  // Treated or rotated text: the ink's corners on the canvas (box space → skew → rotation), so the
  // audit can mask it where axis-aligned line rects would be wrong (data-models §5.1).
  const treated = hasTreatment(node.data) || !!node.box.rotation;
  if (treated) {
    const u = stackUnit(project);
    const box = boxToPx(node.box, { width: canvas.w, height: canvas.h });
    const b = el.getBoundingClientRect();
    const r = { x: b.left - origin.left, y: b.top - origin.top, w: box.w, h: box.h };
    // The DOM box is the rotated AABB; the unrotated box's top-left is where the wrapper would sit
    // without its transform. The stage places it at the resolved rect, which the AABB is centered on.
    const center = { x: r.x + b.width / 2, y: r.y + b.height / 2 };
    const unrotated = { x: center.x - box.w / 2, y: center.y - box.h / 2, w: box.w, h: box.h };
    const ext = inkExtent(el) ?? { top: 0, bottom: box.h, left: 0, right: box.w };
    const grown = hasTreatment(node.data) ? treatedExtent(node.data, ext, u) : ext;
    const local = { x: grown.left, y: grown.top, w: grown.right - grown.left, h: grown.bottom - grown.top };
    const corners: Point[] = transformedCorners(local, unrotated, node.box.rotation ?? 0, node.data.skew ?? 0);
    out.inkPolygon = corners.map(([x, y]) => [r2(x), r2(y)]);
    out.treated = true;
  }
  return out;
}

// --- all ----------------------------------------------------------------------------------

export async function measure(handle: StageHandle, project: Project, slideId: string, scene?: SceneMeta | null): Promise<SlideMeasure> {
  const slide = project.slides.find((s) => s.id === slideId)!;
  const width = project.format.width;
  const height = project.format.height;
  const root = handle.root!;
  const origin = root.getBoundingClientRect();
  const nodes: MeasuredNode[] = [];

  for (const node of effectiveNodes(project, slide)) {
    if (node.hidden) continue;
    if (node.layer === "render") {
      const at = scene?.nodes?.[node.id];
      if (at) nodes.push({ id: node.id, layer: "render", box: rect(r2(at.rect.x), r2(at.rect.y), r2(at.rect.w), r2(at.rect.h)) });
      continue;
    }
    const el = root.querySelector<HTMLElement>(`[data-node-id="${CSS.escape(node.id)}"]`);
    if (!el) continue;
    const b = el.getBoundingClientRect();
    const m: MeasuredNode = { id: node.id, layer: node.layer, box: rect(b.left - origin.left, b.top - origin.top, b.width, b.height) };
    if (node.layer === "type") Object.assign(m, measureType(node, el, origin, project, { w: width, h: height }));
    nodes.push(m);
  }
  return { slideId, width, height, nodes };
}
