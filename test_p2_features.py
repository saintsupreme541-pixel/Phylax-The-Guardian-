"""Tests for P2 upgrades: multi-tenancy, advanced analytics, Prometheus metrics, Python/JS SDKs, and CI/deploy configs."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from unittest.mock import Mock

import httpx
import pytest
import requests
from fastapi.testclient import TestClient

import auth
import database as db
import memory
import proxy
import sdk
import symbiote


@pytest.fixture
def p2_client(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "p2-test.db")
    monkeypatch.setattr(memory, "_get_client", Mock(side_effect=ConnectionError("offline test")))
    monkeypatch.setenv("GROQ_API_KEY", "")
    monkeypatch.setenv("REQUIRE_API_AUTH", "true")
    monkeypatch.setenv("REQUIRE_GATEWAY_AUTH", "false")
    symbiote.clear_cache()
    db.initialize()
    try:
        with TestClient(proxy.app) as client:
            session = auth.register_user(
                full_name="P2 Admin",
                email="p2-admin@example.com",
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


def test_multi_tenancy_orgs_keys_and_analytics_isolation(p2_client):
    orgs_resp = p2_client.get("/api/orgs")
    assert orgs_resp.status_code == 200
    assert any(o["id"] == "default-org" for o in orgs_resp.json())

    created_org = p2_client.post(
        "/api/orgs",
        json={"name": "Acme Corp", "slug": "acme-corp", "plan": "enterprise"},
    )
    assert created_org.status_code == 200
    assert created_org.json()["id"] == "acme-corp"

    acme_key = p2_client.post(
        "/api/keys",
        json={"name": "acme-key", "project": "Support-Bot", "agent_id": "acme-agent", "org_id": "acme-corp"},
    )
    assert acme_key.status_code == 200
    assert acme_key.json()["org_id"] == "acme-corp"

    beta_org = p2_client.post(
        "/api/orgs",
        json={"name": "Beta Labs", "slug": "beta-labs", "plan": "pro"},
    )
    assert beta_org.status_code == 200

    resp_a = p2_client.post(
        "/v1/chat/completions",
        headers={
            "x-guardian-project": "Support-Bot",
            "x-guardian-agent-id": "acme-agent",
            "x-guardian-trace-id": "wf-acme-1",
            "x-guardian-user-id": "alice@acme.test",
            "x-phylax-org-id": "acme-corp",
            "x-phylax-outcome": "success",
        },
        json={"model": "gpt-4o-mini", "messages": [{"role": "user", "content": "Hello Acme"}]},
    )
    assert resp_a.status_code == 200
    assert resp_a.json()["phylax"]["org_id"] == "acme-corp"

    resp_b = p2_client.post(
        "/v1/chat/completions",
        headers={
            "x-guardian-project": "Support-Bot",
            "x-guardian-agent-id": "beta-agent",
            "x-guardian-trace-id": "wf-beta-1",
            "x-guardian-user-id": "bob@beta.test",
            "x-phylax-org-id": "beta-labs",
            "x-phylax-outcome": "failed",
        },
        json={"model": "gpt-4o-mini", "messages": [{"role": "user", "content": "Hello Beta"}]},
    )
    assert resp_b.status_code == 200
    assert resp_b.json()["phylax"]["org_id"] == "beta-labs"

    acme_outcomes = p2_client.get("/api/analytics/outcomes?org_id=acme-corp")
    assert acme_outcomes.status_code == 200
    agents = [row["agent_id"] for row in acme_outcomes.json()]
    assert "acme-agent" in agents
    assert "beta-agent" not in agents


def test_advanced_analytics_breakdown(p2_client):
    p2_client.post(
        "/v1/chat/completions",
        headers={
            "x-guardian-project": "Support-Bot",
            "x-guardian-agent-id": "workflow-bot",
            "x-guardian-trace-id": "wf-onboarding",
            "x-guardian-user-id": "u-42",
            "x-phylax-org-id": "default-org",
            "x-phylax-outcome": "success",
        },
        json={"model": "gpt-4o-mini", "messages": [{"role": "user", "content": "Step 1"}]},
    )
    breakdown = p2_client.get("/api/analytics/breakdown")
    assert breakdown.status_code == 200
    payload = breakdown.json()
    assert {"by_agent", "by_workflow", "by_user", "by_org"}.issubset(payload.keys())
    assert any(row["workflow_id"] == "wf-onboarding" for row in payload["by_workflow"])
    assert any(row["user"] == "u-42" for row in payload["by_user"])
    assert any(row["org_id"] == "default-org" for row in payload["by_org"])


def test_prometheus_metrics_endpoint(p2_client):
    p2_client.post(
        "/v1/chat/completions",
        headers={"x-guardian-project": "Support-Bot", "x-guardian-agent-id": "prom-agent"},
        json={"model": "gpt-4o-mini", "messages": [{"role": "user", "content": "Ping"}]},
    )
    resp = p2_client.get("/metrics")
    assert resp.status_code == 200
    assert "text/plain" in resp.headers.get("content-type", "")
    body = resp.text
    assert "phylax_requests_total" in body
    assert "phylax_spend_usd_total" in body
    assert "phylax_saved_usd_total" in body
    assert "phylax_global_kill_switch_active" in body


def test_dashboard_bundle_endpoint(p2_client):
    resp = p2_client.get("/api/dashboard?limit=50")
    assert resp.status_code == 200
    bundle = resp.json()
    expected = {
        "health",
        "metrics",
        "history",
        "forecasts",
        "incidents",
        "policies_state",
        "deployments",
        "memories",
        "kill_switches_state",
        "outcomes",
        "gateway_keys",
        "notif_channels",
        "notif_logs",
        "orgs",
        "analytics_breakdown",
        "learned_rules",
        "providers",
        "pricing",
        "audit_logs",
    }
    assert expected.issubset(bundle.keys())
    assert bundle["health"]["status"] == "ok"

    web_root = p2_client.get("/")
    assert web_root.status_code == 200
    assert "Phylax" in web_root.text

    providers_resp = p2_client.get("/api/providers")
    assert providers_resp.status_code == 200
    prov_rows = providers_resp.json()
    assert any(p["provider"] == "OpenAI" for p in prov_rows)
    assert all("api_key" not in p for p in prov_rows)

    audit_resp = p2_client.get("/api/audit-logs")
    assert audit_resp.status_code == 200
    assert isinstance(audit_resp.json(), list)


def test_python_sync_and_async_sdks(p2_client, monkeypatch):
    def fake_post(url, headers=None, json=None, timeout=None, **_kwargs):
        path = "/" + url.split("://", 1)[1].split("/", 1)[1]
        resp = p2_client.post(path, headers=headers, json=json)
        out = requests.Response()
        out.status_code = resp.status_code
        out._content = resp.content
        out.headers.update(resp.headers)
        return out

    def fake_get(url, headers=None, timeout=None, **_kwargs):
        path = "/" + url.split("://", 1)[1].split("/", 1)[1]
        resp = p2_client.get(path, headers=headers)
        out = requests.Response()
        out.status_code = resp.status_code
        out._content = resp.content
        out.headers.update(resp.headers)
        return out

    monkeypatch.setattr(sdk.requests, "post", fake_post)
    monkeypatch.setattr(sdk.requests, "get", fake_get)

    client = sdk.GuardianClient(
        project="Support-Bot",
        agent_id="sdk-sync-agent",
        trace_id="sdk-trace-1",
        user_id="sdk-user",
        org_id="default-org",
        auto_route=True,
    )
    models = client.models.list()
    assert models["object"] == "list"

    chat_res = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[{"role": "user", "content": "Hello from sync SDK"}],
        outcome="success",
    )
    assert chat_res["phylax"]["org_id"] == "default-org"
    req_id = chat_res["phylax"]["request_id"]
    token = p2_client.headers["Authorization"].split(" ", 1)[1]
    outcome_res = client.report_outcome(req_id, "success", bearer_token=token)
    assert outcome_res["task_outcome"] == "success"

    emb_res = client.embeddings.create(model="text-embedding-3-small", input="hello")
    assert emb_res["object"] == "list"

    real_async_client = httpx.AsyncClient

    def patched_async_client(*args, **kwargs):
        kwargs["transport"] = httpx.ASGITransport(app=proxy.app)
        return real_async_client(*args, **kwargs)

    monkeypatch.setattr(sdk.httpx, "AsyncClient", patched_async_client)
    async_client = sdk.AsyncGuardianClient(
        project="Support-Bot",
        agent_id="sdk-async-agent",
        org_id="default-org",
        base_url="http://testserver",
    )
    async_res = asyncio.run(
        async_client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[{"role": "user", "content": "Hello from async SDK"}],
        )
    )
    assert async_res["phylax"]["status"] == "ALLOWED"


def test_js_sdk_and_deployment_artifacts_present():
    root = Path(__file__).resolve().parent
    pkg = json.loads((root / "sdk-js" / "package.json").read_text(encoding="utf-8"))
    assert pkg["name"] == "@phylax/guardian-sdk"
    assert (root / "sdk-js" / "index.ts").exists()
    assert (root / "sdk-js" / "index.mjs").exists()
    assert (root / "Dockerfile").exists()
    assert (root / "docker-compose.yml").exists()
    assert (root / ".dockerignore").exists()
    assert (root / "vercel.json").exists()
    assert (root / ".github" / "workflows" / "ci.yml").exists()
