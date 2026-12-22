# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Scoring for the local app.

placeholder_score is only for explicit mock demo mode. Live jobs build a seat order and
score through the calibrated seat scorer.
"""
import json
import math

from .seats import score as seat_score


def placeholder_score(categories):
    n = len(categories)
    if n == 0:
        return {"state": "NO_SCOREABLE_READS", "location": None, "standard_error": None, "n_scoreable": 0}
    if len(set(categories)) == 1:
        return {"state": "EXTREME", "location": None, "standard_error": None, "n_scoreable": n}
    mean = sum(categories) / n
    if n < 2:
        se = None
    else:
        var = sum((c - mean) ** 2 for c in categories) / (n - 1)
        se = math.sqrt(var / n)
    return {
        "state": "PLACEHOLDER",
        "location": round(mean, 4),
        "standard_error": None if se is None else round(se, 4),
        "n_scoreable": n,
    }


def order_document(level, ratings):
    """Seat order from (identity, category) ratings. No raw text and no key."""
    return {
        "schema": "aim.deploy." + "seat_order.v1",
        "level": int(level),
        "ratings": [{"identity": ident, "category": int(cat)} for ident, cat in ratings],
    }


def calibrated_score(level, ratings, seat_pipe=None):
    """Score a live order with the existing seat scorer pipe. Returns the scorer document or an error object."""
    order = order_document(level, ratings)
    raw = json.dumps(order).encode("utf-8")
    if seat_pipe is None:
        status, body = seat_score(raw)
    else:
        status, body = seat_pipe.score(raw)
    try:
        doc = json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError, AttributeError):
        return {"state": "SCORER_FAILED", "http_status": status, "document": None}
    return {"state": "CALIBRATED", "http_status": status, "document": doc, "order": order}
