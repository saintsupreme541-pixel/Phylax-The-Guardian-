import React, { useMemo, useState } from "react";
import clsx from "clsx";
import { ArrowRight, Cpu, Layers, Play, Shield, ShieldAlert, ShieldCheck, Zap } from "lucide-react";
import type { DashboardBundle, RequestRecord } from "../types/guardian";
import { formatInt } from "../lib/format";
import { Button, Panel, PanelHeader, StatusBadge } from "../components/ui/Primitives";

interface FirewallPageProps {
  data: DashboardBundle;
  filteredHistory: RequestRecord[];
  canEdit: boolean;
  onTriggerGlobalKill: () => void;
  onToggleSwitch: (scopeType: "agent" | "model", scopeValue: string, active: boolean) => void;
  onRunSimulation: (scenario: string) => Promise<void>;
}

const SURGICAL_AGENTS = ["refund-agent", "support-bot", "marketing-ai"];

export const FirewallPage: React.FC<FirewallPageProps> = ({
  data,
  filteredHistory,
  canEdit,
  onTriggerGlobalKill,
  onToggleSwitch,
  onRunSimulation,
}) => {
  const [modelTarget, setModelTarget] = useState("gpt-6.3-astra");
  const [simBusy, setSimBusy] = useState<string | null>(null);

  const stageCounts = useMemo(() => {
    const allowed = filteredHistory.filter((r) => r.status === "ALLOWED").length;
    const rerouted = filteredHistory.filter((r) => r.status === "DOWNGRADED").length;
    const flagged = filteredHistory.filter((r) => r.status === "FLAGGED").length;
    const blocked = filteredHistory.filter((r) => r.status === "BLOCKED").length;
    const killed = filteredHistory.filter((r) => r.status === "KILLED").length;
    const loops = filteredHistory.filter((r) => r.incident_type?.includes("loop")).length;
    const budgetViolations = filteredHistory.filter((r) => r.incident_type === "budget_exceeded").length;
    return {
      total: filteredHistory.length,
      allowed,
      rerouted,
      flagged,
      blocked,
      killed,
      loops,
      budgetViolations,
    };
  }, [filteredHistory]);

  const globalActive = data.kill_switches_state.global_active;
  const switchMap = new Map(
    data.kill_switches_state.switches.map((s) => [`${s.scope_type}:${s.scope_value.toLowerCase()}`, s.active]),
  );

  const triggerSim = async (scenario: string) => {
    setSimBusy(scenario);
    try {
      await onRunSimulation(scenario);
    } finally {
      setSimBusy(null);
    }
  };

  const pipelineStages = [
    { label: "Application", metric: `${formatInt(stageCounts.total)} incoming`, icon: Layers, tone: "info" },
    { label: "Guardian Gateway", metric: globalActive ? "GLOBAL HALT (503)" : "Kill-check < 10ms", icon: Shield, tone: globalActive ? "critical" : "healthy" },
    { label: "Policy Evaluation", metric: `${stageCounts.blocked} blocked · ${stageCounts.loops} loops`, icon: ShieldAlert, tone: stageCounts.blocked > 0 ? "warning" : "healthy" },
    { label: "Model Router & Provider", metric: `${stageCounts.rerouted} rerouted · ${stageCounts.flagged} flagged`, icon: Cpu, tone: "info" },
    { label: "Response & Ledger", metric: `${stageCounts.allowed} allowed cleanly`, icon: ShieldCheck, tone: "healthy" },
  ];

  return (
    <div className="space-y-4">
      {/* Mode Clarity Banner */}
      <Panel className="p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <h2 className="text-[14px] font-semibold">Cost Firewall Execution Pipeline</h2>
              <StatusBadge status={globalActive ? "KILLED" : "ARMED"} />
              <StatusBadge status={data.health.mock_upstream ? "SIMULATION" : "LIVE"} />
            </div>
            <p className="mt-0.5 text-[12px] text-[var(--text-secondary)]">
              Enforcement Mode actively blocks (429/503) or downgrades over-budget/looping requests.{" "}
              {data.health.mock_upstream
                ? "Sandbox Simulation upstream is currently active (MOCK_UPSTREAM=true)."
                : "Live upstream provider forwarding is enabled."}
            </p>
          </div>
          {canEdit && (
            <Button variant={globalActive ? "primary" : "danger"} onClick={onTriggerGlobalKill}>
              <ShieldAlert className="w-4 h-4" />
              {globalActive ? "Resume Global Traffic" : "Activate Global Kill Switch"}
            </Button>
          )}
        </div>

        {/* Visual Pipeline */}
        <div className="mt-4 grid grid-cols-1 md:grid-cols-5 gap-2.5 items-stretch">
          {pipelineStages.map((st, idx) => {
            const Icon = st.icon;
            return (
              <div
                key={st.label}
                className="relative rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] p-3 flex flex-col justify-between"
              >
                <div className="flex items-center justify-between">
                  <span className="text-[11.5px] font-medium text-[var(--text-secondary)]">{st.label}</span>
                  <Icon className="w-4 h-4 text-[var(--accent-primary)]" />
                </div>
                <div className="mt-2 font-mono-tech text-[12px] font-semibold text-[var(--text-primary)]">
                  {st.metric}
                </div>
                {idx < pipelineStages.length - 1 && (
                  <ArrowRight className="hidden md:block w-3.5 h-3.5 text-[var(--text-muted)] absolute -right-3 top-1/2 -translate-y-1/2 z-10 bg-[var(--bg-secondary)] rounded-full" />
                )}
              </div>
            );
          })}
        </div>

        {/* Decision Breakdown Counters */}
        <div className="mt-3 grid grid-cols-2 sm:grid-cols-6 gap-2 text-[12px]">
          <div className="rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] px-3 py-2">
            <div className="text-[var(--text-muted)]">Allowed</div>
            <div className="font-mono-tech tabular-nums font-semibold text-[var(--status-healthy)]">
              {formatInt(stageCounts.allowed)}
            </div>
          </div>
          <div className="rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] px-3 py-2">
            <div className="text-[var(--text-muted)]">Rerouted</div>
            <div className="font-mono-tech tabular-nums font-semibold text-[var(--status-warning)]">
              {formatInt(stageCounts.rerouted)}
            </div>
          </div>
          <div className="rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] px-3 py-2">
            <div className="text-[var(--text-muted)]">Monitored (Flag)</div>
            <div className="font-mono-tech tabular-nums font-semibold text-[var(--status-info)]">
              {formatInt(stageCounts.flagged)}
            </div>
          </div>
          <div className="rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] px-3 py-2">
            <div className="text-[var(--text-muted)]">Budget Violations</div>
            <div className="font-mono-tech tabular-nums font-semibold text-[var(--status-critical)]">
              {formatInt(stageCounts.budgetViolations)}
            </div>
          </div>
          <div className="rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] px-3 py-2">
            <div className="text-[var(--text-muted)]">Execution Loops</div>
            <div className="font-mono-tech tabular-nums font-semibold text-[var(--status-critical)]">
              {formatInt(stageCounts.loops)}
            </div>
          </div>
          <div className="rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] px-3 py-2">
            <div className="text-[var(--text-muted)]">Kill Halted (503)</div>
            <div className="font-mono-tech tabular-nums font-semibold text-[var(--status-critical)]">
              {formatInt(stageCounts.killed)}
            </div>
          </div>
        </div>
      </Panel>

      {/* Surgical Kill Switches & Model Restrictions */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <Panel>
          <PanelHeader
            title="Surgical Agent & Model Kill Switches"
            subtitle="Sub-10ms persistent SQLite enforcement. Halted scopes return HTTP 503 before touching any LLM provider."
          />
          <div className="space-y-2.5">
            {SURGICAL_AGENTS.map((agent) => {
              const active = Boolean(switchMap.get(`agent:${agent}`));
              return (
                <div
                  key={agent}
                  className="flex items-center justify-between gap-3 rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] px-3 py-2.5"
                >
                  <div>
                    <div className="font-mono-tech text-[12.5px] font-medium text-[var(--text-primary)]">{agent}</div>
                    <div className="text-[11px] text-[var(--text-muted)]">
                      {active ? "Traffic blocked immediately (HTTP 503)" : "Armed · monitoring live traffic"}
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <StatusBadge status={active ? "KILLED" : "ARMED"} />
                    <Button
                      size="sm"
                      variant={active ? "primary" : "danger"}
                      disabled={!canEdit}
                      onClick={() => onToggleSwitch("agent", agent, !active)}
                    >
                      {active ? "Resume" : "Kill"}
                    </Button>
                  </div>
                </div>
              );
            })}

            <div className="pt-2 border-t border-[var(--border-subtle)] flex flex-wrap items-center gap-2">
              <select
                aria-label="Select model to restrict"
                value={modelTarget}
                onChange={(e) => setModelTarget(e.target.value)}
                className="flex-1 h-8 px-2.5 rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] font-mono-tech text-[12px]"
              >
                {Object.keys(data.pricing).map((m) => (
                  <option key={m} value={m}>
                    {m}
                  </option>
                ))}
              </select>
              {(() => {
                const modelKilled = Boolean(switchMap.get(`model:${modelTarget.toLowerCase()}`));
                return (
                  <Button
                    size="sm"
                    variant={modelKilled ? "primary" : "danger"}
                    disabled={!canEdit}
                    onClick={() => onToggleSwitch("model", modelTarget, !modelKilled)}
                  >
                    {modelKilled ? `Unblock ${modelTarget}` : `Block ${modelTarget}`}
                  </Button>
                );
              })()}
            </div>
          </div>
        </Panel>

        {/* Simulation Suite */}
        <Panel>
          <PanelHeader
            title="Firewall Verification & Failure Simulator"
            subtitle="Replay realistic agent workloads against active policies, budgets, and Hindsight steering."
          />
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
            {[
              { id: "normal", title: "Normal Traffic (5 req)", desc: "Routine multi-agent completions" },
              { id: "runaway_loop", title: "Runaway Agent Loop", desc: "Triggers semantic & trace cap halt" },
              { id: "bad_deploy", title: "Bad Code Deploy v2.4", desc: "Simulates prompt bloat spike" },
              { id: "learning_curve", title: "2-Step Learning Curve", desc: "Trigger + verify Hindsight steering" },
              { id: "budget_burst", title: "Budget Exhaustion Burst", desc: "Forces Marketing-AI soft/hard limit" },
              { id: "policy_test", title: "Refund-Agent Policy Check", desc: "Validates current agent mode" },
            ].map((sim) => (
              <button
                key={sim.id}
                type="button"
                disabled={!canEdit || simBusy !== null}
                onClick={() => triggerSim(sim.id)}
                className={clsx(
                  "tr-hover text-left rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] hover:bg-[var(--bg-elevated)] hover:border-[var(--border-strong)] p-3 cursor-pointer disabled:opacity-50",
                )}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[12.5px] font-medium text-[var(--text-primary)]">{sim.title}</span>
                  {simBusy === sim.id ? (
                    <Zap className="w-3.5 h-3.5 text-[var(--accent-primary)] animate-pulse" />
                  ) : (
                    <Play className="w-3.5 h-3.5 text-[var(--status-healthy)]" />
                  )}
                </div>
                <div className="mt-1 text-[11px] text-[var(--text-muted)]">{sim.desc}</div>
              </button>
            ))}
          </div>
          <div className="mt-3 text-[11.5px] text-[var(--text-secondary)]">
            Active max loop steps limit:{" "}
            <span className="font-mono-tech font-semibold text-[var(--text-primary)]">
              {data.policies_state.max_steps} steps/trace
            </span>
          </div>
        </Panel>
      </div>
    </div>
  );
};
