"""Auto-selection of the best model for a task.

Given an agent's discovered models and task metadata (type + complexity),
picks the optimal model. Core principles:

1. **Free first**: models with completion_per_mt == 0 are always preferred
   if they meet the capability threshold for the task.
2. **Capability matching**: task type determines which capability matters:
   - planning → reasoning + tool_use (needs to think and orchestrate)
   - coding → code_quality (needs to write good code)
   - research → reasoning (needs to synthesize information)
   - simple → cheapest (anything works)
3. **Complexity gates**: higher complexity requires higher capability scores.
   If no model meets the gate, the best available is used (no hard reject).
4. **Cost/benefit tiebreaker**: among models that meet the gate, pick the
   one with the best cost_benefit (capability / price).
"""

from __future__ import annotations

from .agents import AgentDef, ModelInfo

# -- task types and their capability weights ----------------------------------

_TASK_WEIGHTS: dict[str, dict[str, float]] = {
    "planning":  {"reasoning": 0.5, "tool_use": 0.3, "code_quality": 0.2},
    "coding":    {"code_quality": 0.6, "reasoning": 0.2, "tool_use": 0.2},
    "research":  {"reasoning": 0.6, "tool_use": 0.2, "code_quality": 0.2},
    "debug":     {"code_quality": 0.4, "tool_use": 0.4, "reasoning": 0.2},
    "simple":    {"code_quality": 0.33, "reasoning": 0.33, "tool_use": 0.34},
}

# Minimum capability score required per complexity level.
# If a model's weighted score is below this, it's deprioritized (not excluded).
_COMPLEXITY_GATE: dict[str, float] = {
    "low": 2.0,
    "medium": 3.0,
    "high": 3.8,
}

_DEFAULT_COMPLEXITY = "medium"
_DEFAULT_TASK_TYPE = "simple"


def _weighted_score(model: ModelInfo, weights: dict[str, float]) -> float:
    """Compute weighted capability score (0-5) for a model."""
    caps = model.capabilities or {}
    total = 0.0
    weight_sum = 0.0
    for cap, weight in weights.items():
        val = caps.get(cap)
        if val is not None:
            total += val * weight
            weight_sum += weight
    if weight_sum == 0:
        return 0.0
    return total / weight_sum


def _is_free(model: ModelInfo) -> bool:
    """True if the model has zero completion pricing."""
    pricing = model.pricing or {}
    return (pricing.get("completion_per_mt", 1) == 0)


def select_model(
    agent: AgentDef,
    task_type: str | None = None,
    complexity: str | None = None,
) -> str | None:
    """Select the best model for a task.

    Returns the model slug, or None if the agent has no models
    (in which case the caller should use the agent's default).
    """
    models = agent.models
    if not models:
        return None

    tt = (task_type or _DEFAULT_TASK_TYPE).lower()
    cx = (complexity or _DEFAULT_COMPLEXITY).lower()
    weights = _TASK_WEIGHTS.get(tt, _TASK_WEIGHTS[_DEFAULT_TASK_TYPE])
    gate = _COMPLEXITY_GATE.get(cx, _COMPLEXITY_GATE[_DEFAULT_COMPLEXITY])

    # Score every model
    scored = []
    for slug, model in models.items():
        if slug == "DEFAULT/unknown":
            continue
        score = _weighted_score(model, weights)
        is_free = _is_free(model)
        meets_gate = score >= gate
        comp_price = (model.pricing or {}).get("completion_per_mt", 0)
        cost_benefit = model.cost_benefit or 0
        scored.append({
            "slug": slug,
            "score": score,
            "is_free": is_free,
            "meets_gate": meets_gate,
            "comp_price": comp_price,
            "cost_benefit": cost_benefit,
        })

    if not scored:
        return None

    # Sort priority:
    # 1. Free models that meet the gate (best score first)
    # 2. Paid models that meet the gate (best cost_benefit first)
    # 3. Free models that don't meet the gate (best score first)
    # 4. Paid models that don't meet the gate (cheapest first)
    def sort_key(s):
        return (
            0 if s["is_free"] and s["meets_gate"] else
            1 if s["meets_gate"] else
            2 if s["is_free"] else
            3,
            -s["score"] if s["is_free"] else -s["cost_benefit"],
            s["comp_price"],
        )

    scored.sort(key=sort_key)
    return scored[0]["slug"]


def select_fallback_model(
    agent: AgentDef,
    failed_model: str,
) -> str | None:
    """Select a fallback model after a token/limit failure.

    Strategy: prefer free models, then cheapest. Never returns the same
    model that failed.
    """
    models = agent.models
    if not models:
        return None

    candidates = [
        (slug, m) for slug, m in models.items()
        if slug != failed_model and slug != "DEFAULT/unknown"
    ]
    if not candidates:
        return None

    # Sort: free first, then by cheapest completion price
    candidates.sort(key=lambda kv: (
        0 if _is_free(kv[1]) else 1,
        (kv[1].pricing or {}).get("completion_per_mt", float("inf")),
    ))
    return candidates[0][0]
