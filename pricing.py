"""Central model pricing and provider routing for cost estimates."""

from __future__ import annotations

from typing import Any


PRICING_PER_MILLION: dict[str, dict[str, Any]] = {
    "gpt-6.3-astra": {"provider": "OpenAI", "input": 2.50, "cached_input": 0.625, "output": 15.00},
    "gpt-6-luna": {"provider": "OpenAI", "input": 1.25, "cached_input": 0.3125, "output": 7.50},
    "gpt-4o": {"provider": "OpenAI", "input": 2.50, "cached_input": 1.25, "output": 10.00},
    "gpt-4o-mini": {"provider": "OpenAI", "input": 0.15, "cached_input": 0.075, "output": 0.60},
    "claude-opus-5-5": {"provider": "Anthropic", "input": 5.00, "cached_input": 0.50, "output": 25.00},
    "claude-sonnet-5-5": {"provider": "Anthropic", "input": 3.00, "cached_input": 0.30, "output": 15.00},
    "claude-haiku-5-5": {"provider": "Anthropic", "input": 1.00, "cached_input": 0.10, "output": 5.00},
    "claude-3-5-sonnet": {"provider": "Anthropic", "input": 3.00, "cached_input": 0.30, "output": 15.00},
    "claude-3-5-haiku": {"provider": "Anthropic", "input": 0.80, "cached_input": 0.08, "output": 4.00},
    "gemini-4-hydrogen": {"provider": "Gemini", "input": 1.25, "cached_input": 0.3125, "output": 5.00},
    "gemini-3.5-flash-lite": {"provider": "Gemini", "input": 0.10, "cached_input": 0.025, "output": 0.40},
    "gemini-2.5-pro": {"provider": "Gemini", "input": 1.25, "cached_input": 0.3125, "output": 10.00},
    "gemini-2.5-flash": {"provider": "Gemini", "input": 0.15, "cached_input": 0.0375, "output": 0.60},
    "openai/gpt-oss-120b": {"provider": "Groq", "input": 0.33, "cached_input": 0.165, "output": 0.71},
    "openai/gpt-oss-20b": {"provider": "Groq", "input": 0.08, "cached_input": 0.04, "output": 0.20},
    "llama-3.3-70b-versatile": {"provider": "Groq", "input": 0.59, "cached_input": 0.295, "output": 0.79},
    "ollama/llama3.2": {"provider": "Ollama", "input": 0.0, "cached_input": 0.0, "output": 0.0},
    "text-embedding-3-small": {"provider": "OpenAI", "input": 0.02, "cached_input": 0.02, "output": 0.0},
    "text-embedding-3-large": {"provider": "OpenAI", "input": 0.13, "cached_input": 0.13, "output": 0.0},
    "gemini-embedding-001": {"provider": "Gemini", "input": 0.15, "cached_input": 0.15, "output": 0.0},
    "ollama/nomic-embed-text": {"provider": "Ollama", "input": 0.0, "cached_input": 0.0, "output": 0.0},
}

DOWNGRADE_MAP = {
    "gpt-6.3-astra": ("gpt-6-luna", "gemini-3.5-flash-lite"),
    "gpt-6-luna": ("gemini-3.5-flash-lite",),
    "gpt-4o": ("gpt-4o-mini", "gemini-3.5-flash-lite"),
    "gpt-4o-mini": ("gemini-3.5-flash-lite",),
    "claude-opus-5-5": ("claude-haiku-5-5",),
    "claude-sonnet-5-5": ("claude-haiku-5-5",),
    "claude-haiku-5-5": ("gemini-3.5-flash-lite",),
    "claude-3-5-sonnet": ("claude-3-5-haiku", "gemini-3.5-flash-lite"),
    "claude-3-5-haiku": ("gemini-3.5-flash-lite",),
    "gemini-4-hydrogen": ("gemini-3.5-flash-lite",),
    "gemini-2.5-pro": ("gemini-2.5-flash", "gemini-3.5-flash-lite"),
    "gemini-2.5-flash": ("gemini-3.5-flash-lite",),
    "gemini-3.5-flash-lite": (),
    "openai/gpt-oss-120b": ("openai/gpt-oss-20b",),
    "openai/gpt-oss-20b": (),
    "llama-3.3-70b-versatile": ("openai/gpt-oss-20b",),
}

DEFAULT_UNKNOWN_PRICING = {"provider": "OpenAI", "input": 1.25, "cached_input": 0.3125, "output": 5.00}
OLLAMA_PRICING = {"provider": "Ollama", "input": 0.0, "cached_input": 0.0, "output": 0.0}


def provider_for(model: str, explicit: str | None = None) -> str:
    if model in PRICING_PER_MILLION:
        return str(PRICING_PER_MILLION[model]["provider"])
    if explicit:
        normalized = explicit.strip().lower()
        return {
            "openai": "OpenAI",
            "anthropic": "Anthropic",
            "gemini": "Gemini",
            "google": "Gemini",
            "groq": "Groq",
            "ollama": "Ollama",
        }.get(normalized, explicit)
    if model.startswith("ollama/") or model.startswith("ollama:"):
        return "Ollama"
    if model.startswith("claude-"):
        return "Anthropic"
    if model.startswith("gemini-"):
        return "Gemini"
    if model.startswith("openai/gpt-oss") or model.startswith("llama-3"):
        return "Groq"
    return "OpenAI"


def _pricing_for(model: str) -> dict[str, Any]:
    if model in PRICING_PER_MILLION:
        return PRICING_PER_MILLION[model]
    if model.startswith("ollama/") or model.startswith("ollama:"):
        return OLLAMA_PRICING
    return DEFAULT_UNKNOWN_PRICING


def calculate_cost(
    model: str,
    input_tokens: int,
    output_tokens: int,
    cached_tokens: int = 0,
) -> float:
    """Return exact USD cost from configured per-million-token rates including prompt cache discounts."""
    pricing = _pricing_for(model)
    total_input = max(0, int(input_tokens))
    billable_cached = min(max(0, int(cached_tokens)), total_input)
    uncached_input = total_input - billable_cached
    cached_rate = float(pricing.get("cached_input", pricing["input"]))
    return round(
        (
            uncached_input * float(pricing["input"])
            + billable_cached * cached_rate
            + max(0, int(output_tokens)) * float(pricing["output"])
        )
        / 1_000_000,
        8,
    )


def downgrade_model(
    model: str,
    input_tokens: int,
    output_tokens: int,
    budget_remaining: float,
    cached_tokens: int = 0,
) -> str:
    """Choose the cheapest configured supported fallback within the remaining budget."""
    options = DOWNGRADE_MAP.get(model, ())
    candidates = [
        (model_name, calculate_cost(model_name, input_tokens, output_tokens, cached_tokens=cached_tokens))
        for model_name in options
    ]
    affordable = [item for item in candidates if item[1] <= max(0.0, budget_remaining)]
    if affordable:
        return min(affordable, key=lambda item: item[1])[0]
    if candidates:
        return min(candidates, key=lambda item: item[1])[0]
    return model


def model_cost_summary() -> dict[str, dict[str, Any]]:
    return {name: dict(value) for name, value in PRICING_PER_MILLION.items()}
