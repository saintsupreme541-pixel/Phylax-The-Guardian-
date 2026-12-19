"""HTML panels for the Guardian dashboard. All service-provided text is escaped."""

from collections import defaultdict
from datetime import datetime
from html import escape
from math import ceil, floor, log10

from guardian_art import icon, logo, shield_wave

GOLD = ("#ffeb89", "#ffae26")
MINT = ("#21ff7a", "#00bc76")
PURPLE = ("#dc89ff", "#7629ff")


def brand() -> str:
    return f"""<div class="guardian-brand">{logo()}<div>
        <strong>Phylax Symbiote</strong><span>AI Control &amp; Cost Guardian</span>
    </div></div>"""


def connection(status: dict) -> str:
    label = status["label"] if status["connected"] else "Hindsight disconnected"
    state = "online" if status["connected"] else "offline"
    return f"""<div class="connection {state}"><i class="lamp"></i>{escape(label)}</div>
        <div class="wave-art">{shield_wave()}<span>Monitor　•　Control　•　Protect</span></div>"""


def _heading(online: bool) -> str:
    stamp = datetime.now().strftime("%b %d, %Y  %I:%M %p").replace(" 0", " ")
    mode = "LIVE" if online else "LOCAL"
    state = "online" if online else "offline"
    return f"""<div class="hero {state}">
        {icon('signal')}
        <div class="hero-copy">
          <h1>Phylax · AI Symbiote Control Layer</h1>
          <div class="tagline">Hindsight Memory Steering &amp; FinOps Kill-Switch Proxy
            <span class="status-text"> &nbsp;•&nbsp; Symbiote Status</span>
            <span class="live"><i class="lamp"></i>{mode}</span>
          </div>
        </div>
        <div class="timestamp" title="Last dashboard refresh, server time">
          {icon('calendar', '#f3faff', '#94bfff')}{stamp}<i class="lamp"></i>
        </div>
    </div>"""


def _metrics(metrics: dict, forecasts: dict, budgets: dict) -> str:
    spent, saved = metrics["total_spent_usd"], metrics["total_saved_usd"]
    count, blocked = metrics["total_requests"], metrics["blocked_count"]
    total_budget = sum(budgets.values())
    hours = str(forecasts.get("Support-Bot", {}).get("hours_until_exhausted", "Safe"))
    forecast = "Safe" if hours.startswith("Safe") else "Exhausted" if "EXHAUSTED" in hours else hours + " left"
    cards = [
        ("blue", icon("coins"), "Total Spent", f"${spent:,.2f}",
         f"{spent / total_budget:.1%}" if total_budget else "—", "Of project budgets", icon("spark")),
        ("teal", icon("pig", *MINT), "Money Saved", f"${saved:,.2f}",
         f"{saved / (spent + saved):.1%}" if spent + saved else "0%", "Of potential spend", icon("pig", *MINT)),
        ("purple", icon("shield", *PURPLE), "Blocked Requests", f"{blocked:,}",
         f"{blocked / count:.1%}" if count else "0%", f"Of {count:,} requests", icon("shield", *PURPLE)),
        ("amber", icon("clock", *GOLD), "Forecasted Spend", forecast,
         "", "Support-Bot time left", icon("hourglass", *GOLD)),
    ]
    html = []
    for theme, glyph, title, value, rate, sub, watermark in cards:
        html.append(f"""<section class="metric {theme}">
          {glyph}<div class="metric-copy">
            <div class="metric-title">{title}</div>
            <div class="metric-value">{escape(value)}</div>
            <div class="metric-rate">{rate}</div>
            <div class="metric-caption">{sub}</div>
          </div><div class="watermark">{watermark}</div>
        </section>""")
    return '<div class="metrics">' + "".join(html) + '</div>'


def money(amount: float) -> str:
    return f"${amount:,.4f}" if 0 < amount < .01 else f"${amount:,.2f}"


def _chart(history: list[dict], group: str, names) -> str:
    by_project = group == "project"
    glyph, title = ("bars", "Spend by Project") if by_project else ("bot", "Spend by AI Agent")
    totals = dict.fromkeys(names, 0.0)
    counts = defaultdict(int)
    for row in history:
        key = row.get(group) or "Unknown"
        totals[key] = totals.get(key, 0.0) + float(row["final_cost_usd"])
        counts[key] += 1
    ranked = sorted(totals.items(), key=lambda item: item[1], reverse=True)
    peak = max(totals.values(), default=0) or 1
    # Choose a round tick interval covering the largest bar in 4–7 steps.
    scale = 10 ** floor(log10(peak / 7))
    tick = next(n * scale for n in (1, 1.5, 2, 2.5, 4, 5, 7.5, 10) if n * scale * 7 >= peak)
    steps = max(4, ceil(peak / tick - 1e-9))
    bars, details = [], []
    for name, value in ranked:
        amount = money(value)
        details.append(f"<tr><td>{escape(name)}</td><td>{counts[name]}</td><td>{amount}</td></tr>")
        if len(bars) < 3:
            width = 100 * value / (steps * tick)
            bars.append(f"""<div class="bar-row" title="{escape(name)} · {amount}">
                <span class="bar-key">{escape(name)}</span>
                <div class="bar-track"><i class="{'long' if width > 86 else ''}" style="width:{width:.5f}%"></i><span>{amount}</span></div>
            </div>""")
    ticks = "".join(f'<span style="left:{100 * i / steps:.3f}%">${tick * i:.5g}</span>' for i in range(steps + 1))
    kind = "Project" if by_project else "AI agent"
    return f"""<section class="panel chart {group}">
      <div class="panel-heading">{icon(glyph)}<h2>{title}</h2>
        <details class="chart-details">
            <summary>View Details <span>→</span></summary>
            <div class="chart-list">
              <table><thead><tr><th>{kind}</th><th>Requests</th><th>Cost</th></tr></thead>
                <tbody>{''.join(details)}</tbody></table>
              <small>Based on the latest {len(history):,} requests</small>
            </div>
        </details>
      </div>
      <div class="plot" style="--tick:{100 / steps:.4f}%">
        <div class="bars">{''.join(bars)}</div>
        <div class="axis">{ticks}</div>
      </div>
    </section>"""


def _feed(history: list[dict], online: bool) -> str:
    rows = []
    for item in history[:12]:
        status = escape(item["status"])
        deploy = escape(item.get("deploy_sha") or item.get("deploy_version") or "—")
        rows.append(f"""<tr>
           <td>{escape(item["provider"])}</td><td>{escape(item["agent_id"])}</td>
           <td title="{deploy}">{deploy}</td><td>{item["tokens"]:,}</td>
           <td title="{escape(item['final_model'])}">{money(item["final_cost_usd"])}</td>
           <td><span class="flag {status}">{status}</span></td>
        </tr>""")
    if not rows:
        rows.append('<tr><td colspan="6" class="no-data">Send normal traffic to see your first request.</td></tr>')
    label = "Live" if online else "Local"
    return f"""<section class="panel feed">
      <div class="panel-heading">{icon('bolt', *GOLD)}<h2>Live Request Feed</h2>
      <span class="feed-state {'online' if online else 'offline'}"><i class="lamp"></i>{label}</span></div>
      <div class="feed-scroll" tabindex="0"><table><thead><tr>
        <th>Provider</th><th>Agent</th><th>Deploy</th><th>Tokens</th><th>Cost</th><th>Status</th>
      </tr></thead><tbody>{''.join(rows)}</tbody></table></div>
    </section>"""


def _incident(item: dict | None, pending: bool) -> str:
    heading = f'<div class="panel-heading">{icon("alert", *GOLD)}<h2>Hindsight Incident Investigation</h2></div>'
    if not item:
        return f"""<section class="panel investigation">{heading}
            <div class="clear-state">{icon('check', *MINT)}<strong>No open incidents</strong>
            <span>Run a simulation to investigate a cost spike or agent loop.</span></div>
        </section>"""
    incident = {
        "runaway_loop": "Runaway Agent Loop",
        "deployment_cost_spike": "Deployment Cost Spike",
        "agent_policy_block": "Agent Policy Block",
        "budget_exceeded": "Budget Exceeded",
        "kill_switch_triggered": "Kill Switch Triggered",
    }.get(item["incident_type"], "Incident")
    recalled = item.get("recalled_memory") or "Looking for previous resolutions…"
    fix = item.get("recommended_fix") or "Review the investigation below."
    action = "Review Step 1 &amp; Verify Fix" if pending else "Verify Fix &amp; Save to Hindsight"
    return f"""<section class="panel investigation">{heading}
      <div class="incident-alert" title="{escape(item['reason'])}">
        {icon('alert', '#ff7783', '#ff304d')}<span><b>Alert</b> · {incident} on {escape(item['agent_id'])}</span>
      </div>
      <div class="finding">{icon('history', *GOLD)}
          <span title="{escape(recalled)}"><b>Recalled Memory</b> · {escape(recalled.split(' | ')[0])}</span></div>
      <div class="finding">{icon('check', *MINT)}
          <span title="{escape(fix)}"><b>Recommended Fix</b> · {escape(fix)}</span></div>
      <a class="review" href="#review-fix" target="_self">{action} <span>✓</span></a>
    </section>"""


def before_after_panel(history: list[dict], learned_rules: list[dict] | None = None) -> str:
    """Render Run 1 (No Memory) vs Run 2 (Hindsight Symbiote Active) comparison cards."""
    warm_runs = [
        row for row in history
        if "MEMORY_STEERED" in str(row.get("phylax_actions", "")) or row.get("guardrail_rule")
    ]
    warm = next(
        (row for row in warm_runs if int(row.get("tokens_saved") or 0) > 0),
        warm_runs[0] if warm_runs else None,
    )
    cold_candidates = [
        row for row in history
        if not row.get("guardrail_rule")
        and "MEMORY_STEERED" not in str(row.get("phylax_actions", ""))
        and row.get("status") != "KILLED"
    ]
    if warm:
        cold = next(
            (r for r in cold_candidates if r.get("agent_id") == warm.get("agent_id")),
            cold_candidates[0] if cold_candidates else None,
        )
    else:
        cold = cold_candidates[0] if cold_candidates else None

    if cold:
        cold_model = escape(str(cold.get("original_model") or "gpt-6.3-astra"))
        cold_tokens = int(cold.get("input_tokens") or 0) + int(cold.get("output_tokens") or 0)
        cold_cost = money(float(cold.get("original_cost_usd") or cold.get("final_cost_usd") or 0))
        cold_status = escape(str(cold.get("status") or "ALLOWED"))
        cold_agent = escape(str(cold.get("agent_id") or "refund-agent"))
        cold_body = (
            f'<div class="sym-row"><span>Agent / Model</span><b>{cold_agent} · {cold_model}</b></div>'
            f'<div class="sym-row"><span>Tokens Sent</span><b>{cold_tokens:,} tokens</b></div>'
            f'<div class="sym-row"><span>Request Cost</span><b class="sym-bad">{cold_cost}</b></div>'
            f'<div class="sym-row"><span>Guardrail</span><span>None (Cold / Stateless)</span></div>'
            f'<div class="sym-row"><span>Status</span><span class="flag {cold_status}">{cold_status}</span></div>'
        )
    else:
        cold_body = '<div class="sym-empty">Run <code>python demo_agent.py --mode bloat</code> or a simulation to capture Run 1 (Cold).</div>'

    if warm:
        req_model = escape(str(warm.get("original_model") or "gpt-6.3-astra"))
        routed_model = escape(str(warm.get("final_model") or "gemini-3.5-flash-lite"))
        tokens_saved = int(warm.get("tokens_saved") or 0)
        final_tokens = int(warm.get("input_tokens") or 0) + int(warm.get("output_tokens") or 0)
        final_cost = money(float(warm.get("final_cost_usd") or 0))
        saved_amt = float(warm.get("saved_usd") or 0)
        orig_amt = float(warm.get("original_cost_usd") or 0)
        pct = f"{(saved_amt / orig_amt * 100):.0f}%" if orig_amt > 0 else "—"
        guardrail = escape(str(warm.get("guardrail_rule") or "Verified Hindsight guardrail active"))
        actions = escape(str(warm.get("phylax_actions") or "MEMORY_STEERED"))
        warm_body = (
            f'<div class="sym-row"><span>Model Downgrade</span><b>{req_model} → {routed_model}</b></div>'
            f'<div class="sym-row"><span>Tokens Trimmed</span><b class="sym-good">-{tokens_saved:,} saved ({final_tokens:,} sent)</b></div>'
            f'<div class="sym-row"><span>Final Cost / Saved</span><b class="sym-good">{final_cost} · Saved {money(saved_amt)} ({pct})</b></div>'
            f'<div class="sym-row"><span>Hindsight Guardrail</span><span class="sym-rule" title="{guardrail}">{guardrail}</span></div>'
            f'<div class="sym-row"><span>x-phylax-actions</span><code>{actions}</code></div>'
        )
    else:
        rule_count = len(learned_rules or [])
        hint = (
            f"{rule_count} verified rule(s) cached — run <code>python demo_agent.py --mode learned</code>."
            if rule_count
            else "Verify an incident to cache a Hindsight rule, then re-run to watch Phylax steer the request."
        )
        warm_body = f'<div class="sym-empty">{hint}</div>'

    return f"""<div class="symbiote-compare">
      <section class="panel compare-card compare-cold">
        <div class="panel-heading">{icon('alert', '#ff8b8b', '#ef4444')}<h2>Run 1 · Before Memory (Cold)</h2></div>
        {cold_body}
      </section>
      <section class="panel compare-card compare-warm">
        <div class="panel-heading">{icon('check', *MINT)}<h2>Run 2 · Hindsight Symbiote Active (Warm)</h2></div>
        {warm_body}
      </section>
    </div>"""


def overview(metrics, forecasts, budgets, history, agents, latest, pending, online):
    return f"""<div class="guardian">
        {_heading(online)}
        {_metrics(metrics, forecasts, budgets)}
        <div class="spend-grid">
          {_chart(history, 'project', budgets)}
          {_chart(history, 'agent_id', agents)}
        </div>
        <div class="activity-grid">
          {_feed(history, online)}
          {_incident(latest, pending)}
        </div>
    </div>"""
