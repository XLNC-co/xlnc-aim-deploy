"""The numbers of the section "Seats kept from Oct 25 (FIXED_ROW)" of docs/CERTAINTY.md.

For each FIXED_ROW record of the published table: the seat severity, the seat standard error when there is one, this
calibration's own estimate, their difference and whether it is smaller than the seat standard error. For a FIXED_ROW
record whose judge also has a release 1 row at the same level, that row is put on the seat's footing by adding the
reference location of data/step_values_oct25.json. Severity values only; no rating is scored here.

Run from the repository root: python3 -B tools/certainty/fixed_row_compare.py
"""

from __future__ import annotations

import sys

import common

RELEASE_1_STEP_FILE = "data/step_values_oct25.json"


def compute(tab=None) -> dict:
    tab = common.table() if tab is None else tab
    reference = common.read_json(RELEASE_1_STEP_FILE)["reference_location"]
    release_1 = {(row["judge"], row["level"]): row["severity"] for row in tab["rows"]}
    fixed = [r for r in common.seatable(tab) if r["role"] == "FIXED_ROW"]
    rows = []
    for r in fixed:
        row = {"level": r["order"], "rank_within_order": r["rank_within_order"],
               "seat_severity": r["severity_logit"], "own_estimate": r["cal_2027_01_estimate_logit"],
               "difference": r["cal_2027_01_estimate_logit"] - r["severity_logit"]}
        if r["severity_se_logit"] is not None:
            row["seat_se"] = r["severity_se_logit"]
        key = (r["identity"], r["order"])
        if key in release_1:
            row["release_1_row"] = release_1[key]
            row["release_1_row_plus_reference"] = release_1[key] + reference
        rows.append(row)
    with_se = [row for row in rows if "seat_se" in row]
    return {
        "fixed_row_cells": len(rows),
        "with_seat_se": len(with_se),
        "difference_below_seat_se": sum(1 for row in with_se if abs(row["difference"]) < row["seat_se"]),
        "reference_location": reference,
        "rows": rows,
    }


if __name__ == "__main__":
    sys.exit(common.run("fixed_row_compare", compute))
