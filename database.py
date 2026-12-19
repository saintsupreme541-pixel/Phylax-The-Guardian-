"""SQLite persistence for the Guardian API and dashboard."""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock, local
from typing import Any, Iterator
from uuid import uuid4

from dotenv import load_dotenv

load_dotenv()
if os.getenv("VERCEL"):
    DB_PATH = Path("/tmp/guardian.db")
else:
    DB_PATH = Path(os.getenv("GUARDIAN_DB_PATH", Path(__file__).with_name("guardian.db")))
DEFAULT_BUDGETS = {"Support-Bot": 5.0, "Marketing-AI": 8.0, "Code-Helper": 10.0}
DEFAULT_SETTINGS = {"max_steps": "4"}
_connection_state = local()
_connection_lock = Lock()
_write_lock = Lock()
_open_connections: dict[int, sqlite3.Connection] = {}
_initialized_paths: set[str] = set()


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _raw_connect() -> sqlite3.Connection:
    path = str(DB_PATH.resolve())
    cached = getattr(_connection_state, "connection", None)
    with _connection_lock:
        still_open = cached is not None and id(cached) in _open_connections
    if cached is not None and still_open and getattr(_connection_state, "path", None) == path:
        return cached
    if cached is not None and still_open:
        cached.close()
        with _connection_lock:
            _open_connections.pop(id(cached), None)
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(
        path, timeout=0.01, isolation_level=None, check_same_thread=False
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 10")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA synchronous = NORMAL")
    _connection_state.connection = conn
    _connection_state.path = path
    with _connection_lock:
        _open_connections[id(conn)] = conn
    return conn


def connect() -> sqlite3.Connection:
    conn = _raw_connect()
    path = str(DB_PATH.resolve())
    if path not in _initialized_paths:
        initialize()
    return conn


@contextmanager
def transaction() -> Iterator[sqlite3.Connection]:
    conn = connect()
    _write_lock.acquire()
    try:
        conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        _write_lock.release()


def initialize() -> None:
    conn = _raw_connect()
    path = str(DB_PATH.resolve())
    _initialized_paths.add(path)
    conn.execute("PRAGMA journal_mode = WAL")
    conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS requests (
                id TEXT PRIMARY KEY,
                created_at TEXT NOT NULL,
                provider TEXT NOT NULL,
                project TEXT NOT NULL,
                user TEXT NOT NULL,
                agent_id TEXT NOT NULL,
                trace_id TEXT NOT NULL,
                deploy_version TEXT NOT NULL,
                deploy_sha TEXT NOT NULL,
                original_model TEXT NOT NULL,
                final_model TEXT NOT NULL,
                input_tokens INTEGER NOT NULL DEFAULT 0,
                output_tokens INTEGER NOT NULL DEFAULT 0,
                tokens INTEGER NOT NULL DEFAULT 0,
                original_cost_usd REAL NOT NULL DEFAULT 0,
                final_cost_usd REAL NOT NULL DEFAULT 0,
                saved_usd REAL NOT NULL DEFAULT 0,
                status TEXT NOT NULL,
                reason TEXT NOT NULL,
                incident_type TEXT,
                alert INTEGER NOT NULL DEFAULT 0,
                prompt_hash TEXT NOT NULL DEFAULT '',
                response_status INTEGER,
                latency_ms REAL,
                response_json TEXT NOT NULL DEFAULT '{}',
                commit_sha TEXT NOT NULL DEFAULT '',
                commit_msg TEXT NOT NULL DEFAULT '',
                error_log TEXT NOT NULL DEFAULT '',
                service_name TEXT NOT NULL DEFAULT '',
                tokens_saved INTEGER NOT NULL DEFAULT 0,
                phylax_actions TEXT NOT NULL DEFAULT '',
                guardrail_rule TEXT NOT NULL DEFAULT '',
                cached_tokens INTEGER NOT NULL DEFAULT 0,
                task_outcome TEXT NOT NULL DEFAULT 'unknown',
                tool_signature TEXT NOT NULL DEFAULT '',
                prompt_preview TEXT NOT NULL DEFAULT '',
                org_id TEXT NOT NULL DEFAULT 'default-org'
            );
            CREATE INDEX IF NOT EXISTS idx_requests_project_time
                ON requests(project, created_at);
            CREATE INDEX IF NOT EXISTS idx_requests_trace_hash
                ON requests(trace_id, prompt_hash, created_at);
            CREATE INDEX IF NOT EXISTS idx_requests_agent_time
                ON requests(agent_id, created_at);

            CREATE TABLE IF NOT EXISTS budgets (
                project TEXT PRIMARY KEY,
                limit_usd REAL NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS agent_policies (
                agent_id TEXT PRIMARY KEY,
                mode TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS deployments (
                id TEXT PRIMARY KEY,
                project TEXT NOT NULL,
                deploy_sha TEXT NOT NULL,
                commit_message TEXT NOT NULL,
                author TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(project, deploy_sha)
            );
            CREATE INDEX IF NOT EXISTS idx_deployments_project_time
                ON deployments(project, created_at);

            CREATE TABLE IF NOT EXISTS incidents (
                id TEXT PRIMARY KEY,
                request_id TEXT NOT NULL,
                created_at TEXT NOT NULL,
                project TEXT NOT NULL,
                agent_id TEXT NOT NULL,
                trace_id TEXT NOT NULL,
                deploy_sha TEXT NOT NULL,
                incident_type TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'OPEN'
                    CHECK(status IN ('OPEN', 'VERIFIED', 'DISMISSED')),
                reason TEXT NOT NULL,
                recalled_memory TEXT NOT NULL DEFAULT '',
                recommended_fix TEXT NOT NULL DEFAULT '',
                applied_policy TEXT NOT NULL DEFAULT '',
                verified_note TEXT NOT NULL DEFAULT '',
                memory_source TEXT NOT NULL DEFAULT '',
                FOREIGN KEY(request_id) REFERENCES requests(id)
            );
            CREATE INDEX IF NOT EXISTS idx_incidents_status_time
                ON incidents(status, created_at);

            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS memory_entries (
                id TEXT PRIMARY KEY,
                created_at TEXT NOT NULL,
                category TEXT NOT NULL,
                incident_type TEXT NOT NULL,
                project TEXT NOT NULL,
                agent_id TEXT NOT NULL,
                deploy_sha TEXT NOT NULL,
                cost_saved REAL NOT NULL DEFAULT 0,
                summary TEXT NOT NULL,
                recommended_fix TEXT NOT NULL,
                applied_policy TEXT NOT NULL,
                source TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                email TEXT NOT NULL UNIQUE,
                full_name TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'engineer'
                    CHECK(role IN ('admin', 'engineer', 'viewer')),
                created_at TEXT NOT NULL,
                last_login_at TEXT,
                failed_attempts INTEGER NOT NULL DEFAULT 0,
                locked_until TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_users_email
                ON users(email);

            CREATE TABLE IF NOT EXISTS sessions (
                token_hash TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                revoked_at TEXT,
                FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
            );
            CREATE INDEX IF NOT EXISTS idx_sessions_user_id
                ON sessions(user_id);

            CREATE TABLE IF NOT EXISTS kill_switches (
                scope_type TEXT NOT NULL CHECK(scope_type IN ('global', 'agent', 'model')),
                scope_value TEXT NOT NULL DEFAULT '',
                active INTEGER NOT NULL DEFAULT 0,
                reason TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL,
                PRIMARY KEY (scope_type, scope_value)
            );

            CREATE TABLE IF NOT EXISTS learned_rules (
                id TEXT PRIMARY KEY,
                project TEXT NOT NULL,
                agent_id TEXT NOT NULL,
                incident_type TEXT NOT NULL,
                rule_text TEXT NOT NULL,
                applied_policy TEXT NOT NULL DEFAULT 'DOWNGRADE',
                trim_history INTEGER NOT NULL DEFAULT 1,
                downgrade_model INTEGER NOT NULL DEFAULT 1,
                source TEXT NOT NULL DEFAULT 'Vectorize Hindsight',
                updated_at TEXT NOT NULL,
                UNIQUE(project, agent_id)
            );
            CREATE INDEX IF NOT EXISTS idx_learned_rules_agent
                ON learned_rules(agent_id, project);

            CREATE TABLE IF NOT EXISTS api_keys (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                key_prefix TEXT NOT NULL,
                key_hash TEXT NOT NULL UNIQUE,
                project TEXT NOT NULL DEFAULT 'Support-Bot',
                agent_id TEXT NOT NULL DEFAULT '',
                created_by TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                last_used_at TEXT,
                revoked_at TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_api_keys_hash
                ON api_keys(key_hash);

            CREATE TABLE IF NOT EXISTS provider_secrets (
                provider TEXT PRIMARY KEY,
                ciphertext TEXT NOT NULL,
                key_hint TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL,
                updated_by TEXT NOT NULL DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS notification_channels (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                channel_type TEXT NOT NULL CHECK(channel_type IN ('slack', 'telegram', 'webhook', 'email')),
                target TEXT NOT NULL,
                secret TEXT NOT NULL DEFAULT '',
                enabled INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                created_by TEXT NOT NULL DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS notification_logs (
                id TEXT PRIMARY KEY,
                channel_id TEXT NOT NULL,
                channel_type TEXT NOT NULL,
                event_type TEXT NOT NULL,
                title TEXT NOT NULL,
                status TEXT NOT NULL,
                detail TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_notification_logs_time
                ON notification_logs(created_at);

            CREATE TABLE IF NOT EXISTS organizations (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                slug TEXT NOT NULL UNIQUE,
                plan TEXT NOT NULL DEFAULT 'pro',
                created_at TEXT NOT NULL
            );
            """
    )
    now = utc_now()
    conn.execute(
        "INSERT OR IGNORE INTO organizations(id, name, slug, plan, created_at) VALUES (?, ?, ?, ?, ?)",
        ("default-org", "Default Workspace", "default-org", "enterprise", now),
    )
    for project, amount in DEFAULT_BUDGETS.items():
        conn.execute(
            "INSERT OR IGNORE INTO budgets(project, limit_usd, updated_at) VALUES (?, ?, ?)",
            (project, amount, now),
        )
    for key, value in DEFAULT_SETTINGS.items():
        conn.execute(
            "INSERT OR IGNORE INTO settings(key, value) VALUES (?, ?)", (key, value)
        )
    for column, definition in (
        ("commit_sha", "TEXT NOT NULL DEFAULT ''"),
        ("commit_msg", "TEXT NOT NULL DEFAULT ''"),
        ("error_log", "TEXT NOT NULL DEFAULT ''"),
        ("service_name", "TEXT NOT NULL DEFAULT ''"),
        ("tokens_saved", "INTEGER NOT NULL DEFAULT 0"),
        ("phylax_actions", "TEXT NOT NULL DEFAULT ''"),
        ("guardrail_rule", "TEXT NOT NULL DEFAULT ''"),
        ("cached_tokens", "INTEGER NOT NULL DEFAULT 0"),
        ("task_outcome", "TEXT NOT NULL DEFAULT 'unknown'"),
        ("tool_signature", "TEXT NOT NULL DEFAULT ''"),
        ("prompt_preview", "TEXT NOT NULL DEFAULT ''"),
        ("org_id", "TEXT NOT NULL DEFAULT 'default-org'"),
    ):
        if not conn.execute("PRAGMA table_info(requests)").fetchall() or \
                column not in {row["name"] for row in conn.execute("PRAGMA table_info(requests)").fetchall()}:
            conn.execute(f"ALTER TABLE requests ADD COLUMN {column} {definition}")
    for table in ("api_keys", "users"):
        cols = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        if cols and "org_id" not in cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN org_id TEXT NOT NULL DEFAULT 'default-org'")


def rows(sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    conn = connect()
    return [dict(row) for row in conn.execute(sql, params).fetchall()]


def one(sql: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
    conn = connect()
    row = conn.execute(sql, params).fetchone()
    return dict(row) if row else None


def record_request(record: dict[str, Any], conn: sqlite3.Connection | None = None) -> str:
    request_id = str(record.get("id") or uuid4())
    values = (
        request_id,
        record.get("created_at") or utc_now(),
        record.get("provider", "OpenAI"),
        record.get("project", "Support-Bot"),
        record.get("user", "unknown"),
        record.get("agent_id", "unknown-agent"),
        record.get("trace_id", "no-trace"),
        record.get("deploy_version", "unknown"),
        record.get("deploy_sha", ""),
        record.get("original_model", ""),
        record.get("final_model", ""),
        int(record.get("input_tokens", 0)),
        int(record.get("output_tokens", 0)),
        int(record.get("tokens", 0)),
        float(record.get("original_cost_usd", 0)),
        float(record.get("final_cost_usd", 0)),
        float(record.get("saved_usd", 0)),
        record.get("status", "ALLOWED"),
        record.get("reason", ""),
        record.get("incident_type"),
        int(bool(record.get("alert"))),
        record.get("prompt_hash", ""),
        record.get("response_status"),
        record.get("latency_ms"),
        json.dumps(record.get("response", {}), separators=(",", ":"), default=str),
        record.get("commit_sha", ""),
        record.get("commit_msg", ""),
        record.get("error_log", ""),
        record.get("service_name", ""),
        int(record.get("tokens_saved", 0)),
        record.get("phylax_actions", ""),
        record.get("guardrail_rule", ""),
        int(record.get("cached_tokens", 0)),
        record.get("task_outcome", "unknown"),
        record.get("tool_signature", ""),
        str(record.get("prompt_preview", ""))[:600],
        str(record.get("org_id", "default-org") or "default-org"),
    )
    sql = """INSERT INTO requests(
        id, created_at, provider, project, user, agent_id, trace_id, deploy_version,
        deploy_sha, original_model, final_model, input_tokens, output_tokens, tokens,
        original_cost_usd, final_cost_usd, saved_usd, status, reason, incident_type,
        alert, prompt_hash, response_status, latency_ms, response_json,
        commit_sha, commit_msg, error_log, service_name,
        tokens_saved, phylax_actions, guardrail_rule,
        cached_tokens, task_outcome, tool_signature, prompt_preview, org_id
    ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)"""
    if conn is not None:
        conn.execute(sql, values)
    else:
        with transaction() as own:
            own.execute(sql, values)
    record["id"] = request_id
    record["request_id"] = request_id
    return request_id


def create_incident(record: dict[str, Any], conn: sqlite3.Connection | None = None) -> str:
    incident_id = str(uuid4())
    request_id = str(record.get("request_id") or record.get("id"))
    values = (
        incident_id,
        request_id,
        record.get("created_at") or utc_now(),
        record.get("project", ""),
        record.get("agent_id", ""),
        record.get("trace_id", ""),
        record.get("deploy_sha", ""),
        record.get("incident_type") or "unknown_incident",
        record.get("reason", ""),
    )
    sql = """INSERT INTO incidents(
        id, request_id, created_at, project, agent_id, trace_id, deploy_sha,
        incident_type, reason
    ) VALUES (?,?,?,?,?,?,?,?,?)"""
    if conn is not None:
        conn.execute(sql, values)
    else:
        with transaction() as own:
            own.execute(sql, values)
    return incident_id


def get_setting(key: str, default: str = "") -> str:
    row = one("SELECT value FROM settings WHERE key=?", (key,))
    return row["value"] if row else default


def set_setting(key: str, value: str) -> None:
    with transaction() as conn:
        conn.execute(
            "INSERT INTO settings(key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )


def get_budgets() -> dict[str, float]:
    return {row["project"]: float(row["limit_usd"]) for row in rows(
        "SELECT project, limit_usd FROM budgets ORDER BY project"
    )}


def set_budget(project: str, amount: float) -> None:
    with transaction() as conn:
        conn.execute(
            "INSERT INTO budgets(project, limit_usd, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(project) DO UPDATE SET limit_usd=excluded.limit_usd, "
            "updated_at=excluded.updated_at",
            (project, float(amount), utc_now()),
        )


def get_policy(agent_id: str) -> str | None:
    row = one("SELECT mode FROM agent_policies WHERE agent_id=?", (agent_id,))
    return row["mode"] if row else None


def get_policies() -> dict[str, str]:
    return {row["agent_id"]: row["mode"] for row in rows(
        "SELECT agent_id, mode FROM agent_policies ORDER BY agent_id"
    )}


def set_policy(agent_id: str, mode: str) -> None:
    with transaction() as conn:
        if mode == "NORMAL":
            conn.execute("DELETE FROM agent_policies WHERE agent_id=?", (agent_id,))
        else:
            conn.execute(
                "INSERT INTO agent_policies(agent_id, mode, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(agent_id) DO UPDATE SET mode=excluded.mode, "
                "updated_at=excluded.updated_at",
                (agent_id, mode, utc_now()),
            )


def insert_deployment(project: str, deploy_sha: str, commit_message: str, author: str) -> dict[str, Any]:
    deployment = {
        "id": str(uuid4()),
        "project": project,
        "deploy_sha": deploy_sha,
        "commit_message": commit_message,
        "author": author,
        "created_at": utc_now(),
    }
    with transaction() as conn:
        conn.execute(
            "INSERT INTO deployments(id, project, deploy_sha, commit_message, author, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(project, deploy_sha) DO UPDATE SET "
            "commit_message=excluded.commit_message, author=excluded.author, created_at=excluded.created_at",
            tuple(deployment[key] for key in ("id", "project", "deploy_sha", "commit_message", "author", "created_at")),
        )
    return deployment


def update_request(request_id: str, fields: dict[str, Any]) -> None:
    allowed = {
        "input_tokens", "output_tokens", "tokens", "original_cost_usd", "final_cost_usd",
        "saved_usd", "response_status", "latency_ms", "response_json", "status",
        "reason", "incident_type", "alert", "final_model",
        "tokens_saved", "phylax_actions", "guardrail_rule",
        "cached_tokens", "task_outcome", "tool_signature",
    }
    updates = {key: value for key, value in fields.items() if key in allowed}
    if "response" in fields:
        updates["response_json"] = json.dumps(fields["response"], separators=(",", ":"), default=str)
    if "alert" in updates:
        updates["alert"] = int(bool(updates["alert"]))
    if not updates:
        return
    clause = ", ".join(f"{key}=?" for key in updates)
    with transaction() as conn:
        conn.execute(
            f"UPDATE requests SET {clause} WHERE id=?",
            tuple(updates.values()) + (request_id,),
        )


def update_incident(incident_id: str, fields: dict[str, Any]) -> None:
    allowed = {
        "status", "recalled_memory", "recommended_fix", "applied_policy",
        "verified_note", "memory_source",
    }
    updates = {key: value for key, value in fields.items() if key in allowed}
    if not updates:
        return
    clause = ", ".join(f"{key}=?" for key in updates)
    with transaction() as conn:
        conn.execute(
            f"UPDATE incidents SET {clause} WHERE id=?",
            tuple(updates.values()) + (incident_id,),
        )


def get_kill_switches() -> list[dict[str, Any]]:
    return rows(
        "SELECT scope_type, scope_value, active, reason, updated_at "
        "FROM kill_switches ORDER BY CASE scope_type WHEN 'global' THEN 0 WHEN 'agent' THEN 1 ELSE 2 END, scope_value"
    )


def set_kill_switch(scope_type: str, scope_value: str, active: bool, reason: str = "") -> dict[str, Any]:
    normalized_type = scope_type.strip().lower()
    if normalized_type not in {"global", "agent", "model"}:
        raise ValueError("scope_type must be 'global', 'agent', or 'model'")
    normalized_value = "global" if normalized_type == "global" else scope_value.strip()
    if normalized_type != "global" and not normalized_value:
        raise ValueError(f"scope_value is required for scope_type='{normalized_type}'")
    now = utc_now()
    clean_reason = reason.strip() or (
        f"{normalized_type.title()} kill switch engaged" if active else f"{normalized_type.title()} kill switch cleared"
    )
    with transaction() as conn:
        conn.execute(
            "INSERT INTO kill_switches(scope_type, scope_value, active, reason, updated_at) "
            "VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(scope_type, scope_value) DO UPDATE SET "
            "active=excluded.active, reason=excluded.reason, updated_at=excluded.updated_at",
            (normalized_type, normalized_value, int(bool(active)), clean_reason, now),
        )
    return {
        "scope_type": normalized_type,
        "scope_value": normalized_value,
        "active": bool(active),
        "reason": clean_reason,
        "updated_at": now,
    }


def get_active_kill_switch(agent_id: str, model: str) -> dict[str, Any] | None:
    """Return the highest-priority active kill switch matching this request in sub-10ms."""
    conn = connect()
    row = conn.execute(
        "SELECT scope_type, scope_value, active, reason, updated_at FROM kill_switches "
        "WHERE active=1 AND ("
        "  scope_type='global' "
        "  OR (scope_type='agent' AND LOWER(scope_value)=LOWER(?)) "
        "  OR (scope_type='model' AND LOWER(scope_value)=LOWER(?))"
        ") "
        "ORDER BY CASE scope_type WHEN 'global' THEN 0 WHEN 'agent' THEN 1 ELSE 2 END LIMIT 1",
        (agent_id.strip(), model.strip()),
    ).fetchone()
    if not row:
        return None
    result = dict(row)
    result["active"] = bool(result["active"])
    return result


def upsert_learned_rule(
    *,
    project: str,
    agent_id: str,
    incident_type: str,
    rule_text: str,
    applied_policy: str = "DOWNGRADE",
    trim_history: bool = True,
    downgrade_model: bool = True,
    source: str = "Vectorize Hindsight",
) -> dict[str, Any]:
    now = utc_now()
    rule_id = str(uuid4())
    with transaction() as conn:
        conn.execute(
            "INSERT INTO learned_rules(id, project, agent_id, incident_type, rule_text, applied_policy, "
            "trim_history, downgrade_model, source, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(project, agent_id) DO UPDATE SET "
            "incident_type=excluded.incident_type, rule_text=excluded.rule_text, "
            "applied_policy=excluded.applied_policy, trim_history=excluded.trim_history, "
            "downgrade_model=excluded.downgrade_model, source=excluded.source, updated_at=excluded.updated_at",
            (
                rule_id,
                project.strip(),
                agent_id.strip(),
                incident_type.strip(),
                rule_text.strip(),
                applied_policy.strip().upper(),
                int(bool(trim_history)),
                int(bool(downgrade_model)),
                source,
                now,
            ),
        )
    return get_learned_rule(project, agent_id) or {
        "id": rule_id,
        "project": project,
        "agent_id": agent_id,
        "incident_type": incident_type,
        "rule_text": rule_text,
        "applied_policy": applied_policy,
        "trim_history": bool(trim_history),
        "downgrade_model": bool(downgrade_model),
        "source": source,
        "updated_at": now,
    }


def get_learned_rule(project: str, agent_id: str) -> dict[str, Any] | None:
    row = one(
        "SELECT * FROM learned_rules WHERE LOWER(project)=LOWER(?) AND LOWER(agent_id)=LOWER(?) LIMIT 1",
        (project.strip(), agent_id.strip()),
    )
    if row is None:
        row = one(
            "SELECT * FROM learned_rules WHERE LOWER(agent_id)=LOWER(?) ORDER BY updated_at DESC LIMIT 1",
            (agent_id.strip(),),
        )
    if row is None:
        return None
    row["trim_history"] = bool(row["trim_history"])
    row["downgrade_model"] = bool(row["downgrade_model"])
    return row


def get_learned_rules() -> list[dict[str, Any]]:
    items = rows("SELECT * FROM learned_rules ORDER BY updated_at DESC")
    for item in items:
        item["trim_history"] = bool(item["trim_history"])
        item["downgrade_model"] = bool(item["downgrade_model"])
    return items


def create_organization(name: str, slug: str, plan: str = "pro") -> dict[str, Any]:
    clean_name = " ".join(str(name or "").split())
    clean_slug = str(slug or "").strip().lower()
    if len(clean_name) < 2 or not clean_slug or not all(c.isalnum() or c == "-" for c in clean_slug):
        raise ValueError("Organization requires a valid name and lowercase slug (letters, digits, hyphens).")
    now = utc_now()
    org_id = clean_slug
    with transaction() as conn:
        existing = conn.execute("SELECT id FROM organizations WHERE slug=? OR id=?", (clean_slug, org_id)).fetchone()
        if existing:
            raise ValueError(f"Organization '{clean_slug}' already exists.")
        conn.execute(
            "INSERT INTO organizations(id, name, slug, plan, created_at) VALUES (?, ?, ?, ?, ?)",
            (org_id, clean_name, clean_slug, plan.strip().lower() or "pro", now),
        )
    return {"id": org_id, "name": clean_name, "slug": clean_slug, "plan": plan.strip().lower() or "pro", "created_at": now}


def list_organizations() -> list[dict[str, Any]]:
    initialize()
    return rows("SELECT * FROM organizations ORDER BY created_at")


def backend_info() -> dict[str, Any]:
    """Return active persistence backend diagnostics."""
    database_url = os.getenv("DATABASE_URL", "").strip()
    return {
        "backend": "postgresql" if database_url.startswith(("postgres://", "postgresql://")) else "sqlite",
        "path": str(DB_PATH.as_posix()) if not database_url else "DATABASE_URL configured",
        "vercel": bool(os.getenv("VERCEL")),
        "wal_mode": True,
    }


def export_snapshot() -> dict[str, Any]:
    """Export non-sensitive governance state and telemetry for backup/audit."""
    initialize()
    return {
        "exported_at": utc_now(),
        "backend": backend_info(),
        "budgets": get_budgets(),
        "policies": get_policies(),
        "kill_switches": get_kill_switches(),
        "learned_rules": get_learned_rules(),
        "deployments": rows("SELECT * FROM deployments ORDER BY created_at DESC LIMIT 500"),
        "incidents": rows("SELECT * FROM incidents ORDER BY created_at DESC LIMIT 500"),
        "requests_count": int((one("SELECT COUNT(*) AS cnt FROM requests") or {}).get("cnt", 0)),
    }


def reset() -> None:
    with transaction() as conn:
        conn.execute("DELETE FROM incidents")
        conn.execute("DELETE FROM requests")
        conn.execute("DELETE FROM deployments")
        conn.execute("DELETE FROM agent_policies")
        conn.execute("DELETE FROM memory_entries")
        conn.execute("DELETE FROM kill_switches")
        conn.execute("DELETE FROM learned_rules")
        conn.execute("DELETE FROM budgets")
        conn.execute("DELETE FROM settings")
        now = utc_now()
        for project, amount in DEFAULT_BUDGETS.items():
            conn.execute(
                "INSERT INTO budgets(project, limit_usd, updated_at) VALUES (?, ?, ?)",
                (project, amount, now),
            )
        for key, value in DEFAULT_SETTINGS.items():
            conn.execute("INSERT INTO settings(key, value) VALUES (?, ?)", (key, value))


def close_connections() -> None:
    """Close cached SQLite handles during tests or orderly process shutdown."""
    with _connection_lock:
        open_connections = list(_open_connections.values())
        _open_connections.clear()
    for conn in open_connections:
        conn.close()
    _connection_state.connection = None
    _connection_state.path = None
    _initialized_paths.clear()
