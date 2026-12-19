import React, { useMemo, useState } from "react";
import type { EChartsOption } from "echarts";
import type { DashboardBundle, RequestRecord, ThemeMode } from "../types/guardian";
import { formatInt, formatUsd } from "../lib/format";
import { Panel, PanelHeader } from "../components/ui/Primitives";
import { EChart } from "../components/ui/EChart";

interface CostIntelligencePageProps {
  data: DashboardBundle;
  filteredHistory: RequestRecord[];
  theme: ThemeMode;
  onSelectRequest: (req: RequestRecord) => void;
}

export const CostIntelligencePage: React.FC<CostIntelligencePageProps> = ({
  data,
  filteredHistory,
  theme,
  onSelectRequest,
}) => {
  const [dimension, setDimension] = useState<"provider" | "model" | "agent" | "project" | "workflow" | "user" | "org">(
    "agent",
  );

  const borderCol = theme === "dark" ? "#252B36" : "#E2E8F0";
  const textCol = theme === "dark" ? "#94A3B8" : "#475569";

  // Financial Waterfall Chart: Unmitigated Potential -> Trimming -> Model Routing -> Firewall Halts -> Actual Spend
  const waterfallOption = useMemo<EChartsOption>(() => {
    let potential = 0;
    let trimSav = 0;
    let routeSav = 0;
    let firewallSav = 0;
    let netSpend = 0;
    for (const r of filteredHistory) {
      const orig = Number(r.original_cost_usd || 0);
      const fin = Number(r.final_cost_usd || 0);
      const sav = Math.max(0, orig - fin);
      potential += orig;
      netSpend += fin;
      if (r.status === "BLOCKED" || r.status === "KILLED") {
        firewallSav += sav;
      } else if ((r.tokens_saved || 0) > 0 && r.original_model === r.final_model) {
        trimSav += sav;
      } else if (r.original_model !== r.final_model) {
        const trimRatio = r.input_tokens + r.tokens_saved > 0 ? r.tokens_saved / (r.input_tokens + r.tokens_saved) : 0;
        const tShare = sav * Math.min(0.5, trimRatio);
        trimSav += tShare;
        routeSav += sav - tShare;
      } else {
        routeSav += sav;
      }
    }

    const r = (n: number) => Number(n.toFixed(4));
    const afterTrim = Math.max(0, potential - trimSav);
    const afterRoute = Math.max(0, afterTrim - routeSav);

    return {
      tooltip: { trigger: "axis", axisPointer: { type: "shadow" } },
      grid: { left: 56, right: 20, top: 24, bottom: 40 },
      xAxis: {
        type: "category",
        data: ["Potential Spend", "Context Trim", "Model Routing", "Firewall Halts", "Net Actual Spend"],
        axisLine: { lineStyle: { color: borderCol } },
        axisLabel: { color: textCol, fontSize: 11 },
      },
      yAxis: {
        type: "value",
        splitLine: { lineStyle: { color: borderCol, type: "dashed" } },
        axisLabel: { color: textCol, formatter: (v: number) => `$${v.toFixed(2)}` },
      },
      series: [
        {
          name: "Base",
          type: "bar",
          stack: "Total",
          silent: true,
          itemStyle: { borderColor: "transparent", color: "transparent" },
          data: [0, r(afterTrim), r(afterRoute), r(netSpend), 0],
        },
        {
          name: "Impact",
          type: "bar",
          stack: "Total",
          data: [
            { value: r(potential), itemStyle: { color: "#818CF8" } },
            { value: r(trimSav), itemStyle: { color: "#34D399" } },
            { value: r(routeSav), itemStyle: { color: "#38BDF8" } },
            { value: r(firewallSav), itemStyle: { color: "#FBBF24" } },
            { value: r(netSpend), itemStyle: { color: "#6366F1" } },
          ],
          label: {
            show: true,
            position: "top",
            color: textCol,
            fontSize: 11,
            formatter: (p: { value?: unknown }) => `$${Number(p.value || 0).toFixed(3)}`,
          },
        },
      ],
    };
  }, [borderCol, filteredHistory, textCol]);

  // Activity Heatmap: Hour of Day (UTC/local) vs Agent spend
  const heatmapOption = useMemo<EChartsOption>(() => {
    const topAgents = Array.from(new Set(filteredHistory.map((r) => r.agent_id))).slice(0, 5);
    const hours = Array.from({ length: 24 }, (_, h) => `${String(h).padStart(2, "0")}:00`);
    const matrix = new Map<string, number>();
    let maxVal = 0.001;
    for (const r of filteredHistory) {
      const aIdx = topAgents.indexOf(r.agent_id);
      if (aIdx === -1) continue;
      const d = new Date(r.created_at);
      const hr = Number.isNaN(d.getTime()) ? 0 : d.getHours();
      const key = `${hr}:${aIdx}`;
      const next = (matrix.get(key) ?? 0) + Number(r.final_cost_usd || 0);
      matrix.set(key, next);
      if (next > maxVal) maxVal = next;
    }
    const points: Array<[number, number, number]> = [];
    for (let h = 0; h < 24; h++) {
      for (let a = 0; a < topAgents.length; a++) {
        points.push([h, a, Number((matrix.get(`${h}:${a}`) ?? 0).toFixed(5))]);
      }
    }
    return {
      tooltip: {
        position: "top",
        formatter: (params: unknown) => {
          const p = params as { value: [number, number, number] };
          return `${topAgents[p.value[1]] ?? "agent"} @ ${hours[p.value[0]]}<br/>Spend: $${p.value[2].toFixed(4)}`;
        },
      },
      grid: { left: 100, right: 20, top: 16, bottom: 32 },
      xAxis: { type: "category", data: hours, axisLabel: { color: textCol, fontSize: 10 } },
      yAxis: { type: "category", data: topAgents, axisLabel: { color: textCol, fontSize: 11 } },
      visualMap: {
        min: 0,
        max: Number(maxVal.toFixed(4)),
        show: false,
        inRange: {
          color: theme === "dark" ? ["#10131A", "#312E81", "#818CF8", "#FBBF24"] : ["#F1F5F9", "#C7D2FE", "#6366F1", "#D97706"],
        },
      },
      series: [{ type: "heatmap", data: points }],
    };
  }, [filteredHistory, textCol, theme]);

  // Stacked Area by Model Tier / Provider
  const stackedAreaOption = useMemo<EChartsOption>(() => {
    const ordered = [...filteredHistory].reverse().slice(-80);
    const providers = Array.from(new Set(ordered.map((r) => r.provider)));
    const palette = ["#818CF8", "#34D399", "#38BDF8", "#FBBF24"];
    return {
      tooltip: { trigger: "axis" },
      legend: { top: 0, right: 0, textStyle: { color: textCol, fontSize: 11 } },
      grid: { left: 52, right: 16, top: 32, bottom: 28 },
      xAxis: {
        type: "category",
        data: ordered.map((_, idx) => `#${idx + 1}`),
        axisLine: { lineStyle: { color: borderCol } },
      },
      yAxis: {
        type: "value",
        splitLine: { lineStyle: { color: borderCol, type: "dashed" } },
        axisLabel: { formatter: (v: number) => `$${v.toFixed(3)}` },
      },
      series: providers.map((p, idx) => ({
        name: p,
        type: "line",
        stack: "cost",
        areaStyle: { opacity: 0.32 },
        symbol: "none",
        lineStyle: { width: 1.5, color: palette[idx % palette.length] },
        itemStyle: { color: palette[idx % palette.length] },
        data: ordered.map((r) => (r.provider === p ? Number(r.final_cost_usd.toFixed(6)) : 0)),
      })),
    };
  }, [borderCol, filteredHistory, textCol]);

  // Dimensional drill-down table
  const dimensionRows = useMemo(() => {
    if (dimension === "workflow") {
      return data.analytics_breakdown.by_workflow.map((w) => ({
        key: w.workflow_id,
        sub: `${w.service_name} · ${w.org_id}`,
        count: w.steps,
        spend: w.total_spend_usd,
        saved: w.total_saved_usd,
        extra: `${w.successful_tasks} ok`,
      }));
    }
    if (dimension === "user") {
      return data.analytics_breakdown.by_user.map((u) => ({
        key: u.user,
        sub: u.org_id,
        count: u.requests,
        spend: u.total_spend_usd,
        saved: u.total_saved_usd,
        extra: "user attribution",
      }));
    }
    if (dimension === "org") {
      return data.analytics_breakdown.by_org.map((o) => ({
        key: o.org_id,
        sub: "tenant",
        count: o.requests,
        spend: o.total_spend_usd,
        saved: o.total_saved_usd,
        extra: "organization",
      }));
    }

    const map = new Map<string, { spend: number; saved: number; count: number; tokens: number }>();
    for (const r of filteredHistory) {
      const k =
        dimension === "provider"
          ? r.provider
          : dimension === "model"
            ? r.final_model
            : dimension === "project"
              ? r.project
              : r.agent_id;
      const cur = map.get(k) ?? { spend: 0, saved: 0, count: 0, tokens: 0 };
      cur.spend += Number(r.final_cost_usd || 0);
      cur.saved += Number(r.saved_usd || 0);
      cur.tokens += Number(r.tokens || 0);
      cur.count += 1;
      map.set(k, cur);
    }
    return Array.from(map.entries())
      .map(([key, v]) => ({
        key,
        sub: `${formatInt(v.tokens)} tokens`,
        count: v.count,
        spend: v.spend,
        saved: v.saved,
        extra: v.tokens > 0 ? `$${((v.spend / v.tokens) * 1_000_000).toFixed(2)}/1M` : "—",
      }))
      .sort((a, b) => b.spend - a.spend);
  }, [data.analytics_breakdown, dimension, filteredHistory]);

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
        <Panel>
          <PanelHeader
            title="Financial Savings Waterfall"
            subtitle="Reconciles unmitigated potential expenditure against trimming, model routing, and firewall preventions."
          />
          <EChart option={waterfallOption} theme={theme} height={270} ariaLabel="Financial savings waterfall chart" />
        </Panel>

        <Panel>
          <PanelHeader
            title="Provider Stacked Expenditure Stream"
            subtitle="Per-request expenditure composition across LLM providers."
          />
          <EChart option={stackedAreaOption} theme={theme} height={270} ariaLabel="Stacked area expenditure chart" />
        </Panel>
      </div>

      <Panel>
        <PanelHeader
          title="Hourly Cost Concentration Heatmap"
          subtitle="Identifies high-spend execution hours across top AI agents."
        />
        <EChart option={heatmapOption} theme={theme} height={220} ariaLabel="Hourly cost heatmap" />
      </Panel>

      <Panel>
        <PanelHeader
          title="Multi-Dimensional Cost Breakdown & Request Drill-Down"
          subtitle="Slice spend, savings, and token efficiency across every FinOps dimension. Click any row to inspect a matching request."
          action={
            <select
              aria-label="Choose FinOps breakdown dimension"
              value={dimension}
              onChange={(e) => setDimension(e.target.value as typeof dimension)}
              className="h-8 px-2.5 rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] text-[12px] text-[var(--text-primary)]"
            >
              <option value="agent">By AI Agent</option>
              <option value="provider">By Provider</option>
              <option value="model">By Model</option>
              <option value="project">By Project</option>
              <option value="workflow">By Workflow (Trace)</option>
              <option value="user">By User / Owner</option>
              <option value="org">By Organization</option>
            </select>
          }
        />
        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse text-[12.5px]">
            <thead>
              <tr className="border-b border-[var(--border-subtle)] text-[11.5px] text-[var(--text-muted)]">
                <th className="py-2 pr-3 font-medium">Dimension Entity</th>
                <th className="py-2 px-3 font-medium text-right">Requests / Steps</th>
                <th className="py-2 px-3 font-medium text-right">Actual Spend</th>
                <th className="py-2 px-3 font-medium text-right">Saved</th>
                <th className="py-2 pl-3 font-medium text-right">Efficiency / Rate</th>
              </tr>
            </thead>
            <tbody>
              {dimensionRows.map((row) => (
                <tr
                  key={row.key}
                  onClick={() => {
                    const match = filteredHistory.find(
                      (r) =>
                        r.agent_id === row.key ||
                        r.provider === row.key ||
                        r.final_model === row.key ||
                        r.project === row.key ||
                        r.trace_id === row.key ||
                        r.user === row.key ||
                        r.org_id === row.key,
                    );
                    if (match) onSelectRequest(match);
                  }}
                  className="tr-hover border-b border-[var(--border-subtle)]/60 hover:bg-[var(--bg-elevated)] cursor-pointer"
                >
                  <td className="py-2.5 pr-3">
                    <div className="font-medium text-[var(--text-primary)] font-mono-tech">{row.key}</div>
                    <div className="text-[11px] text-[var(--text-muted)]">{row.sub}</div>
                  </td>
                  <td className="py-2.5 px-3 text-right font-mono-tech tabular-nums">{formatInt(row.count)}</td>
                  <td className="py-2.5 px-3 text-right font-mono-tech tabular-nums font-medium">
                    {formatUsd(row.spend)}
                  </td>
                  <td className="py-2.5 px-3 text-right font-mono-tech tabular-nums text-[var(--status-healthy)]">
                    {formatUsd(row.saved)}
                  </td>
                  <td className="py-2.5 pl-3 text-right font-mono-tech text-[var(--text-secondary)]">{row.extra}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>
    </div>
  );
};
