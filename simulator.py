"""HTTP traffic and failure-scenario generator for the running Guardian proxy."""

from __future__ import annotations

import argparse
import random
import uuid
from typing import Any

import requests

BASE_URL = "http://localhost:8000"
PROFILES = [
    {
        "project": "Support-Bot", "agent_id": "refund-agent", "provider": "OpenAI",
        "model": "gpt-6.3-astra", "deploy_version": "v2.3",
        "users": ["rahul@company.com", "priya@company.com"],
    },
    {
        "project": "Marketing-AI", "agent_id": "writer-agent", "provider": "Anthropic",
        "model": "claude-sonnet-5-5", "deploy_version": "v2.0",
        "users": ["ananya@company.com", "vikram@company.com"],
    },
    {
        "project": "Code-Helper", "agent_id": "code-agent", "provider": "Gemini",
        "model": "gemini-4-hydrogen", "deploy_version": "v1.1",
        "users": ["arjun@company.com", "sneha@company.com"],
    },
]


def _new_trace(prefix: str = "run") -> str:
    return f"{prefix}_{uuid.uuid4().hex[:8]}"


def _request(profile: dict, trace_id: str, input_tokens: int, output_tokens: int, prompt: str) -> dict:
    return {
        **profile,
        "trace_id": trace_id,
        "guardian_input_tokens": input_tokens,
        "guardian_output_tokens": output_tokens,
        "commit_sha": profile.get("commit_sha", profile.get("deploy_sha", "3c91ad")),
        "commit_msg": profile.get("commit_msg", "Routine agent prompt update"),
        "error_log": profile.get("error_log", "No application error; request completed normally."),
        "service_name": profile.get("service_name", profile["project"]),
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": output_tokens,
    }


def generate_normal_requests(count: int = 5) -> list[dict]:
    requests_out = []
    for _ in range(count):
        profile = random.choice(PROFILES)
        requests_out.append(_request(
            profile, _new_trace("normal"), random.randint(800, 2400),
            random.randint(200, 700), "Summarize the latest customer request and suggest a concise response.",
        ))
    return requests_out


def generate_runaway_loop(steps: int = 8) -> list[dict]:
    profile = PROFILES[0]
    trace = _new_trace("loop")
    return [
        _request(profile, trace, 4800 + step * 400, 800,
                 "Retry the same refund lookup with the identical tool payload.")
        for step in range(steps)
    ]


def generate_bad_deploy(count: int = 5) -> list[dict]:
    profile = dict(PROFILES[0])
    sha = f"bad-deploy-{uuid.uuid4().hex[:8]}"
    profile["deploy_sha"] = sha
    profile["deploy_version"] = sha
    return [
        _request(profile, _new_trace("deploy"), random.randint(11000, 14000), 2200,
                 "Review the full conversation history and prepare a customer refund decision.")
        for _ in range(count)
    ]


def generate_budget_burst(count: int = 20) -> list[dict]:
    profile = {
        "project": "Marketing-AI", "agent_id": "writer-agent", "provider": "Anthropic",
        "model": "claude-opus-5-5", "deploy_version": "v2.0",
        "users": ["ananya@company.com"],
    }
    return [
        _request(profile, _new_trace("burst"), 150000, 20000,
                 "Draft a complete campaign proposal using the supplied brand research.")
        for _ in range(count)
    ]


def generate_policy_test_request(agent_id: str = "refund-agent") -> dict:
    return _request(
        PROFILES[0], _new_trace("policy"), 1200, 300,
        "Check whether this agent's configured policy is active.",
    ) | {"agent_id": agent_id}


def generate_learning_curve_scenarios(run_id: str | None = None) -> list[dict]:
    """Pair the two traces so an open first incident can resume after a reload."""
    run_id = run_id or uuid.uuid4().hex
    profile = dict(PROFILES[0])
    profile.update({
        "project": "Support-Bot",
        "agent_id": "refund-agent",
        "deploy_version": "v2.4-buggy",
        "deploy_sha": "a4f91e",
        "commit_sha": "a4f91e",
        "commit_msg": "Enable full support prompt history",
        "service_name": "support_prompt",
        "error_log": "PromptTokenOverflow: full_history_enabled=True in support_prompt.py:114 (commit a4f91e)",
    })
    buggy = _request(profile, f"learn-v24_{run_id}", 18000, 2600,
                     "Answer a complex support ticket using the full conversation history.")
    regression_profile = dict(profile)
    regression_profile.update({
        "deploy_version": "v2.5-regression",
        "deploy_sha": "b7d2c1",
        "commit_sha": "b7d2c1",
        "commit_msg": "Reintroduce full support prompt history",
        "error_log": "PromptTokenOverflow: full_history_enabled=True in support_prompt.py:118 (commit b7d2c1)",
    })
    regression = _request(regression_profile, f"learn-v25_{run_id}", 17500, 2500,
                          "Resolve the support ticket with the complete prior conversation.")
    return [buggy, regression]


def is_learning_start(incident: dict) -> bool:
    """Identify the paused simulation, even alongside other open incidents."""
    prefix, _, run_id = incident.get("trace_id", "").partition("_")
    return (
        prefix == "learn-v24" and len(run_id) == 32
        and incident.get("project") == "Support-Bot"
        and incident.get("agent_id") == "refund-agent"
        and incident.get("deploy_sha") == "a4f91e"
        and incident.get("incident_type") == "deployment_cost_spike"
    )


def learning_followup(incident: dict, verification: dict) -> dict:
    """Release the paired request only for this incident's confirmed Cloud write."""
    if not (
        is_learning_start(incident)
        and verification.get("incident_id") == incident["id"]
        and verification.get("status") == "VERIFIED"
        and verification.get("saved") is True
        and verification.get("stored_in") == "Vectorize Hindsight"
    ):
        raise ValueError("Hindsight Cloud retention was not confirmed. Step 2 was not sent.")
    run_id = incident["trace_id"].split("_", 1)[1]
    return generate_learning_curve_scenarios(run_id)[1]


def _headers(request: dict) -> dict[str, str]:
    return {
        "x-guardian-project": request["project"],
        "x-guardian-agent-id": request["agent_id"],
        "x-guardian-trace-id": request["trace_id"],
        "x-guardian-user-id": random.choice(request.get("users", ["simulator"])),
        "x-guardian-deploy-sha": request.get("deploy_sha", request.get("deploy_version", "")),
    }


def send_request(request: dict, base_url: str = BASE_URL) -> dict[str, Any]:
    """Send one simulated chat completion over HTTP to the enforcement proxy."""
    excluded = {"project", "agent_id", "trace_id", "deploy_version", "deploy_sha",
                "provider", "users", "user", "input_tokens", "output_tokens"}
    payload = {key: value for key, value in request.items() if key not in excluded}
    try:
        response = requests.post(
            f"{base_url}/v1/chat/completions",
            headers=_headers(request),
            json=payload,
            timeout=35,
        )
    except requests.RequestException as exc:
        return {"error": str(exc), "status_code": None, "request": request}
    try:
        response_data = response.json()
    except ValueError:
        response_data = {"error": response.text}
    data: dict = response_data if isinstance(response_data, dict) else {"error": response.text}
    guardian_value = data.get("guardian", {})
    guardian = guardian_value if isinstance(guardian_value, dict) else {}
    return {
        "status_code": response.status_code,
        "guardian_status": response.headers.get("x-guardian-status", guardian.get("status", "UNKNOWN")),
        "model": response.headers.get("x-guardian-model", data.get("model", "")),
        "data": data,
        "request": request,
    }


def send_learning_step(request: dict, base_url: str = BASE_URL) -> dict:
    """Register only the deployment that is about to run."""
    response = requests.post(
        f"{base_url}/webhooks/deploy",
        json={
            "project": request["project"],
            "deploy_sha": request["deploy_sha"],
            "commit_message": request["commit_msg"],
            "author": "simulator",
        },
        timeout=5,
    )
    response.raise_for_status()
    result = send_request(request, base_url)
    if result.get("error"):
        raise requests.RequestException(result["error"])
    if result["status_code"] != 200 or result["guardian_status"] != "FLAGGED":
        raise ValueError(
            f"Deployment {request['deploy_sha']} returned {result['guardian_status']} "
            f"(HTTP {result['status_code']}). Check the agent policy, budget and cost baseline."
        )
    return result


def run_scenario(name: str, base_url: str = BASE_URL) -> list[dict[str, Any]]:
    if name == "normal":
        generated = generate_normal_requests(5)
    elif name == "runaway_loop":
        generated = generate_runaway_loop()
    elif name == "bad_deploy":
        generated = generate_bad_deploy()
        first = generated[0]
        try:
            response = requests.post(
                f"{base_url}/webhooks/deploy",
                json={
                    "project": first["project"],
                    "deploy_sha": first["deploy_sha"],
                    "commit_message": "Introduce expanded prompt context (simulated regression)",
                    "author": "simulator",
                },
                timeout=5,
            )
            response.raise_for_status()
        except requests.RequestException as exc:
            return [{"error": f"Deployment webhook failed: {exc}"}]
    elif name == "budget_burst":
        generated = generate_budget_burst()
    elif name == "policy_test":
        generated = [generate_policy_test_request()]
    elif name == "learning_curve":
        # Streamlit submits the second step from the verification callback.
        return [send_learning_step(generate_learning_curve_scenarios()[0], base_url)]
    else:
        raise ValueError(f"Unknown scenario {name!r}")
    return [send_request(request, base_url) for request in generated]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Send demo traffic through the Guardian proxy.")
    parser.add_argument("scenario", choices=["normal", "runaway_loop", "bad_deploy", "budget_burst", "policy_test", "learning_curve"])
    args = parser.parse_args()
    for result in run_scenario(args.scenario):
        print(
            result.get("status_code", "ERR"),
            result.get("guardian_status", ""),
            result.get("model", ""),
            result.get("error", ""),
        )
    if args.scenario == "learning_curve":
        print("Step 1 submitted. Open Streamlit to verify the fix and start step 2.")
