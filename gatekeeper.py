"""Deterministic request enforcement, persisted in SQLite."""

from __future__ import annotations

import hashlib
import json
import re
import statistics
import time
from datetime import datetime, timedelta, timezone
from typing import Any

import database as db
import pricing

SOFT_LIMIT_PERCENT = 0.80
INCIDENT_TYPES = {
    "runaway_loop", "budget_exceeded", "agent_policy_block", "deployment_cost_spike",
    "kill_switch_triggered",
}


def _normalize_payload(request: dict[str, Any]) -> str:
    prompt = {
        key: request[key]
        for key in ("prompt", "messages", "tools", "input")
        if request.get(key) is not None
    }

    def normalize(value: Any) -> Any:
        if isinstance(value, str):
            return re.sub(r"\s+", " ", value).strip().lower()
        if isinstance(value, dict):
            return {key: normalize(value[key]) for key in sorted(value)}
        if isinstance(value, list):
            return [normalize(item) for item in value]
        return value

    return json.dumps(normalize(prompt), sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _prompt_hash(request: dict[str, Any]) -> str:
    return hashlib.sha256(_normalize_payload(request).encode("utf-8")).hexdigest()


def _prompt_preview(request: dict[str, Any]) -> str:
    messages = request.get("messages")
    if isinstance(messages, list) and messages:
        user_msgs = [str(m.get("content", "")) for m in messages if isinstance(m, dict) and m.get("role") == "user"]
        text = user_msgs[-1] if user_msgs else str(messages[-1].get("content", "") if isinstance(messages[-1], dict) else "")
    else:
        text = str(request.get("prompt") or request.get("input") or "")
    return re.sub(r"\s+", " ", text).strip().lower()[:600]


def _shingle_set(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    if len(words) < 4:
        return set()
    tokens = set(words)
    tokens.update(f"{words[i]}_{words[i + 1]}" for i in range(len(words) - 1))
    return tokens


def _semantic_similarity(text_a: str, text_b: str) -> float:
    words_a = set(re.findall(r"[a-z0-9]{3,}", text_a.lower()))
    words_b = set(re.findall(r"[a-z0-9]{3,}", text_b.lower()))
    if len(words_a) < 4 or len(words_b) < 4:
        return 0.0
    unigram = len(words_a & words_b) / max(1, len(words_a | words_b))
    shingles_a = _shingle_set(text_a)
    shingles_b = _shingle_set(text_b)
    bigram = (len(shingles_a & shingles_b) / max(1, len(shingles_a | shingles_b))) if (shingles_a and shingles_b) else unigram
    return 0.7 * unigram + 0.3 * bigram


def _extract_tool_signature(request: dict[str, Any]) -> str:
    """Return a canonical signature of the latest tool calls in messages (if any) to catch recursive tool loops."""
    messages = request.get("messages")
    if not isinstance(messages, list):
        return ""
    calls: list[dict[str, Any]] = []
    for msg in reversed(messages):
        if not isinstance(msg, dict):
            continue
        if isinstance(msg.get("tool_calls"), list) and msg["tool_calls"]:
            for tc in msg["tool_calls"]:
                if isinstance(tc, dict):
                    fn = tc.get("function") or {}
                    calls.append({
                        "name": str(fn.get("name", tc.get("name", ""))).strip().lower(),
                        "args": str(fn.get("arguments", tc.get("arguments", ""))).strip(),
                    })
            break
        if isinstance(msg.get("function_call"), dict):
            fn = msg["function_call"]
            calls.append({
                "name": str(fn.get("name", "")).strip().lower(),
                "args": str(fn.get("arguments", "")).strip(),
            })
            break
    if not calls:
        return ""
    return hashlib.sha256(
        json.dumps(calls, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _estimate_baseline(project: str, model: str, conn: Any) -> float:
    result = conn.execute(
        "SELECT AVG(original_cost_usd) FROM requests "
        "WHERE project=? AND status='ALLOWED' AND original_cost_usd > 0",
        (project,),
    ).fetchone()[0]
    if result:
        return float(result)
    return pricing.calculate_cost(model, 1200, 300) or 0.001


def check_request(request: dict[str, Any]) -> dict[str, Any]:
    """Evaluate and persist one request; this path never calls a model or memory service."""
    project = str(request.get("project", "Support-Bot"))
    agent_id = str(request.get("agent_id", "unknown-agent"))
    trace_id = str(request.get("trace_id", "no-trace"))
    deploy_version = str(request.get("deploy_version", request.get("deploy_sha", "unknown")))
    deploy_sha = str(request.get("deploy_sha", ""))
    original_model = str(request.get("model", "gpt-6.3-astra"))
    provider = pricing.provider_for(original_model, request.get("provider"))
    input_tokens = max(0, int(request.get("input_tokens", request.get("tokens", 0))))
    cached_tokens = max(0, int(request.get("cached_tokens", 0)))
    output_tokens = max(0, int(request.get("output_tokens", request.get("estimated_output_tokens", 0))))
    if input_tokens == 0 and request.get("messages") is not None:
        input_tokens = max(1, len(_normalize_payload(request)) // 4)
    if request.get("cost_usd") is not None:
        original_cost = float(request["cost_usd"])
    else:
        original_cost = float(
            pricing.calculate_cost(original_model, input_tokens, output_tokens, cached_tokens=cached_tokens)
        )
    digest = _prompt_hash(request)
    preview = _prompt_preview(request)
    tool_signature = _extract_tool_signature(request)
    raw_outcome = str(request.get("task_outcome", "unknown")).strip().lower()
    task_outcome = raw_outcome if raw_outcome in {"success", "failure", "unknown"} else "unknown"
    status, reason, incident_type = "ALLOWED", "Normal usage", None
    final_model, final_cost = original_model, original_cost
    saved_usd, alert = 0.0, False
    request_id = str(request.get("request_id") or request.get("id") or "")
    now = db.utc_now()

    # Reserve the decision atomically so concurrent proxy calls cannot both pass a budget.
    with db.transaction() as conn:
        budget_row = conn.execute(
            "SELECT limit_usd FROM budgets WHERE project=?", (project,)
        ).fetchone()
        budget = float(budget_row["limit_usd"]) if budget_row else 5.0
        setting_row = conn.execute(
            "SELECT value FROM settings WHERE key='max_steps'"
        ).fetchone()
        policy_row = conn.execute(
            "SELECT mode FROM agent_policies WHERE agent_id=?", (agent_id,)
        ).fetchone()
        policy = policy_row["mode"] if policy_row else None
        spent = float(conn.execute(
            "SELECT COALESCE(SUM(final_cost_usd), 0) FROM requests WHERE project=?",
            (project,),
        ).fetchone()[0])
        steps = int(conn.execute(
            "SELECT COUNT(*) FROM requests WHERE trace_id=?", (trace_id,)
        ).fetchone()[0])
        repeats = int(conn.execute(
            "SELECT COUNT(*) FROM requests WHERE trace_id=? AND prompt_hash=?",
            (trace_id, digest),
        ).fetchone()[0])
        tool_repeats = (
            int(conn.execute(
                "SELECT COUNT(*) FROM requests WHERE trace_id=? AND tool_signature=?",
                (trace_id, tool_signature),
            ).fetchone()[0])
            if tool_signature
            else 0
        )
        prior_previews = [
            str(row[0] or "")
            for row in conn.execute(
                "SELECT prompt_preview FROM requests WHERE trace_id=? AND prompt_preview != '' "
                "ORDER BY created_at DESC LIMIT 6",
                (trace_id,),
            ).fetchall()
        ]
        semantic_repeats = (
            sum(1 for prior in prior_previews if _semantic_similarity(preview, prior) >= 0.58)
            if len(re.findall(r"[a-z0-9]+", preview)) >= 5
            else 0
        )
        ratios = [float(row[0]) for row in conn.execute(
            "SELECT CAST(input_tokens AS REAL) / MAX(output_tokens, 1) "
            "FROM requests WHERE trace_id=? ORDER BY created_at DESC LIMIT 3",
            (trace_id,),
        ).fetchall()]
        max_steps = int(setting_row["value"]) if setting_row else 4

        if policy == "BLOCK":
            status, reason, incident_type = (
                "BLOCKED", f"Agent '{agent_id}' is locked by Guardian Policy", "agent_policy_block"
            )
        elif steps >= max_steps or repeats >= 2 or tool_repeats >= 2 or semantic_repeats >= 2:
            loop_detail = (
                "repeated identical tool-call cycle"
                if tool_repeats >= 2
                else "semantic repetition loop detected"
                if semantic_repeats >= 2
                else "exceeded safe repetition limits"
            )
            status, reason, incident_type = (
                "BLOCKED", f"Runaway Agent Loop Detected (trace {trace_id} {loop_detail})",
                "runaway_loop",
            )
        elif spent >= budget:
            status, reason, incident_type = (
                "BLOCKED", f"Budget Limit Reached (${spent:.2f} / ${budget:.2f})", "budget_exceeded"
            )
        elif input_tokens > 0 and output_tokens > 0 and len(ratios) >= 2:
            previous_median = statistics.median(ratios)
            new_ratio = input_tokens / max(output_tokens, 1)
            if new_ratio > 100 and previous_median > 0 and new_ratio > previous_median * 5:
                status, reason, incident_type = (
                    "BLOCKED", "Abnormal context-bloat ratio across consecutive trace turns", "runaway_loop"
                )
        if status == "ALLOWED":
            deployment = conn.execute(
                "SELECT id FROM deployments WHERE project=? AND deploy_sha=?",
                (project, deploy_sha),
            ).fetchone() if deploy_sha else None
            baseline = _estimate_baseline(project, original_model, conn)
            if deployment and original_cost >= baseline * 3 and original_cost > baseline:
                status = "FLAGGED"
                reason = (
                    f"Cost Spike After New Deploy ({deploy_sha}: ${original_cost:.4f} "
                    f"vs normal ${baseline:.4f})"
                )
                incident_type = "deployment_cost_spike"
            elif budget > 0 and (
                spent >= budget * SOFT_LIMIT_PERCENT
                or spent + original_cost > budget * SOFT_LIMIT_PERCENT
                or policy == "DOWNGRADE"
            ):
                status, reason = "DOWNGRADED", "Auto-Downgraded to reduce budget burn"
                final_model = pricing.downgrade_model(
                    original_model, input_tokens, output_tokens, max(0.0, budget - spent),
                    cached_tokens=cached_tokens,
                )
                final_cost = pricing.calculate_cost(
                    final_model, input_tokens, output_tokens, cached_tokens=cached_tokens
                )
                if spent + final_cost > budget:
                    status, reason, incident_type = (
                        "BLOCKED", f"Budget Limit Reached (${spent:.2f} / ${budget:.2f})",
                        "budget_exceeded",
                    )
                    final_model, final_cost = original_model, 0.0
                else:
                    saved_usd = max(0.0, original_cost - final_cost)

        if status == "BLOCKED":
            final_cost = 0.0
            saved_usd = original_cost
            alert = True
        elif status == "FLAGGED":
            alert = True
        record = {
            "created_at": now,
            "time": datetime.now().strftime("%H:%M:%S"),
            "provider": provider,
            "project": project,
            "org_id": str(request.get("org_id", "default-org") or "default-org"),
            "user": request.get("user", request.get("user_id", "unknown")),
            "agent_id": agent_id,
            "trace_id": trace_id,
            "deploy_version": deploy_version,
            "deploy_sha": deploy_sha,
            "commit_sha": str(request.get("commit_sha", deploy_sha)),
            "commit_msg": str(request.get("commit_msg", "")),
            "error_log": str(request.get("error_log", "")),
            "service_name": str(request.get("service_name", project)),
            "original_model": original_model,
            "final_model": final_model,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "tokens": input_tokens + output_tokens,
            "original_cost_usd": round(original_cost, 8),
            "final_cost_usd": round(final_cost, 8),
            "saved_usd": round(saved_usd, 8),
            "status": status,
            "reason": reason,
            "incident_type": incident_type,
            "alert": alert,
            "prompt_hash": digest,
            "tokens_saved": int(request.get("tokens_saved", 0)),
            "phylax_actions": str(request.get("phylax_actions", "")),
            "guardrail_rule": str(request.get("guardrail_rule", "")),
            "cached_tokens": cached_tokens,
            "task_outcome": task_outcome,
            "tool_signature": tool_signature,
            "prompt_preview": preview,
        }
        request_id = db.record_request(record, conn)
        if alert:
            record["incident_id"] = db.create_incident(record, conn)

    return {
        "status": status,
        "reason": reason,
        "incident_type": incident_type,
        "final_model": final_model,
        "final_cost_usd": round(final_cost, 8),
        "saved_usd": round(saved_usd, 8),
        "alert": alert,
        "record": record,
    }


def record_upstream_outcome(record: dict[str, Any], status_code: int) -> bool:
    """Track rapid upstream errors; repeated 429/5xx errors become a runaway incident."""
    if status_code < 429 and status_code < 500:
        db.update_request(record["request_id"], {"response_status": status_code})
        return False
    now = datetime.now(timezone.utc)
    cutoff = (now - timedelta(seconds=30)).isoformat(timespec="milliseconds")
    db.update_request(record["request_id"], {"response_status": status_code})
    errors = db.rows(
        "SELECT id FROM requests WHERE agent_id=? AND response_status IN (429,500,501,502,503,504) "
        "AND created_at >= ? ORDER BY created_at DESC LIMIT 5",
        (record["agent_id"], cutoff),
    )
    if len(errors) < 3 or record.get("incident_type") == "runaway_loop":
        return False
    db.update_request(record["request_id"], {
        "alert": True,
        "incident_type": "runaway_loop",
        "reason": "Upstream retry storm: repeated 429/5xx responses in 30 seconds",
        "status": "FLAGGED",
    })
    alert_record = dict(record, incident_type="runaway_loop", alert=True,
                        reason="Upstream retry storm: repeated 429/5xx responses in 30 seconds")
    incident_id = db.create_incident(alert_record)
    record.update(alert=True, incident_type="runaway_loop", incident_id=incident_id)
    return True


def get_project_spend(project: str) -> float:
    row = db.one("SELECT COALESCE(SUM(final_cost_usd), 0) AS spend FROM requests WHERE project=?", (project,))
    return round(float(row["spend"] if row else 0), 8)


def get_project_baseline_cost(project: str) -> float:
    row = db.one(
        "SELECT AVG(original_cost_usd) AS avg_cost FROM requests "
        "WHERE project=? AND status='ALLOWED' AND original_cost_usd > 0", (project,)
    )
    return float(row["avg_cost"] or 0.08) if row else 0.08


def get_forecast(project: str) -> dict[str, Any]:
    budget = float(db.get_budgets().get(project, 5.0))
    spend_row = db.one("SELECT COALESCE(SUM(final_cost_usd), 0) AS spend FROM requests WHERE project=?", (project,))
    spent = float(spend_row["spend"] if spend_row else 0)
    remaining = max(0.0, budget - spent)
    now = datetime.now(timezone.utc)
    cutoff = (now - timedelta(hours=1)).isoformat(timespec="milliseconds")
    recent = db.rows(
        "SELECT created_at, final_cost_usd FROM requests "
        "WHERE project=? AND final_cost_usd>0 AND created_at>=? ORDER BY created_at",
        (project, cutoff),
    )
    window_spend = sum(float(row["final_cost_usd"]) for row in recent)
    if not recent:
        hourly_burn = 0.0
    else:
        first = datetime.fromisoformat(recent[0]["created_at"])
        observed_hours = max((now - first).total_seconds() / 3600, 1 / 12)
        hourly_burn = window_spend / min(1.0, observed_hours)
    projected_daily = round(hourly_burn * 24, 2)
    short_cutoff = (now - timedelta(minutes=15)).isoformat(timespec="milliseconds")
    short_spend = sum(
        float(row["final_cost_usd"])
        for row in recent
        if row["created_at"] >= short_cutoff
    )
    short_burn = round(short_spend * 4.0, 6)
    if hourly_burn > 0 and short_burn > hourly_burn * 1.25:
        velocity_trend = "accelerating"
    elif hourly_burn > 0 and short_burn < hourly_burn * 0.75:
        velocity_trend = "cooling"
    else:
        velocity_trend = "steady"

    percent_used = round(spent / budget * 100, 1) if budget > 0 else 100.0
    hours_numeric: float | None = None
    projected_exhaustion_at: str | None = None
    if remaining <= 0:
        hours_left: str | float = "0 hrs (EXHAUSTED)"
        hours_numeric = 0.0
    elif hourly_burn > 0:
        hours_numeric = round(remaining / hourly_burn, 2)
        hours_left = f"{round(hours_numeric, 1)} hrs"
        projected_exhaustion_at = (now + timedelta(hours=hours_numeric)).isoformat(timespec="seconds")
    else:
        hours_left = "Safe (No recent spend)"

    if remaining <= 0:
        risk_level = "EXHAUSTED"
    elif percent_used >= 85.0 or (hours_numeric is not None and hours_numeric <= 2.0):
        risk_level = "CRITICAL"
    elif percent_used >= 65.0 or (hours_numeric is not None and hours_numeric <= 6.0):
        risk_level = "WATCH"
    else:
        risk_level = "SAFE"

    return {
        "project": project, "spent_usd": round(spent, 4), "budget_usd": budget,
        "percent_used": percent_used,
        "projected_daily_usd": projected_daily,
        "hours_until_exhausted": hours_left,
        "window_hours": 1,
        "window_spend_usd": round(window_spend, 6),
        "short_window_burn_usd_per_hr": short_burn,
        "velocity_trend": velocity_trend,
        "risk_level": risk_level,
        "projected_exhaustion_at": projected_exhaustion_at,
    }


def get_metrics() -> dict[str, Any]:
    row = db.one(
        "SELECT COALESCE(SUM(final_cost_usd),0) AS total_spent, "
        "COALESCE(SUM(saved_usd),0) AS total_saved, "
        "COALESCE(SUM(tokens_saved),0) AS total_tokens_saved, "
        "COUNT(*) AS total_requests, "
        "SUM(CASE WHEN status IN ('BLOCKED', 'KILLED') THEN 1 ELSE 0 END) AS blocked_count, "
        "SUM(CASE WHEN status='KILLED' THEN 1 ELSE 0 END) AS killed_count, "
        "SUM(CASE WHEN status='DOWNGRADED' THEN 1 ELSE 0 END) AS downgraded_count "
        "FROM requests"
    ) or {}
    return {
        "total_spent_usd": round(float(row.get("total_spent") or 0), 4),
        "total_saved_usd": round(float(row.get("total_saved") or 0), 4),
        "total_tokens_saved": int(row.get("total_tokens_saved") or 0),
        "blocked_count": int(row.get("blocked_count") or 0),
        "killed_count": int(row.get("killed_count") or 0),
        "downgraded_count": int(row.get("downgraded_count") or 0),
        "total_requests": int(row.get("total_requests") or 0),
    }


def get_history() -> list[dict[str, Any]]:
    return db.rows("SELECT * FROM requests ORDER BY created_at DESC")


def get_active_policies() -> dict[str, str]:
    return db.get_policies()


def set_budget(project: str, new_limit_usd: float) -> None:
    if new_limit_usd <= 0:
        raise ValueError("Budget must be greater than zero")
    db.set_budget(project, new_limit_usd)


def set_max_loop_steps(steps: int) -> None:
    if not 1 <= int(steps) <= 100:
        raise ValueError("max_steps must be between 1 and 100")
    db.set_setting("max_steps", str(int(steps)))


def apply_policy(agent_id: str, mode: str) -> None:
    normalized = mode.upper()
    if normalized not in {"BLOCK", "DOWNGRADE", "NORMAL"}:
        raise ValueError("Policy must be BLOCK, DOWNGRADE, or NORMAL")
    db.set_policy(agent_id, normalized)


def record_outcome(request_id: str, outcome: str) -> dict[str, Any]:
    """Attach an explicit task outcome ('success' or 'failure') to a logged request."""
    normalized = str(outcome or "").strip().lower()
    if normalized not in {"success", "failure"}:
        raise ValueError("outcome must be 'success' or 'failure'")
    existing = db.one("SELECT id, agent_id, project, final_cost_usd FROM requests WHERE id=?", (request_id,))
    if not existing:
        raise LookupError("Request not found")
    db.update_request(request_id, {"task_outcome": normalized})
    return {
        "request_id": request_id,
        "agent_id": existing["agent_id"],
        "project": existing["project"],
        "task_outcome": normalized,
    }


def get_outcome_analytics(org_id: str | None = None) -> list[dict[str, Any]]:
    """Compute per-agent Outcome-Based Cost Intelligence (Cost per Successful Task)."""
    where = "WHERE org_id=?" if org_id else ""
    params: tuple[Any, ...] = (org_id,) if org_id else ()
    rows = db.rows(
        f"SELECT agent_id, "
        "COALESCE(SUM(final_cost_usd), 0) AS total_spend_usd, "
        "COUNT(*) AS total_requests, "
        "SUM(CASE WHEN task_outcome IN ('success', 'failure') THEN 1 ELSE 0 END) AS tasks_attempted, "
        "SUM(CASE WHEN task_outcome='success' THEN 1 ELSE 0 END) AS successful_tasks, "
        "SUM(CASE WHEN task_outcome='failure' THEN 1 ELSE 0 END) AS failed_tasks "
        f"FROM requests {where} GROUP BY agent_id ORDER BY total_spend_usd DESC",
        params,
    )
    results: list[dict[str, Any]] = []
    for row in rows:
        spend = float(row["total_spend_usd"] or 0.0)
        attempted = int(row["tasks_attempted"] or 0)
        succeeded = int(row["successful_tasks"] or 0)
        failed = int(row["failed_tasks"] or 0)
        success_rate = round((succeeded / attempted * 100.0), 1) if attempted > 0 else 0.0
        cost_per_success = round(spend / succeeded, 6) if succeeded > 0 else None
        results.append({
            "agent_id": row["agent_id"],
            "total_spend_usd": round(spend, 6),
            "total_requests": int(row["total_requests"] or 0),
            "tasks_attempted": attempted,
            "successful_tasks": succeeded,
            "failed_tasks": failed,
            "success_rate_pct": success_rate,
            "cost_per_successful_task_usd": cost_per_success,
        })
    return results


def get_advanced_analytics(org_id: str | None = None) -> dict[str, Any]:
    """Return cost and outcome breakdowns by agent, workflow (trace), user, and organization."""
    where = "WHERE org_id=?" if org_id else ""
    params: tuple[Any, ...] = (org_id,) if org_id else ()
    by_workflow = db.rows(
        f"SELECT trace_id AS workflow_id, service_name, org_id, COUNT(*) AS steps, "
        "ROUND(COALESCE(SUM(final_cost_usd), 0), 6) AS total_spend_usd, "
        "ROUND(COALESCE(SUM(saved_usd), 0), 6) AS total_saved_usd, "
        "SUM(CASE WHEN task_outcome='success' THEN 1 ELSE 0 END) AS successful_tasks "
        f"FROM requests {where} GROUP BY trace_id, service_name, org_id "
        "ORDER BY total_spend_usd DESC LIMIT 100",
        params,
    )
    by_user = db.rows(
        f"SELECT user, org_id, COUNT(*) AS requests, "
        "ROUND(COALESCE(SUM(final_cost_usd), 0), 6) AS total_spend_usd, "
        "ROUND(COALESCE(SUM(saved_usd), 0), 6) AS total_saved_usd "
        f"FROM requests {where} GROUP BY user, org_id ORDER BY total_spend_usd DESC LIMIT 100",
        params,
    )
    by_org = db.rows(
        "SELECT org_id, COUNT(*) AS requests, "
        "ROUND(COALESCE(SUM(final_cost_usd), 0), 6) AS total_spend_usd, "
        "ROUND(COALESCE(SUM(saved_usd), 0), 6) AS total_saved_usd "
        "FROM requests GROUP BY org_id ORDER BY total_spend_usd DESC"
    )
    return {
        "by_agent": get_outcome_analytics(org_id=org_id),
        "by_workflow": by_workflow,
        "by_user": by_user,
        "by_org": by_org,
    }


def reset() -> None:
    db.reset()

