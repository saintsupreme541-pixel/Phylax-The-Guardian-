import React from "react";
import clsx from "clsx";

export const Panel: React.FC<{
  children: React.ReactNode;
  className?: string;
  padded?: boolean;
}> = ({ children, className, padded = true }) => (
  <section
    className={clsx(
      "rounded-[8px] border border-[var(--border-subtle)] bg-[var(--bg-secondary)]",
      padded && "p-4 sm:p-5",
      className,
    )}
  >
    {children}
  </section>
);

export const PanelHeader: React.FC<{
  title: string;
  subtitle?: string;
  action?: React.ReactNode;
  className?: string;
}> = ({ title, subtitle, action, className }) => (
  <div className={clsx("flex flex-wrap items-start justify-between gap-3 mb-3.5", className)}>
    <div className="min-w-0">
      <h2 className="text-[14px] font-semibold tracking-[-0.01em] text-[var(--text-primary)] leading-5">
        {title}
      </h2>
      {subtitle && (
        <p className="mt-0.5 text-[12px] text-[var(--text-secondary)] leading-4 max-w-[72ch]">
          {subtitle}
        </p>
      )}
    </div>
    {action && <div className="flex items-center gap-2 shrink-0">{action}</div>}
  </div>
);

export interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: "primary" | "secondary" | "danger" | "ghost";
  size?: "sm" | "md";
}

export const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ variant = "secondary", size = "md", className, children, ...rest }, ref) => {
    const base =
      "tr-hover inline-flex items-center justify-center gap-1.5 rounded-[6px] font-medium whitespace-nowrap cursor-pointer disabled:opacity-45 disabled:cursor-not-allowed";
    const sizes = size === "sm" ? "h-7 px-2.5 text-[12px]" : "h-8 px-3 text-[13px]";
    const variants: Record<NonNullable<ButtonProps["variant"]>, string> = {
      primary:
        "bg-[var(--accent-primary)] text-white hover:bg-[var(--accent-hover)] border border-transparent",
      secondary:
        "bg-[var(--bg-elevated)] text-[var(--text-primary)] hover:bg-[var(--bg-hover)] border border-[var(--border-subtle)]",
      danger:
        "bg-[var(--status-critical-soft)] text-[var(--status-critical)] hover:opacity-90 border border-[var(--status-critical)]/35",
      ghost:
        "bg-transparent text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-elevated)] border border-transparent",
    };
    return (
      <button ref={ref} type="button" className={clsx(base, sizes, variants[variant], className)} {...rest}>
        {children}
      </button>
    );
  },
);
Button.displayName = "Button";

export const StatusBadge: React.FC<{
  status: string;
  size?: "sm" | "md";
}> = ({ status, size = "sm" }) => {
  const norm = status.toUpperCase();
  let tone = "bg-[var(--bg-elevated)] text-[var(--text-secondary)] border-[var(--border-subtle)]";
  if (["ALLOWED", "ARMED", "VERIFIED", "HEALTHY", "LOW", "SAFE", "CONNECTED", "CONFIGURED", "SENT", "SUCCESS"].includes(norm)) {
    tone = "bg-[var(--status-healthy-soft)] text-[var(--status-healthy)] border-[var(--status-healthy)]/30";
  } else if (["DOWNGRADED", "ROUTED", "MEDIUM", "ELEVATED", "WARNING", "FLAGGED", "PENDING"].includes(norm)) {
    tone = "bg-[var(--status-warning-soft)] text-[var(--status-warning)] border-[var(--status-warning)]/30";
  } else if (["BLOCKED", "KILLED", "CRITICAL", "HIGH", "OPEN", "FAILED", "ERROR", "REVOKED"].includes(norm)) {
    tone = "bg-[var(--status-critical-soft)] text-[var(--status-critical)] border-[var(--status-critical)]/30";
  } else if (["INFO", "DOWNGRADE", "MONITORING", "SIMULATION"].includes(norm)) {
    tone = "bg-[var(--status-info-soft)] text-[var(--status-info)] border-[var(--status-info)]/30";
  }
  return (
    <span
      className={clsx(
        "inline-flex items-center gap-1 rounded-[4px] border font-medium font-mono-tech uppercase tracking-[0.03em]",
        size === "sm" ? "px-1.5 py-0.5 text-[10.5px] leading-3.5" : "px-2 py-0.5 text-[11px] leading-4",
        tone,
      )}
    >
      {norm}
    </span>
  );
};

export const EmptyState: React.FC<{
  icon: React.ReactNode;
  title: string;
  description: string;
  action?: React.ReactNode;
}> = ({ icon, title, description, action }) => (
  <div className="flex flex-col items-center justify-center text-center py-10 px-4 border border-dashed border-[var(--border-subtle)] rounded-[8px] bg-[var(--bg-primary)]/40">
    <div className="mb-2.5 text-[var(--text-muted)]">{icon}</div>
    <p className="text-[13px] font-medium text-[var(--text-primary)]">{title}</p>
    <p className="mt-1 text-[12px] text-[var(--text-secondary)] max-w-[46ch]">{description}</p>
    {action && <div className="mt-3.5">{action}</div>}
  </div>
);

export const SkeletonBlock: React.FC<{ className?: string }> = ({ className }) => (
  <div
    className={clsx("animate-pulse rounded-[6px] bg-[var(--bg-elevated)] border border-[var(--border-subtle)]/50", className)}
    aria-hidden="true"
  />
);

export const DashboardSkeleton: React.FC = () => (
  <div className="space-y-4" aria-label="Loading workspace">
    <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
      <SkeletonBlock className="h-24" />
      <SkeletonBlock className="h-24" />
      <SkeletonBlock className="h-24" />
      <SkeletonBlock className="h-24" />
    </div>
    <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
      <SkeletonBlock className="h-72 lg:col-span-2" />
      <SkeletonBlock className="h-72" />
    </div>
    <SkeletonBlock className="h-64" />
  </div>
);
