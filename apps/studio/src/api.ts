/**
 * Typed client for the local HTTP API (xds/api.py). Every call returns the payload of
 * `{ ok: true, ...payload }` or throws an `ApiError`.
 */
import type { Format, Project, SceneMeta } from "@xds/protocol";
import type {
  AuditResponse,
  ExportEntry,
  ExportResponse,
  FormatsResponse,
  ModelImportResult,
  ProjectResponse,
  ProjectsResponse,
  ReflowResponse,
  SaveResponse,
  ServerEvent,
  Snapshot,
} from "./types";

export const API_VERSION = 4;

export class ApiError extends Error {
  code: string;
  path?: string;
  details?: unknown;
  status: number;

  constructor(code: string, message: string, status: number, path?: string, details?: unknown) {
    super(message);
    this.name = "ApiError";
    this.code = code;
    this.status = status;
    this.path = path;
    this.details = details;
  }
}

type Body = Record<string, unknown> | FormData | undefined;

async function request<T>(method: string, url: string, body?: Body): Promise<T> {
  const init: RequestInit = { method, headers: {} };
  if (body instanceof FormData) init.body = body;
  else if (body !== undefined) {
    init.body = JSON.stringify(body);
    (init.headers as Record<string, string>)["Content-Type"] = "application/json";
  }
  let res: Response;
  try {
    res = await fetch(url, init);
  } catch (e) {
    throw new ApiError("NETWORK", `cannot reach the XDS server (${(e as Error).message})`, 0);
  }
  let json: unknown = null;
  try {
    json = await res.json();
  } catch {
    throw new ApiError("BAD_RESPONSE", `${method} ${url}: HTTP ${res.status}, not JSON`, res.status);
  }
  const j = json as { ok?: boolean; error?: { code?: string; message?: string; path?: string; details?: unknown } };
  if (!res.ok || j.ok === false) {
    const e = j.error ?? {};
    throw new ApiError(e.code ?? `HTTP_${res.status}`, e.message ?? `${method} ${url} failed`, res.status, e.path, e.details);
  }
  const { ok: _ok, ...payload } = j as Record<string, unknown>;
  return payload as T;
}

export const api = {
  /** Loads the project and checks the backend speaks this client's API version. */
  async project(): Promise<ProjectResponse> {
    const r = await request<ProjectResponse>("GET", "/api/project");
    if (r.apiVersion !== API_VERSION) {
      throw new ApiError(
        "API_VERSION_MISMATCH",
        `the server speaks API version ${r.apiVersion}, this studio needs ${API_VERSION}; restart \`xds open\``,
        0,
      );
    }
    return r;
  },
  saveProject: (project: Project, baseHash: string) => request<SaveResponse>("PUT", "/api/project", { project, baseHash }),
  formats: (q: { preset?: string; width?: number; height?: number } = {}) => {
    const p = new URLSearchParams();
    for (const [k, v] of Object.entries(q)) if (v !== undefined && v !== null && v !== "") p.set(k, String(v));
    const qs = p.toString();
    return request<FormatsResponse>("GET", `/api/formats${qs ? `?${qs}` : ""}`);
  },
  projects: () => request<ProjectsResponse>("GET", "/api/projects"),
  openProject: (path: string) => request<{ root: string }>("POST", "/api/projects/open", { path }),
  initProject: (body: { path: string; name: string; format: string }) =>
    request<{ root: string }>("POST", "/api/projects/init", body),
  chooseFolder: () => request<{ path: string | null }>("POST", "/api/projects/choose", {}),
  audit: (slideId?: string) => request<AuditResponse>("POST", "/api/audit", slideId ? { slideId } : {}),
  /** `target`: a preset to export the source reflowed to (lands in export/<stamp>-<preset>/). */
  export: (format: "png" | "pdf", force = false, target?: string) =>
    request<ExportResponse>("POST", "/api/export", { format, force, ...(target ? { target } : {}) }),
  exports: () => request<{ exports: ExportEntry[] }>("GET", "/api/exports"),
  /**
   * A slide's Blender scene, rendered (or from its cache): an EEVEE `preview`, or the `final`
   * with the scene's own engine. With `project` the unsaved document says which scene the slide
   * shows, else the saved file.
   */
  scene: (body: { slideId: string; quality: SceneQuality; project?: Project }) =>
    request<SceneResponse>("POST", "/api/scene", body),
  /** What the project's .blend files hold: their scenes, cameras, screen meshes, and the slides using each. */
  scenes: () => request<{ files: SceneFile[] }>("GET", "/api/scenes"),
  /** Start Blender's window on the slide's scene (the unsaved document says which). */
  openScene: (slideId: string, project?: Project) =>
    request<{ blend: string; scene: string | null }>("POST", "/api/scenes/open", { slideId, ...(project ? { project } : {}) }),
  /** A copy of the scene `from`, named `name`, in the project's .blend (or `blend`). */
  newScene: (body: { name: string; from: string; blend?: string }) =>
    request<{ result: { scene: string; scenes: string[] } }>("POST", "/api/scenes/new", body),
  /** A model file into a slide's Blender scene (kept in assets/models/, imported into the .blend). */
  importModel: (file: File | Blob, id: string, scene: string, opts: { name?: string; replace?: boolean } = {}) => {
    const fd = new FormData();
    fd.set("file", file, file instanceof File ? file.name : "model.glb");
    fd.set("id", id);
    fd.set("scene", scene);
    if (opts.name) fd.set("name", opts.name);
    if (opts.replace) fd.set("replace", "true");
    return request<{ result: ModelImportResult }>("POST", "/api/models/import", fd);
  },
  migrate: () =>
    request<{ report: { fromVersion?: unknown; toVersion?: unknown; written: boolean; backup: string | null; unresolved?: unknown[] } }>(
      "POST",
      "/api/migrate",
    ),
  /** Reflow a document to another format (pure: nothing is written; the caller commits it). */
  reflow: (project: Project, format: Format) => request<ReflowResponse>("POST", "/api/reflow", { project, format }),
  layouts: () => request<{ layouts: LayoutSummary[] }>("GET", "/api/layouts"),
  applyLayout: (body: { id: string; slide: string; mode: LayoutMode; addRoles?: boolean }) =>
    request<{ report: LayoutReport }>("POST", "/api/layouts/apply", body),
  snapshots: () => request<{ snapshots: Snapshot[] }>("GET", "/api/snapshots"),
  takeSnapshot: (label?: string) => request<{ snapshot: Snapshot }>("POST", "/api/snapshots", { label }),
  restoreSnapshot: (id: string) => request<{ restored: Snapshot; safety: Snapshot; files: number }>("POST", "/api/snapshots/restore", { id }),
  deleteSnapshot: (id: string) => request<{ deleted: string }>("DELETE", `/api/snapshots/${encodeURIComponent(id)}`),
  library: () => request<{ models: LibraryModel[]; logos: LibraryLogo[] }>("GET", "/api/library"),
  /** A library model into a slide's Blender scene, linked from the xds library (never copied). */
  addLibraryModel: (model: string, scene: string, opts: { name?: string; screen?: string } = {}) =>
    request<{ result: { object: string; screens: string[] } }>("POST", "/api/models/library", { model, scene, ...opts }),
  fetchFonts: (family: string) => request<{ fonts: unknown[] }>("POST", "/api/fonts/fetch", { family }),
};

export type SceneQuality = "preview" | "final";

/** `POST /api/scene`: the render, or superseded by a newer request. */
export type SceneResponse =
  | { superseded: true }
  | { superseded?: false; key: string; quality: SceneQuality; url: string; meta: SceneMeta; cached: boolean };

/** One Blender scene in a project's .blend (`GET /api/scenes`). */
export interface SceneEntry {
  name: string;
  camera: string | null;
  engine: string;
  /** Blender object → the xds screen it shows (`xds_screen`). */
  screens: Record<string, string>;
  /** The slides showing it. */
  slides: string[];
}

/** A project .blend and its scenes. */
export interface SceneFile {
  blend: string;
  libraries: string[];
  missing: string[];
  scenes: SceneEntry[];
  /** Scene names slides ask for that the file doesn't have. */
  unknown: string[];
}

export type LayoutMode = "fill" | "replace" | "new";

/** A shipped slide layout (docs/layouts.md), as `GET /api/layouts` lists it. */
export interface LayoutSummary {
  id: string;
  name: string;
  intent: string;
  description: string;
  slots: string[];
}

export interface LayoutReport {
  layout: string;
  mode: LayoutMode;
  orientation: string;
  slide: string;
  added: string[];
  filled: { node: string; slot: string }[];
  replaced: string[];
  kept: string[];
  addedRoles: Record<string, { level: string; font: string }>;
  notes: string[];
  /** Where the layout wants the product: a hint for framing the slide's Blender scene. */
  subject?: { scene: string; place: { x: number; y: number; height: number } };
  written: boolean;
}

/** A device model that ships with xds; a scene links it from the library, never copies it. */
export interface LibraryModel {
  id: string;
  name: string;
  description: string;
  bytes: number;
  screens: Record<string, { device: string }>;
  parts: Record<string, string>;
}

/** A brand logo that ships with xds; projects register it as an `svg` asset by `path` (`xds:…`). */
export interface LibraryLogo {
  id: string;
  brand: string;
  file: string;
  path: string;
  description: string;
  width: number | null;
  height: number | null;
}

/** URL of a project file (project-relative path). `hash` busts the browser cache when sources change. */
export function fileUrl(path: string, hash?: string): string {
  const clean = path.replace(/^\.?\//, "").split("/").map(encodeURIComponent).join("/");
  return `/api/files/${clean}${hash ? `?h=${encodeURIComponent(hash)}` : ""}`;
}

/** Subscribe to /api/events. Returns an unsubscribe function. EventSource reconnects by itself. */
export function subscribe(onEvent: (e: ServerEvent) => void): () => void {
  const es = new EventSource("/api/events");
  const parse = (m: MessageEvent) => {
    try {
      return JSON.parse(m.data);
    } catch {
      return {};
    }
  };
  es.addEventListener("changed", (m) => onEvent({ type: "changed", ...parse(m as MessageEvent) }));
  es.addEventListener("progress", (m) => onEvent({ type: "progress", ...parse(m as MessageEvent) }));
  es.addEventListener("project", (m) => onEvent({ type: "project", ...parse(m as MessageEvent) }));
  es.addEventListener("scene", (m) => onEvent({ type: "scene", ...parse(m as MessageEvent) }));
  es.onopen = () => onEvent({ type: "open" });
  es.onerror = () => onEvent({ type: "error" });
  return () => es.close();
}
