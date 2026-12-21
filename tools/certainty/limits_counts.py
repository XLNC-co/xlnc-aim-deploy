"""The counts of the section "Limits" of docs/CERTAINTY.md, recounted from the published table and the step file.

The three identities of the sentence on the cells not checked from their raw reads are read from that sentence in
docs/CERTAINTY.md; this script holds no identity string.

Run from the repository root: python3 -B tools/certainty/limits_counts.py
"""

from __future__ import annotations

import math
import re
import sys

import common

UNCHECKED_SENTENCE_END = "were not checked from their raw reads."


def limits_section(text: str) -> list:
    lines = text.splitlines()
    if "## Limits" not in lines:
        raise common.SetupError("docs/CERTAINTY.md has no section Limits")
    start = lines.index("## Limits")
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    return lines[start + 1:end]


def unchecked_identities(text: str) -> list:
    """The identity strings in backticks of the one line of the section "Limits" that ends with
    UNCHECKED_SENTENCE_END."""
    hits = [line for line in limits_section(text) if line.endswith(UNCHECKED_SENTENCE_END)]
    if len(hits) != 1:
        raise common.SetupError("the section Limits does not hold the sentence on the cells not checked from raw reads "
                                "once")
    return re.findall(r"`([^`]+)`", hits[0])


def compute(tab=None, document_text=None) -> dict:
    tab = common.table() if tab is None else tab
    if document_text is None:
        document_text = common.read_text(common.DOCUMENT_FILE)
    steps = common.read_json(common.seat_data.STEP_FILE)["identities"]
    every = common.records(tab)
    seats = common.seatable(tab)
    levels = common.seat_data.LEVELS
    by_level = {level: [r for r in seats if r["order"] == level] for level in levels}

    gap_below_own, gap_below_gap = 0, 0
    for level in levels:
        first, second = by_level[level][0], by_level[level][1]
        gap = first["mcpk"] - second["mcpk"]
        if gap < first["mcpk_se"]:
            gap_below_own += 1
        if gap < math.sqrt(first["mcpk_se"] ** 2 + second["mcpk_se"] ** 2):
            gap_below_gap += 1

    weak_reads = [r for r in seats if r["weak"]["n_reads_below_30"]]
    weak_ptmea = [r for r in seats if r["weak"]["ptmea_below_0_2"]]
    rank_1_weak = [r for r in seats if r["rank_within_order"] == 1
                   and (r["weak"]["n_reads_below_30"] or r["weak"]["ptmea_below_0_2"])]
    filled = sorted(identity for identity, row in steps.items() if any(row["filled_in"]))
    names = unchecked_identities(document_text)
    numbers = {
        "seatable": len(seats),
        "overfit": sum(1 for r in seats if r["overfit_tag"] == "OVERFIT"),
        "gap_below_rank_1_se_levels": gap_below_own,
        "gap_below_se_of_gap_levels": gap_below_gap,
        "n_reads_below_30": len(weak_reads),
        "ptmea_below_0_2": len(weak_ptmea),
        "l12_seatable": len(by_level[12]),
        "l12_below_30_reads": sum(1 for r in by_level[12] if r["weak"]["n_reads_below_30"]),
        "rank_1_cells_among_them": len(rank_1_weak),
        "rank_1_ptmea_below_0_2": sum(1 for r in rank_1_weak if r["weak"]["ptmea_below_0_2"]),
        "rank_1_n_reads_below_30": sum(1 for r in rank_1_weak if r["weak"]["n_reads_below_30"]),
        "filled_identities": len(filled),
        "filled_cells": sum(1 for r in seats if r["identity"] in filled),
        "identities_with_cutoff": len({r["identity"] for r in seats if r["not_pickable_after"] is not None}),
        "no_seat_se": sum(1 for r in seats if r["severity_se_logit"] is None),
        "cells_of_the_three_identities": sum(1 for r in every if r["identity"] in names),
        "seatable_of_those": sum(1 for r in seats if r["identity"] in names),
    }
    for level in levels:
        numbers["pickable_after_last_cutoff_L%d" % level] = sum(
            1 for r in by_level[level] if r["not_pickable_after"] is None and r["severity_se_logit"] is not None)
    numbers["rows"] = []
    return numbers


if __name__ == "__main__":
    sys.exit(common.run("limits_counts", compute))
