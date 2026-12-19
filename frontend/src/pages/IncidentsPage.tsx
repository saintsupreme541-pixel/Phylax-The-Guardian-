import React, { useEffect, useMemo, useState } from "react";
import clsx from "clsx";
import { AlertTriangle, Brain, CheckCircle2, Clock, Sparkles, XCircle } from "lucide-react";
import type { DashboardBundle, IncidentRecord } from "../types/guardian";
import { formatRelativeTime, formatTimestamp, formatUsd } from "../lib/format";
import { Button, EmptyState, Panel, PanelHeader, StatusBadge } from "../components/ui/Primitives";
import { api } from "../lib/api";

interface IncidentsPageProps {
  data: DashboardBundle;
  canEdit: boolean;
  onVerifyIncident: (id: string, policy: string, fixNote: string) => Promise<void>;
  onDismissIncident: (id: string) => Promise<void>;
}

export const IncidentsPage: React.FC<IncidentsPageProps> = ({
  data,
  canEdit,
  onVerifyIncident,
  onDismissIncident,
}) => {
  const [statusFilter, setStatusFilter] = useState<"ALL" | "OPEN" | "VERIFIED" | "DISMISSED">("ALL");
  const [selectedId, setSelectedId] = useState<string | null>(() => data.incidents[0]?.id ?? null);
  const [policyChoice, setPolicyChoice] = useState<string>("DOWNGRADE");
  const [fixNote, setFixNote] = useState<string>("");
  const [busy, setBusy] = useState(false);
  const [comparison, setComparison] = useState<{
    incidentId: string;
    stateless: Record<string, unknown>;
    withMemory: Record<string, unknown>;
  } | null>(null);

  const incidents = useMemo(
    () =>
      data.incidents.filter((i) => (statusFilter === "ALL" ? true : i.status === statusFilter)),
    [data.incidents, statusFilter],
  );

  const selected: IncidentRecord | undefined =
    incidents.find((i) => i.id === selectedId) ?? incidents[0];

  useEffect(() => {
    if (!selected) return;
    setSelectedId(selected.id);
    setPolicyChoice(
      selected.applied_policy ||
        (selected.incident_type === "kill_switch_triggered" || selected.incident_type === "agent_policy_block"
          ? "BLOCK"
          : "DOWNGRADE"),
    );
    setFixNote(
      selected.verified_note ||
        selected.recommended_fix ||
        "Strip redundant prompt history turns and route routine traffic to the low-cost tier.",
    );
  }, [selected?.id]);

  const linkedRequest = useMemo(
    () => data.history.find((r) => r.id === selected?.request_id),
    [data.history, selected?.request_id],
  );

  const severityFor = (inc: IncidentRecord) => {
    if (inc.incident_type === "kill_switch_triggered" || inc.incident_type === "budget_exceeded") return "CRITICAL";
    if (inc.incident_type === "runaway_loop" || inc.incident_type === "deployment_cost_spike") return "HIGH";
    return "MEDIUM";
  };

  const handleCompare = async () => {
    if (!selected) return;
    setBusy(true);
    try {
      const res = await api.compareIncident(selected.id);
      setComparison({
        incidentId: selected.id,
        stateless: res.stateless,
        withMemory: res.with_memory,
      });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-start">
      {/* Left Pane: Incident Queue */}
      <Panel className="lg:col-span-5" padded={false}>
        <div className="p-4 border-b border-[var(--border-subtle)] flex items-center justify-between gap-2">
          <div>
            <h2 className="text-[14px] font-semibold">Incident Queue</h2>
            <p className="text-[11.5px] text-[var(--text-secondary)]">
              {data.incidents.filter((i) => i.status === "OPEN").length} open · {data.incidents.length} total
            </p>
          </div>
          <select
            aria-label="Filter incidents by status"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value as typeof statusFilter)}
            className="h-7 px-2 rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] text-[11.5px]"
          >
            <option value="ALL">All</option>
            <option value="OPEN">Open</option>
            <option value="VERIFIED">Verified</option>
            <option value="DISMISSED">Dismissed</option>
          </select>
        </div>

        <div className="max-h-[680px] overflow-y-auto divide-y divide-[var(--border-subtle)]/60">
          {incidents.length === 0 ? (
            <div className="p-4">
              <EmptyState
                icon={<CheckCircle2 className="w-6 h-6" />}
                title="No incidents in queue"
                description="Trigger a firewall simulation or await policy anomalies."
              />
            </div>
          ) : (
            incidents.map((inc) => {
              const active = selected?.id === inc.id;
              return (
                <button
                  key={inc.id}
                  type="button"
                  onClick={() => setSelectedId(inc.id)}
                  className={clsx(
                    "tr-hover w-full text-left p-3.5 cursor-pointer",
                    active ? "bg-[var(--accent-soft)]" : "hover:bg-[var(--bg-elevated)]",
                  )}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="flex items-center gap-1.5 font-mono-tech text-[12px] font-semibold text-[var(--text-primary)]">
                      <AlertTriangle className="w-3.5 h-3.5 text-[var(--status-warning)]" />
                      {inc.incident_type}
                    </span>
                    <StatusBadge status={inc.status} />
                  </div>
                  <div className="mt-1 text-[12px] text-[var(--text-secondary)] truncate">
                    {inc.project} · {inc.agent_id}
                    {inc.deploy_sha ? ` (${inc.deploy_sha})` : ""}
                  </div>
                  <div className="mt-1.5 flex items-center justify-between text-[11px] text-[var(--text-muted)]">
                    <span>{formatRelativeTime(inc.created_at)}</span>
                    <span className="font-mono-tech tabular-nums">
                      {formatUsd(inc.original_cost_usd ?? 0)}
                    </span>
                  </div>
                </button>
              );
            })
          )}
        </div>
      </Panel>

      {/* Right Pane: Incident Investigation & Timeline */}
      <div className="lg:col-span-7 space-y-4">
        {!selected ? (
          <Panel>
            <EmptyState
              icon={<AlertTriangle className="w-6 h-6" />}
              title="Select an incident to inspect"
              description="Choose an incident from the queue on the left to review root-cause evidence, chronological timeline, and remediation controls."
            />
          </Panel>
        ) : (
          <>
            <Panel>
              <PanelHeader
                title={`${selected.incident_type} · ${selected.agent_id}`}
                subtitle={`Detected ${formatTimestamp(selected.created_at)} · Trace ${selected.trace_id}`}
                action={
                  <div className="flex items-center gap-2">
                    <StatusBadge status={severityFor(selected)} size="md" />
                    <StatusBadge status={selected.status} size="md" />
                  </div>
                }
              />

              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5 mb-4">
                <div className="rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] p-2.5">
                  <div className="text-[11px] text-[var(--text-muted)]">Project / Agent</div>
                  <div className="mt-0.5 text-[12.5px] font-medium truncate">
                    {selected.project} / {selected.agent_id}
                  </div>
                </div>
                <div className="rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] p-2.5">
                  <div className="text-[11px] text-[var(--text-muted)]">Provider / Model</div>
                  <div className="mt-0.5 font-mono-tech text-[12px] truncate">
                    {linkedRequest?.provider ?? "—"} · {selected.original_model ?? linkedRequest?.original_model ?? "—"}
                  </div>
                </div>
                <div className="rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] p-2.5">
                  <div className="text-[11px] text-[var(--text-muted)]">Est. Impact</div>
                  <div className="mt-0.5 font-mono-tech tabular-nums text-[13px] font-semibold">
                    {formatUsd(selected.original_cost_usd ?? linkedRequest?.original_cost_usd ?? 0)}
                  </div>
                </div>
                <div className="rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] p-2.5">
                  <div className="text-[11px] text-[var(--text-muted)]">Cost Saved</div>
                  <div className="mt-0.5 font-mono-tech tabular-nums text-[13px] font-semibold text-[var(--status-healthy)]">
                    {formatUsd(selected.saved_usd ?? linkedRequest?.saved_usd ?? 0)}
                  </div>
                </div>
              </div>

              {/* Root Cause Evidence */}
              <div className="space-y-3">
                <div className="rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] p-3">
                  <div className="text-[11px] font-medium text-[var(--text-muted)]">Observed Detection Reason</div>
                  <p className="mt-1 text-[13px] text-[var(--text-primary)] leading-5">{selected.reason}</p>
                </div>

                {linkedRequest?.error_log && (
                  <div className="rounded-[6px] border border-[var(--status-critical)]/30 bg-[var(--status-critical-soft)] p-3">
                    <div className="text-[11px] font-medium text-[var(--status-critical)]">
                      Observed Application / Runtime Error Log
                    </div>
                    <pre className="mt-1 font-mono-tech text-[11.5px] whitespace-pre-wrap break-words text-[var(--text-primary)]">
                      {linkedRequest.error_log}
                    </pre>
                  </div>
                )}

                {/* Chronological Event Timeline */}
                <div className="rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] p-3">
                  <div className="text-[12px] font-semibold mb-2.5 flex items-center gap-1.5">
                    <Clock className="w-3.5 h-3.5 text-[var(--accent-primary)]" /> Chronological Event Timeline
                  </div>
                  <ol className="space-y-2 text-[12px] border-l border-[var(--border-strong)] ml-1.5 pl-3">
                    <li>
                      <span className="font-medium text-[var(--text-primary)]">1. Anomaly Detected</span>{" "}
                      <span className="font-mono-tech text-[11px] text-[var(--text-muted)]">
                        {formatTimestamp(selected.created_at)}
                      </span>
                      <div className="text-[var(--text-secondary)]">{selected.incident_type} triggered on {selected.agent_id}</div>
                    </li>
                    <li>
                      <span className="font-medium text-[var(--text-primary)]">2. Gateway Intervention</span>
                      <div className="text-[var(--text-secondary)]">
                        Status {linkedRequest?.status ?? "RECORDED"} · Policy {selected.applied_policy || "Pending operator review"}
                      </div>
                    </li>
                    <li>
                      <span className="font-medium text-[var(--text-primary)]">3. Hindsight Investigation</span>
                      <div className="text-[var(--text-secondary)]">
                        {selected.recalled_memory
                          ? `Source: ${selected.memory_source || "Local Memory"} — ${selected.recalled_memory}`
                          : "Awaiting memory recall or verification"}
                      </div>
                    </li>
                    <li>
                      <span className="font-medium text-[var(--text-primary)]">4. Resolution State</span>
                      <div className="text-[var(--text-secondary)]">
                        {selected.status === "VERIFIED"
                          ? `Verified (${selected.applied_policy}) — ${selected.verified_note}`
                          : selected.status === "DISMISSED"
                            ? "Dismissed by operator"
                            : "Open — awaiting engineer verification"}
                      </div>
                    </li>
                  </ol>
                </div>
              </div>
            </Panel>

            {/* Remediation & Diagnosis Comparison */}
            <Panel>
              <PanelHeader
                title="Investigation & Remediation Controls"
                subtitle="Confirm verified root-cause fixes to persist Hindsight rules for autonomous model steering."
                action={
                  canEdit && (
                    <Button size="sm" variant="secondary" onClick={handleCompare} disabled={busy}>
                      <Brain className="w-3.5 h-3.5" /> Compare Stateless vs Hindsight
                    </Button>
                  )
                }
              />

              {comparison && comparison.incidentId === selected.id && (
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3 mb-4">
                  <div className="rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] p-3 text-[12px]">
                    <div className="font-semibold text-[var(--text-secondary)] mb-1">
                      Without Memory (Stateless LLM Diagnosis)
                    </div>
                    <p className="text-[var(--text-primary)] leading-5">
                      {String(comparison.stateless.root_cause ?? "No diagnosis returned")}
                    </p>
                    <div className="mt-1.5 text-[11px] text-[var(--text-muted)]">
                      Source: {String(comparison.stateless.source ?? "stateless")}
                    </div>
                  </div>
                  <div className="rounded-[6px] border border-[var(--accent-primary)]/40 bg-[var(--accent-soft)] p-3 text-[12px]">
                    <div className="flex items-center gap-1.5 font-semibold text-[var(--accent-primary)] mb-1">
                      <Sparkles className="w-3.5 h-3.5" /> With Hindsight Memory (Grounded)
                    </div>
                    <p className="text-[var(--text-primary)] leading-5">
                      {String(
                        (comparison.withMemory.groq_diagnosis as Record<string, unknown> | undefined)?.root_cause ??
                          comparison.withMemory.recommended_fix ??
                          "Grounded Hindsight recommendation",
                      )}
                    </p>
                    <div className="mt-1.5 text-[11px] text-[var(--text-secondary)]">
                      Source: {String(comparison.withMemory.source ?? "Vectorize Hindsight")}
                    </div>
                  </div>
                </div>
              )}

              {selected.status === "OPEN" && canEdit ? (
                <div className="space-y-3">
                  <div>
                    <label htmlFor="inc-policy" className="block text-[12px] font-medium text-[var(--text-secondary)] mb-1">
                      Enforcement Policy to Apply
                    </label>
                    <select
                      id="inc-policy"
                      value={policyChoice}
                      onChange={(e) => setPolicyChoice(e.target.value)}
                      className="w-full h-8 px-2.5 rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] font-mono-tech text-[12.5px]"
                    >
                      <option value="DOWNGRADE">DOWNGRADE (Steer + low-cost tier)</option>
                      <option value="BLOCK">BLOCK (Halt agent requests)</option>
                      <option value="NORMAL">NORMAL (Monitor only)</option>
                    </select>
                  </div>
                  <div>
                    <label htmlFor="inc-note" className="block text-[12px] font-medium text-[var(--text-secondary)] mb-1">
                      Verified Resolution Note (Retained in Hindsight)
                    </label>
                    <textarea
                      id="inc-note"
                      rows={3}
                      value={fixNote}
                      onChange={(e) => setFixNote(e.target.value)}
                      className="w-full p-2.5 rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] text-[12.5px]"
                    />
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <Button
                      variant="primary"
                      disabled={busy}
                      onClick={async () => {
                        setBusy(true);
                        try {
                          await onVerifyIncident(selected.id, policyChoice, fixNote);
                        } finally {
                          setBusy(false);
                        }
                      }}
                    >
                      <CheckCircle2 className="w-3.5 h-3.5" />
                      {busy ? "Verifying…" : "Verify Fix & Retain in Hindsight"}
                    </Button>
                    <Button
                      variant="secondary"
                      disabled={busy}
                      onClick={async () => {
                        setBusy(true);
                        try {
                          await onDismissIncident(selected.id);
                        } finally {
                          setBusy(false);
                        }
                      }}
                    >
                      <XCircle className="w-3.5 h-3.5" /> Dismiss Incident
                    </Button>
                  </div>
                </div>
              ) : (
                <div className="text-[12.5px] text-[var(--text-secondary)]">
                  Recommended action:{" "}
                  <span className="text-[var(--text-primary)]">{selected.verified_note || selected.recommended_fix || "—"}</span>
                </div>
              )}
            </Panel>
          </>
        )}
      </div>
    </div>
  );
};
