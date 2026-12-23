// Calls of the API. Response types come from the server's OpenAPI document
// (src/api/schema.d.ts, made by `npm run gen:api`).

import type { components } from "./schema";

export type Schemas = components["schemas"];
export type Meta = Schemas["Meta"];
export type Channel = Schemas["Channel"];
export type RunInfo = Schemas["RunInfo"];
export type RunSummary = Schemas["RunSummary"];
export type Problem = { loc: string; msg: string };

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly errors: Problem[] = [],
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export type Params = Record<string, string | number | boolean | null | undefined>;

export function apiUrl(path: string, params?: Params): string {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params ?? {})) {
    // A flag that is off is left out: the server sends truth data only on truth=1.
    if (value == null || value === false) continue;
    query.set(key, value === true ? "1" : String(value));
  }
  const text = query.toString();
  return `/api${path}${text ? `?${text}` : ""}`;
}

async function failure(response: Response): Promise<ApiError> {
  try {
    const detail = (await response.json()).detail;
    return new ApiError(response.status, detail.code, detail.message, detail.errors ?? []);
  } catch {
    return new ApiError(response.status, "error", response.statusText || `HTTP ${response.status}`);
  }
}

async function send(
  method: string,
  path: string,
  options: { params?: Params; body?: unknown; form?: FormData; signal?: AbortSignal } = {},
): Promise<Response> {
  let response: Response;
  try {
    response = await fetch(apiUrl(path, options.params), {
      method,
      signal: options.signal,
      headers: options.body === undefined ? undefined : { "Content-Type": "application/json" },
      // A form goes as it is: the browser writes its own content type.
      body: options.form ?? (options.body === undefined ? undefined : JSON.stringify(options.body)),
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new ApiError(0, "network", "network error");
  }
  if (!response.ok) throw await failure(response);
  return response;
}

export async function get<T>(path: string, params?: Params, signal?: AbortSignal): Promise<T> {
  return (await send("GET", path, { params, signal })).json() as Promise<T>;
}

export async function getBytes(
  path: string,
  params?: Params,
  signal?: AbortSignal,
): Promise<ArrayBuffer> {
  return (await send("GET", path, { params, signal })).arrayBuffer();
}

export async function getText(path: string, params?: Params): Promise<string> {
  return (await send("GET", path, { params })).text();
}

export async function post<T>(path: string, body: unknown): Promise<T> {
  return (await send("POST", path, { body })).json() as Promise<T>;
}

export async function put<T>(path: string, body: unknown): Promise<T> {
  return (await send("PUT", path, { body })).json() as Promise<T>;
}

export async function del(path: string): Promise<void> {
  await send("DELETE", path);
}

/** Upload a log and its mapping (multipart form). */
async function importLog(
  file: File,
  mapping: File,
  name: string | undefined,
  keep: boolean,
): Promise<Schemas["ImportResult"]> {
  const form = new FormData();
  form.set("file", file);
  form.set("mapping", mapping);
  if (name) form.set("name", name);
  if (keep) form.set("keep", "true");
  return (await send("POST", "/imports", { form })).json() as Promise<Schemas["ImportResult"]>;
}

export const api = {
  importLog,
  meta: () => get<Meta>("/meta"),
  runs: () => get<Schemas["RunList"]>("/runs"),
  run: (runId: string) => get<RunSummary>(`/runs/${encodeURIComponent(runId)}`),
  deleteRun: (runId: string) => del(`/runs/${encodeURIComponent(runId)}`),
  downloadUrl: (runId: string) => apiUrl(`/runs/${encodeURIComponent(runId)}/download`),
  presets: () => get<Schemas["PresetList"]>("/presets"),
  preset: (name: string) => get<Schemas["Preset"]>(`/presets/${encodeURIComponent(name)}`),
  savePreset: (name: string, yaml: string) =>
    put<Schemas["PresetInfo"]>(`/presets/${encodeURIComponent(name)}`, { yaml }),
  equipment: () => get<Schemas["EquipmentCatalog"]>("/equipment"),
  validate: (body: { yaml: string } | { scenario: unknown }) =>
    post<Schemas["Validation"]>("/scenarios/validate", body),
  geologyPreview: (yaml: string) =>
    post<Schemas["GeologyPreview"]>("/scenarios/geology-preview", { yaml }),
  startRun: (yaml: string, name?: string) => post<Schemas["Job"]>("/runs", { yaml, name }),
  job: (jobId: string) => get<Schemas["Job"]>(`/jobs/${encodeURIComponent(jobId)}`),
  comparisons: () => get<Schemas["CompareList"]>("/compare"),
  comparison: (compareId: string, truth: boolean) =>
    get<Schemas["Comparison"]>(`/compare/${encodeURIComponent(compareId)}`, { truth }),
  startComparison: (yaml: string, variants: Schemas["CompareVariant"][], name?: string) =>
    post<Schemas["Job"]>("/compare", { yaml, variants, name }),
  openSession: (yaml: string, truth: boolean) =>
    post<Schemas["SessionInfo"]>("/sessions", { yaml, truth }),
  /** Throw a session away without a record. */
  dropSession: (sessionId: string) => del(`/sessions/${encodeURIComponent(sessionId)}`),
  /** Open a session for a choice of the site screen: "site:<card>" or "saved:<scenario>". */
  openChoice: async (key: string, truth: boolean) => {
    const at = key.indexOf(":");
    const name = key.slice(at + 1);
    if (key.slice(0, at) === "site") return post<Schemas["SessionInfo"]>("/sessions", { site: name, truth });
    const preset = await get<Schemas["Preset"]>(`/presets/${encodeURIComponent(name)}`);
    return post<Schemas["SessionInfo"]>("/sessions", { yaml: preset.yaml, truth });
  },
  sites: () => get<Schemas["Sites"]>("/sites"),
  /** Open a session for a site card. */
  openSite: (site: string, truth: boolean) =>
    post<Schemas["SessionInfo"]>("/sessions", { site, truth }),
  runSite: (runId: string) => get<Schemas["RunSite"]>(`/runs/${encodeURIComponent(runId)}/site`),
};
