"""The numbers of the section "Where the standard error comes from" of docs/CERTAINTY.md.

For the pattern (4,5,4,5) at each scored seat and for the five example orders of data/seat_orders: the engine's
standard error, the seat standard error, the reported standard error, the variance share 1 - (engine SE / reported
SE)^2, the SE share 1 - engine SE / reported SE, and the reported standard error with the frame link term (0.084) or
the link allowance (0.19) added in quadrature. For the example orders also the standard error in the form of the
release 1 stopping test (aim.deploy.sequential_test.se_test_judge_by_text) with the judge-by-text value 0 and with its
placeholder value from data/stop_config. Nothing is changed in that module.

Run from the repository root: python3 -B tools/certainty/se_share.py
"""

from __future__ import annotations

import math
import sys

import common
from aim.deploy import sequential_test

FRAME_LINK_TERM = 0.084
LINK_ALLOWANCE = 0.19
PATTERN = (4, 5, 4, 5)
PLACEHOLDER_FILE = "data/stop_config/rho_e_placeholder_0.5.json"
ORDER_FILE = "data/seat_orders/order_l%d.json"


def shares(se_engine: float, se_reported: float) -> dict:
    return {
        "variance_share": 1.0 - (se_engine / se_reported) ** 2,
        "se_share": 1.0 - se_engine / se_reported,
        "se_with_frame_link": math.sqrt(se_reported ** 2 + FRAME_LINK_TERM ** 2),
        "se_with_link_allowance": math.sqrt(se_reported ** 2 + LINK_ALLOWANCE ** 2),
    }


def stopping_test_form(judges: list, value: float, info_floor: float) -> float:
    """The release 1 stopping test's standard error for the judges of one result, with judge-by-text value value."""
    by_judge = {j["identity"]: {"n": j["n_ratings"], "info": j["information"] / j["n_ratings"],
                                "lambda_se": j["seat_se"]} for j in judges}
    return sequential_test.se_test_judge_by_text(by_judge, rho_e=value, info_floor=info_floor)


def compute(tab=None) -> dict:
    tab = common.table() if tab is None else tab
    placeholder = common.read_json(PLACEHOLDER_FILE)
    rows = []
    for r in common.seatable(tab):
        if r["severity_se_logit"] is None:
            continue
        scored = common.score(r["order"], [(r["identity"], k) for k in PATTERN])
        result = scored["result"]
        row = {"level": r["order"], "rank_within_order": r["rank_within_order"], "se_engine": result.se_engine,
               "seat_se": r["severity_se_logit"], "se_reported": result.se}
        row.update(shares(result.se_engine, result.se))
        rows.append(row)
    numbers = {"frame_link_term": FRAME_LINK_TERM, "link_allowance": LINK_ALLOWANCE,
               "judge_by_text_placeholder": placeholder["rho_e"], "scored_seats": len(rows)}
    larger = 0
    for level in common.seat_data.LEVELS:
        text = common.read_text(common.ROOT / (ORDER_FILE % level))
        doc = common.seat_scoring.score_order_document(text)
        if not doc["scored"] or len(doc["judges"]) != 1:
            raise common.SetupError("an example order did not give a one-judge result: " + ORDER_FILE % level)
        key = "order_l%d_" % level
        numbers[key + "location"] = doc["location"]
        numbers[key + "se_engine"] = doc["se_engine"]
        numbers[key + "seat_se"] = doc["judges"][0]["seat_se"]
        numbers[key + "se_reported"] = doc["se"]
        for name, value in shares(doc["se_engine"], doc["se"]).items():
            numbers[key + name] = value
        zero = stopping_test_form(doc["judges"], 0.0, placeholder["info_floor"])
        if abs(zero - doc["se_independence"]) > common.TOLERANCE:
            raise common.SetupError("the stopping test form with value 0 does not give the standard error that treats "
                                                "ratings and judges as independent")
        numbers[key + "se_test_0"] = zero
        numbers[key + "se_test_placeholder"] = stopping_test_form(doc["judges"], placeholder["rho_e"],
                                                                  placeholder["info_floor"])
        if numbers[key + "se_test_placeholder"] > doc["se"]:
            larger += 1
    numbers["orders_where_the_test_form_is_larger"] = larger
    numbers["rows"] = rows
    return numbers


if __name__ == "__main__":
    sys.exit(common.run("se_share", compute, needs_numpy=True))
