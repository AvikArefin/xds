/**
 * Commands that change project files on the server (models into a scene's .blend, fonts/fetch,
 * layouts/apply). They need a saved document: save first, run, then reload from disk.
 */
import { api, type LayoutMode, type LibraryModel } from "../api";
import { useStudio } from "../store";

export async function serverCommand<T>(what: string, run: () => Promise<T>): Promise<T | null> {
  const st = useStudio.getState();
  if (st.readOnly) {
    st.notify("warning", "Read-only project.");
    return null;
  }
  if (!(await st.saveThen(what))) return null;
  try {
    const r = await run();
    await useStudio.getState().load("refresh");
    return r;
  } catch (e) {
    useStudio.getState().notify("error", `${what} failed: ${(e as Error).message}`);
    return null;
  }
}

/** Apply a library layout to the active slide (docs/layouts.md): saves, applies on the server, reloads. */
export async function applyLayout(id: string, mode: LayoutMode) {
  const st = useStudio.getState();
  const slide = st.activeSlideId;
  const r = await serverCommand("Applying a layout", () => api.applyLayout({ id, slide, mode, addRoles: true }));
  if (!r) return;
  const s = useStudio.getState();
  const rep = r.report;
  if (rep.slide !== slide) s.setActiveSlide(rep.slide);
  const roles = Object.keys(rep.addedRoles ?? {});
  const parts = [
    `Applied ${id} (${mode})`,
    rep.filled.length ? `${rep.filled.length} re-placed` : "",
    rep.added.length ? `${rep.added.length} added` : "",
    rep.kept.length ? `${rep.kept.length} kept as they were` : "",
    roles.length ? `roles added: ${roles.join(", ")}` : "",
  ].filter(Boolean);
  s.notify(rep.notes.length ? "warning" : "success", `${parts.join(" · ")}.${rep.notes.length ? ` ${rep.notes[0]}` : ""}`);
}

/** Link a library model into the active slide's Blender scene (never copied); pose it in Blender. */
export async function addLibraryModel(model: LibraryModel) {
  const st = useStudio.getState();
  const slide = st.project?.slides.find((x) => x.id === st.activeSlideId);
  if (!slide) return;
  const r = await serverCommand("Adding a model", () => api.addLibraryModel(model.id, slide.scene, { name: model.name }));
  if (r)
    useStudio
      .getState()
      .notify("success", `${model.name} is in scene “${slide.scene}”, at the origin as “${r.result.object}”. Place it in Blender.`);
}

/** Import a model file into the active slide's Blender scene (kept in assets/models/). */
export async function importModel(file: File) {
  const st = useStudio.getState();
  const slide = st.project?.slides.find((x) => x.id === st.activeSlideId);
  if (!slide) return;
  const base = file.name.replace(/\.[^.]+$/, "");
  const id = await st.ask({
    title: "Add model",
    message: `${file.name} is converted to .glb, checked against the model conventions, kept in assets/models/ and imported into scene “${slide.scene}”.`,
    label: "Model id",
    value: base.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "") || "model",
    confirm: "Add model",
  });
  if (!id) return;
  const r = await serverCommand("Adding a model", () => api.importModel(file, id, slide.scene, { name: base }));
  if (!r) return;
  const warnings = (r.result?.warnings as string[] | undefined) ?? [];
  if (warnings.length) useStudio.getState().notify("warning", `Model added with warnings: ${warnings.join("; ")}`);
  else useStudio.getState().notify("success", `Added “${id}” to scene “${slide.scene}”. Place it in Blender.`);
}

export async function fetchFont() {
  const st = useStudio.getState();
  const family = await st.ask({
    title: "Fetch from Fontshare",
    message: "Downloads the family once into the xds font library (shared by every project) and registers it here.",
    label: "Family name (e.g. Satoshi, General Sans)",
    confirm: "Fetch",
  });
  if (!family?.trim()) return;
  const r = await serverCommand("Fetching a font", () => api.fetchFonts(family.trim()));
  if (r) useStudio.getState().notify("success", `Fetched ${r.fonts.length} font file(s) for ${family}.`);
}
