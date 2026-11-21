/**
 * The Scene inspector: which Blender scene the active slide shows, and what is in it.
 * Scenes are read-only in XDS.
 */
import { fileUrl } from "../../api";
import { getSlide, useStudio } from "../../store";
import { Icon } from "../Icon";
import { Row, Section, Select } from "../ui";

export function SceneInspector() {
  const project = useStudio((s) => s.project)!;
  const slide = useStudio((s) => getSlide(s.project, s.activeSlideId));
  const files = useStudio((s) => s.sceneFiles);
  const readOnly = useStudio((s) => s.readOnly);
  const { setSlideScene } = useStudio.getState();
  if (!slide) return null;
  const blend = slide.blend ?? project.blend ?? null;
  const file = files?.find((f) => f.blend === blend);
  const scene = file?.scenes.find((sc) => sc.name === slide.scene);
  const shared = (scene?.slides ?? []).filter((id) => id !== slide.id);

  return (
    <div className="inspector-body">
      <Section title="Scene">
        <Row label="Shows">
          <Select
            value={slide.scene}
            disabled={readOnly || !file}
            searchable={false}
            options={[
              ...(scene ? [] : [{ value: slide.scene, label: slide.scene, hint: "not in the file" }]),
              ...(file?.scenes ?? []).map((sc) => ({
                value: sc.name,
                label: sc.name,
                hint: sc.slides.filter((id) => id !== slide.id).join(", ") || undefined,
              })),
            ]}
            onChange={(v) => v && setSlideScene(v)}
          />
        </Row>
        <Row label="File">
          <span className="mono small">{blend ?? "none"}</span>
        </Row>
        {files === null && <div className="muted small">Reading the scene file…</div>}
        {file && !scene && (
          <div className="sev-error small">
            “{slide.scene}” is not a scene in {blend}. Pick an existing scene from the file.
          </div>
        )}
        {file && file.missing.length > 0 && (
          <div className="sev-error small">The file links files that are missing: {file.missing.join(", ")}</div>
        )}
        {scene && (
          <>
            <Row label="Camera">
              <span className="small">{scene.camera ?? <span className="sev-error">none: the scene can't render</span>}</span>
            </Row>
            <Row label="Final">
              <span className="small">{scene.engine.toLowerCase().replace("blender_", "")}</span>
            </Row>
          </>
        )}
        <div className="muted small">
          The 3D scene is read-only in XDS.
          {shared.length > 0 && ` Slide${shared.length > 1 ? "s" : ""} ${shared.join(", ")} show${shared.length > 1 ? "" : "s"} it too.`}
        </div>
      </Section>
      {scene && Object.keys(scene.screens).length > 0 && (
        <Section title="Screens">
          <ul className="readonly-list">
            {Object.entries(scene.screens).map(([obj, id]) => {
              const scr = project.screens?.find((s) => s.id === id);
              return (
                <li key={obj}>
                  <span className="ro-key">{obj}</span>
                  <span className={scr ? "muted" : "sev-error"}>{scr ? id : `${id} (no such screen)`}</span>
                  {scr && (
                    <a className="link-btn" href={fileUrl(scr.path)} target="_blank" rel="noreferrer">
                      Open page <Icon name="external" size={11} />
                    </a>
                  )}
                </li>
              );
            })}
          </ul>
          <div className="muted small">Which screen a mesh shows is its xds_screen property in Blender.</div>
        </Section>
      )}
    </div>
  );
}
