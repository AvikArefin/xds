/**
 * The Scene mode's side panel: the scenes of the project's .blend files (pick one to show it on
 * the active slide).
 */
import { useActiveSlide, useStudio } from "../../store";
import { ListRow } from "../ui";

export function ScenePanel() {
  const slide = useActiveSlide();
  const project = useStudio((s) => s.project)!;
  const files = useStudio((s) => s.sceneFiles);
  const readOnly = useStudio((s) => s.readOnly);
  const { setSlideScene, loadScenes } = useStudio.getState();
  const blend = slide?.blend ?? project.blend ?? null;

  return (
    <div className="side-panel">
      <div className="panel-head">
        <span className="panel-title">Scenes</span>
        <button type="button" className="link-btn" title="Read the scene files again" onClick={() => void loadScenes()}>
          Reload
        </button>
      </div>
      {files === null && <div className="muted small pad">Reading the scene files…</div>}
      {files?.map((f) => (
        <div key={f.blend}>
          <div className="panel-sub mono">{f.blend}</div>
          <ul className="node-list">
            {f.scenes.map((sc) => (
              <ListRow
                key={sc.name}
                label={sc.name}
                selected={!!slide && f.blend === blend && sc.name === slide.scene}
                title={`${sc.slides.length ? `on ${sc.slides.join(", ")}` : "on no slide"} · click to show it on this slide`}
                onClick={() => !readOnly && f.blend === blend && setSlideScene(sc.name)}
                actions={<span className="muted small">{sc.slides.join(", ")}</span>}
              />
            ))}
          </ul>
        </div>
      ))}
    </div>
  );
}
