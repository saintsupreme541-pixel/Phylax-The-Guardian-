"""Run the Streamlit controls against an isolated Guardian proxy with a fake SDK."""

from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.parse import urlsplit

import pytest
import requests
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

import database as db
import groq_client
import memory
import proxy
import simulator


@pytest.fixture
def dashboard(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "learning.db")
    monkeypatch.setattr(proxy, "MOCK_UPSTREAM", True)
    monkeypatch.setattr(groq_client, "_client", lambda: None)
    monkeypatch.setattr(memory, "HINDSIGHT_API_KEY", "test-key")
    monkeypatch.setattr(memory, "HINDSIGHT_BASE_URL", memory.CLOUD_URL)
    sdk = Mock()
    sdk.recall.return_value.results = []
    sdk.reflect.return_value.text = "Limit conversation history."
    sdk.retain.return_value = SimpleNamespace(success=True)
    monkeypatch.setattr(memory, "_bank_client", lambda **kwargs: nullcontext(sdk))
    db.initialize()
    try:
        with TestClient(proxy.app) as client:
            def send(session, method, url, **kwargs):
                path = urlsplit(url)
                result = client.request(
                    method, path.path, params=path.query, json=kwargs.get("json"), headers=kwargs.get("headers")
                )
                response = requests.Response()
                response.status_code = result.status_code
                response.headers.update(result.headers)
                response._content = result.content
                response.url = url
                return response

            monkeypatch.setenv("ALLOW_DEMO_LOGIN", "true")
            monkeypatch.setenv("REQUIRE_API_AUTH", "true")
            monkeypatch.setattr(requests.Session, "request", send)
            ui = AppTest.from_file(str(Path(__file__).with_name("app.py")), default_timeout=20).run()
            assert not ui.exception
            ui.button(key="auth_demo_btn").click().run()
            assert not ui.exception
            assert not ui.error, [e.value for e in ui.error]
            ui.button(key="scenario_learning_curve").click().run()
            assert not ui.exception
            assert not ui.error, [e.value for e in ui.error]
            yield ui, sdk
    finally:
        db.close_connections()


def submit(ui, label="Verify Fix & Retain in Hindsight"):
    next(button for button in ui.button if button.label == label).click().run()
    assert not ui.exception


def test_pauses_until_cloud_save_then_runs_once(dashboard):
    ui, sdk = dashboard
    first, = db.rows("SELECT * FROM incidents")
    assert first["deploy_sha"] == "a4f91e" and first["status"] == "OPEN"
    assert ui.button(key="scenario_learning_curve").disabled
    assert ui.selectbox(key=f"policy_{first['id']}").value == "NORMAL"
    ui.run()
    sdk.retain.assert_not_called()
    assert db.rows("SELECT deploy_sha FROM deployments") == [{"deploy_sha": "a4f91e"}]

    note = "Keep the latest four messages."
    ui.text_area(key=f"fix_{first['id']}").set_value(note)
    sdk.retain.side_effect = Exception("402 Payment Required")
    submit(ui)
    assert any("402 Payment Required" in e.value for e in ui.error)
    assert db.rows("SELECT status FROM incidents") == [{"status": "OPEN"}]
    assert not db.rows("SELECT * FROM memory_entries")
    assert ui.text_area(key=f"fix_{first['id']}").value == note

    def retain(**kwargs):
        assert db.rows("SELECT deploy_sha FROM deployments") == [{"deploy_sha": "a4f91e"}]
        assert note in kwargs["content"]
        sdk.recall.return_value.results = [SimpleNamespace(text=note)]
        return SimpleNamespace(success=True)

    sdk.retain.side_effect = retain
    submit(ui)
    assert not ui.error, [e.value for e in ui.error]
    assert any("Step 2 of 2" in s.value for s in ui.success)
    ui.run()
    assert sdk.retain.call_count == 2
    assert len(db.rows("SELECT id FROM requests")) == 2
    verified, followup = db.rows("SELECT * FROM incidents ORDER BY rowid")
    assert verified["status"] == "VERIFIED" and verified["verified_note"] == note
    assert followup["deploy_sha"] == "b7d2c1" and followup["status"] == "OPEN"
    assert followup["incident_type"] == verified["incident_type"] == "deployment_cost_spike"
    assert followup["recalled_memory"] == note


def test_dismiss_stops_the_pair(dashboard):
    ui, sdk = dashboard
    submit(ui, "Dismiss and end simulation")
    ui.run()
    assert db.rows("SELECT status FROM incidents") == [{"status": "DISMISSED"}]
    sdk.retain.assert_not_called()
    assert not ui.button(key="scenario_learning_curve").disabled


@pytest.mark.parametrize("accepted", [False, True])
def test_lost_followup_response_does_not_repeat_a_request(dashboard, monkeypatch, accepted):
    ui, sdk = dashboard
    send = simulator.send_learning_step

    def interrupted(request, base_url):
        if accepted:
            send(request, base_url)
        raise requests.Timeout("Lost response")

    with monkeypatch.context() as patch:
        patch.setattr(simulator, "send_learning_step", interrupted)
        submit(ui)
    ui.run()
    if accepted:
        assert not any(b.label == "Retry step 2" for b in ui.button)
    else:
        assert len(db.rows("SELECT id FROM requests")) == 1
        submit(ui, "Retry step 2")
    assert len(db.rows("SELECT id FROM requests")) == 2
    sdk.retain.assert_called_once()


def test_unrelated_or_local_verification_cannot_trigger_step_two():
    first, _ = simulator.generate_learning_curve_scenarios()
    first.update(id="first", incident_type="deployment_cost_spike")
    result = dict(incident_id="other", status="VERIFIED", saved=True, stored_in="Vectorize Hindsight")
    with pytest.raises(ValueError):
        simulator.learning_followup(first, result)
    with pytest.raises(ValueError):
        simulator.learning_followup(first, dict(result, incident_id="first", stored_in="Local Memory Fallback"))
