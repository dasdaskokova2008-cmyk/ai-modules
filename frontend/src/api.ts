import type {
  Attempt, Comparison, EngineRun, FcjDocument, Job, Language, ModuleInfo, Preset, Provider, Rule, Task, TaskSummary,
  TestRow, ValidationReport,
} from "./types";

export class ApiError extends Error {
  status: number;
  details: Record<string, unknown>;

  constructor(status: number, message: string, details: Record<string, unknown> = {}) {
    super(message);
    this.status = status;
    this.details = details;
  }
}

function messageOf(detail: unknown): { message: string; details: Record<string, unknown> } {
  if (typeof detail === "string") return { message: detail, details: {} };
  if (Array.isArray(detail)) {
    // FastAPI validation errors
    const first = detail[0] as { loc?: unknown[]; msg?: string } | undefined;
    return { message: first ? `${(first.loc ?? []).slice(1).join(".")}: ${first.msg}` : "Ошибка запроса", details: {} };
  }
  if (detail && typeof detail === "object") {
    const d = detail as Record<string, unknown>;
    return { message: String(d.message ?? "Ошибка"), details: d };
  }
  return { message: "Ошибка запроса", details: {} };
}

const TOKEN_KEY = "ai-modules:admin-token";

function adminToken(): string | null {
  try {
    return localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

async function request<T>(method: string, url: string, body?: unknown, retried = false): Promise<T> {
  let res: Response;
  const headers: Record<string, string> = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const token = adminToken();
  // not `Authorization`: on the server that header carries the nginx basic-auth credentials
  if (token) headers["X-Admin-Token"] = token;
  try {
    res = await fetch(url, { method, headers, body: body !== undefined ? JSON.stringify(body) : undefined });
  } catch {
    throw new ApiError(0, "Нет связи с сервером. Проверьте, что бэкенд запущен.");
  }
  if (res.status === 401 && !retried) {
    // the server is protected with ADMIN_TOKEN: ask once, remember in this browser, retry
    const entered = window.prompt("Это действие доступно преподавателю/администратору. Введите токен администратора:");
    if (entered && entered.trim()) {
      try {
        localStorage.setItem(TOKEN_KEY, entered.trim());
      } catch { /* ignore */ }
      return request<T>(method, url, body, true);
    }
  }
  if (res.status === 401 && retried) {
    try {
      localStorage.removeItem(TOKEN_KEY);
    } catch { /* ignore */ }
  }
  if (res.status === 204) return undefined as T;
  const text = await res.text();
  let data: unknown = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = text;
  }
  if (!res.ok) {
    const { message, details } = messageOf((data as { detail?: unknown })?.detail ?? data);
    throw new ApiError(res.status, message, details);
  }
  return data as T;
}

const get = <T>(url: string) => request<T>("GET", url);
const post = <T>(url: string, body: unknown = {}) => request<T>("POST", url, body);
const put = <T>(url: string, body: unknown) => request<T>("PUT", url, body);
const del = (url: string) => request<void>("DELETE", url);

export interface TaskInput {
  title: string;
  statement: string;
  reference_code: string;
  reference_language: string;
  input_spec: string | null;
  time_limit_ms: number;
  memory_limit_mb: number;
  number?: number | null;
}

export interface SpecResult {
  engine: string;
  spec: string;
  confidence: number;
  notes: string[];
}

export const api = {
  authStatus: () => get<{ admin_required: boolean; admin: boolean; practice_ai_engines: boolean; practice_ai_code: boolean;
    force_runner_engine: string | null }>("/api/auth/status"),
  health: () => get<{ status: string; version: string; tasks: number; ai_providers: number; languages: Language[] }>("/api/health"),
  languages: () => get<Language[]>("/api/languages"),
  rules: () => get<{ categories: Record<string, string>; rules: Rule[] }>("/api/rules"),

  tasks: () => get<TaskSummary[]>("/api/tasks"),
  task: (id: number) => get<Task>(`/api/tasks/${id}`),
  createTask: (data: TaskInput) => post<Task>("/api/tasks", data),
  updateTask: (id: number, data: Partial<TaskInput>) => put<Task>(`/api/tasks/${id}`, data),
  deleteTask: (id: number) => del(`/api/tasks/${id}`),
  tests: (id: number, full = false) => get<TestRow[]>(`/api/tasks/${id}/tests${full ? "?full=true" : ""}`),
  addTest: (id: number, input: string, expected?: string, description = "") =>
    post<{ id: number; idx: number; expected: string }>(`/api/tasks/${id}/tests`, { input, expected: expected || null, description }),
  deleteTest: (taskId: number, testId: number) => del(`/api/tasks/${taskId}/tests/${testId}`),
  generateTests: (id: number, opts: { engine: string; provider_id?: number | null; spec_engine: string; count: number; seed?: number }) =>
    post<{ job_id: string }>(`/api/tasks/${id}/tests/generate`, opts),
  inferSpecDraft: (data: { statement: string; reference_code: string; reference_language: string; engine: string; provider_id?: number | null }) =>
    post<SpecResult>("/api/spec/infer", data),
  validateSpec: (spec: string) => post<{ ok: boolean; error?: string; normalized?: string }>("/api/spec/validate", { spec }),

  job: <R>(id: string, since = 0) => get<Job<R>>(`/api/jobs/${id}?since=${since}`),
  cancelJob: (id: string) => post<{ cancelled: boolean }>(`/api/jobs/${id}/cancel`),

  check: (task_id: number, flowchart: FcjDocument, engine: string, provider_id?: number | null) =>
    post<{ attempt_id: number; status: string; report: ValidationReport }>("/api/practice/check", { task_id, flowchart, engine, provider_id }),
  pseudocode: (attempt: number, engine?: string, provider_id?: number | null) =>
    post<Attempt>(`/api/practice/attempts/${attempt}/pseudocode`, { engine, provider_id }),
  translate: (attempt: number, language: string, engine?: string, provider_id?: number | null) =>
    post<Attempt>(`/api/practice/attempts/${attempt}/translate`, { language, engine, provider_id }),
  runTests: (attempt: number, engine?: string) => post<{ job_id: string }>(`/api/practice/attempts/${attempt}/run`, { engine }),

  modules: () => get<{ modules: ModuleInfo[]; pipelines: Record<string, string[]> }>("/api/modules"),
  sampleInput: (moduleId: string, taskId: number, language = "python") =>
    get<Record<string, unknown>>(`/api/modules/${moduleId}/sample-input?task_id=${taskId}&language=${language}`),
  compare: (moduleId: string, input: Record<string, unknown>, variants: { engine: string; provider_id?: number | null }[]) =>
    post<{ job_id: string }>(`/api/modules/${moduleId}/compare`, { input, variants }),
  runModule: (moduleId: string, input: Record<string, unknown>, engine: string, provider_id?: number | null) =>
    post<{ job_id: string }>(`/api/modules/${moduleId}/run`, { input, engine, provider_id }),

  presets: () => get<Preset[]>("/api/ai/presets"),
  providers: () => get<Provider[]>("/api/ai/providers"),
  createProvider: (data: Record<string, unknown>) => post<Provider>("/api/ai/providers", data),
  updateProvider: (id: number, data: Record<string, unknown>) => put<Provider>(`/api/ai/providers/${id}`, data),
  deleteProvider: (id: number) => del(`/api/ai/providers/${id}`),
  testProvider: (id: number) =>
    post<{ ok: boolean; error?: string; latency_ms?: number; model?: string; answer?: string }>(`/api/ai/providers/${id}/test`),
  providerModels: (id: number) => get<{ models: string[] }>(`/api/ai/providers/${id}/models`),
};

export type { Comparison, EngineRun };
