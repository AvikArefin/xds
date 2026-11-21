/**
 * <SlideStage> draws one slide at the format's native pixel size: the scene (the slide's
 * Blender scene, as Blender rendered it), then 2D images and ornaments, then type. The editor wraps
 * it in a CSS-scaled container and adds handles; the /render page draws it bare. Both use this
 * component, so they cannot disagree on anything the browser draws.
 */
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import type { ImageNode, Layer, Project, TypeNode } from "@xds/protocol";
import { LAYERS } from "@xds/protocol";
import {
  boxToPx,
  effectiveNodes,
  fallbackGuide,
  hasRelations,
  layoutSpecOf,
  resolveLayout,
  type LayoutGuide,
  type LayoutItem,
  type LayoutPlacement,
} from "@xds/editor-core";
import type { Guide } from "../types";
import { ImageLayer } from "./ImageLayer";
import { Readiness, ReadinessProvider, useFailure } from "./readiness";
import { SceneLayer } from "./SceneLayer";
import { ProjectFonts, TypeLayer, type TextInk } from "./TypeLayer";

/** The engine's view of the format: the guide from the server, else derived from the size. */
export function layoutGuide(project: Project, guide?: Guide | null): LayoutGuide {
  const { width, height } = project.format;
  if (!guide) return fallbackGuide(width, height);
  return { width, height, u: guide.u, margins: guide.margins, safeZones: guide.safe_zones ?? [] };
}

export interface StageStatus {
  /** Nothing pending and no error. */
  ready: boolean;
  /** Human labels of what is still loading, e.g. "fonts: Satoshi 700", "scene: rendering". */
  waiting: string[];
  /** A fatal problem (unknown slide, a failed image or scene). */
  error: string | null;
}

/** Imperative access for measure() and the render page. */
export interface StageHandle {
  root: HTMLDivElement | null;
  readiness: Readiness;
}

export interface SlideStageProps {
  project: Project;
  slideId: string;
  /** Source hash (cache-busts asset URLs). */
  hash?: string;
  /** The format guide from /api/project (type band defaults); derived locally when absent. */
  guide?: Guide | null;
  /** The rendered scene's image URL (undefined: not rendered yet). */
  sceneUrl?: string;
  /** Layers to show (default: all). Hidden layers stay mounted (CSS visibility), so nothing reloads. */
  visibleLayers?: Layer[];
  /** Layers to mount at all (default: all). `xds measure` mounts only "type". */
  mountLayers?: Layer[];
  /** The resolved layout relations (every 2D node a pin, align, stack or fit decided), whenever they change. */
  onLayout?: (placements: Map<string, LayoutPlacement>) => void;
  /** The sizes `fitWidth` chose for text blocks (node id → px), whenever they change. */
  onFit?: (sizes: Map<string, number>) => void;
  /** Each text block's measured ink (relative to its box), whenever it changes (editor: attaching measures from it). */
  onInk?: (ink: Map<string, TextInk>) => void;
  mode?: "render" | "editor";
  /** Editor handles per layer, drawn above that layer's content (wrapper has pointer-events: none). */
  layerOverlay?: Partial<Record<Layer, ReactNode>>;
  onStatus?: (s: StageStatus) => void;
  /** Filled with imperative access (render page / measure). */
  handleRef?: { current: StageHandle | null };
  /** Node currently being edited inline on the canvas. */
  editingNodeId?: string | null;
  className?: string;
}

export function SlideStage(props: SlideStageProps) {
  const { project, slideId, mode = "editor" } = props;
  const width = project.format.width;
  const height = project.format.height;
  const slide = project.slides.find((s) => s.id === slideId);
  const readiness = useMemo(() => new Readiness(), []);
  const rootRef = useRef<HTMLDivElement>(null);

  const visible = new Set(props.visibleLayers ?? LAYERS);
  const mounted = new Set(props.mountLayers ?? LAYERS);

  // The project's master nodes come first, so they sit behind the slide's own nodes of a layer.
  const byLayer = useMemo(() => {
    const nodes = effectiveNodes(project, slide).filter((n) => !n.hidden);
    return {
      image: nodes.filter((n): n is ImageNode => n.layer === "image"),
      type: nodes.filter((n): n is TypeNode => n.layer === "type"),
    };
  }, [project, slide]);

  // --- layout relations: pins, aligns, stacks, fit, groups (editor-core `resolveLayout`) -----
  const flat = useMemo(() => [...byLayer.image, ...byLayer.type], [byLayer]);
  const needsInk = useMemo(() => flat.some((n) => hasRelations(layoutSpecOf(n))), [flat]);
  const [ink, setInk] = useState<Map<string, TextInk>>(() => new Map());
  const onFitRef = useRef(props.onFit);
  onFitRef.current = props.onFit;
  const onInkRef = useRef(props.onInk);
  onInkRef.current = props.onInk;
  const fittedRef = useRef("");
  const onInk = useCallback((m: Map<string, TextInk>) => {
    setInk(m);
    onInkRef.current?.(m);
    const sizes = new Map<string, number>();
    for (const [id, i] of m) if (i.fittedSize !== undefined) sizes.set(id, i.fittedSize);
    const key = JSON.stringify([...sizes]);
    if (key !== fittedRef.current) {
      fittedRef.current = key;
      onFitRef.current?.(sizes);
    }
  }, []);
  const lg = useMemo(() => layoutGuide(project, props.guide), [project, props.guide]);
  const placements = useMemo(() => {
    if (!needsInk) return new Map<string, LayoutPlacement>();
    const items: LayoutItem[] = flat.map((n) => {
      const r = boxToPx(n.box, { width, height });
      const i = ink.get(n.id);
      return {
        id: n.id,
        rect: { x: r.x, y: r.y, w: r.w, h: r.h },
        ink: i ? { top: i.top, bottom: i.bottom, left: i.left, right: i.right } : null,
        contentHeight: i?.contentHeight ?? null,
        layout: layoutSpecOf(n),
      };
    });
    return resolveLayout(items, lg, slide?.groups ?? {});
  }, [needsInk, flat, ink, lg, width, height, slide?.groups]);
  const onLayoutRef = useRef(props.onLayout);
  onLayoutRef.current = props.onLayout;
  useEffect(() => {
    onLayoutRef.current?.(placements);
  }, [placements]);

  // The scene's colors are Blender's, known only from its picture: a text or shape without a
  // color takes the brand's "ink" (or the color that reads best on white); the audit checks
  // the contrast against the real pixels.
  const bg = null;

  // status reporting
  const onStatus = props.onStatus;
  useEffect(() => {
    const report = () => {
      const waiting = readiness.waiting();
      const error = readiness.error();
      onStatus?.({ ready: waiting.length === 0 && !error, waiting, error });
    };
    report();
    return readiness.subscribe(report);
  }, [readiness, onStatus]);

  useEffect(() => {
    if (props.handleRef) props.handleRef.current = { root: rootRef.current, readiness };
  });

  return (
    <ReadinessProvider value={readiness}>
      <StageErrors slideMissing={!slide ? slideId : null} />
      <ProjectFonts project={project} />
      <div
        ref={rootRef}
        className={props.className}
        data-slide-id={slideId}
        style={{ position: "relative", width, height, overflow: "hidden", isolation: "isolate" }}
      >
        {slide &&
          LAYERS.map((layer, i) => {
            const show = visible.has(layer);
            return (
              <div
                key={layer}
                data-layer-root={layer}
                style={{
                  position: "absolute",
                  inset: 0,
                  zIndex: i + 1,
                  visibility: show ? "visible" : "hidden",
                  opacity: show ? 1 : 0,
                  pointerEvents: "none",
                }}
              >
                {!mounted.has(layer) ? null : layer === "render" ? (
                  <SceneLayer width={width} height={height} url={props.sceneUrl} waitForImage={mode === "render"} />
                ) : layer === "image" ? (
                  <ImageLayer
                    nodes={byLayer.image}
                    project={project}
                    hash={props.hash}
                    width={width}
                    height={height}
                    placements={placements}
                    background={bg}
                    guide={props.guide}
                  />
                ) : (
                  <TypeLayer
                    nodes={byLayer.type}
                    project={project}
                    background={bg}
                    guide={props.guide}
                    width={width}
                    height={height}
                    placements={placements}
                    needsInk={needsInk || mode === "editor"}
                    onInk={onInk}
                    editingNodeId={props.editingNodeId}
                  />
                )}
                {props.layerOverlay?.[layer] && (
                  <div data-layer-overlay={layer} style={{ position: "absolute", inset: 0, pointerEvents: "none" }}>
                    {props.layerOverlay[layer]}
                  </div>
                )}
              </div>
            );
          })}
      </div>
    </ReadinessProvider>
  );
}

function StageErrors({ slideMissing }: { slideMissing: string | null }) {
  useFailure("stage:slide", slideMissing ? `no slide '${slideMissing}' in the project` : null);
  return null;
}
