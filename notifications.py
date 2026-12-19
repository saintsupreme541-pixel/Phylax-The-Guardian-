"""Multi-channel alerting for incidents, kill switches, and budget exhaustion warnings."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import smtplib
import urllib.error
import urllib.request
from email.message import EmailMessage
from typing import Any
from uuid import uuid4

import database as db
import vault

VALID_CHANNEL_TYPES = {"slack", "telegram", "webhook", "email"}


def _encrypt_optional(secret: str) -> str:
    clean = str(secret or "").strip()
    if not clean:
        return ""
    return vault.encrypt_secret(clean)


def _decrypt_optional(ciphertext: str) -> str:
    if not ciphertext:
        return ""
    try:
        return vault.decrypt_secret(ciphertext)
    except ValueError:
        return ""


def _mask_target(channel_type: str, target: str) -> str:
    clean = str(target or "").strip()
    if channel_type in {"slack", "webhook"} and len(clean) > 24:
        return f"{clean[:22]}...{clean[-6:]}"
    return clean


def create_channel(
    *,
    name: str,
    channel_type: str,
    target: str,
    secret: str = "",
    created_by: str = "",
) -> dict[str, Any]:
    ctype = str(channel_type or "").strip().lower()
    if ctype not in VALID_CHANNEL_TYPES:
        raise ValueError(f"channel_type must be one of: {', '.join(sorted(VALID_CHANNEL_TYPES))}")
    clean_name = " ".join(str(name or "").split())
    if len(clean_name) < 2:
        raise ValueError("Channel name must be at least 2 characters.")
    clean_target = str(target or "").strip()
    if not clean_target:
        raise ValueError("Channel target (webhook URL, chat ID, or email) is required.")
    if ctype in {"slack", "webhook"} and not clean_target.lower().startswith(("http://", "https://")):
        raise ValueError(f"{ctype} target must be an http(s) URL.")
    if ctype == "email" and "@" not in clean_target:
        raise ValueError("Email target must be a valid email address.")
    if ctype == "telegram" and ":" not in clean_target and not str(secret or "").strip():
        raise ValueError("Telegram requires bot_token:chat_id as target or bot_token in secret.")

    channel_id = str(uuid4())
    now = db.utc_now()
    enc_secret = _encrypt_optional(secret)
    db.initialize()
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO notification_channels(id, name, channel_type, target, secret, enabled, created_at, created_by) "
            "VALUES (?, ?, ?, ?, ?, 1, ?, ?)",
            (channel_id, clean_name, ctype, clean_target, enc_secret, now, created_by),
        )
    return {
        "id": channel_id,
        "name": clean_name,
        "channel_type": ctype,
        "target_preview": _mask_target(ctype, clean_target),
        "enabled": True,
        "created_at": now,
        "created_by": created_by,
    }


def list_channels() -> list[dict[str, Any]]:
    db.initialize()
    rows = db.rows(
        "SELECT id, name, channel_type, target, enabled, created_at, created_by "
        "FROM notification_channels ORDER BY created_at DESC"
    )
    return [
        {
            "id": row["id"],
            "name": row["name"],
            "channel_type": row["channel_type"],
            "target_preview": _mask_target(row["channel_type"], row["target"]),
            "enabled": bool(row["enabled"]),
            "created_at": row["created_at"],
            "created_by": row["created_by"],
        }
        for row in rows
    ]


def delete_channel(channel_id: str) -> bool:
    db.initialize()
    with db.transaction() as conn:
        res = conn.execute("DELETE FROM notification_channels WHERE id=?", (channel_id,))
        return res.rowcount > 0


def list_logs(limit: int = 100) -> list[dict[str, Any]]:
    db.initialize()
    return db.rows(
        "SELECT * FROM notification_logs ORDER BY created_at DESC LIMIT ?",
        (max(1, min(int(limit), 500)),),
    )


def _post_json(url: str, body: dict[str, Any], extra_headers: dict[str, str] | None = None) -> tuple[bool, str]:
    raw = json.dumps(body, separators=(",", ":"), default=str).encode("utf-8")
    headers = {"Content-Type": "application/json", **(extra_headers or {})}
    req = urllib.request.Request(url, data=raw, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return 200 <= resp.status < 300, f"HTTP {resp.status}"
    except urllib.error.HTTPError as exc:
        return False, f"HTTP {exc.code}"
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return False, str(exc)


def _send_email(recipient: str, title: str, message: str) -> tuple[bool, str]:
    host = os.getenv("SMTP_HOST", "").strip()
    if not host:
        return False, "SMTP_HOST not configured"
    port = int(os.getenv("SMTP_PORT", "587") or 587)
    user = os.getenv("SMTP_USER", "").strip()
    password = os.getenv("SMTP_PASSWORD", "").strip()
    sender = os.getenv("SMTP_FROM", user or "phylax@localhost").strip()
    msg = EmailMessage()
    msg["Subject"] = f"[Phylax Alert] {title}"
    msg["From"] = sender
    msg["To"] = recipient
    msg.set_content(message)
    try:
        with smtplib.SMTP(host, port, timeout=5) as server:
            if os.getenv("SMTP_TLS", "true").strip().lower() in {"1", "true", "yes"}:
                server.starttls()
            if user and password:
                server.login(user, password)
            server.send_message(msg)
        return True, "SMTP sent"
    except Exception as exc:
        return False, str(exc)


def _deliver_to_channel(channel: dict[str, Any], event_type: str, title: str, payload: dict[str, Any]) -> tuple[bool, str]:
    ctype = channel["channel_type"]
    target = channel["target"]
    secret = _decrypt_optional(channel.get("secret", ""))
    summary = f"[{event_type}] {title}\n{json.dumps(payload, indent=2, default=str)}"

    if ctype == "slack":
        return _post_json(target, {"text": f"*Phylax · {title}*\n`{event_type}`\n```{json.dumps(payload, default=str)[:900]}```"})

    if ctype == "telegram":
        if ":" in target and not secret:
            bot_token, chat_id = target.split(":", 1)
        else:
            bot_token, chat_id = secret, target
        url = f"https://api.telegram.org/bot{bot_token.strip()}/sendMessage"
        return _post_json(url, {"chat_id": chat_id.strip(), "text": summary[:3800]})

    if ctype == "webhook":
        envelope = {"event": event_type, "title": title, "payload": payload, "timestamp": db.utc_now()}
        raw = json.dumps(envelope, separators=(",", ":"), default=str).encode("utf-8")
        headers: dict[str, str] = {}
        if secret:
            sig = hmac.new(secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()
            headers["x-phylax-signature"] = f"sha256={sig}"
        return _post_json(target, envelope, extra_headers=headers)

    return _send_email(target, title, summary)


def dispatch_alert(event_type: str, title: str, payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Send an alert to all enabled notification channels and record audit logs."""
    db.initialize()
    channels = db.rows("SELECT * FROM notification_channels WHERE enabled=1 ORDER BY created_at")
    results: list[dict[str, Any]] = []
    for channel in channels:
        ok, detail = _deliver_to_channel(channel, event_type, title, payload)
        status = "SENT" if ok else "FAILED"
        log_id = str(uuid4())
        now = db.utc_now()
        with db.transaction() as conn:
            conn.execute(
                "INSERT INTO notification_logs(id, channel_id, channel_type, event_type, title, status, detail, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (log_id, channel["id"], channel["channel_type"], event_type, title, status, detail[:300], now),
            )
        results.append({
            "id": log_id,
            "channel_id": channel["id"],
            "channel_type": channel["channel_type"],
            "status": status,
            "detail": detail,
        })
    return results
