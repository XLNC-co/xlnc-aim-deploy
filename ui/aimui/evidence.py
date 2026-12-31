# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Which reads, judges and seats a report used, and which it did not.

This only describes what the run already did: nothing here is an input to a location, a standard error or a weight.
The block sits beside the score in the report and is never put into the scorer document.
"""
from .labels import code_in_words


def _document(report):
    score = report.get("score") or {}
    doc = score.get("document") or score.get("portfolio")
    return doc if isinstance(doc, dict) else {}


def _level(report, job):
    order = report.get("order")
    level = order.get("level") if isinstance(order, dict) else None
    return int(level if level is not None else job.scoring_level)


def _usable_reads(job):
    """(step, judge, item) of each usable read in the order it was made. A step is the number of the attempt."""
    if job.item_reads and len(job.item_reads) >= len(job.ratings):
        reads = [(raw.get("judge"), raw.get("item_id")) for raw in job.item_reads]
    else:
        reads = [(judge, None) for judge, _category in job.ratings]
    made = [row for row in job.iterations if row.get("ok")]
    if len(made) == len(reads):
        return [(row["step"], judge, row.get("item_id") or item) for row, (judge, item) in zip(made, reads)]
    return [(step, judge, item) for step, (judge, item) in enumerate(reads, 1)]


def _failure(row):
    return code_in_words(str(row.get("error_code") or "JUDGE_ERROR"))


def _no_location(report):
    """Why the score has no location, or None when it has one."""
    score = report.get("score") or {}
    doc = score.get("document")
    if isinstance(doc, dict):
        if doc.get("scored"):
            return None
        code = (doc.get("refusal") or {}).get("code") or doc.get("reason")
    elif score.get("location") is not None:
        return None
    else:
        code = (score.get("error") or {}).get("code")
    return "the score has no location (%s)" % (code or score.get("state") or "NOT_SCORED")


def _left_out(judge, item, level, seat_levels, by_item, empty):
    """Why one usable read is not in the score, or None when it is."""
    if seat_levels is not None and judge not in seat_levels:
        if by_item:
            return "this judge has no seat in this calibration pack"
        return "this judge has no seat that can be scored at L%d in this calibration pack" % level
    if by_item and not item:
        return "the read has no item"
    return empty


def _weights(doc, scored):
    """The weight of each judge as the scorer gave it. The scorer of a portfolio gives none."""
    judges = doc.get("judges")
    if isinstance(judges, list):
        return {row["identity"]: row.get("weight") for row in judges}
    per_read = doc.get("weights")
    weights = {}
    if isinstance(per_read, list) and len(per_read) == len(scored):
        for (_step, judge, _item), weight in zip(scored, per_read):
            weights[judge] = weights.get(judge, 0.0) + weight
    return weights


def _failover(job):
    """Each failed call after which the run went on to another judge, in order. next_judge is None at the end."""
    events = []
    for row, after in zip(job.iterations, job.iterations[1:] + [None]):
        following = after["judge"] if after else None
        if not row.get("ok") and following != row["judge"]:
            events.append({"judge": row["judge"], "reason": _failure(row), "next_judge": following})
    return events


def evidence_block(job, report, seat_levels=None):
    """The evidence of one report. seat_levels is the level of the seat the scorer used for each judge, or None when
    the score uses no seats, as the placeholder score of a mock run does."""
    level = _level(report, job)
    doc = _document(report)
    by_item = bool(job.live and job.item_bank and job.item_reads)
    needed = seat_levels if job.live else None
    empty = _no_location(report)
    scored = []
    excluded = [{"step": row["step"], "judge": row["judge"], "item": row.get("item_id"),
                 "reason": "the judge call failed (%s)" % _failure(row)}
                for row in job.iterations if not row.get("ok")]
    failed = len(excluded)
    usable = _usable_reads(job)
    for step, judge, item in usable:
        reason = _left_out(judge, item, level, needed, by_item, empty)
        if reason is None:
            scored.append((step, judge, item))
        else:
            excluded.append({"step": step, "judge": judge, "item": item, "reason": reason})
    excluded.sort(key=lambda row: row["step"])
    seats = []
    if seat_levels and doc.get("scored"):
        weights = _weights(doc, scored)
        for judge in dict.fromkeys(judge for _step, judge, _item in scored):
            if judge in seat_levels:
                seats.append({"judge": judge, "seat_level": seat_levels[judge], "scoring_level": level,
                              "substituted": seat_levels[judge] != level, "weight": weights.get(judge)})
    block = {
        "reads_attempted": len(usable) + failed,
        "reads_usable": len(usable),
        "reads_failed": failed,
        "reads_scored": len(scored),
        "excluded": excluded,
        "disabled_judges": sorted(job.disabled_judges),
        "failover": _failover(job),
        "seats_used": seats,
    }
    block["block_lines"] = _lines(block)
    return block


def _lines(block):
    lines = ["Reads: %d attempted, %d usable, %d used in the score, %d left out." % (
        block["reads_attempted"], block["reads_usable"], block["reads_scored"], len(block["excluded"]))]
    for row in block["excluded"]:
        item = ", item %s" % row["item"] if row["item"] else ""
        lines.append("Read %d, judge %s%s: left out, because %s." % (row["step"], row["judge"], item, row["reason"]))
    if block["disabled_judges"]:
        lines.append("Judges turned off for this run: %s." % ", ".join(block["disabled_judges"]))
    for row in block["failover"]:
        after = "Next judge called: %s." % row["next_judge"] if row["next_judge"] else "No other judge was called."
        lines.append("Judge %s failed (%s). %s" % (row["judge"], row["reason"], after))
    for row in block["seats_used"]:
        seat = "seat at L%d" % row["seat_level"]
        if row["substituted"]:
            seat = "seat from L%d used at L%d" % (row["seat_level"], row["scoring_level"])
        weight = "weight not given by the scorer" if row["weight"] is None else "weight %.4f" % row["weight"]
        lines.append("Judge %s: %s, %s." % (row["judge"], seat, weight))
    return lines


def evidence_lines(report):
    return list(((report or {}).get("evidence") or {}).get("block_lines") or [])
