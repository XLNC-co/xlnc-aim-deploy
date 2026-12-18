"""Sweep a finished Harbor answer-key job: trials -> pass@1 (first) -> Rasch measures (AIM Deploy inverted CAT).

Usage:
    .venv/bin/python -B -m aim_harbor.sweep JOB_DIR [-o SUMMARY.json] [--source live|recorded_example]

What it reads (harbor 0.28.0 output layout, verified on real Harbor jobs):
- ``<job>/<trial>/result.json`` (TrialResult, harbor/models/trial/result.py:96-125): ``task_name``, ``trial_name``,
  ``config.agent`` (name / import_path / model_name / kwargs), ``exception_info``, ``reward_valid``,
  ``verifier_result.rewards``;
- ``<job>/<trial>/verifier/reward.json`` (as a cross-check) and ``verifier/grade_error.json`` (our grader's own
  note on a missing/empty/unparseable answers file).

Trial status. A trial is ``scored`` only when the verifier produced a valid reward (``verifier_result.rewards``
present, ``reward_valid`` not false, ``reward`` 0 or 1). Anything else is an ``error`` with an error object and a
null reward; it is excluded from pass@1 and from the response matrix, never scored 0. Harbor itself raises
RewardFileNotFoundError when the grader wrote no reward (harbor/verifier/verifier.py:311-317) and records
``verifier_result: null`` plus ``exception_info``.

Performer identity. Harbor groups every trial of one agent class under one eval key (``<agent name>__<dataset>``),
so custom agents that differ only by kwargs collapse there. The sweep names a performer by
``config.agent.kwargs.performer`` when set, else the agent name (or import path), with ``:model`` appended when a
model is configured.

Rasch (no AIM Pipeline code). Each performer's measure is estimated by the
release's own inverted-CAT engine, ``aim.deploy.pinned_engine.engine._mle_theta_se`` (Fisherian MLE, SE =
1/sqrt(test information)), imported in-process from this repository's ``aim`` package. Item locations are NOT fitted
from the data: each comes from its task's declared MHC level (task.toml ``[metadata] mhc_level`` or
``item_mhc_levels``) through ``mhc_to_logit`` (center 10.5, 0.8 logits per stage). An item
with no declared level is listed as NO_DECLARED_LEVEL and left out; a performer with no finite estimate (all right, all
wrong) is extreme_high / extreme_low with a null measure. All of it lives in ``aim_harbor/icat.py``. The task folder is
the trial's ``config.task.path`` (result.json), resolved against the repo root when relative.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from aim_harbor import icat, summary

ITEM_PREFIX = "item__"
RATER_ID = "harbor-answer-key"
MESSAGE_CLIP = 600


# ---------------------------------------------------------------------------------------------------------------
# Reading a Harbor job folder
# ---------------------------------------------------------------------------------------------------------------

def performer_label(result: dict) -> str:
    agent = ((result.get("config") or {}).get("agent")) or {}
    kwargs = agent.get("kwargs") or {}
    if kwargs.get("performer"):
        return str(kwargs["performer"])
    name = agent.get("name") or agent.get("import_path") or ((result.get("agent_info") or {}).get("name")) or "unknown"
    model = agent.get("model_name")
    return f"{name}:{model}" if model else str(name)


def trial_dirs(job_dir: Path) -> list[Path]:
    job_dir = Path(job_dir)
    if not (job_dir / "result.json").is_file():
        raise FileNotFoundError(f"not a Harbor job folder (no result.json): {job_dir}")
    return sorted(d for d in job_dir.iterdir() if d.is_dir() and (d / "result.json").is_file())


def _clip(text: str) -> str:
    text = str(text)
    return text if len(text) <= MESSAGE_CLIP else text[:MESSAGE_CLIP] + " ..."


def read_trial(trial_dir: Path) -> dict:
    """One summary-schema trial row from a Harbor trial folder."""
    trial_dir = Path(trial_dir)
    res = json.loads((trial_dir / "result.json").read_text(encoding="utf-8"))
    task = str(res.get("task_name") or trial_dir.name.split("__")[0])
    row = {"trial": str(res.get("trial_name") or trial_dir.name), "task": task, "performer": performer_label(res),
           "status": "error", "reward": None, "error": None, "items": {}}
    exc = res.get("exception_info")
    vr = res.get("verifier_result") or {}
    rewards = vr.get("rewards") if isinstance(vr, dict) else None
    grade_err = trial_dir / "verifier" / "grade_error.json"
    grader_note = None
    if grade_err.is_file():
        try:
            g = json.loads(grade_err.read_text(encoding="utf-8"))
            grader_note = f"grader: {g.get('error_type')}: {g.get('message')}"
        except ValueError:
            grader_note = "grader: unreadable grade_error.json"

    def fail(etype: str, msg: str) -> dict:
        if grader_note:
            msg = f"{grader_note}. Harbor: {msg}" if msg else grader_note
        row["error"] = summary.error_obj(etype, _clip(msg))
        return row

    if not rewards:
        if exc:
            return fail(exc.get("exception_type") or "Error", exc.get("exception_message") or "")
        return fail("NoVerifierResult", "the trial has no verifier result")
    if res.get("reward_valid") is False:
        et = (exc or {}).get("exception_type") or "RewardInvalid"
        return fail(et, (exc or {}).get("exception_message") or "Harbor marked the reward invalid")
    if exc:
        # Harbor keeps a VALID reward after some agent exceptions (NonZeroAgentExitCodeError, AgentTimeoutError ...:
        # harbor/models/trial/error_policy.py:100-110). Result rule: a trial that ended in an error is excluded, never
        # scored, so such a trial is an error here (and in pass@1, the Rasch matrix and the importer, which all use
        # this function), with Harbor's exception shown. This is stricter than Harbor's own pass@k.
        return fail(exc.get("exception_type") or "Error",
                    (exc.get("exception_message") or "") + " (Harbor kept a reward for this trial; it is excluded "
                                                            "because the trial ended in an error)")
    reward = rewards.get("reward")
    if isinstance(reward, bool) or reward not in (0, 1):
        return fail("RewardInvalid", f"reward {reward!r} is not 0 or 1")
    items = {}
    for k, v in rewards.items():
        if k.startswith(ITEM_PREFIX):
            if isinstance(v, bool) or v not in (0, 1):
                return fail("RewardInvalid", f"item score {k}={v!r} is not 0 or 1")
            items[f"{task}/{k[len(ITEM_PREFIX):]}"] = int(v)
    row.update(status="scored", reward=int(reward), items=dict(sorted(items.items())))
    return row


def read_job(job_dir: Path) -> list[dict]:
    rows = [read_trial(d) for d in trial_dirs(job_dir)]
    return sorted(rows, key=lambda r: (r["performer"], r["task"], r["trial"]))


def response_rows(trials: list[dict]) -> list[tuple]:
    """(performer, item, rater, score) for every item of every scored trial; errored trials contribute nothing."""
    out = []
    for t in trials:
        if t["status"] != "scored":
            continue
        for item, score in sorted(t["items"].items()):
            out.append((t["performer"], item, RATER_ID, int(score)))
    return out


# ---------------------------------------------------------------------------------------------------------------
# Rasch: the release's inverted-CAT engine with declared MHC item levels (aim_harbor/icat.py)
# ---------------------------------------------------------------------------------------------------------------

def item_levels(job_dir: Path, trials: list[dict]) -> dict[str, dict]:
    """item id -> {item, mhc_level, location, status, note} from the task folders the job's trials ran."""
    items = {i for t in trials if t["status"] == "scored" for i in t["items"]}
    return icat.job_item_levels(Path(job_dir), items)


def rasch_fit(trials: list[dict], job_dir: Path) -> dict:
    """The summary's ``rasch`` block for the scored 0/1 answers of these trials (errored trials excluded)."""
    return rasch_from_rows(response_rows(trials), sorted({t["performer"] for t in trials}), item_levels(job_dir, trials))


def rasch_from_rows(rows: list[tuple], performers: list[str], levels: dict[str, dict]) -> dict:
    """The ``rasch`` block for (performer, item, rater, score 0/1) rows with the given item levels (icat.rasch_block).
    Never raises on data problems; an item with no declared level is listed as NO_DECLARED_LEVEL, never guessed."""
    return icat.rasch_block(rows, performers, levels)


# ---------------------------------------------------------------------------------------------------------------
# Entry points
# ---------------------------------------------------------------------------------------------------------------

def sweep(job_dir: Path, *, source: str = "live", kind: str = "answer_key") -> dict:
    trials = read_job(Path(job_dir))
    if not trials:
        raise ValueError(f"no trials in {job_dir}")
    # pass@1 first (build_summary computes it from the trials), then the Rasch fit beside it.
    return summary.build_summary(kind=kind, source=source, job_dir=str(Path(job_dir).resolve()), trials=trials,
                                 rasch=rasch_fit(trials, Path(job_dir)), aim=None)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Sweep a Harbor answer-key job into aim_harbor.summary.v1 JSON.")
    ap.add_argument("job_dir")
    ap.add_argument("-o", "--out", help="write the summary here (default: stdout)")
    ap.add_argument("--source", choices=summary.SOURCES, default="live")
    ap.add_argument("--kind", choices=("answer_key", "regrade"), default="answer_key")
    args = ap.parse_args(argv)
    s = sweep(Path(args.job_dir), source=args.source, kind=args.kind)
    text = json.dumps(s, indent=2, sort_keys=False)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(text + "\n", encoding="utf-8")
        p = s["pass_at_1"]
        print(f"pass@1 {p['value']} over {p['n_valid']} scored trials ({p['n_errored']} errored); "
              f"summary written to {args.out}")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
