import React, { createContext, useCallback, useContext, useState } from "react";
import { CheckCircle2, Info, AlertCircle, X } from "lucide-react";

type ToastKind = "success" | "error" | "info";

interface ToastItem {
  id: number;
  kind: ToastKind;
  message: string;
}

interface ToastContextValue {
  notify: (message: string, kind?: ToastKind) => void;
}

const ToastContext = createContext<ToastContextValue>({ notify: () => {} });

export const useToast = () => useContext(ToastContext);

export const ToastProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [toasts, setToasts] = useState<ToastItem[]>([]);

  const notify = useCallback((message: string, kind: ToastKind = "info") => {
    const id = Date.now() + Math.floor(Math.random() * 1000);
    setToasts((prev) => [...prev.slice(-3), { id, kind, message }]);
    window.setTimeout(() => {
      setToasts((prev) => prev.filter((item) => item.id !== id));
    }, 3800);
  }, []);

  return (
    <ToastContext.Provider value={{ notify }}>
      {children}
      <div
        className="fixed bottom-4 right-4 z-50 flex flex-col gap-2 max-w-sm w-full pointer-events-none px-4 sm:px-0"
        aria-live="polite"
      >
        {toasts.map((t) => (
          <div
            key={t.id}
            className="tr-modal pointer-events-auto flex items-center justify-between gap-3 rounded-[8px] border border-[var(--border-strong)] bg-[var(--bg-secondary)] px-3.5 py-2.5 shadow-[var(--shadow-elevated)] text-[13px]"
          >
            <div className="flex items-center gap-2 min-w-0">
              {t.kind === "success" && <CheckCircle2 className="w-4 h-4 text-[var(--status-healthy)] shrink-0" />}
              {t.kind === "error" && <AlertCircle className="w-4 h-4 text-[var(--status-critical)] shrink-0" />}
              {t.kind === "info" && <Info className="w-4 h-4 text-[var(--status-info)] shrink-0" />}
              <span className="text-[var(--text-primary)] truncate">{t.message}</span>
            </div>
            <button
              type="button"
              onClick={() => setToasts((prev) => prev.filter((item) => item.id !== t.id))}
              className="text-[var(--text-muted)] hover:text-[var(--text-primary)] cursor-pointer"
              aria-label="Dismiss toast"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
};
