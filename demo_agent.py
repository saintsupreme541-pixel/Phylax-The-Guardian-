"""Standalone live demo AI agent demonstrating Phylax Symbiote in action.

Usage:
    python demo_agent.py --mode bloat
    python demo_agent.py --mode learned
    python demo_agent.py --mode rogue
"""

from __future__ import annotations

import argparse
import sys
import time
import uuid
from typing import Any

import requests

DEFAULT_BASE_URL = "http://localhost:8000"


def _bloated_messages() -> list[dict[str, str]]:
    """Build a realistic v2.4 bloated support ticket dump (system + redundant history + latest query)."""
    messages: list[dict[str, str]] = [
        {
            "role": "system",
            "content": (
                "You are refund-agent for Support-Bot. Review customer refund requests accurately "
                "and keep responses concise."
            ),
        }
    ]
    for idx in range(1, 13):
        messages.append({
            "role": "user",
            "content": (
                f"[Historical Ticket Dump #{idx}] Order #ORD-99{idx:02d} | Customer thread replay: "
                "Customer asked about shipping delay, carrier scan log, warehouse dispatch notes, "
                "and duplicate invoice metadata attached from full_history_enabled=True in support_prompt.py. "
                + ("Additional verbose CRM audit trail payload. " * 20)
            ),
        })
        messages.append({
            "role": "assistant",
            "content": (
                f"[Historical Assistant Turn #{idx}] Checked order #ORD-99{idx:02d}; no action required. "
                + ("Cached diagnostic trace state preserved. " * 12)
            ),
        })
    messages.append({
        "role": "user",
        "content": "Customer asks: Order #ORD-4821 arrived damaged ($42.00). Should I issue a standard refund?",
    })
    return messages


def _register_deploy(base_url: str, project: str, deploy_sha: str, commit_msg: str) -> None:
    try:
        requests.post(
            f"{base_url}/webhooks/deploy",
            json={
                "project": project,
                "deploy_sha": deploy_sha,
                "commit_message": commit_msg,
                "author": "ci-release-bot",
            },
            timeout=3,
        )
    except requests.RequestException:
        pass


def _send_completion(
    base_url: str,
    *,
    project: str,
    agent_id: str,
    trace_id: str,
    deploy_sha: str,
    messages: list[dict[str, str]],
    model: str = "gpt-6.3-astra",
    input_tokens: int | None = None,
    output_tokens: int = 1800,
) -> tuple[int, dict[str, str], dict[str, Any]]:
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "max_tokens": output_tokens,
        "commit_sha": deploy_sha,
        "commit_msg": "Enable full_history_enabled=True in support_prompt.py",
        "service_name": "support_prompt",
        "error_log": f"PromptTokenOverflow: full_history_enabled=True in support_prompt.py:114 ({deploy_sha})",
    }
    if input_tokens is not None:
        payload["guardian_input_tokens"] = input_tokens
        payload["guardian_output_tokens"] = output_tokens

    resp = requests.post(
        f"{base_url}/v1/chat/completions",
        headers={
            "x-guardian-project": project,
            "x-guardian-agent-id": agent_id,
            "x-guardian-trace-id": trace_id,
            "x-guardian-user-id": "demo-customer@acme.com",
            "x-guardian-deploy-sha": deploy_sha,
        },
        json=payload,
        timeout=30,
    )
    try:
        data = resp.json()
    except ValueError:
        data = {"raw": resp.text}
    return resp.status_code, dict(resp.headers), data


def run_bloat(base_url: str, project: str, agent_id: str) -> int:
    print(f"[Phylax Demo] Mode=bloat | agent={agent_id} | deploy=v2.4 | model=gpt-6.3-astra")
    _register_deploy(base_url, project, "v2.4", "Enable full support prompt history (v2.4)")
    messages = _bloated_messages()
    status_code, headers, data = _send_completion(
        base_url,
        project=project,
        agent_id=agent_id,
        trace_id=f"demo-bloat-{uuid.uuid4().hex[:8]}",
        deploy_sha="v2.4",
        messages=messages,
        model="gpt-6.3-astra",
        input_tokens=18000,
        output_tokens=2400,
    )
    phylax = data.get("phylax", {})
    print(f"  HTTP Status       : {status_code}")
    print(f"  Phylax Decision   : {headers.get('x-guardian-status', phylax.get('status', 'UNKNOWN'))}")
    print(f"  x-phylax-actions  : {headers.get('x-phylax-actions', 'ALLOWED')}")
    print(f"  Model             : {phylax.get('requested_model', 'gpt-6.3-astra')} -> {phylax.get('routed_model', 'gpt-6.3-astra')}")
    print(f"  Input Tokens      : {phylax.get('tokens_before', 18000):,} -> {phylax.get('tokens_after', 18000):,}")
    print(f"  Estimated Cost    : ${float(phylax.get('final_cost_usd', 0)):.6f}")
    if status_code == 200:
        print("\nNext step: Open the Phylax dashboard, verify the incident fix, then run:")
        print("  python demo_agent.py --mode learned")
        return 0
    print(f"  Response          : {data.get('error', data)}")
    return 1


def run_learned(base_url: str, project: str, agent_id: str) -> int:
    print(f"[Phylax Demo] Mode=learned | agent={agent_id} | sending bloated v2.4 prompt -> gpt-6.3-astra")
    messages = _bloated_messages()
    status_code, headers, data = _send_completion(
        base_url,
        project=project,
        agent_id=agent_id,
        trace_id=f"demo-learned-{uuid.uuid4().hex[:8]}",
        deploy_sha="v2.4-learned",
        messages=messages,
        model="gpt-6.3-astra",
        input_tokens=18000,
        output_tokens=2400,
    )
    phylax = data.get("phylax", {})
    orig_cost = float(phylax.get("original_cost_usd", 0))
    final_cost = float(phylax.get("final_cost_usd", 0))
    saved_cost = float(phylax.get("cost_saved_usd", 0))
    pct = (saved_cost / orig_cost * 100) if orig_cost > 0 else 0.0
    print(f"  HTTP Status       : {status_code}")
    print(f"  x-phylax-actions  : {headers.get('x-phylax-actions', 'NONE')}")
    print(f"  Memory Mode       : {phylax.get('mode', 'COLD')}")
    print(f"  Model Downgrade   : {phylax.get('requested_model')} -> {phylax.get('routed_model')}")
    print(f"  Tokens Trimmed    : -{int(phylax.get('tokens_saved', 0)):,} ({phylax.get('tokens_before', 0):,} -> {phylax.get('tokens_after', 0):,})")
    print(f"  Guardrail Injected: {phylax.get('guardrail_injected')}")
    print(f"  Cost Slashed      : ${orig_cost:.6f} -> ${final_cost:.6f} (Saved ${saved_cost:.6f} / {pct:.1f}%)")
    return 0 if status_code == 200 else 1


def run_rogue(base_url: str, project: str, agent_id: str, max_calls: int) -> int:
    print(f"[Phylax Demo] Mode=rogue | agent={agent_id} | 1 call/sec runaway loop (flip Kill Switch in UI!)")
    for step in range(1, max_calls + 1):
        status_code, headers, data = _send_completion(
            base_url,
            project=project,
            agent_id=agent_id,
            trace_id=f"demo-rogue-{step}-{uuid.uuid4().hex[:6]}",
            deploy_sha="v2.4-rogue",
            messages=[{"role": "user", "content": f"Rogue retry #{step}: re-issue refund lookup for #ORD-4821."}],
            model="gpt-6.3-astra",
            input_tokens=4500,
            output_tokens=600,
        )
        phylax = data.get("phylax", {})
        actions = headers.get("x-phylax-actions", "")
        if status_code == 503 or "KILLED" in actions or phylax.get("status") == "KILLED":
            saved = float(phylax.get("cost_saved_usd", 0))
            print(
                f"\n[STOPPED DEAD @ call #{step}] HTTP {status_code} | x-phylax-actions={actions} | "
                f"cost_saved_usd=${saved:.6f}"
            )
            print(f"  Reason: {data.get('error', {}).get('message', 'Kill switch active')}")
            return 0
        print(
            f"  [call #{step:02d}] HTTP {status_code} | status={headers.get('x-guardian-status')} | "
            f"actions={actions} | model={headers.get('x-guardian-model')} | cost=${headers.get('x-guardian-cost-usd', '0')}"
        )
        time.sleep(1.0)
    print(f"\nCompleted {max_calls} calls without kill switch activation.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Phylax AI Symbiote live demo agent")
    parser.add_argument(
        "--mode",
        choices=["bloat", "learned", "rogue"],
        default="bloat",
        help="Demo mode: bloat (Cold Run 1), learned (Warm Run 2), or rogue (1 call/sec loop).",
    )
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL, help="Phylax proxy base URL")
    parser.add_argument("--project", default="Support-Bot", help="Project name header")
    parser.add_argument("--agent-id", default="refund-agent", help="Agent ID header")
    parser.add_argument("--max-calls", type=int, default=30, help="Max calls for --mode rogue")
    args = parser.parse_args()

    base_url = args.base_url.rstrip("/")
    try:
        if args.mode == "bloat":
            return run_bloat(base_url, args.project, args.agent_id)
        if args.mode == "learned":
            return run_learned(base_url, args.project, args.agent_id)
        return run_rogue(base_url, args.project, args.agent_id, args.max_calls)
    except requests.RequestException as exc:
        print(f"Error reaching Phylax proxy at {base_url}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
