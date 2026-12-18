"""Track B end to end with REAL Harbor 0.28.0 (Docker, oracle agent), the OPEN-SOURCE release scorer and FAKE JUDGES.

Open-source AIM Deploy only. Proves: the host-side verifier selected by job config scores through
aim.deploy.severity.estimate_theta_with_caller_severities (equal to a direct call to 1e-9); errors excluded (never 0);
a genuine 0 kept; regrade (and a regrade of a regrade) with no agent re-run gives the identical level and SE and no
second row; CLI `harbor job regrade --verifier`; a preflight failure errors every trial. $0: fake judges, no key.
One Harbor job at a time (n_concurrent_trials 1). Job folders go to the work folder's jobs/ folder.

Run: .venv/bin/python -B -m pytest -q -p no:cacheprovider tests_harbor/test_track_b_release_e2e.py   (several minutes)
"""
from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

import pytest

from aim_harbor import aim_results as R
from aim_harbor import paths, release_score as RS, runner
from aim_harbor import severity_table as ST

REPO = paths.REPO_ROOT
CONFIG = REPO / "harbor" / "job_configs" / "aim_panel.yaml"
FIX = REPO / "harbor" / "datasets" / "aim-panel-fixture"
STEPS = json.loads((REPO / "data" / "step_values_oct25.json").read_text())["judges"]
# The shipped job config uses the published table r3 at the waypoint L10.
SEV = ST.severities_for(["mistral-small-3-2-24b-instruct", "z-ai-glm-5-3-flash"], "L10")
EXPECT = {"aim-panel-a": ("scored", 1), "aim-panel-b": ("scored", 0), "aim-panel-gatefail": ("AimGateFailed", None),
          "aim-panel-nofixture": ("AimJudgeError", None), "aim-panel-empty": ("AimEmptyArtifact", None)}

pytestmark = [pytest.mark.docker,
              pytest.mark.skipif(not paths.harbor_bin().exists() or shutil.which("docker") is None,
                                 reason="Harbor venv or Docker missing")]


def outcomes(job_dir: Path) -> dict:
    out = {}
    for d in sorted(p for p in job_dir.iterdir() if p.is_dir() and (p / "result.json").is_file()):
        res = json.loads((d / "result.json").read_text())
        exc = res.get("exception_info")
        rw = (res.get("verifier_result") or {}).get("rewards")
        out[res["task_name"]] = {"dir": d, "status": exc["exception_type"] if exc else "scored",
                                 "reward": None if rw is None else rw.get("reward"), "rewards": rw}
    return out


def direct(task: str):
    from aim.deploy.severity import estimate_theta_with_caller_severities
    text = (FIX / task / "solution" / "work_product.txt").read_bytes()
    rows = RS.fake_ratings(text)["ratings"]
    return estimate_theta_with_caller_severities([(j, STEPS[j]["steps_scoring"], c) for j, c in rows],
                                                 {j: RS.release_lambda(v) for j, v in SEV.items()})


@pytest.fixture(scope="module")
def ctx():
    stamp = time.strftime("%Y%m%d-%H%M%S")
    state = paths.WORK_DIR / "aim-release-state" / f"e2e-{stamp}"
    state.mkdir(parents=True)
    return {"stamp": stamp, "state": state, "env": {RS.STATE_ENV: str(state)}}


@pytest.fixture(scope="module")
def first_job(ctx):
    run = runner.run_job(config=CONFIG, job_name=f"aim-panel-release-{ctx['stamp']}", timeout=3600,
                         env_extra=ctx["env"])
    return run.job_dir


def rows_in(ctx) -> int:
    return len(list((ctx["state"] / "release_rows").glob("*.json")))


def test_job_scores_through_the_release_errors_excluded_genuine_zero_kept(ctx, first_job):
    got = outcomes(first_job)
    assert {t: (o["status"], o["reward"]) for t, o in got.items()} == EXPECT
    for task, lvl in (("aim-panel-a", "L10"), ("aim-panel-b", "L8")):
        rw, d = got[task]["rewards"], direct(task)
        # rewards are only the decision and the scored flag; the numbers are in aim_block.json
        assert set(rw) == {"reward", "aim_scored"} and rw["aim_scored"] == 1
        blk = json.loads((got[task]["dir"] / "verifier" / "aim_block.json").read_text())["aim"]
        assert abs(blk["measure"] - d[0]) <= 1e-9 and abs(blk["se"] - d[1]) <= 1e-9 and blk["level"] == lvl
        assert {g["status"] for g in blk["gates"]} == {"not_reported"}       # the release reports no gate verdict
    assert rows_in(ctx) == 2                                              # a and b; refused rows store nothing
    doc = R.summary_from_job(first_job, focus_trial=got["aim-panel-a"]["dir"].name)
    assert doc["pass_at_1"] == {"value": 0.5, "n_total": 5, "n_valid": 2, "n_errored": 3}
    a = doc["aim"]
    assert a["level"] == "L10" and a["level_status_word"] == "TENTATIVE" and a["error"] is None
    assert a["calibration_version"] == RS.calibration_version()
    assert all(j["severity_source"].startswith("Severity: published table r3, L10 (")
               for j in a["judges"])                                      # the published table, not "you entered"
    assert {g["name"]: g["status"] for g in a["gates"]}["level_claim"] == "not_reported"
    whole = R.summary_from_job(first_job)                                 # 5 trials, no focus: no single level
    assert whole["aim"] is None and whole["kind"] == "aim_panel"
    errs = {t["task"]: t for t in whole["trials"] if t["status"] == "error"}
    assert all(t["reward"] is None and t["error"] for t in errs.values())
    assert "RATING_CATEGORY_OUT_OF_RANGE" in errs["aim-panel-gatefail"]["error"]["message"]
    jr = json.loads((first_job / "result.json").read_text())
    metrics = [m for e in jr["stats"]["evals"].values() for m in e.get("metrics", [])]
    assert metrics[0] == {"n_received": 2, "n_valid": 2, "n_not_scored": 0, "n_genuine_zero": 1,
                          "pass_at_1": 0.5}, metrics
    for o in got.values():                                               # the oracle ran in the source job
        assert (o["dir"] / "agent" / "oracle.txt").is_file()


def _check_regrade(ctx, src_job: Path, new_job: Path):
    src, new = outcomes(src_job), outcomes(new_job)
    for task, (status, reward) in EXPECT.items():
        assert (new[task]["status"], new[task]["reward"]) == (status, reward), (task, new[task])
        if status == "scored":
            assert new[task]["rewards"] == src[task]["rewards"]             # {reward, aim_scored}, identical
            blk = json.loads((new[task]["dir"] / "verifier" / "aim_block.json").read_text())
            sblk = json.loads((src[task]["dir"] / "verifier" / "aim_block.json").read_text())
            assert blk["reused_row"] is True and blk["aim"] == sblk["aim"]   # same row key, level, measure, SE
            assert blk["details"]["severities"] == sblk["details"]["severities"]
        cfg = json.loads((new[task]["dir"] / "config.json").read_text())
        assert cfg["source_trial"]["action"] == "regrade"
        res = json.loads((new[task]["dir"] / "result.json").read_text())
        assert res["agent_execution"] is None and res["agent_setup"] is None and res["environment_setup"] is None
        assert (new[task]["dir"] / "agent" / "oracle.txt").read_bytes() == \
            (src[task]["dir"] / "agent" / "oracle.txt").read_bytes()
    assert rows_in(ctx) == 2                                              # still one row per scored work product


def test_regrade_config_route_same_level_no_rerun_no_duplicate_row(ctx, first_job):
    before_src = {p: p.stat().st_mtime_ns for p in first_job.rglob("*") if p.is_file()}
    cfg = R.write_regrade_config(first_job, paths.jobs_dir() / "_configs" / f"aim-panel-release-regrade-{ctx['stamp']}.yaml")
    run = runner.run_job(config=cfg, job_name=f"aim-panel-release-{ctx['stamp']}-regrade", timeout=3600,
                         env_extra=ctx["env"])
    _check_regrade(ctx, first_job, run.job_dir)
    assert {p: p.stat().st_mtime_ns for p in first_job.rglob("*") if p.is_file()} == before_src   # source untouched
    cfg2 = R.write_regrade_config(run.job_dir,
                                  paths.jobs_dir() / "_configs" / f"aim-panel-release-regrade2-{ctx['stamp']}.yaml")
    run2 = runner.run_job(config=cfg2, job_name=f"aim-panel-release-{ctx['stamp']}-regrade2", timeout=3600,
                          env_extra=ctx["env"])
    _check_regrade(ctx, run.job_dir, run2.job_dir)                       # a regrade of a regrade keys the original


def test_cli_regrade_with_verifier_flag(ctx, first_job):
    run = runner.regrade_job(first_job, dataset_path=FIX, job_name=f"aim-panel-release-{ctx['stamp']}-cliregrade",
                             extra_args=["--verifier", "aim_harbor.verifier:AimVerifier",
                                         "--verifier-kwarg", "waypoint=L10",
                                         "--verifier-kwarg", "artifact_relpath=app/work_product.txt",
                                         "--verifier-kwarg", "fixtures_dir=harbor/datasets/aim-panel-fixture/_judges/fake",
                                         "--verifier-kwarg", "severities=" + ST.SOURCE_NAME],
                             timeout=3600, env_extra=ctx["env"])
    _check_regrade(ctx, first_job, run.job_dir)
    # The CLI route has no metrics config, so Harbor averages every reward key. Only reward and
    # aim_scored exist now: no mean of ordinal levels, measures or SEs is published.
    jr = json.loads((run.job_dir / "result.json").read_text())
    keys = set()
    for e in jr["stats"]["evals"].values():
        for m in e.get("metrics", []):
            keys |= set(m)
    assert not any(k in keys for k in ("aim_level_index", "aim_measure", "aim_se", "aim_gate_estimate")), keys


def test_preflight_failure_errors_every_trial(ctx, first_job):
    cfg = R.write_regrade_config(first_job, paths.jobs_dir() / "_configs" / f"aim-panel-release-pin-{ctx['stamp']}.yaml")
    text = cfg.read_text()
    assert "    timeout_s: 300\n" in text
    pinned = Path(str(cfg).replace(".yaml", "-pinned.yaml"))
    with open(pinned, "x") as f:                                         # create-only copy with a wrong calibration pin
        f.write(text.replace("    timeout_s: 300\n",
                             "    timeout_s: 300\n    expected_calibration_version: aim-deploy-r1:not-this-one\n"))
    run = runner.run_job(config=pinned, job_name=f"aim-panel-release-{ctx['stamp']}-pin", timeout=3600,
                         env_extra=ctx["env"])
    got = outcomes(run.job_dir)
    assert {o["status"] for o in got.values()} == {"AimPreflightError"}
    assert all(o["reward"] is None for o in got.values())
    doc = R.summary_from_job(run.job_dir)
    assert doc["pass_at_1"] == {"value": None, "n_total": 5, "n_valid": 0, "n_errored": 5}
