"""Hindsight Cloud and local incident memory for the dashboard and proxy."""

from __future__ import annotations

import os
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock, Thread
from time import monotonic
from typing import Any
from uuid import uuid4

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent
load_dotenv(PROJECT_ROOT / ".env", override=True)

import database as db

CLOUD_URL = "https://api.hindsight.vectorize.io"
HINDSIGHT_API_KEY = os.getenv("HINDSIGHT_API_KEY", "").strip()
HINDSIGHT_BASE_URL = (
    os.getenv("HINDSIGHT_BASE_URL", "").strip()
    or os.getenv("HINDSIGHT_API_URL", "").strip()
    or (CLOUD_URL if HINDSIGHT_API_KEY else "http://localhost:8888")
).rstrip("/")
BANK_ID = "cost-guardian-ops"
TIMEOUT_SECONDS = 30.0
PROBE_TIMEOUT_SECONDS = 10.0
CHECK_INTERVAL = 300
RETRY_INTERVAL = 15

SEED_INCIDENTS = [
    {
        "incident_type": "runaway_loop",
        "project": "Support-Bot",
        "agent_id": "refund-agent",
        "deploy_sha": "",
        "summary": "A verified refund-agent retry loop was contained by a four-step trace limit.",
        "recommended_fix": "Keep the trace step cap at four and investigate repeated identical tool calls.",
        "suggested_policy": "DOWNGRADE",
    },
    {
        "incident_type": "deployment_cost_spike",
        "project": "Support-Bot",
        "agent_id": "refund-agent",
        "deploy_sha": "historical",
        "summary": "A prompt regression caused a post-deploy increase in input tokens.",
        "recommended_fix": "Compare prompt token counts with the previous deployment and roll back if confirmed.",
        "suggested_policy": "BLOCK",
    },
    {
        "incident_type": "budget_exceeded",
        "project": "Marketing-AI",
        "agent_id": "writer-agent",
        "deploy_sha": "",
        "summary": "Campaign usage exhausted a project budget.",
        "recommended_fix": "Apply the cheaper configured model at the soft limit and review campaign volume.",
        "suggested_policy": "DOWNGRADE",
    },
    {
        "incident_type": "agent_policy_block",
        "project": "Support-Bot",
        "agent_id": "refund-agent",
        "deploy_sha": "",
        "summary": "Policy-blocked calls were stopped before reaching the model provider.",
        "recommended_fix": "Keep the agent blocked until the team verifies a patched deployment.",
        "suggested_policy": "BLOCK",
    },
]

_status_lock = RLock()
_bank_ready = False
_connected = False
_check_after = 0.0
_error_from_probe = False
_probe_in_flight = False
last_error = ""


def _get_client(*, probe: bool = False):
    # Import lazily so SDK import errors reach the sidebar like other failures.
    from hindsight_client import Hindsight

    if HINDSIGHT_BASE_URL == CLOUD_URL and not HINDSIGHT_API_KEY:
        raise ValueError("Set HINDSIGHT_API_KEY in .env to enable Hindsight Cloud.")
    return Hindsight(
        base_url=HINDSIGHT_BASE_URL,
        api_key=HINDSIGHT_API_KEY or None,
        timeout=PROBE_TIMEOUT_SECONDS if probe else TIMEOUT_SECONDS,
        max_attempts=1 if probe else 3,
    )


@contextmanager
def _bank_client(*, probe: bool = False):
    """Keep each SDK session on the thread and event loop that opened it."""
    global _bank_ready
    with _get_client(probe=probe) as client:
        with _status_lock:
            if not _bank_ready:
                try:
                    client.create_bank(bank_id=BANK_ID)
                except Exception as exc:
                    if getattr(exc, "status", None) != 409 and "already exists" not in str(exc).lower():
                        raise
                _bank_ready = True
        yield client


def _record_result(error: Exception | None = None, *, probe: bool = False) -> None:
    global _bank_ready, _connected, _check_after, _error_from_probe, last_error
    with _status_lock:
        if probe:
            _connected = error is None
            _check_after = monotonic() + (CHECK_INTERVAL if _connected else RETRY_INTERVAL)
        elif error is None:
            _connected = True

        if error is not None:
            last_error = str(error) or type(error).__name__
            _error_from_probe = probe
            if getattr(error, "status", None) == 404:
                _bank_ready = False
            if not probe:
                _check_after = min(_check_after, monotonic() + RETRY_INTERVAL)
        elif not probe or _error_from_probe:
            # A working recall doesn't resolve a failed write or reflection.
            last_error = ""


def _format_connection_status() -> dict[str, Any]:
    if _connected:
        label = "Vectorize Hindsight Cloud connected" if HINDSIGHT_API_KEY else "Hindsight connected"
    else:
        label = "Hindsight connection failed" if HINDSIGHT_API_KEY else "Local memory fallback (offline)"
    return {
        "connected": _connected,
        "label": label,
        "source": "Vectorize Hindsight" if _connected else "Local Memory Fallback",
        "base_url": HINDSIGHT_BASE_URL,
        "last_error": last_error,
        "detail": last_error,
    }


def get_connection_status() -> dict:
    """Cache a live recall across Streamlit reruns, retrying failures sooner."""
    with _status_lock:
        if monotonic() >= _check_after:
            try:
                with _bank_client(probe=True) as client:
                    client.recall(bank_id=BANK_ID, query="connectivity", budget="low", max_tokens=32)
            except Exception as exc:
                _record_result(exc, probe=True)
            else:
                _record_result(probe=True)
        return _format_connection_status()


def _run_background_probe() -> None:
    global _probe_in_flight
    try:
        get_connection_status()
    finally:
        with _status_lock:
            _probe_in_flight = False


def get_connection_status_cached() -> dict[str, Any]:
    """Non-blocking status check for hot UI/health paths; refreshes stale probes asynchronously."""
    global _probe_in_flight
    with _status_lock:
        if monotonic() >= _check_after and not _probe_in_flight:
            _probe_in_flight = True
            Thread(target=_run_background_probe, daemon=True, name="hindsight-probe").start()
        return _format_connection_status()


def _default_policy(incident_type: str) -> str:
    return "BLOCK" if incident_type in {"deployment_cost_spike", "agent_policy_block"} else "DOWNGRADE"


def _fallback_advice(record: dict) -> dict:
    incident_type = record.get("incident_type") or "runaway_loop"
    saved = db.rows(
        "SELECT * FROM memory_entries WHERE incident_type=? ORDER BY created_at DESC LIMIT 1",
        (incident_type,),
    )
    seeded = next((item for item in SEED_INCIDENTS if item["incident_type"] == incident_type), None)
    remembered_obj: dict[str, Any] | None = saved[0] if saved else seeded
    remembered: dict[str, Any] = remembered_obj if isinstance(remembered_obj, dict) else {}
    return {
        "incident_type": incident_type,
        "alert_title": f"{record.get('reason', 'Abnormal AI spend detected')} on {record.get('agent_id', 'unknown-agent')}",
        "recalled_memory": remembered["summary"] if remembered else "No verified matching resolution in local memory.",
        "recommended_fix": remembered["recommended_fix"] if remembered else "Inspect the request and verify a mitigation before applying policy.",
        "suggested_policy": remembered.get("applied_policy", remembered.get("suggested_policy", _default_policy(incident_type))),
        "agent_id": record.get("agent_id", ""),
        "project": record.get("project", ""),
        "deploy_sha": record.get("deploy_sha", ""),
        "deploy_version": record.get("deploy_version", ""),
        "source": "Local Memory Fallback",
        "category": "incident",
    }


def investigate_incident(record: dict, incident_id: str | None = None) -> dict:
    """Recall and reflect on an incident from the dashboard or proxy worker."""
    incident_type = record.get("incident_type") or "runaway_loop"
    query = (
        f"Incident {incident_type} for agent {record.get('agent_id')} "
        f"in project {record.get('project')}; deploy SHA {record.get('deploy_sha')}. "
        f"Reason: {record.get('reason')}. Find verified mitigations."
    )
    try:
        with _bank_client() as client:
            recalled = client.recall(bank_id=BANK_ID, query=query, max_tokens=500, budget="low")
            reflection = client.reflect(bank_id=BANK_ID, query=query, budget="low", max_tokens=350)
    except Exception as exc:
        _record_result(exc)
        advice = _fallback_advice(record)
    else:
        _record_result()
        recalled_memories = [
            getattr(item, "text", None) or getattr(item, "content", None) or str(item)
            for item in getattr(recalled, "results", None) or []
        ]
        recommendation = (
            getattr(reflection, "text", None)
            or getattr(reflection, "answer", None)
            or str(reflection)
        )
        try:
            import groq_client
            groq_diagnosis = groq_client.diagnose_with_memory(record, recalled_memories, recommendation)
            if groq_diagnosis.get("recommended_fix"):
                recommendation = groq_diagnosis["recommended_fix"]
        except Exception as exc:
            groq_diagnosis = {"source": "Local Groq fallback", "error": str(exc)}
        advice = {
            "incident_type": incident_type,
            "alert_title": f"{record.get('reason', 'Incident')} on {record.get('agent_id', '')}",
            "recalled_memory": "\n".join(recalled_memories) or "No prior verified match found.",
            "recommended_fix": recommendation,
            "suggested_policy": _default_policy(incident_type),
            "agent_id": record.get("agent_id", ""),
            "project": record.get("project", ""),
            "deploy_sha": record.get("deploy_sha", ""),
            "deploy_version": record.get("deploy_version", ""),
            "source": "Vectorize Hindsight",
            "category": "incident",
            "recalled_memories": recalled_memories,
            "reflection": recommendation,
            "groq_diagnosis": groq_diagnosis,
        }
    if incident_id:
        # A background investigation can finish after verification.
        with db.transaction() as conn:
            conn.execute(
                "UPDATE incidents SET recalled_memory=?, recommended_fix=?, memory_source=? "
                "WHERE id=? AND status='OPEN'",
                (advice["recalled_memory"], advice["recommended_fix"], advice["source"], incident_id),
            )
    return advice


class CloudRetentionError(RuntimeError):
    """A required Hindsight Cloud write did not complete."""


def _retain_fix(entry: dict, *, require_cloud: bool = False, incident_id: str | None = None) -> bool:
    try:
        if require_cloud and not HINDSIGHT_API_KEY:
            raise ValueError("Set HINDSIGHT_API_KEY in .env to enable Hindsight Cloud.")
        if require_cloud and not HINDSIGHT_BASE_URL.lower().startswith("https://"):
            raise ValueError("Hindsight Cloud retention requires an HTTPS base URL.")
        with _bank_client() as client:
            retained = client.retain(
                bank_id=BANK_ID,
                content=entry["summary"],
                context="verified_remediation",
                document_id=f"incident-{incident_id}" if incident_id else None,
                retain_async=False,
                tags=["verified_remediation", entry["incident_type"]],
                metadata={
                    "category": "verified_remediation",
                    "incident_type": entry["incident_type"],
                    "deploy_sha": entry["deploy_sha"],
                    "cost_saved": f"{entry['cost_saved']:.8f}",
                },
            )
            if not retained.success:
                raise RuntimeError("Hindsight retain returned success=False")
            if require_cloud and getattr(retained, "var_async", False) is True:
                raise RuntimeError("Hindsight queued the fix without confirming retention.")
    except Exception as exc:
        _record_result(exc)
        if require_cloud:
            raise CloudRetentionError(str(exc) or type(exc).__name__) from exc
        return False
    _record_result()
    return True


def save_verified_fix(
    record: dict,
    fix_note: str = "",
    policy_applied: str = "DOWNGRADE",
    incident_id: str | None = None,
    require_cloud: bool = False,
) -> dict:
    """Commit learning steps only after Cloud retention. Ordinary fixes can stay local."""
    incident_type = record.get("incident_type") or "unknown_incident"
    policy = policy_applied.upper()
    if policy not in {"BLOCK", "DOWNGRADE", "NORMAL"}:
        raise ValueError("Policy must be BLOCK, DOWNGRADE, or NORMAL")
    fix_note = fix_note.strip()
    if require_cloud and not fix_note:
        raise ValueError("Enter a verified resolution note before continuing.")
    fix_note = fix_note or f"Applied {policy} policy to {record.get('agent_id', 'unknown-agent')}."
    summary = (
        f"Verified remediation for {incident_type}: project={record.get('project', '')}; "
        f"agent={record.get('agent_id', '')}; deploy_sha={record.get('deploy_sha', '')}; "
        f"cost_saved=${float(record.get('saved_usd', 0)):.6f}. Resolution: {fix_note}"
    )
    entry = {
        "id": str(uuid4()),
        "created_at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "category": "verified_remediation",
        "incident_type": incident_type,
        "project": record.get("project", ""),
        "agent_id": record.get("agent_id", ""),
        "deploy_sha": record.get("deploy_sha", ""),
        "cost_saved": float(record.get("saved_usd", 0)),
        "summary": summary,
        "recommended_fix": fix_note,
        "applied_policy": policy,
        "source": "Local Memory Fallback",
    }
    if require_cloud:
        if incident_id and not db.one("SELECT id FROM incidents WHERE id=? AND status='OPEN'", (incident_id,)):
            raise ValueError("Incident is no longer open")
        # Keep network I/O outside the transaction. A retry uses the same document ID.
        _retain_fix(entry, require_cloud=True, incident_id=incident_id)
        entry["source"] = "Vectorize Hindsight"

    with db.transaction() as conn:
        if incident_id:
            updated = conn.execute(
                "UPDATE incidents SET status='VERIFIED', applied_policy=?, verified_note=?, memory_source=? "
                "WHERE id=? AND status='OPEN'",
                (policy, fix_note, entry["source"], incident_id),
            )
            if not updated.rowcount:
                raise ValueError("Incident is no longer open")
        conn.execute(
            "INSERT INTO memory_entries(id, created_at, category, incident_type, project, agent_id, "
            "deploy_sha, cost_saved, summary, recommended_fix, applied_policy, source) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            tuple(entry[key] for key in (
                "id", "created_at", "category", "incident_type", "project", "agent_id",
                "deploy_sha", "cost_saved", "summary", "recommended_fix", "applied_policy", "source",
            )),
        )
        if policy == "NORMAL":
            conn.execute("DELETE FROM agent_policies WHERE agent_id=?", (entry["agent_id"],))
        else:
            conn.execute(
                "INSERT INTO agent_policies(agent_id, mode, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(agent_id) DO UPDATE SET mode=excluded.mode, updated_at=excluded.updated_at",
                (entry["agent_id"], policy, entry["created_at"]),
            )

    if not require_cloud and _retain_fix(entry):
        entry["source"] = "Vectorize Hindsight"
        with db.transaction() as conn:
            conn.execute("UPDATE memory_entries SET source=? WHERE id=?",
                         (entry["source"], entry["id"]))
            if incident_id:
                conn.execute("UPDATE incidents SET memory_source=? WHERE id=?", (entry["source"], incident_id))
    try:
        import symbiote
        symbiote.sync_verified_rule(
            project=entry["project"],
            agent_id=entry["agent_id"],
            incident_type=entry["incident_type"],
            rule_text=fix_note,
            applied_policy=policy,
            source=entry["source"],
        )
    except ImportError:
        pass
    return {"saved": True, "stored_in": entry["source"], "summary": summary}


def get_memory_log() -> list[dict]:
    entries = db.rows("SELECT * FROM memory_entries ORDER BY created_at DESC")
    seeded = [dict(item, time="Historical", source="Seeded local guidance", category="baseline_exception")
              for item in SEED_INCIDENTS]
    return entries + seeded


def reset_local_memories() -> None:
    with db.transaction() as conn:
        conn.execute("DELETE FROM memory_entries")
        conn.execute("DELETE FROM learned_rules")
    try:
        import symbiote
        symbiote.clear_cache()
    except ImportError:
        pass
