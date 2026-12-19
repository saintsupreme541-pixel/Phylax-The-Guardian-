import type { AuthConfig, AuthSessionResponse, AuthUser, DashboardBundle, GatewayKey } from "../types/guardian";

const TOKEN_STORAGE_KEY = "phylax_auth_token";

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export function getStoredToken(): string | null {
  try {
    return window.localStorage.getItem(TOKEN_STORAGE_KEY);
  } catch {
    return null;
  }
}

export function setStoredToken(token: string | null): void {
  try {
    if (token) window.localStorage.setItem(TOKEN_STORAGE_KEY, token);
    else window.localStorage.removeItem(TOKEN_STORAGE_KEY);
  } catch {
    // ignore storage errors
  }
}

async function requestJson<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = getStoredToken();
  const headers = new Headers(init.headers);
  if (token && !headers.has("Authorization")) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  if (init.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const resp = await fetch(path, { ...init, headers });
  const text = await resp.text();
  if (!resp.ok) {
    let message = `HTTP ${resp.status}`;
    try {
      const parsed = JSON.parse(text) as { detail?: string; error?: { message?: string } };
      message = parsed.detail || parsed.error?.message || message;
    } catch {
      if (text) message = text;
    }
    if (resp.status === 401) {
      setStoredToken(null);
    }
    throw new ApiError(resp.status, message);
  }
  if (!text) return {} as T;
  return JSON.parse(text) as T;
}

export const api = {
  getAuthConfig: () => requestJson<AuthConfig>("/api/auth/config"),
  getMe: () => requestJson<{ user: AuthUser }>("/api/auth/me"),
  login: (email: string, password: string) =>
    requestJson<AuthSessionResponse>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    }),
  register: (payload: { full_name: string; email: string; password: string; confirm_password: string }) =>
    requestJson<AuthSessionResponse>("/api/auth/register", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  demoLogin: () =>
    requestJson<AuthSessionResponse>("/api/auth/demo", {
      method: "POST",
      body: JSON.stringify({}),
    }),
  logout: () =>
    requestJson<{ status: string }>("/api/auth/logout", {
      method: "POST",
      body: JSON.stringify({}),
    }),
  getDashboard: (limit = 500) => requestJson<DashboardBundle>(`/api/dashboard?limit=${limit}`),
  toggleKillSwitch: (payload: { scope_type: string; scope_value: string; active: boolean; reason: string }) =>
    requestJson<{ global_active: boolean; switches: unknown[] }>("/api/kill-switches/toggle", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  setAgentPolicy: (agentId: string, mode: string) =>
    requestJson<{ agent_id: string; mode: string }>(`/api/policies/${encodeURIComponent(agentId)}`, {
      method: "PUT",
      body: JSON.stringify({ mode }),
    }),
  setBudget: (project: string, limitUsd: number) =>
    requestJson<{ project: string; limit_usd: number }>(`/api/budgets/${encodeURIComponent(project)}`, {
      method: "PUT",
      body: JSON.stringify({ limit_usd: limitUsd }),
    }),
  setMaxSteps: (maxSteps: number) =>
    requestJson<{ max_steps: number }>("/api/settings/max-steps", {
      method: "PUT",
      body: JSON.stringify({ max_steps: maxSteps }),
    }),
  saveGuardrails: (budgets: Record<string, number>, maxSteps: number) =>
    requestJson<{ status: string }>("/api/guardrails", {
      method: "PUT",
      body: JSON.stringify({ budgets, max_steps: maxSteps }),
    }),
  verifyIncident: (incidentId: string, payload: { policy: string; fix_note: string }) =>
    requestJson<{ stored_in: string; verified: boolean }>(`/api/incidents/${encodeURIComponent(incidentId)}/verify`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  dismissIncident: (incidentId: string) =>
    requestJson<{ status: string }>(`/api/incidents/${encodeURIComponent(incidentId)}/dismiss`, {
      method: "POST",
      body: JSON.stringify({}),
    }),
  compareIncident: (incidentId: string) =>
    requestJson<{ stateless: Record<string, unknown>; with_memory: Record<string, unknown> }>(
      `/api/incidents/${encodeURIComponent(incidentId)}/compare`,
      { method: "POST", body: JSON.stringify({}) },
    ),
  runSimulation: (scenario: string) =>
    requestJson<{ scenario: string; results: Array<{ status_code: number; guardian_status: string; model: string }> }>(
      `/api/simulate/${encodeURIComponent(scenario)}`,
      { method: "POST", body: JSON.stringify({}) },
    ),
  setRequestOutcome: (requestId: string, outcome: "success" | "failure") =>
    requestJson<{ request_id: string; task_outcome: string }>(`/api/requests/${encodeURIComponent(requestId)}/outcome`, {
      method: "POST",
      body: JSON.stringify({ outcome }),
    }),
  createKey: (payload: { name: string; project: string; agent_id: string; org_id: string }) =>
    requestJson<GatewayKey>("/api/keys", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  revokeKey: (keyId: string) =>
    requestJson<{ status: string }>(`/api/keys/${encodeURIComponent(keyId)}`, {
      method: "DELETE",
    }),
  setProviderSecret: (provider: string, apiKey: string) =>
    requestJson<{ provider: string; configured: boolean }>(`/api/secrets/${encodeURIComponent(provider)}`, {
      method: "PUT",
      body: JSON.stringify({ api_key: apiKey }),
    }),
  deleteProviderSecret: (provider: string) =>
    requestJson<{ provider: string; deleted: boolean }>(`/api/secrets/${encodeURIComponent(provider)}`, {
      method: "DELETE",
    }),
  createOrg: (payload: { name: string; slug: string; plan: string }) =>
    requestJson<{ id: string; name: string; slug: string; plan: string }>("/api/orgs", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  createNotifChannel: (payload: { name: string; channel_type: string; target: string; secret: string }) =>
    requestJson<{ id: string }>("/api/notifications/channels", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  deleteNotifChannel: (channelId: string) =>
    requestJson<{ status: string }>(`/api/notifications/channels/${encodeURIComponent(channelId)}`, {
      method: "DELETE",
    }),
  testNotif: (title: string, message: string) =>
    requestJson<{ deliveries: unknown[] }>("/api/notifications/test", {
      method: "POST",
      body: JSON.stringify({ title, message }),
    }),
  testGroq: (prompt: string, project: string, agentId: string) =>
    requestJson<{ result: Record<string, unknown> }>("/api/groq/test", {
      method: "POST",
      body: JSON.stringify({ prompt, project, agent_id: agentId }),
    }),
  exportAdminSnapshot: () => requestJson<Record<string, unknown>>("/api/admin/export"),
  fetchMetricsText: async () => {
    const resp = await fetch("/metrics");
    return resp.text();
  },
  resetDemo: () =>
    requestJson<{ status: string }>("/api/reset", {
      method: "POST",
      body: JSON.stringify({}),
    }),
};
