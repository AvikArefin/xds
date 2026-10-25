/**
 * The editable canvas: the same <SlideStage> the export renders, scaled with a CSS transform,
 * plus the editor's overlays (guides, selection handles, audit regions) and, in Scene mode, the
 * 3D interaction layer (Overlay3D). The scene picture comes from the scene loop (store/scene.ts).
 */
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import type { Finding } from "@xds/protocol";
import { LAYERS } from "@xds/protocol";
import { SlideStage } from "../../stage";
import { getSlide, nodesOf, useStudio } from "../../store";
import { importModel } from "../commands";
import { useLiveRules } from "../../hooks/useLiveRules";
import { LiveFindings } from "./LiveFindings";
import { AuditOverlay, GuidesOverlay, findingAt } from "./Overlays";
import { Overlay2D } from "./Overlay2D";
import { Overlay3D } from "./Overlay3D";
import { SceneStatus } from "./SceneStatus";

const PAD = 48;

export function EditableStage() {
  const project = useStudio((s) => s.project)!;
  const guide = useStudio((s) => s.guide);
  const hash = useStudio((s) => s.hash);
  const slideId = useStudio((s) => s.activeSlideId);
  const mode = useStudio((s) => s.mode);
  const hiddenLayers = useStudio((s) => s.hiddenLayers);
  const zoomSetting = useStudio((s) => s.zoom);
  const fitZoom = useStudio((s) => s.fitZoom);
  const showGuides = useStudio((s) => s.showGuides);
  const showAudit = useStudio((s) => s.showAudit);
  const report = useStudio((s) => s.report);
  const highlight = useStudio((s) => s.hoverFinding);
  const focusRect = useStudio((s) => s.focusRect);
  const readOnly = useStudio((s) => s.readOnly);
  const syncLayout = useStudio((s) => s.syncLayout);
  const setFitted = useStudio((s) => s.setFitted);
  const setInk = useStudio((s) => s.setInk);
  const [hoverFinding, setHoverFinding] = useState<Finding | null>(null);
  const sceneUrl = useStudio((s) => s.scenes[s.activeSlideId]?.image?.url);
  const [status, setStatus] = useState<{ waiting: string[]; error: string | null }>({ waiting: [], error: null });
  const viewportRef = useRef<HTMLDivElement>(null);
  const frameRef = useRef<HTMLDivElement>(null);

  const onStatus = useCallback(
    (s: { waiting: string[]; error: string | null }) =>
      setStatus((prev) =>
        prev.error === s.error && prev.waiting.join("|") === s.waiting.join("|") ? prev : { waiting: s.waiting, error: s.error },
      ),
    [],
  );

  const { width: W, height: H } = project.format;
  const zoom = zoomSetting === "fit" ? fitZoom : zoomSetting;
  const liveFindings = useStudio((s) => s.liveFindings);
  useLiveRules(frameRef, zoom);

  // fit zoom follows the viewport size
  useLayoutEffect(() => {
    const el = viewportRef.current;
    if (!el) return;
    const update = () => {
      const z = Math.min((el.clientWidth - PAD * 2) / W, (el.clientHeight - PAD * 2) / H);
      useStudio.getState().setFitZoom(Math.max(0.05, Math.floor(z * 1000) / 1000));
    };
    update();
    const ro = new ResizeObserver(update);
    ro.observe(el);
    return () => ro.disconnect();
  }, [W, H]);

  // zoom to a finding / node
  useEffect(() => {
    if (!focusRect || focusRect.slideId !== slideId) return;
    const el = viewportRef.current;
    if (!el) return;
    const st = useStudio.getState();
    let z = st.zoom === "fit" ? st.fitZoom : st.zoom;
    const fits = focusRect.w * z <= el.clientWidth * 0.8 && focusRect.h * z <= el.clientHeight * 0.8;
    if (!fits) {
      z = Math.max(0.05, Math.min((el.clientWidth * 0.6) / Math.max(focusRect.w, 1), (el.clientHeight * 0.6) / Math.max(focusRect.h, 1)));
      st.setZoom(z);
    } else if (focusRect.w * z < 80 && focusRect.h * z < 80) {
      z = Math.min(4, Math.max(z, 120 / Math.max(focusRect.w, focusRect.h, 1)));
      st.setZoom(z);
    }
    requestAnimationFrame(() => {
      const frame = frameRef.current;
      if (!frame) return;
      const cx = frame.offsetLeft + (focusRect.x + focusRect.w / 2) * z;
      const cy = frame.offsetTop + (focusRect.y + focusRect.h / 2) * z;
      el.scrollTo({ left: cx - el.clientWidth / 2, top: cy - el.clientHeight / 2, behavior: "smooth" });
    });
  }, [focusRect, slideId]);

  // wheel: Cmd/Ctrl zooms the viewport (Overlay3D sizes the scene with a plain wheel)
  useEffect(() => {
    const el = viewportRef.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      if (!(e.ctrlKey || e.metaKey)) return;
      e.preventDefault();
      useStudio.getState().zoomBy(Math.exp(-e.deltaY * 0.01));
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, []);

  // --- audit regions for this slide ---------------------------------------------------------
  const findings = showAudit ? (report?.findings ?? []).filter((f) => f.slideId === slideId && f.status !== "waived" && f.region) : [];
  const onFrameMove = (e: React.PointerEvent) => {
    if (!findings.length) return;
    const r = frameRef.current!.getBoundingClientRect();
    const f = findingAt(findings, (e.clientX - r.left) / zoom, (e.clientY - r.top) / zoom);
    if (f !== hoverFinding) setHoverFinding(f);
  };

  const slide = getSlide(project, slideId);
  if (!slide) return <div className="viewport empty">No slide.</div>;
  const hasRender = nodesOf(slide).some((n) => n.layer === "render");

  return (
    <div
      ref={viewportRef}
      className={`viewport mode-${mode}`}
      onPointerDown={(e) => {
        // clicks on the gray area around the slide clear the selection
        if (e.target === e.currentTarget || (e.target as HTMLElement).classList.contains("stage-scroll"))
          useStudio.getState().clearSelection();
      }}
      onDragOver={(e) => {
        if (e.dataTransfer.types.includes("Files")) e.preventDefault();
      }}
      onDrop={(e) => {
        const f = [...e.dataTransfer.files].find((x) => /\.(glb|gltf)$/i.test(x.name));
        if (!f) return;
        e.preventDefault();
        if (readOnly) return;
        void importModel(f);
      }}
    >
      <div className="stage-scroll" style={{ width: W * zoom + PAD * 2, height: H * zoom + PAD * 2, padding: PAD }}>
        <div
          ref={frameRef}
          className="stage-frame"
          style={{ width: W * zoom, height: H * zoom }}
          onPointerMove={onFrameMove}
          onPointerLeave={() => setHoverFinding(null)}
        >
          <div className="stage-scale" style={{ width: W, height: H, transform: `scale(${zoom})` }}>
            <SlideStage
              project={project}
              slideId={slideId}
              hash={hash}
              guide={guide}
              sceneUrl={sceneUrl}
              mode="editor"
              visibleLayers={LAYERS.filter((l) => !hiddenLayers.includes(l))}
              onStatus={onStatus}
              onLayout={syncLayout}
              onFit={setFitted}
              onInk={setInk}
            />
          </div>
          {showGuides && guide && mode !== "present" && <GuidesOverlay guide={guide} W={W} H={H} zoom={zoom} />}
          {showAudit && liveFindings.length > 0 && <LiveFindings findings={liveFindings} W={W} H={H} zoom={zoom} />}
          {findings.length > 0 && (
            <AuditOverlay findings={findings} W={W} H={H} zoom={zoom} hover={hoverFinding} highlight={highlight} />
          )}
          {mode === "render" && <Overlay3D W={W} H={H} zoom={zoom} />}
          {mode !== "present" && mode !== "render" && <Overlay2D layer={mode} W={W} H={H} zoom={zoom} />}
        </div>
      </div>
      {(status.error || status.waiting.length > 0) && (
        <div className={`stage-status${status.error ? " sev-error" : ""}`}>
          {status.error ? status.error : `Loading ${status.waiting.slice(0, 3).join(", ")}${status.waiting.length > 3 ? "…" : ""}`}
        </div>
      )}
      <SceneStatus />
      {mode === "render" && !hasRender && (
        <div className="stage-hint">No 3D object on this slide: the scene is its backdrop. Add a model or a shape from the side panel.</div>
      )}
    </div>
  );
}
