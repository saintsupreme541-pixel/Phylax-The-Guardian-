import React, { useEffect } from "react";
import { CheckCircle2, ShieldAlert, Sparkles, X, XCircle } from "lucide-react";
import type { RequestRecord } from "../../types/guardian";
import { computeRiskLevel, formatInt, formatLatency, formatTimestamp, formatUsd } from "../../lib/format";
import { Button, StatusBadge } from "../ui/Primitives";

interface RequestDrawerProps {
  request: RequestRecord | null;
  onClose: () => void;
  canEdit: boolean;
  onSetOutcome?: (requestId: string, outcome: "success" | "failure") => void;
}

export const RequestDrawer: React.FC<RequestDrawerProps> = ({
  request,
  onClose,
  canEdit,
  onSetOutcome,
}) => {
  useEffect(() => {
    if (!request) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [request, onClose]);

  if (!request) return null;

  const risk = computeRiskLevel(request);
  const actions = request.phylax_actions
    ? request.phylax_actions.split(",").map((a) => a.trim()).filter(Boolean)
    : [];

  let prettyResponse = request.response_json || "{}";
  try {
    prettyResponse = JSON.stringify(JSON.parse(prettyResponse), null, 2);
  } catch {
    // keep raw text
  }

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-[var(--bg-scrim)]"
      role="dialog"
      aria-modal="true"
      aria-label={`Request inspection ${request.id}`}
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <aside className="tr-drawer w-full max-w-2xl h-full bg-[var(--bg-secondary)] border-l border-[var(--border-strong)] flex flex-col shadow-[var(--shadow-elevated)]">
        <div className="flex items-center justify-between gap-3 px-5 py-3.5 border-b border-[var(--border-subtle)]">
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <StatusBadge status={request.status} />
              <StatusBadge status={risk} />
              <span className="font-mono-tech text-[12px] text-[var(--text-secondary)] truncate">
                {request.id}
              </span>
            </div>
            <h3 className="mt-1 text-[14px] font-semibold text-[var(--text-primary)] truncate">
              {request.project} · {request.agent_id}
            </h3>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-[6px] text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-elevated)] cursor-pointer"
            aria-label="Close request drawer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-5 space-y-5">
          {/* Cost & Token Telemetry */}
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
            <div className="rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] p-3">
              <div className="text-[11px] text-[var(--text-secondary)]">Original Cost</div>
              <div className="mt-1 text-[15px] font-semibold tabular-nums text-[var(--text-primary)]">
                {formatUsd(request.original_cost_usd)}
              </div>
            </div>
            <div className="rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] p-3">
              <div className="text-[11px] text-[var(--text-secondary)]">Final Cost</div>
              <div className="mt-1 text-[15px] font-semibold tabular-nums text-[var(--text-primary)]">
                {formatUsd(request.final_cost_usd)}
              </div>
            </div>
            <div className="rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] p-3">
              <div className="text-[11px] text-[var(--text-secondary)]">Saved</div>
              <div className="mt-1 text-[15px] font-semibold tabular-nums text-[var(--status-healthy)]">
                {formatUsd(request.saved_usd)}
              </div>
            </div>
            <div className="rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] p-3">
              <div className="text-[11px] text-[var(--text-secondary)]">Latency</div>
              <div className="mt-1 text-[15px] font-semibold tabular-nums text-[var(--text-primary)]">
                {formatLatency(request.latency_ms)}
              </div>
            </div>
          </div>

          {/* Metadata grid */}
          <div className="rounded-[8px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] p-4">
            <h4 className="text-[12px] font-semibold text-[var(--text-primary)] mb-3">
              Execution & Routing Metadata
            </h4>
            <dl className="grid grid-cols-1 sm:grid-cols-2 gap-x-6 gap-y-2.5 text-[12px]">
              <div className="flex justify-between gap-2">
                <dt className="text-[var(--text-secondary)]">Timestamp</dt>
                <dd className="font-mono-tech text-[var(--text-primary)]">{formatTimestamp(request.created_at)}</dd>
              </div>
              <div className="flex justify-between gap-2">
                <dt className="text-[var(--text-secondary)]">Organization</dt>
                <dd className="font-mono-tech text-[var(--text-primary)]">{request.org_id || "default-org"}</dd>
              </div>
              <div className="flex justify-between gap-2">
                <dt className="text-[var(--text-secondary)]">Provider</dt>
                <dd className="text-[var(--text-primary)]">{request.provider}</dd>
              </div>
              <div className="flex justify-between gap-2">
                <dt className="text-[var(--text-secondary)]">Trace / Workflow</dt>
                <dd className="font-mono-tech text-[var(--text-primary)] truncate max-w-[200px]">{request.trace_id}</dd>
              </div>
              <div className="flex justify-between gap-2">
                <dt className="text-[var(--text-secondary)]">Requested Model</dt>
                <dd className="font-mono-tech text-[var(--text-primary)]">{request.original_model}</dd>
              </div>
              <div className="flex justify-between gap-2">
                <dt className="text-[var(--text-secondary)]">Routed Model</dt>
                <dd className="font-mono-tech text-[var(--accent-primary)]">{request.final_model}</dd>
              </div>
              <div className="flex justify-between gap-2">
                <dt className="text-[var(--text-secondary)]">Tokens (In / Out)</dt>
                <dd className="font-mono-tech tabular-nums text-[var(--text-primary)]">
                  {formatInt(request.input_tokens)} / {formatInt(request.output_tokens)}
                </dd>
              </div>
              <div className="flex justify-between gap-2">
                <dt className="text-[var(--text-secondary)]">Cached / Trimmed</dt>
                <dd className="font-mono-tech tabular-nums text-[var(--status-healthy)]">
                  {formatInt(request.cached_tokens)} / {formatInt(request.tokens_saved)}
                </dd>
              </div>
              <div className="flex justify-between gap-2">
                <dt className="text-[var(--text-secondary)]">Deploy SHA</dt>
                <dd className="font-mono-tech text-[var(--text-primary)]">{request.deploy_sha || request.deploy_version || "—"}</dd>
              </div>
              <div className="flex justify-between gap-2">
                <dt className="text-[var(--text-secondary)]">User / Owner</dt>
                <dd className="font-mono-tech text-[var(--text-primary)] truncate max-w-[200px]">{request.user || "unknown"}</dd>
              </div>
            </dl>
          </div>

          {/* Policy & Hindsight Steering */}
          <div className="rounded-[8px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] p-4 space-y-2.5">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-1.5 text-[12px] font-semibold text-[var(--text-primary)]">
                <Sparkles className="w-3.5 h-3.5 text-[var(--accent-primary)]" />
                Policy & Symbiote Decision
              </div>
              {request.incident_type && (
                <span className="font-mono-tech text-[11px] text-[var(--status-warning)]">
                  {request.incident_type}
                </span>
              )}
            </div>
            <p className="text-[12.5px] text-[var(--text-secondary)] leading-5">{request.reason || "Allowed cleanly."}</p>
            {actions.length > 0 && (
              <div className="flex flex-wrap gap-1.5 pt-1">
                {actions.map((act) => (
                  <StatusBadge key={act} status={act} />
                ))}
              </div>
            )}
            {request.guardrail_rule && (
              <div className="mt-2 rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-secondary)] p-2.5">
                <div className="text-[11px] font-medium text-[var(--accent-primary)] mb-1">
                  Injected Hindsight Guardrail
                </div>
                <p className="font-mono-tech text-[11.5px] text-[var(--text-primary)] leading-5">
                  {request.guardrail_rule}
                </p>
              </div>
            )}
            {request.error_log && (
              <div className="mt-2 rounded-[6px] border border-[var(--status-critical)]/30 bg-[var(--status-critical-soft)] p-2.5">
                <div className="flex items-center gap-1.5 text-[11px] font-medium text-[var(--status-critical)] mb-1">
                  <ShieldAlert className="w-3.5 h-3.5" /> Error Log Context
                </div>
                <pre className="font-mono-tech text-[11.5px] text-[var(--text-primary)] whitespace-pre-wrap break-words">
                  {request.error_log}
                </pre>
              </div>
            )}
          </div>

          {/* Outcome Verification */}
          <div className="rounded-[8px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] p-4 flex flex-wrap items-center justify-between gap-3">
            <div>
              <div className="text-[12px] font-semibold text-[var(--text-primary)]">Task Outcome Attribution</div>
              <div className="text-[12px] text-[var(--text-secondary)]">
                Current outcome: <span className="font-mono-tech text-[var(--text-primary)]">{request.task_outcome || "unknown"}</span>
              </div>
            </div>
            {canEdit && onSetOutcome && (
              <div className="flex items-center gap-2">
                <Button
                  size="sm"
                  variant={request.task_outcome === "success" ? "primary" : "secondary"}
                  onClick={() => onSetOutcome(request.id, "success")}
                >
                  <CheckCircle2 className="w-3.5 h-3.5" /> Mark Success
                </Button>
                <Button
                  size="sm"
                  variant={request.task_outcome === "failure" ? "danger" : "secondary"}
                  onClick={() => onSetOutcome(request.id, "failure")}
                >
                  <XCircle className="w-3.5 h-3.5" /> Mark Failure
                </Button>
              </div>
            )}
          </div>

          {/* Prompt Preview & Response Payload */}
          {request.prompt_preview && (
            <div>
              <h4 className="text-[12px] font-semibold text-[var(--text-primary)] mb-1.5">Prompt Preview</h4>
              <pre className="rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] p-3 font-mono-tech text-[11.5px] text-[var(--text-secondary)] whitespace-pre-wrap break-words max-h-40 overflow-y-auto">
                {request.prompt_preview}
              </pre>
            </div>
          )}

          <div>
            <h4 className="text-[12px] font-semibold text-[var(--text-primary)] mb-1.5">Upstream / Proxy Response Payload</h4>
            <pre className="rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] p-3 font-mono-tech text-[11.5px] text-[var(--text-secondary)] whitespace-pre-wrap break-words max-h-60 overflow-y-auto">
              {prettyResponse}
            </pre>
          </div>
        </div>
      </aside>
    </div>
  );
};
