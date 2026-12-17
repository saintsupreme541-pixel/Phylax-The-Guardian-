"""Streamlit FinOps and governance control center for the Guardian API."""

from __future__ import annotations

import html
import os
from pathlib import Path

import pandas as pd
import requests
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
    # Local runs may not have Streamlit secrets configured. load_dotenv below
    # remains the normal development path.
    pass

import auth
import simulator
import database as db
import gatekeeper
import groq_client
import memory

import guardian_ui as ui
from guardian_art import icon, logo

try:
    from streamlit_autorefresh import st_autorefresh
except ImportError:
    st_autorefresh = None

EXTERNAL_API_URL = os.getenv("GUARDIAN_API_URL", "").strip()
API_URL = EXTERNAL_API_URL or "http://localhost:8000"
API_URL = API_URL.rstrip("/")
DIRECT_LOCAL_MODE = not bool(EXTERNAL_API_URL)

st.set_page_config(
    page_title="AI Usage & Cost Guardian",
    page_icon="🛡️",
    layout="wide",
    initial_sidebar_state="auto",
)

st.html(Path(__file__).with_name("guardian.css"))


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


def _auth_config() -> tuple[bool, dict]:
    try:
        resp = requests.get(f"{API_URL}/api/auth/config", timeout=3)
        if resp.ok:
            return True, resp.json()
    except requests.RequestException:
        pass
    return False, {"allow_demo_login": auth.allow_demo_login(), "require_api_auth": auth.require_api_auth()}


def _resolve_session_user(proxy_online: bool) -> dict | None:
    token = st.session_state.get("auth_token")
    if not token:
        return None
    if proxy_online:
        try:
            resp = requests.get(f"{API_URL}/api/auth/me", headers=_auth_headers(), timeout=4)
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


def _perform_login(proxy_online: bool, email: str, password: str) -> dict:
    if proxy_online:
        resp = requests.post(
            f"{API_URL}/api/auth/login",
            json={"email": email, "password": password},
            timeout=6,
        )
        if not resp.ok:
            raise ValueError(_extract_http_detail(resp))
        return resp.json()
    return auth.authenticate_user(email=email, password=password)


def _perform_register(
    proxy_online: bool, full_name: str, email: str, password: str, confirm_password: str
) -> dict:
    if proxy_online:
        resp = requests.post(
            f"{API_URL}/api/auth/register",
            json={
                "full_name": full_name,
                "email": email,
                "password": password,
                "confirm_password": confirm_password,
            },
            timeout=6,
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


def _perform_demo_login(proxy_online: bool) -> dict:
    if proxy_online:
        resp = requests.post(f"{API_URL}/api/auth/demo", json={}, timeout=6)
        if not resp.ok:
            raise ValueError(_extract_http_detail(resp))
        return resp.json()
    return auth.login_demo_workspace()


def _perform_logout(proxy_online: bool) -> None:
    token = st.session_state.get("auth_token")
    if token:
        if proxy_online:
            try:
                requests.post(f"{API_URL}/api/auth/logout", headers=_auth_headers(), timeout=4)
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
            '<div><h1>Intelligent AI Usage &amp; Cost Guardian</h1>'
            '<p class="auth-sub">Sign in to monitor spend, policies, and Hindsight memory</p>'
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


_proxy_online, _auth_cfg = _auth_config()
current_user = _resolve_session_user(_proxy_online)
if current_user is None:
    _render_auth_gate(_proxy_online, bool(_auth_cfg.get("allow_demo_login")))
    st.stop()


def api_get(session: requests.Session, path: str, *, timeout: float = 5):
    response = session.get(f"{API_URL}{path}", headers=_auth_headers(), timeout=(5, timeout))
    response.raise_for_status()
    return response.json()


def api_put(path: str, payload: dict):
    response = requests.put(f"{API_URL}{path}", json=payload, headers=_auth_headers(), timeout=5)
    response.raise_for_status()
    return response.json()


def api_post(path: str, payload: dict | None = None, *, timeout: float = 8):
    response = requests.post(f"{API_URL}{path}", json=payload or {}, headers=_auth_headers(), timeout=(5, timeout))
    response.raise_for_status()
    return response.json()


def start_learning_curve():
    try:
        simulator.run_scenario("learning_curve", API_URL)
    except (requests.RequestException, ValueError) as exc:
        st.session_state.learning_error = f"Step 1 failed. {exc}"


def send_followup(incident_id: str, request: dict):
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


def verify_learning_fix(incident: dict):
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


api_available = True
try:
    # Reuse the proxy connection while refreshing the dashboard after each step.
    with requests.Session() as session:
        health = api_get(session, "/health", timeout=2 * memory.PROBE_TIMEOUT_SECONDS + 5)
        metrics = api_get(session, "/api/metrics")
        history = api_get(session, "/api/history?limit=500")
        forecasts = api_get(session, "/api/forecasts")
        incidents = api_get(session, "/api/incidents")
        policies_state = api_get(session, "/api/policies")
        deployments = api_get(session, "/api/deployments")
        memories = api_get(session, "/api/memory")
except requests.RequestException:
    api_available = False
    metrics = gatekeeper.get_metrics()
    history = gatekeeper.get_history()
    forecasts = {p: gatekeeper.get_forecast(p) for p in ("Support-Bot", "Marketing-AI", "Code-Helper")}
    incidents = db.rows("SELECT * FROM incidents ORDER BY created_at DESC")
    policies_state = {
        "budgets": db.get_budgets(),
        "max_steps": int(db.get_setting("max_steps") or 4),
        "policies": gatekeeper.get_active_policies(),
    }
    deployments = db.rows("SELECT * FROM deployments ORDER BY created_at DESC")
    memories = memory.get_memory_log()
    health = {"mock_upstream": True, "memory": memory.get_connection_status()}

if not api_available and EXTERNAL_API_URL:
    st.markdown(
        '<span style="display:inline-block;color:#94a3b8;font-size:.78rem;'
        'border:1px solid #334155;border-radius:999px;padding:.12rem .55rem;">'
        'Proxy offline · external API configured</span>',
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
    # A lost HTTP response can still mean the proxy accepted the second request.
    st.session_state.pop("learning_retry")
    retry = None

def save_budgets(changes: dict, steps: int | None = None):
    try:
        for project, limit in changes.items():
            if budgets[project] != limit:
                api_put(f"/api/budgets/{project}", {"limit_usd": limit})
        if steps is not None and steps != policies_state["max_steps"]:
            api_put("/api/settings/max-steps", {"max_steps": steps})
    except requests.RequestException as exc:
        st.error(f"Could not save guardrails. {exc}")
    else:
        st.rerun()


def simulation_button(title: str, scenario: str, symbol: str):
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


user_role = str(current_user.get("role", "viewer")).lower()
can_edit = user_role in {"engineer", "admin"}
is_admin = user_role == "admin"

budgets = policies_state["budgets"]
hindsight_status = health.get("memory") or memory.get_connection_status()
with st.sidebar:
    st.html(ui.brand())
    safe_name = html.escape(str(current_user.get("full_name") or "User"))
    safe_email = html.escape(str(current_user.get("email") or ""))
    safe_role = html.escape(user_role.upper())
    st.html(
        '<div style="background:#0a1631;border:1px solid #233d6f;border-radius:10px;padding:10px 12px;margin:6px 0 4px;">'
        f'<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">'
        f'<strong style="color:#f8fafc;font-size:0.9rem;">{safe_name}</strong>'
        f'<span style="background:#10b98122;color:#34d399;border:1px solid #10b98155;'
        f'border-radius:999px;padding:1px 8px;font-size:0.7rem;font-weight:700;">{safe_role}</span></div>'
        f'<div style="color:#94a3b8;font-size:0.78rem;margin-top:2px;word-break:break-all;">{safe_email}</div></div>'
    )
    if st.button("Sign Out", key="auth_sign_out", icon=":material/logout:", width="stretch"):
        _perform_logout(_proxy_online)
        st.rerun()
    if not can_edit:
        st.caption("Viewer mode: read-only access to dashboards and memory logs.")
    with st.expander("Budget Controls", icon=":material/account_balance_wallet:", expanded=True, key="budgets"):
        budget = float(budgets.get("Support-Bot", 5))
        limit = int(policies_state["max_steps"])
        support = st.slider(
            f"Support-Bot Budget (${st.session_state.get('support_budget', budget):.2f})",
            min_value=0.1, max_value=max(10.0, budget), value=budget, step=.1,
            format="$%.2f", key="support_budget", disabled=not can_edit,
        )
        max_steps = st.slider(
            f"Max Loop Steps ({st.session_state.get('loop_limit', limit)})",
            min_value=1, max_value=max(15, limit), value=limit, key="loop_limit", disabled=not can_edit,
        )
        if can_edit and (support != budget or max_steps != limit) and st.button("Save guardrails", width="stretch"):
            save_budgets({"Support-Bot": support}, max_steps)

    st.html(f'<div class="side-title">{icon("play")}Simulation Controls</div>')
    simulation_button("Send Normal Traffic", "normal", ":material/send:")
    simulation_button("Simulate Runaway Agent Loop", "runaway_loop", ":material/sync:")
    simulation_button("Simulate Bad Code Deploy (v2.4)", "bad_deploy", ":material/code:")
    st.button(
        "2-step learning curve", icon=":material/psychology:", key="scenario_learning_curve", width="stretch",
        disabled=bool(pending or retry or not api_available or not can_edit), on_click=start_learning_curve,
        help="Step 2 starts automatically once Hindsight Cloud saves your fix.",
    )
    if pending:
        st.caption("Step 1 of 2 · Waiting for you to verify the fix on the dashboard.")
    elif not api_available:
        st.caption("Start the FastAPI proxy to run the learning curve.")

    st.html('<div class="connection-top">' + ui.connection(hindsight_status) + '</div>')
    hindsight_error = hindsight_status.get("last_error") or hindsight_status.get("detail")
    if hindsight_error:
        st.text(hindsight_error)
    if api_available and memory.last_error and memory.last_error != hindsight_error:
        st.text(memory.last_error)

    with st.expander("All budgets & limits", icon=":material/tune:"):
        with st.form("guardrail_settings"):
            changes = {
                name: st.number_input(f"{name} budget ($)", min_value=.1, value=float(value), step=.5)
                for name, value in budgets.items()
            }
            steps = st.number_input("Maximum trace steps", min_value=1, max_value=100, value=limit)
            if st.form_submit_button("Save all guardrails", width="stretch", disabled=not can_edit):
                save_budgets(changes, steps)

    with st.expander("More simulations", icon=":material/science:"):
        simulation_button("Simulate Budget Burst", "budget_burst", ":material/bolt:")
        simulation_button("Test Refund-Agent Policy", "policy_test", ":material/policy:")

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
            api_post("/api/reset")
            st.rerun()
        except requests.RequestException as exc:
            st.error(f"Could not reset demo. {exc}")


latest = pending or next((item for item in incidents if item["status"] == "OPEN"), None)
request_df = pd.DataFrame(history)
st.html(ui.overview(
    metrics, forecasts, budgets, history, [profile["agent_id"] for profile in simulator.PROFILES],
    latest, bool(pending), api_available,
))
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
            c1, c2 = st.columns(2)
            with c1:
                st.markdown("**Stateless Groq Agent (No Memory)**")
                st.write(stateless)
            with c2:
                st.markdown("**Cost Guardian (Groq + Hindsight Memory)**")
                st.write(advice.get("groq_diagnosis") or advice)
                st.caption(f"Memory source: {advice['source']} · Bank: {memory.BANK_ID}")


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
                policy_default = "BLOCK" if incident["incident_type"] in {"deployment_cost_spike", "agent_policy_block"} else "DOWNGRADE"
                policy_choice = st.selectbox(
                    "Enforcement policy", ["BLOCK", "DOWNGRADE", "NORMAL"],
                    index=["BLOCK", "DOWNGRADE", "NORMAL"].index(policy_default),
                    key=f"policy_{incident['id']}",
                )
                fix_note = st.text_input(
                    "Verified resolution note",
                    value=incident.get("recommended_fix", ""),
                    key=f"fix_{incident['id']}",
                )
                verify_col, dismiss_col = st.columns(2)
                if verify_col.button("Verify Fix & Retain in Hindsight", type="primary", key=f"verify_{incident['id']}", disabled=not can_edit):
                    try:
                        result = api_post(
                            f"/api/incidents/{incident['id']}/verify",
                            {"policy": policy_choice, "fix_note": fix_note},
                            timeout=memory.TIMEOUT_SECONDS + 5,
                        )
                        st.success(f"Verified; resolution stored in {result['stored_in']}.")
                        st.rerun()
                    except requests.RequestException as exc:
                        st.error(f"Verification failed: {exc}")
                if dismiss_col.button("Dismiss", key=f"dismiss_{incident['id']}", disabled=not can_edit):
                    try:
                        api_post(f"/api/incidents/{incident['id']}/dismiss")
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

with st.expander(f"Verified memory bank · {len(memories)} entries"):
    if memories:
        st.dataframe(pd.DataFrame(memories), width="stretch", hide_index=True)
    else:
        st.caption("Verified remediations will be listed here.")

tab_learning, tab_telemetry = st.tabs(["Hindsight Learning Log", "Full telemetry ledger"])
with tab_learning:
    learning_log = memory.get_memory_log()
    if learning_log:
        st.dataframe(pd.DataFrame(learning_log), width="stretch", hide_index=True)
    else:
        st.caption("No memories retained yet.")
with tab_telemetry:
    st.dataframe(request_df, width="stretch", hide_index=True)
