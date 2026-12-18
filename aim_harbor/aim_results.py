"""The result summary (schema aim_harbor.summary.v1) for AIM judge-panel jobs and Mode 1 text scores.

This module builds the 'aim' block and the full summary dict itself and checks both with its own validator for the
schema aim_harbor.summary.v1; aim_harbor/summary.py (summarize_job) checks the result again with that module's validator.

Rules carried from the result summary schema: an error is always an error object with null numbers, never 0; pass@1 counts scored
trials only and is null when none is scored; a gate AIM does not report is "not_reported", never "pass".
Standard library only.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Optional

from aim_harbor.contract import TRIAL_LABEL

SCHEMA = "aim_harbor.summary.v1"
KINDS = ("answer_key", "aim_panel", "aim_text", "import", "regrade")
GATE_STATUSES = ("pass", "fail", "not_reported")
BLOCK_FILE = "aim_block.json"
WHY_BOTH = ("Harbor runs each task and keeps the agent's work product; the open-source AIM Deploy release scorer reads "
            "the judges' ratings of that work product and places it on the Model of Hierarchical Complexity (MHC) "
            "scale with a measure and its SE. The pass flag says whether the level on the MHC scale is at or above "
            "the chosen level (location only: the release's level test is held); trials AIM could not score are "
            "errors and are left out of pass@1, never counted as 0.")
AIM_KEYS = ("measure", "se", "level", "level_status_word", "gates", "judges", "calibration_version", "row_key",
            "trial_label", "error")
SUMMARY_KEYS = ("schema", "source", "kind", "job_dir", "pass_at_1", "trials", "rasch", "aim", "why_both")


class SummaryInvalid(ValueError):
    pass


def _num_or_none(x) -> bool:
    return x is None or (isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x))


def _str_or_none(x) -> bool:
    return x is None or isinstance(x, str)


def _error_obj(e) -> bool:
    return e is None or (isinstance(e, dict) and sorted(e) == ["message", "type"]
                         and all(isinstance(v, str) for v in e.values()))


def validate_aim_block(b: dict) -> dict:
    if not isinstance(b, dict) or sorted(b) != sorted(AIM_KEYS):
        raise SummaryInvalid(f"aim block keys must be exactly {AIM_KEYS}")
    for k in ("measure", "se"):
        if not _num_or_none(b[k]):
            raise SummaryInvalid(f"aim.{k} must be a finite number or null")
    for k in ("level", "level_status_word", "calibration_version", "row_key"):
        if not _str_or_none(b[k]):
            raise SummaryInvalid(f"aim.{k} must be a string or null")
    if b["trial_label"] != TRIAL_LABEL:
        raise SummaryInvalid("aim.trial_label must be the release's own line")
    if not _error_obj(b["error"]):
        raise SummaryInvalid("aim.error must be {type, message} or null")
    if b["error"] is not None and (b["measure"] is not None or b["se"] is not None):
        raise SummaryInvalid("an errored aim block carries null numbers, never 0")
    if not isinstance(b["gates"], list) or any(
            not isinstance(g, dict) or sorted(g) != ["detail", "name", "status"] or g["status"] not in GATE_STATUSES
            or not isinstance(g["name"], str) or not _str_or_none(g["detail"]) for g in b["gates"]):
        raise SummaryInvalid("aim.gates must be [{name, status pass|fail|not_reported, detail}]")
    if not isinstance(b["judges"], list) or any(
            not isinstance(j, dict) or sorted(j) != ["id", "provider", "severity_source"]
            or not all(isinstance(v, str) for v in j.values()) for j in b["judges"]):
        raise SummaryInvalid("aim.judges must be [{id, provider, severity_source}] strings")
    return b


def validate_summary(doc: dict) -> dict:
    if not isinstance(doc, dict) or sorted(doc) != sorted(SUMMARY_KEYS):
        raise SummaryInvalid(f"summary keys must be exactly {SUMMARY_KEYS}")
    if doc["schema"] != SCHEMA or doc["source"] not in ("live", "recorded_example") or doc["kind"] not in KINDS:
        raise SummaryInvalid("schema, source or kind is not one of the contract's values")
    p = doc["pass_at_1"]
    if not isinstance(p, dict) or sorted(p) != ["n_errored", "n_total", "n_valid", "value"]:
        raise SummaryInvalid("pass_at_1 must be {value, n_total, n_valid, n_errored}")
    if p["n_valid"] == 0 and p["value"] is not None:
        raise SummaryInvalid("pass_at_1.value must be null when no trial is scored")
    if not _num_or_none(p["value"]) or p["n_total"] != p["n_valid"] + p["n_errored"]:
        raise SummaryInvalid("pass_at_1 counts do not add up")
    for t in doc["trials"]:
        if sorted(t) != ["error", "items", "performer", "reward", "status", "task", "trial"]:
            raise SummaryInvalid("trial keys")
        if t["status"] not in ("scored", "error") or t["reward"] not in (0, 1, None):
            raise SummaryInvalid("trial status/reward")
        if t["status"] == "error" and (t["reward"] is not None or t["error"] is None):
            raise SummaryInvalid("an errored trial has reward null and an error object, never 0")
        if t["status"] == "scored" and (t["reward"] is None or t["error"] is not None):
            raise SummaryInvalid("a scored trial has a reward and no error")
        if not _error_obj(t["error"]):
            raise SummaryInvalid("trial error object")
    if doc["aim"] is not None:
        validate_aim_block(doc["aim"])
    if not isinstance(doc["why_both"], str):
        raise SummaryInvalid("why_both must be a string")
    return doc


def aim_block(block: dict) -> dict:
    """Only the contract keys of a block (drops nothing the contract names; validates)."""
    return validate_aim_block({k: block.get(k) for k in AIM_KEYS})


def _pass_at_1(trials: list) -> dict:
    scored = [t for t in trials if t["status"] == "scored"]
    return {"value": (sum(t["reward"] for t in scored) / len(scored)) if scored else None,
            "n_total": len(trials), "n_valid": len(scored), "n_errored": len(trials) - len(scored)}


def _performer(cfg: dict) -> str:
    agent = (cfg or {}).get("agent") or {}
    return str(agent.get("name") or agent.get("import_path") or "unknown")


def trial_row(trial_dir: Path) -> tuple:
    """(contract trial row, aim block or None) from one Harbor trial folder."""
    trial_dir = Path(trial_dir)
    res = json.loads((trial_dir / "result.json").read_text())
    cfg = json.loads((trial_dir / "config.json").read_text()) if (trial_dir / "config.json").is_file() else {}
    exc = res.get("exception_info")
    rewards = (res.get("verifier_result") or {}).get("rewards") if isinstance(res.get("verifier_result"), dict) else None
    block_doc = None
    bf = trial_dir / "verifier" / BLOCK_FILE
    if bf.is_file():
        block_doc = json.loads(bf.read_text()).get("aim")
    row = {"trial": res.get("trial_name") or trial_dir.name, "task": res.get("task_name") or "", "performer":
           _performer(cfg), "status": "error", "reward": None, "error": None, "items": {}}
    scored = (exc is None and isinstance(rewards, dict) and rewards.get("aim_scored") == 1
              and rewards.get("reward") in (0, 1) and res.get("reward_valid", True) is not False)
    if scored:
        row.update(status="scored", reward=int(rewards["reward"]))
    else:
        if exc:
            row["error"] = {"type": str(exc.get("exception_type")), "message": str(exc.get("exception_message"))}
        else:
            row["error"] = {"type": "NoReward", "message": "the trial produced no AIM reward"}
    block = aim_block(block_doc) if isinstance(block_doc, dict) else None
    if block is not None and not scored and block["error"] is None:
        # The verifier wrote a success block but the trial still errored afterwards: nothing in that block may be
        # shown as a result (no level, no status word, no gate verdict), only the error.
        block = dict(block, measure=None, se=None, level=None, level_status_word=None, error=row["error"],
                     gates=[{"name": g.get("name"), "status": "not_reported",
                             "detail": "the trial errored after AIM answered; no gate result is shown"}
                            for g in block.get("gates") or []])
        block = aim_block(block)
    return row, block


def summary_from_job(job_dir: Path, *, kind: str = "aim_panel", source: str = "live",
                     focus_trial: Optional[str] = None) -> dict:
    """The summary of one Harbor job folder. The 'aim' block is the focus trial's (or the only trial's).

    A job folder without its own result.json (crashed or unfinished) RAISES: it is never summarized as an empty run.
    With several trials and no focus trial the 'aim' block is null, because the schema carries one level; the UI then
    says that per-trial levels are not shown (render.level_block), never that no AIM panel was used. Each trial's own
    block is in <trial>/verifier/aim_block.json."""
    job_dir = Path(job_dir)
    if not (job_dir / "result.json").is_file():
        raise FileNotFoundError(f"not a finished Harbor job folder (no result.json): {job_dir}")
    rows, blocks = [], {}
    for d in sorted(p for p in job_dir.iterdir() if p.is_dir() and (p / "result.json").is_file()):
        row, block = trial_row(d)
        rows.append(row)
        blocks[row["trial"]] = block
    focus = focus_trial or (rows[0]["trial"] if len(rows) == 1 else None)
    doc = {"schema": SCHEMA, "source": source, "kind": kind, "job_dir": str(job_dir), "pass_at_1": _pass_at_1(rows),
           "trials": rows, "rasch": None, "aim": blocks.get(focus) if focus else None, "why_both": WHY_BOTH}
    return validate_summary(doc)


def summary_for_text(block: dict, *, source: str = "live") -> dict:
    """Mode 1 (one text scored through release_score.score_text, the open-source release scorer): no Harbor trials."""
    doc = {"schema": SCHEMA, "source": source, "kind": "aim_text", "job_dir": None,
           "pass_at_1": {"value": None, "n_total": 0, "n_valid": 0, "n_errored": 0}, "trials": [], "rasch": None,
           "aim": aim_block(block), "why_both": WHY_BOTH}
    return validate_summary(doc)


CARRIED_VERIFIER_KWARGS = ("severities", "severity_level", "waypoint", "expected_calibration_version")


def _carry_source_kwargs(tpl: str, src: Path) -> str:
    """Carry the source job's own verifier kwargs (severities, waypoint, calibration pin) into the regrade config, so a
    job run with other severities regrades with the SAME inputs instead of the template's 0.0 placeholders (which the
    row store would refuse as a mixed row). JSON values are valid YAML flow scalars/mappings.
    A source job without a readable config.json, or whose verifier is not AimVerifier, keeps the template values."""
    try:
        ver = (json.loads((src / "config.json").read_text()).get("verifier") or {})
    except (OSError, ValueError):
        return tpl
    if ver.get("import_path") != "aim_harbor.verifier:AimVerifier" or not isinstance(ver.get("kwargs"), dict):
        return tpl
    kw = ver["kwargs"]
    lines = tpl.splitlines(keepends=True)
    for name in CARRIED_VERIFIER_KWARGS:
        if kw.get(name) is None:
            continue
        new = f"    {name}: {json.dumps(kw[name], sort_keys=True)}\n"
        idx = [i for i, ln in enumerate(lines) if ln.startswith(f"    {name}:")]
        if idx:
            lines[idx[0]] = new
        else:                                   # not in the template (the calibration pin): after timeout_s
            at = [i for i, ln in enumerate(lines) if ln.startswith("    timeout_s:")]
            if not at:
                raise ValueError(f"regrade template has no verifier timeout_s line to carry {name} after")
            lines.insert(at[0] + 1, new)
    return "".join(lines)


def write_regrade_config(source_job_dir: Path, out_path: Path) -> Path:
    """A concrete copy of harbor/job_configs/aim_panel_regrade.yaml for one source job (create-only), with the source
    job's own severities, waypoint and calibration pin carried over (_carry_source_kwargs)."""
    from aim_harbor import paths
    tpl = (paths.REPO_ROOT / "harbor" / "job_configs" / "aim_panel_regrade.yaml").read_text()
    src = Path(source_job_dir).resolve()
    if not (src / "result.json").is_file():
        raise ValueError(f"not a finished Harbor job folder: {src}")
    text = _carry_source_kwargs(tpl.replace("__SOURCE_JOB_DIR__", json.dumps(str(src))), src)
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "x") as f:
        f.write(text)
    return out
