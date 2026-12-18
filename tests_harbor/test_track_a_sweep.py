"""Track A: sweep (pass@1 first, then the Rasch measure from the AIM Deploy inverted CAT with declared MHC item levels), summary schema, runner (fast)."""
from __future__ import annotations

import copy
import hashlib
import numpy as np
import json
import subprocess

import pytest

from aim_harbor import icat, paths, runner, summary, sweep
from aim_harbor.answer_key import fixture_spec
from conftest import SENTINEL, build_synthetic_job, tree_contains, write_task, write_trial

RECORDED_FULL = paths.jobs_dir() / "ak-full-1"


def test_read_job_statuses_and_performers(synthetic_job):
    trials = sweep.read_job(synthetic_job)
    assert len(trials) == 8
    by = {(t["performer"], t["task"]): t for t in trials}
    err = by[("fixture-mid", "t-one")]
    assert err["status"] == "error" and err["reward"] is None and err["items"] == {}
    assert err["error"]["type"] == "RewardFileNotFoundError"
    assert "AnswersFileMissing" in err["error"]["message"]
    ok = by[("fixture-strong", "t-two")]
    assert ok["status"] == "scored" and ok["reward"] == 0 and ok["items"]["t-two/q2"] == 0
    assert {t["performer"] for t in trials} == {"oracle", "fixture-strong", "fixture-mid", "fixture-weak"}


def test_pass_at_1_counts_only_scored_trials(synthetic_job):
    s = sweep.sweep(synthetic_job)
    assert s["pass_at_1"] == {"value": 3 / 7, "n_total": 8, "n_valid": 7, "n_errored": 1}
    by = summary.pass_at_1_by_performer(s["trials"])
    assert by["fixture-mid"] == {"value": 0.0, "n_total": 2, "n_valid": 1, "n_errored": 1}
    assert by["oracle"]["value"] == 1.0


def test_errored_trials_never_enter_the_matrix(synthetic_job):
    rows = sweep.response_rows(sweep.read_job(synthetic_job))
    assert not any(r[0] == "fixture-mid" and r[1].startswith("t-one/") for r in rows)
    assert len(rows) == 7 * 3


@pytest.mark.parametrize("override,valid", [({"reward": 0.5}, True), ({"reward": 1}, False), ({}, True),
                                            ({"reward": 1, "item__q1": 2}, True)])
def test_invalid_rewards_become_errors(tmp_path, override, valid):
    job = tmp_path / "j"
    job.mkdir()
    (job / "result.json").write_text("{}")
    (job / "config.json").write_text("{}")
    write_trial(job, "t__1", "t", "fixture-weak", items=None, rewards_override=override, reward_valid=valid)
    (t,) = sweep.read_job(job)
    assert t["status"] == "error" and t["reward"] is None and t["error"]["type"]


def test_rasch_uses_release_engine_and_matches_a_direct_call(synthetic_job):
    """Every estimated measure equals a direct call of the release engine's _mle_theta_se on the same answers, with
    item locations from the declared MHC levels through mhc_to_logit (nothing is fitted)."""
    from aim.deploy.engine_loader import ENGINE_BLOB_SHA
    from aim.deploy.pinned_engine import engine as eng

    s = sweep.sweep(synthetic_job)
    r = s["rasch"]
    assert r["error"] is None
    assert r["aim_commit"] == ENGINE_BLOB_SHA
    assert r["engine"].startswith("AIM Deploy inverted-CAT engine (aim/deploy/pinned_engine/engine.py _mle_theta_se); "
                                  "item locations from declared MHC levels via mhc_to_logit (center 10.5, 0.8 "
                                  "logits per stage), not fitted from data")
    items = {i["item"]: i for i in r["items"]}
    assert items["t-one/q1"] == {"item": "t-one/q1", "mhc_level": 9.0, "location": pytest.approx(-1.2),
                                 "status": "used", "note": "from task mhc_level"}
    assert items["t-two/q2"]["location"] == pytest.approx(-0.4)
    rows = sweep.response_rows(sweep.read_job(synthetic_job))
    g = icat.grid()
    from aim.deploy.severity import DEFAULT_GRID  # the release's own grid
    assert g[0] == pytest.approx(DEFAULT_GRID[0]) and g[-1] == pytest.approx(DEFAULT_GRID[1])
    persons = {p["performer"]: p for p in r["persons"]}
    n_checked = 0
    for perf in {x[0] for x in rows}:
        resp = [(x[1], x[3]) for x in rows if x[0] == perf]
        theta, se, flag = eng._mle_theta_se(g, [np.array([items[i]["location"]]) for i, _ in resp], [c for _, c in resp])
        if flag == "mle_prior_mode":
            assert persons[perf]["measure"] is None
            continue
        assert persons[perf]["status"] == "estimated"
        assert persons[perf]["measure"] == theta and persons[perf]["se"] == se   # unchanged, not re-derived
        assert flag in persons[perf]["note"]
        n_checked += 1
    assert n_checked == 3
    m = {p: q["measure"] for p, q in persons.items() if q["measure"] is not None}
    assert m["fixture-strong"] > m["fixture-weak"] > m["fixture-mid"]


def test_extremes_are_null_never_numbers(synthetic_job):
    r = sweep.sweep(synthetic_job)["rasch"]
    persons = {p["performer"]: p for p in r["persons"]}
    assert persons["oracle"]["status"] == "extreme_high"
    assert persons["oracle"]["measure"] is None and persons["oracle"]["se"] is None
    assert "mle_prior_mode" in persons["oracle"]["note"]
    est = [p for p in r["persons"] if p["status"] == "estimated"]
    assert est and all(isinstance(p["measure"], float) for p in est)


def test_all_wrong_performer_is_extreme_low(tmp_path):
    job = tmp_path / "w"
    job.mkdir()
    (job / "result.json").write_text("{}")
    (job / "config.json").write_text("{}")
    task = write_task(tmp_path / "tasks" / "t", 10.0)
    write_trial(job, "t__1", "t", "fixture-weak", items={"q1": 0, "q2": 0}, task_path=str(task))
    p = sweep.sweep(job)["rasch"]["persons"][0]
    assert p["status"] == "extreme_low" and p["measure"] is None and p["se"] is None


def test_all_correct_performer_is_extreme_high_with_null_measure(tmp_path):
    job = tmp_path / "o"
    job.mkdir()
    (job / "result.json").write_text("{}")
    (job / "config.json").write_text("{}")
    task = write_task(tmp_path / "tasks" / "t", 11.0)
    write_trial(job, "t__1", "t", "oracle", items={"q1": 1, "q2": 1}, task_path=str(task))
    s = sweep.sweep(job)
    assert s["pass_at_1"]["value"] == 1.0
    r = s["rasch"]
    assert r["error"] is None
    assert r["persons"][0]["status"] == "extreme_high" and r["persons"][0]["measure"] is None
    assert r["persons"][0]["se"] is None


def test_task_with_no_declared_level_is_listed_and_never_zero(tmp_path):
    job = build_synthetic_job(tmp_path, levels={"t-one": 9.0, "t-two": None})
    s = sweep.sweep(job)
    r = s["rasch"]
    assert r["error"] is None
    for i in r["items"]:
        if i["item"].startswith("t-two/"):
            assert i["status"] == "NO_DECLARED_LEVEL" and i["location"] is None and i["mhc_level"] is None
        else:
            assert i["status"] == "used" and i["location"] == pytest.approx(-1.2)
    persons = {p["performer"]: p for p in r["persons"]}
    # fixture-mid's only scored task (t-two) has no declared level: an error person, never a 0 measure.
    assert persons["fixture-mid"]["status"] == "error" and persons["fixture-mid"]["measure"] is None
    assert "declared MHC level" in persons["fixture-mid"]["note"]
    assert persons["fixture-strong"]["status"] == "extreme_high"        # 3 of 3 located items right
    assert "1 of 3 located items right" in persons["fixture-weak"]["note"]
    summary.validate_summary(s)


def test_no_item_with_a_level_is_an_error_block_never_zero(tmp_path):
    job = build_synthetic_job(tmp_path, levels={"t-one": None, "t-two": None})
    s = sweep.sweep(job)
    r = s["rasch"]
    assert isinstance(r["error"], str) and "no item has a declared MHC level" in r["error"]
    assert all(p["measure"] is None and p["se"] is None and p["status"] == "error" for p in r["persons"])
    assert all(i["status"] == "NO_DECLARED_LEVEL" and i["location"] is None for i in r["items"])
    assert s["pass_at_1"]["value"] is not None            # pass@1 still stands first
    summary.validate_summary(s)
    _bad(s, lambda t: t["rasch"]["persons"][0].update(measure=0.0, status="estimated"))


def test_item_level_override_and_invalid_level(tmp_path):
    job = build_synthetic_job(tmp_path, item_levels={"t-two": {"item__q2": 12.0, "q3": "high"}})
    items = {i["item"]: i for i in sweep.sweep(job)["rasch"]["items"]}
    assert items["t-two/q1"]["mhc_level"] == 10.0
    assert items["t-two/q2"]["mhc_level"] == 12.0 and items["t-two/q2"]["location"] == pytest.approx(1.2)
    assert items["t-two/q2"]["note"] == "from item_mhc_levels"
    assert items["t-two/q3"]["status"] == "INVALID_DECLARED_LEVEL" and items["t-two/q3"]["location"] is None


def test_missing_task_folder_is_no_declared_level(tmp_path):
    job = tmp_path / "m"
    job.mkdir()
    (job / "result.json").write_text("{}")
    (job / "config.json").write_text("{}")
    write_trial(job, "t__1", "t", "fixture-mid", items={"q1": 1, "q2": 0}, task_path=str(tmp_path / "nowhere"))
    r = sweep.sweep(job)["rasch"]
    assert r["error"] and r["items"][0]["status"] == "NO_DECLARED_LEVEL"
    assert "task folder not found" in r["items"][0]["note"]


def test_relative_task_path_resolves_against_the_repo_root():
    tdir = icat.resolve_task_dir("harbor/datasets/answer-key-fixture/ak-logic", paths.REPO_ROOT, "ak-logic")
    assert tdir == paths.REPO_ROOT / "harbor" / "datasets" / "answer-key-fixture" / "ak-logic"
    lv, over, problem = icat.read_declared_levels(tdir)
    assert (lv, over, problem) == (11.0, {}, None)


def test_fixture_dataset_declares_its_levels():
    want = {"ak-arith": 9.0, "ak-strings": 9.0, "ak-units": 10.0, "ak-sequence": 10.0, "ak-sentiment": 10.0,
            "ak-logic": 11.0}
    for task, lv in want.items():
        assert icat.read_declared_levels(fixture_spec.DATASET_DIR / task)[0] == lv
    assert fixture_spec.check() == []
    readme = (fixture_spec.DATASET_DIR / "README.md").read_text()
    assert "fixture values set by the task author for the demo, not calibrated" in readme


def test_mhc_to_logit_mapping():
    assert icat.mhc_to_logit(10.5) == 0.0
    assert icat.mhc_to_logit(11.0) == pytest.approx(0.4)
    assert icat.mhc_to_logit(9.0) == pytest.approx(-1.2)
    assert icat.mhc_to_logit(5.0) == pytest.approx(-4.4) and icat.mhc_to_logit(14.99) == pytest.approx(3.592)


def test_summary_schema_and_why_both(synthetic_job):
    s = sweep.sweep(synthetic_job)
    summary.validate_summary(s)
    assert s["schema"] == "aim_harbor.summary.v1" and s["kind"] == "answer_key" and s["source"] == "live"
    assert s["pass_at_1"]["value"] is not None and s["rasch"]["persons"]
    low = s["why_both"].lower()
    assert "pass@1" in low and "rasch" in low and not summary.forbidden_words(low)
    json.dumps(s, allow_nan=False)


def _bad(s, mutate):
    t = copy.deepcopy(s)
    mutate(t)
    with pytest.raises(summary.SummaryError):
        summary.validate_summary(t)


def test_validator_refuses_errors_shown_as_numbers(synthetic_job, monkeypatch):
    s = sweep.sweep(synthetic_job)
    err_idx = next(k for k, t in enumerate(s["trials"]) if t["status"] == "error")
    _bad(s, lambda t: t["trials"][err_idx].update(reward=0))
    _bad(s, lambda t: t["trials"][err_idx].update(error=None))
    _bad(s, lambda t: t["pass_at_1"].update(value=0.0))
    ext = next(k for k, p in enumerate(s["rasch"]["persons"]) if p["status"] == "extreme_high")
    _bad(s, lambda t: t["rasch"]["persons"][ext].update(measure=12.0))
    assert [n for n, _ in summary.FORBIDDEN_WORD_SHA256] == [20, 5]
    stand_in = "zebra crossing"     # the real words are held only as digests; a stand-in word checks the mechanism
    monkeypatch.setattr(summary, "FORBIDDEN_WORD_SHA256", summary.FORBIDDEN_WORD_SHA256
                        + ((len(stand_in), hashlib.sha256(stand_in.encode()).hexdigest()),))
    _bad(s, lambda t: t.update(why_both="a Zebra\n  Crossing number"))
    _bad(s, lambda t: t.update(source="demo"))
    _bad(s, lambda t: t.update(extra=1))


def test_validator_aim_block_rules():
    aim = {"measure": None, "se": None, "level": None, "level_status_word": None,
           "gates": [{"name": "fit", "status": "not_reported", "detail": None}], "judges": [],
           "calibration_version": None, "row_key": None, "trial_label": summary.TRIAL_LABEL,
           "error": {"type": "PreflightError", "message": "anchor missing"}}
    s = summary.build_summary(kind="aim_panel", trials=[], aim=aim)
    assert s["pass_at_1"] == {"value": None, "n_total": 0, "n_valid": 0, "n_errored": 0}
    _bad(s, lambda t: t["aim"].update(measure=0.0))
    _bad(s, lambda t: t["aim"].update(trial_label="Final."))
    _bad(s, lambda t: t["aim"]["gates"][0].update(status="passed"))


def test_runner_refuses_upload_and_share():
    for flag in ("--upload", "--share", "--launch", "--share=x"):
        with pytest.raises(runner.RunnerError):
            runner.run_job(path="harbor/datasets/answer-key-fixture", job_name="never", extra_args=[flag])


def test_runner_argv_env_and_no_secret_on_disk(tmp_path, monkeypatch):
    seen = {}

    def fake_run(argv, cwd, env, stdout, stderr, timeout, check):
        seen.update(argv=argv, env=env, cwd=cwd)
        job = tmp_path / "jobs" / "fake-job"
        job.mkdir(parents=True)
        (job / "result.json").write_text("{}")
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setenv("AIM_HARBOR_TEST_KEY", SENTINEL)
    monkeypatch.setenv("AIM_HARBOR_WORK", str(tmp_path / "work"))
    monkeypatch.setenv("AIM_HARBOR_DOCKER_CONFIG", str(tmp_path / ".tools" / "docker-config"))
    monkeypatch.setattr(paths, "WORK_DIR", tmp_path / "work")
    monkeypatch.setattr(runner.subprocess, "run", fake_run)
    r = runner.run_job(config="harbor/job_configs/answer_key.yaml", job_name="fake-job", jobs_dir=tmp_path / "jobs")
    assert r.job_dir == tmp_path / "jobs" / "fake-job"
    assert seen["argv"][1] == "run" and "-c" in seen["argv"] and "--upload" not in seen["argv"]
    assert seen["env"]["HARBOR_TELEMETRY"] == "0"
    assert seen["env"]["DOCKER_CONFIG"].endswith(".tools/docker-config")
    assert seen["cwd"] == str(paths.REPO_ROOT)
    assert tree_contains(tmp_path, SENTINEL) == []


@pytest.mark.skipif(not (RECORDED_FULL / "result.json").is_file(), reason="needs a saved Harbor job that is not part of this tree")
def test_recorded_real_job_sweep():
    s = sweep.sweep(RECORDED_FULL)
    assert s["pass_at_1"] == {"value": 0.5, "n_total": 24, "n_valid": 22, "n_errored": 2}
    persons = {p["performer"]: p for p in s["rasch"]["persons"]}
    assert persons["oracle"]["status"] == "extreme_high" and persons["oracle"]["measure"] is None
    assert persons["fixture-strong"]["measure"] > persons["fixture-mid"]["measure"] > persons["fixture-weak"]["measure"]
    errs = {(t["performer"], t["task"]): t["error"]["message"] for t in s["trials"] if t["status"] == "error"}
    assert set(errs) == {("fixture-mid", "ak-arith"), ("fixture-weak", "ak-units")}
    assert "AnswersFileMissing" in errs[("fixture-mid", "ak-arith")]
    assert "AnswersFileEmpty" in errs[("fixture-weak", "ak-units")]
