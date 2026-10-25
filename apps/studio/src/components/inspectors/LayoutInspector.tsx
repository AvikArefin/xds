/**
 * The Layout section (human-interaction §4 "Attach"): what holds a 2D block, as a list of
 * sentences ("2u below Headline", "Left on the margin"), each with its gap or offset and a ×
 * that detaches it (the box stays where it is). Attaching never moves anything: a new relation
 * is measured from where the block already is (editor-core `relations`).
 *
 * - **Pin** edges: the box diagram pins an edge to the nearest format line where it is; the
 *   row's menu picks another line;
 * - **Attach to a block**: below, above, right of, left of (a stack, ink to ink) or sharing an
 *   edge (an align), picked from the slide's blocks;
 * - **Fit height to text** for text blocks.
 * On the canvas, the knobs on a selected block's edges do the same by dragging (Overlay2D).
 */
import type { AlignTo, Node, Pin } from "@xds/protocol";
import {
  PIN_LINES,
  alignHere,
  axisOf,
  layoutSpecOf,
  lineLabel,
  naturalStackDir,
  pinHere,
  relationKey,
  relationLabel,
  relationsOf,
  stackHere,
  type Edge,
  type Relation,
  type StackDir,
} from "@xds/editor-core";
import { boxPx, nodeLabel, slideNodes, useActiveSlide, useStudio } from "../../store";
import { layoutGuide } from "../../stage/SlideStage";
import { Icon } from "../Icon";
import { Checkbox, IconButton, Menu, MenuItem, NumberField, Row, Section, Select } from "../ui";

type BoxNode = Exclude<Node, { layer: "render" }>;

const DIR_LABELS: Record<StackDir, string> = { below: "Below", above: "Above", rightOf: "Right of", leftOf: "Left of" };
const ALIGN_LABELS: Record<AlignTo["edge"], string> = {
  left: "Left edges",
  center: "Centers (x)",
  right: "Right edges",
  top: "Top edges",
  middle: "Middles (y)",
  bottom: "Bottom edges",
};

/** Geometry the attach helpers measure from: the resolved rect and the text's ink. */
function useGeometry() {
  const project = useStudio((s) => s.project)!;
  const layout = useStudio((s) => s.layout);
  const ink = useStudio((s) => s.ink);
  const { width: W, height: H } = project.format;
  return (n: BoxNode) => {
    const p = layout[n.id];
    const rect = p?.rect ?? boxPx(n.box, W, H);
    return { rect, ink: ink[n.id] ?? null };
  };
}

/** The box diagram: four edges and two center lines; click one to pin it where it is (or to unpin). */
function PinDiagram({ node }: { node: BoxNode }) {
  const project = useStudio((s) => s.project)!;
  const guide = useStudio((s) => s.guide);
  const snap = useStudio((s) => s.snap);
  const readOnly = useStudio((s) => s.readOnly);
  const { attach, detach } = useStudio.getState();
  const geo = useGeometry();
  const pins = node.layout?.pin ?? {};
  const lg = layoutGuide(project, guide);
  const toggle = (edge: Edge) => {
    const cur = pins[edge];
    if (cur) return detach(node.id, { kind: "pin", edge, to: cur.to, offset: cur.offset ?? 0 });
    attach(node.id, pinHere(edge, geo(node).rect, lg, { round: snap ? 1 : 0 }));
  };
  const bar = (edge: Edge, cls: string, title: string) => (
    <button
      type="button"
      className={`pin-bar ${cls}${pins[edge] ? " on" : ""}`}
      disabled={readOnly}
      title={pins[edge] ? `${title}: on ${lineLabel(pins[edge]!.to)} (click to unpin)` : `${title}: pin to the nearest line, where it is`}
      onClick={() => toggle(edge)}
    />
  );
  return (
    <div className="pin-diagram" aria-label="Pin edges">
      <div className="pin-box">
        {bar("top", "top", "Top")}
        {bar("bottom", "bottom", "Bottom")}
        {bar("left", "left", "Left")}
        {bar("right", "right", "Right")}
        {bar("cx", "cx", "Center")}
        {bar("cy", "cy", "Middle")}
      </div>
    </div>
  );
}

function RelationRow({ node, r, nodes }: { node: BoxNode; r: Relation; nodes: Node[] }) {
  const project = useStudio((s) => s.project)!;
  const readOnly = useStudio((s) => s.readOnly);
  const { attach, detach, select } = useStudio.getState();
  const name = (id: string) => {
    const n = nodes.find((x) => x.id === id);
    return n ? nodeLabel(n, project) : `${id} (missing)`;
  };
  const value = r.kind === "stack" ? r.gap : r.kind === "pin" || r.kind === "align" ? r.offset : null;
  const setValue = (v: number | undefined) => {
    if (v === undefined) return;
    if (r.kind === "stack") attach(node.id, { ...r, gap: v });
    else if (r.kind === "pin" || r.kind === "align") attach(node.id, { ...r, offset: v });
  };
  const anchor = r.kind === "stack" || r.kind === "align" ? r.node : null;
  return (
    <li className="relation-row">
      <Icon name={r.kind === "pin" ? "pin" : r.kind === "group" ? "group" : "link"} size={12} />
      <span className="relation-text">
        {relationLabel(r, name)}
        {anchor && (
          <button type="button" className="link-btn" title="Select it" onClick={() => select([anchor])}>
            →
          </button>
        )}
      </span>
      {r.kind === "pin" && (
        <Select<Pin["to"]>
          value={r.to}
          options={PIN_LINES.map((to) => ({ value: to, label: lineLabel(to) }))}
          disabled={readOnly}
          onChange={(to) => to && attach(node.id, { ...r, to })}
        />
      )}
      {value !== null && (
        <NumberField label={r.kind === "stack" ? "Gap" : "Off"} unit="u" value={value} step={0.5} min={-40} max={40} disabled={readOnly} onChange={setValue} />
      )}
      {r.kind !== "group" && (
        <IconButton
          icon="unlink"
          title="Detach: the block stays where it is"
          size={12}
          disabled={readOnly}
          onClick={() => detach(node.id, r)}
        />
      )}
    </li>
  );
}

/** "+ Attach to…": a stack or a shared edge with another block, measured where the blocks are. */
function AttachMenu({ node, others }: { node: BoxNode; others: BoxNode[] }) {
  const project = useStudio((s) => s.project)!;
  const guide = useStudio((s) => s.guide);
  const snap = useStudio((s) => s.snap);
  const readOnly = useStudio((s) => s.readOnly);
  const { attach } = useStudio.getState();
  const geo = useGeometry();
  const u = layoutGuide(project, guide).u;
  const round = snap ? 1 : 0;
  if (!others.length) return null;
  return (
    <Menu
      trigger={(toggle) => (
        <button type="button" className="btn small" disabled={readOnly} onClick={toggle} title="Attach this block to another one, where it is">
          <Icon name="link" size={12} /> Attach to…
        </button>
      )}
    >
      {(close) =>
        others.map((o) => {
          const me = geo(node);
          const it = geo(o);
          const dir = naturalStackDir(me.rect, it.rect);
          const axisOfDir = dir === "below" || dir === "above" ? "y" : "x";
          return (
            <div key={o.id} className="menu-group">
              <div className="menu-label">{nodeLabel(o, project)}</div>
              <MenuItem
                hint="where it is"
                onClick={() => {
                  attach(node.id, stackHere(dir, o.id, me, it, u, round));
                  close();
                }}
              >
                {DIR_LABELS[dir]} it
              </MenuItem>
              {(["left", "center", "right", "top", "middle", "bottom"] as AlignTo["edge"][])
                .filter((e) => axisOf(e) !== axisOfDir)
                .map((e) => (
                  <MenuItem
                    key={e}
                    hint="share the edge"
                    onClick={() => {
                      attach(node.id, alignHere(e, o.id, me.rect, it.rect, u, round));
                      close();
                    }}
                  >
                    {ALIGN_LABELS[e]}
                  </MenuItem>
                ))}
            </div>
          );
        })
      }
    </Menu>
  );
}

export function LayoutInspector({ nodes }: { nodes: BoxNode[] }) {
  const slide = useActiveSlide();
  const project = useStudio((s) => s.project);
  const readOnly = useStudio((s) => s.readOnly);
  const { patchLayout, groupSelection, detachLayout } = useStudio.getState();
  const all = slideNodes(project, slide);
  const single = nodes.length === 1 ? nodes[0] : null;
  const others = all.filter((n): n is BoxNode => n.layer !== "render" && !nodes.some((s) => s.id === n.id));
  const allText = nodes.every((n) => n.layer === "type");
  const fits = nodes.every((n) => n.layout?.fit === "text");
  const relations = single ? relationsOf(single).filter((r) => r.kind !== "fit") : [];
  const anyHeld = nodes.some((n) => !!layoutSpecOf(n));
  return (
    <Section title="Layout" defaultOpen>
      {single ? (
        <>
          <div className="layout-attach">
            <PinDiagram node={single} />
            <div className="layout-attach-side">
              <div className="muted small">
                Pin an edge to the nearest line, or attach to a block. Nothing moves: the relation is measured where the block is. On the
                canvas, drag a knob on the block's edge.
              </div>
              <AttachMenu node={single} others={others} />
            </div>
          </div>
          {relations.length > 0 ? (
            <ul className="relation-list">
              {relations.map((r) => (
                <RelationRow key={relationKey(r)} node={single} r={r} nodes={all} />
              ))}
            </ul>
          ) : (
            <div className="muted small">Not attached: the block sits at its own box in every format.</div>
          )}
        </>
      ) : (
        <div className="hint-row">
          <span className="muted small">{nodes.length} blocks selected.</span>
          {nodes.length > 1 && !nodes.some((n) => n.layout?.group) && (
            <>
              <button type="button" className="btn small" disabled={readOnly} onClick={() => groupSelection("column")} title="Group as a column (⌘G)">
                <Icon name="rows" size={12} /> Column
              </button>
              <button type="button" className="btn small" disabled={readOnly} onClick={() => groupSelection("row")} title="Group as a row">
                <Icon name="columns" size={12} /> Row
              </button>
            </>
          )}
          {anyHeld && (
            <button type="button" className="btn small ghost" disabled={readOnly} onClick={() => detachLayout(nodes.map((n) => n.id), "all")}>
              Detach all
            </button>
          )}
        </div>
      )}
      {allText && (
        <Row label="Height" hint="the box follows the laid-out text">
          <Checkbox
            checked={fits}
            disabled={readOnly}
            label="Fit to text"
            onChange={(v) => patchLayout(nodes.map((n) => n.id), (l) => ({ ...(l ?? {}), fit: v ? "text" : undefined }))}
          />
        </Row>
      )}
    </Section>
  );
}
