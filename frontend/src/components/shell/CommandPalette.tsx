import React, { useEffect, useMemo, useRef, useState } from "react";
import { ArrowRight, Bot, AlertTriangle, Moon, Play, RefreshCw, Search, ShieldAlert, Sun } from "lucide-react";
import clsx from "clsx";
import type { DashboardBundle, NavPageId, ThemeMode } from "../../types/guardian";
import { ALL_NAV_ITEMS } from "./navigation";
import { formatUsd } from "../../lib/format";

interface PaletteAction {
  id: string;
  section: string;
  label: string;
  meta?: string;
  icon: React.ReactNode;
  run: () => void;
}

interface CommandPaletteProps {
  open: boolean;
  onClose: () => void;
  onNavigate: (page: NavPageId) => void;
  data?: DashboardBundle;
  theme: ThemeMode;
  onToggleTheme: () => void;
  onRefresh: () => void;
  onTriggerKillModal: () => void;
  onRunQuickSim: () => void;
  canEdit: boolean;
}

export const CommandPalette: React.FC<CommandPaletteProps> = ({
  open,
  onClose,
  onNavigate,
  data,
  theme,
  onToggleTheme,
  onRefresh,
  onTriggerKillModal,
  onRunQuickSim,
  canEdit,
}) => {
  const [query, setQuery] = useState("");
  const [activeIdx, setActiveIdx] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!open) return;
    setQuery("");
    setActiveIdx(0);
    window.setTimeout(() => inputRef.current?.focus(), 10);
  }, [open]);

  const actions = useMemo<PaletteAction[]>(() => {
    const items: PaletteAction[] = [];

    for (const nav of ALL_NAV_ITEMS) {
      const Icon = nav.icon;
      items.push({
        id: `nav-${nav.id}`,
        section: nav.group,
        label: nav.label,
        meta: nav.shortcut,
        icon: <Icon className="w-4 h-4 text-[var(--text-secondary)]" />,
        run: () => {
          onNavigate(nav.id);
          onClose();
        },
      });
    }

    if (canEdit) {
      items.push({
        id: "act-kill",
        section: "Emergency Actions",
        label: data?.kill_switches_state.global_active ? "Resume Global AI Traffic" : "Activate Global Kill Switch",
        meta: "Ctrl+Shift+K",
        icon: <ShieldAlert className="w-4 h-4 text-[var(--status-critical)]" />,
        run: () => {
          onClose();
          onTriggerKillModal();
        },
      });
      items.push({
        id: "act-sim",
        section: "Simulation",
        label: "Send 5 Normal Requests Through Proxy",
        meta: "Simulator",
        icon: <Play className="w-4 h-4 text-[var(--status-healthy)]" />,
        run: () => {
          onClose();
          onRunQuickSim();
        },
      });
    }

    items.push({
      id: "act-refresh",
      section: "Workspace Controls",
      label: "Refresh Live Telemetry",
      meta: "R",
      icon: <RefreshCw className="w-4 h-4 text-[var(--text-secondary)]" />,
      run: () => {
        onRefresh();
        onClose();
      },
    });
    items.push({
      id: "act-theme",
      section: "Preferences",
      label: `Switch to ${theme === "dark" ? "Light" : "Dark"} Theme`,
      meta: "Theme",
      icon: theme === "dark" ? <Sun className="w-4 h-4" /> : <Moon className="w-4 h-4" />,
      run: () => {
        onToggleTheme();
        onClose();
      },
    });

    for (const outcome of (data?.outcomes ?? []).slice(0, 6)) {
      items.push({
        id: `agent-${outcome.agent_id}`,
        section: "Agents",
        label: `Inspect Agent: ${outcome.agent_id}`,
        meta: `${outcome.total_requests} req · ${formatUsd(outcome.total_spend_usd)}`,
        icon: <Bot className="w-4 h-4 text-[var(--accent-primary)]" />,
        run: () => {
          onNavigate("agents");
          onClose();
        },
      });
    }

    for (const inc of (data?.incidents ?? []).filter((i) => i.status === "OPEN").slice(0, 4)) {
      items.push({
        id: `inc-${inc.id}`,
        section: "Open Incidents",
        label: `${inc.incident_type} · ${inc.agent_id}`,
        meta: inc.project,
        icon: <AlertTriangle className="w-4 h-4 text-[var(--status-warning)]" />,
        run: () => {
          onNavigate("incidents");
          onClose();
        },
      });
    }

    return items;
  }, [canEdit, data, onClose, onNavigate, onRefresh, onRunQuickSim, onToggleTheme, onTriggerKillModal, theme]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return actions.slice(0, 14);
    return actions
      .filter((a) => `${a.section} ${a.label} ${a.meta ?? ""}`.toLowerCase().includes(q))
      .slice(0, 14);
  }, [actions, query]);

  useEffect(() => {
    if (activeIdx >= filtered.length) setActiveIdx(0);
  }, [filtered.length, activeIdx]);

  if (!open) return null;

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setActiveIdx((idx) => (filtered.length ? (idx + 1) % filtered.length : 0));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActiveIdx((idx) => (filtered.length ? (idx - 1 + filtered.length) % filtered.length : 0));
    } else if (e.key === "Enter" && filtered[activeIdx]) {
      e.preventDefault();
      filtered[activeIdx].run();
    } else if (e.key === "Escape") {
      e.preventDefault();
      onClose();
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center pt-[12vh] px-4 bg-[var(--bg-scrim)]"
      role="dialog"
      aria-modal="true"
      aria-label="Command palette"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        className="tr-modal w-full max-w-xl rounded-[8px] border border-[var(--border-strong)] bg-[var(--bg-secondary)] shadow-[var(--shadow-elevated)] overflow-hidden"
        onKeyDown={handleKeyDown}
      >
        <div className="flex items-center gap-2.5 px-3.5 py-2.5 border-b border-[var(--border-subtle)]">
          <Search className="w-4 h-4 text-[var(--text-muted)] shrink-0" />
          <input
            ref={inputRef}
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Jump to workspace, agent, incident, or command…"
            className="w-full bg-transparent text-[13.5px] text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:outline-none"
            aria-label="Search commands"
          />
          <kbd className="font-mono-tech text-[11px] px-1.5 py-0.5 rounded-[4px] border border-[var(--border-subtle)] text-[var(--text-muted)]">
            ESC
          </kbd>
        </div>

        <div className="max-h-[360px] overflow-y-auto p-1.5" role="listbox">
          {filtered.length === 0 ? (
            <div className="py-8 text-center text-[13px] text-[var(--text-secondary)]">
              No matching routes or commands.
            </div>
          ) : (
            filtered.map((item, idx) => (
              <button
                key={item.id}
                type="button"
                role="option"
                aria-selected={idx === activeIdx}
                onMouseEnter={() => setActiveIdx(idx)}
                onClick={item.run}
                className={clsx(
                  "tr-hover w-full flex items-center justify-between gap-3 px-2.5 py-2 rounded-[6px] text-left cursor-pointer",
                  idx === activeIdx
                    ? "bg-[var(--accent-soft)] text-[var(--text-primary)]"
                    : "text-[var(--text-secondary)] hover:bg-[var(--bg-elevated)]",
                )}
              >
                <div className="flex items-center gap-2.5 min-w-0">
                  {item.icon}
                  <div className="min-w-0">
                    <div className="text-[13px] font-medium text-[var(--text-primary)] truncate">
                      {item.label}
                    </div>
                    <div className="text-[11px] text-[var(--text-muted)]">{item.section}</div>
                  </div>
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  {item.meta && (
                    <span className="font-mono-tech text-[11px] text-[var(--text-muted)]">{item.meta}</span>
                  )}
                  <ArrowRight className="w-3.5 h-3.5 text-[var(--text-muted)]" />
                </div>
              </button>
            ))
          )}
        </div>
      </div>
    </div>
  );
};
