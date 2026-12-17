# AI Agents That Learn Using Hindsight

A live FinOps incident-learning demo for the hackathon. The Streamlit dashboard
can run in direct/local mode or alongside the optional FastAPI proxy.

## Architecture

- **Groq** runs live diagnoses and test prompts with `openai/gpt-oss-120b`,
  falling back to `openai/gpt-oss-20b`.
- **Vectorize Hindsight Cloud** recalls and reflects on the `cost-guardian-ops`
  bank. Verified incident resolutions are retained only after human confirmation.
- **Guardian gatekeeper** enforces budgets, trace-loop limits, policies, and
  deployment cost spikes.
- **Streamlit** provides the KPI dashboard, request feed, incident comparison,
  verification workflow, and learning log.

## Setup

```powershell
py -m venv .venv
.\\.venv\\Scripts\\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
# Add GROQ_API_KEY and HINDSIGHT_API_KEY to .env
streamlit run app.py
```

Optional proxy:

```powershell
uvicorn proxy:app --reload
```

Set `GUARDIAN_API_URL=http://localhost:8000` to use the proxy dashboard.

## How Hindsight Memory Is Used

The Guardian uses the Hindsight bank `cost-guardian-ops` as verified operational
memory. On an incident, Hindsight recalls matching resolutions and reflects on
the alert; those outputs are passed with the current error log to Groq for a
memory-informed diagnosis. An alert is never automatically retained. Only after
an operator edits the fix note, chooses a policy, and clicks
**Verify Fix & Retain in Hindsight** does `retain()` store the verified
remediation. Later incidents can recall and reflect on that verified fix.

## Two-terminal demo startup

Terminal 1:

```powershell
cd "C:\Users\v.swaroop\Downloads\ai cost gurdian"
.\\.venv\\Scripts\\Activate.ps1
uvicorn proxy:app --reload --port 8000
```

Terminal 2:

```powershell
cd "C:\Users\v.swaroop\Downloads\ai cost gurdian"
.\\.venv\\Scripts\\Activate.ps1
streamlit run app.py
```

## Hindsight + Groq flow

1. A guardrail creates an incident.
2. Hindsight recalls verified guidance and reflects on the incident.
3. Groq produces a stateless diagnosis and a separate memory-informed diagnosis.
4. A human edits the fix and policy, then clicks **Verify Fix & Retain in Hindsight**.
5. Only that verified resolution is retained.

### Two-step learning curve

Start the FastAPI proxy and Streamlit, then select **🧠 2-step learning curve**
under **Simulation controls**. The first deployment (`a4f91e`) opens a review
form at the top of the dashboard. Take as long as you need to edit the note.
The simulation offers **NORMAL** and **DOWNGRADE** so the agent can reach the
second deployment.

Click **Verify Fix & Retain in Hindsight**. When Hindsight Cloud confirms
the save, Streamlit immediately sends the second deployment (`b7d2c1`).
Check **Incident investigation** for the memory-assisted diagnosis. If the
save fails, the first incident stays open for another attempt. **Dismiss and
end simulation** cancels the run without sending the second request.

Without credentials or when services are unreachable, the app displays clear
local fallbacks and continues running.

## Environment

See `.env.example` for `GROQ_API_KEY`, `HINDSIGHT_API_KEY`,
`HINDSIGHT_BASE_URL`, and optional proxy/provider settings.
