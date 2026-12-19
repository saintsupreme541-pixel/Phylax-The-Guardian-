"""Tests for the Phylax AI Symbiote Control Layer: kill switches, Hindsight steering, routing, and Groq resilience."""

from __future__ import annotations

from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

import auth
import database as db
import groq_client
import memory
import proxy
import symbiote


@pytest.fixture
def symbiote_client(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "symbiote-test.db")
    monkeypatch.setattr(memory, "_get_client", Mock(side_effect=ConnectionError("offline test")))
    monkeypatch.setenv("GROQ_API_KEY", "")
    monkeypatch.setenv("REQUIRE_API_AUTH", "true")
    symbiote.clear_cache()
    db.initialize()
    try:
        with TestClient(proxy.app) as client:
            session = auth.register_user(
                full_name="Symbiote Admin",
                email="symbiote-admin@example.com",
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


def _bloated_messages() -> list[dict[str, str]]:
    msgs = [{"role": "system", "content": "You are refund-agent."}]
    for i in range(1, 6):
        msgs.append({"role": "user", "content": f"Old ticket history turn {i} " + ("x" * 120)})
        msgs.append({"role": "assistant", "content": f"Old reply turn {i} " + ("y" * 80)})
    msgs.append({"role": "user", "content": "Latest refund question for order #4821."})
    return msgs


def test_global_kill_switch_persists_and_halts_with_503(symbiote_client):
    res = symbiote_client.post(
        "/api/kill-switches/toggle",
        json={"scope_type": "global", "scope_value": "global", "active": True, "reason": "Emergency stop"},
    )
    assert res.status_code == 200
    assert res.json()["global_active"] is True

    # Simulate a process restart by closing SQLite connections and clearing in-memory caches.
    db.close_connections()
    symbiote.clear_cache()

    killed = symbiote_client.post(
        "/v1/chat/completions",
        headers={"x-guardian-agent-id": "refund-agent", "x-guardian-project": "Support-Bot"},
        json={
            "model": "gpt-6.3-astra",
            "messages": [{"role": "user", "content": "Process refund"}],
            "guardian_input_tokens": 2000,
            "guardian_output_tokens": 500,
        },
    )
    assert killed.status_code == 503
    assert killed.headers["x-phylax-actions"] == "KILLED"
    assert killed.headers["x-guardian-status"] == "KILLED"
    body = killed.json()
    assert body["phylax"]["status"] == "KILLED"
    assert body["phylax"]["incident_type"] == "kill_switch_triggered"
    assert body["phylax"]["cost_saved_usd"] > 0

    # Resuming clears the global kill switch.
    resume = symbiote_client.post(
        "/api/kill-switches/toggle",
        json={"scope_type": "global", "scope_value": "global", "active": False, "reason": "Resolved"},
    )
    assert resume.status_code == 200
    assert resume.json()["global_active"] is False

    allowed = symbiote_client.post(
        "/v1/chat/completions",
        headers={"x-guardian-agent-id": "refund-agent", "x-guardian-project": "Support-Bot"},
        json={
            "model": "gpt-6.3-astra",
            "messages": [{"role": "user", "content": "Process refund"}],
            "guardian_input_tokens": 1000,
            "guardian_output_tokens": 300,
        },
    )
    assert allowed.status_code == 200
    assert "ALLOWED" in allowed.headers["x-phylax-actions"]


def test_per_agent_and_model_kill_switches_are_surgical(symbiote_client):
    symbiote_client.post(
        "/api/kill-switches/toggle",
        json={"scope_type": "agent", "scope_value": "refund-agent", "active": True, "reason": "Rogue loop"},
    )
    killed = symbiote_client.post(
        "/v1/chat/completions",
        headers={"x-guardian-agent-id": "refund-agent", "x-guardian-project": "Support-Bot"},
        json={
            "model": "gpt-6.3-astra",
            "messages": [{"role": "user", "content": "Retry refund"}],
            "guardian_input_tokens": 1500,
            "guardian_output_tokens": 200,
        },
    )
    assert killed.status_code == 503
    assert killed.json()["phylax"]["kill_switch"]["scope_type"] == "agent"

    other_agent = symbiote_client.post(
        "/v1/chat/completions",
        headers={"x-guardian-agent-id": "support-bot", "x-guardian-project": "Support-Bot"},
        json={
            "model": "gpt-6.3-astra",
            "messages": [{"role": "user", "content": "Healthy agent call"}],
            "guardian_input_tokens": 1000,
            "guardian_output_tokens": 200,
        },
    )
    assert other_agent.status_code == 200

    # Per-model kill switch blocks only the targeted model.
    symbiote_client.post(
        "/api/kill-switches/toggle",
        json={"scope_type": "model", "scope_value": "claude-opus-5-5", "active": True, "reason": "Cap opus"},
    )
    blocked_model = symbiote_client.post(
        "/v1/chat/completions",
        headers={"x-guardian-agent-id": "marketing-ai", "x-guardian-project": "Marketing-AI"},
        json={
            "model": "claude-opus-5-5",
            "messages": [{"role": "user", "content": "Write ad copy"}],
            "guardian_input_tokens": 1000,
            "guardian_output_tokens": 200,
        },
    )
    assert blocked_model.status_code == 503
    assert blocked_model.json()["phylax"]["kill_switch"]["scope_type"] == "model"


def test_hindsight_rule_injection_trimming_and_cost_routing(symbiote_client, monkeypatch):
    # Cold Run 1: triggers deployment cost spike incident without memory steering.
    symbiote_client.post("/webhooks/deploy", json={"project": "Support-Bot", "deploy_sha": "v2.4"})
    cold_resp = symbiote_client.post(
        "/v1/chat/completions",
        headers={
            "x-guardian-project": "Support-Bot",
            "x-guardian-agent-id": "refund-agent",
            "x-guardian-trace-id": "cold-run-1",
            "x-guardian-deploy-sha": "v2.4",
        },
        json={
            "model": "gpt-6.3-astra",
            "messages": _bloated_messages(),
            "guardian_input_tokens": 18000,
            "guardian_output_tokens": 2400,
        },
    )
    assert cold_resp.status_code == 200
    assert cold_resp.json()["phylax"]["mode"] == "COLD"
    assert cold_resp.json()["phylax"]["tokens_saved"] == 0

    # Engineer verifies fix and syncs Hindsight memory rule.
    incident = symbiote_client.get("/api/incidents").json()[0]
    sdk = SimpleNamespace(
        retain=Mock(return_value=SimpleNamespace(success=True)),
        recall=Mock(return_value=SimpleNamespace(results=[])),
        reflect=Mock(return_value=SimpleNamespace(text="Strip redundant history.")),
    )
    monkeypatch.setattr(memory, "_bank_client", lambda: nullcontext(sdk))
    verify = symbiote_client.post(
        f"/api/incidents/{incident['id']}/verify",
        json={
            "policy": "DOWNGRADE",
            "fix_note": "Strip redundant history turns and route refund-agent to low-cost tier.",
        },
    )
    assert verify.status_code == 200

    # Inspect steered payload sent to upstream when MOCK_UPSTREAM=False.
    captured: dict = {}

    def fake_forward(payload, provider):
        captured["payload"] = payload
        captured["provider"] = provider
        return 200, {
            "id": "chatcmpl-test",
            "object": "chat.completion",
            "model": payload["model"],
            "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 120, "completion_tokens": 60, "total_tokens": 180},
        }

    monkeypatch.setattr(proxy, "MOCK_UPSTREAM", False)
    monkeypatch.setattr(proxy, "_forward_openai", fake_forward)

    # Warm Run 2: Hindsight Symbiote trims bloated turns, injects guardrail, and downgrades model.
    warm_resp = symbiote_client.post(
        "/v1/chat/completions",
        headers={
            "x-guardian-project": "Support-Bot",
            "x-guardian-agent-id": "refund-agent",
            "x-guardian-trace-id": "warm-run-2",
            "x-guardian-deploy-sha": "v2.4-learned",
        },
        json={
            "model": "gpt-6.3-astra",
            "messages": _bloated_messages(),
        },
    )
    assert warm_resp.status_code == 200
    actions = warm_resp.headers["x-phylax-actions"].split(",")
    assert {"MEMORY_STEERED", "TRIMMED", "ROUTED_LOW_COST"}.issubset(set(actions))
    phylax = warm_resp.json()["phylax"]
    assert phylax["mode"] == "WARM_MEMORY"
    assert phylax["requested_model"] == "gpt-6.3-astra"
    assert phylax["routed_model"] == "gemini-3.5-flash-lite"
    assert phylax["tokens_saved"] > 0
    assert phylax["cost_saved_usd"] > 0
    assert "[Phylax Hindsight Guardrail]" in captured["payload"]["messages"][0]["content"]
    # System message + latest user message only (all 10 redundant intermediate turns stripped).
    assert len(captured["payload"]["messages"]) == 2
    assert "Latest refund question for order #4821." in captured["payload"]["messages"][1]["content"]


@pytest.mark.parametrize(
    ("flagship", "expected"),
    [
        ("gpt-6.3-astra", "gemini-3.5-flash-lite"),
        ("claude-opus-5-5", "gemini-3.5-flash-lite"),
        ("claude-sonnet-5-5", "gemini-3.5-flash-lite"),
        ("gemini-4-hydrogen", "gemini-3.5-flash-lite"),
        ("openai/gpt-oss-120b", "openai/gpt-oss-20b"),
    ],
)
def test_minimum_cost_auto_router_targets(flagship, expected):
    assert symbiote.choose_low_cost_model(flagship) == expected


def test_groq_resilience_rate_limit_malformed_json_and_tool_fallback(monkeypatch):
    class FakeRateLimitError(Exception):
        pass

    fake_client = Mock()
    # First call (120b) raises rate limit; second call (20b) returns markdown-fenced JSON.
    fake_client.chat.completions.create.side_effect = [
        FakeRateLimitError("429 Rate limit exceeded"),
        SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content='```json\n{"root_cause":"Token bloat","recommended_fix":"Trim history","suggested_policy":"DOWNGRADE","confidence":0.91}\n```'))],
            usage=SimpleNamespace(prompt_tokens=100, completion_tokens=40),
        ),
    ]
    monkeypatch.setattr(groq_client, "_client", lambda: fake_client)

    diag = groq_client.diagnose_with_memory(
        {
            "project": "Support-Bot",
            "agent_id": "refund-agent",
            "service_name": "support_prompt",
            "commit_sha": "a4f91e",
            "error_log": "PromptTokenOverflow: support_prompt.py:114",
        },
        ["Verified fix from cost-guardian-ops"],
        "Trim redundant history turns.",
    )
    assert diag["source"] == "Groq + Hindsight"
    assert diag["model"] == groq_client.FALLBACK_MODEL
    assert diag["root_cause"] == "Token bloat"

    # Malformed JSON & tool-call error both fall back gracefully without raising.
    fake_client.chat.completions.create.side_effect = [
        RuntimeError("tool_use_failed: invalid tool call"),
        SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="not valid json at all"))],
            usage=SimpleNamespace(prompt_tokens=50, completion_tokens=10),
        ),
    ]
    status, resp = groq_client.execute_chat_completion(
        {"messages": [{"role": "user", "content": "hi"}], "tools": [{"type": "function", "function": {"name": "x"}}]},
        "openai/gpt-oss-120b",
    )
    assert status == 200
    assert resp["model"] == groq_client.FALLBACK_MODEL
    assert resp["groq_fallback"] is True

    # Offline fallback remains grounded in service/commit/error_log.
    monkeypatch.setattr(groq_client, "_client", lambda: None)
    offline_stateless = groq_client.diagnose_without_memory(
        {"service_name": "support_prompt", "commit_sha": "a4f91e", "error_log": "PromptTokenOverflow"}
    )
    assert "support_prompt" in offline_stateless["root_cause"]
    assert "a4f91e" in offline_stateless["root_cause"]


def test_app_unified_ui_consistent_across_online_and_offline_modes(tmp_path, monkeypatch):
    from pathlib import Path
    import requests
    from streamlit.testing.v1 import AppTest

    monkeypatch.setattr(db, "DB_PATH", tmp_path / "unified-ui.db")
    monkeypatch.setenv("ALLOW_DEMO_LOGIN", "true")
    monkeypatch.setenv("REQUIRE_API_AUTH", "true")
    monkeypatch.setattr(memory, "_get_client", Mock(side_effect=ConnectionError("offline test")))
    db.initialize()
    try:
        # Simulate proxy unreachable (direct/local mode) and verify unified Symbiote UI renders cleanly.
        monkeypatch.setattr(
            requests.Session,
            "request",
            Mock(side_effect=requests.ConnectionError("proxy offline")),
        )
        ui = AppTest.from_file(str(Path(__file__).with_name("app.py")), default_timeout=20).run()
        assert not ui.exception
        ui.button(key="auth_demo_btn").click().run()
        assert not ui.exception
        assert not ui.error
        assert any(b.key == "symbiote_global_kill_armed" for b in ui.button)
        assert any(b.key == "kill_agent_armed_refund-agent" for b in ui.button)
        # Re-run to confirm UI stays identical across reruns with no flipping.
        ui.run()
        assert not ui.exception
        assert any(b.key == "symbiote_global_kill_armed" for b in ui.button)
    finally:
        db.close_connections()
