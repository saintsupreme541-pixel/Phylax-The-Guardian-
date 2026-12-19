"""OpenAI-compatible enforcement proxy and Guardian management API."""

from __future__ import annotations

import hashlib
import hmac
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

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from dotenv import load_dotenv

load_dotenv(Path(__file__).with_name(".env"))

import auth
import database as db
import gatekeeper
import groq_client
import memory
import notifications
import pricing
import simulator
import symbiote
import vault

app = FastAPI(title="Intelligent AI Usage & Cost Guardian", version="1.0.0")
app.mount("/app/static", StaticFiles(directory=Path(__file__).with_name("static")), name="static")
_web_assets_dir = Path(__file__).with_name("static") / "web" / "assets"
if _web_assets_dir.exists():
    app.mount("/assets", StaticFiles(directory=_web_assets_dir), name="web_assets")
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


class KillSwitchToggle(BaseModel):
    scope_type: str
    scope_value: str = ""
    active: bool
    reason: str = ""


class GatewayKeyCreate(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    project: str = "Support-Bot"
    agent_id: str = ""
    org_id: str = "default-org"


class OrganizationCreate(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    slug: str = Field(min_length=2, max_length=64)
    plan: str = "pro"


class OutcomeUpdate(BaseModel):
    outcome: str


class ProviderSecretUpdate(BaseModel):
    api_key: str = Field(min_length=1)


class NotificationChannelCreate(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    channel_type: str
    target: str
    secret: str = ""


class NotificationTestRequest(BaseModel):
    title: str = "Phylax Test Alert"
    message: str = "Notification pipeline verified."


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


def _load_dashboard_html() -> str:
    root = Path(__file__).parent
    web_index = root / "static" / "web" / "index.html"
    if web_index.exists():
        return web_index.read_text(encoding="utf-8")
    template = (root / "dashboard.html").read_text(encoding="utf-8")
    return template.replace("<!-- welcome -->", (root / "static" / "welcome.html").read_text(encoding="utf-8"))


@app.get("/assets/{asset_path:path}")
def web_asset(asset_path: str):
    assets_root = (Path(__file__).with_name("static") / "web" / "assets").resolve()
    target = (assets_root / asset_path).resolve()
    if not str(target).startswith(str(assets_root)) or not target.is_file():
        raise HTTPException(status_code=404, detail="Asset not found")
    return FileResponse(target)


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
    stored = vault.get_provider_secret(provider)
    if stored:
        return stored
    return {
        "OpenAI": os.getenv("OPENAI_API_KEY", ""),
        "Anthropic": os.getenv("ANTHROPIC_API_KEY", ""),
        "Gemini": os.getenv("GEMINI_API_KEY", os.getenv("GOOGLE_API_KEY", "")),
        "Groq": os.getenv("GROQ_API_KEY", ""),
        "Ollama": os.getenv("OLLAMA_API_KEY", "ollama"),
    }.get(provider, "")


def _forward_openai(payload: dict[str, Any], provider: str) -> tuple[int, dict[str, Any]]:
    model = payload["model"]
    api_key = _provider_key(provider)
    if provider != "Ollama" and not api_key:
        return 503, _provider_error(f"{provider} API key is required when MOCK_UPSTREAM=false.", "missing_api_key")
    outgoing = {
        key: value for key, value in payload.items()
        if key not in {
            "guardian_input_tokens", "guardian_output_tokens", "guardian_cached_tokens",
            "input_tokens", "output_tokens", "cached_tokens", "cost_usd", "project",
            "agent_id", "trace_id", "deploy_version", "deploy_sha", "provider",
            "user_id", "outcome", "commit_sha", "commit_msg", "error_log", "service_name",
        }
    }
    outgoing["stream"] = False
    if provider == "OpenAI":
        url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/") + "/chat/completions"
        headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    elif provider == "Ollama":
        url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434/v1").rstrip("/") + "/chat/completions"
        if model.startswith("ollama/"):
            outgoing["model"] = model.split("/", 1)[1]
        elif model.startswith("ollama:"):
            outgoing["model"] = model.split(":", 1)[1]
        headers = {"Content-Type": "application/json"}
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
        background_tasks.add_task(
            notifications.dispatch_alert,
            str(record.get("incident_type") or "incident"),
            f"{record.get('incident_type') or 'Incident'} on {record.get('agent_id')}",
            {
                "project": record.get("project"),
                "agent_id": record.get("agent_id"),
                "reason": record.get("reason"),
                "status": record.get("status"),
                "original_cost_usd": record.get("original_cost_usd"),
            },
        )


@app.get("/", response_class=HTMLResponse)
def root() -> HTMLResponse:
    """Serve the interactive Guardian web dashboard."""
    return HTMLResponse(_load_dashboard_html())


@app.get("/health")
def health(refresh: bool = False) -> dict[str, Any]:
    mem_status = memory.get_connection_status() if refresh else memory.get_connection_status_cached()
    return {
        "status": "ok",
        "mock_upstream": MOCK_UPSTREAM,
        "db": db.backend_info(),
        "memory": mem_status,
    }


def _cached_estimate(payload: dict[str, Any], trust_declared: bool = False) -> int:
    if trust_declared and payload.get("guardian_cached_tokens") is not None:
        return max(0, int(payload["guardian_cached_tokens"]))
    return max(0, int(payload.get("cached_tokens", 0) or 0))


def _extract_usage_tokens(
    response_data: dict[str, Any] | Any,
    fallback_in: int,
    fallback_out: int,
    fallback_cached: int,
) -> tuple[int, int, int]:
    usage = response_data.get("usage", {}) if isinstance(response_data, dict) else {}
    reported_in = usage.get("prompt_tokens", usage.get("input_tokens"))
    reported_out = usage.get("completion_tokens", usage.get("output_tokens"))
    prompt_details = usage.get("prompt_tokens_details") or usage.get("input_tokens_details") or {}
    reported_cached = (
        prompt_details.get("cached_tokens")
        if isinstance(prompt_details, dict) and prompt_details.get("cached_tokens") is not None
        else usage.get("cache_read_input_tokens", usage.get("cached_tokens"))
    )
    actual_in = fallback_in if reported_in is None else int(reported_in)
    actual_out = fallback_out if reported_out is None else int(reported_out)
    actual_cached = fallback_cached if reported_cached is None else int(reported_cached)
    return actual_in, actual_out, max(0, actual_cached)


def _mock_stream(
    routed_payload: dict[str, Any],
    input_tokens: int,
    output_tokens: int,
    cached_tokens: int,
    record_id: str,
    model: str,
    final_model: str,
    baseline_input: int,
    decision: dict[str, Any],
    actions_header: str,
    guardrail_text: str | None,
    tokens_saved: int,
    start: float,
):
    text = "Mock streaming response: request passed Phylax Symbiote enforcement."
    chunk_id = f"chatcmpl-mock-stream-{uuid.uuid4().hex[:8]}"
    created = int(time.time())
    words = text.split(" ")

    def _gen():
        for idx, word in enumerate(words):
            piece = word if idx == 0 else " " + word
            chunk = {
                "id": chunk_id,
                "object": "chat.completion.chunk",
                "created": created,
                "model": final_model,
                "choices": [{"index": 0, "delta": {"role": "assistant", "content": piece} if idx == 0 else {"content": piece}, "finish_reason": None}],
            }
            yield f"data: {json.dumps(chunk)}\n\n"
        final_chunk = {
            "id": chunk_id,
            "object": "chat.completion.chunk",
            "created": created,
            "model": final_model,
            "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
            "usage": {
                "prompt_tokens": input_tokens,
                "completion_tokens": output_tokens,
                "total_tokens": input_tokens + output_tokens,
                "prompt_tokens_details": {"cached_tokens": cached_tokens},
            },
        }
        yield f"data: {json.dumps(final_chunk)}\n\n"
        yield "data: [DONE]\n\n"

        latency_ms = (time.perf_counter() - start) * 1000
        original_cost = pricing.calculate_cost(model, baseline_input, output_tokens, cached_tokens=cached_tokens)
        final_cost = pricing.calculate_cost(final_model, input_tokens, output_tokens, cached_tokens=cached_tokens)
        saved = max(0.0, round(original_cost - final_cost, 8))
        db.update_request(record_id, {
            "final_model": final_model,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "tokens": input_tokens + output_tokens,
            "cached_tokens": cached_tokens,
            "original_cost_usd": original_cost,
            "final_cost_usd": final_cost,
            "saved_usd": saved,
            "status": decision["status"],
            "reason": decision["reason"],
            "latency_ms": latency_ms,
            "response_status": 200,
            "tokens_saved": tokens_saved,
            "phylax_actions": actions_header,
            "guardrail_rule": guardrail_text or "",
        })

    return _gen()


def _evaluate_and_record_chat(
    payload: dict[str, Any],
    *,
    project: str,
    agent_id: str,
    trace_id: str,
    user_id: str,
    deploy_sha: str,
    deploy_version: str,
    org_id: str = "default-org",
    task_outcome: str = "unknown",
    auto_complexity_route: bool = False,
    background_tasks: BackgroundTasks | None = None,
) -> tuple[int, Any, dict[str, str], dict[str, Any]]:
    want_stream = payload.get("stream") is True
    model = str(payload.get("model", "gpt-6.3-astra"))
    provider = pricing.provider_for(model)
    raw_input_tokens = _token_estimate(payload, trust_declared=MOCK_UPSTREAM)
    output_tokens = _output_estimate(payload, trust_declared=MOCK_UPSTREAM)
    cached_tokens = _cached_estimate(payload, trust_declared=MOCK_UPSTREAM)

    # Stage 1: Persistent Kill Switches (Hot path, sub-10ms before any LLM call)
    active_kill = symbiote.check_kill_switch(agent_id=agent_id, model=model)
    if active_kill is not None:
        status_code, body, headers, kill_decision = symbiote.record_killed_request(
            kill_switch=active_kill,
            project=project,
            agent_id=agent_id,
            trace_id=trace_id,
            user_id=user_id,
            deploy_sha=deploy_sha,
            deploy_version=deploy_version,
            model=model,
            input_tokens=raw_input_tokens,
            output_tokens=output_tokens,
        )
        if background_tasks is not None:
            background_tasks.add_task(
                notifications.dispatch_alert,
                "kill_switch_triggered",
                f"Kill switch halted {agent_id}",
                {
                    "project": project,
                    "agent_id": agent_id,
                    "model": model,
                    "cost_saved_usd": kill_decision["saved_usd"],
                },
            )
        return status_code, body, headers, kill_decision

    # Stage 2: Hindsight-Powered Model Control (cold vs. warm steering + complexity routing)
    steering = symbiote.prepare_steering(
        payload=payload,
        project=project,
        agent_id=agent_id,
        requested_model=model,
        input_tokens=raw_input_tokens,
        output_tokens=output_tokens,
        live_groq=(provider == "Groq" and not MOCK_UPSTREAM),
        auto_complexity_route=auto_complexity_route,
    )
    steered_input_tokens = int(steering["after_input_tokens"])
    tokens_saved = int(steering["tokens_saved"])
    guardrail_text = steering["guardrail_injected"]
    actions: list[str] = list(steering["actions"])

    decision = gatekeeper.check_request({
        "project": project,
        "org_id": org_id,
        "agent_id": agent_id,
        "trace_id": trace_id,
        "user": user_id,
        "deploy_sha": deploy_sha,
        "deploy_version": deploy_version,
        "commit_sha": str(payload.get("commit_sha", deploy_sha)),
        "commit_msg": str(payload.get("commit_msg", "")),
        "error_log": str(payload.get("error_log", "")),
        "service_name": str(payload.get("service_name", project)),
        "provider": provider,
        "model": model,
        "messages": steering["messages"],
        "tools": payload.get("tools", []),
        "input_tokens": steered_input_tokens,
        "output_tokens": output_tokens,
        "cached_tokens": cached_tokens,
        "tokens_saved": tokens_saved,
        "phylax_actions": ",".join(actions) if actions else "ALLOWED",
        "guardrail_rule": guardrail_text or "",
        "task_outcome": task_outcome,
    })
    record = decision["record"]
    if background_tasks is not None:
        _dispatch_investigation(background_tasks, decision)
    if decision["status"] == "BLOCKED":
        blocked_actions = actions or ["BLOCKED"]
        return (
            429,
            {
                **_provider_error(decision["reason"], "guardian_blocked"),
                "phylax": {
                    "org_id": org_id,
                    "mode": "WARM_MEMORY" if steering["warm"] else "COLD",
                    "status": decision["status"],
                    "actions": blocked_actions,
                    "requested_model": model,
                    "routed_model": model,
                    "tokens_before": raw_input_tokens,
                    "tokens_after": 0,
                    "tokens_saved": 0,
                    "original_cost_usd": record.get("original_cost_usd", 0.0),
                    "final_cost_usd": 0.0,
                    "cost_saved_usd": record.get("saved_usd", 0.0),
                    "guardrail_injected": guardrail_text,
                    "memory_source": steering["verified_rule"]["source"] if steering["verified_rule"] else None,
                },
                "guardian": {
                    "status": decision["status"], "incident_type": decision["incident_type"],
                    "record": record,
                },
            },
            {
                "x-guardian-status": decision["status"],
                "x-phylax-actions": ",".join(blocked_actions),
                "x-phylax-request-id": record["request_id"],
            },
            decision,
        )

    # Apply Symbiote routed model (warm memory or complexity routing) unless gatekeeper already downgraded.
    final_model = decision["final_model"]
    if steering["routed_model"] != model and (steering["warm"] or "ROUTED_COMPLEXITY" in actions):
        if decision["final_model"] == model:
            final_model = steering["routed_model"]
            if decision["status"] == "ALLOWED":
                decision["status"] = "DOWNGRADED"
                decision["reason"] = (
                    "Hindsight Symbiote steered to low-cost model & guardrail"
                    if steering["warm"]
                    else f"Auto-routed low-complexity task ({steering['complexity']['complexity']})"
                )
        if "ROUTED_LOW_COST" not in actions:
            actions.append("ROUTED_LOW_COST")
    elif decision["status"] == "DOWNGRADED" and "ROUTED_LOW_COST" not in actions:
        actions.append("ROUTED_LOW_COST")

    if not actions:
        actions = ["ALLOWED"]
    actions_header = ",".join(actions)
    decision["final_model"] = final_model

    routed_payload = dict(payload)
    routed_payload["messages"] = steering["messages"]
    routed_payload["model"] = final_model

    start = time.perf_counter()
    if want_stream:
        baseline_input = max(raw_input_tokens, steered_input_tokens + tokens_saved)
        stream_headers = {
            "x-guardian-status": decision["status"],
            "x-guardian-model": final_model,
            "x-phylax-actions": actions_header,
            "x-phylax-request-id": record["request_id"],
        }
        if MOCK_UPSTREAM:
            stream_iter = _mock_stream(
                routed_payload,
                steered_input_tokens,
                output_tokens,
                cached_tokens,
                record["request_id"],
                model,
                final_model,
                baseline_input,
                decision,
                actions_header,
                guardrail_text,
                tokens_saved,
                start,
            )
            return 200, stream_iter, stream_headers, decision

        if pricing.provider_for(final_model) == "Groq":
            stream_iter, stream_usage = groq_client.execute_chat_completion_stream(routed_payload, final_model)

            def _tracked_groq_stream():
                yield from stream_iter
                actual_in = stream_usage["prompt_tokens"] or steered_input_tokens
                actual_out = stream_usage["completion_tokens"] or output_tokens
                b_in = max(raw_input_tokens, actual_in + tokens_saved)
                orig_cost = pricing.calculate_cost(model, b_in, actual_out, cached_tokens=cached_tokens)
                fin_cost = pricing.calculate_cost(final_model, actual_in, actual_out, cached_tokens=cached_tokens)
                db.update_request(record["request_id"], {
                    "final_model": final_model,
                    "input_tokens": actual_in,
                    "output_tokens": actual_out,
                    "tokens": actual_in + actual_out,
                    "cached_tokens": cached_tokens,
                    "original_cost_usd": orig_cost,
                    "final_cost_usd": fin_cost,
                    "saved_usd": max(0.0, round(orig_cost - fin_cost, 8)),
                    "status": decision["status"],
                    "reason": decision["reason"],
                    "latency_ms": (time.perf_counter() - start) * 1000,
                    "response_status": 200,
                    "tokens_saved": tokens_saved,
                    "phylax_actions": actions_header,
                    "guardrail_rule": guardrail_text or "",
                })

            return 200, _tracked_groq_stream(), stream_headers, decision

        if pricing.provider_for(final_model) in {"OpenAI", "Ollama"}:
            provider_name = pricing.provider_for(final_model)
            api_key = _provider_key(provider_name)
            if provider_name == "OpenAI" and not api_key:
                return 503, _provider_error("OpenAI API key is required when MOCK_UPSTREAM=false.", "missing_api_key"), {}, decision
            outgoing = {
                k: v for k, v in routed_payload.items()
                if k not in {
                    "guardian_input_tokens", "guardian_output_tokens", "guardian_cached_tokens",
                    "input_tokens", "output_tokens", "cached_tokens", "cost_usd", "project",
                    "agent_id", "trace_id", "deploy_version", "deploy_sha", "provider",
                    "user_id", "outcome", "commit_sha", "commit_msg", "error_log", "service_name",
                }
            }
            outgoing["stream"] = True
            if provider_name == "OpenAI":
                outgoing.setdefault("stream_options", {"include_usage": True})
                url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/") + "/chat/completions"
                req_headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
            else:
                url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434/v1").rstrip("/") + "/chat/completions"
                if final_model.startswith("ollama/"):
                    outgoing["model"] = final_model.split("/", 1)[1]
                elif final_model.startswith("ollama:"):
                    outgoing["model"] = final_model.split(":", 1)[1]
                req_headers = {"Content-Type": "application/json"}

            req = urllib.request.Request(url, data=json.dumps(outgoing).encode("utf-8"), headers=req_headers, method="POST")
            try:
                upstream_resp = urllib.request.urlopen(req, timeout=UPSTREAM_TIMEOUT)
            except urllib.error.HTTPError as exc:
                raw = exc.read().decode("utf-8", errors="replace")
                try:
                    err_data = json.loads(raw)
                except json.JSONDecodeError:
                    err_data = _provider_error(raw or str(exc), "upstream_error")
                return exc.code, err_data, stream_headers, decision
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                return 502, _provider_error(f"Provider request failed: {exc}", "upstream_unavailable"), stream_headers, decision

            def _passthrough_sse():
                last_usage: dict[str, Any] = {}
                try:
                    for raw_line in upstream_resp:
                        line = raw_line.decode("utf-8", errors="replace")
                        yield line
                        stripped = line.strip()
                        if stripped.startswith("data:") and stripped != "data: [DONE]":
                            try:
                                parsed = json.loads(stripped[5:].strip())
                                if isinstance(parsed, dict) and parsed.get("usage"):
                                    last_usage = parsed["usage"]
                            except json.JSONDecodeError:
                                pass
                finally:
                    upstream_resp.close()
                    a_in, a_out, a_cached = _extract_usage_tokens(
                        {"usage": last_usage}, steered_input_tokens, output_tokens, cached_tokens
                    )
                    b_in = max(raw_input_tokens, a_in + tokens_saved)
                    o_cost = pricing.calculate_cost(model, b_in, a_out, cached_tokens=a_cached)
                    f_cost = pricing.calculate_cost(final_model, a_in, a_out, cached_tokens=a_cached)
                    db.update_request(record["request_id"], {
                        "final_model": final_model,
                        "input_tokens": a_in,
                        "output_tokens": a_out,
                        "tokens": a_in + a_out,
                        "cached_tokens": a_cached,
                        "original_cost_usd": o_cost,
                        "final_cost_usd": f_cost,
                        "saved_usd": max(0.0, round(o_cost - f_cost, 8)),
                        "status": decision["status"],
                        "reason": decision["reason"],
                        "latency_ms": (time.perf_counter() - start) * 1000,
                        "response_status": 200,
                        "tokens_saved": tokens_saved,
                        "phylax_actions": actions_header,
                        "guardrail_rule": guardrail_text or "",
                    })

            return 200, _passthrough_sse(), stream_headers, decision

    # Stage 3: Resilient Execution (non-streaming or non-Groq wrapped stream)
    if MOCK_UPSTREAM:
        upstream_status = 200
        response_data = _mock_response(routed_payload, steered_input_tokens, output_tokens)
    elif pricing.provider_for(final_model) == "Groq":
        upstream_status, response_data = groq_client.execute_chat_completion(routed_payload, final_model)
    else:
        upstream_status, response_data = _forward_openai(
            routed_payload, pricing.provider_for(final_model)
        )
    latency_ms = (time.perf_counter() - start) * 1000
    actual_input, actual_output, actual_cached = _extract_usage_tokens(
        response_data, steered_input_tokens, output_tokens, cached_tokens
    )
    baseline_input = max(raw_input_tokens, actual_input + tokens_saved)
    original_cost = pricing.calculate_cost(model, baseline_input, actual_output, cached_tokens=actual_cached)
    final_cost = pricing.calculate_cost(final_model, actual_input, actual_output, cached_tokens=actual_cached)
    saved = max(0.0, round(original_cost - final_cost, 8))
    record.update({
        "final_model": final_model,
        "input_tokens": actual_input,
        "output_tokens": actual_output,
        "tokens": actual_input + actual_output,
        "cached_tokens": actual_cached,
        "original_cost_usd": original_cost,
        "final_cost_usd": final_cost,
        "saved_usd": saved,
        "status": decision["status"],
        "reason": decision["reason"],
        "latency_ms": latency_ms,
        "response_status": upstream_status,
        "tokens_saved": tokens_saved,
        "phylax_actions": actions_header,
        "guardrail_rule": guardrail_text or "",
    })
    db.update_request(record["request_id"], {
        "final_model": final_model,
        "input_tokens": actual_input,
        "output_tokens": actual_output,
        "tokens": actual_input + actual_output,
        "cached_tokens": actual_cached,
        "original_cost_usd": original_cost,
        "final_cost_usd": final_cost,
        "saved_usd": saved,
        "status": decision["status"],
        "reason": decision["reason"],
        "latency_ms": latency_ms,
        "response_status": upstream_status,
        "tokens_saved": tokens_saved,
        "phylax_actions": actions_header,
        "guardrail_rule": guardrail_text or "",
    })
    if upstream_status >= 400 and gatekeeper.record_upstream_outcome(record, upstream_status):
        decision["alert"] = True
        if background_tasks is not None:
            background_tasks.add_task(memory.investigate_incident, record, record.get("incident_id"))
    phylax_meta = {
        "request_id": record["request_id"],
        "org_id": org_id,
        "mode": "WARM_MEMORY" if steering["warm"] else "COLD",
        "status": decision["status"],
        "actions": actions,
        "requested_model": model,
        "routed_model": final_model,
        "complexity": steering.get("complexity"),
        "cross_agent_memory": bool((steering.get("verified_rule") or {}).get("cross_agent_match")),
        "tokens_before": baseline_input,
        "tokens_after": actual_input,
        "cached_tokens": actual_cached,
        "tokens_saved": tokens_saved,
        "original_cost_usd": original_cost,
        "final_cost_usd": final_cost,
        "cost_saved_usd": saved,
        "guardrail_injected": guardrail_text,
        "memory_source": steering["verified_rule"]["source"] if steering["verified_rule"] else None,
    }
    if upstream_status >= 400:
        return (
            upstream_status,
            {
                **response_data,
                "phylax": phylax_meta,
                "guardian": {"status": decision["status"], "incident_type": record.get("incident_type")},
            },
            {
                "x-guardian-status": decision["status"],
                "x-phylax-actions": actions_header,
                "x-phylax-request-id": record["request_id"],
            },
            decision,
        )
    if not MOCK_UPSTREAM:
        gatekeeper.record_upstream_outcome(record, upstream_status)
    if want_stream:
        content_text = str(response_data.get("choices", [{}])[0].get("message", {}).get("content", ""))
        chunk_id = str(response_data.get("id", f"chatcmpl-sse-{uuid.uuid4().hex[:8]}"))

        def _wrap_sse():
            chunk = {
                "id": chunk_id,
                "object": "chat.completion.chunk",
                "created": int(time.time()),
                "model": final_model,
                "choices": [{"index": 0, "delta": {"role": "assistant", "content": content_text}, "finish_reason": "stop"}],
                "usage": response_data.get("usage", {}),
            }
            yield f"data: {json.dumps(chunk)}\n\n"
            yield "data: [DONE]\n\n"

        return (
            200,
            _wrap_sse(),
            {
                "x-guardian-status": decision["status"],
                "x-guardian-model": final_model,
                "x-guardian-cost-usd": f"{final_cost:.8f}",
                "x-phylax-actions": actions_header,
                "x-phylax-request-id": record["request_id"],
            },
            decision,
        )
    if isinstance(response_data, dict):
        response_data["phylax"] = phylax_meta
    return (
        200,
        response_data,
        {
            "x-guardian-status": decision["status"],
            "x-guardian-model": final_model,
            "x-guardian-cost-usd": f"{final_cost:.8f}",
            "x-phylax-actions": actions_header,
            "x-phylax-request-id": record["request_id"],
        },
        decision,
    )


def _resolve_gateway_key(
    x_api_key: str | None,
    authorization: str | None,
) -> dict[str, Any] | None:
    bearer = _extract_bearer_token(authorization)
    raw_key = x_api_key.strip() if x_api_key and x_api_key.strip() else (
        bearer if bearer and bearer.startswith("phylax_sk_") else None
    )
    if raw_key:
        verified = auth.verify_gateway_key(raw_key)
        if not verified:
            raise HTTPException(
                status_code=401,
                detail="Invalid or revoked Phylax gateway API key.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        return verified
    if auth.require_gateway_auth():
        raise HTTPException(
            status_code=401,
            detail="Gateway API key required (supply x-api-key or Bearer phylax_sk_...).",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return None


@app.post("/v1/chat/completions")
def chat_completions(
    payload: dict[str, Any],
    background_tasks: BackgroundTasks,
    project_header: str | None = Header(None, alias="x-guardian-project"),
    agent_header: str | None = Header(None, alias="x-guardian-agent-id"),
    trace_header: str | None = Header(None, alias="x-guardian-trace-id"),
    user_header: str | None = Header(None, alias="x-guardian-user-id"),
    deploy_header: str | None = Header(None, alias="x-guardian-deploy-sha"),
    outcome_header: str | None = Header(None, alias="x-phylax-outcome"),
    auto_route_header: str | None = Header(None, alias="x-phylax-auto-route"),
    org_header: str | None = Header(None, alias="x-phylax-org-id"),
    x_api_key: str | None = Header(None, alias="x-api-key"),
    authorization: str | None = Header(None, alias="Authorization"),
):
    bound_key = _resolve_gateway_key(x_api_key, authorization)
    default_project = bound_key["project"] if bound_key and bound_key.get("project") else "Support-Bot"
    default_agent = bound_key["agent_id"] if bound_key and bound_key.get("agent_id") else "unknown-agent"
    default_org = bound_key["org_id"] if bound_key and bound_key.get("org_id") else "default-org"
    if bound_key and bound_key.get("agent_id") and agent_header and agent_header != bound_key["agent_id"]:
        raise HTTPException(
            status_code=403,
            detail=f"Gateway key is scoped to agent '{bound_key['agent_id']}'.",
        )
    status_code, content, headers, _ = _evaluate_and_record_chat(
        payload,
        project=str(project_header or payload.get("project") or default_project),
        agent_id=str(agent_header or payload.get("agent_id") or default_agent),
        trace_id=str(trace_header or payload.get("trace_id") or uuid.uuid4()),
        user_id=str(user_header or payload.get("user_id") or (bound_key["name"] if bound_key else "unknown")),
        deploy_sha=str(deploy_header or payload.get("deploy_sha", "")),
        deploy_version=str(deploy_header or payload.get("deploy_version", "unknown")),
        org_id=str(org_header or payload.get("org_id") or default_org),
        task_outcome=str(outcome_header or payload.get("outcome", "unknown")),
        auto_complexity_route=str(auto_route_header or "").strip().lower() in {"1", "true", "yes", "on"},
        background_tasks=background_tasks,
    )
    if payload.get("stream") is True and status_code == 200 and not isinstance(content, dict):
        return StreamingResponse(content, status_code=200, media_type="text/event-stream", headers=headers)
    return JSONResponse(status_code=status_code, content=content, headers=headers)


@app.get("/v1/models")
def list_models() -> dict[str, Any]:
    """OpenAI-compatible models discovery endpoint."""
    now = int(time.time())
    return {
        "object": "list",
        "data": [
            {
                "id": model_id,
                "object": "model",
                "created": now,
                "owned_by": info["provider"].lower(),
                "pricing_per_million": info,
            }
            for model_id, info in pricing.model_cost_summary().items()
        ],
    }


@app.post("/v1/embeddings")
def create_embeddings(
    payload: dict[str, Any],
    project_header: str | None = Header(None, alias="x-guardian-project"),
    agent_header: str | None = Header(None, alias="x-guardian-agent-id"),
    trace_header: str | None = Header(None, alias="x-guardian-trace-id"),
    user_header: str | None = Header(None, alias="x-guardian-user-id"),
    org_header: str | None = Header(None, alias="x-phylax-org-id"),
    x_api_key: str | None = Header(None, alias="x-api-key"),
    authorization: str | None = Header(None, alias="Authorization"),
):
    """OpenAI-compatible embeddings proxy with Kill Switch and budget enforcement."""
    bound_key = _resolve_gateway_key(x_api_key, authorization)
    default_project = bound_key["project"] if bound_key and bound_key.get("project") else "Support-Bot"
    default_agent = bound_key["agent_id"] if bound_key and bound_key.get("agent_id") else "unknown-agent"
    default_org = bound_key["org_id"] if bound_key and bound_key.get("org_id") else "default-org"
    project = str(project_header or payload.get("project") or default_project)
    agent_id = str(agent_header or payload.get("agent_id") or default_agent)
    trace_id = str(trace_header or payload.get("trace_id") or uuid.uuid4())
    user_id = str(user_header or payload.get("user_id") or (bound_key["name"] if bound_key else "unknown"))
    org_id = str(org_header or payload.get("org_id") or default_org)
    model = str(payload.get("model", "text-embedding-3-small"))
    provider = pricing.provider_for(model)

    raw_input = payload.get("input", "")
    inputs = raw_input if isinstance(raw_input, list) else [raw_input]
    est_tokens = max(1, sum(len(str(item)) for item in inputs) // 4)
    if MOCK_UPSTREAM and payload.get("guardian_input_tokens") is not None:
        est_tokens = max(1, int(payload["guardian_input_tokens"]))

    active_kill = symbiote.check_kill_switch(agent_id=agent_id, model=model)
    if active_kill is not None:
        status_code, body, headers, _ = symbiote.record_killed_request(
            kill_switch=active_kill,
            project=project,
            agent_id=agent_id,
            trace_id=trace_id,
            user_id=user_id,
            deploy_sha="",
            deploy_version="embeddings",
            model=model,
            input_tokens=est_tokens,
            output_tokens=0,
        )
        return JSONResponse(status_code=status_code, content=body, headers=headers)

    decision = gatekeeper.check_request({
        "project": project,
        "org_id": org_id,
        "agent_id": agent_id,
        "trace_id": trace_id,
        "user": user_id,
        "provider": provider,
        "model": model,
        "input": raw_input,
        "input_tokens": est_tokens,
        "output_tokens": 0,
        "phylax_actions": "ALLOWED",
    })
    record = decision["record"]
    if decision["status"] == "BLOCKED":
        return JSONResponse(
            status_code=429,
            content={**_provider_error(decision["reason"], "guardian_blocked"), "guardian": {"status": "BLOCKED", "record": record}},
            headers={"x-guardian-status": "BLOCKED", "x-phylax-actions": "BLOCKED"},
        )

    if MOCK_UPSTREAM:
        data_items = [
            {"object": "embedding", "index": idx, "embedding": [0.01 * ((idx + 1) % 7), -0.02, 0.03, 0.04]}
            for idx, _ in enumerate(inputs)
        ]
        response_data = {
            "object": "list",
            "model": model,
            "data": data_items,
            "usage": {"prompt_tokens": est_tokens, "total_tokens": est_tokens},
            "phylax": {
                "request_id": record["request_id"],
                "status": decision["status"],
                "final_cost_usd": record["final_cost_usd"],
            },
        }
        db.update_request(record["request_id"], {"response_status": 200})
        return JSONResponse(
            status_code=200,
            content=response_data,
            headers={
                "x-guardian-status": decision["status"],
                "x-guardian-model": model,
                "x-phylax-actions": "ALLOWED",
                "x-phylax-request-id": record["request_id"],
            },
        )

    api_key = _provider_key(provider)
    if provider != "Ollama" and not api_key:
        return JSONResponse(status_code=503, content=_provider_error(f"{provider} API key missing.", "missing_api_key"))
    base_url = (
        os.getenv("OLLAMA_BASE_URL", "http://localhost:11434/v1").rstrip("/")
        if provider == "Ollama"
        else os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    )
    req_model = model.split("/", 1)[1] if model.startswith("ollama/") else model
    req_headers = {"Content-Type": "application/json"}
    if provider != "Ollama":
        req_headers["Authorization"] = f"Bearer {api_key}"
    req = urllib.request.Request(
        f"{base_url}/embeddings",
        data=json.dumps({"model": req_model, "input": raw_input}).encode("utf-8"),
        headers=req_headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=UPSTREAM_TIMEOUT) as resp:
            response_data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return JSONResponse(status_code=exc.code, content=_provider_error(exc.read().decode("utf-8", errors="replace"), "upstream_error"))
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return JSONResponse(status_code=502, content=_provider_error(str(exc), "upstream_unavailable"))

    used_tokens = int((response_data.get("usage") or {}).get("prompt_tokens", est_tokens))
    actual_cost = pricing.calculate_cost(model, used_tokens, 0)
    db.update_request(
        record["request_id"],
        {"input_tokens": used_tokens, "tokens": used_tokens, "original_cost_usd": actual_cost, "final_cost_usd": actual_cost, "response_status": 200},
    )
    response_data["phylax"] = {"request_id": record["request_id"], "status": decision["status"], "final_cost_usd": actual_cost}
    return JSONResponse(
        status_code=200,
        content=response_data,
        headers={"x-guardian-status": decision["status"], "x-guardian-model": model, "x-phylax-actions": "ALLOWED"},
    )


@app.post("/webhooks/deploy")
async def deploy_webhook(
    request: Request,
    phylax_sig: str | None = Header(None, alias="x-phylax-signature"),
    hub_sig: str | None = Header(None, alias="x-hub-signature-256"),
) -> dict[str, Any]:
    raw_body = await request.body()
    secret = os.getenv("DEPLOY_WEBHOOK_SECRET", "").strip()
    if secret:
        supplied = (phylax_sig or hub_sig or "").strip()
        if supplied.startswith("sha256="):
            supplied = supplied.split("=", 1)[1]
        expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
        if not supplied or not hmac.compare_digest(supplied.lower(), expected.lower()):
            raise HTTPException(status_code=401, detail="Invalid webhook signature.")
    try:
        event = DeployWebhook.model_validate_json(raw_body)
    except Exception as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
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


@app.get("/api/kill-switches", dependencies=[Depends(_require_viewer)])
def kill_switches() -> dict[str, Any]:
    return symbiote.get_kill_switches()


@app.post("/api/kill-switches/toggle", dependencies=[Depends(_require_engineer)])
def toggle_kill_switch(body: KillSwitchToggle, background_tasks: BackgroundTasks) -> dict[str, Any]:
    try:
        updated = symbiote.toggle_kill_switch(
            scope_type=body.scope_type,
            scope_value=body.scope_value,
            active=body.active,
            reason=body.reason,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if body.active:
        background_tasks.add_task(
            notifications.dispatch_alert,
            "kill_switch_activated",
            f"Kill switch activated ({updated['scope_type']}: {updated['scope_value']})",
            updated,
        )
    return {"switch": updated, **symbiote.get_kill_switches()}


@app.get("/api/notifications/channels", dependencies=[Depends(_require_viewer)])
def list_notification_channels() -> list[dict[str, Any]]:
    return notifications.list_channels()


@app.post("/api/notifications/channels")
def create_notification_channel(
    body: NotificationChannelCreate,
    user: dict[str, Any] | None = Depends(_require_engineer),
) -> dict[str, Any]:
    try:
        return notifications.create_channel(
            name=body.name,
            channel_type=body.channel_type,
            target=body.target,
            secret=body.secret,
            created_by=user["email"] if user else "system",
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.delete("/api/notifications/channels/{channel_id}", dependencies=[Depends(_require_admin)])
def delete_notification_channel(channel_id: str) -> dict[str, Any]:
    if not notifications.delete_channel(channel_id):
        raise HTTPException(status_code=404, detail="Notification channel not found.")
    return {"id": channel_id, "deleted": True}


@app.post("/api/notifications/test", dependencies=[Depends(_require_engineer)])
def test_notifications(body: NotificationTestRequest) -> dict[str, Any]:
    deliveries = notifications.dispatch_alert(
        "test_alert",
        body.title,
        {"message": body.message},
    )
    return {"sent": len(deliveries), "deliveries": deliveries}


@app.get("/api/notifications/logs", dependencies=[Depends(_require_viewer)])
def notification_logs(limit: int = 100) -> list[dict[str, Any]]:
    return notifications.list_logs(limit)


@app.get("/api/keys", dependencies=[Depends(_require_viewer)])
def list_keys() -> list[dict[str, Any]]:
    return auth.list_gateway_keys()


@app.post("/api/keys")
def create_key(
    body: GatewayKeyCreate,
    user: dict[str, Any] | None = Depends(_require_engineer),
) -> dict[str, Any]:
    try:
        return auth.create_gateway_key(
            name=body.name,
            project=body.project,
            agent_id=body.agent_id,
            org_id=body.org_id,
            created_by=user["email"] if user else "system",
        )
    except auth.ValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.delete("/api/keys/{key_id}", dependencies=[Depends(_require_admin)])
def revoke_key(key_id: str) -> dict[str, Any]:
    if not auth.revoke_gateway_key(key_id):
        raise HTTPException(status_code=404, detail="Gateway key not found or already revoked.")
    return {"id": key_id, "revoked": True}


@app.post("/api/requests/{request_id}/outcome", dependencies=[Depends(_require_engineer)])
def set_request_outcome(request_id: str, body: OutcomeUpdate) -> dict[str, Any]:
    try:
        return gatekeeper.record_outcome(request_id, body.outcome)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/api/analytics/outcomes", dependencies=[Depends(_require_viewer)])
def outcome_analytics(org_id: str | None = None) -> list[dict[str, Any]]:
    return gatekeeper.get_outcome_analytics(org_id=org_id)


@app.get("/api/analytics/breakdown", dependencies=[Depends(_require_viewer)])
def advanced_analytics(org_id: str | None = None) -> dict[str, Any]:
    return gatekeeper.get_advanced_analytics(org_id=org_id)


@app.get("/api/providers", dependencies=[Depends(_require_viewer)])
def list_providers() -> list[dict[str, Any]]:
    """Aggregate real request telemetry, model catalog, and masked vault state per provider."""
    secrets = {item["provider"]: item for item in vault.list_provider_secrets()}
    stats_rows = db.rows(
        "SELECT provider, COUNT(*) AS request_count, "
        "COALESCE(SUM(tokens), 0) AS total_tokens, "
        "ROUND(COALESCE(SUM(final_cost_usd), 0), 6) AS total_spend_usd, "
        "ROUND(COALESCE(AVG(latency_ms), 0), 2) AS avg_latency_ms, "
        "SUM(CASE WHEN response_status >= 400 OR status IN ('BLOCKED', 'KILLED') THEN 1 ELSE 0 END) AS error_count, "
        "MAX(CASE WHEN status IN ('ALLOWED', 'DOWNGRADED') AND (response_status IS NULL OR response_status < 400) THEN created_at ELSE NULL END) AS last_success_at "
        "FROM requests GROUP BY provider"
    )
    stats = {row["provider"]: row for row in stats_rows}
    catalog: dict[str, list[dict[str, Any]]] = {}
    for model_id, info in pricing.model_cost_summary().items():
        prov = str(info["provider"])
        catalog.setdefault(prov, []).append({
            "id": model_id,
            "input": info["input"],
            "cached_input": info.get("cached_input", info["input"]),
            "output": info["output"],
        })
    provider_names = ["OpenAI", "Anthropic", "Gemini", "Groq", "Ollama"]
    result: list[dict[str, Any]] = []
    for prov in provider_names:
        sec = secrets.get(prov)
        st = stats.get(prov, {})
        req_count = int(st.get("request_count") or 0)
        err_count = int(st.get("error_count") or 0)
        configured = bool(sec and (sec.get("configured") or sec.get("env_fallback_configured")))
        env_configured = bool(sec and sec.get("env_fallback_configured"))
        vault_configured = bool(sec and sec.get("configured"))
        ollama_host = os.getenv("OLLAMA_BASE_URL", "").strip()
        if prov == "Ollama":
            conn_status = "configured" if ollama_host else "not_configured"
        elif configured:
            conn_status = "configured"
        else:
            conn_status = "not_configured"
        result.append({
            "provider": prov,
            "connection_status": conn_status,
            "vault_configured": vault_configured,
            "env_configured": env_configured,
            "key_hint": sec.get("key_hint", "") if sec else (ollama_host if ollama_host else ""),
            "updated_at": sec.get("updated_at", "") if sec else "",
            "models": catalog.get(prov, []),
            "request_count": req_count,
            "total_tokens": int(st.get("total_tokens") or 0),
            "total_spend_usd": float(st.get("total_spend_usd") or 0.0),
            "avg_latency_ms": float(st.get("avg_latency_ms") or 0.0),
            "error_rate": round(err_count / req_count, 4) if req_count else 0.0,
            "last_success_at": st.get("last_success_at") or "",
        })
    return result


@app.get("/api/audit-logs", dependencies=[Depends(_require_viewer)])
def list_audit_logs(limit: int = 100) -> list[dict[str, Any]]:
    """Build chronological governance audit log from persisted system state transitions."""
    events: list[dict[str, Any]] = []
    for ks in db.get_kill_switches():
        events.append({
            "id": f"ks-{ks['scope_type']}-{ks['scope_value']}",
            "timestamp": ks["updated_at"],
            "category": "kill_switch",
            "action": "ACTIVATED" if ks["active"] else "RESUMED",
            "target": f"{ks['scope_type']}:{ks['scope_value'] or 'global'}",
            "actor": "operator",
            "detail": ks.get("reason") or "Kill switch state updated",
        })
    for row in db.rows("SELECT agent_id, mode, updated_at FROM agent_policies ORDER BY updated_at DESC LIMIT 50"):
        events.append({
            "id": f"pol-{row['agent_id']}-{row['updated_at']}",
            "timestamp": row["updated_at"],
            "category": "policy",
            "action": f"POLICY_{row['mode']}",
            "target": row["agent_id"],
            "actor": "governance",
            "detail": f"Enforcement mode set to {row['mode']}",
        })
    for row in db.rows("SELECT id, created_at, agent_id, incident_type, status, applied_policy, verified_note FROM incidents ORDER BY created_at DESC LIMIT 50"):
        events.append({
            "id": f"inc-{row['id']}",
            "timestamp": row["created_at"],
            "category": "incident",
            "action": row["status"],
            "target": row["agent_id"],
            "actor": "hindsight" if row["status"] == "VERIFIED" else "firewall",
            "detail": f"{row['incident_type']} · {row.get('verified_note') or row.get('applied_policy') or 'Detected'}",
        })
    for row in db.rows("SELECT id, project, deploy_sha, author, commit_message, created_at FROM deployments ORDER BY created_at DESC LIMIT 30"):
        events.append({
            "id": f"dep-{row['id']}",
            "timestamp": row["created_at"],
            "category": "deployment",
            "action": "DEPLOY_RECORDED",
            "target": f"{row['project']}@{row['deploy_sha']}",
            "actor": row.get("author") or "ci-webhook",
            "detail": row.get("commit_message") or "Deployment webhook received",
        })
    for row in db.rows("SELECT id, name, key_prefix, project, org_id, created_by, created_at, revoked_at FROM api_keys ORDER BY created_at DESC LIMIT 30"):
        events.append({
            "id": f"key-{row['id']}",
            "timestamp": row.get("revoked_at") or row["created_at"],
            "category": "api_key",
            "action": "REVOKED" if row.get("revoked_at") else "CREATED",
            "target": f"{row['name']} ({row['key_prefix']}…)",
            "actor": row.get("created_by") or "admin",
            "detail": f"Project {row['project']} · Org {row.get('org_id', 'default-org')}",
        })
    for row in db.rows("SELECT id, created_at, event_type, channel_type, title, status, detail FROM notification_logs ORDER BY created_at DESC LIMIT 30"):
        events.append({
            "id": f"notif-{row['id']}",
            "timestamp": row["created_at"],
            "category": "notification",
            "action": str(row["status"]).upper(),
            "target": f"{row['event_type']} ({row['channel_type']})",
            "actor": "notifier",
            "detail": row.get("detail") or row.get("title") or "",
        })
    for row in vault.list_provider_secrets():
        if row.get("updated_at"):
            events.append({
                "id": f"vault-{row['provider']}",
                "timestamp": row["updated_at"],
                "category": "vault",
                "action": "SECRET_UPDATED",
                "target": row["provider"],
                "actor": row.get("updated_by") or "admin",
                "detail": f"Encrypted credential stored ({row.get('key_hint', '')})",
            })
    events.sort(key=lambda item: str(item.get("timestamp") or ""), reverse=True)
    return events[:max(1, min(limit, 300))]


@app.get("/api/dashboard", dependencies=[Depends(_require_viewer)])
def dashboard_bundle(limit: int = 500) -> dict[str, Any]:
    """Return full dashboard state in a single HTTP round-trip for low-latency UI reruns."""
    return {
        "health": health(),
        "groq": groq_client.get_groq_status(),
        "metrics": gatekeeper.get_metrics(),
        "history": gatekeeper.get_history()[:max(1, int(limit))],
        "forecasts": forecasts(),
        "incidents": incidents()[:200],
        "policies_state": policies(),
        "deployments": deployments(100),
        "memories": memory_log(),
        "kill_switches_state": symbiote.get_kill_switches(),
        "outcomes": gatekeeper.get_outcome_analytics(),
        "gateway_keys": auth.list_gateway_keys(),
        "notif_channels": notifications.list_channels(),
        "notif_logs": notifications.list_logs(50),
        "orgs": db.list_organizations(),
        "analytics_breakdown": gatekeeper.get_advanced_analytics(),
        "learned_rules": db.get_learned_rules(),
        "providers": list_providers(),
        "pricing": pricing.model_cost_summary(),
        "audit_logs": list_audit_logs(100),
    }


@app.get("/api/orgs", dependencies=[Depends(_require_viewer)])
def list_orgs() -> list[dict[str, Any]]:
    return db.list_organizations()


@app.post("/api/orgs", dependencies=[Depends(_require_admin)])
def create_org(body: OrganizationCreate) -> dict[str, Any]:
    try:
        return db.create_organization(body.name, body.slug, body.plan)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/metrics", response_class=PlainTextResponse)
def prometheus_metrics() -> PlainTextResponse:
    """Prometheus text-format telemetry metrics for monitoring scrapers."""
    m = gatekeeper.get_metrics()
    ks = symbiote.get_kill_switches()
    global_active = 1 if ks.get("global_active") else 0
    lines = [
        "# HELP phylax_requests_total Total requests evaluated by Phylax.",
        "# TYPE phylax_requests_total counter",
        f"phylax_requests_total {m['total_requests']}",
        "# HELP phylax_spend_usd_total Cumulative AI spend in USD.",
        "# TYPE phylax_spend_usd_total counter",
        f"phylax_spend_usd_total {m['total_spent_usd']}",
        "# HELP phylax_saved_usd_total Cumulative AI cost saved in USD.",
        "# TYPE phylax_saved_usd_total counter",
        f"phylax_saved_usd_total {m['total_saved_usd']}",
        "# HELP phylax_tokens_saved_total Cumulative prompt tokens trimmed via Hindsight.",
        "# TYPE phylax_tokens_saved_total counter",
        f"phylax_tokens_saved_total {m['total_tokens_saved']}",
        "# HELP phylax_blocked_total Requests blocked by policies, budgets, or loops.",
        "# TYPE phylax_blocked_total counter",
        f"phylax_blocked_total {m['blocked_count']}",
        "# HELP phylax_killed_total Requests halted by persistent kill switches.",
        "# TYPE phylax_killed_total counter",
        f"phylax_killed_total {m['killed_count']}",
        "# HELP phylax_global_kill_switch_active Whether the global kill switch is active (1 or 0).",
        "# TYPE phylax_global_kill_switch_active gauge",
        f"phylax_global_kill_switch_active {global_active}",
    ]
    return PlainTextResponse("\n".join(lines) + "\n", media_type="text/plain; version=0.0.4")


@app.get("/api/secrets", dependencies=[Depends(_require_admin)])
def list_secrets() -> list[dict[str, Any]]:
    return vault.list_provider_secrets()


@app.put("/api/secrets/{provider}")
def put_secret(
    provider: str,
    body: ProviderSecretUpdate,
    user: dict[str, Any] | None = Depends(_require_admin),
) -> dict[str, Any]:
    try:
        return vault.set_provider_secret(
            provider,
            body.api_key,
            updated_by=user["email"] if user else "system",
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.delete("/api/secrets/{provider}", dependencies=[Depends(_require_admin)])
def delete_secret(provider: str) -> dict[str, Any]:
    try:
        removed = vault.delete_provider_secret(provider)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"provider": provider, "deleted": removed}


@app.get("/api/admin/export", dependencies=[Depends(_require_admin)])
def export_governance_snapshot() -> dict[str, Any]:
    return database_export()


def database_export() -> dict[str, Any]:
    return db.export_snapshot()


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
        "kill_switches": symbiote.get_kill_switches(),
        "learned_rules": db.get_learned_rules(),
        "outcomes": gatekeeper.get_outcome_analytics(),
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
