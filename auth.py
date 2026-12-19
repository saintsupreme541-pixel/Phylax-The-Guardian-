"""Standard-library authentication, session management, and RBAC helpers."""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import re
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

import database as db

PBKDF2_ALGORITHM = "pbkdf2_sha256"
PBKDF2_ITERATIONS = 260_000
SALT_BYTES = 16
SESSION_TTL_HOURS = 24
MAX_FAILED_ATTEMPTS = 5
LOCKOUT_MINUTES = 5
VALID_ROLES = {"admin", "engineer", "viewer"}

_EMAIL_RE = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$")
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")


class AuthError(ValueError):
    """Base authentication error safe for user display."""


class ValidationError(AuthError):
    """Invalid user-supplied registration or login field."""


class DuplicateEmailError(AuthError):
    """Attempted to register an email that already exists."""


class InvalidCredentialsError(AuthError):
    """Email or password verification failed."""


class AccountLockedError(AuthError):
    """Account is temporarily locked due to consecutive failed logins."""

    def __init__(self, retry_after_seconds: int, locked_until: str) -> None:
        self.retry_after_seconds = max(1, int(retry_after_seconds))
        self.locked_until = locked_until
        minutes = (self.retry_after_seconds + 59) // 60
        super().__init__(
            f"Too many failed sign-in attempts. Try again in {self.retry_after_seconds}s (~{minutes}m)."
        )


def allow_demo_login() -> bool:
    """Return True when the env-gated demo workspace login button is enabled."""
    return os.getenv("ALLOW_DEMO_LOGIN", "false").strip().lower() in {"1", "true", "yes", "on"}


def require_api_auth() -> bool:
    """Return True when management API routes require a valid Bearer session."""
    return os.getenv("REQUIRE_API_AUTH", "true").strip().lower() in {"1", "true", "yes", "on"}


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _format_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="milliseconds")


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def normalize_email(email: str) -> str:
    normalized = _CTRL_RE.sub("", str(email or "")).strip().lower()
    if not normalized or len(normalized) > 254 or not _EMAIL_RE.match(normalized):
        raise ValidationError("Enter a valid work email address.")
    return normalized


def sanitize_name(full_name: str) -> str:
    cleaned = _CTRL_RE.sub("", str(full_name or ""))
    cleaned = " ".join(cleaned.split())
    if len(cleaned) < 2:
        raise ValidationError("Enter your full name (at least 2 characters).")
    if len(cleaned) > 100:
        raise ValidationError("Full name must be 100 characters or fewer.")
    return cleaned


def validate_password(password: str, confirm_password: str | None = None) -> str:
    raw = str(password or "")
    if len(raw) < 8:
        raise ValidationError("Password must be at least 8 characters long.")
    if not re.search(r"[A-Za-z]", raw) or not re.search(r"\d", raw):
        raise ValidationError("Password must include at least one letter and one number.")
    if confirm_password is not None and raw != str(confirm_password):
        raise ValidationError("Passwords do not match.")
    return raw


def hash_password(password: str) -> str:
    """Hash a password using PBKDF2-HMAC-SHA256 with a per-user random salt."""
    salt = secrets.token_bytes(SALT_BYTES)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    salt_b64 = base64.urlsafe_b64encode(salt).decode("ascii")
    hash_b64 = base64.urlsafe_b64encode(digest).decode("ascii")
    return f"{PBKDF2_ALGORITHM}${PBKDF2_ITERATIONS}${salt_b64}${hash_b64}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a plaintext password against a stored PBKDF2 hash in constant time."""
    if not password or not stored_hash:
        return False
    parts = stored_hash.split("$")
    if len(parts) != 4:
        return False
    algorithm, iter_text, salt_b64, expected_b64 = parts
    if algorithm != PBKDF2_ALGORITHM:
        return False
    try:
        iterations = int(iter_text)
        if iterations < 10_000:
            return False
        salt = base64.urlsafe_b64decode(salt_b64.encode("ascii"))
        expected = base64.urlsafe_b64decode(expected_b64.encode("ascii"))
    except (ValueError, TypeError):
        return False
    computed = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return hmac.compare_digest(computed, expected)


def hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def sanitize_user(row: dict[str, Any]) -> dict[str, Any]:
    """Strip sensitive credential and lockout fields before returning a user profile."""
    return {
        "id": row["id"],
        "email": row["email"],
        "full_name": row["full_name"],
        "role": row["role"],
        "created_at": row["created_at"],
        "last_login_at": row.get("last_login_at"),
    }


def ensure_seeded_admin() -> None:
    """Seed one initial admin only if users is empty and env credentials are supplied."""
    email_raw = os.getenv("DEMO_ADMIN_EMAIL", "").strip()
    password_raw = os.getenv("DEMO_ADMIN_PASSWORD", "").strip()
    if not email_raw or not password_raw:
        return
    db.initialize()
    count_row = db.one("SELECT COUNT(*) AS cnt FROM users")
    if count_row and int(count_row["cnt"]) > 0:
        return
    try:
        email = normalize_email(email_raw)
        validate_password(password_raw)
    except ValidationError:
        return
    now = _format_iso(_utc_now())
    pw_hash = hash_password(password_raw)
    with db.transaction() as conn:
        existing = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        if existing == 0:
            conn.execute(
                "INSERT OR IGNORE INTO users(id, email, full_name, password_hash, role, created_at) "
                "VALUES (?, ?, ?, ?, 'admin', ?)",
                (str(uuid4()), email, "Guardian Admin", pw_hash, now),
            )


def _create_session(user_id: str) -> str:
    raw_token = secrets.token_urlsafe(32)
    token_digest = hash_token(raw_token)
    now = _utc_now()
    expires = now + timedelta(hours=SESSION_TTL_HOURS)
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO sessions(token_hash, user_id, created_at, expires_at, revoked_at) "
            "VALUES (?, ?, ?, ?, NULL)",
            (token_digest, user_id, _format_iso(now), _format_iso(expires)),
        )
    return raw_token


def register_user(
    *,
    full_name: str,
    email: str,
    password: str,
    confirm_password: str | None = None,
    role: str = "engineer",
) -> dict[str, Any]:
    """Create a new user account, assign a role, and return {token, user}."""
    db.initialize()
    ensure_seeded_admin()
    clean_name = sanitize_name(full_name)
    clean_email = normalize_email(email)
    valid_password = validate_password(password, confirm_password)
    assigned_role = role if role in VALID_ROLES else "engineer"
    user_id = str(uuid4())
    now = _format_iso(_utc_now())
    pw_hash = hash_password(valid_password)

    try:
        with db.transaction() as conn:
            existing = conn.execute("SELECT id FROM users WHERE email=?", (clean_email,)).fetchone()
            if existing:
                raise DuplicateEmailError("An account with this email already exists.")
            conn.execute(
                "INSERT INTO users(id, email, full_name, password_hash, role, created_at, last_login_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (user_id, clean_email, clean_name, pw_hash, assigned_role, now, now),
            )
    except sqlite3.IntegrityError as exc:
        raise DuplicateEmailError("An account with this email already exists.") from exc

    token = _create_session(user_id)
    user_row = db.one("SELECT * FROM users WHERE id=?", (user_id,))
    return {"token": token, "user": sanitize_user(user_row or {
        "id": user_id,
        "email": clean_email,
        "full_name": clean_name,
        "role": assigned_role,
        "created_at": now,
        "last_login_at": now,
    })}


def authenticate_user(*, email: str, password: str) -> dict[str, Any]:
    """Verify credentials, enforce brute-force lockout, and return {token, user}."""
    db.initialize()
    ensure_seeded_admin()
    clean_email = normalize_email(email)
    raw_password = str(password or "")
    if not raw_password:
        raise InvalidCredentialsError("Invalid email or password.")

    user = db.one("SELECT * FROM users WHERE email=?", (clean_email,))
    now = _utc_now()
    if user is None:
        # Spend comparable PBKDF2 work on unknown emails to reduce timing side-channels.
        verify_password(raw_password, hash_password("DummyPassword123"))
        raise InvalidCredentialsError("Invalid email or password.")

    locked_until_dt = _parse_iso(user.get("locked_until"))
    if locked_until_dt is not None and locked_until_dt > now:
        remaining = int((locked_until_dt - now).total_seconds()) + 1
        raise AccountLockedError(remaining, _format_iso(locked_until_dt))

    if not verify_password(raw_password, user["password_hash"]):
        prev_attempts = 0 if (locked_until_dt is not None and locked_until_dt <= now) else int(user.get("failed_attempts") or 0)
        attempts = prev_attempts + 1
        locked_until = (
            _format_iso(now + timedelta(minutes=LOCKOUT_MINUTES))
            if attempts >= MAX_FAILED_ATTEMPTS
            else None
        )
        with db.transaction() as conn:
            conn.execute(
                "UPDATE users SET failed_attempts=?, locked_until=? WHERE id=?",
                (attempts, locked_until, user["id"]),
            )
        if locked_until is not None:
            raise AccountLockedError(LOCKOUT_MINUTES * 60, locked_until)
        raise InvalidCredentialsError("Invalid email or password.")

    now_iso = _format_iso(now)
    with db.transaction() as conn:
        conn.execute(
            "UPDATE users SET failed_attempts=0, locked_until=NULL, last_login_at=? WHERE id=?",
            (now_iso, user["id"]),
        )
    token = _create_session(user["id"])
    refreshed = db.one("SELECT * FROM users WHERE id=?", (user["id"],))
    return {"token": token, "user": sanitize_user(refreshed or user)}


def login_demo_workspace() -> dict[str, Any]:
    """Create or resume an isolated demo engineer session when ALLOW_DEMO_LOGIN=true."""
    if not allow_demo_login():
        raise AuthError("Demo workspace login is disabled.")
    db.initialize()
    ensure_seeded_admin()
    demo_email = "demo@phylax-guardian.local"
    now_iso = _format_iso(_utc_now())
    user = db.one("SELECT * FROM users WHERE email=?", (demo_email,))
    if user is None:
        user_id = str(uuid4())
        random_pw = hash_password(secrets.token_urlsafe(24))
        with db.transaction() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO users(id, email, full_name, password_hash, role, created_at, last_login_at) "
                "VALUES (?, ?, ?, ?, 'engineer', ?, ?)",
                (user_id, demo_email, "Demo Workspace", random_pw, now_iso, now_iso),
            )
        user = db.one("SELECT * FROM users WHERE email=?", (demo_email,))
    else:
        with db.transaction() as conn:
            conn.execute(
                "UPDATE users SET last_login_at=? WHERE id=?",
                (now_iso, user["id"]),
            )
    assert user is not None
    token = _create_session(user["id"])
    return {"token": token, "user": sanitize_user(user)}


def get_user_by_token(raw_token: str | None) -> dict[str, Any] | None:
    """Validate a raw Bearer token and return the sanitized user, or None."""
    if not raw_token or not isinstance(raw_token, str):
        return None
    candidate = raw_token.strip()
    if not candidate:
        return None
    db.initialize()
    digest = hash_token(candidate)
    row = db.one(
        "SELECT s.token_hash, s.expires_at, s.revoked_at, "
        "u.id, u.email, u.full_name, u.role, u.created_at, u.last_login_at "
        "FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token_hash = ?",
        (digest,),
    )
    if not row:
        return None
    if not hmac.compare_digest(row["token_hash"], digest):
        return None
    if row.get("revoked_at"):
        return None
    expires_dt = _parse_iso(row.get("expires_at"))
    if expires_dt is None or expires_dt <= _utc_now():
        return None
    return sanitize_user(row)


def revoke_token(raw_token: str | None) -> bool:
    """Revoke an active session token. Returns True if a session row was updated."""
    if not raw_token or not isinstance(raw_token, str):
        return False
    candidate = raw_token.strip()
    if not candidate:
        return False
    db.initialize()
    digest = hash_token(candidate)
    now_iso = _format_iso(_utc_now())
    with db.transaction() as conn:
        result = conn.execute(
            "UPDATE sessions SET revoked_at=? WHERE token_hash=? AND revoked_at IS NULL",
            (now_iso, digest),
        )
        return result.rowcount > 0


def require_gateway_auth() -> bool:
    """Return True when /v1/chat/completions requires a valid Phylax gateway API key."""
    return os.getenv("REQUIRE_GATEWAY_AUTH", "false").strip().lower() in {"1", "true", "yes", "on"}


def create_gateway_key(
    *,
    name: str,
    project: str = "Support-Bot",
    agent_id: str = "",
    org_id: str = "default-org",
    created_by: str = "",
) -> dict[str, Any]:
    """Generate a scoped Phylax gateway API key (plaintext returned once, SHA-256 stored)."""
    clean_name = sanitize_name(name)
    clean_org = str(org_id or "default-org").strip() or "default-org"
    raw_key = f"phylax_sk_{secrets.token_urlsafe(24)}"
    key_prefix = raw_key[:18]
    key_hash = hash_token(raw_key)
    key_id = str(uuid4())
    now_iso = _format_iso(_utc_now())
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO api_keys(id, name, key_prefix, key_hash, project, agent_id, org_id, created_by, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (key_id, clean_name, key_prefix, key_hash, project.strip() or "Support-Bot", agent_id.strip(), clean_org, created_by, now_iso),
        )
    return {
        "id": key_id,
        "name": clean_name,
        "key_prefix": key_prefix,
        "api_key": raw_key,
        "project": project.strip() or "Support-Bot",
        "agent_id": agent_id.strip(),
        "org_id": clean_org,
        "created_at": now_iso,
    }


def verify_gateway_key(raw_key: str | None) -> dict[str, Any] | None:
    """Validate a gateway API key against SHA-256 hashes and update last_used_at."""
    if not raw_key or not isinstance(raw_key, str):
        return None
    candidate = raw_key.strip()
    if not candidate:
        return None
    db.initialize()
    digest = hash_token(candidate)
    row = db.one(
        "SELECT id, name, key_prefix, key_hash, project, agent_id, org_id, created_by, created_at, last_used_at, revoked_at "
        "FROM api_keys WHERE key_hash=?",
        (digest,),
    )
    if not row or row.get("revoked_at"):
        return None
    if not hmac.compare_digest(row["key_hash"], digest):
        return None
    now_iso = _format_iso(_utc_now())
    with db.transaction() as conn:
        conn.execute("UPDATE api_keys SET last_used_at=? WHERE id=?", (now_iso, row["id"]))
    return {
        "id": row["id"],
        "name": row["name"],
        "key_prefix": row["key_prefix"],
        "project": row["project"],
        "agent_id": row["agent_id"],
        "org_id": row.get("org_id") or "default-org",
        "created_by": row["created_by"],
        "created_at": row["created_at"],
        "last_used_at": now_iso,
    }


def list_gateway_keys() -> list[dict[str, Any]]:
    """Return sanitized gateway key metadata without hashes."""
    db.initialize()
    return db.rows(
        "SELECT id, name, key_prefix, project, agent_id, org_id, created_by, created_at, last_used_at, revoked_at "
        "FROM api_keys ORDER BY created_at DESC"
    )


def revoke_gateway_key(key_id: str) -> bool:
    """Revoke a gateway API key by ID."""
    db.initialize()
    now_iso = _format_iso(_utc_now())
    with db.transaction() as conn:
        result = conn.execute(
            "UPDATE api_keys SET revoked_at=? WHERE id=? AND revoked_at IS NULL",
            (now_iso, key_id),
        )
        return result.rowcount > 0
