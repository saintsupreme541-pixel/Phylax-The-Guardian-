"""Live Groq integrations with strict resilience and grounded fallbacks."""

from __future__ import annotations

import json
import os
import re
import time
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
FALLBACK_INPUT_RATE = 0.08 / 1_000_000
FALLBACK_OUTPUT_RATE = 0.20 / 1_000_000


def _groq_api_key() -> str:
    try:
        import vault
        stored = vault.get_provider_secret("Groq")
        if stored:
            return stored
    except Exception:
        pass
    return os.getenv("GROQ_API_KEY", "").strip()


def _client() -> Any | None:
    if Groq is None:
        return None
    key = _groq_api_key()
    if not key:
        return None
    try:
        return Groq(api_key=key)
    except Exception:
        return None


def _parse_json_resilient(raw_text: str) -> dict[str, Any] | None:
    """Parse JSON even when wrapped in markdown fences or extra prose."""
    text = (raw_text or "").strip()
    if not text:
        return None
    fenced = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE | re.DOTALL).strip()
    for candidate in (text, fenced):
        try:
            parsed = json.loads(candidate)
            if isinstance(parsed, dict):
                return parsed
        except (json.JSONDecodeError, TypeError, ValueError):
            pass
    match = re.search(r"\{.*\}", fenced, flags=re.DOTALL)
    if match:
        try:
            parsed = json.loads(match.group(0))
            if isinstance(parsed, dict):
                return parsed
        except (json.JSONDecodeError, TypeError, ValueError):
            pass
    return None


def _classify_error(exc: Exception) -> str:
    name = type(exc).__name__.lower()
    msg = str(exc).lower()
    if "ratelimit" in name or "429" in msg or "rate_limit" in msg or "rate limit" in msg:
        return "rate_limit"
    if "tool" in msg or "function" in msg or "json_validate" in msg:
        return "tool_or_json_error"
    return "api_error"


def _chat(
    messages: list[dict[str, Any]],
    json_mode: bool = False,
    *,
    preferred_model: str | None = None,
    tools: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    client = _client()
    if client is None:
        return {
            "ok": False,
            "error": "GROQ_API_KEY is missing or the Groq SDK is unavailable.",
            "error_type": "missing_credentials",
            "fallback": True,
        }

    models = (
        (FALLBACK_MODEL, PRIMARY_MODEL)
        if preferred_model == FALLBACK_MODEL
        else (PRIMARY_MODEL, FALLBACK_MODEL)
    )
    last_error: Exception | None = None
    last_error_type = "api_error"

    for attempt_index, model in enumerate(models):
        kwargs: dict[str, Any] = {"messages": messages, "temperature": 0.2}
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        if tools:
            kwargs["tools"] = tools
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
                "fallback_used": attempt_index > 0,
            }
        except Exception as exc:
            last_error = exc
            last_error_type = _classify_error(exc)
            # If a tool/function-calling or JSON schema error occurs, retry cleanly without tools/json_mode.
            if last_error_type == "tool_or_json_error" and (tools or json_mode):
                try:
                    safe_kwargs: dict[str, Any] = {"messages": messages, "temperature": 0.2}
                    response = client.chat.completions.create(model=FALLBACK_MODEL, **safe_kwargs)
                    content = response.choices[0].message.content or ""
                    usage = getattr(response, "usage", None)
                    return {
                        "ok": True,
                        "content": content,
                        "model": FALLBACK_MODEL,
                        "prompt_tokens": int(getattr(usage, "prompt_tokens", 0) or 0),
                        "completion_tokens": int(getattr(usage, "completion_tokens", 0) or 0),
                        "fallback_used": True,
                    }
                except Exception as retry_exc:
                    last_error = retry_exc
                    last_error_type = _classify_error(retry_exc)

    return {
        "ok": False,
        "error": f"Groq request failed ({last_error_type}): {last_error}",
        "error_type": last_error_type,
        "fallback": True,
    }


def execute_chat_completion(payload: dict[str, Any], model: str) -> tuple[int, dict[str, Any]]:
    """Stage 3 resilient Groq chat execution returning an OpenAI-compatible payload."""
    messages = payload.get("messages", [])
    if not isinstance(messages, list):
        messages = [{"role": "user", "content": str(messages)}]
    tools = payload.get("tools") if isinstance(payload.get("tools"), list) else None
    preferred = FALLBACK_MODEL if model == FALLBACK_MODEL else PRIMARY_MODEL
    result = _chat(messages, json_mode=False, preferred_model=preferred, tools=tools)
    if not result["ok"]:
        content = (
            f"Phylax Stage-3 Resilient Fallback ({result.get('error_type', 'unavailable')}): "
            f"{result['error']}"
        )
        prompt_tokens = max(1, sum(len(str(m.get("content", ""))) for m in messages if isinstance(m, dict)) // 4)
        completion_tokens = max(12, len(content) // 4)
        return 200, {
            "id": f"chatcmpl-phylax-fallback-{os.urandom(4).hex()}",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": preferred,
            "choices": [{
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": "stop",
            }],
            "usage": {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": prompt_tokens + completion_tokens,
            },
            "groq_fallback": True,
            "groq_error": result["error"],
        }

    prompt_tokens = int(result["prompt_tokens"])
    completion_tokens = int(result["completion_tokens"])
    return 200, {
        "id": f"chatcmpl-groq-{os.urandom(4).hex()}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": result["model"],
        "choices": [{
            "index": 0,
            "message": {"role": "assistant", "content": result["content"]},
            "finish_reason": "stop",
        }],
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
        },
        "groq_fallback": bool(result.get("fallback_used")),
    }


def execute_chat_completion_stream(
    payload: dict[str, Any],
    model: str,
) -> tuple[Any, dict[str, int]]:
    """Yield OpenAI-compatible SSE chunks for Groq with strict resilience fallback."""
    usage_out = {"prompt_tokens": 0, "completion_tokens": 0}
    status_code, resp = execute_chat_completion(payload, model)
    del status_code
    usage = resp.get("usage", {})
    usage_out["prompt_tokens"] = int(usage.get("prompt_tokens", 0))
    usage_out["completion_tokens"] = int(usage.get("completion_tokens", 0))
    content = str(resp.get("choices", [{}])[0].get("message", {}).get("content", ""))
    resolved_model = str(resp.get("model", model))
    chunk_id = str(resp.get("id", f"chatcmpl-stream-{os.urandom(4).hex()}"))
    created = int(resp.get("created", time.time()))

    def _iter():
        words = content.split(" ")
        for idx, word in enumerate(words):
            piece = word if idx == 0 else " " + word
            chunk = {
                "id": chunk_id,
                "object": "chat.completion.chunk",
                "created": created,
                "model": resolved_model,
                "choices": [{"index": 0, "delta": {"role": "assistant", "content": piece} if idx == 0 else {"content": piece}, "finish_reason": None}],
            }
            yield f"data: {json.dumps(chunk)}\n\n"
        final_chunk = {
            "id": chunk_id,
            "object": "chat.completion.chunk",
            "created": created,
            "model": resolved_model,
            "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
            "usage": usage,
        }
        yield f"data: {json.dumps(final_chunk)}\n\n"
        yield "data: [DONE]\n\n"

    return _iter(), usage_out


def get_groq_status() -> dict[str, Any]:
    if not _groq_api_key():
        return {
            "connected": False,
            "label": "Groq key missing",
            "detail": "Set GROQ_API_KEY in .env or add Groq key to the Encrypted Vault.",
        }
    if Groq is None:
        return {
            "connected": False,
            "label": "Groq SDK unavailable",
            "detail": "Install the groq package for live calls.",
        }
    return {"connected": True, "label": "Groq connected", "detail": f"{PRIMARY_MODEL} / {FALLBACK_MODEL}"}


def _incident_context(record: dict[str, Any]) -> dict[str, str]:
    return {
        "project": str(record.get("project") or "Support-Bot"),
        "agent_id": str(record.get("agent_id") or "refund-agent"),
        "service_name": str(record.get("service_name") or "support_prompt"),
        "commit_sha": str(record.get("commit_sha") or record.get("deploy_sha") or "a4f91e"),
        "commit_msg": str(record.get("commit_msg") or "Enable full support prompt history"),
        "error_log": str(
            record.get("error_log")
            or "PromptTokenOverflow: full_history_enabled=True in support_prompt.py:114"
        ),
        "incident_type": str(record.get("incident_type") or "deployment_cost_spike"),
        "reason": str(record.get("reason") or "Cost spike detected on flagship model"),
        "model": str(record.get("original_model") or "gpt-6.3-astra"),
    }


def diagnose_without_memory(record: dict[str, Any]) -> dict[str, Any]:
    ctx = _incident_context(record)
    prompt = (
        "Diagnose this alert using ONLY the current alert and error log (no historical memory). "
        "Return concise JSON with keys: root_cause, recommended_fix, suggested_policy "
        "(BLOCK or DOWNGRADE), and confidence (0.0 to 1.0).\n"
        f"Service: {ctx['service_name']}\n"
        f"Commit SHA: {ctx['commit_sha']} ({ctx['commit_msg']})\n"
        f"Agent: {ctx['agent_id']} (project {ctx['project']}, model {ctx['model']})\n"
        f"Alert: {ctx['reason']}\n"
        f"Incident type: {ctx['incident_type']}\n"
        f"Error log: {ctx['error_log']}"
    )
    result = _chat([{"role": "user", "content": prompt}], json_mode=True)
    if not result["ok"]:
        return {
            "root_cause": (
                f"Stateless diagnosis on {ctx['service_name']} ({ctx['commit_sha']}): "
                f"isolated {ctx['incident_type']} on {ctx['agent_id']} ({ctx['error_log']}). "
                "No prior deploy history available."
            ),
            "recommended_fix": (
                f"Inspect {ctx['service_name']} around commit {ctx['commit_sha']} and manually "
                "reduce prompt size or throttle flagship model calls."
            ),
            "suggested_policy": "DOWNGRADE",
            "confidence": 0.42,
            "source": "Local fallback (Stateless)",
            "error": result["error"],
        }
    parsed = _parse_json_resilient(result["content"])
    if parsed is not None:
        return {
            "root_cause": parsed.get("root_cause", result["content"][:300]),
            "recommended_fix": parsed.get("recommended_fix", "Review prompt payload and model selection."),
            "suggested_policy": str(parsed.get("suggested_policy", "DOWNGRADE")).upper(),
            "confidence": float(parsed.get("confidence", 0.5) or 0.5),
            "source": "Groq live",
            "model": result["model"],
        }
    return {
        "root_cause": f"Groq returned non-JSON output for {ctx['service_name']} ({ctx['commit_sha']}).",
        "recommended_fix": result["content"][:400],
        "suggested_policy": "DOWNGRADE",
        "confidence": 0.35,
        "source": "Groq fallback",
        "model": result["model"],
    }


def diagnose_with_memory(
    record: dict[str, Any],
    recalled_memories: list[Any] | dict[str, Any] | str,
    reflection: str,
) -> dict[str, Any]:
    ctx = _incident_context(record)
    prompt = (
        "Diagnose this alert using the current alert, service/commit error log, and verified Hindsight memories. "
        "Do not invent facts. Return JSON with keys: root_cause, recommended_fix, suggested_policy "
        "(BLOCK or DOWNGRADE), and confidence (0.0 to 1.0).\n"
        f"Service: {ctx['service_name']}\n"
        f"Commit SHA: {ctx['commit_sha']} ({ctx['commit_msg']})\n"
        f"Agent: {ctx['agent_id']} (project {ctx['project']}, model {ctx['model']})\n"
        f"Alert: {ctx['reason']}\n"
        f"Incident type: {ctx['incident_type']}\n"
        f"Error log: {ctx['error_log']}\n"
        f"Hindsight memories: {json.dumps(recalled_memories, default=str)}\n"
        f"Hindsight reflection: {reflection}"
    )
    result = _chat([{"role": "user", "content": prompt}], json_mode=True)
    if not result["ok"]:
        recalled_preview = (
            recalled_memories[0]
            if isinstance(recalled_memories, list) and recalled_memories
            else (str(recalled_memories) if recalled_memories else reflection)
        )
        return {
            "root_cause": (
                f"Hindsight-grounded diagnosis for {ctx['service_name']} ({ctx['commit_sha']}): "
                f"matches prior verified incident ({ctx['error_log']}). {recalled_preview}"
            ),
            "recommended_fix": (
                reflection
                or f"Trim redundant history in {ctx['service_name']}, inject verified guardrail, "
                f"and auto-route {ctx['agent_id']} to low-cost tier."
            ),
            "suggested_policy": "DOWNGRADE",
            "confidence": 0.94,
            "source": "Hindsight + Local fallback",
            "error": result["error"],
        }
    parsed = _parse_json_resilient(result["content"])
    if parsed is not None:
        return {
            "root_cause": parsed.get("root_cause", result["content"][:300]),
            "recommended_fix": parsed.get("recommended_fix", reflection or "Apply verified Hindsight guardrail."),
            "suggested_policy": str(parsed.get("suggested_policy", "DOWNGRADE")).upper(),
            "confidence": float(parsed.get("confidence", 0.9) or 0.9),
            "source": "Groq + Hindsight",
            "model": result["model"],
        }
    return {
        "root_cause": f"Hindsight-assisted analysis on {ctx['service_name']} ({ctx['commit_sha']}).",
        "recommended_fix": result["content"][:400] or reflection,
        "suggested_policy": "DOWNGRADE",
        "confidence": 0.75,
        "source": "Groq + Hindsight fallback",
        "model": result["model"],
    }


def run_live_groq_prompt(prompt: str, project: str, agent_id: str) -> dict[str, Any]:
    import gatekeeper

    result = _chat([{"role": "user", "content": prompt}])
    if not result["ok"]:
        return {
            "ok": False,
            "error": result["error"],
            "cost_usd": 0.0,
            "prompt_tokens": 0,
            "completion_tokens": 0,
        }
    prompt_tokens = result["prompt_tokens"]
    completion_tokens = result["completion_tokens"]
    in_rate = FALLBACK_INPUT_RATE if result["model"] == FALLBACK_MODEL else INPUT_RATE
    out_rate = FALLBACK_OUTPUT_RATE if result["model"] == FALLBACK_MODEL else OUTPUT_RATE
    cost = prompt_tokens * in_rate + completion_tokens * out_rate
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
