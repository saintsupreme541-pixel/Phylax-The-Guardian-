"""OpenAI-compatible enforcement proxy and Guardian management API."""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from functools import lru_cache
from pathlib import Path
from threading import Lock
from typing import Any

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field

from dotenv import load_dotenv

load_dotenv(Path(__file__).with_name(".env"))

import auth
import database as db
import gatekeeper
import groq_client
import memory
import pricing
import simulator

app = FastAPI(title="Intelligent AI Usage & Cost Guardian", version="1.0.0")
_cors_origins = [
    origin.strip()
    for origin in os.getenv("CORS_ALLOW_ORIGINS", "*").split(",")
    if origin.strip()
] or ["*"]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)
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


class GuardrailsUpdate(BaseModel):
    budgets: dict[str, float] = Field(default_factory=dict)
    max_steps: int = Field(ge=1, le=100)


class GroqTestRequest(BaseModel):
    prompt: str = Field(min_length=1)
    project: str = "Support-Bot"
    agent_id: str = "groq-test-agent"


class LearningFollowupRequest(BaseModel):
    incident_id: str
    verification: dict[str, Any]


class RegisterRequest(BaseModel):
    full_name: str
    email: str
    password: str
    confirm_password: str | None = None


class LoginRequest(BaseModel):
    email: str
    password: str


def _extract_bearer_token(authorization: str | None) -> str | None:
    if not authorization:
        return None
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        return None
    return token.strip()


def _require_auth(
    authorization: str | None = Header(None, alias="Authorization"),
) -> dict[str, Any]:
    token = _extract_bearer_token(authorization)
    user = auth.get_user_by_token(token)
    if not user:
        raise HTTPException(
            status_code=401,
            detail="Authentication required. Sign in to continue.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def _require_roles(allowed_roles: set[str]):
    def _dependency(
        authorization: str | None = Header(None, alias="Authorization"),
    ) -> dict[str, Any] | None:
        if not auth.require_api_auth():
            return None
        user = _require_auth(authorization)
        if user["role"] not in allowed_roles:
            raise HTTPException(
                status_code=403,
                detail=f"Role '{user['role']}' does not have permission for this action.",
            )
        return user

    return _dependency


_require_viewer = _require_roles({"viewer", "engineer", "admin"})
_require_engineer = _require_roles({"engineer", "admin"})
_require_admin = _require_roles({"admin"})


@app.get("/api/auth/config")
def auth_config() -> dict[str, bool]:
    auth.ensure_seeded_admin()
    return {
        "require_api_auth": auth.require_api_auth(),
        "allow_demo_login": auth.allow_demo_login(),
    }


@app.post("/api/auth/register")
def register_account(body: RegisterRequest) -> dict[str, Any]:
    try:
        return auth.register_user(
            full_name=body.full_name,
            email=body.email,
            password=body.password,
            confirm_password=body.confirm_password,
        )
    except auth.DuplicateEmailError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except auth.ValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/auth/login")
def login_account(body: LoginRequest) -> dict[str, Any]:
    try:
        return auth.authenticate_user(email=body.email, password=body.password)
    except auth.AccountLockedError as exc:
        raise HTTPException(
            status_code=429,
            detail=str(exc),
            headers={"Retry-After": str(exc.retry_after_seconds)},
        ) from exc
    except auth.InvalidCredentialsError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except auth.ValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/auth/demo")
def login_demo() -> dict[str, Any]:
    if not auth.allow_demo_login():
        raise HTTPException(status_code=403, detail="Demo workspace login is disabled.")
    return auth.login_demo_workspace()


@app.post("/api/auth/logout")
def logout_account(
    authorization: str | None = Header(None, alias="Authorization"),
) -> dict[str, str]:
    token = _extract_bearer_token(authorization)
    if not token or not auth.revoke_token(token):
        raise HTTPException(status_code=401, detail="Active session token required.")
    return {"status": "logged_out"}


@app.get("/api/auth/me")
def current_user(user: dict[str, Any] = Depends(_require_auth)) -> dict[str, Any]:
    return {"user": user}


@lru_cache(maxsize=1)
def _load_dashboard_html() -> str:
    return Path(__file__).with_name("dashboard.html").read_text(encoding="utf-8")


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


@app.get("/", response_class=HTMLResponse)
def root() -> HTMLResponse:
    """Serve the interactive Guardian web dashboard."""
    return HTMLResponse(_load_dashboard_html())


@app.get("/health")
def health() -> dict[str, Any]:
    return {"status": "ok", "mock_upstream": MOCK_UPSTREAM, "memory": memory.get_connection_status()}


def _evaluate_and_record_chat(
    payload: dict[str, Any],
    *,
    project: str,
    agent_id: str,
    trace_id: str,
    user_id: str,
    deploy_sha: str,
    deploy_version: str,
    background_tasks: BackgroundTasks | None = None,
) -> tuple[int, dict[str, Any], dict[str, str], dict[str, Any]]:
    if payload.get("stream") is True:
        return (
            501,
            _provider_error(
                "Streaming chat completions are not supported by this MVP; send stream=false.",
                "unsupported_feature",
            ),
            {},
            {},
        )
    model = str(payload.get("model", "gpt-6.3-astra"))
    provider = pricing.provider_for(model)
    input_tokens = _token_estimate(payload, trust_declared=MOCK_UPSTREAM)
    output_tokens = _output_estimate(payload, trust_declared=MOCK_UPSTREAM)
    decision = gatekeeper.check_request({
        "project": project,
        "agent_id": agent_id,
        "trace_id": trace_id,
        "user": user_id,
        "deploy_sha": deploy_sha,
        "deploy_version": deploy_version,
        "provider": provider,
        "model": model,
        "messages": payload.get("messages", []),
        "tools": payload.get("tools", []),
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
    })
    record = decision["record"]
    if background_tasks is not None:
        _dispatch_investigation(background_tasks, decision)
    if decision["status"] == "BLOCKED":
        return (
            429,
            {
                **_provider_error(decision["reason"], "guardian_blocked"),
                "guardian": {
                    "status": decision["status"], "incident_type": decision["incident_type"],
                    "record": record,
                },
            },
            {"x-guardian-status": decision["status"]},
            decision,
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
        decision["alert"] = True
        if background_tasks is not None:
            background_tasks.add_task(memory.investigate_incident, record, record.get("incident_id"))
    if upstream_status >= 400:
        return (
            upstream_status,
            {
                **response_data,
                "guardian": {"status": decision["status"], "incident_type": record.get("incident_type")},
            },
            {"x-guardian-status": decision["status"]},
            decision,
        )
    if not MOCK_UPSTREAM:
        gatekeeper.record_upstream_outcome(record, upstream_status)
    return (
        200,
        response_data,
        {
            "x-guardian-status": decision["status"],
            "x-guardian-model": decision["final_model"],
            "x-guardian-cost-usd": f"{final_cost:.8f}",
        },
        decision,
    )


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
    status_code, content, headers, _ = _evaluate_and_record_chat(
        payload,
        project=str(project_header or payload.get("project", "Support-Bot")),
        agent_id=str(agent_header or payload.get("agent_id", "unknown-agent")),
        trace_id=str(trace_header or payload.get("trace_id") or uuid.uuid4()),
        user_id=str(user_header or payload.get("user_id", "unknown")),
        deploy_sha=str(deploy_header or payload.get("deploy_sha", "")),
        deploy_version=str(deploy_header or payload.get("deploy_version", "unknown")),
        background_tasks=background_tasks,
    )
    return JSONResponse(status_code=status_code, content=content, headers=headers)


@app.post("/webhooks/deploy")
def deploy_webhook(event: DeployWebhook) -> dict[str, Any]:
    deployment = db.insert_deployment(
        event.project, event.deploy_sha, event.commit_message, event.author
    )
    return {"accepted": True, "deployment": deployment}


@app.get("/api/metrics", dependencies=[Depends(_require_viewer)])
def metrics() -> dict[str, Any]:
    result = gatekeeper.get_metrics()
    result["budgets"] = db.get_budgets()
    return result


@app.get("/api/history", dependencies=[Depends(_require_viewer)])
def history(limit: int = 500) -> list[dict[str, Any]]:
    if not 1 <= limit <= 5000:
        raise HTTPException(status_code=422, detail="limit must be between 1 and 5000")
    return db.rows("SELECT * FROM requests ORDER BY created_at DESC LIMIT ?", (limit,))


@app.get("/api/forecasts", dependencies=[Depends(_require_viewer)])
def forecasts() -> dict[str, Any]:
    return {project: gatekeeper.get_forecast(project) for project in db.get_budgets()}


@app.get("/api/incidents", dependencies=[Depends(_require_viewer)])
def incidents() -> list[dict[str, Any]]:
    return db.rows(
        "SELECT i.*, r.original_model, r.original_cost_usd, r.final_cost_usd, r.saved_usd "
        "FROM incidents i JOIN requests r ON r.id=i.request_id ORDER BY i.created_at DESC"
    )


@app.get("/api/deployments", dependencies=[Depends(_require_viewer)])
def deployments(limit: int = 100) -> list[dict[str, Any]]:
    return db.rows(
        "SELECT d.*, COALESCE(SUM(r.final_cost_usd), 0) AS spend_after_deploy, "
        "COUNT(r.id) AS request_count FROM deployments d LEFT JOIN requests r "
        "ON r.project=d.project AND r.deploy_sha=d.deploy_sha "
        "GROUP BY d.id ORDER BY d.created_at DESC LIMIT ?",
        (max(1, min(limit, 500)),),
    )


@app.get("/api/memory", dependencies=[Depends(_require_viewer)])
def memory_log() -> list[dict[str, Any]]:
    return memory.get_memory_log()


@app.get("/api/policies", dependencies=[Depends(_require_viewer)])
def policies() -> dict[str, Any]:
    return {"policies": db.get_policies(), "budgets": db.get_budgets(),
            "max_steps": int(db.get_setting("max_steps", "4"))}


@app.put("/api/budgets/{project}", dependencies=[Depends(_require_engineer)])
def update_budget(project: str, update: BudgetUpdate) -> dict[str, Any]:
    gatekeeper.set_budget(project, update.limit_usd)
    return {"project": project, "limit_usd": update.limit_usd}


@app.put("/api/settings/max-steps", dependencies=[Depends(_require_engineer)])
def update_max_steps(update: MaxStepsUpdate) -> dict[str, int]:
    gatekeeper.set_max_loop_steps(update.max_steps)
    return {"max_steps": update.max_steps}


@app.put("/api/policies/{agent_id}", dependencies=[Depends(_require_engineer)])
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


@app.post("/api/incidents/{incident_id}/verify", dependencies=[Depends(_require_engineer)])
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


@app.post("/api/incidents/{incident_id}/dismiss", dependencies=[Depends(_require_engineer), Depends(_open_incident)])
def dismiss_incident(incident_id: str) -> dict[str, Any]:
    db.update_incident(incident_id, {"status": "DISMISSED"})
    return {"incident_id": incident_id, "status": "DISMISSED"}


@app.post("/api/reset", dependencies=[Depends(_require_admin)])
def reset_demo() -> dict[str, str]:
    db.reset()
    memory.reset_local_memories()
    return {"status": "reset"}


@app.get("/api/state", dependencies=[Depends(_require_viewer)])
def dashboard_state() -> dict[str, Any]:
    """Return full consolidated state for the web dashboard in one request."""
    return {
        "health": health(),
        "groq": groq_client.get_groq_status(),
        "metrics": metrics(),
        "history": history(500),
        "forecasts": forecasts(),
        "incidents": incidents(),
        "deployments": deployments(100),
        "memories": memory_log(),
        "policies": policies(),
        "agents": [profile["agent_id"] for profile in simulator.PROFILES],
    }


@app.put("/api/guardrails", dependencies=[Depends(_require_engineer)])
def update_guardrails(update: GuardrailsUpdate) -> dict[str, Any]:
    for project, limit in update.budgets.items():
        if limit <= 0:
            raise HTTPException(status_code=422, detail=f"Budget for {project} must be positive")
        gatekeeper.set_budget(project, float(limit))
    gatekeeper.set_max_loop_steps(update.max_steps)
    return {"status": "updated", "state": dashboard_state()}


def _run_simulated_requests(requests_list: list[dict[str, Any]]) -> list[dict[str, Any]]:
    excluded = {"project", "agent_id", "trace_id", "deploy_version", "deploy_sha",
                "provider", "users", "user", "input_tokens", "output_tokens"}
    results: list[dict[str, Any]] = []
    latest_alert: dict[str, Any] | None = None
    for req in requests_list:
        payload = {k: v for k, v in req.items() if k not in excluded}
        users = req.get("users", ["simulator"])
        status_code, _, headers, decision = _evaluate_and_record_chat(
            payload,
            project=str(req["project"]),
            agent_id=str(req["agent_id"]),
            trace_id=str(req["trace_id"]),
            user_id=str(users[0] if users else "simulator"),
            deploy_sha=str(req.get("deploy_sha", req.get("deploy_version", ""))),
            deploy_version=str(req.get("deploy_version", req.get("deploy_sha", "unknown"))),
            background_tasks=None,
        )
        if decision.get("alert"):
            latest_alert = decision.get("record")
        results.append({
            "status_code": status_code,
            "guardian_status": headers.get("x-guardian-status", decision.get("status", "UNKNOWN")),
            "model": headers.get("x-guardian-model", ""),
        })
    if latest_alert is not None:
        memory.investigate_incident(latest_alert, latest_alert.get("incident_id"))
    return results


@app.post("/api/simulate/learning_followup", dependencies=[Depends(_require_engineer)])
def simulate_learning_followup(body: LearningFollowupRequest) -> dict[str, Any]:
    incident = db.one("SELECT * FROM incidents WHERE id=?", (body.incident_id,))
    if not incident:
        raise HTTPException(status_code=404, detail="Incident not found")
    try:
        followup = simulator.learning_followup(incident, body.verification)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    db.insert_deployment(
        followup["project"], followup["deploy_sha"], followup["commit_msg"], "simulator"
    )
    results = _run_simulated_requests([followup])
    if results[0]["status_code"] != 200 or results[0]["guardian_status"] != "FLAGGED":
        raise HTTPException(
            status_code=422,
            detail=f"Deployment {followup['deploy_sha']} returned {results[0]['guardian_status']} (HTTP {results[0]['status_code']}).",
        )
    return {"step": 2, "results": results, "state": dashboard_state()}


@app.post("/api/simulate/{scenario}", dependencies=[Depends(_require_engineer)])
def simulate_scenario(scenario: str) -> dict[str, Any]:
    if scenario == "normal":
        generated = simulator.generate_normal_requests(5)
    elif scenario == "runaway_loop":
        generated = simulator.generate_runaway_loop()
    elif scenario == "bad_deploy":
        generated = simulator.generate_bad_deploy()
        first = generated[0]
        db.insert_deployment(
            first["project"],
            first["deploy_sha"],
            "Introduce expanded prompt context (simulated regression)",
            "simulator",
        )
    elif scenario == "budget_burst":
        generated = simulator.generate_budget_burst()
    elif scenario == "policy_test":
        generated = [simulator.generate_policy_test_request()]
    elif scenario == "learning_curve":
        first = simulator.generate_learning_curve_scenarios()[0]
        db.insert_deployment(first["project"], first["deploy_sha"], first["commit_msg"], "simulator")
        generated = [first]
    else:
        raise HTTPException(status_code=404, detail=f"Unknown scenario {scenario!r}")

    results = _run_simulated_requests(generated)
    if scenario == "learning_curve" and (
        results[0]["status_code"] != 200 or results[0]["guardian_status"] != "FLAGGED"
    ):
        raise HTTPException(
            status_code=422,
            detail=f"Deployment {generated[0]['deploy_sha']} returned {results[0]['guardian_status']} (HTTP {results[0]['status_code']}).",
        )
    return {"scenario": scenario, "results": results, "state": dashboard_state()}


@app.post("/api/incidents/{incident_id}/compare", dependencies=[Depends(_require_engineer)])
def compare_incident(incident_id: str) -> dict[str, Any]:
    incident = db.one("SELECT * FROM incidents WHERE id=?", (incident_id,))
    if not incident:
        raise HTTPException(status_code=404, detail="Incident not found")
    record = dict(incident)
    request_row = db.one("SELECT * FROM requests WHERE id=?", (incident["request_id"],))
    if request_row:
        record.update(dict(request_row))
    stateless = groq_client.diagnose_without_memory(record)
    advice = memory.investigate_incident(record, incident_id)
    return {"stateless": stateless, "with_memory": advice, "state": dashboard_state()}


@app.post("/api/groq/test", dependencies=[Depends(_require_engineer)])
def test_groq_prompt(body: GroqTestRequest) -> dict[str, Any]:
    result = groq_client.run_live_groq_prompt(body.prompt, body.project, body.agent_id)
    return {"result": result, "state": dashboard_state()}
