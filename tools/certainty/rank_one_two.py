"""The numbers of the section "Rank 1 versus rank 2" of docs/CERTAINTY.md.

At each level the pattern set P27 is scored as the rank 1 judge and as the next rank that has a seat standard error
(a seat with none is refused and is not scored). The comparison uses the patterns both sides score and counts the
others by reason. The MCpk numbers are those of rank 1 and rank 2 in the published table.

Run from the repository root: python3 -B tools/certainty/rank_one_two.py
"""

from __future__ import annotations

import math
import sys

import common


def _mean(values) -> float:
    return math.fsum(values) / len(values)


def compute(tab=None) -> dict:
    tab = common.table() if tab is None else tab
    seats = common.seatable(tab)
    patterns = common.p27()
    rows = []
    gap_below_own, gap_below_gap, skipped = 0, 0, 0
    for level in common.seat_data.LEVELS:
        at_level = [r for r in seats if r["order"] == level]
        first, second = at_level[0], at_level[1]
        compared = next(r for r in at_level[1:] if r["severity_se_logit"] is not None)
        if compared is not second:
            skipped += 1
        left = {"EXTREME_PATTERN": 0, "OUT_OF_GRID": 0, common.REFUSED_SEAT: 0}
        loc_a, loc_b, se_a, se_b = [], [], [], []
        for pattern in patterns:
            a = common.score(level, [(first["identity"], k) for k in pattern])
            b = common.score(level, [(compared["identity"], k) for k in pattern])
            reason = common.left_out_reason(a, b)
            if reason is not None:
                left[reason] += 1
                continue
            loc_a.append(a["result"].location)
            loc_b.append(b["result"].location)
            se_a.append(a["result"].se)
            se_b.append(b["result"].se)
        loc_diff = [abs(x - y) for x, y in zip(loc_a, loc_b)]
        se_diff = [abs(x - y) for x, y in zip(se_a, se_b)]
        gap = first["mcpk"] - second["mcpk"]
        se_of_gap = math.sqrt(first["mcpk_se"] ** 2 + second["mcpk_se"] ** 2)
        if gap < first["mcpk_se"]:
            gap_below_own += 1
        if gap < se_of_gap:
            gap_below_gap += 1
        rows.append({
            "level": level, "rank_within_order": first["rank_within_order"],
            "compared_rank": compared["rank_within_order"], "both_score": len(loc_a),
            "left_out_extreme_pattern": left["EXTREME_PATTERN"], "left_out_out_of_grid": left["OUT_OF_GRID"],
            "left_out_refused_seat": left[common.REFUSED_SEAT],
            "mean_location_rank_1": _mean(loc_a), "mean_location_compared": _mean(loc_b),
            "largest_location_difference": max(loc_diff), "mean_location_difference": _mean(loc_diff),
            "mean_se_rank_1": _mean(se_a), "mean_se_compared": _mean(se_b),
            "largest_se_difference": max(se_diff), "mean_se_difference": _mean(se_diff),
            "mcpk_rank_1": first["mcpk"], "mcpk_rank_2": second["mcpk"], "mcpk_gap": gap,
            "mcpk_se_rank_1": first["mcpk_se"], "mcpk_se_rank_2": second["mcpk_se"], "se_of_gap": se_of_gap,
        })
    return {
        "patterns": len(patterns),
        "levels_where_rank_2_is_not_scored": skipped,
        "gap_below_rank_1_se_levels": gap_below_own,
        "gap_below_se_of_gap_levels": gap_below_gap,
        "rows": rows,
    }


if __name__ == "__main__":
    sys.exit(common.run("rank_one_two", compute, needs_numpy=True))
