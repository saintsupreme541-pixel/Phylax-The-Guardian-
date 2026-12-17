"""Live Groq integrations with graceful fallbacks."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

load_dotenv(Path(__file__).with_name(".env"))

try:
    from groq import Groq
except ImportError:
    Groq = None

PRIMARY_MODEL = "openai/gpt-oss-120b"
FALLBACK_MODEL = "openai/gpt-oss-20b"
INPUT_RATE = 0.33 / 1_000_000
OUTPUT_RATE = 0.71 / 1_000_000


def _client() -> Any | None:
    if Groq is None:
        return None
    key = os.getenv("GROQ_API_KEY", "").strip()
    if not key:
        return None
    try:
        return Groq(api_key=key)
    except Exception:
        return None


def _chat(messages: list[dict[str, str]], json_mode: bool = False) -> dict:
    client = _client()
    if client is None:
        return {"ok": False, "error": "GROQ_API_KEY is missing or the Groq SDK is unavailable.", "fallback": True}
    kwargs: dict[str, Any] = {"messages": messages, "temperature": 0.2}
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}
    for model in (PRIMARY_MODEL, FALLBACK_MODEL):
        try:
            response = client.chat.completions.create(model=model, **kwargs)
            content = response.choices[0].message.content or ""
            usage = getattr(response, "usage", None)
            prompt_tokens = int(getattr(usage, "prompt_tokens", 0) or 0)
            completion_tokens = int(getattr(usage, "completion_tokens", 0) or 0)
            return {
                "ok": True,
                "content": content,
                "model": model,
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
            }
        except Exception as exc:
            last_error = exc
    return {"ok": False, "error": f"Groq request failed: {last_error}", "fallback": True}


def get_groq_status() -> dict:
    if not os.getenv("GROQ_API_KEY", "").strip():
        return {"connected": False, "label": "Groq key missing",
                "detail": "Set GROQ_API_KEY in .env to enable live Groq calls."}
    if Groq is None:
        return {"connected": False, "label": "Groq SDK unavailable",
                "detail": "Install the groq package for live calls."}
    return {"connected": True, "label": "Groq connected", "detail": PRIMARY_MODEL}


def diagnose_without_memory(record: dict) -> dict:
    prompt = (
        "Diagnose this alert using ONLY the current alert and error log. "
        "Return concise JSON with root_cause, recommended_fix, suggested_policy "
        "(BLOCK or DOWNGRADE), and confidence.\n"
        f"Alert: {record.get('reason', '')}\n"
        f"Incident type: {record.get('incident_type', '')}\n"
        f"Error log: {record.get('error_log', 'No error log provided.')}"
    )
    result = _chat([{"role": "user", "content": prompt}], json_mode=True)
    if not result["ok"]:
        return {"root_cause": "Live Groq unavailable", "recommended_fix": result["error"],
                "suggested_policy": "DOWNGRADE", "confidence": 0.0, "source": "Local fallback"}
    try:
        parsed = json.loads(result["content"])
        return {**parsed, "source": "Groq live", "model": result["model"]}
    except (json.JSONDecodeError, TypeError):
        return {"root_cause": "Groq returned malformed JSON", "recommended_fix": result["content"][:500],
                "suggested_policy": "DOWNGRADE", "confidence": 0.0, "source": "Groq fallback",
                "model": result["model"]}


def diagnose_with_memory(record: dict, recalled_memories: list | dict | str, reflection: str) -> dict:
    prompt = (
        "Diagnose this alert using the current alert, error log, and verified Hindsight memories. "
        "Do not invent facts. Return JSON root_cause, recommended_fix, suggested_policy "
        "(BLOCK or DOWNGRADE), and confidence.\n"
        f"Alert: {record.get('reason', '')}\n"
        f"Incident type: {record.get('incident_type', '')}\n"
        f"Error log: {record.get('error_log', 'No error log provided.')}\n"
        f"Hindsight memories: {json.dumps(recalled_memories, default=str)}\n"
        f"Hindsight reflection: {reflection}"
    )
    result = _chat([{"role": "user", "content": prompt}], json_mode=True)
    if not result["ok"]:
        return {"root_cause": "Live Groq unavailable", "recommended_fix": result["error"],
                "suggested_policy": "DOWNGRADE", "confidence": 0.0, "source": "Local fallback"}
    try:
        parsed = json.loads(result["content"])
        return {**parsed, "source": "Groq + Hindsight", "model": result["model"]}
    except (json.JSONDecodeError, TypeError):
        return {"root_cause": "Groq returned malformed JSON", "recommended_fix": result["content"][:500],
                "suggested_policy": "DOWNGRADE", "confidence": 0.0,
                "source": "Groq + Hindsight fallback", "model": result["model"]}


def run_live_groq_prompt(prompt: str, project: str, agent_id: str) -> dict:
    import gatekeeper

    result = _chat([{"role": "user", "content": prompt}])
    if not result["ok"]:
        return {"ok": False, "error": result["error"], "cost_usd": 0.0,
                "prompt_tokens": 0, "completion_tokens": 0}
    prompt_tokens = result["prompt_tokens"]
    completion_tokens = result["completion_tokens"]
    cost = prompt_tokens * INPUT_RATE + completion_tokens * OUTPUT_RATE
    request = {
        "project": project,
        "agent_id": agent_id,
        "trace_id": f"groq-test-{os.urandom(4).hex()}",
        "model": result["model"],
        "input_tokens": prompt_tokens,
        "output_tokens": completion_tokens,
        "cost_usd": cost,
        "prompt": prompt,
    }
    gatekeeper_result = gatekeeper.check_request(request)
    return {
        "ok": True,
        "content": result["content"],
        "model": result["model"],
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "cost_usd": cost,
        "gatekeeper": gatekeeper_result,
    }
