"""The seat job end to end with REAL Harbor 0.28.0 (Docker, oracle agent), the release's seat scorer and the FAKE SEAT
JUDGES. $0, no key. One Harbor job (n_concurrent_trials 1); its folder goes to the work folder's jobs/ folder.

Run: .venv/bin/python -B -m pytest -q -p no:cacheprovider tests_harbor/test_seat_harbor_e2e.py   (several minutes)
"""
from __future__ import annotations

import json
import shutil
import uuid

import pytest

from aim.deploy import seat_scoring as ss
from aim_harbor import paths, runner, summary
from aim_harbor import seat_results as SR
from aim_harbor import seat_score as SS

REPO = paths.REPO_ROOT
CONFIG = REPO / "harbor" / "job_configs" / "aim_seat_panel.yaml"
FIX = REPO / "harbor" / "datasets" / "aim-panel-fixture"
EXPECT = {"aim-panel-a": "scored", "aim-panel-b": "scored", "aim-panel-gatefail": "AimGateFailed",
          "aim-panel-nofixture": "AimJudgeError", "aim-panel-empty": "AimEmptyArtifact"}

pytestmark = [pytest.mark.docker,
              pytest.mark.skipif(not paths.harbor_bin().exists() or shutil.which("docker") is None,
                                 reason="Harbor venv or Docker missing")]


def test_job_with_seat_verifier_writes_seat_block_and_no_reward_key():
    run = runner.run_job(config=CONFIG, job_name=f"aim-seat-panel-{uuid.uuid4().hex[:12]}", timeout=3600)
    job = run.job_dir
    got = {}
    for d in sorted(p for p in job.iterdir() if p.is_dir() and (p / "result.json").is_file()):
        res = json.loads((d / "result.json").read_text())
        exc = res.get("exception_info")
        rewards = (res.get("verifier_result") or {}).get("rewards")
        got[res["task_name"]] = exc["exception_type"] if exc else "scored"
        if exc is None:
            assert rewards == {"aim_seat_scored": 1}
            block = json.loads((d / "verifier" / SS.SEAT_BLOCK_FILE).read_text())
            SS.validate_seat_block(block)
            text = (FIX / res["task_name"] / "solution" / "work_product.txt").read_bytes()
            want = ss.score_order_document(SS.fake_seat_order(text, 10))
            assert block["result"] == json.loads(ss.dumps_document(want))
        else:
            assert rewards is None or "reward" not in rewards
    assert got == EXPECT
    assert summary.job_kind(job)[0] == "seat_panel"
    doc = summary.summarize_job(job)
    SR.validate_seat_summary(doc)
    assert doc["counts"] == {"n_total": 5, "n_seat_scored": 2, "n_errored": 3}
    metric = json.loads((job / "result.json").read_text())
    assert "pass_at_1" not in json.dumps(metric)
