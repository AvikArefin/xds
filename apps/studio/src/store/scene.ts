/**
 * The scene loop (data-models §7.2). Each slide shows a scene of the project's .blend, which
 * Blender owns and renders on the server; the browser never draws 3D. This module asks for
 * renders of the active slide whenever its scene changed (another scene picked, the format
 * resized, Blender saved the file, a screen page changed):
 *
 * - an EEVEE **preview** at once, one request at a time and always for the newest state;
 * - once things have been still for `SETTLE_MS`, the **final** with the scene's own engine.
 *
 * Every answer is kept per slide (`scenes`), and the canvas shows the newest picture it has: a
 * stale image while the next one renders, never a blank one. A preview never replaces the final
 * of the same state. Only what the scene depends on counts (`sceneSignature`): editing text or
 * 2D nodes asks for nothing.
 */
import type { Project, SceneMeta } from "@xds/protocol";
import type { SceneQuality } from "../api";
import { getSlide } from "./model";

/** How long the document must be still before the final render is asked for. */
export const SETTLE_MS = 450;

export interface SceneImage {
  url: string;
  meta: SceneMeta;
  key: string;
  quality: SceneQuality;
  /** The `sceneSignature` it was rendered for. */
  sig: string;
}

export interface SceneState {
  /** The newest picture (maybe for an older state: check `image.sig` against `sig`). */
  image: SceneImage | null;
  /** The slide's current scene signature. */
  sig: string;
  /** What is rendering now. */
  rendering: SceneQuality | null;
  /** The final's progress, 0–1, while Cycles samples. */
  progress: number | null;
  error: string | null;
}

/** Everything a slide's scene depends on, as a string: the format size, which scene of which
 *  file it shows, the screens (a scene's screen meshes show them), and `sceneHash`, the hash of
 *  the scene files and screen pages on disk (a Blender save changes it). */
export function sceneSignature(project: Project, slideId: string, sceneHash: string): string {
  const slide = getSlide(project, slideId);
  if (!slide) return "";
  return JSON.stringify([
    project.format.width,
    project.format.height,
    slide.blend ?? project.blend ?? null,
    slide.scene,
    project.screens ?? [],
    sceneHash,
  ]);
}

export const emptyScene = (sig = ""): SceneState => ({ image: null, sig, rendering: null, progress: null, error: null });

/** The loop's view of the store: what it reads and the two writes it makes. */
export interface SceneHost {
  get(): {
    project: Project | null;
    activeSlideId: string;
    sceneHash: string;
    gesturing: boolean;
    readOnly: boolean;
    scenes: Record<string, SceneState>;
  };
  patch(slideId: string, patch: Partial<SceneState>): void;
  render(body: { slideId: string; quality: SceneQuality; project: Project }): Promise<
    { superseded: true } | { superseded?: false; key: string; url: string; meta: SceneMeta; quality: SceneQuality }
  >;
}

/** Wait until the browser has the image, so swapping it in never flashes. */
async function preload(url: string): Promise<void> {
  if (typeof Image === "undefined") return;
  const img = new Image();
  img.src = url;
  try {
    await img.decode();
  } catch {
    /* shown anyway; the <img> reports its own error */
  }
}

export function createSceneLoop(host: SceneHost) {
  let settle: ReturnType<typeof setTimeout> | undefined;
  const busy: Record<SceneQuality, boolean> = { preview: false, final: false };
  const again: Record<SceneQuality, boolean> = { preview: false, final: false };

  const current = () => {
    const s = host.get();
    if (!s.project || !s.activeSlideId) return null;
    return { project: s.project, slideId: s.activeSlideId, sig: sceneSignature(s.project, s.activeSlideId, s.sceneHash) };
  };

  const ask = async (quality: SceneQuality) => {
    if (busy[quality]) {
      again[quality] = true;
      return;
    }
    const c = current();
    if (!c || !c.sig) return;
    busy[quality] = true;
    host.patch(c.slideId, { rendering: quality, error: null, ...(quality === "final" ? { progress: 0 } : {}) });
    try {
      const r = await host.render({ slideId: c.slideId, quality, project: c.project });
      if (!r.superseded) {
        await preload(r.url);
        const st = host.get().scenes[c.slideId];
        const shown = st?.image;
        // a preview never replaces the final of the same state
        const keep = shown && shown.sig === c.sig && shown.quality === "final" && quality === "preview";
        if (!keep) host.patch(c.slideId, { image: { url: r.url, meta: r.meta, key: r.key, quality, sig: c.sig } });
      }
      host.patch(c.slideId, { error: null });
    } catch (e) {
      host.patch(c.slideId, { error: (e as Error).message });
    } finally {
      busy[quality] = false;
      const st = host.get().scenes[c.slideId];
      if (st?.rendering === quality) host.patch(c.slideId, { rendering: busy.preview ? "preview" : busy.final ? "final" : null, progress: null });
      if (again[quality]) {
        again[quality] = false;
        void ask(quality);
      }
    }
  };

  /** Call after every store change: when the active slide's scene changed, a preview now and
   *  the final once things are still. Anything else (selection, text, 2D) asks for nothing. */
  const update = () => {
    const c = current();
    if (!c) return;
    const st = host.get().scenes[c.slideId];
    if (st && st.sig === c.sig) return;
    host.patch(c.slideId, { sig: c.sig, error: null });
    if (st?.image?.sig === c.sig && st.image.quality === "final") return; // back to a state we have
    void ask("preview");
    clearTimeout(settle);
    settle = setTimeout(() => {
      const now = current();
      if (now && !host.get().gesturing && now.sig === c.sig) void ask("final");
    }, SETTLE_MS);
  };

  /** A finished gesture: the final is due once the document is still. */
  const settled = () => {
    clearTimeout(settle);
    settle = setTimeout(() => {
      const c = current();
      const st = c && host.get().scenes[c.slideId];
      if (c && !(st?.image?.sig === c.sig && st.image.quality === "final")) void ask("final");
    }, SETTLE_MS);
  };

  return { update, settled };
}
