# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Optional dollar and elapsed-time limits for live judge calls.

The dollar limit reads a local table supplied by the caller. The table holds one
fixed dollar amount per judge call for each Venice model. This module does not
read Venice cost.usd or token counts. A model missing from the table is unknown
cost, not free. Retries are reserved at the Venice transport worst case.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

from aim.deploy.live.venice import LATE, MAX_ATTEMPTS

COST_TABLE_SCHEMA = "aim.deploy.venice_call_cost.v1"
REASON_DOLLAR_LIMIT = "DOLLAR_LIMIT_REACHED"
REASON_TIME_LIMIT = "ELAPSED_TIME_LIMIT_REACHED"
REASON_COST_UNKNOWN = "COST_UNKNOWN"
REASON_OUT_OF_CREDIT = "PROVIDER_OUT_OF_CREDIT"
REASON_NO_JUDGE_LEFT = "NO_JUDGE_LEFT"
REASON_FAILED_READS = "FAILED_READ_LIMIT_REACHED"
REASON_READS_MISSING = "PLANNED_READS_MISSING"
REASON_JOURNAL_FAILED = "JOURNAL_NOT_WRITTEN"
MAX_FAILED_READS = 3
OUT_OF_TIME_CODES = ("TIMEOUT", LATE)  # how a call that the elapsed-time limit cut short is recorded
OUT_OF_CREDIT_CODE = "HTTP_402"
OUT_OF_CREDIT_NOTE = ("Your provider account is out of credit or over its spending limit. "
                      "Add credit with the provider, then run again.")
COST_UNKNOWN_NOTE = "The cost is unknown because the model is missing from the local cost table."


class CostTableError(ValueError):
    """The local cost table could not be read."""


def parse_limit_number(value, *, allow_zero=False):
    """A finite float limit, or None when the value is not usable."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        number = float(value)
    elif isinstance(value, str):
        try:
            number = float(value)
        except ValueError:
            return None
    else:
        return None
    if not math.isfinite(number):
        return None
    if allow_zero:
        if number < 0:
            return None
    elif number <= 0:
        return None
    return number


def load_cost_table(path) -> dict:
    """Load a local table of usd_per_call by model id. Raises CostTableError."""
    try:
        raw = Path(path).read_text(encoding="utf-8")
        doc = json.loads(raw)
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise CostTableError("the cost table could not be read") from exc
    if not isinstance(doc, dict) or doc.get("schema") != COST_TABLE_SCHEMA:
        raise CostTableError("the cost table schema is not usable")
    prices = doc.get("usd_per_call")
    if not isinstance(prices, dict):
        raise CostTableError("the cost table has no usd_per_call map")
    out = {}
    for model, amount in prices.items():
        if not isinstance(model, str) or not model:
            raise CostTableError("the cost table has an unusable model id")
        number = parse_limit_number(amount, allow_zero=True)
        if number is None:
            raise CostTableError("the cost table has an unusable dollar amount")
        out[model] = number
    return out


def reserved_call_cost(table: dict, model: str):
    """Worst-case dollars for the next judge call, or None when the cost is unknown."""
    if not isinstance(table, dict) or model not in table:
        return None
    return float(table[model]) * float(MAX_ATTEMPTS)


def time_limit_reached(started: float, now: float, max_seconds) -> bool:
    if max_seconds is None:
        return False
    return (float(now) - float(started)) >= float(max_seconds)


def call_deadline(started: float, max_seconds) -> dict:
    """The deadline keyword of a judge call: the time.monotonic() value at which max_seconds is used up."""
    return {} if max_seconds is None else {"deadline": float(started) + float(max_seconds)}


def dollar_limit_would_exceed(counted: float, reserved: float, max_dollars) -> bool:
    if max_dollars is None:
        return False
    return (float(counted) + float(reserved)) > float(max_dollars)
