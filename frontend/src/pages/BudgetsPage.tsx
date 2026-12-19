import React, { useState } from "react";
import { Save } from "lucide-react";
import type { DashboardBundle } from "../types/guardian";
import { formatUsd } from "../lib/format";
import { Button, Panel, PanelHeader, StatusBadge } from "../components/ui/Primitives";

interface BudgetsPageProps {
  data: DashboardBundle;
  canEdit: boolean;
  onSaveGuardrails: (budgets: Record<string, number>, maxSteps: number) => Promise<void>;
}

export const BudgetsPage: React.FC<BudgetsPageProps> = ({ data, canEdit, onSaveGuardrails }) => {
  const [budgetsDraft, setBudgetsDraft] = useState<Record<string, number>>(() => ({
    ...data.policies_state.budgets,
  }));
  const [maxSteps, setMaxSteps] = useState<number>(data.policies_state.max_steps);
  const [saving, setSaving] = useState(false);

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    try {
      await onSaveGuardrails(budgetsDraft, maxSteps);
    } finally {
      setSaving(false);
    }
  };

  const forecasts = Object.values(data.forecasts);

  return (
    <div className="space-y-4">
      <Panel>
        <PanelHeader
          title="Spending Limits & Execution Guardrails"
          subtitle="Hard budget caps reject over-limit concurrent calls with HTTP 429. Soft limits (80%+) auto-downgrade flagship models."
        />
        <form onSubmit={handleSave} className="space-y-4">
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-3">
            {Object.entries(budgetsDraft).map(([project, val]) => (
              <div
                key={project}
                className="rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] p-3"
              >
                <label
                  htmlFor={`budget-${project}`}
                  className="block text-[12px] font-medium text-[var(--text-secondary)] mb-1.5"
                >
                  {project} Monthly Limit (USD)
                </label>
                <input
                  id={`budget-${project}`}
                  type="number"
                  min={0.1}
                  step={0.5}
                  disabled={!canEdit}
                  value={val}
                  onChange={(e) =>
                    setBudgetsDraft((prev) => ({ ...prev, [project]: Math.max(0.1, Number(e.target.value)) }))
                  }
                  className="w-full h-8 px-2.5 rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-secondary)] font-mono-tech tabular-nums text-[13px]"
                />
              </div>
            ))}

            <div className="rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] p-3">
              <label
                htmlFor="max-steps-input"
                className="block text-[12px] font-medium text-[var(--text-secondary)] mb-1.5"
              >
                Max Loop Steps / Trace
              </label>
              <input
                id="max-steps-input"
                type="number"
                min={1}
                max={100}
                disabled={!canEdit}
                value={maxSteps}
                onChange={(e) => setMaxSteps(Math.max(1, Math.min(100, Number(e.target.value))))}
                className="w-full h-8 px-2.5 rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-secondary)] font-mono-tech tabular-nums text-[13px]"
              />
            </div>
          </div>

          {canEdit && (
            <div className="flex justify-end">
              <Button type="submit" variant="primary" disabled={saving}>
                <Save className="w-3.5 h-3.5" />
                {saving ? "Saving…" : "Save Budget Policies"}
              </Button>
            </div>
          )}
        </form>
      </Panel>

      <Panel>
        <PanelHeader
          title="Predictive Burn Rate & Exhaustion Forecasts"
          subtitle="Computed from trailing rolling spend velocity across each project."
        />
        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse text-[12.5px]">
            <thead>
              <tr className="border-b border-[var(--border-subtle)] text-[11.5px] text-[var(--text-muted)]">
                <th className="py-2 pr-3 font-medium">Project</th>
                <th className="py-2 px-3 font-medium text-right">Spent</th>
                <th className="py-2 px-3 font-medium text-right">Limit</th>
                <th className="py-2 px-3 font-medium text-right">Utilization</th>
                <th className="py-2 px-3 font-medium text-right">Burn / Hour</th>
                <th className="py-2 px-3 font-medium text-right">Est. 24h Spend</th>
                <th className="py-2 px-3 font-medium">Exhaustion ETA</th>
                <th className="py-2 pl-3 font-medium text-right">Risk</th>
              </tr>
            </thead>
            <tbody>
              {forecasts.map((f) => (
                <tr key={f.project} className="border-b border-[var(--border-subtle)]/60">
                  <td className="py-2.5 pr-3 font-medium">{f.project}</td>
                  <td className="py-2.5 px-3 text-right font-mono-tech tabular-nums">{formatUsd(f.spent_usd)}</td>
                  <td className="py-2.5 px-3 text-right font-mono-tech tabular-nums">{formatUsd(f.budget_usd)}</td>
                  <td className="py-2.5 px-3 text-right font-mono-tech tabular-nums">
                    {Number(f.percent_used ?? 0).toFixed(1)}%
                  </td>
                  <td className="py-2.5 px-3 text-right font-mono-tech tabular-nums">
                    {formatUsd(f.short_window_burn_usd_per_hr)}/h
                  </td>
                  <td className="py-2.5 px-3 text-right font-mono-tech tabular-nums">
                    {formatUsd(f.projected_daily_usd)}
                  </td>
                  <td className="py-2.5 px-3 font-mono-tech text-[12px]">{f.hours_until_exhausted}</td>
                  <td className="py-2.5 pl-3 text-right">
                    <StatusBadge status={f.risk_level} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>
    </div>
  );
};
