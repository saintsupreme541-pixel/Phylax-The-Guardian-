import React, { useState } from "react";
import clsx from "clsx";
import {
  Bell,
  Building2,
  ChevronRight,
  FolderKanban,
  LogOut,
  Menu,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  RefreshCw,
  Search,
  ShieldAlert,
  Sun,
  X,
} from "lucide-react";
import type {
  AuthUser,
  DashboardBundle,
  DateRangeKey,
  NavPageId,
  ThemeMode,
} from "../../types/guardian";
import { NAV_GROUPS, findNavItem } from "./navigation";
import { BrandMark } from "../ui/BrandMark";
import { StatusBadge } from "../ui/Primitives";
import { formatRelativeTime } from "../../lib/format";

interface AppShellProps {
  user: AuthUser;
  data?: DashboardBundle;
  activePage: NavPageId;
  onNavigate: (page: NavPageId) => void;
  orgFilter: string;
  onOrgChange: (orgId: string) => void;
  projectFilter: string;
  onProjectChange: (project: string) => void;
  dateRange: DateRangeKey;
  onDateRangeChange: (range: DateRangeKey) => void;
  theme: ThemeMode;
  onToggleTheme: () => void;
  autoRefresh: boolean;
  onToggleAutoRefresh: () => void;
  onOpenPalette: () => void;
  onRefresh: () => void;
  refreshing: boolean;
  onSignOut: () => void;
  onTriggerGlobalKill: () => void;
  children: React.ReactNode;
}

export const AppShell: React.FC<AppShellProps> = ({
  user,
  data,
  activePage,
  onNavigate,
  orgFilter,
  onOrgChange,
  projectFilter,
  onProjectChange,
  dateRange,
  onDateRangeChange,
  theme,
  onToggleTheme,
  autoRefresh,
  onToggleAutoRefresh,
  onOpenPalette,
  onRefresh,
  refreshing,
  onSignOut,
  onTriggerGlobalKill,
  children,
}) => {
  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [notifOpen, setNotifOpen] = useState(false);
  const [profileOpen, setProfileOpen] = useState(false);

  const currentNav = findNavItem(activePage);
  const openIncidentsCount = (data?.incidents ?? []).filter((i) => i.status === "OPEN").length;
  const globalKilled = Boolean(data?.kill_switches_state?.global_active);
  const projects = Object.keys(data?.policies_state?.budgets ?? {});
  const orgs = data?.orgs ?? [];
  const hindsightConnected = Boolean(data?.health?.memory?.connected);
  const mockUpstream = Boolean(data?.health?.mock_upstream);
  const notifLogs = data?.notif_logs ?? [];

  const initials = (user.full_name || user.email || "U")
    .split(/\s+/)
    .slice(0, 2)
    .map((p) => p[0]?.toUpperCase() ?? "")
    .join("");

  const renderSidebarContent = (isMobile: boolean) => (
    <div className="flex flex-col h-full bg-[var(--bg-secondary)] border-r border-[var(--border-subtle)] select-none">
      {/* Brand Row */}
      <div className="h-14 flex items-center justify-between px-3.5 border-b border-[var(--border-subtle)] shrink-0">
        <button
          type="button"
          onClick={() => {
            onNavigate("overview");
            if (isMobile) setMobileOpen(false);
          }}
          className="flex items-center gap-2.5 min-w-0 cursor-pointer text-left"
        >
          <BrandMark size={26} />
          {(!collapsed || isMobile) && (
            <div className="min-w-0">
              <div className="text-[13.5px] font-semibold tracking-[-0.01em] text-[var(--text-primary)] truncate">
                Phylax
              </div>
              <div className="text-[11px] text-[var(--text-muted)] truncate">AI Cost Guardian</div>
            </div>
          )}
        </button>
        {isMobile ? (
          <button
            type="button"
            onClick={() => setMobileOpen(false)}
            className="p-1.5 rounded-[6px] text-[var(--text-secondary)] hover:bg-[var(--bg-elevated)] cursor-pointer"
            aria-label="Close navigation drawer"
          >
            <X className="w-4 h-4" />
          </button>
        ) : (
          <button
            type="button"
            onClick={() => setCollapsed((c) => !c)}
            className="p-1.5 rounded-[6px] text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-elevated)] cursor-pointer"
            aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          >
            {collapsed ? <PanelLeftOpen className="w-4 h-4" /> : <PanelLeftClose className="w-4 h-4" />}
          </button>
        )}
      </div>

      {/* Tenant & Project Switchers */}
      {(!collapsed || isMobile) && (
        <div className="px-3 py-3 border-b border-[var(--border-subtle)] space-y-2 shrink-0">
          <div className="flex items-center gap-2 rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] px-2.5 h-8">
            <Building2 className="w-3.5 h-3.5 text-[var(--text-muted)] shrink-0" />
            <select
              aria-label="Filter by organization"
              value={orgFilter}
              onChange={(e) => onOrgChange(e.target.value)}
              className="w-full bg-transparent text-[12px] text-[var(--text-primary)] focus:outline-none cursor-pointer"
            >
              <option value="all">All Organizations</option>
              {orgs.map((o) => (
                <option key={o.id} value={o.id}>
                  {o.name}
                </option>
              ))}
            </select>
          </div>

          <div className="flex items-center gap-2 rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] px-2.5 h-8">
            <FolderKanban className="w-3.5 h-3.5 text-[var(--text-muted)] shrink-0" />
            <select
              aria-label="Filter by project"
              value={projectFilter}
              onChange={(e) => onProjectChange(e.target.value)}
              className="w-full bg-transparent text-[12px] text-[var(--text-primary)] focus:outline-none cursor-pointer"
            >
              <option value="all">All Projects</option>
              {projects.map((p) => (
                <option key={p} value={p}>
                  {p}
                </option>
              ))}
            </select>
          </div>
        </div>
      )}

      {/* Navigation Groups */}
      <nav aria-label="Main navigation" className="flex-1 overflow-y-auto px-2.5 py-3 space-y-4">
        {NAV_GROUPS.map((group) => (
          <div key={group.title}>
            {(!collapsed || isMobile) && (
              <div className="px-2 pb-1.5 text-[11px] font-medium text-[var(--text-muted)]">
                {group.title}
              </div>
            )}
            <div className="space-y-0.5">
              {group.items.map((item) => {
                const Icon = item.icon;
                const active = activePage === item.id;
                const showBadge = item.id === "incidents" && openIncidentsCount > 0;
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => {
                      onNavigate(item.id);
                      if (isMobile) setMobileOpen(false);
                    }}
                    title={collapsed && !isMobile ? item.label : undefined}
                    aria-current={active ? "page" : undefined}
                    className={clsx(
                      "tr-hover w-full flex items-center justify-between gap-2 rounded-[6px] px-2.5 h-8 text-[13px] cursor-pointer",
                      active
                        ? "bg-[var(--accent-soft)] text-[var(--text-primary)] font-medium border border-[var(--accent-primary)]/30"
                        : "text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-elevated)] border border-transparent",
                      collapsed && !isMobile && "justify-center px-0",
                    )}
                  >
                    <span className="flex items-center gap-2.5 min-w-0">
                      <Icon
                        className={clsx(
                          "w-4 h-4 shrink-0",
                          active ? "text-[var(--accent-primary)]" : "text-[var(--text-secondary)]",
                        )}
                      />
                      {(!collapsed || isMobile) && <span className="truncate">{item.label}</span>}
                    </span>
                    {showBadge && (!collapsed || isMobile) && (
                      <span className="font-mono-tech text-[10.5px] px-1.5 py-0.2 rounded-[4px] bg-[var(--status-critical-soft)] text-[var(--status-critical)] border border-[var(--status-critical)]/30">
                        {openIncidentsCount}
                      </span>
                    )}
                  </button>
                );
              })}
            </div>
          </div>
        ))}
      </nav>

      {/* Bottom Protection & Hindsight Status Footer */}
      {(!collapsed || isMobile) && (
        <div className="p-3 border-t border-[var(--border-subtle)] space-y-2 shrink-0 text-[11.5px]">
          <div className="flex items-center justify-between">
            <span className="text-[var(--text-secondary)]">Hindsight</span>
            <span className="flex items-center gap-1.5 font-medium text-[var(--text-primary)]">
              <span
                className={clsx(
                  "w-2 h-2 rounded-full",
                  hindsightConnected ? "bg-[var(--status-healthy)]" : "bg-[var(--status-warning)]",
                )}
              />
              {hindsightConnected ? "Connected" : "Local Fallback"}
            </span>
          </div>
          <div className="flex items-center justify-between text-[var(--text-muted)]">
            <span>Database</span>
            <span className="font-mono-tech">{data?.health?.db?.backend ?? "sqlite"}</span>
          </div>
        </div>
      )}
    </div>
  );

  return (
    <div className="min-h-screen flex bg-[var(--bg-primary)] text-[var(--text-primary)]">
      {/* Desktop Sidebar */}
      <aside
        className={clsx(
          "hidden lg:block shrink-0 sticky top-0 h-screen transition-[width] duration-150",
          collapsed ? "w-[64px]" : "w-[244px]",
        )}
      >
        {renderSidebarContent(false)}
      </aside>

      {/* Mobile Sidebar Drawer */}
      {mobileOpen && (
        <div
          className="fixed inset-0 z-50 lg:hidden flex bg-[var(--bg-scrim)]"
          onClick={(e) => {
            if (e.target === e.currentTarget) setMobileOpen(false);
          }}
        >
          <aside className="w-[260px] h-full">{renderSidebarContent(true)}</aside>
        </div>
      )}

      {/* Main Content Area */}
      <div className="flex-1 min-w-0 flex flex-col">
        {/* Global Header */}
        <header className="sticky top-0 z-30 h-14 border-b border-[var(--border-subtle)] bg-[var(--bg-secondary)]/95 backdrop-blur-xs px-3 sm:px-6 flex items-center justify-between gap-2 sm:gap-3">
          {/* Left: Mobile Menu + Breadcrumbs */}
          <div className="flex items-center gap-2 sm:gap-2.5 min-w-0">
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              className="lg:hidden p-1.5 rounded-[6px] text-[var(--text-secondary)] hover:bg-[var(--bg-elevated)] cursor-pointer shrink-0"
              aria-label="Open navigation menu"
            >
              <Menu className="w-4 h-4" />
            </button>
            <nav aria-label="Breadcrumb" className="flex items-center gap-1.5 text-[12.5px] min-w-0">
              <span className="hidden sm:inline text-[var(--text-muted)]">{currentNav.group}</span>
              <ChevronRight className="hidden sm:inline w-3.5 h-3.5 text-[var(--text-muted)]" />
              <h1 className="text-[13.5px] sm:text-[14px] font-semibold text-[var(--text-primary)] whitespace-nowrap">
                {currentNav.label}
              </h1>
            </nav>
          </div>

          {/* Center/Right Controls */}
          <div className="flex items-center gap-1.5 sm:gap-2 shrink-0">
            {/* Global Search / Command Palette Trigger */}
            <button
              type="button"
              onClick={onOpenPalette}
              className="tr-hover hidden md:flex items-center justify-between gap-3 h-8 w-56 px-2.5 rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] text-[12px] text-[var(--text-secondary)] hover:border-[var(--border-strong)] cursor-pointer"
              aria-label="Open command palette (Ctrl+K)"
            >
              <span className="flex items-center gap-1.5">
                <Search className="w-3.5 h-3.5 text-[var(--text-muted)]" />
                <span>Search or command…</span>
              </span>
              <kbd className="font-mono-tech text-[10.5px] px-1.5 py-0.2 rounded-[4px] border border-[var(--border-subtle)] text-[var(--text-muted)]">
                Ctrl K
              </kbd>
            </button>

            <button
              type="button"
              onClick={onOpenPalette}
              className="md:hidden p-1.5 rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] text-[var(--text-secondary)] cursor-pointer"
              aria-label="Search commands"
            >
              <Search className="w-4 h-4" />
            </button>

            {/* Environment Indicator */}
            <div
              className="hidden xl:flex items-center gap-1.5 h-8 px-2.5 rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] text-[11.5px]"
              title={
                mockUpstream
                  ? "MOCK_UPSTREAM enabled — responses simulated without external provider billing unless Groq key is called"
                  : "Live provider proxy forwarding enabled"
              }
            >
              <span
                className={clsx(
                  "w-1.5 h-1.5 rounded-full",
                  mockUpstream ? "bg-[var(--status-info)]" : "bg-[var(--status-healthy)]",
                )}
              />
              <span className="text-[var(--text-secondary)]">
                {mockUpstream ? "Sandbox Mode" : "Live Proxy"}
              </span>
            </div>

            {/* Date Range Selector */}
            <select
              aria-label="Select time window"
              value={dateRange}
              onChange={(e) => onDateRangeChange(e.target.value as DateRangeKey)}
              className="h-8 px-2 rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] text-[12px] text-[var(--text-primary)] cursor-pointer"
            >
              <option value="15m">15m</option>
              <option value="1h">1h</option>
              <option value="24h">24h</option>
              <option value="7d">7d</option>
              <option value="all">All</option>
            </select>

            {/* Auto-Refresh & Manual Refresh */}
            <button
              type="button"
              onClick={onToggleAutoRefresh}
              className={clsx(
                "tr-hover hidden sm:inline-flex items-center gap-1.5 h-8 px-2.5 rounded-[6px] border text-[12px] cursor-pointer",
                autoRefresh
                  ? "border-[var(--status-healthy)]/40 bg-[var(--status-healthy-soft)] text-[var(--status-healthy)]"
                  : "border-[var(--border-subtle)] bg-[var(--bg-primary)] text-[var(--text-secondary)]",
              )}
              title="Toggle 5-second live polling"
            >
              <span
                className={clsx(
                  "w-1.5 h-1.5 rounded-full",
                  autoRefresh ? "bg-[var(--status-healthy)] protection-pulse" : "bg-[var(--text-muted)]",
                )}
              />
              <span>Live</span>
            </button>

            <button
              type="button"
              onClick={onRefresh}
              className="tr-hover hidden sm:inline-flex h-8 w-8 items-center justify-center rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] cursor-pointer"
              aria-label="Refresh telemetry"
              title="Refresh telemetry"
            >
              <RefreshCw className={clsx("w-3.5 h-3.5", refreshing && "animate-spin")} />
            </button>

            {/* Notifications Popover */}
            <div className="relative">
              <button
                type="button"
                onClick={() => {
                  setNotifOpen((o) => !o);
                  setProfileOpen(false);
                }}
                className="tr-hover relative h-8 w-8 inline-flex items-center justify-center rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] cursor-pointer"
                aria-label="View notifications"
              >
                <Bell className="w-3.5 h-3.5" />
                {openIncidentsCount > 0 && (
                  <span className="absolute -top-0.5 -right-0.5 w-2 h-2 rounded-full bg-[var(--status-critical)]" />
                )}
              </button>
              {notifOpen && (
                <div className="tr-modal absolute right-0 mt-2 w-80 rounded-[8px] border border-[var(--border-strong)] bg-[var(--bg-secondary)] shadow-[var(--shadow-elevated)] p-3 z-40">
                  <div className="flex items-center justify-between mb-2">
                    <span className="text-[12.5px] font-semibold">Alert & Incident Activity</span>
                    <button
                      type="button"
                      onClick={() => {
                        setNotifOpen(false);
                        onNavigate("integrations");
                      }}
                      className="text-[11.5px] text-[var(--accent-primary)] hover:underline cursor-pointer"
                    >
                      Channels
                    </button>
                  </div>
                  {notifLogs.length === 0 ? (
                    <p className="text-[12px] text-[var(--text-secondary)] py-3">
                      No alert deliveries recorded yet.
                    </p>
                  ) : (
                    <div className="space-y-2 max-h-60 overflow-y-auto">
                      {notifLogs.slice(0, 6).map((log) => (
                        <div
                          key={log.id}
                          className="rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] p-2 text-[11.5px]"
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-medium text-[var(--text-primary)] truncate">{log.event_type}</span>
                            <StatusBadge status={log.status} />
                          </div>
                          <div className="mt-1 text-[var(--text-secondary)] truncate">{log.detail || log.title}</div>
                          <div className="mt-0.5 font-mono-tech text-[10.5px] text-[var(--text-muted)]">
                            {formatRelativeTime(log.created_at)}
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>

            {/* Theme Toggle */}
            <button
              type="button"
              onClick={onToggleTheme}
              className="tr-hover h-8 w-8 inline-flex items-center justify-center rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] cursor-pointer"
              aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}
              title={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}
            >
              {theme === "dark" ? <Sun className="w-3.5 h-3.5" /> : <Moon className="w-3.5 h-3.5" />}
            </button>

            {/* User Profile */}
            <div className="relative">
              <button
                type="button"
                onClick={() => {
                  setProfileOpen((o) => !o);
                  setNotifOpen(false);
                }}
                className="tr-hover flex items-center gap-2 h-8 pl-1.5 pr-2.5 rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] hover:border-[var(--border-strong)] cursor-pointer"
                aria-label="Account menu"
              >
                <span className="w-5 h-5 rounded-[4px] bg-[var(--accent-soft)] text-[var(--accent-primary)] font-semibold text-[11px] inline-flex items-center justify-center">
                  {initials || "U"}
                </span>
                <span className="hidden sm:inline text-[12px] font-medium max-w-[110px] truncate">
                  {user.full_name || user.email}
                </span>
              </button>
              {profileOpen && (
                <div className="tr-modal absolute right-0 mt-2 w-60 rounded-[8px] border border-[var(--border-strong)] bg-[var(--bg-secondary)] shadow-[var(--shadow-elevated)] p-3 z-40">
                  <div className="pb-2.5 border-b border-[var(--border-subtle)]">
                    <div className="text-[13px] font-semibold text-[var(--text-primary)] truncate">
                      {user.full_name}
                    </div>
                    <div className="text-[11.5px] text-[var(--text-secondary)] truncate">{user.email}</div>
                    <div className="mt-1.5">
                      <StatusBadge status={user.role} />
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      setProfileOpen(false);
                      onSignOut();
                    }}
                    className="tr-hover mt-2 w-full flex items-center gap-2 px-2 py-1.5 rounded-[6px] text-[12.5px] text-[var(--status-critical)] hover:bg-[var(--status-critical-soft)] cursor-pointer"
                  >
                    <LogOut className="w-3.5 h-3.5" />
                    <span>Sign out</span>
                  </button>
                </div>
              )}
            </div>
          </div>
        </header>

        {/* Active Global Kill Switch Operational Alert Bar */}
        {globalKilled && (
          <div className="border-b border-[var(--status-critical)]/40 bg-[var(--status-critical-soft)] px-4 sm:px-6 py-2 flex flex-wrap items-center justify-between gap-2 text-[12.5px]">
            <div className="flex items-center gap-2 text-[var(--status-critical)] font-medium">
              <ShieldAlert className="w-4 h-4 shrink-0" />
              <span>Global Kill Switch is ACTIVE — all incoming AI traffic is halted (HTTP 503) before provider execution.</span>
            </div>
            {(user.role === "admin" || user.role === "engineer") && (
              <button
                type="button"
                onClick={onTriggerGlobalKill}
                className="font-medium underline text-[var(--text-primary)] cursor-pointer"
              >
                Manage emergency halt
              </button>
            )}
          </div>
        )}

        {/* Workspace Canvas */}
        <main className="flex-1 px-4 sm:px-6 py-5 max-w-[1680px] w-full mx-auto">{children}</main>
      </div>
    </div>
  );
};
