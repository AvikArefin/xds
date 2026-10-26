/**
 * A slide thumbnail. When a current render exists (the audit renders every slide into
 * cache/<hash>/slides/) it shows that PNG; otherwise a light schematic drawn from the document
 * over the newest render of the slide's scene the editor has (a neutral gray until then).
 * Cheap enough for a rail.
 */
import { memo, useState } from "react";
import { isAsset, isShape, type Asset, type Node, type Project, type Slide, type TypeNode } from "@xds/protocol";
import { effectiveNodes, effectiveSize } from "@xds/editor-core";
import { fileUrl } from "../api";
import { ShapeSvg, shapeStyle } from "../stage/shapes";
import { stackUnit } from "../stage/TypeLayer";
import { bandFor } from "../stage/typeStyle";
import { colorHex, layerOrder, useStudio } from "../store";

export const SlideThumb = memo(function SlideThumb({
  project,
  slide,
  index,
  cachedHash,
  width = 168,
}: {
  project: Project;
  slide: Slide;
  index: number;
  cachedHash: string | null;
  width?: number;
}) {
  const { width: W, height: H } = project.format;
  const scale = width / W;
  const height = Math.round(H * scale);
  const [failed, setFailed] = useState<string | null>(null);
  const scene = useStudio((s) => s.scenes[slide.id]?.image ?? null);
  const png = cachedHash ? `/api/files/cache/${cachedHash}/slides/${index + 1}-${encodeURIComponent(slide.id)}.png` : null;

  if (png && failed !== png) {
    return (
      <div className="thumb" style={{ width, height }}>
        <img src={png} alt="" width={width} height={height} onError={() => setFailed(png)} draggable={false} />
      </div>
    );
  }

  const order = layerOrder();
  const nodes = effectiveNodes(project, slide).filter((n) => !n.hidden);
  const sorted = [...nodes].sort((a, b) => order.indexOf(a.layer) - order.indexOf(b.layer));
  const assets = new Map<string, Asset>((project.assets ?? []).map((a) => [a.id, a]));

  return (
    <div className="thumb" style={{ width, height, background: "#222" }}>
      {scene?.url && <img className="thumb-scene" src={scene.url} alt="" width={width} height={height} draggable={false} />}
      {sorted.map((n) => {
        const b = n.box;
        const style: React.CSSProperties = {
          left: `${b.x}%`,
          top: `${b.y}%`,
          width: `${b.w}%`,
          height: `${b.h}%`,
          opacity: b.opacity ?? 1,
          transform: b.rotation ? `rotate(${b.rotation}deg)` : undefined,
        };
        if (n.layer === "image") {
          if (isShape(n.data)) {
            const u = stackUnit(project);
            const bw = (b.w / 100) * W;
            const bh = (b.h / 100) * H;
            return (
              <div key={n.id} className="thumb-image" style={style}>
                <ShapeSvg shape={n.data.shape} w={bw} h={bh} u={u} style={shapeStyle(n.data, project, null, u)} params={n.data.params ?? undefined} />
              </div>
            );
          }
          const d = isAsset(n.data) ? n.data : null;
          const a = d ? assets.get(d.asset) : undefined;
          return (
            <div key={n.id} className="thumb-image" style={style}>
              {a && d && <img src={fileUrl(a.path)} alt="" draggable={false} style={{ objectFit: d.fit === "fill" ? "fill" : d.fit ?? "contain" }} />}
            </div>
          );
        }
        const t = n as TypeNode;
        const role = project.brand.typography?.[t.data.role];
        const size = effectiveSize(t.data, role, bandFor(role?.level ?? "body", project).default) * scale;
        return (
          <div
            key={n.id}
            className="thumb-text"
            style={{
              ...style,
              fontSize: Math.max(2, size),
              color: colorHex(project, t.data.color ?? role?.color) ?? colorHex(project, "ink") ?? "#111",
              textAlign: t.data.align ?? "left",
              fontWeight: t.data.weight ?? role?.weight ?? 400,
            }}
          >
            {t.data.text}
          </div>
        );
      })}
    </div>
  );
});
