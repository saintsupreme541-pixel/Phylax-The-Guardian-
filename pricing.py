"""Central model pricing and provider routing for cost estimates."""

from __future__ import annotations

from typing import Any


PRICING_PER_MILLION: dict[str, dict[str, Any]] = {
    "gpt-6.3-astra": {"provider": "OpenAI", "input": 2.50, "output": 15.00},
    "gpt-6-luna": {"provider": "OpenAI", "input": 1.25, "output": 7.50},
    "claude-opus-5-5": {"provider": "Anthropic", "input": 5.00, "output": 25.00},
    "claude-sonnet-5-5": {"provider": "Anthropic", "input": 3.00, "output": 15.00},
    "claude-haiku-5-5": {"provider": "Anthropic", "input": 1.00, "output": 5.00},
    "gemini-4-hydrogen": {"provider": "Gemini", "input": 1.25, "output": 5.00},
    "gemini-3.5-flash-lite": {"provider": "Gemini", "input": 0.10, "output": 0.40},
    "openai/gpt-oss-120b": {"provider": "Groq", "input": 0.33, "output": 0.71},
    "openai/gpt-oss-20b": {"provider": "Groq", "input": 0.33, "output": 0.71},
}

DOWNGRADE_MAP = {
    "gpt-6.3-astra": ("gpt-6-luna", "gemini-3.5-flash-lite"),
    "gpt-6-luna": ("gemini-3.5-flash-lite",),
    "claude-opus-5-5": ("claude-haiku-5-5",),
    "claude-sonnet-5-5": ("claude-haiku-5-5",),
    "claude-haiku-5-5": ("gemini-3.5-flash-lite",),
    "gemini-4-hydrogen": ("gemini-3.5-flash-lite",),
    "gemini-3.5-flash-lite": (),
}


def provider_for(model: str, explicit: str | None = None) -> str:
    if model in PRICING_PER_MILLION:
        return str(PRICING_PER_MILLION[model]["provider"])
    if explicit:
        normalized = explicit.strip().lower()
        return {"openai": "OpenAI", "anthropic": "Anthropic", "gemini": "Gemini",
                "google": "Gemini"}.get(normalized, explicit)
    if model.startswith("claude-"):
        return "Anthropic"
    if model.startswith("gemini-"):
        return "Gemini"
    return "OpenAI"


def calculate_cost(model: str, input_tokens: int, output_tokens: int) -> float:
    """Return exact USD cost from configured per-million-token rates."""
    pricing = PRICING_PER_MILLION.get(model)
    if pricing is None:
        raise ValueError(f"No pricing configured for model {model!r}")
    return round(
        (max(0, int(input_tokens)) * pricing["input"]
         + max(0, int(output_tokens)) * pricing["output"]) / 1_000_000,
        8,
    )


def downgrade_model(model: str, input_tokens: int, output_tokens: int, budget_remaining: float) -> str:
    """Choose the cheapest configured supported fallback within the remaining budget."""
    options = DOWNGRADE_MAP.get(model, ())
    candidates = [(model_name, calculate_cost(model_name, input_tokens, output_tokens))
                  for model_name in options]
    affordable = [item for item in candidates if item[1] <= max(0.0, budget_remaining)]
    if affordable:
        return min(affordable, key=lambda item: item[1])[0]
    if candidates:
        return min(candidates, key=lambda item: item[1])[0]
    return model


def model_cost_summary() -> dict[str, dict[str, Any]]:
    return {name: dict(value) for name, value in PRICING_PER_MILLION.items()}
