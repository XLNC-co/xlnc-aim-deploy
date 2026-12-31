# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""The order of a multi-item result (schema aim.deploy.multi_item_order.v1), and how to score one again.

The adaptive and portfolio modes of the local app ask each judge about single items of an item bank. Their ratings are
scored with aim.deploy.multi_item_adaptive (one text) or aim.deploy.portfolio_pooling (several texts), not with the seat
scorer, so score_order refuses this order. rescore makes the same calls as the app, with the pack and the item bank
that the order names. aim.deploy.tools.verify_record uses it to check an export or a run record. No estimate is made
here in any other way. Local files only; no network, clock or key.
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Mapping, Optional

SCHEMA = "aim.deploy.multi_item_order.v1"
KEYS = frozenset(("schema", "level", "pack_id", "manifest_sha256", "bank_id", "bank_sha256", "domain", "ratings"))
RATING_KEYS = frozenset(("judge", "item_id", "category", "text_idx", "sample"))
_SHA = re.compile(r"[0-9a-f]{64}\Z")


class CannotRescore(ValueError):
    """The order cannot be scored again here; the message is the reason."""


def is_multi_item_order(value) -> bool:
    return isinstance(value, Mapping) and value.get("schema") == SCHEMA


def _whole(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _name(value) -> bool:
    return isinstance(value, str) and value != ""


def problem(order) -> Optional[str]:
    """One plain reason why the order does not have the shape of the schema, else None."""
    from aim.deploy.seat_data import LEVELS
    if not is_multi_item_order(order):
        return "schema is not " + SCHEMA
    if set(order) != KEYS:
        return "its keys are not those of the schema"
    if not _whole(order["level"]) or order["level"] not in LEVELS:
        return "level is not a whole number from %d to %d" % (min(LEVELS), max(LEVELS))
    if not _name(order["pack_id"]) or not _name(order["bank_id"]):
        return "pack_id or bank_id is not a name"
    if order["domain"] is not None and not _name(order["domain"]):
        return "domain is not a name or null"
    for key in ("manifest_sha256", "bank_sha256"):
        if not isinstance(order[key], str) or not _SHA.match(order[key]):
            return key + " is not a sha256"
    if not isinstance(order["ratings"], list) or not order["ratings"]:
        return "ratings is not a list of ratings"
    for place, rating in enumerate(order["ratings"]):
        if not isinstance(rating, Mapping) or set(rating) != RATING_KEYS:
            return "the keys of rating %d are not those of the schema" % place
        if not _name(rating["judge"]) or not _name(rating["item_id"]):
            return "judge or item_id of rating %d is not a name" % place
        if not _whole(rating["category"]) or not 0 <= rating["category"] <= 8:
            return "category of rating %d is not a whole number from 0 to 8" % place
        if not _whole(rating["text_idx"]) or rating["text_idx"] < 0 or not _whole(rating["sample"]):
            return "text_idx or sample of rating %d is not a whole number" % place
    return None


def _bank(order) -> dict:
    """The item bank the order names, with the same contents (sha256 of the bank file)."""
    from aim.deploy import mhc_items
    from aim.deploy.passive_runtime_bank import select_runtime_bank
    try:
        bank = select_runtime_bank(order["bank_id"], pack_id=order["pack_id"], domain=order["domain"])
        digest = bank.get("sha256") or hashlib.sha256(mhc_items.default_items_path().read_bytes()).hexdigest()
    except (ValueError, OSError) as exc:
        raise CannotRescore("the item bank of the order cannot be used here (%s)" % str(exc).rstrip(".")) from None
    if bank.get("bank_id") != order["bank_id"] or bank.get("domain") != order["domain"]:
        raise CannotRescore("the item bank here is not the item bank of the order: its name or domain differs")
    if digest != order["bank_sha256"]:
        raise CannotRescore("the item bank here is not the item bank of the order: its sha256 differs")
    return bank


def _seats(order, data, bank) -> dict:
    """The seat of each judge, chosen as the app chooses it (ui/aimui/scoring.py, _seats_for_reads)."""
    from aim.deploy.multi_item_adaptive import seat_for_judge
    from aim.deploy.passive_runtime_bank import nearest_seat
    out = {}
    for judge in dict.fromkeys(rating["judge"] for rating in order["ratings"]):
        if bank.get("pair_correlations_v3") is not None:
            seat = nearest_seat(data, judge, order["level"])
        else:
            seat = seat_for_judge({}, judge, data, order["level"])
        if seat is not None:
            out[judge] = seat
    return out


def rescore(order, data, result: Mapping) -> dict:
    """The document that scoring the order again gives, as read back from JSON. data is the seat data of its pack.

    result is the recorded document. Only the settings of the run that an order does not hold are read from it: the
    number of texts, and the lower limit and target of the capability figures. Raises CannotRescore.
    """
    from aim.deploy.multi_item_adaptive import load_cut_table, score_reads
    from aim.deploy.portfolio_pooling import score_portfolio
    texts = result.get("n_texts", 1)
    rows = result.get("per_text")
    if not _whole(texts) or texts < 1 or ("n_texts" in result and not (isinstance(rows, list) and len(rows) == texts)):
        raise CannotRescore("the result does not state its texts, so the order cannot be scored again")
    if max(rating["text_idx"] for rating in order["ratings"]) >= texts:
        raise CannotRescore("a text_idx of the order is beyond the number of texts of the result")
    bank = _bank(order)
    seats = _seats(order, data, bank)
    reads = [dict(rating) for rating in order["ratings"] if rating["judge"] in seats]
    if not reads:
        raise CannotRescore("the pack has no seat for a judge of the order")
    try:
        if "n_texts" in result:
            limits = result.get("capability") if isinstance(result.get("capability"), Mapping) else {}
            document = score_portfolio(bank, order["level"], reads, seats, data.rho_cal_by_level, load_cut_table(),
                                       n_texts=texts, lsl=limits.get("lsl"), target=limits.get("target"))
        else:
            document = score_reads(bank, order["level"], reads, seats, data.rho_cal_by_level)
    except ValueError as exc:
        raise CannotRescore("the scorer refused the order (%s)" % str(exc).rstrip(".")) from None
    return json.loads(json.dumps(document))
