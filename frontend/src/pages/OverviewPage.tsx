import React, { useMemo, useState } from "react";
import type { EChartsOption } from "echarts";
import clsx from "clsx";
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  Bot,
  Shield,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  TrendingUp,
} from "lucide-react";
import type { DashboardBundle, NavPageId, RequestRecord, ThemeMode } from "../types/guardian";
import { formatInt, formatLatency, formatRelativeTime, formatTimestamp, formatUsd } from "../lib/format";
import { Button, EmptyState, Panel, PanelHeader, StatusBadge } from "../components/ui/Primitives";
import { EChart } from "../components/ui/EChart";

interface OverviewPageProps {
  data: DashboardBundle;
  filteredHistory: RequestRecord[];
  theme: ThemeMode;
  onNavigate: (page: NavPageId) => void;
  onSelectRequest: (req: RequestRecord) => void;
  onTriggerGlobalKill: () => void;
  canEdit: boolean;
}

export const OverviewPage: React.FC<OverviewPageProps> = ({
  data,
  filteredHistory,
  theme,
  onNavigate,
  onSelectRequest,
  onTriggerGlobalKill,
  canEdit,
}) => {
  const [chartView, setChartView] = useState<"trend" | "providers">("trend");

  const budgets = data.policies_state.budgets;
  const totalBudget = Object.values(budgets).reduce((acc, v) => acc + Number(v || 0), 0);

  // Scoped metrics from filtered requests so org/project/date filters update accurately.
  const scoped = useMemo(() => {
    const spent = filteredHistory.reduce((acc, r) => acc + Number(r.final_cost_usd || 0), 0);
    const saved = filteredHistory.reduce((acc, r) => acc + Number(r.saved_usd || 0), 0);
    const blocked = filteredHistory.filter((r) => r.status === "BLOCKED" || r.status === "KILLED").length;
    const tokensSaved = filteredHistory.reduce((acc, r) => acc + Number(r.tokens_saved || 0), 0);
    const uniqueAgents = new Set(filteredHistory.map((r) => r.agent_id).filter(Boolean)).size;
    return {
      spent,
      saved,
      blocked,
      tokensSaved,
      total: filteredHistory.length,
      uniqueAgents,
    };
  }, [filteredHistory]);

  const utilization = totalBudget > 0 ? scoped.spent / totalBudget : 0;
  const openIncidents = data.incidents.filter((i) => i.status === "OPEN");
  const forecastList = Object.values(data.forecasts);
  const projected24h = forecastList.reduce((acc, f) => acc + Number(f.projected_daily_usd || 0), 0);
  const projectedMonthEnd = scoped.spent + projected24h * 7;

  const globalKilled = data.kill_switches_state.global_active;
  const activeKillCount = data.kill_switches_state.switches.filter((s) => s.active).length;
  const highestRiskForecast = forecastList.find((f) => f.risk_level === "CRITICAL" || f.risk_level === "HIGH");
  const activeRiskLevel = globalKilled
    ? "CRITICAL"
    : openIncidents.length > 0 || highestRiskForecast
      ? "HIGH"
      : scoped.blocked > 0
        ? "MEDIUM"
        : "LOW";

  const latestEvent = filteredHistory.find((r) => r.status !== "ALLOWED") ?? filteredHistory[0];

  // Primary Interactive Expenditure & Forecast ECharts Option
  const mainChartOption = useMemo<EChartsOption>(() => {
    const ordered = [...filteredHistory].reverse();
    const borderCol = theme === "dark" ? "#252B36" : "#E2E8F0";
    const textCol = theme === "dark" ? "#94A3B8" : "#475569";

    if (chartView === "providers") {
      const providers = Array.from(new Set(ordered.map((r) => r.provider))).sort();
      const labels = ordered.map((r) => formatTimestamp(r.created_at));
      const palette = ["#818CF8", "#34D399", "#38BDF8", "#FBBF24", "#F87171"];
      return {
        tooltip: { trigger: "axis", axisPointer: { type: "shadow" } },
        legend: { top: 0, right: 0, textStyle: { color: textCol, fontSize: 11 } },
        grid: { left: 52, right: 16, top: 34, bottom: 52 },
        xAxis: { type: "category", data: labels, axisLine: { lineStyle: { color: borderCol } } },
        yAxis: {
          type: "value",
          splitLine: { lineStyle: { color: borderCol, type: "dashed" } },
          axisLabel: { formatter: (v: number) => `$${v.toFixed(3)}` },
        },
        dataZoom: [{ type: "inside" }, { type: "slider", height: 18, bottom: 6 }],
        series: providers.map((prov, idx) => ({
          name: prov,
          type: "bar",
          stack: "provider",
          itemStyle: { color: palette[idx % palette.length] },
          data: ordered.map((r) => (r.provider === prov ? Number(r.final_cost_usd.toFixed(6)) : 0)),
        })),
      };
    }

    let cumActual = 0;
    let cumSaved = 0;
    const labels: string[] = [];
    const actualSeries: number[] = [];
    const potentialSeries: number[] = [];
    const anomalyPoints: Array<{ name: string; coord: [number, number]; value: string }> = [];

    ordered.forEach((r, idx) => {
      cumActual += Number(r.final_cost_usd || 0);
      cumSaved += Number(r.saved_usd || 0);
      labels.push(formatTimestamp(r.created_at));
      actualSeries.push(Number(cumActual.toFixed(6)));
      potentialSeries.push(Number((cumActual + cumSaved).toFixed(6)));
      if (r.incident_type || r.status === "BLOCKED" || r.status === "KILLED") {
        anomalyPoints.push({
          name: r.incident_type || r.status,
          coord: [idx, Number(cumActual.toFixed(6))],
          value: r.status,
        });
      }
    });

    // Forecast extension points computed from real burn rate if history exists.
    const forecastSeries: Array<number | null> = actualSeries.map(() => null);
    if (actualSeries.length > 0) {
      forecastSeries[actualSeries.length - 1] = actualSeries[actualSeries.length - 1];
      const stepDelta = projected24h > 0 ? projected24h / 6 : 0;
      for (let i = 1; i <= 3; i++) {
        labels.push(`+${i * 4}h est`);
        forecastSeries.push(Number((cumActual + stepDelta * i).toFixed(6)));
      }
    }

    return {
      tooltip: {
        trigger: "axis",
        backgroundColor: theme === "dark" ? "#151922" : "#FFFFFF",
        borderColor: borderCol,
        textStyle: { color: theme === "dark" ? "#F1F5F9" : "#0F172A", fontSize: 12 },
      },
      legend: {
        top: 0,
        right: 0,
        textStyle: { color: textCol, fontSize: 11 },
      },
      grid: { left: 56, right: 18, top: 34, bottom: 52 },
      xAxis: {
        type: "category",
        data: labels,
        boundaryGap: false,
        axisLine: { lineStyle: { color: borderCol } },
        axisLabel: { color: textCol, fontSize: 11 },
      },
      yAxis: {
        type: "value",
        splitLine: { lineStyle: { color: borderCol, type: "dashed" } },
        axisLabel: { color: textCol, fontSize: 11, formatter: (v: number) => `$${v.toFixed(2)}` },
      },
      dataZoom: [{ type: "inside" }, { type: "slider", height: 18, bottom: 6 }],
      series: [
        {
          name: "Actual Spend",
          type: "line",
          smooth: false,
          symbol: "circle",
          symbolSize: 5,
          lineStyle: { width: 2, color: "#818CF8" },
          itemStyle: { color: "#818CF8" },
          areaStyle: { color: "rgba(129, 140, 248, 0.14)" },
          data: actualSeries,
          markPoint: anomalyPoints.length
            ? {
                symbol: "circle",
                symbolSize: 8,
                label: { show: false },
                itemStyle: { color: "#F87171", borderColor: theme === "dark" ? "#090B10" : "#FFFFFF", borderWidth: 1.5 },
                data: anomalyPoints.slice(-10),
              }
            : undefined,
          markLine: totalBudget
            ? {
                silent: true,
                symbol: "none",
                lineStyle: { type: "dashed", color: "#FBBF24", width: 1.5 },
                label: { formatter: `Budget $${totalBudget.toFixed(0)}`, color: "#FBBF24", fontSize: 11 },
                data: [{ yAxis: totalBudget }],
              }
            : undefined,
        },
        {
          name: "Unmitigated Potential",
          type: "line",
          smooth: false,
          symbol: "none",
          lineStyle: { width: 1.5, type: "dotted", color: "#34D399" },
          itemStyle: { color: "#34D399" },
          data: potentialSeries,
        },
        {
          name: "Forecast Trajectory",
          type: "line",
          smooth: false,
          symbol: "diamond",
          symbolSize: 5,
          lineStyle: { width: 2, type: "dashed", color: "#38BDF8" },
          itemStyle: { color: "#38BDF8" },
          data: forecastSeries,
        },
      ],
    };
  }, [chartView, filteredHistory, projected24h, theme, totalBudget]);

  // Provider breakdown horizontal bar data
  const providerBreakdown = useMemo(() => {
    const map = new Map<string, { spend: number; count: number }>();
    for (const r of filteredHistory) {
      const cur = map.get(r.provider) ?? { spend: 0, count: 0 };
      cur.spend += Number(r.final_cost_usd || 0);
      cur.count += 1;
      map.set(r.provider, cur);
    }
    return Array.from(map.entries())
      .map(([provider, v]) => ({ provider, ...v }))
      .sort((a, b) => b.spend - a.spend);
  }, [filteredHistory]);

  const maxProviderSpend = Math.max(...providerBreakdown.map((p) => p.spend), 0.0001);

  return (
    <div className="space-y-5">
      {/* Primary Financial Metrics (Asymmetric 4+4 KPI hierarchy) */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <Panel className="p-4">
          <div className="text-[12px] text-[var(--text-secondary)]">Total AI Expenditure</div>
          <div className="mt-1.5 text-[24px] font-semibold tracking-[-0.02em] tabular-nums text-[var(--text-primary)]">
            {formatUsd(scoped.spent)}
          </div>
          <div className="mt-1.5 flex items-center justify-between text-[11.5px] text-[var(--text-secondary)]">
            <span>{(utilization * 100).toFixed(1)}% of active budget</span>
            <span className="font-mono-tech">{formatInt(scoped.total)} req</span>
          </div>
        </Panel>

        <Panel className="p-4">
          <div className="text-[12px] text-[var(--text-secondary)]">Prevented Expenditure</div>
          <div className="mt-1.5 text-[24px] font-semibold tracking-[-0.02em] tabular-nums text-[var(--status-healthy)]">
            {formatUsd(scoped.saved)}
          </div>
          <div className="mt-1.5 flex items-center justify-between text-[11.5px] text-[var(--text-secondary)]">
            <span>{formatInt(scoped.tokensSaved)} tokens trimmed</span>
            <span className="font-mono-tech text-[var(--status-healthy)]">
              {scoped.spent + scoped.saved > 0
                ? `${((scoped.saved / (scoped.spent + scoped.saved)) * 100).toFixed(1)}% saved`
                : "0%"}
            </span>
          </div>
        </Panel>

        <Panel className="p-4">
          <div className="text-[12px] text-[var(--text-secondary)]">Current Budget &amp; Projected Est.</div>
          <div className="mt-1.5 text-[24px] font-semibold tracking-[-0.02em] tabular-nums text-[var(--text-primary)]">
            {formatUsd(totalBudget, true)}
          </div>
          <div className="mt-1.5 flex items-center justify-between text-[11.5px] text-[var(--text-secondary)]">
            <span>Proj. month-end: {formatUsd(projectedMonthEnd, true)}</span>
            <TrendingUp className="w-3.5 h-3.5 text-[var(--status-info)]" />
          </div>
        </Panel>

        <Panel className="p-4">
          <div className="text-[12px] text-[var(--text-secondary)]">Runtime Protection &amp; Risk</div>
          <div className="mt-1.5 flex items-baseline gap-2.5">
            <span className="text-[24px] font-semibold tracking-[-0.02em] tabular-nums text-[var(--text-primary)]">
              {formatInt(scoped.blocked)}
            </span>
            <span className="text-[12px] text-[var(--text-secondary)]">blocked</span>
          </div>
          <div className="mt-1.5 flex items-center justify-between text-[11.5px] text-[var(--text-secondary)]">
            <span>{scoped.uniqueAgents} active agents</span>
            <span
              className={clsx(
                "font-mono-tech",
                openIncidents.length > 0 ? "text-[var(--status-critical)]" : "text-[var(--status-healthy)]",
              )}
            >
              {openIncidents.length} open incident{openIncidents.length === 1 ? "" : "s"}
            </span>
          </div>
        </Panel>
      </div>

      {/* Main Asymmetric Workspace: Primary Expenditure Chart (2/3) + Signature Guardian Protection Panel (1/3) */}
      <div className="grid grid-cols-1 xl:grid-cols-3 gap-4">
        <Panel className="xl:col-span-2">
          <PanelHeader
            title="Expenditure, Budget Threshold & Burn Trajectory"
            subtitle="Cumulative actual spend vs. unmitigated potential cost and burn-rate projection. Click any request or zoom timeline."
            action={
              <div className="inline-flex rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] p-0.5">
                <button
                  type="button"
                  onClick={() => setChartView("trend")}
                  className={clsx(
                    "px-2.5 py-1 rounded-[4px] text-[11.5px] font-medium cursor-pointer",
                    chartView === "trend"
                      ? "bg-[var(--bg-elevated)] text-[var(--text-primary)]"
                      : "text-[var(--text-secondary)]",
                  )}
                >
                  Spend &amp; Forecast
                </button>
                <button
                  type="button"
                  onClick={() => setChartView("providers")}
                  className={clsx(
                    "px-2.5 py-1 rounded-[4px] text-[11.5px] font-medium cursor-pointer",
                    chartView === "providers"
                      ? "bg-[var(--bg-elevated)] text-[var(--text-primary)]"
                      : "text-[var(--text-secondary)]",
                  )}
                >
                  Provider Mix
                </button>
              </div>
            }
          />
          {filteredHistory.length === 0 ? (
            <EmptyState
              icon={<Activity className="w-6 h-6" />}
              title="No expenditure records in selected window"
              description="Adjust the time window or send AI requests through the proxy to plot live expenditure and budget headroom."
              action={
                <Button size="sm" variant="primary" onClick={() => onNavigate("firewall")}>
                  Open Cost Firewall
                </Button>
              }
            />
          ) : (
            <EChart
              option={mainChartOption}
              theme={theme}
              height={300}
              ariaLabel="Interactive expenditure and forecast chart"
              onPointClick={() => onNavigate("live-monitor")}
            />
          )}
        </Panel>

        {/* Signature Component: Guardian Protection Panel */}
        <Panel className="flex flex-col justify-between">
          <div>
            <div className="flex items-center justify-between gap-2 pb-3 border-b border-[var(--border-subtle)]">
              <div className="flex items-center gap-2">
                {globalKilled ? (
                  <ShieldAlert className="w-5 h-5 text-[var(--status-critical)]" />
                ) : (
                  <ShieldCheck className="w-5 h-5 text-[var(--status-healthy)]" />
                )}
                <div>
                  <h2 className="text-[14px] font-semibold">Guardian Protection</h2>
                  <p className="text-[11.5px] text-[var(--text-secondary)]">Runtime Symbiote Control Layer</p>
                </div>
              </div>
              <div className="flex items-center gap-1.5">
                <span
                  className={clsx(
                    "w-2 h-2 rounded-full",
                    globalKilled ? "bg-[var(--status-critical)]" : "bg-[var(--status-healthy)] protection-pulse",
                  )}
                />
                <StatusBadge status={globalKilled ? "KILLED" : "ARMED"} />
              </div>
            </div>

            <dl className="mt-3.5 space-y-2.5 text-[12.5px]">
              <div className="flex items-center justify-between">
                <dt className="text-[var(--text-secondary)]">Requests Inspected</dt>
                <dd className="font-mono-tech tabular-nums font-medium">{formatInt(scoped.total)}</dd>
              </div>
              <div className="flex items-center justify-between">
                <dt className="text-[var(--text-secondary)]">Requests Blocked / Halted</dt>
                <dd className="font-mono-tech tabular-nums font-medium text-[var(--status-critical)]">
                  {formatInt(scoped.blocked)}
                </dd>
              </div>
              <div className="flex items-center justify-between">
                <dt className="text-[var(--text-secondary)]">Policies &amp; Rules Enforced</dt>
                <dd className="font-mono-tech tabular-nums font-medium">
                  {Object.keys(data.policies_state.policies).length + data.learned_rules.length} active
                </dd>
              </div>
              <div className="flex items-center justify-between">
                <dt className="text-[var(--text-secondary)]">Active Kill Switches</dt>
                <dd className="font-mono-tech tabular-nums font-medium">{activeKillCount}</dd>
              </div>
              <div className="flex items-center justify-between">
                <dt className="text-[var(--text-secondary)]">Estimated Prevented Spend</dt>
                <dd className="font-mono-tech tabular-nums font-semibold text-[var(--status-healthy)]">
                  {formatUsd(scoped.saved)}
                </dd>
              </div>
              <div className="flex items-center justify-between">
                <dt className="text-[var(--text-secondary)]">Active Risk Level</dt>
                <dd>
                  <StatusBadge status={activeRiskLevel} />
                </dd>
              </div>
            </dl>

            <div className="mt-4 rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] p-3">
              <div className="text-[11px] font-medium text-[var(--text-muted)]">Most Recent Protection Event</div>
              {latestEvent ? (
                <button
                  type="button"
                  onClick={() => onSelectRequest(latestEvent)}
                  className="mt-1 w-full text-left cursor-pointer group"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono-tech text-[12px] text-[var(--text-primary)] group-hover:text-[var(--accent-primary)] truncate">
                      {latestEvent.agent_id} · {latestEvent.final_model}
                    </span>
                    <StatusBadge status={latestEvent.status} />
                  </div>
                  <div className="mt-1 text-[11.5px] text-[var(--text-secondary)] truncate">
                    {latestEvent.reason || "Evaluated cleanly"}
                  </div>
                </button>
              ) : (
                <div className="mt-1 text-[12px] text-[var(--text-secondary)]">No requests recorded yet.</div>
              )}
            </div>
          </div>

          <div className="mt-4 pt-3 border-t border-[var(--border-subtle)] flex items-center gap-2">
            {canEdit && (
              <Button
                variant={globalKilled ? "primary" : "danger"}
                size="sm"
                className="flex-1"
                onClick={onTriggerGlobalKill}
              >
                <Shield className="w-3.5 h-3.5" />
                {globalKilled ? "Resume Global Traffic" : "Emergency Halt"}
              </Button>
            )}
            <Button variant="secondary" size="sm" onClick={() => onNavigate("firewall")}>
              Firewall <ArrowRight className="w-3.5 h-3.5" />
            </Button>
          </div>
        </Panel>
      </div>

      {/* Secondary Row: Provider Expenditure + Agent Efficiency + Budget Consumption */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        {/* Provider Expenditure Distribution */}
        <Panel>
          <PanelHeader
            title="Provider Distribution"
            action={
              <button
                type="button"
                onClick={() => onNavigate("providers")}
                className="text-[12px] text-[var(--accent-primary)] hover:underline cursor-pointer"
              >
                Providers
              </button>
            }
          />
          {providerBreakdown.length === 0 ? (
            <p className="text-[12.5px] text-[var(--text-secondary)]">No provider traffic in this window.</p>
          ) : (
            <div className="space-y-3">
              {providerBreakdown.map((item) => {
                const pct = Math.max(4, (item.spend / maxProviderSpend) * 100);
                return (
                  <div key={item.provider}>
                    <div className="flex items-center justify-between text-[12.5px] mb-1">
                      <span className="font-medium text-[var(--text-primary)]">{item.provider}</span>
                      <span className="font-mono-tech tabular-nums text-[var(--text-secondary)]">
                        {formatUsd(item.spend)} · {formatInt(item.count)} req
                      </span>
                    </div>
                    <div className="h-2 rounded-full bg-[var(--bg-elevated)] overflow-hidden">
                      <div
                        className="h-full rounded-full bg-[var(--accent-primary)]"
                        style={{ width: `${pct}%` }}
                      />
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </Panel>

        {/* Agent Efficiency Rankings */}
        <Panel>
          <PanelHeader
            title="Agent Efficiency"
            subtitle="Cost per successful task & savings"
            action={
              <button
                type="button"
                onClick={() => onNavigate("agents")}
                className="text-[12px] text-[var(--accent-primary)] hover:underline cursor-pointer"
              >
                All agents
              </button>
            }
          />
          {data.outcomes.length === 0 ? (
            <p className="text-[12.5px] text-[var(--text-secondary)]">No agent outcome data recorded yet.</p>
          ) : (
            <div className="space-y-2">
              {data.outcomes.slice(0, 5).map((ag) => (
                <div
                  key={ag.agent_id}
                  className="flex items-center justify-between gap-2 rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] px-3 py-2 text-[12px]"
                >
                  <div className="flex items-center gap-2 min-w-0">
                    <Bot className="w-3.5 h-3.5 text-[var(--accent-primary)] shrink-0" />
                    <div className="min-w-0">
                      <div className="font-medium text-[var(--text-primary)] truncate">{ag.agent_id}</div>
                      <div className="text-[11px] text-[var(--text-muted)]">
                        {ag.successful_tasks}/{ag.total_requests} tasks · {Number(ag.success_rate_pct ?? 0).toFixed(0)}% success
                      </div>
                    </div>
                  </div>
                  <div className="text-right shrink-0">
                    <div className="font-mono-tech tabular-nums font-medium text-[var(--text-primary)]">
                      {ag.cost_per_successful_task_usd != null ? formatUsd(ag.cost_per_successful_task_usd) : formatUsd(ag.total_spend_usd)}
                    </div>
                    <div className="text-[10.5px] text-[var(--text-muted)]">
                      {ag.cost_per_successful_task_usd != null ? "per success" : "total spend"}
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}
        </Panel>

        {/* Budget Consumption */}
        <Panel>
          <PanelHeader
            title="Budget Consumption"
            action={
              <button
                type="button"
                onClick={() => onNavigate("budgets")}
                className="text-[12px] text-[var(--accent-primary)] hover:underline cursor-pointer"
              >
                Policies
              </button>
            }
          />
          <div className="space-y-3">
            {forecastList.map((f) => {
              const pct = Math.min(100, Math.max(0, Number(f.percent_used || 0)));
              const barColor =
                pct >= 90
                  ? "bg-[var(--status-critical)]"
                  : pct >= 70
                    ? "bg-[var(--status-warning)]"
                    : "bg-[var(--status-healthy)]";
              return (
                <div key={f.project}>
                  <div className="flex items-center justify-between text-[12.5px] mb-1">
                    <span className="font-medium text-[var(--text-primary)]">{f.project}</span>
                    <span className="font-mono-tech tabular-nums text-[var(--text-secondary)]">
                      {formatUsd(f.spent_usd)} / {formatUsd(f.budget_usd)}
                    </span>
                  </div>
                  <div className="h-2 rounded-full bg-[var(--bg-elevated)] overflow-hidden">
                    <div className={clsx("h-full rounded-full", barColor)} style={{ width: `${pct}%` }} />
                  </div>
                  <div className="mt-1 flex items-center justify-between text-[11px] text-[var(--text-muted)]">
                    <span>Exhaustion: {f.hours_until_exhausted}</span>
                    <StatusBadge status={f.risk_level} />
                  </div>
                </div>
              );
            })}
          </div>
        </Panel>
      </div>

      {/* Bottom Row: Live Activity Feed + Recent Incidents & Optimization Opportunities */}
      <div className="grid grid-cols-1 xl:grid-cols-3 gap-4">
        <Panel className="xl:col-span-2">
          <PanelHeader
            title="Live Request Activity"
            subtitle="Click any request to inspect token economics, Symbiote actions, and payloads without leaving Overview."
            action={
              <Button size="sm" variant="ghost" onClick={() => onNavigate("live-monitor")}>
                Full monitor <ArrowRight className="w-3.5 h-3.5" />
              </Button>
            }
          />
          {filteredHistory.length === 0 ? (
            <p className="text-[12.5px] text-[var(--text-secondary)]">No recent requests recorded.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left border-collapse text-[12.5px]">
                <thead>
                  <tr className="border-b border-[var(--border-subtle)] text-[11.5px] text-[var(--text-muted)]">
                    <th className="py-2 pr-3 font-medium">Agent</th>
                    <th className="py-2 px-3 font-medium">Provider / Model</th>
                    <th className="py-2 px-3 font-medium text-right">Tokens</th>
                    <th className="py-2 px-3 font-medium text-right">Cost</th>
                    <th className="py-2 px-3 font-medium text-right">Latency</th>
                    <th className="py-2 pl-3 font-medium text-right">Status</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredHistory.slice(0, 8).map((r) => (
                    <tr
                      key={r.id}
                      onClick={() => onSelectRequest(r)}
                      className="tr-hover border-b border-[var(--border-subtle)]/60 hover:bg-[var(--bg-elevated)] cursor-pointer"
                    >
                      <td className="py-2 pr-3 font-medium text-[var(--text-primary)]">{r.agent_id}</td>
                      <td className="py-2 px-3 font-mono-tech text-[11.5px] text-[var(--text-secondary)]">
                        {r.provider} · {r.final_model}
                      </td>
                      <td className="py-2 px-3 font-mono-tech tabular-nums text-right text-[var(--text-secondary)]">
                        {formatInt(r.tokens)}
                      </td>
                      <td className="py-2 px-3 font-mono-tech tabular-nums text-right text-[var(--text-primary)]">
                        {formatUsd(r.final_cost_usd)}
                      </td>
                      <td className="py-2 px-3 font-mono-tech tabular-nums text-right text-[var(--text-secondary)]">
                        {formatLatency(r.latency_ms)}
                      </td>
                      <td className="py-2 pl-3 text-right">
                        <StatusBadge status={r.status} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Panel>

        <div className="space-y-4">
          <Panel>
            <PanelHeader
              title="Recent Incidents"
              action={
                <button
                  type="button"
                  onClick={() => onNavigate("incidents")}
                  className="text-[12px] text-[var(--accent-primary)] hover:underline cursor-pointer"
                >
                  Command Center
                </button>
              }
            />
            {data.incidents.length === 0 ? (
              <p className="text-[12.5px] text-[var(--text-secondary)]">No active incidents reported.</p>
            ) : (
              <div className="space-y-2">
                {data.incidents.slice(0, 3).map((inc) => (
                  <button
                    key={inc.id}
                    type="button"
                    onClick={() => onNavigate("incidents")}
                    className="tr-hover w-full text-left rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] hover:bg-[var(--bg-elevated)] p-2.5 cursor-pointer"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="flex items-center gap-1.5 text-[12px] font-medium text-[var(--text-primary)]">
                        <AlertTriangle className="w-3.5 h-3.5 text-[var(--status-warning)]" />
                        {inc.incident_type}
                      </span>
                      <StatusBadge status={inc.status} />
                    </div>
                    <div className="mt-1 text-[11.5px] text-[var(--text-secondary)] truncate">
                      {inc.agent_id} · {formatRelativeTime(inc.created_at)}
                    </div>
                  </button>
                ))}
              </div>
            )}
          </Panel>

          <Panel>
            <PanelHeader title="Optimization Opportunities" />
            <div className="space-y-2 text-[12.5px]">
              <div className="flex items-start gap-2 rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] p-2.5">
                <Sparkles className="w-4 h-4 text-[var(--accent-primary)] shrink-0 mt-0.5" />
                <div>
                  <div className="font-medium text-[var(--text-primary)]">Hindsight Learned Rules</div>
                  <div className="text-[11.5px] text-[var(--text-secondary)]">
                    {data.learned_rules.length} active constraint(s) trimming history and routing routine prompts to low-cost tiers.
                  </div>
                </div>
              </div>
              <div className="flex items-start gap-2 rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] p-2.5">
                <TrendingUp className="w-4 h-4 text-[var(--status-healthy)] shrink-0 mt-0.5" />
                <div>
                  <div className="font-medium text-[var(--text-primary)]">Verified Savings Realized</div>
                  <div className="text-[11.5px] text-[var(--text-secondary)]">
                    {formatUsd(scoped.saved)} avoided via model downgrades, context trimming, and firewall halts.
                  </div>
                </div>
              </div>
            </div>
          </Panel>
        </div>
      </div>
    </div>
  );
};
