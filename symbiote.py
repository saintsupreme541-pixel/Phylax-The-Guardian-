"""Phylax AI Symbiote Control Layer: Kill Switches, Hindsight Steering, and Cost Routing."""

from __future__ import annotations

import copy
import os
import re
from threading import RLock
from typing import Any

import database as db
import pricing

FLAGSHIP_MODELS = {
    "gpt-6.3-astra",
    "gpt-4o",
    "claude-opus-5-5",
    "claude-sonnet-5-5",
    "claude-3-5-sonnet",
    "gemini-4-hydrogen",
    "gemini-2.5-pro",
    "openai/gpt-oss-120b",
    "llama-3.3-70b-versatile",
}
GROQ_MODELS = {"openai/gpt-oss-120b", "openai/gpt-oss-20b", "llama-3.3-70b-versatile"}
LOW_COST_MODEL = "gemini-3.5-flash-lite"
LOW_COST_GROQ_MODEL = "openai/gpt-oss-20b"
DEFAULT_SURGICAL_AGENTS = ("refund-agent", "support-bot", "marketing-ai")

_CACHE_LOCK = RLock()
_RULE_CACHE: dict[tuple[str, str, str], dict[str, Any]] = {}


def clear_cache() -> None:
    """Clear the in-memory Hindsight verified-rule cache."""
    with _CACHE_LOCK:
        _RULE_CACHE.clear()


def _db_key() -> str:
    return str(db.DB_PATH.resolve())


def toggle_kill_switch(
    scope_type: str,
    scope_value: str = "",
    active: bool = True,
    reason: str = "",
) -> dict[str, Any]:
    """Persist a global, agent, or model kill switch in SQLite."""
    return db.set_kill_switch(scope_type=scope_type, scope_value=scope_value, active=active, reason=reason)


def get_kill_switches() -> dict[str, Any]:
    """Return all configured kill switches and whether the global switch is active."""
    switches = db.get_kill_switches()
    for item in switches:
        item["active"] = bool(item["active"])
    global_active = any(
        item["scope_type"] == "global" and item["active"]
        for item in switches
    )
    return {"global_active": global_active, "switches": switches}


def check_kill_switch(agent_id: str, model: str) -> dict[str, Any] | None:
    """Stage 1 hot-path check (<10ms SQLite lookup) before any LLM invocation."""
    return db.get_active_kill_switch(agent_id=agent_id, model=model)


def _safe_cost(model: str, input_tokens: int, output_tokens: int) -> float:
    try:
        return float(pricing.calculate_cost(model, input_tokens, output_tokens))
    except ValueError:
        return round((max(0, input_tokens) * 2.5 + max(0, output_tokens) * 10.0) / 1_000_000, 8)


def record_killed_request(
    *,
    kill_switch: dict[str, Any],
    project: str,
    agent_id: str,
    trace_id: str,
    user_id: str,
    deploy_sha: str,
    deploy_version: str,
    model: str,
    input_tokens: int,
    output_tokens: int,
) -> tuple[int, dict[str, Any], dict[str, str], dict[str, Any]]:
    """Log and immediately halt a killed request with HTTP 503 before calling any LLM."""
    estimated_cost = _safe_cost(model, input_tokens, output_tokens)
    provider = pricing.provider_for(model)
    scope_type = kill_switch["scope_type"]
    scope_value = kill_switch["scope_value"]
    reason = kill_switch.get("reason") or f"Kill switch active ({scope_type}: {scope_value})"
    record = {
        "created_at": db.utc_now(),
        "provider": provider,
        "project": project,
        "user": user_id,
        "agent_id": agent_id,
        "trace_id": trace_id,
        "deploy_version": deploy_version,
        "deploy_sha": deploy_sha,
        "service_name": project,
        "original_model": model,
        "final_model": model,
        "input_tokens": int(input_tokens),
        "output_tokens": int(output_tokens),
        "tokens": int(input_tokens) + int(output_tokens),
        "original_cost_usd": round(estimated_cost, 8),
        "final_cost_usd": 0.0,
        "saved_usd": round(estimated_cost, 8),
        "status": "KILLED",
        "reason": reason,
        "incident_type": "kill_switch_triggered",
        "alert": True,
        "response_status": 503,
        "tokens_saved": 0,
        "phylax_actions": "KILLED",
        "guardrail_rule": "",
    }
    with db.transaction() as conn:
        db.record_request(record, conn)
        record["incident_id"] = db.create_incident(record, conn)

    phylax_meta = {
        "mode": "KILLED",
        "status": "KILLED",
        "actions": ["KILLED"],
        "incident_type": "kill_switch_triggered",
        "kill_switch": kill_switch,
        "requested_model": model,
        "routed_model": model,
        "tokens_before": int(input_tokens),
        "tokens_after": 0,
        "tokens_saved": 0,
        "original_cost_usd": round(estimated_cost, 8),
        "final_cost_usd": 0.0,
        "cost_saved_usd": round(estimated_cost, 8),
        "guardrail_injected": None,
        "memory_source": None,
    }
    body = {
        "error": {
            "message": f"Phylax Kill Switch triggered ({scope_type}={scope_value}): {reason}",
            "type": "kill_switch_triggered",
            "code": "kill_switch_triggered",
        },
        "phylax": phylax_meta,
        "guardian": {
            "status": "KILLED",
            "incident_type": "kill_switch_triggered",
            "record": record,
        },
    }
    headers = {
        "x-phylax-actions": "KILLED",
        "x-guardian-status": "KILLED",
        "x-guardian-model": model,
        "x-guardian-cost-usd": "0.00000000",
    }
    decision = {
        "status": "KILLED",
        "reason": reason,
        "incident_type": "kill_switch_triggered",
        "final_model": model,
        "final_cost_usd": 0.0,
        "saved_usd": round(estimated_cost, 8),
        "alert": True,
        "record": record,
    }
    return 503, body, headers, decision


def sync_verified_rule(
    *,
    project: str,
    agent_id: str,
    incident_type: str,
    rule_text: str,
    applied_policy: str = "DOWNGRADE",
    source: str = "Vectorize Hindsight",
) -> dict[str, Any]:
    """Persist and cache a verified Hindsight rule when an engineer verifies an incident."""
    clean_rule = " ".join(str(rule_text or "").split())[:280]
    if not clean_rule:
        clean_rule = f"Enforce concise history and low-cost routing for {agent_id}."
    policy = str(applied_policy or "DOWNGRADE").upper()
    rule = db.upsert_learned_rule(
        project=project or "Support-Bot",
        agent_id=agent_id or "unknown-agent",
        incident_type=incident_type or "deployment_cost_spike",
        rule_text=clean_rule,
        applied_policy=policy,
        trim_history=True,
        downgrade_model=(policy != "BLOCK"),
        source=source,
    )
    key = (_db_key(), str(project).strip().lower(), str(agent_id).strip().lower())
    with _CACHE_LOCK:
        _RULE_CACHE[key] = dict(rule)
    return rule


_HIGH_COMPLEXITY_TERMS = {
    "architect", "architecture", "refactor", "debug", "security", "vulnerability",
    "audit", "algorithm", "proof", "optimize", "migrate", "traceback", "concurrency",
    "distributed", "sql", "schema", "theorem", "cryptography",
}
_ROUTINE_TERMS = {
    "summarize", "summary", "classify", "category", "translate", "extract",
    "format", "greeting", "hello", "ping", "status", "lookup", "refund", "receipt",
}
_STOP_WORDS = {
    "the", "and", "for", "with", "that", "this", "from", "into", "your", "have",
    "will", "what", "when", "where", "which", "about", "there", "their", "then",
}


def classify_task_complexity(payload: dict[str, Any], input_tokens: int) -> dict[str, Any]:
    """Score incoming request complexity ('low', 'medium', 'high') for complexity-based routing."""
    messages = payload.get("messages", [])
    text = " ".join(
        str(m.get("content", "")) for m in messages if isinstance(m, dict)
    ).lower()
    if payload.get("input") is not None:
        text += " " + str(payload["input"]).lower()
    words = set(re.findall(r"[a-z0-9_]+", text))

    score = 0.15
    reasons: list[str] = []
    if payload.get("tools"):
        score += 0.35
        reasons.append("tool_use")
    if isinstance(payload.get("response_format"), dict):
        score += 0.15
        reasons.append("structured_output")
    if input_tokens > 4000:
        score += 0.25
        reasons.append("long_context")
    if isinstance(messages, list) and len(messages) > 4:
        score += 0.15
        reasons.append("multi_turn")
    high_hits = words & _HIGH_COMPLEXITY_TERMS
    if high_hits:
        score += 0.35
        reasons.append(f"reasoning_terms:{','.join(sorted(high_hits)[:3])}")
    if words & _ROUTINE_TERMS and not high_hits:
        score -= 0.15
        reasons.append("routine_intent")

    score = round(max(0.0, min(1.0, score)), 2)
    level = "high" if score >= 0.65 else "medium" if score >= 0.35 else "low"
    return {"complexity": level, "score": score, "reasons": reasons}


def _meaningful_tokens(text: str) -> set[str]:
    return {
        tok for tok in re.findall(r"[a-z0-9_]+", text.lower())
        if len(tok) >= 5 and tok not in _STOP_WORDS
    }


def get_verified_rule(
    project: str,
    agent_id: str,
    prompt_text: str = "",
) -> dict[str, Any] | None:
    """Fast local lookup for a verified Hindsight rule, with cross-agent pattern fallback."""
    db_rule = db.get_learned_rule(project, agent_id)
    key = (_db_key(), str(project).strip().lower(), str(agent_id).strip().lower())
    with _CACHE_LOCK:
        if db_rule is not None:
            _RULE_CACHE[key] = dict(db_rule)
            return dict(db_rule)
        _RULE_CACHE.pop(key, None)

    if prompt_text:
        prompt_tokens = _meaningful_tokens(prompt_text)
        if len(prompt_tokens) >= 2:
            best_rule: dict[str, Any] | None = None
            best_overlap = 0
            for candidate in db.get_learned_rules():
                rule_tokens = _meaningful_tokens(
                    f"{candidate.get('rule_text', '')} {candidate.get('incident_type', '')}"
                )
                overlap = len(prompt_tokens & rule_tokens)
                if overlap >= 2 and overlap > best_overlap:
                    best_overlap = overlap
                    best_rule = dict(candidate)
                    best_rule["cross_agent_match"] = True
            if best_rule is not None:
                return best_rule
    return None


def _message_chars(messages: list[dict[str, Any]]) -> int:
    return sum(len(str(msg.get("content", ""))) for msg in messages if isinstance(msg, dict))


def trim_context(
    messages: list[dict[str, Any]],
    input_tokens: int,
) -> tuple[list[dict[str, Any]], int, int]:
    """Strip redundant bloated history turns while keeping system prompt + latest user message."""
    if not isinstance(messages, list) or len(messages) <= 1:
        return copy.deepcopy(messages) if isinstance(messages, list) else [], input_tokens, 0

    system_msgs = [
        copy.deepcopy(m) for m in messages
        if isinstance(m, dict) and m.get("role") == "system"
    ]
    non_system = [
        copy.deepcopy(m) for m in messages
        if isinstance(m, dict) and m.get("role") != "system"
    ]
    if len(non_system) <= 1:
        return copy.deepcopy(messages), input_tokens, 0

    user_msgs = [m for m in non_system if m.get("role") == "user"]
    latest_turn = user_msgs[-1] if user_msgs else non_system[-1]
    trimmed_messages = system_msgs + [latest_turn]

    before_chars = max(1, _message_chars(messages))
    after_chars = max(1, _message_chars(trimmed_messages))
    if len(trimmed_messages) >= len(messages) or after_chars >= before_chars:
        return copy.deepcopy(messages), input_tokens, 0

    after_tokens = max(1, round(input_tokens * (after_chars / before_chars)))
    tokens_saved = max(1, input_tokens - after_tokens)
    return trimmed_messages, after_tokens, tokens_saved


def inject_guardrail(messages: list[dict[str, Any]], rule_text: str) -> tuple[list[dict[str, Any]], str]:
    """Prepend the Hindsight-verified constraint into the system message."""
    guardrail = f"[Phylax Hindsight Guardrail] {rule_text.strip()}"
    updated = copy.deepcopy(messages) if isinstance(messages, list) else []
    for msg in updated:
        if isinstance(msg, dict) and msg.get("role") == "system":
            existing = str(msg.get("content", ""))
            if guardrail not in existing:
                msg["content"] = f"{guardrail}\n\n{existing}".strip()
            return updated, guardrail
    updated.insert(0, {"role": "system", "content": guardrail})
    return updated, guardrail


def choose_low_cost_model(requested_model: str, *, live_groq: bool = False) -> str:
    """Select the minimum-cost model for routine or over-budget flagship calls."""
    if requested_model.startswith("ollama/") or requested_model.startswith("ollama:"):
        return requested_model
    if live_groq or requested_model in GROQ_MODELS:
        return LOW_COST_GROQ_MODEL
    if requested_model in FLAGSHIP_MODELS or requested_model in {
        "gpt-6-luna",
        "gpt-4o-mini",
        "claude-haiku-5-5",
        "claude-3-5-haiku",
        "gemini-2.5-flash",
    }:
        return LOW_COST_MODEL
    return requested_model


def prepare_steering(
    *,
    payload: dict[str, Any],
    project: str,
    agent_id: str,
    requested_model: str,
    input_tokens: int,
    output_tokens: int,
    live_groq: bool = False,
    auto_complexity_route: bool = False,
) -> dict[str, Any]:
    """Stage 2 Hindsight-Powered Model Control (cold vs. warm steering + complexity routing)."""
    messages = payload.get("messages", [])
    if not isinstance(messages, list):
        messages = []
    prompt_context = " ".join(
        [
            str(payload.get("error_log", "")),
            str(payload.get("service_name", "")),
            str(payload.get("commit_msg", "")),
            " ".join(str(m.get("content", "")) for m in messages if isinstance(m, dict)),
        ]
    )
    verified_rule = get_verified_rule(project, agent_id, prompt_text=prompt_context)
    complexity_info = classify_task_complexity(payload, input_tokens)
    complexity_routing_enabled = (
        auto_complexity_route
        or payload.get("auto_route") is True
        or os.getenv("AUTO_COMPLEXITY_ROUTING", "false").strip().lower() in {"1", "true", "yes", "on"}
    )

    if verified_rule is None:
        routed_model = requested_model
        actions: list[str] = []
        if complexity_routing_enabled and complexity_info["complexity"] == "low" and requested_model in FLAGSHIP_MODELS:
            candidate = choose_low_cost_model(requested_model, live_groq=live_groq)
            if candidate != requested_model:
                routed_model = candidate
                actions.extend(["ROUTED_COMPLEXITY", "ROUTED_LOW_COST"])
        return {
            "warm": False,
            "verified_rule": None,
            "messages": copy.deepcopy(messages),
            "routed_model": routed_model,
            "before_input_tokens": input_tokens,
            "after_input_tokens": input_tokens,
            "tokens_saved": 0,
            "guardrail_injected": None,
            "actions": actions,
            "output_tokens": output_tokens,
            "complexity": complexity_info,
        }

    actions = ["MEMORY_STEERED"]
    steered_messages, after_input_tokens, tokens_saved = trim_context(messages, input_tokens)
    if tokens_saved > 0:
        actions.append("TRIMMED")

    steered_messages, guardrail_text = inject_guardrail(steered_messages, verified_rule["rule_text"])

    routed_model = requested_model
    if verified_rule.get("downgrade_model", True):
        candidate = choose_low_cost_model(requested_model, live_groq=live_groq)
        if candidate != requested_model:
            routed_model = candidate
            actions.append("ROUTED_LOW_COST")

    return {
        "warm": True,
        "verified_rule": verified_rule,
        "messages": steered_messages,
        "routed_model": routed_model,
        "before_input_tokens": input_tokens,
        "after_input_tokens": after_input_tokens,
        "tokens_saved": tokens_saved,
        "guardrail_injected": guardrail_text,
        "actions": actions,
        "output_tokens": output_tokens,
        "complexity": complexity_info,
    }
