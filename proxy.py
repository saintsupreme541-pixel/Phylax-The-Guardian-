"""OpenAI-compatible enforcement proxy and Guardian management API."""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from threading import Lock
from typing import Any

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from dotenv import load_dotenv

load_dotenv(Path(__file__).with_name(".env"))

import database as db
import gatekeeper
import memory
import pricing

app = FastAPI(title="Intelligent AI Usage & Cost Guardian", version="1.0.0")
MOCK_UPSTREAM = os.getenv("MOCK_UPSTREAM", "true").strip().lower() in {"1", "true", "yes", "on"}
UPSTREAM_TIMEOUT = float(os.getenv("UPSTREAM_TIMEOUT_SECONDS", "30"))


class BudgetUpdate(BaseModel):
    limit_usd: float = Field(gt=0)


class MaxStepsUpdate(BaseModel):
    max_steps: int = Field(ge=1, le=100)


class PolicyUpdate(BaseModel):
    mode: str


class DeployWebhook(BaseModel):
    project: str
    deploy_sha: str
    commit_message: str = ""
    author: str = ""


class VerifyIncident(BaseModel):
    policy: str
    fix_note: str = ""
    require_cloud: bool = False


def _token_estimate(payload: dict[str, Any], trust_declared: bool = False) -> int:
    if trust_declared and payload.get("guardian_input_tokens") is not None:
        return max(1, int(payload["guardian_input_tokens"]))
    messages = payload.get("messages", [])
    text = " ".join(
        str(message.get("content", ""))
        for message in messages if isinstance(message, dict)
    )
    if payload.get("input") is not None:
        text += " " + str(payload["input"])
    return max(1, (len(text) + 3) // 4)


def _output_estimate(payload: dict[str, Any], trust_declared: bool = False) -> int:
    if trust_declared and payload.get("guardian_output_tokens") is not None:
        return max(0, int(payload["guardian_output_tokens"]))
    return max(0, int(payload.get(
        "max_completion_tokens", payload.get("max_output_tokens", payload.get("max_tokens", 512))
    )))


def _provider_error(message: str, error_type: str = "guardian_error") -> dict[str, Any]:
    return {"error": {"message": message, "type": error_type, "code": error_type}}


def _provider_key(provider: str) -> str:
    return {
        "OpenAI": os.getenv("OPENAI_API_KEY", ""),
        "Anthropic": os.getenv("ANTHROPIC_API_KEY", ""),
        "Gemini": os.getenv("GEMINI_API_KEY", os.getenv("GOOGLE_API_KEY", "")),
    }[provider]


def _forward_openai(payload: dict[str, Any], provider: str) -> tuple[int, dict[str, Any]]:
    model = payload["model"]
    api_key = _provider_key(provider)
    if not api_key:
        return 503, _provider_error(f"{provider} API key is required when MOCK_UPSTREAM=false.", "missing_api_key")
    outgoing = {
        key: value for key, value in payload.items()
        if key not in {
            "guardian_input_tokens", "guardian_output_tokens", "input_tokens",
            "output_tokens", "cost_usd", "project", "agent_id", "trace_id",
            "deploy_version", "deploy_sha", "provider", "user_id",
        }
    }
    if provider == "OpenAI":
        url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/") + "/chat/completions"
        headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    elif provider == "Anthropic":
        url = os.getenv("ANTHROPIC_BASE_URL", "https://api.anthropic.com").rstrip("/") + "/v1/messages"
        messages = outgoing.get("messages", [])
        system_parts = [str(m.get("content", "")) for m in messages if m.get("role") == "system"]
        anthro_messages = [
            {"role": m.get("role", "user"), "content": m.get("content", "")}
            for m in messages if m.get("role") != "system"
        ]
        outgoing = {
            "model": model,
            "messages": anthro_messages,
            "max_tokens": int(outgoing.get("max_tokens", outgoing.get("max_completion_tokens", 512))),
        }
        for key in ("temperature", "top_p"):
            if key in payload:
                outgoing[key] = payload[key]
        if payload.get("stop"):
            outgoing["stop_sequences"] = (
                payload["stop"] if isinstance(payload["stop"], list) else [payload["stop"]]
            )
        if system_parts:
            outgoing["system"] = "\n".join(system_parts)
        openai_tools = payload.get("tools", [])
        if openai_tools:
            outgoing["tools"] = [
                {
                    "name": item["function"]["name"],
                    "description": item["function"].get("description", ""),
                    "input_schema": item["function"].get("parameters", {"type": "object"}),
                }
                for item in openai_tools if item.get("type") == "function"
            ]
        tool_choice = payload.get("tool_choice")
        if isinstance(tool_choice, dict) and tool_choice.get("type") == "function":
            outgoing["tool_choice"] = {
                "type": "tool",
                "name": tool_choice.get("function", {}).get("name", ""),
            }
        elif tool_choice == "required":
            outgoing["tool_choice"] = {"type": "any"}
        elif tool_choice == "none":
            outgoing["tool_choice"] = {"type": "none"}
        headers = {
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        }
    else:
        url = (
            os.getenv("GEMINI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta")
            .rstrip("/") + f"/models/{urllib.parse.quote(model, safe='')}:generateContent?"
            + urllib.parse.urlencode({"key": api_key})
        )
        messages = outgoing.get("messages", [])
        system_parts = [str(m.get("content", "")) for m in messages if m.get("role") == "system"]
        contents = [
            {"role": "model" if m.get("role") == "assistant" else "user",
             "parts": [{"text": str(m.get("content", ""))}]}
            for m in messages if m.get("role") != "system"
        ]
        outgoing: dict[str, Any] = {"contents": contents}
        if system_parts:
            outgoing["systemInstruction"] = {"parts": [{"text": "\n".join(system_parts)}]}
        generation_config: dict[str, Any] = {
            "maxOutputTokens": int(payload.get("max_output_tokens", payload.get("max_tokens", 512)))
        }
        for source, target in (
            ("temperature", "temperature"), ("top_p", "topP"),
            ("top_k", "topK"), ("stop", "stopSequences"),
        ):
            if source in payload:
                generation_config[target] = payload[source]
        outgoing["generationConfig"] = generation_config
        openai_tools = payload.get("tools", [])
        if openai_tools:
            outgoing["tools"] = [{
                "functionDeclarations": [
                    {
                        "name": item["function"]["name"],
                        "description": item["function"].get("description", ""),
                        "parameters": item["function"].get("parameters", {"type": "object"}),
                    }
                    for item in openai_tools if item.get("type") == "function"
                ]
            }]
        headers = {"Content-Type": "application/json"}
    request = urllib.request.Request(
        url, data=json.dumps(outgoing).encode("utf-8"), headers=headers, method="POST"
    )
    try:
        with urllib.request.urlopen(request, timeout=UPSTREAM_TIMEOUT) as response:
            status = response.status
            data = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            data = _provider_error(raw or str(exc), "upstream_error")
        return exc.code, data
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return 502, _provider_error(f"Provider request failed: {exc}", "upstream_unavailable")
    if status >= 400:
        return status, data
    if provider == "Anthropic":
        blocks = data.get("content", [])
        content = "".join(item.get("text", "") for item in blocks if item.get("type") == "text")
        usage = data.get("usage", {})
        tool_calls = [
            {
                "id": item.get("id", "tool-call"),
                "type": "function",
                "function": {
                    "name": item.get("name", ""),
                    "arguments": json.dumps(item.get("input", {}), separators=(",", ":")),
                },
            }
            for item in blocks if item.get("type") == "tool_use"
        ]
        data = {
            "id": data.get("id", "anthropic-response"),
            "object": "chat.completion",
            "created": int(time.time()),
            "model": model,
            "choices": [{"index": 0, "message": {"role": "assistant", "content": content},
                         "finish_reason": data.get("stop_reason", "stop")}],
            "usage": {"prompt_tokens": usage.get("input_tokens", 0),
                      "completion_tokens": usage.get("output_tokens", 0),
                      "total_tokens": usage.get("input_tokens", 0) + usage.get("output_tokens", 0)},
        }
        if tool_calls:
            data["choices"][0]["message"]["tool_calls"] = tool_calls
            data["choices"][0]["finish_reason"] = "tool_calls"
    elif provider == "Gemini":
        candidates = data.get("candidates", [])
        text = ""
        tool_calls = []
        if candidates:
            for index, item in enumerate(candidates[0].get("content", {}).get("parts", [])):
                if "text" in item:
                    text += item["text"]
                if "functionCall" in item:
                    function = item["functionCall"]
                    tool_calls.append({
                        "id": f"call_{index}",
                        "type": "function",
                        "function": {
                            "name": function.get("name", ""),
                            "arguments": json.dumps(function.get("args", {}), separators=(",", ":")),
                        },
                    })
        usage = data.get("usageMetadata", {})
        prompt_tokens = int(usage.get("promptTokenCount", 0))
        completion_tokens = int(usage.get("candidatesTokenCount", 0))
        data = {
            "id": "gemini-response",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": model,
            "choices": [{"index": 0, "message": {"role": "assistant", "content": text},
                         "finish_reason": "stop"}],
            "usage": {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens,
                      "total_tokens": prompt_tokens + completion_tokens},
        }
        if tool_calls:
            data["choices"][0]["message"]["tool_calls"] = tool_calls
            data["choices"][0]["finish_reason"] = "tool_calls"
    return status, data


def _mock_response(payload: dict[str, Any], input_tokens: int, output_tokens: int) -> dict[str, Any]:
    content = "Mock response: request passed Guardian enforcement."
    return {
        "id": "chatcmpl-mock",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": payload["model"],
        "choices": [{"index": 0, "message": {"role": "assistant", "content": content},
                     "finish_reason": "stop"}],
        "usage": {
            "prompt_tokens": input_tokens,
            "completion_tokens": output_tokens,
            "total_tokens": input_tokens + output_tokens,
        },
        "guardian": {"mock": True},
    }


def _dispatch_investigation(background_tasks: BackgroundTasks, result: dict[str, Any]) -> None:
    if result.get("alert"):
        record = result["record"]
        background_tasks.add_task(memory.investigate_incident, record, record.get("incident_id"))


@app.get("/")
def root() -> dict[str, str]:
    return {
        "service": "Intelligent AI Usage & Cost Guardian",
        "status": "ok",
        "health": "/health",
    }


@app.get("/health")
def health() -> dict[str, Any]:
    return {"status": "ok", "mock_upstream": MOCK_UPSTREAM, "memory": memory.get_connection_status()}


@app.post("/v1/chat/completions")
def chat_completions(
    payload: dict[str, Any],
    background_tasks: BackgroundTasks,
    project_header: str | None = Header(None, alias="x-guardian-project"),
    agent_header: str | None = Header(None, alias="x-guardian-agent-id"),
    trace_header: str | None = Header(None, alias="x-guardian-trace-id"),
    user_header: str | None = Header(None, alias="x-guardian-user-id"),
    deploy_header: str | None = Header(None, alias="x-guardian-deploy-sha"),
):
    if payload.get("stream") is True:
        return JSONResponse(
            status_code=501,
            content=_provider_error(
                "Streaming chat completions are not supported by this MVP; send stream=false.",
                "unsupported_feature",
            ),
        )
    model = str(payload.get("model", "gpt-6.3-astra"))
    provider = pricing.provider_for(model)
    input_tokens = _token_estimate(payload, trust_declared=MOCK_UPSTREAM)
    output_tokens = _output_estimate(payload, trust_declared=MOCK_UPSTREAM)
    decision = gatekeeper.check_request({
        "project": project_header or payload.get("project", "Support-Bot"),
        "agent_id": agent_header or payload.get("agent_id", "unknown-agent"),
        "trace_id": trace_header or payload.get("trace_id") or str(uuid.uuid4()),
        "user": user_header or payload.get("user_id", "unknown"),
        "deploy_sha": deploy_header or payload.get("deploy_sha", ""),
        "deploy_version": deploy_header or payload.get("deploy_version", "unknown"),
        "provider": provider,
        "model": model,
        "messages": payload.get("messages", []),
        "tools": payload.get("tools", []),
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
    })
    record = decision["record"]
    _dispatch_investigation(background_tasks, decision)
    if decision["status"] == "BLOCKED":
        return JSONResponse(
            status_code=429,
            content={
                **_provider_error(decision["reason"], "guardian_blocked"),
                "guardian": {
                    "status": decision["status"], "incident_type": decision["incident_type"],
                    "record": record,
                },
            },
            headers={"x-guardian-status": decision["status"]},
        )

    routed_payload = dict(payload)
    routed_payload["model"] = decision["final_model"]
    start = time.perf_counter()
    if MOCK_UPSTREAM:
        upstream_status = 200
        response_data = _mock_response(routed_payload, input_tokens, output_tokens)
    else:
        upstream_status, response_data = _forward_openai(
            routed_payload, pricing.provider_for(decision["final_model"])
        )
    latency_ms = (time.perf_counter() - start) * 1000
    usage = response_data.get("usage", {}) if isinstance(response_data, dict) else {}
    reported_input = usage.get("prompt_tokens", usage.get("input_tokens"))
    reported_output = usage.get("completion_tokens", usage.get("output_tokens"))
    actual_input = input_tokens if reported_input is None else int(reported_input)
    actual_output = output_tokens if reported_output is None else int(reported_output)
    original_cost = pricing.calculate_cost(model, actual_input, actual_output)
    final_cost = pricing.calculate_cost(decision["final_model"], actual_input, actual_output)
    saved = max(0.0, original_cost - final_cost)
    record.update({
        "input_tokens": actual_input,
        "output_tokens": actual_output,
        "tokens": actual_input + actual_output,
        "original_cost_usd": original_cost,
        "final_cost_usd": final_cost,
        "saved_usd": saved,
        "latency_ms": latency_ms,
        "response_status": upstream_status,
    })
    db.update_request(record["request_id"], {
        "input_tokens": actual_input,
        "output_tokens": actual_output,
        "tokens": actual_input + actual_output,
        "original_cost_usd": original_cost,
        "final_cost_usd": final_cost,
        "saved_usd": saved,
        "latency_ms": latency_ms,
        "response_status": upstream_status,
    })
    if upstream_status >= 400 and gatekeeper.record_upstream_outcome(record, upstream_status):
        background_tasks.add_task(memory.investigate_incident, record, record.get("incident_id"))
    if upstream_status >= 400:
        return JSONResponse(
            status_code=upstream_status,
            content={
                **response_data,
                "guardian": {"status": decision["status"], "incident_type": record.get("incident_type")},
            },
            headers={"x-guardian-status": decision["status"]},
        )
    if not MOCK_UPSTREAM:
        gatekeeper.record_upstream_outcome(record, upstream_status)
    return JSONResponse(
        content=response_data,
        headers={
            "x-guardian-status": decision["status"],
            "x-guardian-model": decision["final_model"],
            "x-guardian-cost-usd": f"{final_cost:.8f}",
        },
    )


@app.post("/webhooks/deploy")
def deploy_webhook(event: DeployWebhook) -> dict[str, Any]:
    deployment = db.insert_deployment(
        event.project, event.deploy_sha, event.commit_message, event.author
    )
    return {"accepted": True, "deployment": deployment}


@app.get("/api/metrics")
def metrics() -> dict[str, Any]:
    result = gatekeeper.get_metrics()
    result["budgets"] = db.get_budgets()
    return result


@app.get("/api/history")
def history(limit: int = 500) -> list[dict[str, Any]]:
    if not 1 <= limit <= 5000:
        raise HTTPException(status_code=422, detail="limit must be between 1 and 5000")
    return db.rows("SELECT * FROM requests ORDER BY created_at DESC LIMIT ?", (limit,))


@app.get("/api/forecasts")
def forecasts() -> dict[str, Any]:
    return {project: gatekeeper.get_forecast(project) for project in db.get_budgets()}


@app.get("/api/incidents")
def incidents() -> list[dict[str, Any]]:
    return db.rows(
        "SELECT i.*, r.original_model, r.original_cost_usd, r.final_cost_usd, r.saved_usd "
        "FROM incidents i JOIN requests r ON r.id=i.request_id ORDER BY i.created_at DESC"
    )


@app.get("/api/deployments")
def deployments(limit: int = 100) -> list[dict[str, Any]]:
    return db.rows(
        "SELECT d.*, COALESCE(SUM(r.final_cost_usd), 0) AS spend_after_deploy, "
        "COUNT(r.id) AS request_count FROM deployments d LEFT JOIN requests r "
        "ON r.project=d.project AND r.deploy_sha=d.deploy_sha "
        "GROUP BY d.id ORDER BY d.created_at DESC LIMIT ?",
        (max(1, min(limit, 500)),),
    )


@app.get("/api/memory")
def memory_log() -> list[dict[str, Any]]:
    return memory.get_memory_log()


@app.get("/api/policies")
def policies() -> dict[str, Any]:
    return {"policies": db.get_policies(), "budgets": db.get_budgets(),
            "max_steps": int(db.get_setting("max_steps", "4"))}


@app.put("/api/budgets/{project}")
def update_budget(project: str, update: BudgetUpdate) -> dict[str, Any]:
    gatekeeper.set_budget(project, update.limit_usd)
    return {"project": project, "limit_usd": update.limit_usd}


@app.put("/api/settings/max-steps")
def update_max_steps(update: MaxStepsUpdate) -> dict[str, int]:
    gatekeeper.set_max_loop_steps(update.max_steps)
    return {"max_steps": update.max_steps}


@app.put("/api/policies/{agent_id}")
def update_policy(agent_id: str, update: PolicyUpdate) -> dict[str, str]:
    try:
        gatekeeper.apply_policy(agent_id, update.mode)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"agent_id": agent_id, "mode": update.mode.upper()}


_incident_lock = Lock()
_pending_actions: set[str] = set()


def _open_incident(incident_id: str):
    """Reject overlapping verify/dismiss requests while a Cloud write is in flight."""
    with _incident_lock:
        if incident_id in _pending_actions:
            raise HTTPException(status_code=409, detail="Incident update already in progress")
        _pending_actions.add(incident_id)
    try:
        incident = db.one(
            "SELECT i.*, r.original_model, r.original_cost_usd, r.final_cost_usd, r.saved_usd "
            "FROM incidents i JOIN requests r ON r.id=i.request_id WHERE i.id=?",
            (incident_id,),
        )
        if not incident:
            raise HTTPException(status_code=404, detail="Incident not found")
        if incident["status"] != "OPEN":
            raise HTTPException(status_code=409, detail=f"Incident is already {incident['status']}")
        yield incident
    finally:
        with _incident_lock:
            _pending_actions.remove(incident_id)


@app.post("/api/incidents/{incident_id}/verify")
def verify_incident(
    incident_id: str, update: VerifyIncident, incident: dict = Depends(_open_incident)
) -> dict[str, Any]:
    try:
        saved = memory.save_verified_fix(
            incident,
            fix_note=update.fix_note,
            policy_applied=update.policy,
            incident_id=incident_id,
            require_cloud=update.require_cloud,
        )
    except memory.CloudRetentionError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ValueError as exc:
        if str(exc) == "Incident is no longer open":
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"incident_id": incident_id, "status": "VERIFIED", **saved}


@app.post("/api/incidents/{incident_id}/dismiss", dependencies=[Depends(_open_incident)])
def dismiss_incident(incident_id: str) -> dict[str, Any]:
    db.update_incident(incident_id, {"status": "DISMISSED"})
    return {"incident_id": incident_id, "status": "DISMISSED"}


@app.post("/api/reset")
def reset_demo() -> dict[str, str]:
    db.reset()
    memory.reset_local_memories()
    return {"status": "reset"}
