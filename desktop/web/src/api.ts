// Client for the local Shakil API (shakil_api.py). It listens on 127.0.0.1 only.
// The desktop shell injects the port and per-launch token as window.__SHAKIL__.

export interface Connection {
  port: number;
  token: string;
}

export class ApiError extends Error {
  readonly status: number;
  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

export interface ComponentResult {
  name: string;
  status: string;
  data: Record<string, unknown>;
  errors: string[];
  warnings: string[];
}
export type Hardware = Record<string, ComponentResult>;

export interface ModelInfo {
  name: string;
  model: string;
  base_url: string;
  tier: string;
  priority: number;
  key_saved: boolean;
  available: boolean;
  tokens_used: number;
}

export interface ProviderInput {
  name: string;
  base_url: string;
  model: string;
  tier: "free" | "premium";
  priority: number;
}

export interface TestResult {
  ok: boolean;
  latency_ms: number;
  reply?: string;
  error?: string;
}

export interface ChatReply {
  reply: string;
  provider: string;
  model: string;
}

export interface ActivityRow {
  time: number;
  action: string;
  command: string;
  result: string;
}

export interface Finding {
  module: string;
  title: string;
  severity: "critical" | "high" | "medium" | "low" | "info";
  cause: string;
  explanation: string;
  evidence: string;
  manual_advice: string;
  steps: string[];
  key: string;
}

export interface RepairPlan {
  plan_id: string | null;
  text: string;
}

export interface RepairStep {
  finding: string;
  step: string;
  command: string;
  status: string;
  output: string;
  verify_output: string;
  backup: string | null;
  rollback: string;
}

export interface RepairResult {
  run_id: string;
  restore_point: string;
  steps: RepairStep[];
  resolved: string[];
  remaining: string[];
  new_issues: string[];
  unverified: string[];
  not_verified: string[];
  restart_required: boolean;
  rollback: string[];
}

export interface Settings {
  theme: "dark" | "light";
  first_run_done: boolean;
}

declare global {
  interface Window {
    __SHAKIL__?: Connection;
  }
}

export function readConnection(): Connection | null {
  const c = typeof window !== "undefined" ? window.__SHAKIL__ : undefined;
  return c && c.port && c.token ? c : null;
}

// FastAPI returns a string for HTTPException and a list of {msg} for validation errors.
export function errorMessage(detail: unknown, status: number): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((d) => (d && typeof d.msg === "string" ? d.msg : "Invalid input"))
      .join("; ");
  }
  return `Request failed (${status})`;
}

export function messageOf(e: unknown): string {
  return e instanceof Error ? e.message : "Unexpected error.";
}

export type FetchFn = (input: string, init?: RequestInit) => Promise<Response>;

export function createClient(conn: Connection, fetchFn: FetchFn = (i, n) => fetch(i, n)) {
  async function request(method: string, path: string, body?: unknown): Promise<string> {
    const headers: Record<string, string> = { "X-Shakil-Token": conn.token };
    let payload: string | undefined;
    if (body !== undefined) {
      headers["Content-Type"] = "application/json";
      payload = JSON.stringify(body);
    }
    let res: Response;
    try {
      res = await fetchFn(`http://127.0.0.1:${conn.port}${path}`, { method, headers, body: payload });
    } catch {
      throw new ApiError(0, "Cannot reach the Shakil service. Restart the application.");
    }
    const text = await res.text();
    if (!res.ok) {
      let detail: unknown = null;
      try {
        detail = JSON.parse(text)?.detail;
      } catch {
        detail = null;
      }
      throw new ApiError(res.status, errorMessage(detail, res.status));
    }
    return text;
  }

  async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
    const text = await request(method, path, body);
    return (text ? JSON.parse(text) : null) as T;
  }

  return {
    health: () => call<{ status: string; version: string }>("GET", "/health"),
    hardware: () => call<Hardware>("GET", "/hardware"),
    models: () => call<ModelInfo[]>("GET", "/models"),
    addModel: (p: ProviderInput) => call<{ name: string }>("POST", "/models", p),
    saveKey: (name: string, apiKey: string) =>
      call<{ saved: boolean }>("PUT", `/models/${encodeURIComponent(name)}/key`, { api_key: apiKey }),
    deleteModel: (name: string) => call<{ deleted: string }>("DELETE", `/models/${encodeURIComponent(name)}`),
    testModel: (name: string) => call<TestResult>("POST", `/models/${encodeURIComponent(name)}/test`),
    chat: (message: string) => call<ChatReply>("POST", "/chat", { message }),
    activity: (limit = 100) => call<ActivityRow[]>("GET", `/activity?limit=${limit}`),
    security: () => call<Record<string, ComponentResult>>("GET", "/security"),
    network: () => call<Record<string, ComponentResult>>("GET", "/network"),
    scan: () => call<{ findings: Finding[] }>("POST", "/scan"),
    plan: () => call<RepairPlan>("POST", "/repair/plan"),
    approve: (planId: string, confirm: string) =>
      call<RepairResult>("POST", `/repair/${encodeURIComponent(planId)}/approve`, { confirm }),
    reports: () => call<string[]>("GET", "/reports"),
    createReport: (formats: string[]) => call<{ files: string[] }>("POST", "/reports", { formats }),
    reportText: (name: string) => request("GET", `/reports/${encodeURIComponent(name)}`),
    settings: () => call<Settings>("GET", "/settings"),
    saveSettings: (patch: Partial<Settings>) => call<Settings>("PUT", "/settings", patch),
  };
}

export type Client = ReturnType<typeof createClient>;
