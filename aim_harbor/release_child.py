"""Child process that calls the OPEN-SOURCE release scorer in this repo. Runs in .venv (numpy), never in Harbor's process.

Started by aim_harbor.release_score.run_release (stdlib, which the Harbor verifier and the UI import) as
    .venv/bin/python -B -m aim_harbor.release_child          (cwd and PYTHONPATH = the repo root)
It reads ONE JSON request on stdin and prints ONE JSON answer on stdout. It computes nothing about measurement itself:
every number comes from a release function, cited by module and name.

Request:  {"ratings": [[judge_id, category], ...], "lambdas": {judge_id: lambda}}
          lambdas are ALREADY in the release's sign (positive = lenient, aim.deploy.severity.shifted_steps). The one
          function that turns a stored or entered severity (positive = harsh) into a lambda is
          aim_harbor.release_score.release_lambda; this child never flips a sign.
Answer:   {"ok": {...}} | {"no_estimate": {...}} | {"error": {"kind", "code", "class", "message"}}

Release calls (aim/ is never edited):
  steps          data/step_values_oct25.json judges[j]["steps_scoring"] (data/README.md; README.md "Score a real text")
  score          aim.deploy.severity.estimate_theta_with_caller_severities, which returns the
                 LabeledScore (theta, se, method) with severity.RESULT_LABEL; its refusals run first:
                 no ratings / missing severity (severity.require_caller_severities), category outside 0..8
                 (severity.require_valid_rating_categories)
  stop reason    aim.deploy.severity._stop_reason(theta, method, grid) on the default grid
                 ScaleSteps("", {}).grid_nodes(), the grid severity.estimate_theta uses when grid is
                 None; EXTREME / OUT_OF_CALIBRATED_RANGE are severity.NULL_ESTIMATE_STOP_REASONS:
                 no estimate, so no number leaves this child
  engine pins    aim.deploy.engine_loader.pinned_engine() verifies the engine's git blob pins
  cut mapping    aim.deploy.cut_se.load_cut_se() (refuses unless the file matches its
                 certification) and cut_se.cuts_not_certified; level k = cuts.order_of(theta)
                 (aim.deploy.cuts_source); band word cut_se.band_label on the cut orders
                 (cuts_source.CUT_ORDERS); zone words aim.deploy.ladder.zone_of
  claim hold     the release's level-claim switch in aim/deploy/ladder.py (ladder.HOLD_FIX_LANDED): off means the
                 ladder makes no level claim (ladder.require_results_released)
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
STEP_VALUES_FILE = REPO / "data" / "step_values_oct25.json"
STEP_VALUES_SCHEMA = "aim.deploy.step_values.v1"


def _err(kind: str, code: str, exc_or_msg) -> dict:
    cls = type(exc_or_msg).__name__ if isinstance(exc_or_msg, BaseException) else ""
    return {"error": {"kind": kind, "code": code, "class": cls, "message": str(exc_or_msg)}}


def answer(req: dict) -> dict:
    try:
        from aim.deploy import cut_se as CSE
        from aim.deploy import cuts_source as CS
        from aim.deploy import ladder as LD
        from aim.deploy import severity as SV
        from aim.deploy.engine_loader import PinnedEngineMismatch, pinned_engine
    except Exception as e:  # noqa: BLE001 - the release package itself is missing or broken
        return _err("preflight", "RELEASE_IMPORT_FAILED", e)

    # ---- preflight: the release's own files and pins (anchor checks)
    try:
        steps_bytes = STEP_VALUES_FILE.read_bytes()
        steps_doc = json.loads(steps_bytes)
    except (OSError, ValueError) as e:
        return _err("preflight", "STEP_VALUES_UNREADABLE", e)
    if not isinstance(steps_doc, dict) or steps_doc.get("schema") != STEP_VALUES_SCHEMA:
        return _err("preflight", "STEP_VALUES_SCHEMA", f"{STEP_VALUES_FILE.name} is not {STEP_VALUES_SCHEMA}")
    try:
        cuts = CSE.load_cut_se()
    except CSE.CutSeRefused as e:
        return _err("preflight", e.code, e)
    why = CSE.cuts_not_certified(cuts)
    if why is not None:
        return _err("preflight", "CUT_SE_NOT_CERTIFIED", why)
    try:
        pinned_engine()
    except PinnedEngineMismatch as e:
        return _err("preflight", "PINNED_ENGINE_MISMATCH", e)

    # ---- the judges: every judge must have a step row (never dropped, never defaulted)
    ratings = req.get("ratings")
    lambdas = req.get("lambdas")
    if not isinstance(ratings, list) or not isinstance(lambdas, dict):
        return _err("request", "BAD_REQUEST", "ratings must be a list and lambdas an object")
    table = steps_doc.get("judges") or {}
    judges = list(dict.fromkeys(str(r[0]) for r in ratings if isinstance(r, list) and r))
    missing = [j for j in judges if not isinstance((table.get(j) or {}).get("steps_scoring"), list)]
    if missing:
        return _err("judge", "JUDGE_STEPS_MISSING",
                    f"no step values in {STEP_VALUES_FILE.name} for judge(s): {', '.join(missing)}; a judge without "
                    f"step values is never dropped or replaced")
    rows = [(str(j), table[str(j)]["steps_scoring"], c) for j, c in ratings]

    # ---- score: the release's public entry (its refusals come first, unchanged)
    try:
        score = SV.estimate_theta_with_caller_severities(rows, lambdas)
    except SV.CallerSeveritiesRequired as e:
        # A judge with no severity entered is an input the caller did not supply, not a release gate verdict on the
        # ratings: reported as a preflight failure Still an error, never a 0.
        return _err("preflight", getattr(e, "code", type(e).__name__), e)
    except SV.SeverityError as e:
        return _err("gate", getattr(e, "code", type(e).__name__), e)
    theta, se, method = tuple(score)
    grid = SV.ScaleSteps("", {}).grid_nodes()
    stop = SV._stop_reason(float(theta), str(method), grid)
    files = {"step_values_sha256": hashlib.sha256(steps_bytes).hexdigest(), "cut_se_sha256": cuts.file_sha256}
    common = {"method": str(method), "stop_reason": stop, "result_label": score.result_label, "files": files,
              "judges": judges, "n_ratings": len(rows), "ladder_held": not bool(LD.HOLD_FIX_LANDED),
              "ladder_levels": list(CSE.LADDER_LEVELS), "cut_orders": list(CS.CUT_ORDERS),
              "cut_se_cert_id": CSE.CERT_ID, "scope_label": CSE.SCOPE_LABEL}
    if stop in SV.NULL_ESTIMATE_STOP_REASONS:
        return {"no_estimate": common}
    k = int(cuts.order_of(float(theta)))
    word = str(CSE.band_label(cuts, k)) if k in CS.CUT_ORDERS else None
    return {"ok": dict(common, theta=float(theta), se=float(se), level_order=k, band_label=word,
                       zone=str(LD.zone_of(k)), cut_se_at_level=cuts.se(k) if k in CS.CUT_ORDERS else None)}


def main() -> int:
    try:
        req = json.loads(sys.stdin.read() or "null")
    except ValueError as e:
        print(json.dumps(_err("request", "BAD_REQUEST", e)))
        return 0
    try:
        out = answer(req if isinstance(req, dict) else {})
    except Exception as e:  # noqa: BLE001 - reported to the parent as an unexpected error, never a number
        out = _err("unexpected", "UNEXPECTED", e)
    print(json.dumps(out, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
