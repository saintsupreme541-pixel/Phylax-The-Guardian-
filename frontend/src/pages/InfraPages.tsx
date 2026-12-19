import React, { useState } from "react";
import { Bell, Copy, KeyRound, Lock, Plus, Send, ShieldCheck, Terminal, Trash2 } from "lucide-react";
import type { DashboardBundle, GatewayKey, RequestRecord } from "../types/guardian";
import { formatInt, formatLatency, formatPct, formatRelativeTime, formatTimestamp, formatUsd } from "../lib/format";
import { Button, EmptyState, Panel, PanelHeader, StatusBadge } from "../components/ui/Primitives";
import { useToast } from "../components/ui/ToastProvider";

export const ProvidersPage: React.FC<{
  data: DashboardBundle;
  isAdmin: boolean;
  canEdit: boolean;
  onSaveSecret: (provider: string, key: string) => Promise<void>;
  onDeleteSecret: (provider: string) => void;
  onTestGroq: (prompt: string, project: string, agentId: string) => Promise<Record<string, unknown>>;
}> = ({ data, isAdmin, canEdit, onSaveSecret, onDeleteSecret, onTestGroq }) => {
  const [vaultProvider, setVaultProvider] = useState("Groq");
  const [vaultKey, setVaultKey] = useState("");
  const [busy, setBusy] = useState(false);

  const [groqPrompt, setGroqPrompt] = useState("Estimate the cost of a support-agent retry storm.");
  const [groqProject, setGroqProject] = useState(() => Object.keys(data.policies_state.budgets)[0] ?? "Support-Bot");
  const [groqAgent, setGroqAgent] = useState("groq-test-agent");
  const [groqResult, setGroqResult] = useState<Record<string, unknown> | null>(null);

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!vaultKey.trim()) return;
    setBusy(true);
    try {
      await onSaveSecret(vaultProvider, vaultKey.trim());
      setVaultKey("");
    } finally {
      setBusy(false);
    }
  };

  const handleGroq = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      const res = await onTestGroq(groqPrompt, groqProject, groqAgent);
      setGroqResult(res);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
        {data.providers.map((p) => {
          const isConn = p.connection_status === "configured";
          return (
            <Panel key={p.provider}>
              <div className="flex items-start justify-between gap-2 pb-3 border-b border-[var(--border-subtle)]">
                <div>
                  <h3 className="text-[14px] font-semibold text-[var(--text-primary)]">{p.provider}</h3>
                  <div className="font-mono-tech text-[11px] text-[var(--text-muted)]">
                    {p.key_hint ? `Key: ${p.key_hint}` : "No credential configured"}
                  </div>
                </div>
                <StatusBadge status={isConn ? "CONFIGURED" : "NOT_CONFIGURED"} />
              </div>

              <dl className="mt-3 grid grid-cols-2 gap-y-2 gap-x-4 text-[12px]">
                <div>
                  <dt className="text-[var(--text-muted)]">Requests</dt>
                  <dd className="font-mono-tech tabular-nums font-medium">{formatInt(p.request_count)}</dd>
                </div>
                <div>
                  <dt className="text-[var(--text-muted)]">Spend</dt>
                  <dd className="font-mono-tech tabular-nums font-medium">{formatUsd(p.total_spend_usd)}</dd>
                </div>
                <div>
                  <dt className="text-[var(--text-muted)]">Tokens</dt>
                  <dd className="font-mono-tech tabular-nums">{formatInt(p.total_tokens)}</dd>
                </div>
                <div>
                  <dt className="text-[var(--text-muted)]">Avg Latency</dt>
                  <dd className="font-mono-tech tabular-nums">{formatLatency(p.avg_latency_ms)}</dd>
                </div>
                <div>
                  <dt className="text-[var(--text-muted)]">Error / Block Rate</dt>
                  <dd className="font-mono-tech tabular-nums">{formatPct(p.error_rate)}</dd>
                </div>
                <div>
                  <dt className="text-[var(--text-muted)]">Last Success</dt>
                  <dd className="font-mono-tech text-[11px]">
                    {p.last_success_at ? formatRelativeTime(p.last_success_at) : "None recorded"}
                  </dd>
                </div>
              </dl>

              <div className="mt-3 pt-3 border-t border-[var(--border-subtle)]">
                <div className="text-[11px] font-medium text-[var(--text-muted)] mb-1.5">
                  Supported Models ({p.models.length})
                </div>
                <div className="space-y-1 max-h-28 overflow-y-auto text-[11px]">
                  {p.models.map((m) => (
                    <div key={m.id} className="flex items-center justify-between gap-2 font-mono-tech">
                      <span className="text-[var(--text-primary)] truncate">{m.id}</span>
                      <span className="text-[var(--text-secondary)] shrink-0">
                        ${m.input}/${m.output}/1M
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            </Panel>
          );
        })}
      </div>

      {/* Admin Encrypted Vault & Live Groq Diagnostic */}
      <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
        {isAdmin && (
          <Panel>
            <PanelHeader
              title="Encrypted Provider Credential Vault"
              subtitle="Credentials are encrypted at rest via AES/Fernet key derivation. Only masked hints are ever returned to the frontend."
            />
            <form onSubmit={handleSave} className="space-y-3">
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
                <select
                  aria-label="Provider name"
                  value={vaultProvider}
                  onChange={(e) => setVaultProvider(e.target.value)}
                  className="h-8 px-2.5 rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] text-[12.5px]"
                >
                  {["OpenAI", "Anthropic", "Gemini", "Groq"].map((prov) => (
                    <option key={prov} value={prov}>
                      {prov}
                    </option>
                  ))}
                </select>
                <input
                  type="password"
                  required
                  value={vaultKey}
                  onChange={(e) => setVaultKey(e.target.value)}
                  placeholder="sk-... (stored encrypted, never shown again)"
                  className="sm:col-span-2 h-8 px-2.5 rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] font-mono-tech text-[12.5px]"
                />
              </div>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap gap-1.5">
                  {data.providers
                    .filter((p) => p.vault_configured)
                    .map((p) => (
                      <Button key={p.provider} size="sm" variant="danger" onClick={() => onDeleteSecret(p.provider)}>
                        <Trash2 className="w-3 h-3" /> Remove {p.provider}
                      </Button>
                    ))}
                </div>
                <Button type="submit" variant="primary" size="sm" disabled={busy}>
                  <Lock className="w-3.5 h-3.5" /> Encrypt &amp; Save
                </Button>
              </div>
            </form>
          </Panel>
        )}

        <Panel className={!isAdmin ? "xl:col-span-2" : undefined}>
          <PanelHeader
            title="Live Groq Diagnostic Probe"
            subtitle={data.groq.label + " — " + data.groq.detail}
            action={<StatusBadge status={data.groq.connected ? "CONNECTED" : "NOT_CONFIGURED"} />}
          />
          <form onSubmit={handleGroq} className="space-y-3">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
              <select
                aria-label="Diagnostic project"
                value={groqProject}
                onChange={(e) => setGroqProject(e.target.value)}
                className="h-8 px-2.5 rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] text-[12.5px]"
              >
                {Object.keys(data.policies_state.budgets).map((p) => (
                  <option key={p} value={p}>
                    {p}
                  </option>
                ))}
              </select>
              <input
                type="text"
                value={groqAgent}
                onChange={(e) => setGroqAgent(e.target.value)}
                className="h-8 px-2.5 rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] font-mono-tech text-[12.5px]"
              />
            </div>
            <textarea
              rows={2}
              value={groqPrompt}
              onChange={(e) => setGroqPrompt(e.target.value)}
              className="w-full p-2.5 rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] text-[12.5px]"
            />
            <Button type="submit" variant="primary" size="sm" disabled={!canEdit || busy}>
              <Terminal className="w-3.5 h-3.5" /> Run Groq Probe
            </Button>
          </form>
          {groqResult && (
            <pre className="mt-3 rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] p-3 font-mono-tech text-[11.5px] overflow-x-auto max-h-40">
              {JSON.stringify(groqResult, null, 2)}
            </pre>
          )}
        </Panel>
      </div>
    </div>
  );
};

export const ApiKeysPage: React.FC<{
  data: DashboardBundle;
  canEdit: boolean;
  isAdmin: boolean;
  onCreateKey: (payload: { name: string; project: string; agent_id: string; org_id: string }) => Promise<GatewayKey>;
  onRevokeKey: (keyId: string) => void;
}> = ({ data, canEdit, isAdmin, onCreateKey, onRevokeKey }) => {
  const { notify } = useToast();
  const [name, setName] = useState("");
  const [project, setProject] = useState(() => Object.keys(data.policies_state.budgets)[0] ?? "Support-Bot");
  const [agentId, setAgentId] = useState("refund-agent");
  const [orgId, setOrgId] = useState(() => data.orgs[0]?.id ?? "default-org");
  const [mintedKey, setMintedKey] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const handleMint = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    setBusy(true);
    try {
      const created = await onCreateKey({
        name: name.trim(),
        project,
        agent_id: agentId.trim(),
        org_id: orgId,
      });
      if (created.api_key) setMintedKey(created.api_key);
      setName("");
    } finally {
      setBusy(false);
    }
  };

  const sdkSnippet = `from openai import OpenAI

client = OpenAI(
    base_url="http://127.0.0.1:8000/v1",
    api_key="${mintedKey ?? "gk_your_scoped_key"}",
    default_headers={
        "x-guardian-agent-id": "${agentId || "refund-agent"}",
        "x-guardian-project": "${project}",
        "x-phylax-org-id": "${orgId}",
    },
)`;

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-1 xl:grid-cols-3 gap-4">
        <Panel className="xl:col-span-2">
          <PanelHeader
            title="Scoped Gateway API Keys"
            subtitle="Bind AI agent processes to scoped organizations, projects, and attribution identifiers."
          />

          {mintedKey && (
            <div className="mb-4 rounded-[6px] border border-[var(--status-healthy)]/40 bg-[var(--status-healthy-soft)] p-3 flex flex-wrap items-center justify-between gap-2">
              <div className="min-w-0">
                <div className="text-[12px] font-semibold text-[var(--status-healthy)]">
                  Copy your new gateway key now — it cannot be retrieved again:
                </div>
                <div className="mt-1 font-mono-tech text-[12px] text-[var(--text-primary)] break-all">
                  {mintedKey}
                </div>
              </div>
              <Button
                size="sm"
                variant="secondary"
                onClick={() => {
                  navigator.clipboard?.writeText(mintedKey);
                  notify("Copied gateway API key", "success");
                }}
              >
                <Copy className="w-3.5 h-3.5" /> Copy
              </Button>
            </div>
          )}

          {canEdit && (
            <form onSubmit={handleMint} className="grid grid-cols-1 sm:grid-cols-6 gap-2.5 pb-4 mb-4 border-b border-[var(--border-subtle)]">
              <input
                type="text"
                required
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="Key label (e.g. prod-refund-worker)"
                className="sm:col-span-2 h-8 px-2.5 rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] text-[12.5px]"
              />
              <input
                type="text"
                value={agentId}
                onChange={(e) => setAgentId(e.target.value)}
                placeholder="agent-id"
                aria-label="Scoped agent ID"
                className="h-8 px-2.5 rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] font-mono-tech text-[12px]"
              />
              <select
                aria-label="Key project"
                value={project}
                onChange={(e) => setProject(e.target.value)}
                className="h-8 px-2 rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] text-[12px]"
              >
                {Object.keys(data.policies_state.budgets).map((p) => (
                  <option key={p} value={p}>
                    {p}
                  </option>
                ))}
              </select>
              <select
                aria-label="Key organization"
                value={orgId}
                onChange={(e) => setOrgId(e.target.value)}
                className="h-8 px-2 rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] text-[12px]"
              >
                {data.orgs.map((o) => (
                  <option key={o.id} value={o.id}>
                    {o.slug}
                  </option>
                ))}
              </select>
              <Button type="submit" variant="primary" size="sm" className="h-8" disabled={busy}>
                <Plus className="w-3.5 h-3.5" /> Issue Key
              </Button>
            </form>
          )}

          {data.gateway_keys.length === 0 ? (
            <EmptyState
              icon={<KeyRound className="w-6 h-6" />}
              title="No gateway keys minted"
              description="Create a scoped key above to bind agent requests to a specific org and project."
            />
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left border-collapse text-[12.5px]">
                <thead>
                  <tr className="border-b border-[var(--border-subtle)] text-[11.5px] text-[var(--text-muted)]">
                    <th className="py-2 pr-3 font-medium">Name / Prefix</th>
                    <th className="py-2 px-3 font-medium">Scope</th>
                    <th className="py-2 px-3 font-medium">Last Used</th>
                    <th className="py-2 px-3 font-medium">Status</th>
                    {isAdmin && <th className="py-2 pl-3 font-medium text-right">Action</th>}
                  </tr>
                </thead>
                <tbody>
                  {data.gateway_keys.map((k) => (
                    <tr key={k.id} className="border-b border-[var(--border-subtle)]/60">
                      <td className="py-2.5 pr-3">
                        <div className="font-medium">{k.name}</div>
                        <div className="font-mono-tech text-[11px] text-[var(--text-muted)]">{k.key_prefix}…</div>
                      </td>
                      <td className="py-2.5 px-3 font-mono-tech text-[11.5px]">
                        {k.org_id} · {k.project} {k.agent_id ? `· ${k.agent_id}` : ""}
                      </td>
                      <td className="py-2.5 px-3 font-mono-tech text-[11.5px] text-[var(--text-secondary)]">
                        {k.last_used_at ? formatRelativeTime(k.last_used_at) : "Never"}
                      </td>
                      <td className="py-2.5 px-3">
                        <StatusBadge status={k.revoked_at ? "REVOKED" : "ARMED"} />
                      </td>
                      {isAdmin && (
                        <td className="py-2.5 pl-3 text-right">
                          {!k.revoked_at && (
                            <Button size="sm" variant="danger" onClick={() => onRevokeKey(k.id)}>
                              Revoke
                            </Button>
                          )}
                        </td>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Panel>

        <Panel>
          <PanelHeader
            title="3-Line Drop-In Proxy Integration"
            subtitle="Route any OpenAI SDK or compatible client through Phylax without changing application logic."
          />
          <pre className="rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] p-3 font-mono-tech text-[11.5px] overflow-x-auto leading-5">
            {sdkSnippet}
          </pre>
          <Button
            size="sm"
            variant="secondary"
            className="mt-3"
            onClick={() => {
              navigator.clipboard?.writeText(sdkSnippet);
              notify("Copied OpenAI SDK snippet", "success");
            }}
          >
            <Copy className="w-3.5 h-3.5" /> Copy Python Snippet
          </Button>
        </Panel>
      </div>
    </div>
  );
};

export const TelemetryPage: React.FC<{
  data: DashboardBundle;
  filteredHistory: RequestRecord[];
  onSelectRequest: (req: RequestRecord) => void;
}> = ({ data, filteredHistory, onSelectRequest }) => (
  <div className="space-y-4">
    <Panel>
      <PanelHeader
        title="Deployment Correlation Timeline"
        subtitle="Release SHAs ingested via /webhooks/deploy alongside post-deploy AI expenditure."
      />
      {data.deployments.length === 0 ? (
        <p className="text-[12.5px] text-[var(--text-secondary)]">No CI/CD deployment events recorded yet.</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse text-[12.5px]">
            <thead>
              <tr className="border-b border-[var(--border-subtle)] text-[11.5px] text-[var(--text-muted)]">
                <th className="py-2 pr-3 font-medium">Timestamp</th>
                <th className="py-2 px-3 font-medium">Project</th>
                <th className="py-2 px-3 font-medium">Deploy SHA</th>
                <th className="py-2 px-3 font-medium">Message / Author</th>
                <th className="py-2 px-3 font-medium text-right">Requests</th>
                <th className="py-2 pl-3 font-medium text-right">Post-Deploy Spend</th>
              </tr>
            </thead>
            <tbody>
              {data.deployments.map((d) => (
                <tr key={d.id} className="border-b border-[var(--border-subtle)]/60">
                  <td className="py-2.5 pr-3 font-mono-tech text-[11.5px] text-[var(--text-secondary)]">
                    {formatTimestamp(d.created_at)}
                  </td>
                  <td className="py-2.5 px-3 font-medium">{d.project}</td>
                  <td className="py-2.5 px-3 font-mono-tech text-[12px] text-[var(--accent-primary)]">{d.deploy_sha}</td>
                  <td className="py-2.5 px-3 text-[var(--text-secondary)]">
                    {d.commit_message} <span className="text-[var(--text-muted)]">({d.author || "ci"})</span>
                  </td>
                  <td className="py-2.5 px-3 text-right font-mono-tech tabular-nums">{formatInt(d.request_count)}</td>
                  <td className="py-2.5 pl-3 text-right font-mono-tech tabular-nums font-medium">
                    {formatUsd(d.spend_after_deploy)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>

    <Panel>
      <PanelHeader
        title="Full Telemetry Ledger"
        subtitle="Immutable request-level audit ledger. Click any row to inspect cost calculation and upstream JSON."
      />
      <div className="max-h-[480px] overflow-auto border border-[var(--border-subtle)] rounded-[6px]">
        <table className="w-full text-left border-collapse text-[12px]">
          <thead className="sticky top-0 bg-[var(--bg-elevated)] border-b border-[var(--border-subtle)]">
            <tr className="text-[11px] text-[var(--text-muted)]">
              <th className="py-2 px-3 font-medium">Request ID</th>
              <th className="py-2 px-3 font-medium">Org / Project</th>
              <th className="py-2 px-3 font-medium">Agent</th>
              <th className="py-2 px-3 font-medium">Model Route</th>
              <th className="py-2 px-3 font-medium text-right">Tokens</th>
              <th className="py-2 px-3 font-medium text-right">Cost / Saved</th>
              <th className="py-2 px-3 font-medium text-right">Status</th>
            </tr>
          </thead>
          <tbody>
            {filteredHistory.map((r) => (
              <tr
                key={r.id}
                onClick={() => onSelectRequest(r)}
                className="tr-hover border-b border-[var(--border-subtle)]/60 hover:bg-[var(--bg-elevated)] cursor-pointer"
              >
                <td className="py-2 px-3 font-mono-tech text-[11px] text-[var(--text-secondary)]">
                  {r.id.slice(0, 12)}…
                </td>
                <td className="py-2 px-3 font-mono-tech text-[11px]">
                  {r.org_id} / {r.project}
                </td>
                <td className="py-2 px-3 font-medium">{r.agent_id}</td>
                <td className="py-2 px-3 font-mono-tech text-[11px]">
                  {r.original_model} → {r.final_model}
                </td>
                <td className="py-2 px-3 font-mono-tech tabular-nums text-right">{formatInt(r.tokens)}</td>
                <td className="py-2 px-3 font-mono-tech tabular-nums text-right">
                  {formatUsd(r.final_cost_usd)}{" "}
                  <span className="text-[var(--status-healthy)]">(-{formatUsd(r.saved_usd)})</span>
                </td>
                <td className="py-2 px-3 text-right">
                  <StatusBadge status={r.status} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Panel>
  </div>
);

export const IntegrationsPage: React.FC<{
  data: DashboardBundle;
  canEdit: boolean;
  isAdmin: boolean;
  onCreateChannel: (payload: { name: string; channel_type: string; target: string; secret: string }) => Promise<void>;
  onDeleteChannel: (id: string) => Promise<void>;
  onTestAlert: () => Promise<void>;
}> = ({ data, canEdit, isAdmin, onCreateChannel, onDeleteChannel, onTestAlert }) => {
  const [name, setName] = useState("");
  const [channelType, setChannelType] = useState("slack");
  const [target, setTarget] = useState("");
  const [secret, setSecret] = useState("");
  const [busy, setBusy] = useState(false);

  const handleAdd = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      await onCreateChannel({ name, channel_type: channelType, target, secret });
      setName("");
      setTarget("");
      setSecret("");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-4">
      <Panel>
        <PanelHeader
          title="Alerting & Incident Notification Channels"
          subtitle="Dispatch instant Slack, Telegram, Email, or HMAC-signed Webhook notifications when incidents or kill switches trigger."
          action={
            canEdit &&
            data.notif_channels.length > 0 && (
              <Button size="sm" variant="secondary" onClick={onTestAlert}>
                <Send className="w-3.5 h-3.5" /> Send Test Alert
              </Button>
            )
          }
        />

        {canEdit && (
          <form onSubmit={handleAdd} className="grid grid-cols-1 md:grid-cols-5 gap-2.5 pb-4 mb-4 border-b border-[var(--border-subtle)]">
            <input
              type="text"
              required
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Channel name"
              className="h-8 px-2.5 rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] text-[12.5px]"
            />
            <select
              aria-label="Channel type"
              value={channelType}
              onChange={(e) => setChannelType(e.target.value)}
              className="h-8 px-2.5 rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] text-[12.5px]"
            >
              <option value="slack">Slack</option>
              <option value="telegram">Telegram</option>
              <option value="webhook">Webhook</option>
              <option value="email">Email</option>
            </select>
            <input
              type="text"
              required
              value={target}
              onChange={(e) => setTarget(e.target.value)}
              placeholder="Webhook URL / chat_id / email"
              className="md:col-span-2 h-8 px-2.5 rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] font-mono-tech text-[12px]"
            />
            <Button type="submit" variant="primary" size="sm" className="h-8" disabled={busy}>
              <Bell className="w-3.5 h-3.5" /> Add Channel
            </Button>
          </form>
        )}

        {data.notif_channels.length === 0 ? (
          <EmptyState
            icon={<Bell className="w-6 h-6" />}
            title="No notification channels configured"
            description="Add a Slack webhook, Telegram bot target, signed webhook, or email address to receive real-time alerts."
          />
        ) : (
          <div className="space-y-2">
            {data.notif_channels.map((ch) => (
              <div
                key={ch.id}
                className="flex flex-wrap items-center justify-between gap-3 rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] px-3 py-2.5 text-[12.5px]"
              >
                <div>
                  <div className="font-medium">
                    {ch.name} <span className="font-mono-tech text-[11px] text-[var(--accent-primary)]">({ch.channel_type})</span>
                  </div>
                  <div className="font-mono-tech text-[11px] text-[var(--text-muted)]">{ch.target}</div>
                </div>
                <div className="flex items-center gap-2">
                  <StatusBadge status={ch.enabled ? "ARMED" : "DISABLED"} />
                  {isAdmin && (
                    <Button size="sm" variant="danger" onClick={() => onDeleteChannel(ch.id)}>
                      <Trash2 className="w-3.5 h-3.5" />
                    </Button>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </Panel>

      <Panel>
        <PanelHeader title="Recent Alert Delivery Logs" />
        {data.notif_logs.length === 0 ? (
          <p className="text-[12.5px] text-[var(--text-secondary)]">No notification deliveries logged yet.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse text-[12px]">
              <thead>
                <tr className="border-b border-[var(--border-subtle)] text-[11px] text-[var(--text-muted)]">
                  <th className="py-2 pr-3 font-medium">Timestamp</th>
                  <th className="py-2 px-3 font-medium">Event</th>
                  <th className="py-2 px-3 font-medium">Channel</th>
                  <th className="py-2 px-3 font-medium">Detail</th>
                  <th className="py-2 pl-3 font-medium text-right">Status</th>
                </tr>
              </thead>
              <tbody>
                {data.notif_logs.map((log) => (
                  <tr key={log.id} className="border-b border-[var(--border-subtle)]/60">
                    <td className="py-2 pr-3 font-mono-tech text-[11px]">{formatTimestamp(log.created_at)}</td>
                    <td className="py-2 px-3 font-mono-tech">{log.event_type}</td>
                    <td className="py-2 px-3 font-mono-tech text-[var(--text-secondary)]">{log.channel_type}</td>
                    <td className="py-2 px-3 text-[var(--text-secondary)]">{log.detail || log.title}</td>
                    <td className="py-2 pl-3 text-right">
                      <StatusBadge status={log.status} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>

      <Panel>
        <PanelHeader
          title="CI/CD Deploy Correlation Webhook & OpenTelemetry Prometheus"
          subtitle="Connect GitHub Actions or Vercel deploy hooks to correlate token/cost regressions with release SHAs."
        />
        <div className="flex items-center gap-2 text-[12px] text-[var(--status-healthy)] mb-2">
          <ShieldCheck className="w-4 h-4" /> HMAC-SHA256 verification supported via `x-hub-signature-256` / `x-guardian-signature`
        </div>
        <pre className="rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] p-3 font-mono-tech text-[11.5px] overflow-x-auto">
          {`POST /webhooks/deploy\nContent-Type: application/json\n\n{\n  "project": "Support-Bot",\n  "deploy_sha": "a4f91e",\n  "commit_message": "Optimize refund prompt window",\n  "author": "ci-bot"\n}`}
        </pre>
      </Panel>
    </div>
  );
};
