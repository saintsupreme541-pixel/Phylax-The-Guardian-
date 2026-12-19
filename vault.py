"""Authenticated encryption-at-rest vault for upstream provider API keys."""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
from typing import Any

import database as db

SUPPORTED_PROVIDERS = ("OpenAI", "Anthropic", "Gemini", "Groq")
_VERSION = "v1"


def _master_secret() -> bytes:
    configured = os.getenv("PHYLAX_MASTER_KEY", "").strip()
    if configured:
        return configured.encode("utf-8")
    # Derive a stable fallback key from deployment secret or local DB path when unset.
    seed = os.getenv("DEMO_ADMIN_PASSWORD", "") or str(db.DB_PATH.resolve())
    return hashlib.sha256(f"phylax-vault-fallback:{seed}".encode("utf-8")).digest()


def _derive_keys(salt: bytes) -> tuple[bytes, bytes]:
    material = hashlib.pbkdf2_hmac("sha256", _master_secret(), salt, 100_000, dklen=64)
    return material[:32], material[32:]


def _keystream(enc_key: bytes, nonce: bytes, length: int) -> bytes:
    blocks: list[bytes] = []
    counter = 0
    while sum(len(b) for b in blocks) < length:
        blocks.append(
            hmac.new(enc_key, nonce + counter.to_bytes(4, "big"), hashlib.sha256).digest()
        )
        counter += 1
    return b"".join(blocks)[:length]


def encrypt_secret(plaintext: str) -> str:
    """Encrypt plaintext using PBKDF2-SHA256 + CTR stream + Encrypt-then-MAC HMAC-SHA256."""
    raw = str(plaintext or "").strip()
    if not raw:
        raise ValueError("Secret value cannot be empty.")
    salt = secrets.token_bytes(16)
    nonce = secrets.token_bytes(16)
    enc_key, mac_key = _derive_keys(salt)
    data = raw.encode("utf-8")
    stream = _keystream(enc_key, nonce, len(data))
    cipher = bytes(a ^ b for a, b in zip(data, stream))
    tag = hmac.new(mac_key, salt + nonce + cipher, hashlib.sha256).digest()
    parts = [
        _VERSION,
        base64.urlsafe_b64encode(salt).decode("ascii"),
        base64.urlsafe_b64encode(nonce).decode("ascii"),
        base64.urlsafe_b64encode(cipher).decode("ascii"),
        base64.urlsafe_b64encode(tag).decode("ascii"),
    ]
    return "$".join(parts)


def decrypt_secret(token: str) -> str:
    """Verify HMAC-SHA256 tag in constant time and decrypt ciphertext."""
    parts = str(token or "").split("$")
    if len(parts) != 5 or parts[0] != _VERSION:
        raise ValueError("Unsupported encrypted secret format.")
    try:
        salt = base64.urlsafe_b64decode(parts[1].encode("ascii"))
        nonce = base64.urlsafe_b64decode(parts[2].encode("ascii"))
        cipher = base64.urlsafe_b64decode(parts[3].encode("ascii"))
        tag = base64.urlsafe_b64decode(parts[4].encode("ascii"))
    except (ValueError, TypeError) as exc:
        raise ValueError("Corrupted encrypted secret payload.") from exc
    enc_key, mac_key = _derive_keys(salt)
    expected_tag = hmac.new(mac_key, salt + nonce + cipher, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, expected_tag):
        raise ValueError("Secret authentication failed (invalid master key or tampered ciphertext).")
    stream = _keystream(enc_key, nonce, len(cipher))
    plain = bytes(a ^ b for a, b in zip(cipher, stream))
    return plain.decode("utf-8")


def _mask_hint(secret: str) -> str:
    clean = secret.strip()
    if len(clean) <= 8:
        return "****"
    return f"{clean[:4]}...{clean[-4:]}"


def normalize_provider(provider: str) -> str:
    mapping = {item.lower(): item for item in SUPPORTED_PROVIDERS}
    normalized = mapping.get(str(provider or "").strip().lower())
    if not normalized:
        raise ValueError(f"Unsupported provider. Choose one of: {', '.join(SUPPORTED_PROVIDERS)}")
    return normalized


def set_provider_secret(provider: str, plaintext_key: str, *, updated_by: str = "") -> dict[str, Any]:
    canon = normalize_provider(provider)
    ciphertext = encrypt_secret(plaintext_key)
    hint = _mask_hint(plaintext_key)
    now = db.utc_now()
    db.initialize()
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO provider_secrets(provider, ciphertext, key_hint, updated_at, updated_by) "
            "VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(provider) DO UPDATE SET "
            "ciphertext=excluded.ciphertext, key_hint=excluded.key_hint, "
            "updated_at=excluded.updated_at, updated_by=excluded.updated_by",
            (canon, ciphertext, hint, now, updated_by),
        )
    return {"provider": canon, "configured": True, "key_hint": hint, "updated_at": now, "updated_by": updated_by}


def get_provider_secret(provider: str) -> str:
    """Return decrypted provider secret if stored in vault, else empty string."""
    try:
        canon = normalize_provider(provider)
    except ValueError:
        return ""
    db.initialize()
    row = db.one("SELECT ciphertext FROM provider_secrets WHERE provider=?", (canon,))
    if not row:
        return ""
    try:
        return decrypt_secret(row["ciphertext"])
    except ValueError:
        return ""


def delete_provider_secret(provider: str) -> bool:
    canon = normalize_provider(provider)
    db.initialize()
    with db.transaction() as conn:
        result = conn.execute("DELETE FROM provider_secrets WHERE provider=?", (canon,))
        return result.rowcount > 0


def list_provider_secrets() -> list[dict[str, Any]]:
    """Return masked provider vault status without ever exposing plaintext or ciphertext."""
    db.initialize()
    stored = {
        row["provider"]: row
        for row in db.rows(
            "SELECT provider, key_hint, updated_at, updated_by FROM provider_secrets ORDER BY provider"
        )
    }
    env_fallbacks = {
        "OpenAI": bool(os.getenv("OPENAI_API_KEY", "").strip()),
        "Anthropic": bool(os.getenv("ANTHROPIC_API_KEY", "").strip()),
        "Gemini": bool(os.getenv("GEMINI_API_KEY", os.getenv("GOOGLE_API_KEY", "")).strip()),
        "Groq": bool(os.getenv("GROQ_API_KEY", "").strip()),
    }
    result: list[dict[str, Any]] = []
    for provider in SUPPORTED_PROVIDERS:
        row = stored.get(provider)
        result.append({
            "provider": provider,
            "vault_configured": row is not None,
            "env_fallback_configured": env_fallbacks[provider],
            "key_hint": row["key_hint"] if row else ("env-configured" if env_fallbacks[provider] else ""),
            "updated_at": row["updated_at"] if row else None,
            "updated_by": row["updated_by"] if row else "",
        })
    return result
