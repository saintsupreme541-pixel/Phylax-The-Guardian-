import React, { useEffect, useState } from "react";
import { Building2, Download, History, Moon, Plus, RotateCcw, Sun } from "lucide-react";
import type { AuthUser, DashboardBundle, RequestRecord, ThemeMode } from "../types/guardian";
import { downloadTextFile, exportRequestsCsv, formatTimestamp } from "../lib/format";
import { Button, Panel, PanelHeader, StatusBadge } from "../components/ui/Primitives";
import { api } from "../lib/api";

export const ReportsPage: React.FC<{
  data: DashboardBundle;
  filteredHistory: RequestRecord[];
  isAdmin: boolean;
}> = ({ data, filteredHistory, isAdmin }) => {
  const [promText, setPromText] = useState<string>("");

  useEffect(() => {
    api.fetchMetricsText().then(setPromText).catch(() => {});
  }, [data.metrics.total_requests]);

  const handleGovernanceExport = async () => {
    const snap = await api.exportAdminSnapshot();
    downloadTextFile(
      `phylax-governance-export-${new Date().toISOString().slice(0, 10)}.json`,
      JSON.stringify(snap, null, 2),
      "application/json",
    );
  };

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <Panel>
          <PanelHeader
            title="FinOps & Telemetry Exports"
            subtitle="Export scoped request history, token economics, and outcome attribution in CSV or JSON."
          />
          <div className="flex flex-wrap gap-2.5">
            <Button variant="primary" size="sm" onClick={() => exportRequestsCsv(filteredHistory)}>
              <Download className="w-3.5 h-3.5" /> Export Requests CSV ({filteredHistory.length})
            </Button>
            <Button
              variant="secondary"
              size="sm"
              onClick={() =>
                downloadTextFile(
                  `phylax-finops-report-${new Date().toISOString().slice(0, 10)}.json`,
                  JSON.stringify(
                    {
                      generated_at: new Date().toISOString(),
                      metrics: data.metrics,
                      forecasts: data.forecasts,
                      outcomes: data.outcomes,
                      analytics_breakdown: data.analytics_breakdown,
                    },
                    null,
                    2,
                  ),
                  "application/json",
                )
              }
            >
              <Download className="w-3.5 h-3.5" /> Export FinOps Summary JSON
            </Button>
            {isAdmin && (
              <Button variant="secondary" size="sm" onClick={handleGovernanceExport}>
                <Download className="w-3.5 h-3.5" /> Full Admin Governance Snapshot
              </Button>
            )}
          </div>
        </Panel>

        <Panel>
          <PanelHeader
            title="Prometheus /metrics Scrape Output"
            subtitle="Live OpenMetrics exposition endpoint for Grafana, Datadog, and Kubernetes monitoring."
          />
          <pre className="rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] p-3 font-mono-tech text-[11px] overflow-x-auto max-h-48 leading-4.5">
            {promText || "Loading /metrics…"}
          </pre>
        </Panel>
      </div>
    </div>
  );
};

export const AuditLogsPage: React.FC<{ data: DashboardBundle }> = ({ data }) => {
  const [category, setCategory] = useState("ALL");
  const categories = Array.from(new Set(data.audit_logs.map((a) => a.category))).sort();
  const rows = data.audit_logs.filter((a) => (category === "ALL" ? true : a.category === category));

  return (
    <Panel>
      <PanelHeader
        title="Governance Audit Logs"
        subtitle="Chronological trace of kill switch events, policy changes, incident verifications, API keys, and vault updates."
        action={
          <select
            aria-label="Filter audit logs by category"
            value={category}
            onChange={(e) => setCategory(e.target.value)}
            className="h-8 px-2.5 rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] text-[12px]"
          >
            <option value="ALL">All Categories</option>
            {categories.map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </select>
        }
      />
      <div className="overflow-x-auto">
        <table className="w-full text-left border-collapse text-[12.5px]">
          <thead>
            <tr className="border-b border-[var(--border-subtle)] text-[11.5px] text-[var(--text-muted)]">
              <th className="py-2 pr-3 font-medium">Timestamp</th>
              <th className="py-2 px-3 font-medium">Category</th>
              <th className="py-2 px-3 font-medium">Action</th>
              <th className="py-2 px-3 font-medium">Target</th>
              <th className="py-2 px-3 font-medium">Actor</th>
              <th className="py-2 pl-3 font-medium">Detail</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((ev) => (
              <tr key={ev.id} className="border-b border-[var(--border-subtle)]/60">
                <td className="py-2.5 pr-3 font-mono-tech text-[11px] text-[var(--text-secondary)]">
                  {formatTimestamp(ev.timestamp)}
                </td>
                <td className="py-2.5 px-3 font-mono-tech text-[11.5px]">{ev.category}</td>
                <td className="py-2.5 px-3">
                  <StatusBadge status={ev.action} />
                </td>
                <td className="py-2.5 px-3 font-mono-tech text-[12px]">{ev.target}</td>
                <td className="py-2.5 px-3 font-mono-tech text-[11.5px] text-[var(--text-secondary)]">{ev.actor}</td>
                <td className="py-2.5 pl-3 text-[var(--text-secondary)]">{ev.detail}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {rows.length === 0 && (
        <div className="py-6 text-center text-[12.5px] text-[var(--text-secondary)] flex items-center justify-center gap-2">
          <History className="w-4 h-4" /> No audit records found for this category.
        </div>
      )}
    </Panel>
  );
};

export const SettingsPage: React.FC<{
  data: DashboardBundle;
  user: AuthUser;
  theme: ThemeMode;
  onToggleTheme: () => void;
  onCreateOrg: (payload: { name: string; slug: string; plan: string }) => Promise<void>;
  onTriggerResetDemo: () => void;
}> = ({ data, user, theme, onToggleTheme, onCreateOrg, onTriggerResetDemo }) => {
  const [name, setName] = useState("");
  const [slug, setSlug] = useState("");
  const [plan, setPlan] = useState("pro");
  const [busy, setBusy] = useState(false);

  const isAdmin = user.role === "admin";

  const handleOrg = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim() || !slug.trim()) return;
    setBusy(true);
    try {
      await onCreateOrg({ name: name.trim(), slug: slug.trim(), plan });
      setName("");
      setSlug("");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
        {/* Multi-Tenancy Organizations */}
        <Panel>
          <PanelHeader
            title="Organizations & Multi-Tenancy"
            subtitle="Isolate spend attribution, gateway keys, and outcome metrics by tenant slug (x-phylax-org-id)."
          />
          {isAdmin && (
            <form onSubmit={handleOrg} className="grid grid-cols-1 sm:grid-cols-4 gap-2 pb-4 mb-4 border-b border-[var(--border-subtle)]">
              <input
                type="text"
                required
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="Org name"
                className="h-8 px-2.5 rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] text-[12px]"
              />
              <input
                type="text"
                required
                value={slug}
                onChange={(e) => setSlug(e.target.value)}
                placeholder="tenant-slug"
                className="h-8 px-2.5 rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] font-mono-tech text-[12px]"
              />
              <select
                aria-label="Organization plan"
                value={plan}
                onChange={(e) => setPlan(e.target.value)}
                className="h-8 px-2 rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] text-[12px]"
              >
                <option value="pro">pro</option>
                <option value="enterprise">enterprise</option>
                <option value="starter">starter</option>
              </select>
              <Button type="submit" variant="primary" size="sm" className="h-8" disabled={busy}>
                <Plus className="w-3.5 h-3.5" /> Create Org
              </Button>
            </form>
          )}
          <div className="space-y-2">
            {data.orgs.map((org) => (
              <div
                key={org.id}
                className="flex items-center justify-between gap-2 rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] px-3 py-2 text-[12.5px]"
              >
                <div className="flex items-center gap-2">
                  <Building2 className="w-4 h-4 text-[var(--accent-primary)]" />
                  <div>
                    <div className="font-medium">{org.name}</div>
                    <div className="font-mono-tech text-[11px] text-[var(--text-muted)]">{org.slug}</div>
                  </div>
                </div>
                <StatusBadge status={org.plan} />
              </div>
            ))}
          </div>
        </Panel>

        {/* Appearance & Dangerous Maintenance */}
        <div className="space-y-4">
          <Panel>
            <PanelHeader
              title="Workspace Preferences"
              subtitle="Persisted locally per browser session."
            />
            <div className="flex items-center justify-between rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] px-3.5 py-3">
              <div>
                <div className="text-[13px] font-medium">Color Theme</div>
                <div className="text-[11.5px] text-[var(--text-secondary)]">
                  Switch between precision dark mode and high-contrast light mode.
                </div>
              </div>
              <Button size="sm" variant="secondary" onClick={onToggleTheme}>
                {theme === "dark" ? <Sun className="w-3.5 h-3.5" /> : <Moon className="w-3.5 h-3.5" />}
                <span>{theme === "dark" ? "Light Mode" : "Dark Mode"}</span>
              </Button>
            </div>
          </Panel>

          {isAdmin && (
            <Panel>
              <PanelHeader
                title="Workspace Data Maintenance (Admin)"
                subtitle="Clear telemetry, incidents, and custom policies back to baseline seeded defaults."
              />
              <Button variant="danger" onClick={onTriggerResetDemo}>
                <RotateCcw className="w-3.5 h-3.5" /> Reset Demo Workspace
              </Button>
            </Panel>
          )}
        </div>
      </div>
    </div>
  );
};
