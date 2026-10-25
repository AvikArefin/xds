/**
 * The scene loop (architecture §4.2). Blender renders each slide's scene on the server; the
 * browser never draws 3D. This module watches the document and asks for renders of the active
 * slide:
 *
 * - while it changes (a drag, a field, an undo) an EEVEE **preview**, one request at a time and
 *   always for the newest state, so a drag shows a new picture as fast as Blender makes them;
 * - once it has been still for `SETTLE_MS`, the Cycles **final**.
 *
 * Every answer is kept per slide (`scenes`), and the canvas shows the newest picture it has: a
 * stale image while the next one renders, never a blank one. A preview never replaces the final
 * of the same state. Only what the scene depends on counts (`sceneSignature`): editing text or
 * 2D nodes asks for nothing.
 */
import type { Project, SceneMeta } from "@xds/protocol";
import { effectiveBackdrop, effectiveNodes } from "@xds/editor-core";
import type { SceneQuality } from "../api";
import { getSlide } from "./model";

/** How long the document must be still before the final render is asked for. */
export const SETTLE_MS = 450;

export interface SceneImage {
  /** null: a flat backdrop, nothing to draw but its color. */
  url: string | null;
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

/** Everything a slide's scene depends on, as a string: the format size, its backdrop and light,
 *  its camera, its visible render nodes and the objects, materials, assets and screens they use. */
export function sceneSignature(project: Project, slideId: string): string {
  const slide = getSlide(project, slideId);
  if (!slide) return "";
  const nodes = effectiveNodes(project, slide).filter((n) => n.layer === "render" && !n.hidden);
  const objectIds = new Set(nodes.map((n) => (n.layer === "render" ? n.data.object : "")));
  const objects = (project.objects ?? []).filter((o) => objectIds.has(o.id));
  const assetIds = new Set(objects.map((o) => o.asset));
  const materialIds = new Set(objects.map((o) => o.material));
  const screenIds = new Set(nodes.flatMap((n) => (n.layer === "render" ? Object.values(n.data.screens ?? {}) : [])));
  return JSON.stringify([
    project.format.width,
    project.format.height,
    effectiveBackdrop(project, slide),
    project.lighting ?? null,
    slide.lighting ?? null,
    slide.camera ?? null,
    nodes,
    objects,
    (project.assets ?? []).filter((a) => assetIds.has(a.id)),
    (project.materials ?? []).filter((m) => materialIds.has(m.id)),
    (project.screens ?? []).filter((s) => screenIds.has(s.id)),
    project.render ?? null,
    project.brand.colors,
  ]);
}

export const emptyScene = (sig = ""): SceneState => ({ image: null, sig, rendering: null, progress: null, error: null });

/** The loop's view of the store: what it reads and the two writes it makes. */
export interface SceneHost {
  get(): { project: Project | null; activeSlideId: string; gesturing: boolean; readOnly: boolean; scenes: Record<string, SceneState> };
  patch(slideId: string, patch: Partial<SceneState>): void;
  render(body: { slideId: string; quality: SceneQuality; project: Project }): Promise<
    { superseded: true } | { superseded?: false; key: string; url: string | null; meta: SceneMeta; quality: SceneQuality }
  >;
}

/** Wait until the browser has the image, so swapping it in never flashes. */
async function preload(url: string | null): Promise<void> {
  if (!url || typeof Image === "undefined") return;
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
    return { project: s.project, slideId: s.activeSlideId, sig: sceneSignature(s.project, s.activeSlideId) };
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
   *  the final once the document is still. Anything else (selection, text, 2D) asks for nothing. */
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
