"""Track A acceptance on real Harbor (Docker). One Harbor job at a time; job folders go to the work folder's jobs/ folder.

Run: .venv/bin/python -B -m pytest tests_harbor -m docker
"""
from __future__ import annotations

import json
import time

import pytest

from aim_harbor import importer, paths, runner, summary, sweep
from aim_harbor.answer_key import fixture_spec
from conftest import SENTINEL, tree_contains

pytestmark = pytest.mark.docker


def _name(prefix: str) -> str:
    return f"{prefix}-pytest-{time.strftime('%Y%m%d-%H%M%S')}"


@pytest.fixture(scope="module")
def full_job():
    r = runner.run_job(config="harbor/job_configs/answer_key.yaml", job_name=_name("ak-full"),
                       extra_args=[], timeout=1800)
    return r.job_dir


def test_oracle_end_to_end(monkeypatch):
    monkeypatch.setenv("AIM_HARBOR_TEST_KEY", SENTINEL)  # inherited by Harbor; must never reach disk
    r = runner.run_job(config="harbor/job_configs/answer_key_oracle.yaml", job_name=_name("ak-oracle"))
    s = sweep.sweep(r.job_dir)
    assert s["pass_at_1"] == {"value": 1.0, "n_total": 6, "n_valid": 6, "n_errored": 0}
    for t in s["trials"]:
        key = fixture_spec.TASKS[t["task"]]["items"]
        assert t["items"] == {f"{t['task']}/{q}": 1 for q in key}
        reward = json.loads((r.job_dir / t["trial"] / "verifier" / "reward.json").read_text())
        assert reward["reward"] == 1 and reward["n_correct"] == reward["n_items"] == 3
    summary.validate_summary(s)
    assert tree_contains(r.job_dir, SENTINEL) == []
    assert tree_contains(r.log_path.parent, SENTINEL) == []


def test_fixture_performers_end_to_end(full_job):
    s = sweep.sweep(full_job)
    assert s["pass_at_1"] == {"value": 0.5, "n_total": 24, "n_valid": 22, "n_errored": 2}
    by = summary.pass_at_1_by_performer(s["trials"])
    assert by["oracle"]["value"] == 1.0 and by["fixture-strong"]["value"] == pytest.approx(5 / 6)
    errs = {(t["performer"], t["task"]): t["error"]["type"] for t in s["trials"] if t["status"] == "error"}
    assert errs == {("fixture-mid", "ak-arith"): "RewardFileNotFoundError",
                    ("fixture-weak", "ak-units"): "RewardFileNotFoundError"}
    r = s["rasch"]
    assert r["error"] is None and r["engine"].startswith("AIM Deploy inverted-CAT engine")
    from aim.deploy.engine_loader import ENGINE_BLOB_SHA
    assert r["aim_commit"] == ENGINE_BLOB_SHA
    # every item is placed at its task's declared fixture level (nothing fitted, nothing guessed)
    levels = {t: spec["mhc_level"] for t, spec in fixture_spec.TASKS.items()}
    assert r["items"] and all(i["status"] == "used" and i["mhc_level"] == levels[i["item"].split("/")[0]]
                              for i in r["items"])
    persons = {p["performer"]: p for p in r["persons"]}
    assert persons["oracle"]["status"] == "extreme_high" and persons["oracle"]["measure"] is None
    assert persons["fixture-strong"]["measure"] > persons["fixture-mid"]["measure"] > persons["fixture-weak"]["measure"]
    assert s["pass_at_1"]["value"] is not None and any(p["measure"] is not None for p in r["persons"])
    summary.validate_summary(s)


def test_import_equals_sweep_on_the_same_run(full_job):
    payload = importer.import_job(full_job)
    assert payload["ok"] and payload["adapter"] == "harbor"
    imported = sorted((r["performer_id"], r["item_id"], r["rater_id"], int(r["raw_score"])) for r in payload["rows"])
    assert imported == sorted(sweep.response_rows(sweep.read_job(full_job)))
    assert payload["report"]["n_dropped"] == 2 and len(payload["rows"]) == 66
    assert payload["summary"]["rasch"] == sweep.sweep(full_job)["rasch"]


def test_regrade_reproduces_rewards(full_job):
    rg = runner.regrade_job(full_job, task_paths=[fixture_spec.DATASET_DIR], job_name=_name("ak-regrade"))
    a, b = sweep.sweep(full_job), sweep.sweep(rg.job_dir, kind="regrade")
    key = lambda s: sorted((t["performer"], t["task"], t["status"], t["reward"], tuple(sorted(t["items"].items())))
                           for t in s["trials"])
    assert key(a) == key(b)
    assert b["pass_at_1"] == a["pass_at_1"]
    cfg = json.loads(next(d for d in rg.job_dir.iterdir() if d.is_dir()).joinpath("config.json").read_text())
    assert cfg.get("source_trial", {}).get("action") == "regrade"
