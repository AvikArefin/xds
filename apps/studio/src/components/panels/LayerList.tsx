import { useState } from "react";
import type { Layer, Node, Project } from "@xds/protocol";
import { LAYER_LABELS } from "@xds/protocol";
import { api, type LibraryLogo } from "../../api";
import { hasVariant, isMasterNode, orientationOf, relationLabel, relationsOf } from "@xds/editor-core";
import { nodeLabel, slideNodes, useActiveSlide, useStudio } from "../../store";
import { SHAPES, SHAPE_LABELS, ShapePreview } from "../../stage/shapes";
import { Icon } from "../Icon";
import { IconButton, ListRow, Menu, MenuItem } from "../ui";

export function NodeRow({
  node,
  selected,
  locked,
  onSelect,
  extra,
  draggable,
  onDrop,
  tags,
  nested,
  relations,
}: {
  node: Node;
  selected: boolean;
  locked: boolean;
  onSelect: (e: React.MouseEvent) => void;
  extra?: React.ReactNode;
  draggable?: boolean;
  onDrop?: (fromId: string) => void;
  /** Small muted words after the name: "master", an orientation override. */
  tags?: string[];
  /** Listed under its group's row. */
  nested?: boolean;
  /** What holds the block, for the link icon's tooltip; empty: nothing. */
  relations?: string;
}) {
  const project = useStudio((s) => s.project);
  const readOnly = useStudio((s) => s.readOnly);
  const { toggleHidden, toggleLock } = useStudio.getState();
  return (
    <ListRow
      className={nested ? "nested" : undefined}
      label={
        <>
          {nodeLabel(node, project)}
          {relations ? (
            <span className="row-link" title={relations}>
              <Icon name="link" size={11} />
            </span>
          ) : null}
          {tags?.map((t) => (
            <span key={t} className="row-tag">
              {t}
            </span>
          ))}
        </>
      }
      title={relations ? `${node.id} · ${relations}` : node.id}
      selected={selected}
      hidden={!!node.hidden}
      dragType={draggable ? "text/x-xds-node" : undefined}
      dragId={node.id}
      onDropFrom={onDrop}
      onClick={onSelect}
      actions={
        <>
          {extra}
          <IconButton
            icon={node.hidden ? "eyeOff" : "eye"}
            title={node.hidden ? "Show" : "Hide"}
            size={12}
            disabled={readOnly}
            active={!!node.hidden}
            onClick={(e) => {
              e.stopPropagation();
              toggleHidden(node.id);
            }}
          />
          <IconButton
            icon={locked ? "lock" : "unlock"}
            title={locked ? "Unlock (editor only)" : "Lock (editor only)"}
            size={12}
            active={locked}
            onClick={(e) => {
              e.stopPropagation();
              toggleLock(node.id);
            }}
          />
        </>
      }
    />
  );
}

function AddMenu({ layer }: { layer: Layer }) {
  const project = useStudio((s) => s.project)!;
  const readOnly = useStudio((s) => s.readOnly);
  const { addText, addImage, addLibraryLogo, addShapeNode, setMode } = useStudio.getState();
  const [logos, setLogos] = useState<LibraryLogo[] | null>(null);
  const [showShapes, setShowShapes] = useState(false);

  if (layer === "type") {
    const roles = Object.entries(project.brand.typography ?? {});
    return (
      <Menu
        trigger={(toggle) => (
          <button type="button" className="btn small block" disabled={readOnly} onClick={toggle}>
            <Icon name="plus" size={12} /> New text…
          </button>
        )}
      >
        {(close) =>
          roles.length ? (
            roles.map(([name, role]) => (
              <MenuItem
                key={name}
                hint={role.level}
                onClick={() => {
                  addText(name);
                  close();
                }}
              >
                {name}
              </MenuItem>
            ))
          ) : (
            <div className="menu-note">
              No type roles yet. Declare one in{" "}
              <button
                type="button"
                className="link-btn"
                onClick={() => {
                  setMode("present");
                  close();
                }}
              >
                Present → Brand → Typography
              </button>
              .
            </div>
          )
        }
      </Menu>
    );
  }
  if (layer === "image") {
    // library logos are offered from the library list, registered or not
    const assets = (project.assets ?? []).filter((a) => (a.kind === "image" || a.kind === "svg") && !a.path.startsWith("xds:"));
    return (
      <Menu
        trigger={(toggle) => (
          <button
            type="button"
            className="btn small block"
            disabled={readOnly}
            onClick={() => {
              if (!logos) api.library().then((r) => setLogos(r.logos), () => setLogos([]));
              toggle();
            }}
          >
            <Icon name="plus" size={12} /> New image…
          </button>
        )}
      >
        {(close) => (
          <>
            <div className="menu-label">Library</div>
            {logos === null && <div className="menu-note">Loading…</div>}
            {logos?.map((l) => (
              <MenuItem
                key={l.id}
                hint={l.brand}
                onClick={() => {
                  addLibraryLogo(l);
                  close();
                }}
              >
                {l.file.replace(/\.[^.]+$/, "")}
              </MenuItem>
            ))}
            <div className="menu-sep" />
            <div className="menu-label">Project</div>
            {assets.length ? (
              assets.map((a) => (
                <MenuItem
                  key={a.id}
                  hint={a.path}
                  onClick={() => {
                    addImage(a.id);
                    close();
                  }}
                >
                  {a.id}
                </MenuItem>
              ))
            ) : (
              <div className="menu-note">No image assets. Put files in assets/ and register them in project.json.</div>
            )}
            <div className="menu-sep" />
            {!showShapes ? (
              <MenuItem onClick={() => setShowShapes(true)}>Shape…</MenuItem>
            ) : (
              <>
                <div className="menu-label">Shape (drawn, no file)</div>
                {SHAPES.map((shape) => (
                  <MenuItem
                    key={shape}
                    hint={<ShapePreview shape={shape} />}
                    onClick={() => {
                      addShapeNode(shape);
                      close();
                    }}
                  >
                    {SHAPE_LABELS[shape]}
                  </MenuItem>
                ))}
              </>
            )}
          </>
        )}
      </Menu>
    );
  }
  return null;
}

/** What holds a block, as one line for a tooltip ("2u below Headline · Left on the margin"). */
function relationsTitle(node: Node, nodes: Node[], project: Project): string {
  const name = (id: string) => {
    const n = nodes.find((x) => x.id === id);
    return n ? nodeLabel(n, project) : id;
  };
  return relationsOf(node)
    .filter((r) => r.kind !== "group")
    .map((r) => relationLabel(r, name))
    .join(" · ");
}

type Row = { kind: "node"; node: Node; inGroup?: string } | { kind: "group"; name: string; members: Node[] };

/**
 * The current layer's nodes on the active slide, front → back. A flow group's members are listed
 * together under the group's row (at the place of its front member): click the row to select
 * the group, fold it, or ungroup it.
 */
export function LayerList({ layer }: { layer: Layer }) {
  const slide = useActiveSlide();
  const selectedIds = useStudio((s) => s.selectedIds);
  const locked = useStudio((s) => s.locked);
  const readOnly = useStudio((s) => s.readOnly);
  const project = useStudio((s) => s.project)!;
  const [folded, setFolded] = useState<Record<string, boolean>>({});
  const { select, reorder, deleteSelection, ungroup } = useStudio.getState();
  const everything = slideNodes(project, slide);
  const all = everything.filter((n) => n.layer === layer);
  const own = all.filter((n) => !isMasterNode(project, n.id));
  const frontToBack = [...all].reverse();
  const groups = slide?.groups ?? {};

  const rows: Row[] = [];
  const placed = new Set<string>();
  for (const n of frontToBack) {
    const g = n.layer !== "render" ? n.layout?.group : undefined;
    if (g && groups[g]) {
      if (placed.has(g)) continue;
      placed.add(g);
      const members = frontToBack.filter((m) => m.layer !== "render" && m.layout?.group === g);
      rows.push({ kind: "group", name: g, members });
      if (!folded[g]) for (const m of members) rows.push({ kind: "node", node: m, inGroup: g });
    } else rows.push({ kind: "node", node: n });
  }

  return (
    <div className="side-panel">
      <div className="panel-head">
        <span className="panel-title">{LAYER_LABELS[layer]}</span>
        <span className="muted small">{all.length} on this slide</span>
      </div>
      <ul className="node-list">
        {rows.map((row) => {
          if (row.kind === "group") {
            const g = groups[row.name];
            const ids = row.members.map((m) => m.id);
            const whole = ids.length > 0 && ids.every((id) => selectedIds.includes(id));
            return (
              <ListRow
                key={`group:${row.name}`}
                className="group-row"
                label={
                  <>
                    <button
                      type="button"
                      className="fold"
                      title={folded[row.name] ? "Show the members" : "Fold"}
                      onClick={(e) => {
                        e.stopPropagation();
                        setFolded((f) => ({ ...f, [row.name]: !f[row.name] }));
                      }}
                    >
                      <Icon name={folded[row.name] ? "chevronRight" : "chevronDown"} size={11} />
                    </button>
                    <Icon name={g?.direction === "row" ? "columns" : "rows"} size={12} />
                    <span>{row.name}</span>
                    <span className="row-tag">{g?.direction ?? "column"} · {row.members.length}</span>
                  </>
                }
                title="A flow group: its members are laid out in order. Click to select the group."
                selected={whole}
                onClick={(e) => select(ids, e.shiftKey || e.metaKey ? { additive: true } : {})}
                actions={
                  !readOnly ? (
                    <IconButton
                      icon="ungroup"
                      title="Ungroup (⇧⌘G): the members stay where the flow left them"
                      size={12}
                      onClick={(e) => (e.stopPropagation(), ungroup(row.name))}
                    />
                  ) : null
                }
              />
            );
          }
          const n = row.node;
          const master = isMasterNode(project, n.id);
          const variant = hasVariant(n, orientationOf(project.format)) ? orientationOf(project.format) : undefined;
          const held = relationsTitle(n, everything, project);
          return (
            <NodeRow
              key={n.id}
              node={n}
              nested={!!row.inGroup}
              selected={selectedIds.includes(n.id)}
              locked={!!locked[n.id]}
              draggable={!master}
              tags={[...(master ? ["master"] : []), ...(variant ? [variant] : [])]}
              relations={held}
              onSelect={(e) => select([n.id], { toggle: e.shiftKey || e.metaKey })}
              onDrop={(fromId) => reorder(fromId, own.indexOf(n))}
              extra={
                selectedIds.includes(n.id) && !readOnly && !master ? (
                  <>
                    <IconButton icon="up" title="Bring forward" size={12} onClick={(e) => (e.stopPropagation(), reorder(n.id, "forward"))} />
                    <IconButton icon="down" title="Send backward" size={12} onClick={(e) => (e.stopPropagation(), reorder(n.id, "backward"))} />
                    <IconButton icon="trash" title="Delete (⌫)" size={12} onClick={(e) => (e.stopPropagation(), deleteSelection())} />
                  </>
                ) : null
              }
            />
          );
        })}
        {!all.length && <li className="muted small pad">Nothing on this layer yet.</li>}
      </ul>
      <div className="panel-foot">
        <AddMenu layer={layer} />
      </div>
    </div>
  );
}
