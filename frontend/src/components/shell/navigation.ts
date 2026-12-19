import {
  Activity,
  AlertTriangle,
  Bot,
  Brain,
  Cpu,
  FileBarChart2,
  Flame,
  History,
  KeyRound,
  LayoutDashboard,
  Plug,
  ScrollText,
  Settings,
  Shield,
  SlidersHorizontal,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";
import type { NavPageId } from "../../types/guardian";

export interface NavItem {
  id: NavPageId;
  label: string;
  group: "Workspace" | "Protection" | "Infrastructure" | "Administration";
  icon: LucideIcon;
  shortcut?: string;
}

export const NAV_GROUPS: Array<{
  title: NavItem["group"];
  items: NavItem[];
}> = [
  {
    title: "Workspace",
    items: [
      { id: "overview", label: "Overview", group: "Workspace", icon: LayoutDashboard, shortcut: "G O" },
      { id: "live-monitor", label: "Live Monitor", group: "Workspace", icon: Activity, shortcut: "G L" },
      { id: "cost-intelligence", label: "Cost Intelligence", group: "Workspace", icon: Flame, shortcut: "G C" },
      { id: "agents", label: "AI Agents", group: "Workspace", icon: Bot, shortcut: "G A" },
    ],
  },
  {
    title: "Protection",
    items: [
      { id: "firewall", label: "Cost Firewall", group: "Protection", icon: Shield, shortcut: "G F" },
      { id: "budgets", label: "Budget Policies", group: "Protection", icon: SlidersHorizontal },
      { id: "incidents", label: "Incident Center", group: "Protection", icon: AlertTriangle, shortcut: "G I" },
      { id: "hindsight", label: "Hindsight Memory", group: "Protection", icon: Brain, shortcut: "G H" },
    ],
  },
  {
    title: "Infrastructure",
    items: [
      { id: "providers", label: "AI Providers", group: "Infrastructure", icon: Cpu },
      { id: "api-keys", label: "API Keys", group: "Infrastructure", icon: KeyRound },
      { id: "ledger", label: "Telemetry Ledger", group: "Infrastructure", icon: ScrollText },
      { id: "integrations", label: "Integrations", group: "Infrastructure", icon: Plug },
    ],
  },
  {
    title: "Administration",
    items: [
      { id: "reports", label: "Reports", group: "Administration", icon: FileBarChart2 },
      { id: "audit-logs", label: "Audit Logs", group: "Administration", icon: History },
      { id: "settings", label: "Settings", group: "Administration", icon: Settings },
    ],
  },
];

export const ALL_NAV_ITEMS: NavItem[] = NAV_GROUPS.flatMap((g) => g.items);

export function findNavItem(id: NavPageId): NavItem {
  return ALL_NAV_ITEMS.find((i) => i.id === id) ?? ALL_NAV_ITEMS[0];
}
