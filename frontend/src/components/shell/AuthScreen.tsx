import React, { useState } from "react";
import { ArrowRight, Eye, EyeOff, Lock, Mail, Moon, Play, Sun, User } from "lucide-react";
import type { AuthSessionResponse, ThemeMode } from "../../types/guardian";
import { api, ApiError } from "../../lib/api";
import { BrandMark } from "../ui/BrandMark";
import { Button } from "../ui/Primitives";

interface AuthScreenProps {
  allowDemo: boolean;
  theme: ThemeMode;
  onToggleTheme: () => void;
  onAuthenticated: (session: AuthSessionResponse) => void;
}

export const AuthScreen: React.FC<AuthScreenProps> = ({
  allowDemo,
  theme,
  onToggleTheme,
  onAuthenticated,
}) => {
  const [mode, setMode] = useState<"signin" | "signup">("signin");
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [showPw, setShowPw] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const res =
        mode === "signin"
          ? await api.login(email, password)
          : await api.register({
              full_name: fullName,
              email,
              password,
              confirm_password: confirmPassword,
            });
      onAuthenticated(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Authentication failed. Verify your credentials.");
    } finally {
      setBusy(false);
    }
  };

  const handleDemo = async () => {
    setError(null);
    setBusy(true);
    try {
      const res = await api.demoLogin();
      onAuthenticated(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not enter demo workspace.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="min-h-screen flex flex-col bg-[var(--bg-primary)] text-[var(--text-primary)]">
      <header className="flex items-center justify-between px-6 py-4 border-b border-[var(--border-subtle)] bg-[var(--bg-secondary)]">
        <div className="flex items-center gap-2.5">
          <BrandMark size={28} />
          <div>
            <div className="text-[14px] font-semibold tracking-[-0.01em]">Phylax</div>
            <div className="text-[11.5px] text-[var(--text-secondary)]">AI Cost Guardian</div>
          </div>
        </div>
        <Button variant="ghost" size="sm" onClick={onToggleTheme} aria-label="Toggle color theme">
          {theme === "dark" ? <Sun className="w-4 h-4" /> : <Moon className="w-4 h-4" />}
          <span>{theme === "dark" ? "Light" : "Dark"}</span>
        </Button>
      </header>

      <div className="flex-1 flex items-center justify-center p-4">
        <section className="w-full max-w-[420px] rounded-[8px] border border-[var(--border-subtle)] bg-[var(--bg-secondary)] p-6">
          <div className="mb-5">
            <h1 className="text-[18px] font-semibold tracking-[-0.015em]">
              {mode === "signin" ? "Sign in to Phylax" : "Create workspace account"}
            </h1>
            <p className="mt-1 text-[13px] text-[var(--text-secondary)]">
              Autonomous AI FinOps, runtime firewall protection, and Hindsight incident governance.
            </p>
          </div>

          {error && (
            <div
              role="alert"
              className="mb-4 rounded-[6px] border border-[var(--status-critical)]/40 bg-[var(--status-critical-soft)] px-3 py-2 text-[12.5px] text-[var(--status-critical)]"
            >
              {error}
            </div>
          )}

          <form onSubmit={handleSubmit} className="space-y-3.5">
            {mode === "signup" && (
              <div>
                <label htmlFor="auth-name" className="block text-[12px] font-medium text-[var(--text-secondary)] mb-1">
                  Full name
                </label>
                <div className="relative">
                  <User className="w-4 h-4 text-[var(--text-muted)] absolute left-3 top-2.5" />
                  <input
                    id="auth-name"
                    type="text"
                    required
                    value={fullName}
                    onChange={(e) => setFullName(e.target.value)}
                    placeholder="Alex Rivera"
                    className="w-full h-9 pl-9 pr-3 rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] text-[13px] text-[var(--text-primary)] placeholder:text-[var(--text-muted)]"
                  />
                </div>
              </div>
            )}

            <div>
              <label htmlFor="auth-email" className="block text-[12px] font-medium text-[var(--text-secondary)] mb-1">
                Work email
              </label>
              <div className="relative">
                <Mail className="w-4 h-4 text-[var(--text-muted)] absolute left-3 top-2.5" />
                <input
                  id="auth-email"
                  type="email"
                  autoComplete="username"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="engineer@company.com"
                  className="w-full h-9 pl-9 pr-3 rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] text-[13px] text-[var(--text-primary)] placeholder:text-[var(--text-muted)]"
                />
              </div>
            </div>

            <div>
              <label htmlFor="auth-password" className="block text-[12px] font-medium text-[var(--text-secondary)] mb-1">
                Password
              </label>
              <div className="relative">
                <Lock className="w-4 h-4 text-[var(--text-muted)] absolute left-3 top-2.5" />
                <input
                  id="auth-password"
                  type={showPw ? "text" : "password"}
                  autoComplete={mode === "signin" ? "current-password" : "new-password"}
                  required
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="Enter password"
                  className="w-full h-9 pl-9 pr-9 rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] text-[13px] text-[var(--text-primary)] placeholder:text-[var(--text-muted)]"
                />
                <button
                  type="button"
                  onClick={() => setShowPw((v) => !v)}
                  className="absolute right-2.5 top-2 text-[var(--text-muted)] hover:text-[var(--text-primary)] cursor-pointer"
                  aria-label={showPw ? "Hide password" : "Show password"}
                >
                  {showPw ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                </button>
              </div>
            </div>

            {mode === "signup" && (
              <div>
                <label htmlFor="auth-confirm" className="block text-[12px] font-medium text-[var(--text-secondary)] mb-1">
                  Confirm password
                </label>
                <div className="relative">
                  <Lock className="w-4 h-4 text-[var(--text-muted)] absolute left-3 top-2.5" />
                  <input
                    id="auth-confirm"
                    type={showPw ? "text" : "password"}
                    autoComplete="new-password"
                    required
                    value={confirmPassword}
                    onChange={(e) => setConfirmPassword(e.target.value)}
                    placeholder="Re-enter password"
                    className="w-full h-9 pl-9 pr-3 rounded-[6px] border border-[var(--border-subtle)] bg-[var(--bg-primary)] text-[13px] text-[var(--text-primary)] placeholder:text-[var(--text-muted)]"
                  />
                </div>
                <p className="mt-1 text-[11px] text-[var(--text-muted)]">
                  Minimum 8 characters with at least one letter and one number.
                </p>
              </div>
            )}

            <Button type="submit" variant="primary" className="w-full h-9" disabled={busy}>
              <span>{busy ? "Signing in…" : mode === "signin" ? "Sign in" : "Create account"}</span>
              <ArrowRight className="w-4 h-4" />
            </Button>
          </form>

          {allowDemo && (
            <div className="mt-4 pt-4 border-t border-[var(--border-subtle)]">
              <Button variant="secondary" className="w-full h-9" onClick={handleDemo} disabled={busy}>
                <Play className="w-3.5 h-3.5 text-[var(--status-healthy)]" />
                <span>Explore Demo Workspace</span>
              </Button>
            </div>
          )}

          <div className="mt-4 text-center text-[12.5px] text-[var(--text-secondary)]">
            {mode === "signin" ? "Need an account?" : "Already have an account?"}{" "}
            <button
              type="button"
              onClick={() => {
                setMode(mode === "signin" ? "signup" : "signin");
                setError(null);
              }}
              className="text-[var(--accent-primary)] hover:underline font-medium cursor-pointer"
            >
              {mode === "signin" ? "Create account" : "Sign in"}
            </button>
          </div>
        </section>
      </div>
    </main>
  );
};
