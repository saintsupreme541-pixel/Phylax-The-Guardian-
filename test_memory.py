"""Offline checks for Cloud configuration and connection status."""

import importlib.util
import shutil
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest


def load_memory(tmp_path, monkeypatch, settings=""):
    # Load a fresh module with a synthetic project root and a different working directory.
    project = tmp_path / "project"
    project.mkdir()
    source = shutil.copyfile(Path(__file__).with_name("memory.py"), project / "memory.py")
    (project / ".env").write_text("HINDSIGHT_API_KEY=project-key\n" + settings, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HINDSIGHT_API_KEY", "stale-key")
    monkeypatch.setenv("HINDSIGHT_BASE_URL", "")
    monkeypatch.setenv("HINDSIGHT_API_URL", "")
    monkeypatch.setitem(sys.modules, "database", MagicMock())
    sdk = MagicMock()
    client = sdk.Hindsight.return_value
    client.__enter__.return_value = client
    monkeypatch.setitem(sys.modules, "hindsight_client", sdk)
    spec = importlib.util.spec_from_file_location("isolated_memory", source)
    if spec is None or spec.loader is None:
        raise RuntimeError("Could not load isolated_memory module")
    memory = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, memory)
    spec.loader.exec_module(memory)
    return memory, sdk.Hindsight


@pytest.mark.parametrize(("settings", "url"), [
    ("", "https://api.hindsight.vectorize.io"),
    ("HINDSIGHT_API_URL=https://alias.test", "https://alias.test"),
    ("HINDSIGHT_API_URL=https://alias.test\nHINDSIGHT_BASE_URL=https://base.test", "https://base.test"),
])
def test_project_configuration_and_cached_probe(tmp_path, monkeypatch, settings, url):
    memory, constructor = load_memory(tmp_path, monkeypatch, settings)
    assert memory.get_connection_status()["connected"] is True
    assert memory.get_connection_status()["connected"] is True
    assert constructor.call_args.kwargs["api_key"] == "project-key"
    assert constructor.call_args.kwargs["base_url"] == url
    client = constructor.return_value
    client.create_bank.assert_called_once_with(bank_id="cost-guardian-ops")
    client.recall.assert_called_once()
    probe = client.recall.call_args.kwargs
    assert probe["bank_id"] == "cost-guardian-ops"
    assert probe["query"] and probe["budget"] == "low"


def test_existing_bank_still_requires_recall(tmp_path, monkeypatch):
    memory, constructor = load_memory(tmp_path, monkeypatch)
    constructor.return_value.create_bank.side_effect = Exception("Bank already exists")
    assert memory.get_connection_status()["connected"] is True
    constructor.return_value.recall.assert_called_once()


def test_failed_write_does_not_mark_working_recall_offline(tmp_path, monkeypatch):
    memory, constructor = load_memory(tmp_path, monkeypatch)
    client = constructor.return_value
    client.retain.side_effect = Exception("402 Payment Required")
    saved = memory.save_verified_fix({"agent_id": "test"})
    assert saved["stored_in"] == "Local Memory Fallback"
    status = memory.get_connection_status()
    assert status["connected"] is True
    assert status["last_error"] == "402 Payment Required"

    client.retain.side_effect = None
    client.retain.return_value.success = True
    saved = memory.save_verified_fix({"agent_id": "test"})
    assert saved["stored_in"] == "Vectorize Hindsight"
    assert memory.get_connection_status()["last_error"] == ""


def test_missing_sdk_is_reported(tmp_path, monkeypatch):
    memory, _ = load_memory(tmp_path, monkeypatch)
    monkeypatch.setitem(sys.modules, "hindsight_client", None)
    status = memory.get_connection_status()
    assert status["connected"] is False
    assert "hindsight_client" in status["last_error"]
    assert status["last_error"] in status["detail"]


@pytest.mark.parametrize(("method", "message"), [
    ("create_bank", "401 Unauthorized"),
    ("recall", "402 Payment Required"),
    ("recall", "404 Bank not found"),
])
def test_probe_failure_is_visible_and_retried(tmp_path, monkeypatch, method, message):
    memory, constructor = load_memory(tmp_path, monkeypatch)
    operation = getattr(constructor.return_value, method)
    operation.side_effect = Exception(message)
    status = memory.get_connection_status()
    assert status["connected"] is False
    assert status["last_error"] == message
    assert message in status["detail"]
    operation.side_effect = None
    assert memory.get_connection_status()["connected"] is False
    later = memory.monotonic() + 3600
    monkeypatch.setattr(memory, "monotonic", lambda: later)
    recovered = memory.get_connection_status()
    assert recovered["connected"] is True
    assert not recovered["last_error"]
