/**
 * The Scene mode's side panel: the scenes of the project's .blend files (pick one to show it on
 * the active slide) and adding a model to the slide's scene. Everything else about the scene is
 * done in Blender.
 */
import { useRef, useState } from "react";
import { api, type LibraryModel } from "../../api";
import { useActiveSlide, useStudio } from "../../store";
import { addLibraryModel, importModel } from "../commands";
import { Icon } from "../Icon";
import { ListRow, Menu, MenuItem } from "../ui";

export function ScenePanel() {
  const slide = useActiveSlide();
  const project = useStudio((s) => s.project)!;
  const files = useStudio((s) => s.sceneFiles);
  const readOnly = useStudio((s) => s.readOnly);
  const { setSlideScene, loadScenes } = useStudio.getState();
  const fileRef = useRef<HTMLInputElement>(null);
  const [library, setLibrary] = useState<LibraryModel[] | null>(null);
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
      <div className="panel-foot">
        <input
          ref={fileRef}
          type="file"
          accept=".glb,.gltf,model/gltf-binary,model/gltf+json"
          hidden
          onChange={(e) => {
            const f = e.target.files?.[0];
            e.target.value = "";
            if (f) void importModel(f);
          }}
        />
        <Menu
          trigger={(toggle) => (
            <button
              type="button"
              className="btn small block"
              disabled={readOnly || !slide}
              onClick={() => {
                if (!library) api.library().then((r) => setLibrary(r.models), () => setLibrary([]));
                toggle();
              }}
            >
              <Icon name="upload" size={12} /> Add model to this scene…
            </button>
          )}
        >
          {(close) => (
            <>
              <div className="menu-label">Library (linked)</div>
              {library === null && <div className="menu-note">Loading…</div>}
              {library?.map((m) => (
                <MenuItem
                  key={m.id}
                  hint={`${(m.bytes / 1e6).toFixed(1)} MB`}
                  onClick={() => {
                    close();
                    void addLibraryModel(m);
                  }}
                >
                  {m.name}
                </MenuItem>
              ))}
              <div className="menu-sep" />
              <MenuItem
                onClick={() => {
                  close();
                  fileRef.current?.click();
                }}
              >
                From file…
              </MenuItem>
            </>
          )}
        </Menu>
        <div className="muted small">The model lands at the scene's origin; place it, light it and frame it in Blender.</div>
      </div>
    </div>
  );
}
