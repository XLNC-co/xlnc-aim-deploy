"""The summary of a seat job (schema aim_harbor.seat_summary.v1): its own document, so no release 1 validator changes.

Keys, in order: schema, source ("job" or "seat_text"), kind ("seat_panel"), job_dir (the job folder name, or null),
counts {n_total, n_seat_scored, n_errored}, trials (one row per trial: trial, task, performer, status "seat_scored"
or "error", error, remedy (the remedy of the refusal on an error row whose seat block was refused, else null), seat),
seat (the seat block of the one trial of a text, else null), note.
A trial counts as seat_scored only when its rewards are exactly {"aim_seat_scored": 1}, its verifier/seat_block.json
validates and the block's result is scored; anything else is an error row with the reason. The location, the standard
error and the range stay in each seat block's result; this module copies no number out of it, and the document has no
rate and no mean. Stdlib only.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from aim_harbor import seat_score

SEAT_SUMMARY_SCHEMA = "aim_harbor.seat_summary.v1"
SEAT_KIND = "seat_panel"
SEAT_NOTE = "Seat results: a location and a range for each scored trial. No pass or fail, no rate and no level."
SEAT_SUMMARY_KEYS = ("schema", "source", "kind", "job_dir", "counts", "trials", "seat", "note")
SEAT_SOURCES = ("job", "seat_text")
SEAT_COUNT_KEYS = ("n_total", "n_seat_scored", "n_errored")
SEAT_TRIAL_KEYS = ("trial", "task", "performer", "status", "error", "remedy", "seat")
SEAT_REWARDS = {"aim_seat_scored": 1}
# Keys a seat summary never has, at any depth outside a seat block's result (which is stored whole and not searched).
REFUSED_KEYS = ("pass_at_1", "reward", "rewards", "aim", "level", "measure")
NO_SEAT_RESULT = "the trial produced no seat result"


class SeatSummaryInvalid(ValueError):
    pass


def _performer(cfg: dict) -> str:
    agent = (cfg or {}).get("agent") or {}
    return str(agent.get("name") or agent.get("import_path") or "unknown")


def _read_json(path: Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def seat_trial_row(trial_dir) -> dict:
    """The summary row of one Harbor trial folder of a seat job."""
    trial_dir = Path(trial_dir)
    res = _read_json(trial_dir / "result.json")
    cfg = _read_json(trial_dir / "config.json") if (trial_dir / "config.json").is_file() else {}
    exc = res.get("exception_info")
    vr = res.get("verifier_result")
    rewards = vr.get("rewards") if isinstance(vr, dict) else None
    block = None
    bf = trial_dir / "verifier" / seat_score.SEAT_BLOCK_FILE
    if bf.is_file():
        try:
            candidate = _read_json(bf)
            seat_score.validate_seat_block(candidate)
            block = candidate
        except Exception:
            block = None
    row = {"trial": str(res.get("trial_name") or trial_dir.name), "task": str(res.get("task_name") or ""),
           "performer": _performer(cfg), "status": "error", "error": None, "remedy": None, "seat": None}
    scored = (exc is None and rewards == SEAT_REWARDS and res.get("reward_valid", True) is not False
              and block is not None and block["result"]["scored"] is True)
    if scored:
        row.update(status="seat_scored", seat=block)
    elif block is not None and block["error"]:
        row["error"] = block["error"]
        remedy = block["result"]["refusal"].get("remedy")
        row["remedy"] = remedy if isinstance(remedy, str) and remedy else None
    elif exc:
        row["error"] = f"{exc.get('exception_type')}: {exc.get('exception_message')}"
    else:
        row["error"] = NO_SEAT_RESULT
    return row


def _counts(rows: list) -> dict:
    n = sum(1 for r in rows if r["status"] == "seat_scored")
    return {"n_total": len(rows), "n_seat_scored": n, "n_errored": len(rows) - n}


def seat_summary_from_job(job_dir) -> dict:
    """The seat summary of a finished Harbor job folder. A folder without its own result.json raises."""
    job_dir = Path(job_dir)
    if not (job_dir / "result.json").is_file():
        raise FileNotFoundError(f"not a finished Harbor job folder (no result.json): {job_dir}")
    rows = [seat_trial_row(d) for d in sorted(p for p in job_dir.iterdir()
                                              if p.is_dir() and (p / "result.json").is_file())]
    doc = {"schema": SEAT_SUMMARY_SCHEMA, "source": "job", "kind": SEAT_KIND, "job_dir": job_dir.name,
           "counts": _counts(rows), "trials": rows, "seat": None, "note": SEAT_NOTE}
    validate_seat_summary(doc)
    return doc


def seat_summary_for_text(block: dict, *, performer: str) -> dict:
    """The seat summary of one text scored on the demo page (no Harbor trial): one row, and its seat block."""
    seat_score.validate_seat_block(block)
    scored = block["result"]["scored"] is True
    remedy = None if scored else block["result"]["refusal"].get("remedy")
    row = {"trial": "text", "task": "text", "performer": str(performer), "status": "seat_scored" if scored else "error",
           "error": None if scored else block["error"],
           "remedy": remedy if isinstance(remedy, str) and remedy else None, "seat": block if scored else None}
    doc = {"schema": SEAT_SUMMARY_SCHEMA, "source": "seat_text", "kind": SEAT_KIND, "job_dir": None,
           "counts": _counts([row]), "trials": [row], "seat": block, "note": SEAT_NOTE}
    validate_seat_summary(doc)
    return doc


def _refused_key(obj: Any, path: str) -> Optional[str]:
    """The path of the first refused key at any depth, skipping the result of every seat block."""
    if isinstance(obj, dict):
        is_block = obj.get("schema") == seat_score.SEAT_BLOCK_SCHEMA
        for k, v in obj.items():
            if k in REFUSED_KEYS:
                return f"{path}.{k}"
            if is_block and k == "result":
                continue
            hit = _refused_key(v, f"{path}.{k}")
            if hit:
                return hit
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            hit = _refused_key(v, f"{path}[{i}]")
            if hit:
                return hit
    return None


def _valid_block(block: Any) -> None:
    try:
        seat_score.validate_seat_block(block)
    except Exception as e:
        raise SeatSummaryInvalid(str(e)) from None


def _count(x: Any) -> bool:
    return isinstance(x, int) and not isinstance(x, bool) and x >= 0


def validate_seat_summary(summary: Any) -> None:
    """Refuses any other key, and the keys pass_at_1, reward, rewards, aim, level and measure at any depth outside a
    seat block's result."""
    if not isinstance(summary, dict):
        raise SeatSummaryInvalid("a seat summary is an object")
    hit = _refused_key(summary, "summary")
    if hit:
        raise SeatSummaryInvalid(f"a seat summary has no key {hit}")
    if tuple(summary) != SEAT_SUMMARY_KEYS:
        raise SeatSummaryInvalid(f"a seat summary has exactly the keys {SEAT_SUMMARY_KEYS}, in that order")
    if summary["schema"] != SEAT_SUMMARY_SCHEMA or summary["kind"] != SEAT_KIND or summary["source"] not in SEAT_SOURCES:
        raise SeatSummaryInvalid("schema, kind or source is not one of the seat summary's values")
    if summary["note"] != SEAT_NOTE:
        raise SeatSummaryInvalid("the note is the seat summary's note")
    job = summary["source"] == "job"
    if (job and not isinstance(summary["job_dir"], str)) or (not job and summary["job_dir"] is not None):
        raise SeatSummaryInvalid("job_dir is the job folder name for a job, else null")
    c, trials = summary["counts"], summary["trials"]
    if not isinstance(c, dict) or tuple(c) != SEAT_COUNT_KEYS or not all(_count(c[k]) for k in SEAT_COUNT_KEYS):
        raise SeatSummaryInvalid(f"counts has exactly the integer keys {SEAT_COUNT_KEYS}")
    if not isinstance(trials, list):
        raise SeatSummaryInvalid("trials is a list")
    for t in trials:
        if not isinstance(t, dict) or tuple(t) != SEAT_TRIAL_KEYS:
            raise SeatSummaryInvalid(f"a trial row has exactly the keys {SEAT_TRIAL_KEYS}")
        if not all(isinstance(t[k], str) for k in ("trial", "task", "performer")):
            raise SeatSummaryInvalid("trial, task and performer are strings")
        if t["remedy"] is not None and not (isinstance(t["remedy"], str) and t["remedy"]):
            raise SeatSummaryInvalid("a remedy is null or a non-empty string")
        if t["status"] == "seat_scored":
            if t["error"] is not None or t["seat"] is None:
                raise SeatSummaryInvalid("a seat_scored row has a seat block and no error")
            if t["remedy"] is not None:
                raise SeatSummaryInvalid("a seat_scored row has no remedy")
            _valid_block(t["seat"])
            if t["seat"]["result"]["scored"] is not True:
                raise SeatSummaryInvalid("a seat_scored row holds a scored result")
        elif t["status"] == "error":
            if t["seat"] is not None or not isinstance(t["error"], str) or not t["error"]:
                raise SeatSummaryInvalid("an error row has no seat block and a non-empty error")
        else:
            raise SeatSummaryInvalid("a trial status is seat_scored or error")
    n = sum(1 for t in trials if t["status"] == "seat_scored")
    if (c["n_total"] != len(trials) or c["n_seat_scored"] != n or c["n_errored"] != len(trials) - n
            or c["n_total"] != c["n_seat_scored"] + c["n_errored"]):
        raise SeatSummaryInvalid("the counts do not add up")
    if job:
        if summary["seat"] is not None:
            raise SeatSummaryInvalid("a job summary has no seat block of its own")
    else:
        if len(trials) != 1:
            raise SeatSummaryInvalid("a text summary has one trial")
        _valid_block(summary["seat"])
        if (trials[0]["seat"] is not None and trials[0]["seat"] != summary["seat"]) or (
                trials[0]["status"] == "error" and trials[0]["error"] != summary["seat"]["error"]):
            raise SeatSummaryInvalid("the seat block of a text summary is the one trial's")
