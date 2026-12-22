"""The result summary schema ``aim_harbor.summary.v1`` (this module is the schema reference).

The local UI renders only this JSON. Rules enforced here:
- an error is always an ``error`` object with a null number, never 0;
- pass@1 counts only scored trials (``value`` is null when no trial was scored);
- a Rasch person at the top or bottom of the range has a null measure (status extreme_high / extreme_low);
- a gate AIM does not report is ``not_reported``, never ``pass``;
- the trial label line is exactly the release's own line.

Stdlib only, so every track (and the Harbor-side process) can import it.
"""
from __future__ import annotations

import hashlib
import math
from typing import Any, Iterable, Optional

SCHEMA = "aim_harbor.summary.v1"
SOURCES = ("live", "recorded_example")
KINDS = ("answer_key", "aim_panel", "aim_text", "import", "regrade")
TRIAL_STATUSES = ("scored", "error")
PERSON_STATUSES = ("estimated", "extreme_high", "extreme_low", "error")
GATE_STATUSES = ("pass", "fail", "not_reported")
# Rasch item rows: the location comes from the task's declared MHC level, never fitted.
ITEM_STATUSES = ("used", "NO_DECLARED_LEVEL", "INVALID_DECLARED_LEVEL")
TRIAL_LABEL = (
    "COMMUNITY / UNSIGNED. Signed, maintained calibration updates and additional "
    "scales are available from XLNC (https://xlnc.co/aim-deploy / matt@xlnc.co)."
)
# Two words the summary texts must never use, held only as the sha256 of their lower-case form (words separated
# by one space), each with its length in characters, so that the words themselves are not written here.
FORBIDDEN_WORD_SHA256 = (
    (20, "dc36cc12f665537143b90714ea8a71f20916c0691f1f493b53d969422f602567"),
    (5, "07ae38b93d8054d84aac37039c71ad114a8685a3857084d568f260ce69f0737f"),
)

WHY_BOTH = (
    "pass@1 comes first because it is the number Harbor and Kaggle leaderboards already use: the share of scored "
    "trials in which a performer got every item on a task right. Trials that ended in an error are left out of it, "
    "never counted as 0. The Rasch measure sits beside it. It is a measure in logits with a standard error, "
    "estimated by the AIM Deploy inverted CAT from the same right and wrong answers. Each item is placed at its "
    "task's declared level on the Model of Hierarchical Complexity (MHC) scale (mapping: center 10.5, 0.8 "
    "logits per stage), not fitted from these answers, so the measure uses every item rather than only the "
    "all-correct flag, and it is only as good as those declared levels. Two performers with the same pass@1 can "
    "therefore still be told apart, and any gap can be read against its uncertainty. An item with no declared level "
    "is listed and left out. A performer who got every item right, or every one wrong, has no finite measure: it is "
    "shown as above or below the range, never as a number."
)


class SummaryError(ValueError):
    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


def error_obj(error_type: str, message: str) -> dict:
    return {"type": str(error_type), "message": str(message)}


def pass_at_1(trials: Iterable[dict]) -> dict:
    """pass@1 over scored trials only; errored trials are counted in n_errored and excluded from the mean."""
    trials = list(trials)
    scored = [t for t in trials if t["status"] == "scored"]
    n_err = sum(1 for t in trials if t["status"] == "error")
    value = (sum(int(t["reward"]) for t in scored) / len(scored)) if scored else None
    return {"value": value, "n_total": len(trials), "n_valid": len(scored), "n_errored": n_err}


def pass_at_1_by_performer(trials: Iterable[dict]) -> dict:
    by: dict[str, list] = {}
    for t in trials:
        by.setdefault(t["performer"], []).append(t)
    return {p: pass_at_1(ts) for p, ts in sorted(by.items())}


def build_summary(*, kind: str, trials: list[dict], source: str = "live", job_dir: Optional[str] = None,
                  rasch: Optional[dict] = None, aim: Optional[dict] = None, validate: bool = True) -> dict:
    out = {
        "schema": SCHEMA,
        "source": source,
        "kind": kind,
        "job_dir": None if job_dir is None else str(job_dir),
        "pass_at_1": pass_at_1(trials),
        "trials": [dict(t) for t in trials],
        "rasch": rasch,
        "aim": aim,
        "why_both": WHY_BOTH,
    }
    if validate:
        validate_summary(out)
    return out


# ---------------------------------------------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------------------------------------------

def _is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _num_or_null(v) -> bool:
    return v is None or _is_num(v)


def _check_error(obj: Any, where: str, problems: list[str]) -> None:
    if obj is None:
        return
    if not isinstance(obj, dict) or set(obj) != {"type", "message"} or not all(isinstance(obj[k], str) for k in obj):
        problems.append(f"{where}: error must be {{type: str, message: str}} or null")


def _keys(obj: Any, required: set, where: str, problems: list[str]) -> bool:
    if not isinstance(obj, dict):
        problems.append(f"{where}: must be an object")
        return False
    missing = required - set(obj)
    extra = set(obj) - required
    if missing:
        problems.append(f"{where}: missing keys {sorted(missing)}")
    if extra:
        problems.append(f"{where}: unexpected keys {sorted(extra)}")
    return not missing


def forbidden_words(text: str) -> list[str]:
    """The forbidden words that text contains, in any case and with any white space between words, as they read in the
    text once it is lower-cased and each run of white space is one space. Empty when there is none."""
    low = " ".join(text.lower().split())
    found: list[str] = []
    for n, digest in FORBIDDEN_WORD_SHA256:
        grams = {low[i:i + n] for i in range(len(low) - n + 1)}
        found += sorted(g for g in grams if hashlib.sha256(g.encode("utf-8")).hexdigest() == digest)
    return found


def _check_words(text: str, where: str, problems: list[str]) -> None:
    for w in forbidden_words(text):
        problems.append(f"{where}: contains the forbidden word {w!r}")


def validate_summary(s: Any) -> None:
    """Raise SummaryError listing every problem; return None when the summary obeys the contract."""
    p: list[str] = []
    if not _keys(s, {"schema", "source", "kind", "job_dir", "pass_at_1", "trials", "rasch", "aim", "why_both"},
                 "summary", p):
        raise SummaryError(p)
    if s["schema"] != SCHEMA:
        p.append(f"schema must be {SCHEMA!r}")
    if s["source"] not in SOURCES:
        p.append(f"source must be one of {SOURCES}")
    if s["kind"] not in KINDS:
        p.append(f"kind must be one of {KINDS}")
    if s["job_dir"] is not None and not isinstance(s["job_dir"], str):
        p.append("job_dir must be a string or null")
    if not isinstance(s["why_both"], str) or not s["why_both"].strip():
        p.append("why_both must be a non-empty string")
    else:
        _check_words(s["why_both"], "why_both", p)

    trials = s["trials"]
    if not isinstance(trials, list):
        p.append("trials must be a list")
        trials = []
    for k, t in enumerate(trials):
        w = f"trials[{k}]"
        if not _keys(t, {"trial", "task", "performer", "status", "reward", "error", "items"}, w, p):
            continue
        for f in ("trial", "task", "performer"):
            if not isinstance(t[f], str):
                p.append(f"{w}.{f} must be a string")
        _check_error(t["error"], w, p)
        if t["status"] == "scored":
            if t["reward"] not in (0, 1) or isinstance(t["reward"], bool):
                p.append(f"{w}: a scored trial needs reward 0 or 1")
            if t["error"] is not None:
                p.append(f"{w}: a scored trial carries no error")
        elif t["status"] == "error":
            if t["reward"] is not None:
                p.append(f"{w}: an errored trial has reward null, never a number")
            if t["error"] is None:
                p.append(f"{w}: an errored trial needs an error object")
            if t["items"]:
                p.append(f"{w}: an errored trial has no item scores")
        else:
            p.append(f"{w}.status must be one of {TRIAL_STATUSES}")
        if not isinstance(t["items"], dict) or any(v not in (0, 1) or isinstance(v, bool)
                                                    for v in t["items"].values()):
            p.append(f"{w}.items must map item id to 0 or 1")

    pa = s["pass_at_1"]
    if _keys(pa, {"value", "n_total", "n_valid", "n_errored"}, "pass_at_1", p):
        if not _num_or_null(pa["value"]):
            p.append("pass_at_1.value must be a number or null")
        expect = pass_at_1([t for t in trials if isinstance(t, dict) and "status" in t and "reward" in t
                            and (t["status"] != "scored" or t["reward"] in (0, 1))])
        if trials and expect != pa:
            p.append(f"pass_at_1 {pa} does not match the trials {expect}")
        if pa["n_valid"] == 0 and pa["value"] is not None:
            p.append("pass_at_1.value must be null when no trial was scored")

    r = s["rasch"]
    if r is not None and _keys(r, {"engine", "aim_commit", "persons", "items", "error"}, "rasch", p):
        if not isinstance(r["engine"], str) or not isinstance(r["aim_commit"], str):
            p.append("rasch.engine and rasch.aim_commit must be strings")
        if r["error"] is not None and not isinstance(r["error"], str):
            p.append("rasch.error must be a string or null")
        if r["error"] is not None and any(isinstance(q, dict) and q.get("measure") is not None
                                          for q in (r["persons"] or [])):
            p.append("rasch: an error block carries no person measure, never a number")
        for k, q in enumerate(r["persons"] or []):
            w = f"rasch.persons[{k}]"
            if not _keys(q, {"performer", "measure", "se", "status", "note"}, w, p):
                continue
            if q["status"] not in PERSON_STATUSES:
                p.append(f"{w}.status must be one of {PERSON_STATUSES}")
            if not (_num_or_null(q["measure"]) and _num_or_null(q["se"])):
                p.append(f"{w}: measure and se must be finite numbers or null")
            if q["status"] != "estimated" and (q["measure"] is not None or q["se"] is not None):
                p.append(f"{w}: status {q['status']} must carry a null measure and se, never a number")
            if q["status"] == "estimated" and q["measure"] is None:
                p.append(f"{w}: an estimated person needs a measure")
            if q["note"] is not None and not isinstance(q["note"], str):
                p.append(f"{w}.note must be a string or null")
        for k, it in enumerate(r["items"] or []):
            w = f"rasch.items[{k}]"
            if _keys(it, {"item", "mhc_level", "location", "status", "note"}, w, p):
                if not isinstance(it["item"], str):
                    p.append(f"{w}.item must be a string")
                if it["status"] not in ITEM_STATUSES:
                    p.append(f"{w}.status must be one of {ITEM_STATUSES}")
                if not (_num_or_null(it["mhc_level"]) and _num_or_null(it["location"])):
                    p.append(f"{w}: mhc_level and location must be finite numbers or null")
                if it["status"] == "used" and (it["location"] is None or it["mhc_level"] is None):
                    p.append(f"{w}: a used item needs its declared mhc_level and its location")
                if it["status"] != "used" and it["location"] is not None:
                    p.append(f"{w}: status {it['status']} must carry a null location, never a guessed number")
                if it["note"] is not None and not isinstance(it["note"], str):
                    p.append(f"{w}.note must be a string or null")

    a = s["aim"]
    if a is not None and _keys(a, {"measure", "se", "level", "level_status_word", "gates", "judges",
                                   "calibration_version", "row_key", "trial_label", "error"}, "aim", p):
        if not (_num_or_null(a["measure"]) and _num_or_null(a["se"])):
            p.append("aim.measure and aim.se must be finite numbers or null")
        _check_error(a["error"], "aim", p)
        if a["error"] is not None and a["measure"] is not None:
            p.append("aim: an error carries a null measure, never a number")
        if a["trial_label"] != TRIAL_LABEL:
            p.append("aim.trial_label must be the release's own line")
        for k, g in enumerate(a["gates"] or []):
            w = f"aim.gates[{k}]"
            if _keys(g, {"name", "status", "detail"}, w, p) and g["status"] not in GATE_STATUSES:
                p.append(f"{w}.status must be one of {GATE_STATUSES}")
        for k, j in enumerate(a["judges"] or []):
            _keys(j, {"id", "provider", "severity_source"}, f"aim.judges[{k}]", p)
    if p:
        raise SummaryError(p)


# ---------------------------------------------------------------------------------------------------------------
# One entry point for any finished Harbor job folder: the UI backend and bin/aim-deploy
# call this; it dispatches by job type (answer-key or AIM judge-panel) and never scores anything itself.
# ---------------------------------------------------------------------------------------------------------------

def job_kind(job_dir) -> tuple[str, bool]:
    """(``"seat_panel"`` | ``"aim_panel"`` | ``"answer_key"``, is_regrade) from the job's own config.json.

    An AIM judge-panel job names the host-side verifier in ``verifier.import_path``
    (harbor/models/trial/config.py:359-391); a regrade job lists ``source_jobs`` (harbor/models/job/config.py:331-346).
    A seat job names the seat verifier (``:AimSeatVerifier``); that rule is tested first.
    """
    import json
    from pathlib import Path

    cfg_path = Path(job_dir) / "config.json"
    cfg = json.loads(cfg_path.read_text(encoding="utf-8")) if cfg_path.is_file() else {}
    imp = str(((cfg.get("verifier") or {}).get("import_path")) or "")
    if imp.endswith(":AimSeatVerifier"):
        kind = "seat_panel"
    else:
        kind = "aim_panel" if imp.endswith(":AimVerifier") else "answer_key"
    return kind, bool(cfg.get("source_jobs"))


def summarize_job(job_dir, *, source: str = "live", kind: Optional[str] = None) -> dict:
    """The ``aim_harbor.summary.v1`` document of a finished Harbor job folder.

    Answer-key jobs go through Track A's sweep (pass@1 + the Rasch measure from the AIM Deploy inverted-CAT
    engine with declared MHC item levels, aim_harbor/icat.py); AIM judge-panel jobs through
    Track B's ``aim_results.summary_from_job``. Both outputs are checked here against this module's validator too.
    A seat job returns its own document instead (schema ``aim_harbor.seat_summary.v1``,
    ``seat_results.seat_summary_from_job``), which never passes through this module's validator.
    """
    jk, is_regrade = job_kind(job_dir)
    if jk == "seat_panel":
        from aim_harbor import seat_results
        return seat_results.seat_summary_from_job(job_dir)
    out_kind = kind or ("regrade" if is_regrade else jk)
    if jk == "aim_panel":
        from aim_harbor import aim_results
        doc = aim_results.summary_from_job(job_dir, kind=out_kind, source=source)
    else:
        from aim_harbor import sweep
        doc = sweep.sweep(job_dir, source=source, kind=out_kind)
    validate_summary(doc)
    return doc
