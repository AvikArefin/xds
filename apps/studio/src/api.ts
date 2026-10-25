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

export const API_VERSION = 3;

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
   * A slide's scene, rendered by Blender (or from its cache): EEVEE `preview` while editing,
   * Cycles `final` at rest. With `project` the unsaved document renders, else the saved file.
   */
  scene: (body: { slideId: string; quality: SceneQuality; project?: Project }) =>
    request<SceneResponse>("POST", "/api/scene", body),
  importModel: (file: File | Blob, id: string, opts: { name?: string; slide?: string; replace?: boolean } = {}) => {
    const fd = new FormData();
    fd.set("file", file, file instanceof File ? file.name : "model.glb");
    fd.set("id", id);
    if (opts.name) fd.set("name", opts.name);
    if (opts.slide) fd.set("slide", opts.slide);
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
  addLibraryModel: (model: string, opts: { id?: string; slide?: string; screen?: string } = {}) =>
    request<{ result: { id: string; node: string | null } }>("POST", "/api/models/library", { model, ...opts }),
  fetchFonts: (family: string) => request<{ fonts: unknown[] }>("POST", "/api/fonts/fetch", { family }),
};

export type SceneQuality = "preview" | "final";

/** `POST /api/scene`: the render (`url` null: a flat backdrop, nothing drawn), or superseded by a newer request. */
export type SceneResponse =
  | { superseded: true }
  | { superseded?: false; key: string; quality: SceneQuality; url: string | null; meta: SceneMeta; cached: boolean };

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
  subject?: { node: string; place: { x: number; y: number; height: number } };
  written: boolean;
}

/** A device model that ships with xds; projects reference it by `path` (`xds:…`), never copy it. */
export interface LibraryModel {
  id: string;
  path: string;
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
