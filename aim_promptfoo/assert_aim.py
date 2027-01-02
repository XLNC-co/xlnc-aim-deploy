"""promptfoo Python assertion for AIM Deploy seat-order scoring.

get_assert(output, context) scores a seat order the caller already holds with the existing seat scorer
and returns the grading object promptfoo expects, with a score, a reason and named scores. Its boolean field means only "at or above your threshold".
threshold comes from the assertion config (context["config"]["threshold"]) and is required.
A refusal raises AimNotScored, so this assertion never returns 0 for a refusal.

promptfoo is a Node.js tool; this file needs no extra Python dependency.
The bundled packs are COMMUNITY / UNSIGNED and are not a credential.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Mapping

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from aim_deepeval.scoring import (  # noqa: E402
    LABEL,
    AimNotScored,
    check_threshold,
    evaluate_order,
    live_seat_order,
    looks_like_order,
    order_from_ratings,
)

__all__ = ["get_assert", "AimNotScored"]


def _mapping(value: Any) -> Mapping:
    return value if isinstance(value, Mapping) else {}


def _threshold(context: Mapping) -> float:
    config = _mapping(context.get("config"))
    if "threshold" not in config:
        # No default. check_threshold(None) raises the clear ValueError.
        return check_threshold(None)
    return check_threshold(config.get("threshold"))


def _order(output: Any, context: Mapping, config: Mapping) -> Any:
    vars_ = _mapping(context.get("vars"))
    test = _mapping(context.get("test"))
    metadata = _mapping(test.get("metadata"))
    if config.get("live") is True:
        text = output if isinstance(output, str) else None
        return live_seat_order(
            text,
            level=vars_.get("level", config.get("level")),
            judges=config.get("judges"),
            reads=config.get("reads"),
            max_calls=config.get("max_calls"),
            pack=config.get("pack"),
        )
    for candidate in (vars_.get("seat_order"), metadata.get("seat_order"), config.get("seat_order")):
        if candidate is not None:
            return candidate
    if looks_like_order(output):
        return output
    ratings = vars_.get("ratings", metadata.get("ratings"))
    if ratings is not None:
        return order_from_ratings(vars_.get("level", metadata.get("level", config.get("level"))), ratings)
    raise AimNotScored(
        "Not scored: no seat order was found. Put a seat order in vars.seat_order, or return a seat "
        "order as JSON from the provider, or give vars.ratings with vars.level. " + LABEL
    )


def get_assert(output: Any, context: Any) -> dict:
    context = _mapping(context)
    threshold = _threshold(context)
    config = _mapping(context.get("config"))
    order = _order(output, context, config)
    outcome = evaluate_order(order, threshold, pack=config.get("pack"))
    named = {"aim_location": outcome["location"]}
    if isinstance(outcome["se"], (int, float)) and not isinstance(outcome["se"], bool):
        named["aim_standard_error"] = float(outcome["se"])
    return {
        "pass": bool(outcome["at_or_above"]),
        "score": outcome["location"],
        "reason": outcome["reason"],
        "namedScores": named,
        "metadata": {"result_document": outcome["document"], "label": LABEL},
    }
