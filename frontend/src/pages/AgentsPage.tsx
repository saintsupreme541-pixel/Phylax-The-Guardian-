import React, { useMemo } from "react";
import { Bot, ShieldAlert, ShieldCheck } from "lucide-react";
import type { DashboardBundle, RequestRecord } from "../types/guardian";
import { formatInt, formatUsd } from "../lib/format";
import { Button, EmptyState, Panel, PanelHeader, StatusBadge } from "../components/ui/Primitives";

interface AgentsPageProps {
  data: DashboardBundle;
  filteredHistory: RequestRecord[];
  canEdit: boolean;
  onSetPolicy: (agentId: string, mode: string) => void;
  onToggleAgentKill: (agentId: string, active: boolean) => void;
}

export const AgentsPage: React.FC<AgentsPageProps> = ({
  data,
  filteredHistory,
  canEdit,
  onSetPolicy,
  onToggleAgentKill,
}) => {
  const agents = useMemo(() => {
    const knownIds = new Set<string>([
      ...data.outcomes.map((o) => o.agent_id),
      ...filteredHistory.map((r) => r.agent_id),
      ...Object.keys(data.policies_state.policies),
      "refund-agent",
      "support-bot",
      "marketing-ai",
    ]);

    return Array.from(knownIds)
      .filter(Boolean)
      .map((agentId) => {
        const outcome = data.outcomes.find((o) => o.agent_id === agentId);
        const reqs = filteredHistory.filter((r) => r.agent_id === agentId);
        const spend = reqs.reduce((a, r) => a + Number(r.final_cost_usd || 0), 0);
        const saved = reqs.reduce((a, r) => a + Number(r.saved_usd || 0), 0);
        const blocked = reqs.filter((r) => r.status === "BLOCKED" || r.status === "KILLED").length;
        const policy = data.policies_state.policies[agentId] ?? "NORMAL";
        const ks = data.kill_switches_state.switches.find(
          (s) => s.scope_type === "agent" && s.scope_value.toLowerCase() === agentId.toLowerCase(),
        );
        const rules = data.learned_rules.filter((lr) => lr.agent_id === agentId);
        return {
          agentId,
          project: reqs[0]?.project ?? "Support-Bot",
          requests: reqs.length,
          spend,
          saved,
          blocked,
          policy,
          killed: Boolean(ks?.active),
          rulesCount: rules.length,
          efficiency: outcome?.success_rate_pct ?? 0,
          costPerSuccess: outcome?.cost_per_successful_task_usd ?? null,
          successfulTasks: outcome?.successful_tasks ?? 0,
          failedTasks: outcome?.failed_tasks ?? 0,
        };
      })
      .sort((a, b) => b.spend - a.spend || a.agentId.localeCompare(b.agentId));
  }, [data, filteredHistory]);

  return (
    <div className="space-y-4">
      <Panel>
        <PanelHeader
          title="AI Agent Registry & Outcome Governance"
          subtitle="Monitor per-agent expenditure, cost per successful task, learned Hindsight guardrails, and runtime policy enforcement."
        />

        {agents.length === 0 ? (
          <EmptyState
            icon={<Bot className="w-6 h-6" />}
            title="No AI agents registered yet"
            description="Agents appear automatically as soon as traffic arrives with the x-guardian-agent-id header."
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse text-[12.5px]">
              <thead>
                <tr className="border-b border-[var(--border-subtle)] text-[11.5px] text-[var(--text-muted)]">
                  <th className="py-2.5 pr-3 font-medium">Agent</th>
                  <th className="py-2.5 px-3 font-medium">Runtime State</th>
                  <th className="py-2.5 px-3 font-medium text-right">Requests</th>
                  <th className="py-2.5 px-3 font-medium text-right">Spend</th>
                  <th className="py-2.5 px-3 font-medium text-right">Saved</th>
                  <th className="py-2.5 px-3 font-medium text-right">Cost / Success</th>
                  <th className="py-2.5 px-3 font-medium">Enforcement Policy</th>
                  <th className="py-2.5 pl-3 font-medium text-right">Kill Switch</th>
                </tr>
              </thead>
              <tbody>
                {agents.map((ag) => (
                  <tr key={ag.agentId} className="border-b border-[var(--border-subtle)]/60">
                    <td className="py-3 pr-3">
                      <div className="flex items-center gap-2">
                        <Bot className="w-4 h-4 text-[var(--accent-primary)] shrink-0" />
                        <div>
                          <div className="font-medium text-[var(--text-primary)]">{ag.agentId}</div>
                          <div className="text-[11px] text-[var(--text-muted)]">
                            {ag.project} · {ag.rulesCount} learned rule{ag.rulesCount === 1 ? "" : "s"}
                          </div>
                        </div>
                      </div>
                    </td>
                    <td className="py-3 px-3">
                      <StatusBadge status={ag.killed ? "KILLED" : ag.policy === "BLOCK" ? "BLOCKED" : "ARMED"} />
                    </td>
                    <td className="py-3 px-3 text-right font-mono-tech tabular-nums">
                      {formatInt(ag.requests)}
                      {ag.blocked > 0 && (
                        <span className="block text-[10.5px] text-[var(--status-critical)]">
                          {ag.blocked} halted
                        </span>
                      )}
                    </td>
                    <td className="py-3 px-3 text-right font-mono-tech tabular-nums font-medium">
                      {formatUsd(ag.spend)}
                    </td>
                    <td className="py-3 px-3 text-right font-mono-tech tabular-nums text-[var(--status-healthy)]">
                      {formatUsd(ag.saved)}
                    </td>
                    <td className="py-3 px-3 text-right font-mono-tech tabular-nums">
                      {ag.costPerSuccess != null ? formatUsd(ag.costPerSuccess) : "—"}
                      <span className="block text-[10.5px] text-[var(--text-muted)]">
                        {ag.successfulTasks} ok / {ag.failedTasks} fail
                      </span>
                    </td>
                    <td className="py-3 px-3">
                      <select
                        aria-label={`Enforcement policy for ${ag.agentId}`}
                        disabled={!canEdit}
                        value={ag.policy}
                        onChange={(e) => onSetPolicy(ag.agentId, e.target.value)}
                        className="h-7 px-2 rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] text-[12px] font-mono-tech disabled:opacity-50"
                      >
                        <option value="NORMAL">NORMAL</option>
                        <option value="DOWNGRADE">DOWNGRADE</option>
                        <option value="BLOCK">BLOCK</option>
                      </select>
                    </td>
                    <td className="py-3 pl-3 text-right">
                      <Button
                        size="sm"
                        variant={ag.killed ? "primary" : "danger"}
                        disabled={!canEdit}
                        onClick={() => onToggleAgentKill(ag.agentId, !ag.killed)}
                      >
                        {ag.killed ? (
                          <>
                            <ShieldCheck className="w-3.5 h-3.5" /> Resume
                          </>
                        ) : (
                          <>
                            <ShieldAlert className="w-3.5 h-3.5" /> Kill Agent
                          </>
                        )}
                      </Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
    </div>
  );
};
