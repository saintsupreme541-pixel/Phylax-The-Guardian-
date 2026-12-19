"""Tests for Phase 2 production upgrades: SSE streaming, API keys, webhooks, Ollama, cached tokens, tool loops, and outcomes."""

from __future__ import annotations

import hashlib
import hmac
import json
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

import auth
import database as db
import groq_client
import memory
import pricing
import proxy
import symbiote
import vault


@pytest.fixture
def prod_client(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "prod-test.db")
    monkeypatch.setattr(memory, "_get_client", Mock(side_effect=ConnectionError("offline test")))
    monkeypatch.setenv("GROQ_API_KEY", "")
    monkeypatch.setenv("REQUIRE_API_AUTH", "true")
    monkeypatch.setenv("REQUIRE_GATEWAY_AUTH", "false")
    monkeypatch.delenv("DEPLOY_WEBHOOK_SECRET", raising=False)
    symbiote.clear_cache()
    db.initialize()
    try:
        with TestClient(proxy.app) as client:
            session = auth.register_user(
                full_name="Prod Admin",
                email="prod-admin@example.com",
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


def test_cached_token_pricing_public_models_and_ollama(prod_client, monkeypatch):
    # 200k uncached @ $2.50/M = $0.50; 800k cached @ $1.25/M = $1.00 => $1.50 total
    cost = pricing.calculate_cost("gpt-4o", 1_000_000, 0, cached_tokens=800_000)
    assert cost == pytest.approx(1.50, rel=1e-6)
    assert pricing.provider_for("ollama/llama3.2") == "Ollama"
    assert pricing.calculate_cost("ollama/llama3.2", 50_000, 2_000) == 0.0

    # Verify Ollama forwarding works without requiring an API key.
    monkeypatch.setattr(proxy, "MOCK_UPSTREAM", False)
    captured = {}

    class FakeResp:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return json.dumps({
                "id": "ollama-1",
                "object": "chat.completion",
                "model": "llama3.2",
                "choices": [{"index": 0, "message": {"role": "assistant", "content": "local ok"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 25},
            }).encode("utf-8")

    def fake_urlopen(req, timeout=30):
        captured["url"] = req.full_url
        captured["body"] = json.loads(req.data.decode("utf-8"))
        return FakeResp()

    monkeypatch.setattr(proxy.urllib.request, "urlopen", fake_urlopen)
    res = prod_client.post(
        "/v1/chat/completions",
        headers={"x-guardian-agent-id": "local-agent"},
        json={"model": "ollama/llama3.2", "messages": [{"role": "user", "content": "hello"}]},
    )
    assert res.status_code == 200
    assert captured["url"].endswith("/v1/chat/completions")
    assert captured["body"]["model"] == "llama3.2"
    assert res.json()["phylax"]["final_cost_usd"] == 0.0


def test_sse_streaming_and_kill_switch_precheck(prod_client):
    res = prod_client.post(
        "/v1/chat/completions",
        headers={"x-guardian-agent-id": "stream-agent", "x-guardian-project": "Support-Bot"},
        json={
            "model": "gpt-6.3-astra",
            "stream": True,
            "messages": [{"role": "user", "content": "Stream hello"}],
            "guardian_input_tokens": 500,
            "guardian_output_tokens": 120,
            "guardian_cached_tokens": 200,
        },
    )
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/event-stream")
    assert "data: [DONE]" in res.text
    assert '"chat.completion.chunk"' in res.text
    req_id = res.headers["x-phylax-request-id"]
    row = db.one("SELECT cached_tokens, final_cost_usd FROM requests WHERE id=?", (req_id,))
    assert row is not None and row["cached_tokens"] == 200 and row["final_cost_usd"] > 0

    # Stage 1 Kill Switch still halts stream=True with HTTP 503 before streaming starts.
    prod_client.post(
        "/api/kill-switches/toggle",
        json={"scope_type": "agent", "scope_value": "stream-agent", "active": True, "reason": "Halt stream"},
    )
    killed = prod_client.post(
        "/v1/chat/completions",
        headers={"x-guardian-agent-id": "stream-agent"},
        json={"model": "gpt-6.3-astra", "stream": True, "messages": [{"role": "user", "content": "hi"}]},
    )
    assert killed.status_code == 503
    assert killed.headers["x-phylax-actions"] == "KILLED"


def test_scoped_gateway_api_keys_and_revocation(prod_client, monkeypatch):
    monkeypatch.setenv("REQUIRE_GATEWAY_AUTH", "true")
    # Remove user bearer token so /v1/chat/completions tests gateway auth purely.
    admin_headers = {"Authorization": prod_client.headers["Authorization"]}
    created = prod_client.post(
        "/api/keys",
        headers=admin_headers,
        json={"name": "refund-prod", "project": "Support-Bot", "agent_id": "refund-agent"},
    )
    assert created.status_code == 200
    key_id = created.json()["id"]
    raw_key = created.json()["api_key"]
    assert raw_key.startswith("phylax_sk_")
    listed = prod_client.get("/api/keys", headers=admin_headers).json()
    assert listed[0]["id"] == key_id
    assert "key_hash" not in listed[0]

    # Missing gateway key -> 401
    unauth = prod_client.post(
        "/v1/chat/completions",
        headers={"Authorization": ""},
        json={"model": "gpt-4o-mini", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert unauth.status_code == 401

    # Valid scoped key -> 200 and binds default project/agent
    ok = prod_client.post(
        "/v1/chat/completions",
        headers={"Authorization": f"Bearer {raw_key}"},
        json={"model": "gpt-4o-mini", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert ok.status_code == 200

    # Agent scope mismatch -> 403
    wrong_agent = prod_client.post(
        "/v1/chat/completions",
        headers={"Authorization": "", "x-api-key": raw_key, "x-guardian-agent-id": "other-agent"},
        json={"model": "gpt-4o-mini", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert wrong_agent.status_code == 403

    # Revoke key -> 401
    assert prod_client.delete(f"/api/keys/{key_id}", headers=admin_headers).status_code == 200
    revoked = prod_client.post(
        "/v1/chat/completions",
        headers={"Authorization": "", "x-api-key": raw_key},
        json={"model": "gpt-4o-mini", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert revoked.status_code == 401


def test_webhook_hmac_verification(prod_client, monkeypatch):
    monkeypatch.setenv("DEPLOY_WEBHOOK_SECRET", "super-secret-hmac")
    payload = json.dumps({"project": "Support-Bot", "deploy_sha": "sec-sha-1", "commit_message": "test"}).encode("utf-8")

    missing = prod_client.post("/webhooks/deploy", content=payload, headers={"Content-Type": "application/json"})
    assert missing.status_code == 401

    bad = prod_client.post(
        "/webhooks/deploy",
        content=payload,
        headers={"Content-Type": "application/json", "x-phylax-signature": "sha256=deadbeef"},
    )
    assert bad.status_code == 401

    sig = hmac.new(b"super-secret-hmac", payload, hashlib.sha256).hexdigest()
    good = prod_client.post(
        "/webhooks/deploy",
        content=payload,
        headers={"Content-Type": "application/json", "x-phylax-signature": f"sha256={sig}"},
    )
    assert good.status_code == 200
    assert good.json()["accepted"] is True


def test_recursive_tool_call_cycle_is_blocked(prod_client):
    for step in range(2):
        res = prod_client.post(
            "/v1/chat/completions",
            headers={"x-guardian-trace-id": "tool-loop-trace", "x-guardian-agent-id": "tool-agent"},
            json={
                "model": "gpt-6.3-astra",
                "messages": [
                    {"role": "user", "content": f"Step {step} unique user phrasing"},
                    {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [{"id": f"call_{step}", "type": "function", "function": {"name": "lookup_refund", "arguments": '{"order_id":"ORD-1"}'}}],
                    },
                ],
                "guardian_input_tokens": 300,
                "guardian_output_tokens": 80,
            },
        )
        assert res.status_code == 200

    blocked = prod_client.post(
        "/v1/chat/completions",
        headers={"x-guardian-trace-id": "tool-loop-trace", "x-guardian-agent-id": "tool-agent"},
        json={
            "model": "gpt-6.3-astra",
            "messages": [
                {"role": "user", "content": "Step 2 still different text"},
                {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [{"id": "call_2", "type": "function", "function": {"name": "lookup_refund", "arguments": '{"order_id":"ORD-1"}'}}],
                },
            ],
            "guardian_input_tokens": 300,
            "guardian_output_tokens": 80,
        },
    )
    assert blocked.status_code == 429
    assert blocked.json()["guardian"]["incident_type"] == "runaway_loop"


def test_outcome_based_cost_intelligence(prod_client):
    r1 = prod_client.post(
        "/v1/chat/completions",
        headers={"x-guardian-agent-id": "agent-a", "x-phylax-outcome": "success"},
        json={"model": "gpt-4o", "messages": [{"role": "user", "content": "ok"}], "guardian_input_tokens": 1000, "guardian_output_tokens": 200},
    )
    assert r1.status_code == 200

    r2 = prod_client.post(
        "/v1/chat/completions",
        headers={"x-guardian-agent-id": "agent-a"},
        json={"model": "gpt-4o", "messages": [{"role": "user", "content": "fail"}], "guardian_input_tokens": 1000, "guardian_output_tokens": 200},
    )
    req2_id = r2.json()["phylax"]["request_id"]
    tag = prod_client.post(f"/api/requests/{req2_id}/outcome", json={"outcome": "failure"})
    assert tag.status_code == 200

    analytics = prod_client.get("/api/analytics/outcomes").json()
    agent_a = next(item for item in analytics if item["agent_id"] == "agent-a")
    assert agent_a["tasks_attempted"] == 2
    assert agent_a["successful_tasks"] == 1
    assert agent_a["failed_tasks"] == 1
    assert agent_a["success_rate_pct"] == 50.0
    assert agent_a["cost_per_successful_task_usd"] > 0


def test_encrypted_provider_vault_and_tamper_protection(prod_client, monkeypatch):
    monkeypatch.setenv("PHYLAX_MASTER_KEY", "test-master-key-32-bytes-minimum")
    # Admin stores an encrypted OpenAI key
    res = prod_client.put("/api/secrets/OpenAI", json={"api_key": "sk-live-secret-9999"})
    assert res.status_code == 200
    assert res.json()["key_hint"] == "sk-l...9999"

    # Stored SQLite ciphertext must never contain plaintext
    row = db.one("SELECT ciphertext FROM provider_secrets WHERE provider='OpenAI'")
    assert row is not None
    assert "sk-live-secret-9999" not in row["ciphertext"]
    assert proxy._provider_key("OpenAI") == "sk-live-secret-9999"

    # Listing secrets exposes only masked hints
    listed = prod_client.get("/api/secrets").json()
    openai_entry = next(item for item in listed if item["provider"] == "OpenAI")
    assert openai_entry["vault_configured"] is True
    assert openai_entry["key_hint"] == "sk-l...9999"

    # Tampered ciphertext or wrong master key fails HMAC authentication cleanly
    with pytest.raises(ValueError, match="authentication failed"):
        vault.decrypt_secret(row["ciphertext"][:-4] + "AAAA")

    # Non-admin engineer cannot read or write vault secrets
    eng = auth.register_user(
        full_name="Eng", email="eng-vault@example.com", password="Password123", role="engineer"
    )
    eng_headers = {"Authorization": f"Bearer {eng['token']}"}
    assert prod_client.get("/api/secrets", headers=eng_headers).status_code == 403
    assert prod_client.put("/api/secrets/Groq", json={"api_key": "gsk_12345678"}, headers=eng_headers).status_code == 403

    # Admin can delete vault secret and Groq key lookup falls back to env
    prod_client.put("/api/secrets/Groq", json={"api_key": "gsk_vault_secret_1234"})
    assert groq_client._groq_api_key() == "gsk_vault_secret_1234"
    assert prod_client.delete("/api/secrets/Groq").status_code == 200


def test_concurrent_hard_budget_enforcement_never_exceeds_limit(prod_client):
    budget_limit = 0.002
    prod_client.put("/api/budgets/Support-Bot", json={"limit_usd": budget_limit})

    def fire_one(i: int):
        return prod_client.post(
            "/v1/chat/completions",
            headers={"x-guardian-project": "Support-Bot", "x-guardian-agent-id": "burst-agent", "x-guardian-trace-id": f"conc-{i}"},
            json={
                "model": "gemini-3.5-flash-lite",
                "messages": [{"role": "user", "content": f"Burst {i}"}],
                "guardian_input_tokens": 5000,
                "guardian_output_tokens": 500,
            },
        )

    with ThreadPoolExecutor(max_workers=6) as pool:
        responses = list(pool.map(fire_one, range(10)))

    total_spent = db.one("SELECT COALESCE(SUM(final_cost_usd), 0) AS s FROM requests WHERE project='Support-Bot'")["s"]
    assert total_spent <= budget_limit + 1e-8
    assert sum(1 for r in responses if r.status_code == 200) <= 2
    assert sum(1 for r in responses if r.status_code == 429) >= 8


def test_models_embeddings_and_admin_export_endpoints(prod_client):
    models_res = prod_client.get("/v1/models")
    assert models_res.status_code == 200
    ids = {m["id"] for m in models_res.json()["data"]}
    assert {"gpt-4o", "gemini-3.5-flash-lite", "ollama/llama3.2", "text-embedding-3-small"}.issubset(ids)

    emb_res = prod_client.post(
        "/v1/embeddings",
        headers={"x-guardian-agent-id": "embed-agent"},
        json={"model": "text-embedding-3-small", "input": "hello world", "guardian_input_tokens": 2500},
    )
    assert emb_res.status_code == 200
    assert len(emb_res.json()["data"][0]["embedding"]) == 4

    health = prod_client.get("/health").json()
    assert health["db"]["backend"] == "sqlite"

    export = prod_client.get("/api/admin/export")
    assert export.status_code == 200
    assert "budgets" in export.json() and "provider_secrets" not in export.json()

