# Phylax · AI Symbiote Control Layer

**Phylax** is a drop-in OpenAI-compatible **AI Symbiote Control Layer** built for the **"AI Agents That Learn Using Hindsight"** hackathon. Any AI agent plugs into Phylax by changing `base_url` to `http://localhost:8000/v1`.

## Symbiote Architecture (3-Stage Pipeline)

Every `/v1/chat/completions` request passes through three disciplined stages:

1. **Stage 1 — Persistent Kill Switches (Hot Path, Sub-10ms):**
   - Stored in SQLite (`kill_switches` table with `scope_type` in `global | agent | model`) so state survives restarts.
   - If the **Global Kill Switch** or a matching **Agent/Model Kill Switch** is active, Phylax halts the request immediately before calling any LLM (`HTTP 503`, `status="KILLED"`, `incident_type="kill_switch_triggered"`, logging estimated `cost_saved_usd`).
2. **Stage 2 — Hindsight-Powered Model Control (`symbiote.py`):**
   - Maintains a lightweight verified-rule cache synced from **Vectorize Hindsight** (`cost-guardian-ops`) whenever an engineer verifies an incident—keeping the hot path sub-10ms without blocking on network calls.
   - **Before Memory (Cold):** Requests run without learned constraints, exposing prompt bloat, runaway loops, or flagship model overspend.
   - **After Memory (Warm):** Phylax actively steers requests BEFORE forwarding:
     - **Context Trimmer:** Strips redundant bloated history turns while keeping the system prompt and latest user message, logging `tokens_saved`.
     - **Minimum-Cost Auto-Router:** Downgrades routine/over-80%-budget requests from flagship models (`gpt-6.3-astra`, `claude-opus-5-5`, `claude-sonnet-5-5`, `gemini-4-hydrogen`) to `gemini-3.5-flash-lite` (or `openai/gpt-oss-20b` for Groq), logging `requested_model`, `routed_model`, and `cost_saved_usd`.
     - **Learned Guardrail Injection:** Prepends the concise Hindsight-verified constraint into the system message so the model stops repeating the prior bug.
   - Emits `x-phylax-actions` (`MEMORY_STEERED`, `TRIMMED`, `ROUTED_LOW_COST`, `KILLED`, or `ALLOWED`) and a `phylax` metadata payload.
3. **Stage 3 — Resilient Groq Execution (`groq_client.py`):**
   - Uses Groq (`openai/gpt-oss-120b` primary, `openai/gpt-oss-20b` low-cost/fallback) with strict `try/except` handling for rate limits, malformed JSON, and tool-calling errors.
   - Powers side-by-side **Without Memory (Stateless Groq)** vs. **With Hindsight Memory (Phylax Symbiote)** diagnosis cards grounded in service names, commit SHAs, and error logs.

## How Hindsight Memory Is Used

Phylax uses the **Vectorize Hindsight** bank `cost-guardian-ops` as verified operational memory:

1. **Incident & Recall:** When a guardrail triggers an incident (e.g., `deployment_cost_spike` on `v2.4`), Hindsight `recall()` and `reflect()` retrieve prior verified remediations and combine them with the current error log for Groq's memory-informed diagnosis.
2. **Human-Verified Retention:** Incidents are **never** automatically retained. Only after an engineer reviews the fix note, selects a policy, and clicks **Verify Fix & Retain in Hindsight** does `retain()` persist the remediation to `cost-guardian-ops` and sync the rule into Phylax's local verified-rule cache (`learned_rules`).
3. **Active Symbiote Steering:** On every subsequent request from that agent/project, Phylax reads the cached Hindsight rule in sub-millisecond time to trim bloated history, inject the learned guardrail, and downgrade flagship models to low-cost tiers.

## Setup

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
# Add GROQ_API_KEY and HINDSIGHT_API_KEY to .env
```

## Two-Terminal + Live Agent Demo

Terminal 1 (FastAPI Symbiote Proxy):
```powershell
.\.venv\Scripts\Activate.ps1
uvicorn proxy:app --reload --port 8000
```

Terminal 2 (Streamlit Control Dashboard):
```powershell
.\.venv\Scripts\Activate.ps1
streamlit run app.py
```

Terminal 3 (Standalone Live Demo Agent):
```powershell
.\.venv\Scripts\Activate.ps1
# 1. Cold bloated run (triggers v2.4 cost spike incident)
python demo_agent.py --mode bloat

# 2. Verify fix in Streamlit UI, then re-run to see Hindsight steering
python demo_agent.py --mode learned

# 3. Start 1 call/sec rogue loop and flip the Kill Switch in Streamlit UI
python demo_agent.py --mode rogue
```

## Connect Any Python/OpenAI Agent in 3 Lines

```python
from openai import OpenAI

client = OpenAI(
    base_url="http://localhost:8000/v1",
    api_key="phylax-symbiote",
    default_headers={"x-guardian-agent-id": "refund-agent", "x-guardian-project": "Support-Bot"},
)
```

## Verification & Deployment

- Run tests: `python -m pytest`
- Compile check: `python -m py_compile *.py`
- Vercel serverless entrypoint: `proxy:app` (stores SQLite in `/tmp/guardian.db` when `VERCEL=1`, with zero `streamlit`/`altair` imports).
