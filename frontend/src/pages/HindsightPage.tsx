import React from "react";
import { AlertCircle, BookOpenCheck, Brain, Eye, Sparkles } from "lucide-react";
import type { DashboardBundle } from "../types/guardian";
import { formatRelativeTime, formatUsd } from "../lib/format";
import { EmptyState, Panel, PanelHeader, StatusBadge } from "../components/ui/Primitives";

export const HindsightPage: React.FC<{ data: DashboardBundle }> = ({ data }) => {
  const totalSavedByRules = data.memories.reduce((acc, m) => acc + Number(m.cost_saved || 0), 0);

  return (
    <div className="space-y-4">
      {/* Evidence Taxonomy Banner */}
      <Panel className="p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-[14px] font-semibold">Hindsight Memory Intelligence</h2>
            <p className="mt-0.5 text-[12px] text-[var(--text-secondary)]">
              Evidence-first workspace separating observed telemetry facts, retrieved historical memories, active runtime rules, and inferred AI recommendations.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <StatusBadge status={data.health.memory.connected ? "CONNECTED" : "WARNING"} size="md" />
            <span className="text-[12px] text-[var(--text-secondary)]">{data.health.memory.label}</span>
          </div>
        </div>

        <div className="mt-3 grid grid-cols-2 md:grid-cols-4 gap-2.5 text-[12px]">
          <div className="rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] p-3">
            <div className="flex items-center gap-1.5 text-[var(--status-info)] font-medium">
              <Eye className="w-3.5 h-3.5" /> Observed Facts
            </div>
            <div className="mt-1 font-mono-tech text-[16px] font-semibold">{data.incidents.length}</div>
            <div className="text-[11px] text-[var(--text-muted)]">Persisted incident detections</div>
          </div>
          <div className="rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] p-3">
            <div className="flex items-center gap-1.5 text-[var(--status-healthy)] font-medium">
              <BookOpenCheck className="w-3.5 h-3.5" /> Verified Memories
            </div>
            <div className="mt-1 font-mono-tech text-[16px] font-semibold">{data.memories.length}</div>
            <div className="text-[11px] text-[var(--text-muted)]">Historical resolutions banked</div>
          </div>
          <div className="rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] p-3">
            <div className="flex items-center gap-1.5 text-[var(--accent-primary)] font-medium">
              <Brain className="w-3.5 h-3.5" /> Active Steered Rules
            </div>
            <div className="mt-1 font-mono-tech text-[16px] font-semibold">{data.learned_rules.length}</div>
            <div className="text-[11px] text-[var(--text-muted)]">Sub-10ms hot-path cache</div>
          </div>
          <div className="rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] p-3">
            <div className="flex items-center gap-1.5 text-[var(--status-warning)] font-medium">
              <Sparkles className="w-3.5 h-3.5" /> Banked Cost Saved
            </div>
            <div className="mt-1 font-mono-tech text-[16px] font-semibold text-[var(--status-healthy)]">
              {formatUsd(totalSavedByRules)}
            </div>
            <div className="text-[11px] text-[var(--text-muted)]">Attributed to verified fixes</div>
          </div>
        </div>
      </Panel>

      {/* Active Learned Steering Rules */}
      <Panel>
        <PanelHeader
          title="Active Hindsight Steering Rules (Verified Ground Truth)"
          subtitle="Applied automatically on matching agent/project requests before upstream forwarding."
        />
        {data.learned_rules.length === 0 ? (
          <EmptyState
            icon={<Brain className="w-6 h-6" />}
            title="No active learned rules yet"
            description="Verify an open incident in the Incident Command Center to persist a Hindsight rule."
          />
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {data.learned_rules.map((rule) => (
              <div
                key={rule.id}
                className="rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] p-3.5 space-y-2"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono-tech text-[12px] font-semibold text-[var(--text-primary)]">
                    {rule.project} · {rule.agent_id}
                  </span>
                  <StatusBadge status={rule.applied_policy} />
                </div>
                <p className="text-[12.5px] text-[var(--text-primary)] leading-5">{rule.rule_text}</p>
                <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-[var(--text-muted)]">
                  <span>Source: {rule.source}</span>
                  <span>
                    {rule.trim_history ? "History Trimming ON" : "No trim"} ·{" "}
                    {rule.downgrade_model ? "Auto-Downgrade ON" : "No downgrade"} · {formatRelativeTime(rule.updated_at)}
                  </span>
                </div>
              </div>
            ))}
          </div>
        )}
      </Panel>

      {/* Evidence Ledger: Retrieved Memories vs Open Recommendations */}
      <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
        <Panel>
          <PanelHeader
            title="Retrieved Historical Knowledge Bank"
            subtitle="Verified historical incident resolutions stored in Vectorize Hindsight or local bank."
          />
          <div className="space-y-2.5 max-h-[420px] overflow-y-auto">
            {data.memories.map((m) => (
              <div
                key={m.id}
                className="rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] p-3 text-[12px] space-y-1.5"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono-tech font-medium text-[var(--text-primary)]">
                    {m.incident_type} · {m.agent_id}
                  </span>
                  <span className="font-mono-tech text-[11px] text-[var(--status-info)]">{m.source}</span>
                </div>
                <div className="text-[var(--text-secondary)]">{m.summary}</div>
                <div className="text-[var(--status-healthy)]">Fix: {m.recommended_fix}</div>
                <div className="flex items-center justify-between text-[11px] text-[var(--text-muted)]">
                  <span>Policy: {m.applied_policy}</span>
                  <span>Saved: {formatUsd(m.cost_saved)}</span>
                </div>
              </div>
            ))}
          </div>
        </Panel>

        <Panel>
          <PanelHeader
            title="Unverified AI / Heuristic Recommendations"
            subtitle="Explicitly flagged as inferred suggestions awaiting human confirmation before enforcement."
          />
          {data.incidents.filter((i) => i.status === "OPEN").length === 0 ? (
            <EmptyState
              icon={<AlertCircle className="w-6 h-6" />}
              title="No pending unverified recommendations"
              description="All open anomalies have already been verified or dismissed."
            />
          ) : (
            <div className="space-y-2.5">
              {data.incidents
                .filter((i) => i.status === "OPEN")
                .map((inc) => (
                  <div
                    key={inc.id}
                    className="rounded-[6px] border border-[var(--status-warning)]/35 bg-[var(--status-warning-soft)] p-3 text-[12px] space-y-1.5"
                  >
                    <div className="flex items-center justify-between">
                      <span className="font-semibold text-[var(--text-primary)]">
                        {inc.project} · {inc.agent_id}
                      </span>
                      <StatusBadge status="PENDING" />
                    </div>
                    <div className="text-[var(--text-secondary)]">
                      <strong>Observed fact:</strong> {inc.reason}
                    </div>
                    <div className="text-[var(--text-primary)]">
                      <strong>Inferred recommendation (unverified):</strong>{" "}
                      {inc.recommended_fix || "Review trace history and apply constrained context window."}
                    </div>
                    <div className="text-[11px] text-[var(--text-muted)]">
                      Reference: {inc.memory_source || "Pending Hindsight recall"}
                    </div>
                  </div>
                ))}
            </div>
          )}
        </Panel>
      </div>
    </div>
  );
};
