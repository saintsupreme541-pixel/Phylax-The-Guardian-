export type ThemeMode = "dark" | "light";
export type DateRangeKey = "15m" | "1h" | "24h" | "7d" | "all";
export type UserRole = "admin" | "engineer" | "viewer";

export type NavPageId =
  | "overview"
  | "live-monitor"
  | "cost-intelligence"
  | "agents"
  | "firewall"
  | "budgets"
  | "incidents"
  | "hindsight"
  | "providers"
  | "api-keys"
  | "ledger"
  | "integrations"
  | "reports"
  | "audit-logs"
  | "settings";

export interface AuthUser {
  id: string;
  email: string;
  full_name: string;
  role: UserRole;
  created_at?: string;
  last_login_at?: string;
}

export interface AuthConfig {
  allow_demo_login: boolean;
  require_api_auth: boolean;
}

export interface AuthSessionResponse {
  token: string;
  user: AuthUser;
}

export interface MemoryStatus {
  connected: boolean;
  label: string;
  source: string;
  base_url: string;
  last_error?: string;
  detail?: string;
}

export interface HealthInfo {
  status: string;
  mock_upstream: boolean;
  db: { backend: string; path: string };
  memory: MemoryStatus;
}

export interface MetricsSummary {
  total_spent_usd: number;
  total_saved_usd: number;
  total_tokens_saved: number;
  total_requests: number;
  blocked_count: number;
  killed_count: number;
  downgraded_count: number;
  avg_latency_ms: number;
  open_incidents: number;
}

export interface RequestRecord {
  id: string;
  created_at: string;
  provider: string;
  project: string;
  user: string;
  agent_id: string;
  trace_id: string;
  deploy_version: string;
  deploy_sha: string;
  original_model: string;
  final_model: string;
  input_tokens: number;
  output_tokens: number;
  tokens: number;
  cached_tokens: number;
  tokens_saved: number;
  original_cost_usd: number;
  final_cost_usd: number;
  saved_usd: number;
  status: "ALLOWED" | "DOWNGRADED" | "FLAGGED" | "BLOCKED" | "KILLED" | string;
  reason: string;
  incident_type: string | null;
  alert: number;
  response_status: number | null;
  latency_ms: number | null;
  response_json: string;
  commit_sha: string;
  commit_msg: string;
  error_log: string;
  service_name: string;
  phylax_actions: string;
  guardrail_rule: string;
  task_outcome: string;
  prompt_preview: string;
  org_id: string;
}

export interface ProjectForecast {
  project: string;
  budget_usd: number;
  spent_usd: number;
  percent_used: number;
  short_window_burn_usd_per_hr: number;
  projected_daily_usd: number;
  hours_until_exhausted: string;
  velocity_trend: string;
  risk_level: "SAFE" | "ELEVATED" | "LOW" | "MEDIUM" | "HIGH" | "CRITICAL" | string;
}

export interface IncidentRecord {
  id: string;
  request_id: string;
  created_at: string;
  project: string;
  agent_id: string;
  trace_id: string;
  deploy_sha: string;
  incident_type: string;
  status: "OPEN" | "VERIFIED" | "DISMISSED";
  reason: string;
  recalled_memory: string;
  recommended_fix: string;
  applied_policy: string;
  verified_note: string;
  memory_source: string;
  original_model?: string;
  original_cost_usd?: number;
  final_cost_usd?: number;
  saved_usd?: number;
}

export interface DeploymentRecord {
  id: string;
  project: string;
  deploy_sha: string;
  commit_message: string;
  author: string;
  created_at: string;
  spend_after_deploy: number;
  request_count: number;
}

export interface MemoryEntry {
  id: string;
  created_at: string;
  category: string;
  incident_type: string;
  project: string;
  agent_id: string;
  deploy_sha: string;
  cost_saved: number;
  summary: string;
  recommended_fix: string;
  applied_policy: string;
  source: string;
}

export interface LearnedRule {
  id: string;
  project: string;
  agent_id: string;
  incident_type: string;
  rule_text: string;
  applied_policy: string;
  trim_history: number;
  downgrade_model: number;
  source: string;
  updated_at: string;
}

export interface KillSwitch {
  scope_type: "global" | "agent" | "model";
  scope_value: string;
  active: boolean;
  reason: string;
  updated_at: string;
}

export interface OutcomeAnalytics {
  agent_id: string;
  total_requests: number;
  tasks_attempted: number;
  successful_tasks: number;
  failed_tasks: number;
  total_spend_usd: number;
  cost_per_successful_task_usd: number | null;
  success_rate_pct: number;
}

export interface GatewayKey {
  id: string;
  name: string;
  key_prefix: string;
  project: string;
  agent_id: string;
  org_id: string;
  created_by: string;
  created_at: string;
  last_used_at: string | null;
  revoked_at: string | null;
  api_key?: string;
}

export interface NotificationChannel {
  id: string;
  name: string;
  channel_type: "slack" | "telegram" | "webhook" | "email" | string;
  target: string;
  enabled: number | boolean;
  created_by: string;
  created_at: string;
}

export interface NotificationLog {
  id: string;
  created_at: string;
  channel_id: string;
  channel_type: string;
  event_type: string;
  title: string;
  status: string;
  detail: string;
}

export interface Organization {
  id: string;
  name: string;
  slug: string;
  plan: string;
  created_at: string;
}

export interface AnalyticsBreakdown {
  by_agent: OutcomeAnalytics[];
  by_workflow: Array<{
    workflow_id: string;
    service_name: string;
    org_id: string;
    steps: number;
    total_spend_usd: number;
    total_saved_usd: number;
    successful_tasks: number;
  }>;
  by_user: Array<{
    user: string;
    org_id: string;
    requests: number;
    total_spend_usd: number;
    total_saved_usd: number;
  }>;
  by_org: Array<{
    org_id: string;
    requests: number;
    total_spend_usd: number;
    total_saved_usd: number;
  }>;
}

export interface ProviderSummary {
  provider: string;
  connection_status: "configured" | "not_configured";
  vault_configured: boolean;
  env_configured: boolean;
  key_hint: string;
  updated_at: string;
  models: Array<{
    id: string;
    input: number;
    cached_input: number;
    output: number;
  }>;
  request_count: number;
  total_tokens: number;
  total_spend_usd: number;
  avg_latency_ms: number;
  error_rate: number;
  last_success_at: string;
}

export interface AuditEvent {
  id: string;
  timestamp: string;
  category: string;
  action: string;
  target: string;
  actor: string;
  detail: string;
}

export interface DashboardBundle {
  health: HealthInfo;
  groq: { connected: boolean; label: string; detail: string };
  metrics: MetricsSummary;
  history: RequestRecord[];
  forecasts: Record<string, ProjectForecast>;
  incidents: IncidentRecord[];
  policies_state: {
    budgets: Record<string, number>;
    max_steps: number;
    policies: Record<string, string>;
  };
  deployments: DeploymentRecord[];
  memories: MemoryEntry[];
  kill_switches_state: {
    global_active: boolean;
    switches: KillSwitch[];
  };
  outcomes: OutcomeAnalytics[];
  gateway_keys: GatewayKey[];
  notif_channels: NotificationChannel[];
  notif_logs: NotificationLog[];
  orgs: Organization[];
  analytics_breakdown: AnalyticsBreakdown;
  learned_rules: LearnedRule[];
  providers: ProviderSummary[];
  pricing: Record<string, { provider: string; input: number; cached_input: number; output: number }>;
  audit_logs: AuditEvent[];
}
