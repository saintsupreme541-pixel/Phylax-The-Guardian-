import React, { Suspense, lazy, useCallback, useEffect, useMemo, useState } from "react";
import { QueryClient, QueryClientProvider, useQuery, useQueryClient } from "@tanstack/react-query";
import type {
  AuthConfig,
  AuthSessionResponse,
  AuthUser,
  DateRangeKey,
  NavPageId,
  RequestRecord,
  ThemeMode,
} from "./types/guardian";
import { api, getStoredToken, setStoredToken } from "./lib/api";
import { filterHistory } from "./lib/format";
import { ToastProvider, useToast } from "./components/ui/ToastProvider";
import { ConfirmModal } from "./components/ui/ConfirmModal";
import { DashboardSkeleton, Panel } from "./components/ui/Primitives";
import { AuthScreen } from "./components/shell/AuthScreen";
import { AppShell } from "./components/shell/AppShell";
import { CommandPalette } from "./components/shell/CommandPalette";
import { RequestDrawer } from "./components/shell/RequestDrawer";
import { OverviewPage } from "./pages/OverviewPage";

const LiveMonitorPage = lazy(() => import("./pages/LiveMonitorPage").then((m) => ({ default: m.LiveMonitorPage })));
const CostIntelligencePage = lazy(() =>
  import("./pages/CostIntelligencePage").then((m) => ({ default: m.CostIntelligencePage })),
);
const AgentsPage = lazy(() => import("./pages/AgentsPage").then((m) => ({ default: m.AgentsPage })));
const FirewallPage = lazy(() => import("./pages/FirewallPage").then((m) => ({ default: m.FirewallPage })));
const BudgetsPage = lazy(() => import("./pages/BudgetsPage").then((m) => ({ default: m.BudgetsPage })));
const IncidentsPage = lazy(() => import("./pages/IncidentsPage").then((m) => ({ default: m.IncidentsPage })));
const HindsightPage = lazy(() => import("./pages/HindsightPage").then((m) => ({ default: m.HindsightPage })));
const ProvidersPage = lazy(() => import("./pages/InfraPages").then((m) => ({ default: m.ProvidersPage })));
const ApiKeysPage = lazy(() => import("./pages/InfraPages").then((m) => ({ default: m.ApiKeysPage })));
const TelemetryPage = lazy(() => import("./pages/InfraPages").then((m) => ({ default: m.TelemetryPage })));
const IntegrationsPage = lazy(() => import("./pages/InfraPages").then((m) => ({ default: m.IntegrationsPage })));
const ReportsPage = lazy(() => import("./pages/AdminPages").then((m) => ({ default: m.ReportsPage })));
const AuditLogsPage = lazy(() => import("./pages/AdminPages").then((m) => ({ default: m.AuditLogsPage })));
const SettingsPage = lazy(() => import("./pages/AdminPages").then((m) => ({ default: m.SettingsPage })));

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 4000,
      refetchOnWindowFocus: false,
      retry: 1,
    },
  },
});

function readPref<T extends string>(key: string, fallback: T): T {
  try {
    return (window.localStorage.getItem(key) as T) || fallback;
  } catch {
    return fallback;
  }
}

function writePref(key: string, value: string): void {
  try {
    window.localStorage.setItem(key, value);
  } catch {
    // ignore storage errors
  }
}

const WorkspaceRoot: React.FC = () => {
  const qc = useQueryClient();
  const { notify } = useToast();

  const [theme, setTheme] = useState<ThemeMode>(() => readPref<ThemeMode>("phylax_theme", "dark"));
  const [activePage, setActivePage] = useState<NavPageId>(() => {
    const hash = window.location.hash.replace(/^#/, "") as NavPageId;
    return hash || "overview";
  });
  const [orgFilter, setOrgFilter] = useState<string>(() => readPref("phylax_org", "all"));
  const [projectFilter, setProjectFilter] = useState<string>(() => readPref("phylax_project", "all"));
  const [dateRange, setDateRange] = useState<DateRangeKey>(() => readPref<DateRangeKey>("phylax_range", "all"));
  const [autoRefresh, setAutoRefresh] = useState<boolean>(false);
  const [paletteOpen, setPaletteOpen] = useState<boolean>(false);
  const [selectedRequest, setSelectedRequest] = useState<RequestRecord | null>(null);

  const [authState, setAuthState] = useState<{
    checking: boolean;
    config: AuthConfig;
    user: AuthUser | null;
  }>({
    checking: true,
    config: { allow_demo_login: false, require_api_auth: true },
    user: null,
  });

  const [confirmState, setConfirmState] = useState<{
    open: boolean;
    title: string;
    description: string;
    confirmLabel: string;
    variant: "danger" | "primary";
    onConfirm: () => Promise<void>;
  } | null>(null);
  const [confirmBusy, setConfirmBusy] = useState(false);

  // Apply theme attribute to document root
  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    writePref("phylax_theme", theme);
  }, [theme]);

  // Sync URL hash for shareable filter/route navigation
  const navigate = useCallback((page: NavPageId) => {
    setActivePage(page);
    window.history.replaceState(null, "", `#${page}`);
  }, []);

  // Bootstrap authentication state
  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const cfg = await api.getAuthConfig();
        const token = getStoredToken();
        if (token) {
          try {
            const me = await api.getMe();
            if (active) setAuthState({ checking: false, config: cfg, user: me.user });
            return;
          } catch {
            setStoredToken(null);
          }
        }
        if (active) setAuthState({ checking: false, config: cfg, user: null });
      } catch {
        if (active) {
          setAuthState({
            checking: false,
            config: { allow_demo_login: true, require_api_auth: true },
            user: null,
          });
        }
      }
    })();
    return () => {
      active = false;
    };
  }, []);

  // Global keyboard shortcuts (Ctrl+K / Cmd+K for Command Palette)
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPaletteOpen((prev) => !prev);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const dashboardQuery = useQuery({
    queryKey: ["dashboard-bundle"],
    queryFn: () => api.getDashboard(500),
    enabled: Boolean(authState.user),
    refetchInterval: autoRefresh ? 5000 : false,
  });

  const invalidateDashboard = useCallback(() => {
    qc.invalidateQueries({ queryKey: ["dashboard-bundle"] });
  }, [qc]);

  const filteredHistory = useMemo(
    () =>
      filterHistory(dashboardQuery.data?.history ?? [], {
        orgId: orgFilter,
        project: projectFilter,
        range: dateRange,
      }),
    [dashboardQuery.data?.history, dateRange, orgFilter, projectFilter],
  );

  const user = authState.user;
  const role = (user?.role ?? "viewer").toLowerCase();
  const canEdit = role === "admin" || role === "engineer";
  const isAdmin = role === "admin";

  const toggleTheme = useCallback(() => setTheme((t) => (t === "dark" ? "light" : "dark")), []);

  const openGlobalKillConfirm = useCallback(() => {
    const currentlyActive = Boolean(dashboardQuery.data?.kill_switches_state.global_active);
    setConfirmState({
      open: true,
      title: currentlyActive ? "Resume Global AI Traffic?" : "Activate Global Kill Switch?",
      description: currentlyActive
        ? "Traffic will immediately resume routing through Guardian policy guardrails and providers."
        : "Every incoming chat and embedding request across all agents and models will immediately fail closed with HTTP 503 until resumed.",
      confirmLabel: currentlyActive ? "Resume Global Traffic" : "Activate Emergency Halt",
      variant: currentlyActive ? "primary" : "danger",
      onConfirm: async () => {
        await api.toggleKillSwitch({
          scope_type: "global",
          scope_value: "global",
          active: !currentlyActive,
          reason: currentlyActive
            ? "Global traffic resumed by operator"
            : "Emergency global halt confirmed via Phylax Console",
        });
        notify(currentlyActive ? "Global traffic resumed" : "Global kill switch activated", "info");
        invalidateDashboard();
      },
    });
  }, [dashboardQuery.data?.kill_switches_state.global_active, invalidateDashboard, notify]);

  if (authState.checking) {
    return (
      <div className="min-h-screen bg-[var(--bg-primary)] p-6 max-w-6xl mx-auto">
        <DashboardSkeleton />
      </div>
    );
  }

  if (!user) {
    return (
      <AuthScreen
        allowDemo={authState.config.allow_demo_login}
        theme={theme}
        onToggleTheme={toggleTheme}
        onAuthenticated={(session: AuthSessionResponse) => {
          setStoredToken(session.token);
          setAuthState((prev) => ({ ...prev, user: session.user }));
        }}
      />
    );
  }

  const data = dashboardQuery.data;

  const renderPage = () => {
    if (dashboardQuery.isLoading || !data) {
      return <DashboardSkeleton />;
    }
    if (dashboardQuery.isError) {
      return (
        <Panel>
          <p className="text-[13px] text-[var(--status-critical)]">
            Unable to load workspace telemetry. Check proxy availability and retry.
          </p>
        </Panel>
      );
    }

    switch (activePage) {
      case "overview":
        return (
          <OverviewPage
            data={data}
            filteredHistory={filteredHistory}
            theme={theme}
            onNavigate={navigate}
            onSelectRequest={setSelectedRequest}
            onTriggerGlobalKill={openGlobalKillConfirm}
            canEdit={canEdit}
          />
        );
      case "live-monitor":
        return (
          <LiveMonitorPage
            history={filteredHistory}
            autoRefresh={autoRefresh}
            onToggleAutoRefresh={() => setAutoRefresh((v) => !v)}
            onSelectRequest={setSelectedRequest}
          />
        );
      case "cost-intelligence":
        return (
          <CostIntelligencePage
            data={data}
            filteredHistory={filteredHistory}
            theme={theme}
            onSelectRequest={setSelectedRequest}
          />
        );
      case "agents":
        return (
          <AgentsPage
            data={data}
            filteredHistory={filteredHistory}
            canEdit={canEdit}
            onSetPolicy={async (agentId, mode) => {
              if (mode === "BLOCK") {
                setConfirmState({
                  open: true,
                  title: `Block all traffic for ${agentId}?`,
                  description: `Setting policy mode to BLOCK rejects requests for ${agentId} before reaching any provider.`,
                  confirmLabel: "Apply BLOCK Policy",
                  variant: "danger",
                  onConfirm: async () => {
                    await api.setAgentPolicy(agentId, mode);
                    notify(`Updated ${agentId} policy to ${mode}`, "success");
                    invalidateDashboard();
                  },
                });
                return;
              }
              await api.setAgentPolicy(agentId, mode);
              notify(`Updated ${agentId} policy to ${mode}`, "success");
              invalidateDashboard();
            }}
            onToggleAgentKill={async (agentId, active) => {
              await api.toggleKillSwitch({
                scope_type: "agent",
                scope_value: agentId,
                active,
                reason: active ? `Surgical halt on ${agentId}` : `Resumed ${agentId}`,
              });
              notify(active ? `Halted ${agentId}` : `Resumed ${agentId}`, "info");
              invalidateDashboard();
            }}
          />
        );
      case "firewall":
        return (
          <FirewallPage
            data={data}
            filteredHistory={filteredHistory}
            canEdit={canEdit}
            onTriggerGlobalKill={openGlobalKillConfirm}
            onToggleSwitch={async (scopeType, scopeValue, active) => {
              await api.toggleKillSwitch({
                scope_type: scopeType,
                scope_value: scopeValue,
                active,
                reason: active ? `Surgical ${scopeType} halt: ${scopeValue}` : `Resumed ${scopeValue}`,
              });
              notify(active ? `Halted ${scopeValue}` : `Resumed ${scopeValue}`, "info");
              invalidateDashboard();
            }}
            onRunSimulation={async (scenario) => {
              const res = await api.runSimulation(scenario);
              notify(`Simulation '${res.scenario}' completed (${res.results.length} request(s))`, "success");
              invalidateDashboard();
            }}
          />
        );
      case "budgets":
        return (
          <BudgetsPage
            data={data}
            canEdit={canEdit}
            onSaveGuardrails={async (budgets, maxSteps) => {
              await api.saveGuardrails(budgets, maxSteps);
              notify("Budget guardrails saved", "success");
              invalidateDashboard();
            }}
          />
        );
      case "incidents":
        return (
          <IncidentsPage
            data={data}
            canEdit={canEdit}
            onVerifyIncident={async (id, policy, fixNote) => {
              const res = await api.verifyIncident(id, { policy, fix_note: fixNote });
              notify(`Incident verified and retained in ${res.stored_in}`, "success");
              invalidateDashboard();
            }}
            onDismissIncident={async (id) => {
              await api.dismissIncident(id);
              notify("Incident dismissed", "info");
              invalidateDashboard();
            }}
          />
        );
      case "hindsight":
        return <HindsightPage data={data} />;
      case "providers":
        return (
          <ProvidersPage
            data={data}
            isAdmin={isAdmin}
            canEdit={canEdit}
            onSaveSecret={async (provider, apiKey) => {
              await api.setProviderSecret(provider, apiKey);
              notify(`Encrypted ${provider} API key saved to vault`, "success");
              invalidateDashboard();
            }}
            onDeleteSecret={(provider) => {
              setConfirmState({
                open: true,
                title: `Remove ${provider} vault credential?`,
                description: `Stored ciphertext for ${provider} will be deleted permanently.`,
                confirmLabel: "Remove Credential",
                variant: "danger",
                onConfirm: async () => {
                  await api.deleteProviderSecret(provider);
                  notify(`Removed ${provider} credential`, "info");
                  invalidateDashboard();
                },
              });
            }}
            onTestGroq={async (prompt, project, agentId) => {
              const res = await api.testGroq(prompt, project, agentId);
              invalidateDashboard();
              return res.result;
            }}
          />
        );
      case "api-keys":
        return (
          <ApiKeysPage
            data={data}
            canEdit={canEdit}
            isAdmin={isAdmin}
            onCreateKey={async (payload) => {
              const created = await api.createKey(payload);
              notify(`Issued gateway key '${created.name}'`, "success");
              invalidateDashboard();
              return created;
            }}
            onRevokeKey={(keyId) => {
              setConfirmState({
                open: true,
                title: "Revoke gateway API key?",
                description: "Agents authenticating with this key will immediately fail authorization.",
                confirmLabel: "Revoke Key",
                variant: "danger",
                onConfirm: async () => {
                  await api.revokeKey(keyId);
                  notify("Gateway key revoked", "info");
                  invalidateDashboard();
                },
              });
            }}
          />
        );
      case "ledger":
        return (
          <TelemetryPage
            data={data}
            filteredHistory={filteredHistory}
            onSelectRequest={setSelectedRequest}
          />
        );
      case "integrations":
        return (
          <IntegrationsPage
            data={data}
            canEdit={canEdit}
            isAdmin={isAdmin}
            onCreateChannel={async (payload) => {
              await api.createNotifChannel(payload);
              notify("Notification channel configured", "success");
              invalidateDashboard();
            }}
            onDeleteChannel={async (id) => {
              await api.deleteNotifChannel(id);
              notify("Notification channel removed", "info");
              invalidateDashboard();
            }}
            onTestAlert={async () => {
              const res = await api.testNotif("Phylax Test Alert", "Control layer check");
              notify(`Dispatched ${res.deliveries.length} test notification(s)`, "success");
              invalidateDashboard();
            }}
          />
        );
      case "reports":
        return <ReportsPage data={data} filteredHistory={filteredHistory} isAdmin={isAdmin} />;
      case "audit-logs":
        return <AuditLogsPage data={data} />;
      case "settings":
        return (
          <SettingsPage
            data={data}
            user={user}
            theme={theme}
            onToggleTheme={toggleTheme}
            onCreateOrg={async (payload) => {
              await api.createOrg(payload);
              notify(`Created organization '${payload.slug}'`, "success");
              invalidateDashboard();
            }}
            onTriggerResetDemo={() => {
              setConfirmState({
                open: true,
                title: "Reset workspace to default baseline?",
                description: "All recorded telemetry, incidents, custom budgets, and local memory will be restored to initial defaults.",
                confirmLabel: "Reset Workspace",
                variant: "danger",
                onConfirm: async () => {
                  await api.resetDemo();
                  notify("Workspace reset to defaults", "info");
                  invalidateDashboard();
                },
              });
            }}
          />
        );
    }
  };

  return (
    <>
      <AppShell
        user={user}
        data={data}
        activePage={activePage}
        onNavigate={navigate}
        orgFilter={orgFilter}
        onOrgChange={(v) => {
          setOrgFilter(v);
          writePref("phylax_org", v);
        }}
        projectFilter={projectFilter}
        onProjectChange={(v) => {
          setProjectFilter(v);
          writePref("phylax_project", v);
        }}
        dateRange={dateRange}
        onDateRangeChange={(v) => {
          setDateRange(v);
          writePref("phylax_range", v);
        }}
        theme={theme}
        onToggleTheme={toggleTheme}
        autoRefresh={autoRefresh}
        onToggleAutoRefresh={() => setAutoRefresh((v) => !v)}
        onOpenPalette={() => setPaletteOpen(true)}
        onRefresh={() => invalidateDashboard()}
        refreshing={dashboardQuery.isFetching}
        onSignOut={async () => {
          try {
            await api.logout();
          } catch {
            // ignore network failure during logout
          }
          setStoredToken(null);
          setAuthState((prev) => ({ ...prev, user: null }));
        }}
        onTriggerGlobalKill={openGlobalKillConfirm}
      >
        <Suspense fallback={<DashboardSkeleton />}>{renderPage()}</Suspense>
      </AppShell>

      <CommandPalette
        open={paletteOpen}
        onClose={() => setPaletteOpen(false)}
        onNavigate={navigate}
        data={data}
        theme={theme}
        onToggleTheme={toggleTheme}
        onRefresh={invalidateDashboard}
        onTriggerKillModal={openGlobalKillConfirm}
        onRunQuickSim={async () => {
          const res = await api.runSimulation("normal");
          notify(`Dispatched ${res.results.length} normal simulation requests`, "success");
          invalidateDashboard();
        }}
        canEdit={canEdit}
      />

      <RequestDrawer
        request={selectedRequest}
        onClose={() => setSelectedRequest(null)}
        canEdit={canEdit}
        onSetOutcome={async (reqId, outcome) => {
          await api.setRequestOutcome(reqId, outcome);
          setSelectedRequest((prev) => (prev && prev.id === reqId ? { ...prev, task_outcome: outcome } : prev));
          notify(`Recorded outcome '${outcome}'`, "success");
          invalidateDashboard();
        }}
      />

      <ConfirmModal
        open={Boolean(confirmState?.open)}
        title={confirmState?.title ?? ""}
        description={confirmState?.description ?? ""}
        confirmLabel={confirmState?.confirmLabel ?? "Confirm"}
        variant={confirmState?.variant ?? "danger"}
        busy={confirmBusy}
        onCancel={() => setConfirmState(null)}
        onConfirm={async () => {
          if (!confirmState) return;
          setConfirmBusy(true);
          try {
            await confirmState.onConfirm();
            setConfirmState(null);
          } catch (err) {
            notify(err instanceof Error ? err.message : "Action failed", "error");
          } finally {
            setConfirmBusy(false);
          }
        }}
      />
    </>
  );
};

class ErrorBoundary extends React.Component<
  { children: React.ReactNode },
  { hasError: boolean; message: string }
> {
  constructor(props: { children: React.ReactNode }) {
    super(props);
    this.state = { hasError: false, message: "" };
  }
  static getDerivedStateFromError(err: Error) {
    return { hasError: true, message: err.message };
  }
  render() {
    if (this.state.hasError) {
      return (
        <div className="min-h-screen bg-[var(--bg-primary)] text-[var(--text-primary)] p-8 flex items-center justify-center">
          <div className="max-w-md rounded-[8px] border border-[var(--status-critical)]/40 bg-[var(--bg-secondary)] p-6">
            <h1 className="text-[16px] font-semibold">Workspace failed to render</h1>
            <p className="mt-2 text-[13px] text-[var(--text-secondary)]">{this.state.message}</p>
            <button
              type="button"
              onClick={() => window.location.reload()}
              className="mt-4 h-8 px-3 rounded-[6px] bg-[var(--accent-primary)] text-white text-[13px] cursor-pointer"
            >
              Reload Console
            </button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}

export function App() {
  return (
    <ErrorBoundary>
      <QueryClientProvider client={queryClient}>
        <ToastProvider>
          <WorkspaceRoot />
        </ToastProvider>
      </QueryClientProvider>
    </ErrorBoundary>
  );
}

export default App;
