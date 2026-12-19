"""Tests for P1 upgrades: semantic loop detection, complexity routing, cross-agent Hindsight, forecasting, and notifications."""

from __future__ import annotations

import hashlib
import hmac
import json
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

import auth
import database as db
import memory
import notifications
import proxy
import symbiote


@pytest.fixture
def p1_client(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "p1-test.db")
    monkeypatch.setattr(memory, "_get_client", Mock(side_effect=ConnectionError("offline test")))
    monkeypatch.setenv("GROQ_API_KEY", "")
    monkeypatch.setenv("REQUIRE_API_AUTH", "true")
    monkeypatch.setenv("REQUIRE_GATEWAY_AUTH", "false")
    symbiote.clear_cache()
    db.initialize()
    try:
        with TestClient(proxy.app) as client:
            session = auth.register_user(
                full_name="P1 Admin",
                email="p1-admin@example.com",
                password="Password123",
                confirm_password="Password123",
                role="admin",
            )
            client.headers["Authorization"] = f"Bearer {session['token']}"
            client.post("/api/reset")
            yield client
    finally:
        symbiote.clear_cache()
        db.close_connections()


def test_semantic_repetition_loop_is_blocked(p1_client):
    paraphrases = [
        "Please check refund eligibility status for customer order number 4821 immediately",
        "Check refund eligibility status for customer order number 4821 right now",
        "Verify refund eligibility status for customer order number 4821 again",
    ]
    for idx in range(2):
        res = p1_client.post(
            "/v1/chat/completions",
            headers={"x-guardian-trace-id": "sem-trace-1", "x-guardian-agent-id": "loop-agent"},
            json={
                "model": "gpt-6.3-astra",
                "messages": [{"role": "user", "content": paraphrases[idx]}],
                "guardian_input_tokens": 400,
                "guardian_output_tokens": 100,
            },
        )
        assert res.status_code == 200

    blocked = p1_client.post(
        "/v1/chat/completions",
        headers={"x-guardian-trace-id": "sem-trace-1", "x-guardian-agent-id": "loop-agent"},
        json={
            "model": "gpt-6.3-astra",
            "messages": [{"role": "user", "content": paraphrases[2]}],
            "guardian_input_tokens": 400,
            "guardian_output_tokens": 100,
        },
    )
    assert blocked.status_code == 429
    assert blocked.json()["guardian"]["incident_type"] == "runaway_loop"
    assert "semantic repetition" in blocked.json()["error"]["message"].lower()


def test_complexity_based_auto_routing(p1_client):
    # Low-complexity routine prompt on flagship model -> auto-routed to gemini-3.5-flash-lite
    low = p1_client.post(
        "/v1/chat/completions",
        headers={"x-guardian-agent-id": "router-agent", "x-phylax-auto-route": "true"},
        json={
            "model": "gpt-6.3-astra",
            "messages": [{"role": "user", "content": "Summarize this short customer greeting."}],
            "guardian_input_tokens": 200,
            "guardian_output_tokens": 80,
        },
    )
    assert low.status_code == 200
    assert "ROUTED_COMPLEXITY" in low.headers["x-phylax-actions"]
    assert low.headers["x-guardian-model"] == "gemini-3.5-flash-lite"
    assert low.json()["phylax"]["complexity"]["complexity"] == "low"
    assert low.json()["phylax"]["cost_saved_usd"] > 0

    # High-complexity prompt (tools + reasoning keywords + long context) stays on flagship model
    high = p1_client.post(
        "/v1/chat/completions",
        headers={"x-guardian-agent-id": "router-agent", "x-phylax-auto-route": "true"},
        json={
            "model": "gpt-6.3-astra",
            "messages": [{"role": "user", "content": "Architect and debug distributed SQL schema migration for concurrency safety."}],
            "tools": [{"type": "function", "function": {"name": "inspect_schema", "parameters": {"type": "object"}}}],
            "guardian_input_tokens": 6000,
            "guardian_output_tokens": 600,
        },
    )
    assert high.status_code == 200
    assert high.headers["x-guardian-model"] == "gpt-6.3-astra"
    assert high.json()["phylax"]["complexity"]["complexity"] == "high"


def test_cross_agent_hindsight_rule_matching(p1_client, monkeypatch):
    # Verify a Hindsight remediation for refund-agent mentioning support_prompt + full_history_enabled
    p1_client.post("/webhooks/deploy", json={"project": "Support-Bot", "deploy_sha": "sha-1"})
    p1_client.post(
        "/v1/chat/completions",
        headers={"x-guardian-project": "Support-Bot", "x-guardian-agent-id": "refund-agent", "x-guardian-deploy-sha": "sha-1"},
        json={"model": "gpt-6.3-astra", "messages": [{"role": "user", "content": "bloat"}], "guardian_input_tokens": 18000, "guardian_output_tokens": 2000},
    )
    incident = p1_client.get("/api/incidents").json()[0]
    sdk = SimpleNamespace(
        retain=Mock(return_value=SimpleNamespace(success=True)),
        recall=Mock(return_value=SimpleNamespace(results=[])),
        reflect=Mock(return_value=SimpleNamespace(text="Disable full_history_enabled in support_prompt.")),
    )
    monkeypatch.setattr(memory, "_bank_client", lambda: nullcontext(sdk))
    verify = p1_client.post(
        f"/api/incidents/{incident['id']}/verify",
        json={"policy": "DOWNGRADE", "fix_note": "Disable full_history_enabled in support_prompt and trim ticket history."},
    )
    assert verify.status_code == 200

    # A brand-new agent (billing-agent) hits the same support_prompt / full_history_enabled regression -> steered automatically!
    cross = p1_client.post(
        "/v1/chat/completions",
        headers={"x-guardian-project": "Code-Helper", "x-guardian-agent-id": "billing-agent"},
        json={
            "model": "gpt-6.3-astra",
            "service_name": "support_prompt",
            "error_log": "PromptTokenOverflow: full_history_enabled=True in support_prompt.py",
            "messages": [
                {"role": "system", "content": "You are billing-agent."},
                {"role": "user", "content": "Old ticket dump 1 " + ("z" * 120)},
                {"role": "assistant", "content": "Old reply 1"},
                {"role": "user", "content": "Issue invoice receipt for #881."},
            ],
        },
    )
    assert cross.status_code == 200
    phylax = cross.json()["phylax"]
    assert phylax["mode"] == "WARM_MEMORY"
    assert phylax["cross_agent_memory"] is True
    assert phylax["routed_model"] == "gemini-3.5-flash-lite"
    assert phylax["tokens_saved"] > 0


def test_predictive_forecast_risk_and_velocity(p1_client):
    p1_client.put("/api/budgets/Support-Bot", json={"limit_usd": 0.001})
    p1_client.post(
        "/v1/chat/completions",
        headers={"x-guardian-project": "Support-Bot", "x-guardian-agent-id": "burn-agent"},
        json={
            "model": "gemini-3.5-flash-lite",
            "messages": [{"role": "user", "content": "Burn budget"}],
            "guardian_input_tokens": 1000,
            "guardian_output_tokens": 2000,
        },
    )
    forecast = p1_client.get("/api/forecasts").json()["Support-Bot"]
    assert forecast["percent_used"] >= 85.0
    assert forecast["risk_level"] == "CRITICAL"
    assert forecast["projected_exhaustion_at"] is not None
    assert forecast["velocity_trend"] in {"accelerating", "steady", "cooling"}


def test_multi_channel_notifications_and_kill_switch_dispatch(p1_client, monkeypatch):
    deliveries_seen = []

    class FakeHttpResp:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def fake_urlopen(req, timeout=5):
        deliveries_seen.append({
            "url": req.full_url,
            "headers": {k.lower(): v for k, v in req.header_items()},
            "body": req.data,
        })
        return FakeHttpResp()

    monkeypatch.setattr(notifications.urllib.request, "urlopen", fake_urlopen)

    slack = p1_client.post(
        "/api/notifications/channels",
        json={"name": "Ops Slack", "channel_type": "slack", "target": "https://hooks.slack.test/services/T0/B0/XYZ"},
    )
    assert slack.status_code == 200
    tg = p1_client.post(
        "/api/notifications/channels",
        json={"name": "OnCall TG", "channel_type": "telegram", "target": "123456:BOT_TOKEN"},
    )
    assert tg.status_code == 200
    hook = p1_client.post(
        "/api/notifications/channels",
        json={"name": "Pager Webhook", "channel_type": "webhook", "target": "https://alerts.test/hook", "secret": "wh-secret"},
    )
    assert hook.status_code == 200

    # Test dispatch
    test_res = p1_client.post("/api/notifications/test", json={"title": "Smoke", "message": "Check"}).json()
    assert test_res["sent"] == 3
    assert len(deliveries_seen) == 3

    # Verify signed webhook HMAC matches
    wh_call = next(item for item in deliveries_seen if item["url"] == "https://alerts.test/hook")
    expected_sig = "sha256=" + hmac.new(b"wh-secret", wh_call["body"], hashlib.sha256).hexdigest()
    assert wh_call["headers"]["x-phylax-signature"] == expected_sig

    # Activating a kill switch also dispatches an alert automatically
    p1_client.post(
        "/api/kill-switches/toggle",
        json={"scope_type": "agent", "scope_value": "refund-agent", "active": True, "reason": "Test alert"},
    )
    logs = p1_client.get("/api/notifications/logs").json()
    assert any(entry["event_type"] == "kill_switch_activated" and entry["status"] == "SENT" for entry in logs)

    # Delete channel
    assert p1_client.delete(f"/api/notifications/channels/{slack.json()['id']}").status_code == 200
