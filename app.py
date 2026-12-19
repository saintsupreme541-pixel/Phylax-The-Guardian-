"""Streamlit FinOps and governance control center for the Phylax AI Symbiote."""

from __future__ import annotations

import html
import os
from pathlib import Path
from typing import Any

import pandas as pd
import requests
from requests.adapters import HTTPAdapter
import streamlit as st
from dotenv import load_dotenv

load_dotenv(Path(__file__).with_name(".env"))

# Streamlit Community Cloud exposes integration settings through st.secrets.
# Copy keys into the environment before importing modules that read credentials
# at startup, while allowing local .env files to remain the fallback.
try:
    for secret_name in (
        "GROQ_API_KEY",
        "HINDSIGHT_API_KEY",
        "HINDSIGHT_API_URL",
        "HINDSIGHT_BASE_URL",
        "GUARDIAN_API_URL",
        "ALLOW_DEMO_LOGIN",
        "REQUIRE_API_AUTH",
        "DEMO_ADMIN_EMAIL",
        "DEMO_ADMIN_PASSWORD",
    ):
        secret_value = st.secrets.get(secret_name)
        if secret_value is not None and str(secret_value).strip():
            os.environ[secret_name] = str(secret_value).strip()
except Exception:
    pass

import auth
import database as db
import gatekeeper
import groq_client
import guardian_ui as ui
import memory
import notifications
import simulator
import symbiote
import vault
from guardian_art import icon, logo

try:
    from streamlit_autorefresh import st_autorefresh
except ImportError:
    st_autorefresh = None

EXTERNAL_API_URL = os.getenv("GUARDIAN_API_URL", "").strip()
_raw_api_url = (EXTERNAL_API_URL or "http://127.0.0.1:8000").rstrip("/")
# Avoid 2-second Windows IPv6 ::1 -> 127.0.0.1 TCP fallback stalls on every rerun.
API_URL = _raw_api_url.replace("://localhost:", "://127.0.0.1:")
_CONNECT_TIMEOUT = 1.0 if "127.0.0.1" in API_URL else 3.0

_HTTP = requests.Session()
_HTTP.mount("http://", HTTPAdapter(pool_connections=16, pool_maxsize=16))
_HTTP.mount("https://", HTTPAdapter(pool_connections=16, pool_maxsize=16))
_GUARDIAN_CSS = Path(__file__).with_name("guardian.css").read_text(encoding="utf-8")

st.set_page_config(
    page_title="Phylax · AI Symbiote Control Layer",
    page_icon="🛡️",
    layout="wide",
    initial_sidebar_state="auto",
)

# Inject the single unified dark-mode stylesheet unconditionally on every run.
st.html(f"<style>{_GUARDIAN_CSS}</style>")


def _auth_headers() -> dict[str, str]:
    token = st.session_state.get("auth_token")
    return {"Authorization": f"Bearer {token}"} if token else {}


def _extract_http_detail(response: requests.Response) -> str:
    try:
        data = response.json()
        if isinstance(data, dict) and data.get("detail"):
            return str(data["detail"])
    except ValueError:
        pass
    return response.text or f"HTTP {response.status_code}"


def _auth_config() -> tuple[bool, dict[str, Any]]:
    try:
        resp = _HTTP.get(f"{API_URL}/api/auth/config", timeout=(_CONNECT_TIMEOUT, 3))
        if resp.ok:
            return True, resp.json()
    except requests.RequestException:
        pass
    return False, {
        "allow_demo_login": auth.allow_demo_login(),
        "require_api_auth": auth.require_api_auth(),
    }


def _resolve_session_user(proxy_online: bool) -> dict[str, Any] | None:
    token = st.session_state.get("auth_token")
    if not token:
        return None
    if proxy_online:
        try:
            resp = _HTTP.get(f"{API_URL}/api/auth/me", headers=_auth_headers(), timeout=(_CONNECT_TIMEOUT, 4))
            if resp.ok:
                user = resp.json().get("user")
                st.session_state["auth_user"] = user
                return user
            if resp.status_code in {401, 403}:
                st.session_state.pop("auth_token", None)
                st.session_state.pop("auth_user", None)
                return None
        except requests.RequestException:
            pass
    user = auth.get_user_by_token(token)
    if not user:
        st.session_state.pop("auth_token", None)
        st.session_state.pop("auth_user", None)
        return None
    st.session_state["auth_user"] = user
    return user


def _perform_login(proxy_online: bool, email: str, password: str) -> dict[str, Any]:
    if proxy_online:
        resp = _HTTP.post(
            f"{API_URL}/api/auth/login",
            json={"email": email, "password": password},
            timeout=(_CONNECT_TIMEOUT, 6),
        )
        if not resp.ok:
            raise ValueError(_extract_http_detail(resp))
        return resp.json()
    return auth.authenticate_user(email=email, password=password)


def _perform_register(
    proxy_online: bool,
    full_name: str,
    email: str,
    password: str,
    confirm_password: str,
) -> dict[str, Any]:
    if proxy_online:
        resp = _HTTP.post(
            f"{API_URL}/api/auth/register",
            json={
                "full_name": full_name,
                "email": email,
                "password": password,
                "confirm_password": confirm_password,
            },
            timeout=(_CONNECT_TIMEOUT, 6),
        )
        if not resp.ok:
            raise ValueError(_extract_http_detail(resp))
        return resp.json()
    return auth.register_user(
        full_name=full_name,
        email=email,
        password=password,
        confirm_password=confirm_password,
    )


def _perform_demo_login(proxy_online: bool) -> dict[str, Any]:
    if proxy_online:
        resp = _HTTP.post(f"{API_URL}/api/auth/demo", json={}, timeout=(_CONNECT_TIMEOUT, 6))
        if not resp.ok:
            raise ValueError(_extract_http_detail(resp))
        return resp.json()
    return auth.login_demo_workspace()


def _perform_logout(proxy_online: bool) -> None:
    token = st.session_state.get("auth_token")
    if token:
        if proxy_online:
            try:
                _HTTP.post(f"{API_URL}/api/auth/logout", headers=_auth_headers(), timeout=(_CONNECT_TIMEOUT, 4))
            except requests.RequestException:
                auth.revoke_token(token)
        else:
            auth.revoke_token(token)
    st.session_state.pop("auth_token", None)
    st.session_state.pop("auth_user", None)


def _render_auth_gate(proxy_online: bool, allow_demo: bool) -> None:
    st.html("""<style>
    .stApp { background: #0b0f17 !important; color: #f8fafc; }
    .stApp [data-testid="stSidebar"],
    .stApp [data-testid="stExpandSidebarButton"] { display: none !important; }
    .stApp [data-testid="stMainBlockContainer"] { max-width: 960px; padding-top: 3.5rem; }
    .auth-shell {
        background: #131822; border: 1px solid #252c3b; border-radius: 14px;
        padding: 24px 26px 14px; margin-bottom: 14px;
    }
    .auth-head { display: flex; align-items: center; gap: 14px; }
    .auth-head .art { width: 40px; height: auto; }
    .auth-head h1 { margin: 0; font-size: 1.45rem; font-weight: 700; color: #f8fafc; }
    .auth-sub { margin: 4px 0 0; color: #94a3b8; font-size: 0.92rem; }
    .stApp [data-testid="stForm"] {
        background: #131822 !important; border: 1px solid #252c3b !important;
        border-radius: 14px !important; padding: 20px !important;
    }
    .stApp button[kind="primaryFormSubmit"], .stApp button[kind="primary"] {
        background: #10b981 !important; border-color: #10b981 !important;
        color: #052e16 !important; font-weight: 700 !important;
    }
    .stApp button[kind="primaryFormSubmit"]:hover, .stApp button[kind="primary"]:hover {
        filter: brightness(1.08);
    }
    </style>""")
    _, center, _ = st.columns([1, 2.1, 1])
    with center:
        st.html(
            f'<div class="auth-shell"><div class="auth-head">{logo()}'
            '<div><h1>Phylax · AI Symbiote Control Layer</h1>'
            '<p class="auth-sub">Sign in to control kill switches, spend, and Hindsight memory</p>'
            '</div></div></div>'
        )
        tab_signin, tab_signup = st.tabs(["Sign In", "Create Account"])
        with tab_signin:
            with st.form("auth_signin_form", clear_on_submit=False):
                signin_email = st.text_input("Work Email", key="signin_email", placeholder="name@company.com")
                signin_pw = st.text_input("Password", type="password", key="signin_password")
                submitted = st.form_submit_button("Sign In", type="primary", width="stretch")
                if submitted:
                    try:
                        session_data = _perform_login(proxy_online, signin_email, signin_pw)
                    except (ValueError, requests.RequestException) as exc:
                        st.error(str(exc))
                    else:
                        st.session_state["auth_token"] = session_data["token"]
                        st.session_state["auth_user"] = session_data["user"]
                        st.rerun()

        with tab_signup:
            with st.form("auth_signup_form", clear_on_submit=False):
                reg_name = st.text_input("Full Name", key="signup_name", placeholder="Alex Rivera")
                reg_email = st.text_input("Work Email", key="signup_email", placeholder="alex@company.com")
                reg_pw = st.text_input("Password", type="password", key="signup_password")
                reg_confirm = st.text_input("Confirm Password", type="password", key="signup_confirm")
                st.caption("Minimum 8 characters, with at least one letter and one number.")
                created = st.form_submit_button("Create Account", type="primary", width="stretch")
                if created:
                    try:
                        session_data = _perform_register(
                            proxy_online, reg_name, reg_email, reg_pw, reg_confirm
                        )
                    except (ValueError, requests.RequestException) as exc:
                        st.error(str(exc))
                    else:
                        st.session_state["auth_token"] = session_data["token"]
                        st.session_state["auth_user"] = session_data["user"]
                        st.rerun()

        if allow_demo:
            if st.button("Continue with Demo Workspace", key="auth_demo_btn", width="stretch"):
                try:
                    session_data = _perform_demo_login(proxy_online)
                except (ValueError, requests.RequestException) as exc:
                    st.error(str(exc))
                else:
                    st.session_state["auth_token"] = session_data["token"]
                    st.session_state["auth_user"] = session_data["user"]
                    st.rerun()


def api_get(session: requests.Session, path: str, *, timeout: float = 5) -> Any:
    response = session.get(f"{API_URL}{path}", headers=_auth_headers(), timeout=(_CONNECT_TIMEOUT, timeout))
    response.raise_for_status()
    return response.json()


def api_put(path: str, payload: dict[str, Any]) -> Any:
    response = _HTTP.put(f"{API_URL}{path}", json=payload, headers=_auth_headers(), timeout=(_CONNECT_TIMEOUT, 5))
    response.raise_for_status()
    return response.json()


def api_post(path: str, payload: dict[str, Any] | None = None, *, timeout: float = 8) -> Any:
    response = _HTTP.post(
        f"{API_URL}{path}", json=payload or {}, headers=_auth_headers(), timeout=(_CONNECT_TIMEOUT, timeout)
    )
    response.raise_for_status()
    return response.json()


def _load_dashboard_data() -> dict[str, Any]:
    """Data layer only: fetch from FastAPI proxy in a single call when online, else fall back to local SQLite."""
    try:
        bundle = api_get(_HTTP, "/api/dashboard?limit=500", timeout=6)
        return {
            "api_available": True,
            **bundle,
        }
    except requests.RequestException:
        return {
            "api_available": False,
            "health": {"mock_upstream": True, "memory": memory.get_connection_status_cached()},
            "metrics": gatekeeper.get_metrics(),
            "history": gatekeeper.get_history(),
            "forecasts": {p: gatekeeper.get_forecast(p) for p in ("Support-Bot", "Marketing-AI", "Code-Helper")},
            "incidents": db.rows(
                "SELECT i.*, r.original_model, r.original_cost_usd, r.final_cost_usd, r.saved_usd "
                "FROM incidents i JOIN requests r ON r.id=i.request_id ORDER BY i.created_at DESC LIMIT 200"
            ),
            "policies_state": {
                "budgets": db.get_budgets(),
                "max_steps": int(db.get_setting("max_steps") or 4),
                "policies": gatekeeper.get_active_policies(),
            },
            "deployments": db.rows(
                "SELECT d.*, COALESCE(SUM(r.final_cost_usd), 0) AS spend_after_deploy, "
                "COUNT(r.id) AS request_count FROM deployments d LEFT JOIN requests r "
                "ON r.project=d.project AND r.deploy_sha=d.deploy_sha "
                "GROUP BY d.id ORDER BY d.created_at DESC LIMIT 100"
            ),
            "memories": memory.get_memory_log(),
            "kill_switches_state": symbiote.get_kill_switches(),
            "outcomes": gatekeeper.get_outcome_analytics(),
            "gateway_keys": auth.list_gateway_keys(),
            "notif_channels": notifications.list_channels(),
            "notif_logs": notifications.list_logs(50),
            "orgs": db.list_organizations(),
            "analytics_breakdown": gatekeeper.get_advanced_analytics(),
            "learned_rules": db.get_learned_rules(),
        }


def start_learning_curve() -> None:
    try:
        simulator.run_scenario("learning_curve", API_URL)
    except (requests.RequestException, ValueError) as exc:
        st.session_state.learning_error = f"Step 1 failed. {exc}"


def send_followup(incident_id: str, request: dict[str, Any]) -> None:
    """Run only on confirmed verification or an explicit retry, never on a rerun."""
    st.session_state.pop("learning_retry", None)
    try:
        simulator.send_learning_step(request, API_URL)
    except requests.RequestException as exc:
        st.session_state.learning_retry = (incident_id, request)
        st.session_state.learning_error = f"Fix retained in Hindsight Cloud. Step 2 could not be confirmed. {exc}"
    except ValueError as exc:
        st.session_state.learning_error = f"Fix retained in Hindsight Cloud. {exc}"
    else:
        st.session_state.learning_success = (
            "Step 2 of 2 · Hindsight Cloud retained your fix. "
            f"Deployment {request['deploy_sha']} triggered the second incident."
        )


def verify_learning_fix(incident: dict[str, Any]) -> None:
    incident_id = incident["id"]
    note = st.session_state[f"fix_{incident_id}"].strip()
    if not note:
        st.session_state.learning_error = "Enter a resolution note before verifying the fix."
        return
    try:
        result = api_post(
            f"/api/incidents/{incident_id}/verify",
            {"policy": st.session_state[f"policy_{incident_id}"], "fix_note": note, "require_cloud": True},
            timeout=2 * memory.TIMEOUT_SECONDS + 5,
        )
        followup = simulator.learning_followup(incident, result)
    except (requests.RequestException, ValueError) as exc:
        detail = str(exc)
        if isinstance(exc, requests.HTTPError) and exc.response is not None:
            try:
                detail = exc.response.json().get("detail", detail)
            except ValueError:
                detail = exc.response.text or detail
        st.session_state.learning_error = f"Step 2 was not sent. {detail}"
        return
    send_followup(incident_id, followup)


def _save_budgets(
    api_available: bool,
    budgets: dict[str, float],
    current_max_steps: int,
    changes: dict[str, float],
    steps: int | None = None,
) -> None:
    try:
        for project, limit in changes.items():
            if budgets.get(project) != limit:
                if api_available:
                    api_put(f"/api/budgets/{project}", {"limit_usd": limit})
                else:
                    gatekeeper.set_budget(project, float(limit))
        if steps is not None and steps != current_max_steps:
            if api_available:
                api_put("/api/settings/max-steps", {"max_steps": steps})
            else:
                gatekeeper.set_max_loop_steps(steps)
    except (requests.RequestException, ValueError) as exc:
        st.error(f"Could not save guardrails. {exc}")
    else:
        st.rerun()


def _toggle_kill_switch(
    api_available: bool,
    scope_type: str,
    scope_value: str,
    active: bool,
    reason: str,
) -> None:
    try:
        if api_available:
            api_post(
                "/api/kill-switches/toggle",
                {"scope_type": scope_type, "scope_value": scope_value, "active": active, "reason": reason},
            )
        else:
            symbiote.toggle_kill_switch(scope_type=scope_type, scope_value=scope_value, active=active, reason=reason)
    except (requests.RequestException, ValueError) as exc:
        st.error(f"Could not update kill switch: {exc}")
    else:
        st.rerun()


def _simulation_button(title: str, scenario: str, symbol: str, *, api_available: bool, can_edit: bool) -> None:
    if st.button(title, icon=symbol, width="stretch", key=f"scenario_{scenario}", disabled=not (api_available and can_edit)):
        try:
            results = simulator.run_scenario(scenario, API_URL)
            failure = next((r["error"] for r in results if r.get("error")), None)
            if failure:
                st.error(failure)
            else:
                st.rerun()
        except (requests.RequestException, ValueError) as exc:
            st.error(f"Scenario failed. {exc}")


def _render_unified_dashboard(state: dict[str, Any], user: dict[str, Any], proxy_online: bool) -> None:
    """Single deterministic dark-mode Phylax Symbiote layout rendered for every signed-in session."""
    api_available = bool(state["api_available"])
    health = state["health"]
    metrics = state["metrics"]
    history = state["history"]
    forecasts = state["forecasts"]
    incidents = state["incidents"]
    policies_state = state["policies_state"]
    deployments = state["deployments"]
    memories = state["memories"]
    kill_switches_state = state["kill_switches_state"]
    outcomes = state.get("outcomes", [])
    gateway_keys = state.get("gateway_keys", [])
    notif_channels = state.get("notif_channels", [])
    notif_logs = state.get("notif_logs", [])
    orgs = state.get("orgs", [])
    analytics_breakdown = state.get("analytics_breakdown", {})
    learned_rules = state["learned_rules"]

    if not api_available and EXTERNAL_API_URL:
        st.markdown(
            '<span style="display:inline-block;color:#94a3b8;font-size:.78rem;'
            'border:1px solid #334155;border-radius:999px;padding:.12rem .55rem;">'
            'Proxy offline · local SQLite mode</span>',
            unsafe_allow_html=True,
        )

    if "auto_refresh" not in st.session_state:
        st.session_state.auto_refresh = False

    pending = next((i for i in incidents if i["status"] == "OPEN" and simulator.is_learning_start(i)), None)
    retry = st.session_state.get("learning_retry")
    if retry and (
        not any(i["id"] == retry[0] and i["status"] == "VERIFIED" for i in incidents)
        or any(i["trace_id"] == retry[1]["trace_id"] for i in incidents)
        or any(r["trace_id"] == retry[1]["trace_id"] for r in history)
    ):
        st.session_state.pop("learning_retry")
        retry = None

    user_role = str(user.get("role", "viewer")).lower()
    can_edit = user_role in {"engineer", "admin"}
    is_admin = user_role == "admin"
    budgets: dict[str, float] = policies_state["budgets"]
    hindsight_status = health.get("memory") or memory.get_connection_status_cached()

    with st.sidebar:
        st.html(ui.brand())
        safe_name = html.escape(str(user.get("full_name") or "User"))
        safe_email = html.escape(str(user.get("email") or ""))
        safe_role = html.escape(user_role.upper())
        st.html(
            '<div style="background:#0a1631;border:1px solid #233d6f;border-radius:10px;padding:10px 12px;margin:6px 0 4px;">'
            '<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">'
            f'<strong style="color:#f8fafc;font-size:0.9rem;">{safe_name}</strong>'
            '<span style="background:#10b98122;color:#34d399;border:1px solid #10b98155;'
            f'border-radius:999px;padding:1px 8px;font-size:0.7rem;font-weight:700;">{safe_role}</span></div>'
            f'<div style="color:#94a3b8;font-size:0.78rem;margin-top:2px;word-break:break-all;">{safe_email}</div></div>'
        )
        if st.button("Sign Out", key="auth_sign_out", icon=":material/logout:", width="stretch"):
            _perform_logout(proxy_online)
            st.rerun()
        if not can_edit:
            st.caption("Viewer mode: read-only access to dashboards and memory logs.")

        with st.expander("Budget Controls", icon=":material/account_balance_wallet:", expanded=True, key="budgets"):
            budget = float(budgets.get("Support-Bot", 5.0))
            limit = int(policies_state["max_steps"])
            support = st.slider(
                f"Support-Bot Budget (${st.session_state.get('support_budget', budget):.2f})",
                min_value=0.1, max_value=max(10.0, budget), value=budget, step=0.1,
                format="$%.2f", key="support_budget", disabled=not can_edit,
            )
            max_steps = st.slider(
                f"Max Loop Steps ({st.session_state.get('loop_limit', limit)})",
                min_value=1, max_value=max(15, limit), value=limit, key="loop_limit", disabled=not can_edit,
            )
            if can_edit and (support != budget or max_steps != limit) and st.button("Save guardrails", width="stretch"):
                _save_budgets(api_available, budgets, limit, {"Support-Bot": support}, max_steps)

        st.html(f'<div class="side-title">{icon("play")}Simulation Controls</div>')
        _simulation_button("Send Normal Traffic", "normal", ":material/send:", api_available=api_available, can_edit=can_edit)
        _simulation_button("Simulate Runaway Agent Loop", "runaway_loop", ":material/sync:", api_available=api_available, can_edit=can_edit)
        _simulation_button("Simulate Bad Code Deploy (v2.4)", "bad_deploy", ":material/code:", api_available=api_available, can_edit=can_edit)
        st.button(
            "2-step learning curve", icon=":material/psychology:", key="scenario_learning_curve", width="stretch",
            disabled=bool(pending or retry or not api_available or not can_edit), on_click=start_learning_curve,
            help="Step 2 starts automatically once Hindsight Cloud saves your fix.",
        )
        if pending:
            st.caption("Step 1 of 2 · Waiting for you to verify the fix on the dashboard.")
        elif not api_available:
            st.caption("Start the FastAPI proxy to run live HTTP simulations.")

        st.html('<div class="connection-top">' + ui.connection(hindsight_status) + '</div>')
        hindsight_error = hindsight_status.get("last_error") or hindsight_status.get("detail")
        if hindsight_error:
            st.text(hindsight_error)
        if api_available and memory.last_error and memory.last_error != hindsight_error:
            st.text(memory.last_error)

        with st.expander("All budgets & limits", icon=":material/tune:"):
            with st.form("guardrail_settings"):
                changes = {
                    name: st.number_input(f"{name} budget ($)", min_value=0.1, value=float(value), step=0.5)
                    for name, value in budgets.items()
                }
                steps = st.number_input("Maximum trace steps", min_value=1, max_value=100, value=limit)
                if st.form_submit_button("Save all guardrails", width="stretch", disabled=not can_edit):
                    _save_budgets(api_available, budgets, limit, changes, int(steps))

        with st.expander("More simulations", icon=":material/science:"):
            _simulation_button("Simulate Budget Burst", "budget_burst", ":material/bolt:", api_available=api_available, can_edit=can_edit)
            _simulation_button("Test Refund-Agent Policy", "policy_test", ":material/policy:", api_available=api_available, can_edit=can_edit)

        with st.expander("Live integrations", icon=":material/hub:"):
            status_text = "Mock upstream enabled" if health["mock_upstream"] else "Live provider routing"
            st.caption(f"{'API online' if api_available else 'Direct/local mode'} · {status_text}")
            st.caption(f"Bank: `{memory.BANK_ID}`")
            groq_status = groq_client.get_groq_status()
            st.caption(groq_status["label"])
            st.caption(groq_status["detail"])
            test_prompt = st.text_input("Prompt", "Estimate the cost of a support-agent retry storm.")
            test_project = st.selectbox("Project", list(budgets), key="groq_test_project") or "Support-Bot"
            test_agent = st.text_input("Agent ID", "groq-test-agent", key="groq_test_agent")
            if st.button("Send live Groq prompt", width="stretch", disabled=not can_edit):
                groq_test = groq_client.run_live_groq_prompt(test_prompt, test_project, test_agent)
                if groq_test["ok"]:
                    st.success(f"{groq_test['model']} · {groq_test['prompt_tokens']} in / {groq_test['completion_tokens']} out · ${groq_test['cost_usd']:.8f}")
                    st.caption(groq_test["gatekeeper"]["status"])
                else:
                    st.error(groq_test["error"])

        st.session_state.auto_refresh = st.toggle("Auto-refresh live traffic", value=st.session_state.auto_refresh)
        if st.session_state.auto_refresh:
            if pending:
                st.caption("Auto-refresh pauses while you edit the fix.")
            elif st_autorefresh:
                st_autorefresh(interval=5000, key="guardian_refresh")
            else:
                st.caption("Install streamlit-autorefresh to enable periodic refresh.")

        if st.button("Reset demo", icon=":material/restart_alt:", width="stretch", disabled=not is_admin):
            try:
                if api_available:
                    api_post("/api/reset")
                else:
                    db.reset()
                    memory.reset_local_memories()
                st.rerun()
            except requests.RequestException as exc:
                st.error(f"Could not reset demo. {exc}")

    # Main Dashboard Canvas (single unified dark-mode Symbiote layout)
    latest = pending or next((item for item in incidents if item["status"] == "OPEN"), None)
    request_df = pd.DataFrame(history)

    global_kill_active = bool(kill_switches_state.get("global_active", False))
    switch_lookup = {
        (item["scope_type"], item["scope_value"].lower()): bool(item["active"])
        for item in kill_switches_state.get("switches", [])
    }
    strip_cls = "killed" if global_kill_active else "armed"
    badge_text = "GLOBAL KILL ACTIVE" if global_kill_active else "ARMED"
    st.html(
        f'<div class="symbiote-strip {strip_cls}">'
        '<div><strong style="font-size:0.95rem;color:#f8fafc;">Phylax Symbiote Command Strip</strong>'
        '<span style="color:#94a3b8;font-size:0.82rem;margin-left:10px;">Sub-10ms Kill Switches · Hindsight Steering</span></div>'
        f'<span class="sym-badge {strip_cls}">● {badge_text}</span></div>'
    )

    cmd_cols = st.columns([2.2, 1, 1, 1])
    with cmd_cols[0]:
        global_label = (
            "GLOBAL KILL ACTIVE · Click to Resume"
            if global_kill_active
            else "GLOBAL KILL SWITCH · ARMED"
        )
        global_key = "symbiote_global_kill_active" if global_kill_active else "symbiote_global_kill_armed"
        if st.button(global_label, key=global_key, width="stretch", disabled=not can_edit):
            _toggle_kill_switch(
                api_available,
                "global",
                "global",
                not global_kill_active,
                "Emergency global halt triggered from Symbiote Command Strip"
                if not global_kill_active
                else "Global traffic resumed by operator",
            )

    for idx, target_agent in enumerate(symbiote.DEFAULT_SURGICAL_AGENTS, start=1):
        is_agent_killed = switch_lookup.get(("agent", target_agent.lower()), False)
        with cmd_cols[idx]:
            btn_label = f"Resume {target_agent}" if is_agent_killed else f"Kill {target_agent}"
            btn_key = f"kill_agent_active_{target_agent}" if is_agent_killed else f"kill_agent_armed_{target_agent}"
            if st.button(btn_label, key=btn_key, width="stretch", disabled=not can_edit):
                _toggle_kill_switch(
                    api_available,
                    "agent",
                    target_agent,
                    not is_agent_killed,
                    f"Surgical agent halt on {target_agent}"
                    if not is_agent_killed
                    else f"Resumed {target_agent}",
                )

    with st.expander("Connect Any AI Agent in 3 Lines (OpenAI SDK)", icon=":material/code:", expanded=False):
        st.code(
            'from openai import OpenAI\n'
            'client = OpenAI(base_url="http://localhost:8000/v1", api_key="phylax-symbiote",\n'
            '                default_headers={"x-guardian-agent-id": "refund-agent", "x-guardian-project": "Support-Bot"})',
            language="python",
        )

    st.html(ui.overview(
        metrics, forecasts, budgets, history, [profile["agent_id"] for profile in simulator.PROFILES],
        latest, bool(pending), api_available,
    ))
    st.html('<div class="guardian">' + ui.before_after_panel(history, learned_rules) + '</div>')
    st.html('<div id="review-fix"></div>')

    if message := st.session_state.pop("learning_error", None):
        st.error(message)
    if message := st.session_state.pop("learning_success", None):
        st.success(message)
    if retry:
        st.warning("Your fix is in Hindsight Cloud. The proxy has no record of step 2 yet.")
        st.button("Retry step 2", on_click=send_followup, args=retry, disabled=not api_available)

    if pending:
        incident_id = pending["id"]
        with st.form(f"learning_{incident_id}", enter_to_submit=False):
            st.markdown("#### Step 1 of 2 · Verify the fix")
            st.write(f"**{pending['project']} · {pending['agent_id']}** · {pending['reason']}")
            st.caption(
                "This deployment enabled full conversation history. Review the resolution below. "
                "The second deployment waits until Hindsight Cloud saves your fix."
            )
            note_key = f"fix_{incident_id}"
            if note_key not in st.session_state:
                st.session_state[note_key] = pending.get("recommended_fix") or (
                    "Disable full_history_enabled in support_prompt.py and limit the refund agent's "
                    "conversation history to the most recent messages."
                )
            st.text_area("Verified resolution note", key=note_key)
            current_policy = policies_state["policies"].get(pending["agent_id"], "NORMAL")
            st.selectbox(
                "Enforcement policy", ["NORMAL", "DOWNGRADE"], index=int(current_policy == "DOWNGRADE"),
                key=f"policy_{incident_id}",
                help="Blocking this agent would prevent the second deployment from testing the same regression.",
            )
            st.form_submit_button(
                "Verify Fix & Retain in Hindsight", type="primary", disabled=not (api_available and can_edit),
                on_click=verify_learning_fix, args=(pending,),
            )
            if st.form_submit_button("Dismiss and end simulation", disabled=not (api_available and can_edit)):
                try:
                    api_post(f"/api/incidents/{incident_id}/dismiss")
                    st.rerun()
                except requests.RequestException as exc:
                    st.error(f"Could not dismiss incident. {exc}")

    if latest:
        with st.expander("Investigation details · " + latest["agent_id"], expanded=False):
            record = dict(latest)
            request_row = db.one("SELECT * FROM requests WHERE id=?", (latest["request_id"],))
            if request_row:
                record.update(dict(request_row))
            st.write(latest["reason"])
            if record.get("error_log"):
                st.code(record["error_log"])
            st.markdown("**Recalled memory**")
            st.text(latest.get("recalled_memory") or "Waiting for the investigation to finish.")
            st.markdown("**Recommended fix**")
            st.text(latest.get("recommended_fix") or "Waiting for the investigation to finish.")
            st.caption(f"Memory source: {latest.get('memory_source') or 'Pending'} · Bank: {memory.BANK_ID}")
            if st.button("Compare Groq with Hindsight", key=f"compare_{latest['id']}"):
                stateless = groq_client.diagnose_without_memory(record)
                advice = memory.investigate_incident(record, latest["id"])
                with_mem = advice.get("groq_diagnosis") or advice
                c1, c2 = st.columns(2)
                with c1:
                    st.markdown("**Without Memory (Stateless Groq)**")
                    st.caption(
                        f"Service: {record.get('service_name') or record.get('project')} · "
                        f"Commit: {record.get('commit_sha') or record.get('deploy_sha') or '—'}"
                    )
                    st.json({
                        "root_cause": stateless.get("root_cause"),
                        "recommended_fix": stateless.get("recommended_fix"),
                        "suggested_policy": stateless.get("suggested_policy"),
                        "confidence": stateless.get("confidence"),
                        "source": stateless.get("source"),
                    })
                with c2:
                    st.markdown("**With Hindsight Memory (Phylax Symbiote)**")
                    st.caption(f"Memory source: {advice['source']} · Bank: {memory.BANK_ID}")
                    st.json({
                        "root_cause": with_mem.get("root_cause"),
                        "recommended_fix": with_mem.get("recommended_fix") or advice.get("recommended_fix"),
                        "suggested_policy": with_mem.get("suggested_policy") or advice.get("suggested_policy"),
                        "confidence": with_mem.get("confidence", 0.94),
                        "source": with_mem.get("source") or advice.get("source"),
                    })

    incidents_col, deploy_col = st.columns([1.2, 1])
    with incidents_col:
        st.markdown('<div class="section-title">Incidents queue</div>', unsafe_allow_html=True)
        if incidents:
            st.dataframe(
                pd.DataFrame(incidents)[["created_at", "status", "incident_type", "project", "agent_id", "deploy_sha"]],
                width="stretch", hide_index=True,
            )
            for incident in incidents:
                if incident["status"] != "OPEN" or simulator.is_learning_start(incident):
                    continue
                deployment = f" · {incident['deploy_sha']}" if incident.get("deploy_sha") else ""
                with st.expander(
                    f"Verify: {incident['incident_type']} · {incident['agent_id']}{deployment}",
                    expanded=incident == latest,
                ):
                    policy_default = "BLOCK" if incident["incident_type"] in {"agent_policy_block", "kill_switch_triggered"} else "DOWNGRADE"
                    policy_choice = st.selectbox(
                        "Enforcement policy", ["BLOCK", "DOWNGRADE", "NORMAL"],
                        index=["BLOCK", "DOWNGRADE", "NORMAL"].index(policy_default),
                        key=f"policy_{incident['id']}",
                    )
                    fix_note = st.text_input(
                        "Verified resolution note",
                        value=incident.get("recommended_fix") or (
                            "Strip redundant history turns, inject guardrail, and route routine support tickets to low-cost tier."
                        ),
                        key=f"fix_{incident['id']}",
                    )
                    verify_col, dismiss_col = st.columns(2)
                    if verify_col.button("Verify Fix & Retain in Hindsight", type="primary", key=f"verify_{incident['id']}", disabled=not can_edit):
                        try:
                            if api_available:
                                result = api_post(
                                    f"/api/incidents/{incident['id']}/verify",
                                    {"policy": policy_choice, "fix_note": fix_note},
                                    timeout=memory.TIMEOUT_SECONDS + 5,
                                )
                            else:
                                result = memory.save_verified_fix(
                                    incident,
                                    fix_note=fix_note,
                                    policy_applied=policy_choice,
                                    incident_id=incident["id"],
                                )
                            st.success(f"Verified; resolution stored in {result['stored_in']}.")
                            st.rerun()
                        except (requests.RequestException, ValueError) as exc:
                            st.error(f"Verification failed: {exc}")
                    if dismiss_col.button("Dismiss", key=f"dismiss_{incident['id']}", disabled=not can_edit):
                        try:
                            if api_available:
                                api_post(f"/api/incidents/{incident['id']}/dismiss")
                            else:
                                db.update_incident(incident["id"], {"status": "DISMISSED"})
                            st.rerun()
                        except requests.RequestException as exc:
                            st.error(f"Could not dismiss incident: {exc}")
        else:
            st.info("No incidents have been raised.")

    with deploy_col:
        st.markdown('<div class="section-title">Deployments timeline</div>', unsafe_allow_html=True)
        if deployments:
            deployment_df = pd.DataFrame(deployments)
            st.dataframe(
                deployment_df[["created_at", "project", "deploy_sha", "author", "spend_after_deploy", "request_count"]],
                width="stretch", hide_index=True,
            )
        else:
            st.caption("Deployment SHAs appear here after CI/CD webhooks are received.")

    with st.expander(f"Spend forecasts · {len(forecasts)} projects"):
        st.dataframe(pd.DataFrame(list(forecasts.values())), width="stretch", hide_index=True)

    with st.expander(f"Outcome-based cost intelligence · {len(outcomes)} agents"):
        if outcomes:
            st.dataframe(pd.DataFrame(outcomes), width="stretch", hide_index=True)
        else:
            st.caption("Tag request outcomes (`success` / `failure`) via `x-phylax-outcome` or below to compute Cost per Successful Task.")
        if history and can_edit:
            recent_ids = [row["id"] for row in history[:25]]
            oc1, oc2, oc3 = st.columns([2, 1, 1])
            selected_req = oc1.selectbox("Request ID", recent_ids, key="outcome_req_id")
            selected_outcome = oc2.selectbox("Outcome", ["success", "failure"], key="outcome_value")
            if oc3.button("Record outcome", key="record_outcome_btn", width="stretch"):
                try:
                    if api_available:
                        api_post(f"/api/requests/{selected_req}/outcome", {"outcome": selected_outcome})
                    else:
                        gatekeeper.record_outcome(selected_req, selected_outcome)
                    st.rerun()
                except (requests.RequestException, ValueError, LookupError) as exc:
                    st.error(f"Could not record outcome: {exc}")

    with st.expander(f"Gateway API keys · {len(gateway_keys)} issued"):
        if gateway_keys:
            st.dataframe(pd.DataFrame(gateway_keys), width="stretch", hide_index=True)
        else:
            st.caption("No gateway API keys issued yet. Set REQUIRE_GATEWAY_AUTH=true to enforce scoped keys on /v1/chat/completions.")
        if can_edit:
            with st.form("create_gateway_key_form", clear_on_submit=True):
                k1, k2, k3 = st.columns([1.4, 1, 1])
                key_name = k1.text_input("Key label", placeholder="refund-agent-prod")
                key_project = k2.selectbox("Project scope", list(budgets), key="new_key_project") or "Support-Bot"
                key_agent = k3.text_input("Agent scope (optional)", placeholder="refund-agent")
                if st.form_submit_button("Generate Gateway API Key", type="primary"):
                    try:
                        if api_available:
                            created_key = api_post(
                                "/api/keys",
                                {"name": key_name, "project": key_project, "agent_id": key_agent},
                            )
                        else:
                            created_key = auth.create_gateway_key(
                                name=key_name,
                                project=key_project,
                                agent_id=key_agent,
                                created_by=str(user.get("email") or ""),
                            )
                        st.session_state["last_created_gateway_key"] = created_key["api_key"]
                        st.rerun()
                    except (requests.RequestException, ValueError) as exc:
                        st.error(f"Could not create key: {exc}")
        if new_key := st.session_state.pop("last_created_gateway_key", None):
            st.success("Copy your new gateway key now — it will not be shown again:")
            st.code(new_key, language="text")

    if is_admin:
        with st.expander("Encrypted Provider Key Vault (Admin)", icon=":material/vpn_key:"):
            vault_rows = vault.list_provider_secrets()
            st.dataframe(pd.DataFrame(vault_rows), width="stretch", hide_index=True)
            with st.form("vault_secret_form", clear_on_submit=True):
                vc1, vc2 = st.columns([1, 2])
                sel_provider = vc1.selectbox("Provider", list(vault.SUPPORTED_PROVIDERS), key="vault_provider")
                secret_val = vc2.text_input("Provider API Key", type="password", placeholder="sk-...")
                if st.form_submit_button("Encrypt & Save to Vault", type="primary"):
                    try:
                        if api_available:
                            api_put(f"/api/secrets/{sel_provider}", {"api_key": secret_val})
                        else:
                            vault.set_provider_secret(
                                sel_provider,
                                secret_val,
                                updated_by=str(user.get("email") or ""),
                            )
                        st.success(f"Encrypted {sel_provider} key saved to vault.")
                        st.rerun()
                    except (requests.RequestException, ValueError) as exc:
                        st.error(f"Could not save secret: {exc}")

    with st.expander(f"Notification channels & alert logs · {len(notif_channels)} configured"):
        if notif_channels:
            st.dataframe(pd.DataFrame(notif_channels), width="stretch", hide_index=True)
        else:
            st.caption("Configure Slack, Telegram, Email, or signed Webhook channels for instant incident & kill-switch alerts.")
        if can_edit:
            with st.form("create_notif_channel_form", clear_on_submit=True):
                nc1, nc2, nc3, nc4 = st.columns([1.2, 0.9, 1.8, 1.1])
                ch_name = nc1.text_input("Channel name", placeholder="Ops Slack")
                ch_type = nc2.selectbox("Type", ["slack", "telegram", "webhook", "email"], key="notif_type")
                ch_target = nc3.text_input("Target (URL / bot_token:chat_id / email)", placeholder="https://hooks.slack.com/...")
                ch_secret = nc4.text_input("Secret (optional)", type="password")
                if st.form_submit_button("Add Notification Channel", type="primary"):
                    try:
                        if api_available:
                            api_post(
                                "/api/notifications/channels",
                                {"name": ch_name, "channel_type": ch_type, "target": ch_target, "secret": ch_secret},
                            )
                        else:
                            notifications.create_channel(
                                name=ch_name,
                                channel_type=ch_type,
                                target=ch_target,
                                secret=ch_secret,
                                created_by=str(user.get("email") or ""),
                            )
                        st.success("Notification channel added.")
                        st.rerun()
                    except (requests.RequestException, ValueError) as exc:
                        st.error(f"Could not add channel: {exc}")
            if notif_channels and st.button("Send Test Alert", key="send_test_alert_btn"):
                try:
                    res = (
                        api_post("/api/notifications/test", {"title": "Phylax Test Alert", "message": "Channel check"})
                        if api_available
                        else {"deliveries": notifications.dispatch_alert("test_alert", "Phylax Test Alert", {"message": "Channel check"})}
                    )
                    st.info(f"Dispatched {len(res.get('deliveries', []))} notification(s).")
                    st.rerun()
                except requests.RequestException as exc:
                    st.error(f"Test dispatch failed: {exc}")
        if notif_logs:
            st.markdown("**Recent alert deliveries**")
            st.dataframe(pd.DataFrame(notif_logs), width="stretch", hide_index=True)

    with st.expander("Workflow, user & organization cost analytics", icon=":material/analytics:"):
        tab_wf, tab_usr, tab_org = st.tabs(["By Workflow (Trace)", "By User / Owner", "By Organization"])
        with tab_wf:
            wf_rows = analytics_breakdown.get("by_workflow", [])
            if wf_rows:
                st.dataframe(pd.DataFrame(wf_rows), width="stretch", hide_index=True)
            else:
                st.caption("No workflow trace data recorded yet.")
        with tab_usr:
            usr_rows = analytics_breakdown.get("by_user", [])
            if usr_rows:
                st.dataframe(pd.DataFrame(usr_rows), width="stretch", hide_index=True)
            else:
                st.caption("No user-scoped attribution recorded yet.")
        with tab_org:
            org_rows = analytics_breakdown.get("by_org", [])
            if org_rows:
                st.dataframe(pd.DataFrame(org_rows), width="stretch", hide_index=True)
            else:
                st.caption("No organization breakdown recorded yet.")

    with st.expander(f"Organizations (Multi-Tenancy) · {len(orgs)} tenant(s)", icon=":material/corporate_fare:"):
        if orgs:
            st.dataframe(pd.DataFrame(orgs), width="stretch", hide_index=True)
        if is_admin:
            with st.form("create_org_form", clear_on_submit=True):
                oc1, oc2, oc3 = st.columns([1.4, 1.2, 0.8])
                org_name = oc1.text_input("Organization name", placeholder="Acme FinOps")
                org_slug = oc2.text_input("Tenant slug", placeholder="acme-finops")
                org_plan = oc3.selectbox("Plan", ["pro", "enterprise", "starter"], key="org_plan_sel")
                if st.form_submit_button("Create Organization", type="primary"):
                    try:
                        if api_available:
                            api_post("/api/orgs", {"name": org_name, "slug": org_slug, "plan": org_plan})
                        else:
                            db.create_organization(org_name, org_slug, plan=org_plan)
                        st.success(f"Created organization '{org_slug or org_name}'.")
                        st.rerun()
                    except (requests.RequestException, ValueError) as exc:
                        st.error(f"Could not create organization: {exc}")

    with st.expander(f"Verified memory bank · {len(memories)} entries"):
        if memories:
            st.dataframe(pd.DataFrame(memories), width="stretch", hide_index=True)
        else:
            st.caption("Verified remediations will be listed here.")

    tab_learning, tab_telemetry = st.tabs(["Hindsight Learning Log", "Full telemetry ledger"])
    with tab_learning:
        if memories:
            st.dataframe(pd.DataFrame(memories), width="stretch", hide_index=True)
        else:
            st.caption("No memories retained yet.")
    with tab_telemetry:
        st.dataframe(request_df, width="stretch", hide_index=True)


def main() -> None:
    proxy_online, auth_cfg = _auth_config()
    current_user = _resolve_session_user(proxy_online)
    if current_user is None:
        _render_auth_gate(proxy_online, bool(auth_cfg.get("allow_demo_login")))
        st.stop()
    state = _load_dashboard_data()
    _render_unified_dashboard(state, current_user, proxy_online)


main()
