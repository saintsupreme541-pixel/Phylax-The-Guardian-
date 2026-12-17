"""HTTP-level acceptance tests for the MVP enforcement and learning flow."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

import auth
import database as db
import memory
import proxy
from proxy import app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "guardian-test.db")
    # Keep background investigations offline even when .env has real credentials.
    monkeypatch.setattr(memory, "_get_client", Mock(side_effect=ConnectionError("offline test")))
    monkeypatch.setenv("GROQ_API_KEY", "")
    monkeypatch.setenv("REQUIRE_API_AUTH", "true")
    db.initialize()
    try:
        with TestClient(app) as test_client:
            session = auth.register_user(
                full_name="Test Admin",
                email="admin-test@example.com",
                password="Password123",
                confirm_password="Password123",
                role="admin",
            )
            test_client.headers["Authorization"] = f"Bearer {session['token']}"
            test_client.post("/api/reset")
            yield test_client
    finally:
        db.close_connections()


def call(client: TestClient, *, project="Support-Bot", trace="trace-a",
         message="Review one customer request", input_tokens=1200, output_tokens=300,
         model="gpt-6.3-astra", deploy_sha=""):
    return client.post(
        "/v1/chat/completions",
        headers={
            "x-guardian-project": project,
            "x-guardian-agent-id": "test-agent",
            "x-guardian-trace-id": trace,
            "x-guardian-user-id": "test-user",
            "x-guardian-deploy-sha": deploy_sha,
        },
        json={
            "model": model,
            "messages": [{"role": "user", "content": message}],
            "guardian_input_tokens": input_tokens,
            "guardian_output_tokens": output_tokens,
        },
    )


def test_allow_is_forwarded_and_persisted(client):
    response = call(client)
    assert response.status_code == 200
    assert response.headers["x-guardian-status"] == "ALLOWED"
    assert response.json()["choices"][0]["message"]["content"].startswith("Mock response")
    history = client.get("/api/history").json()
    assert len(history) == 1
    assert history[0]["status"] == "ALLOWED"
    assert history[0]["final_cost_usd"] > 0


def test_soft_limit_downgrades_transparently(client):
    client.put("/api/budgets/Support-Bot", json={"limit_usd": 0.10})
    first = call(client, trace="first", input_tokens=15000, output_tokens=1000)
    second = call(client, trace="second", input_tokens=15000, output_tokens=1000)
    assert first.status_code == 200
    assert first.headers["x-guardian-status"] == "ALLOWED"
    assert second.status_code == 200
    assert second.headers["x-guardian-status"] == "DOWNGRADED"
    assert second.headers["x-guardian-model"] in {"gpt-6-luna", "gemini-3.5-flash-lite"}
    assert second.json()["model"] == second.headers["x-guardian-model"]


def test_empty_budget_blocks_before_upstream(client):
    client.put("/api/budgets/Support-Bot", json={"limit_usd": 0.001})
    response = call(client, input_tokens=15000, output_tokens=1000)
    assert response.status_code == 429
    assert response.json()["guardian"]["incident_type"] == "budget_exceeded"
    assert response.json()["guardian"]["record"]["final_cost_usd"] == 0


def test_identical_repeated_payload_is_killed(client):
    for message in ("repeat exactly", " REPEAT   EXACTLY "):
        response = call(client, trace="same-trace", message=message)
        assert response.status_code == 200
    blocked = call(client, trace="same-trace", message="repeat exactly")
    assert blocked.status_code == 429
    assert blocked.json()["guardian"]["incident_type"] == "runaway_loop"


def test_context_bloat_across_consecutive_turns_is_blocked(client):
    for index in range(2):
        response = call(
            client, trace="context-trace", message=f"normal turn {index}",
            input_tokens=1000, output_tokens=1000,
        )
        assert response.status_code == 200
    response = call(
        client, trace="context-trace", message="abnormally large context",
        input_tokens=12000, output_tokens=50,
    )
    assert response.status_code == 429
    assert response.json()["guardian"]["incident_type"] == "runaway_loop"


def test_upstream_retry_storm_raises_an_incident(client, monkeypatch):
    monkeypatch.setattr(proxy, "MOCK_UPSTREAM", False)
    monkeypatch.setattr(proxy, "_forward_openai", lambda payload, provider: (503, {"error": "busy"}))
    for index in range(3):
        response = call(client, trace=f"retry-{index}", message=f"upstream failure {index}")
        assert response.status_code == 503
    history = client.get("/api/history").json()
    assert any(row["status"] == "FLAGGED" and row["incident_type"] == "runaway_loop" for row in history)
    assert any(item["incident_type"] == "runaway_loop" for item in client.get("/api/incidents").json())


def test_deploy_webhook_correlates_cost_spike(client):
    deploy_sha = "deploy-spike-abc123"
    webhook = client.post("/webhooks/deploy", json={
        "project": "Support-Bot",
        "deploy_sha": deploy_sha,
        "commit_message": "Expand prompt context",
        "author": "release-bot",
    })
    assert webhook.status_code == 200
    response = call(
        client, trace="deploy-trace", input_tokens=12000, output_tokens=2200,
        deploy_sha=deploy_sha,
    )
    assert response.status_code == 200
    assert response.headers["x-guardian-status"] == "FLAGGED"
    incident = client.get("/api/incidents").json()[0]
    assert incident["incident_type"] == "deployment_cost_spike"
    assert incident["deploy_sha"] == deploy_sha


def test_only_verified_resolution_is_retained_and_policy_applied(client, monkeypatch):
    class FakeHindsight:
        def __init__(self):
            self.retained = []

        def recall(self, **kwargs):
            return type("Recall", (), {"results": []})()

        def reflect(self, **kwargs):
            return type("Reflection", (), {"text": "Verify the mitigation in staging."})()

        def retain(self, **kwargs):
            self.retained.append(kwargs)
            return SimpleNamespace(success=True)

    hindsight = FakeHindsight()
    monkeypatch.setattr(memory, "_bank_client", lambda: nullcontext(hindsight))
    first = call(client, trace="verify-trace", message="same call")
    second = call(client, trace="verify-trace", message="same call")
    blocked = call(client, trace="verify-trace", message="same call")
    assert first.status_code == second.status_code == 200
    assert blocked.status_code == 429
    incident = client.get("/api/incidents").json()[0]
    assert incident["status"] == "OPEN"
    assert hindsight.retained == []

    verified = client.post(
        f"/api/incidents/{incident['id']}/verify",
        json={"policy": "BLOCK", "fix_note": "Confirmed safe containment in staging."},
    )
    assert verified.status_code == 200
    assert verified.json()["status"] == "VERIFIED"
    assert verified.json()["stored_in"] == "Vectorize Hindsight"
    assert len(hindsight.retained) == 1
    assert hindsight.retained[0]["metadata"]["category"] == "verified_remediation"
    assert client.get("/api/policies").json()["policies"]["test-agent"] == "BLOCK"
    memories = client.get("/api/memory").json()
    assert any(item.get("category") == "verified_remediation" for item in memories)
    assert client.get("/api/incidents").json()[0]["status"] == "VERIFIED"


@pytest.fixture
def learning_incident(client, monkeypatch):
    client.post("/webhooks/deploy", json={"project": "Support-Bot", "deploy_sha": "a4f91e"})
    call(client, trace="learn-v24_test", input_tokens=18000, output_tokens=2600, deploy_sha="a4f91e")
    incident = client.get("/api/incidents").json()[0]
    sdk = Mock()
    monkeypatch.setattr(memory, "HINDSIGHT_API_KEY", "test-key")
    monkeypatch.setattr(memory, "HINDSIGHT_BASE_URL", memory.CLOUD_URL)
    monkeypatch.setattr(memory, "_bank_client", lambda: nullcontext(sdk))
    return incident, sdk


def test_cloud_verification_is_retryable_and_idempotent(client, learning_incident):
    incident, sdk = learning_incident
    path = f"/api/incidents/{incident['id']}/verify"
    payload = {"require_cloud": True, "fix_note": "Keep four messages.", "policy": "DOWNGRADE"}
    sdk.retain.side_effect = [RuntimeError("402 Payment Required"), SimpleNamespace(success=True)]

    failure = client.post(path, json=payload)
    assert failure.status_code == 503
    assert failure.json()["detail"] == "402 Payment Required"
    assert client.get("/api/incidents").json()[0]["status"] == "OPEN"
    assert not db.rows("SELECT * FROM memory_entries")
    assert db.get_policies() == {}

    success = client.post(path, json=payload)
    assert success.status_code == 200
    assert success.json()["stored_in"] == "Vectorize Hindsight"
    assert db.get_policies() == {"test-agent": "DOWNGRADE"}
    assert db.rows("SELECT source FROM memory_entries") == [{"source": "Vectorize Hindsight"}]
    assert client.post(path, json=payload).status_code == 409
    first, second = sdk.retain.call_args_list
    assert first.kwargs["document_id"] == second.kwargs["document_id"] == f"incident-{incident['id']}"
    assert second.kwargs["retain_async"] is False

    # A slow investigation ending in fallback cannot overwrite a verified Cloud source.
    sdk.recall.side_effect = TimeoutError()
    memory.investigate_incident(incident, incident["id"])
    verified = client.get("/api/incidents").json()[0]
    assert verified["status"] == "VERIFIED"
    assert verified["memory_source"] == "Vectorize Hindsight"


def test_required_cloud_validates_input_and_rejects_local_config(client, learning_incident, monkeypatch):
    incident, sdk = learning_incident
    path = f"/api/incidents/{incident['id']}/verify"
    payload = {"require_cloud": True, "fix_note": "   ", "policy": "NORMAL"}
    assert client.post(path, json=payload).status_code == 422
    payload["fix_note"] = "Limit history."
    monkeypatch.setattr(memory, "HINDSIGHT_BASE_URL", "http://localhost:8888")
    assert client.post(path, json=payload).status_code == 503
    monkeypatch.setattr(memory, "HINDSIGHT_BASE_URL", memory.CLOUD_URL)
    monkeypatch.setattr(memory, "HINDSIGHT_API_KEY", "")
    assert client.post(path, json=payload).status_code == 503
    sdk.retain.assert_not_called()
    assert client.get("/api/incidents").json()[0]["status"] == "OPEN"


def test_cloud_verification_requires_completed_retain(client, learning_incident):
    incident, sdk = learning_incident
    path = f"/api/incidents/{incident['id']}/verify"
    payload = {"require_cloud": True, "fix_note": "Limit history.", "policy": "NORMAL"}
    sdk.retain.return_value = SimpleNamespace(success=True, var_async=True)
    assert client.post(path, json=payload).status_code == 503
    sdk.retain.return_value = SimpleNamespace(success=False)
    assert client.post(path, json=payload).status_code == 503
    assert client.get("/api/incidents").json()[0]["status"] == "OPEN"
    # Ordinary fixes can still be verified locally when retention fails.
    payload.pop("require_cloud")
    response = client.post(path, json=payload)
    assert response.status_code == 200
    assert response.json()["stored_in"] == "Local Memory Fallback"


def test_in_flight_verification_excludes_duplicate_actions(client, learning_incident):
    incident, sdk = learning_incident
    path = f"/api/incidents/{incident['id']}"
    payload = {"require_cloud": True, "fix_note": "Limit history.", "policy": "NORMAL"}
    started, finish = Event(), Event()

    def wait_for_cloud(**kwargs):
        assert not db.connect().in_transaction
        started.set()
        assert finish.wait(5)
        return SimpleNamespace(success=True)

    sdk.retain.side_effect = wait_for_cloud
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(client.post, f"{path}/verify", json=payload)
        try:
            assert started.wait(5)
            assert client.get("/api/incidents").json()[0]["status"] == "OPEN"
            assert client.post(f"{path}/verify", json=payload).status_code == 409
            assert client.post(f"{path}/dismiss").status_code == 409
        finally:
            finish.set()
        assert first.result().status_code == 200
    sdk.retain.assert_called_once()
