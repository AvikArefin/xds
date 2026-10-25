/**
 * What the canvas' scene picture is (human-interaction §5): the final render, a preview, or an
 * older picture while the next one renders, with Cycles' progress, or why rendering failed.
 * Floats over the canvas' bottom-left corner.
 */
import { sceneSignature, useStudio } from "../../store";
import { Icon } from "../Icon";

export function SceneStatus() {
  const project = useStudio((s) => s.project);
  const slideId = useStudio((s) => s.activeSlideId);
  const scene = useStudio((s) => s.scenes[s.activeSlideId]);
  if (!project || !scene) return null;
  const sig = sceneSignature(project, slideId);
  const image = scene.image;
  const current = image?.sig === sig;
  if (scene.error)
    return (
      <div className="scene-status sev-error" title={scene.error}>
        <Icon name="error" size={12} /> Scene: {scene.error}
      </div>
    );
  if (image && current && image.quality === "final" && !scene.rendering) {
    if (image.meta.engine === "none") return null; // a flat backdrop: nothing rendered
    return (
      <div className="scene-status quiet" title={`Cycles, ${image.meta.seconds}s`}>
        <Icon name="check" size={12} /> Final
      </div>
    );
  }
  const what =
    scene.rendering === "final"
      ? `Rendering final${scene.progress ? ` ${Math.round(scene.progress * 100)}%` : "…"}`
      : scene.rendering === "preview"
        ? "Rendering preview…"
        : current
          ? "Preview"
          : "Waiting to render";
  return (
    <div className={`scene-status${current ? "" : " stale"}`} title={current ? "The picture matches the document" : "The picture is older than the document; the next one is on its way"}>
      {scene.rendering ? <Icon name="loader" size={12} className="spin" /> : <Icon name="info" size={12} />}
      {what}
      {!current && image && <span className="muted"> · showing an older picture</span>}
      {scene.rendering === "final" && scene.progress !== null && (
        <span className="scene-progress">
          <span style={{ width: `${Math.round((scene.progress ?? 0) * 100)}%` }} />
        </span>
      )}
    </div>
  );
}
