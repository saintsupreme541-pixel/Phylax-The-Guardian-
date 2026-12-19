import type { DateRangeKey, RequestRecord } from "../types/guardian";

export function formatUsd(amount: number | null | undefined, compact = false): string {
  const val = Number(amount ?? 0);
  if (!Number.isFinite(val)) return "$0.00";
  if (val > 0 && val < 0.01 && !compact) {
    return `$${val.toFixed(4)}`;
  }
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    minimumFractionDigits: 2,
    maximumFractionDigits: val > 0 && val < 1 ? 4 : 2,
  }).format(val);
}

export function formatInt(n: number | null | undefined): string {
  return new Intl.NumberFormat("en-US").format(Math.round(Number(n ?? 0)));
}

export function formatPct(ratio: number | null | undefined, decimals = 1): string {
  const val = Number(ratio ?? 0);
  if (!Number.isFinite(val)) return "0.0%";
  return `${(val * 100).toFixed(decimals)}%`;
}

export function formatLatency(ms: number | null | undefined): string {
  const val = Number(ms ?? 0);
  if (!val || !Number.isFinite(val)) return "—";
  if (val >= 1000) return `${(val / 1000).toFixed(2)}s`;
  return `${Math.round(val)}ms`;
}

export function formatRelativeTime(iso: string | null | undefined): string {
  if (!iso) return "Never";
  const ms = Date.parse(iso);
  if (Number.isNaN(ms)) return iso;
  const diffSec = Math.max(0, Math.floor((Date.now() - ms) / 1000));
  if (diffSec < 60) return `${diffSec}s ago`;
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)}m ago`;
  if (diffSec < 86400) return `${Math.floor(diffSec / 3600)}h ago`;
  return `${Math.floor(diffSec / 86400)}d ago`;
}

export function formatTimestamp(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString(undefined, {
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

export function timeRangeCutoff(range: DateRangeKey): number {
  const now = Date.now();
  switch (range) {
    case "15m":
      return now - 15 * 60 * 1000;
    case "1h":
      return now - 60 * 60 * 1000;
    case "24h":
      return now - 24 * 60 * 60 * 1000;
    case "7d":
      return now - 7 * 24 * 60 * 60 * 1000;
    default:
      return 0;
  }
}

export function filterHistory(
  rows: RequestRecord[],
  opts: { orgId?: string; project?: string; range?: DateRangeKey },
): RequestRecord[] {
  const cutoff = opts.range ? timeRangeCutoff(opts.range) : 0;
  return rows.filter((row) => {
    if (opts.orgId && opts.orgId !== "all" && row.org_id !== opts.orgId) return false;
    if (opts.project && opts.project !== "all" && row.project !== opts.project) return false;
    if (cutoff > 0) {
      const ts = Date.parse(row.created_at);
      if (!Number.isNaN(ts) && ts < cutoff) return false;
    }
    return true;
  });
}

export function computeRiskLevel(req: RequestRecord): "LOW" | "MEDIUM" | "HIGH" | "CRITICAL" {
  if (req.status === "KILLED" || req.status === "BLOCKED") return "CRITICAL";
  if (req.incident_type || req.status === "FLAGGED") return "HIGH";
  if (req.status === "DOWNGRADED" || req.final_cost_usd >= 0.05) return "MEDIUM";
  return "LOW";
}

export function downloadTextFile(filename: string, content: string, mimeType: string): void {
  const blob = new Blob([content], { type: mimeType });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
}

export function exportRequestsCsv(rows: RequestRecord[]): void {
  const headers = [
    "id",
    "created_at",
    "org_id",
    "project",
    "agent_id",
    "provider",
    "original_model",
    "final_model",
    "input_tokens",
    "output_tokens",
    "cached_tokens",
    "tokens_saved",
    "original_cost_usd",
    "final_cost_usd",
    "saved_usd",
    "latency_ms",
    "status",
    "phylax_actions",
    "incident_type",
    "task_outcome",
  ];
  const escapeCsv = (val: unknown) => {
    const s = String(val ?? "");
    return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  const lines = [
    headers.join(","),
    ...rows.map((r) => headers.map((h) => escapeCsv((r as unknown as Record<string, unknown>)[h])).join(",")),
  ];
  downloadTextFile(`phylax-telemetry-${new Date().toISOString().slice(0, 10)}.csv`, lines.join("\n"), "text/csv;charset=utf-8");
}
