"""Integration seams between tracks: UI backend <-> summary/sweep/aim_results/importer/runner, bin/aim-deploy.

Fast tests; no Docker, no Harbor job. They use small synthetic Harbor job folders built in tmp_path, so they never
depend on scratch job folders.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from aim_harbor import paths, runner, summary
from aim_harbor.ui import backend

REPO = paths.REPO_ROOT


def _job(tmp: Path, *, aim_panel: bool, regrade: bool = False) -> Path:
    job = tmp / ("job-aim" if aim_panel else "job-ak")
    job.mkdir()
    cfg = {"datasets": [{"path": "harbor/datasets/" + ("aim-panel-fixture" if aim_panel else "answer-key-fixture")}],
           "tasks": [], "source_jobs": [{"action": "regrade", "type": "local", "path": "/x"}] if regrade else [],
           "verifier": {"import_path": "aim_harbor.verifier:AimVerifier"} if aim_panel else {"disable": False}}
    (job / "config.json").write_text(json.dumps(cfg))
    (job / "result.json").write_text("{}")
    return job


def test_job_kind_reads_the_job_config(tmp_path):
    a = tmp_path / "a"; a.mkdir(); b = tmp_path / "b"; b.mkdir()
    assert summary.job_kind(_job(a, aim_panel=True)) == ("aim_panel", False)
    assert summary.job_kind(_job(b, aim_panel=False, regrade=True)) == ("answer_key", True)


def test_summarize_job_dispatches_by_job_type(tmp_path, monkeypatch):
    seen = {}
    from aim_harbor import aim_results, sweep

    def fake_sweep(job_dir, *, source, kind):
        seen["sweep"] = kind
        return summary.build_summary(kind=kind, trials=[], source=source, job_dir=str(job_dir))

    def fake_aim(job_dir, *, kind, source):
        seen["aim"] = kind
        return summary.build_summary(kind=kind, trials=[], source=source, job_dir=str(job_dir))

    monkeypatch.setattr(sweep, "sweep", fake_sweep)
    monkeypatch.setattr(aim_results, "summary_from_job", fake_aim)
    a = tmp_path / "a"; a.mkdir(); b = tmp_path / "b"; b.mkdir()
    assert summary.summarize_job(_job(a, aim_panel=True))["kind"] == "aim_panel"
    assert summary.summarize_job(_job(b, aim_panel=False, regrade=True))["kind"] == "regrade"
    assert seen == {"aim": "aim_panel", "sweep": "regrade"}


def test_backend_finds_the_real_entry_points():
    for spec, want in ((backend.SUMMARIZE, "summarize_job"), (backend.IMPORT, "import_harbor_run"),
                       (backend.RUN, "run_job"), (backend.REGRADE, "regrade_job"), (backend.SCORE_TEXT, "score_text")):
        fn, err = backend._find(spec)
        assert err is None and fn.__name__ == want


def test_import_failure_is_an_error_object_not_an_empty_summary(monkeypatch, tmp_path):
    from aim_harbor import importer
    monkeypatch.setattr(importer, "import_job", lambda job_dir, timeout=600: {"ok": False, "errors": ["bad row"]})
    res = importer.import_harbor_run(tmp_path)
    assert set(res) == {"error"} and res["error"]["type"] == "ImportFailed"


def test_source_task_paths_resolve_against_the_repo(tmp_path):
    job = _job(tmp_path, aim_panel=False)
    assert backend.source_task_paths(job) == [REPO / "harbor/datasets/answer-key-fixture"]


def test_runner_env_extra_reaches_only_the_harbor_process(monkeypatch, tmp_path):
    got = {}

    def fake_run(argv, **kw):
        got["env"] = kw["env"]
        (tmp_path / "j" / "result.json").parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / "j" / "result.json").write_text("{}")
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(runner.subprocess, "run", fake_run)
    monkeypatch.setattr(paths, "WORK_DIR", tmp_path)
    monkeypatch.setenv("AIM_HARBOR_DOCKER_CONFIG", str(tmp_path / "docker-config"))
    runner.run_job(path=tmp_path, job_name="j", jobs_dir=tmp_path, env_extra={"AIM_HARBOR_AIM_URL": "http://127.0.0.1:1"})
    assert got["env"]["AIM_HARBOR_AIM_URL"] == "http://127.0.0.1:1"
    assert got["env"]["HARBOR_TELEMETRY"] == "0" and got["env"]["DOCKER_CONFIG"].endswith("docker-config")
    import os
    assert "AIM_HARBOR_AIM_URL" not in os.environ or os.environ["AIM_HARBOR_AIM_URL"] != "http://127.0.0.1:1"


def test_aim_panel_ui_run_uses_the_aim_panel_config(monkeypatch):
    seen = {}

    def run_job(*, config=None, path=None, agent=None, jobs_dir=None, env_extra=None):
        seen.update(config=config, path=path, env=env_extra)
        return {"error": {"type": "Stop", "message": "stop here"}}

    monkeypatch.setattr(backend, "_find", lambda spec: (run_job, None))
    res = backend.run_task(backend.harbor_datasets_dir() / "aim-panel-fixture" / "aim-panel-a", "oracle", None)
    assert res["error"]["type"] == "Stop"
    # The verifier scores with the open-source release scorer; no AIM service env is passed, and the UI backend has
    # no service to start
    assert not hasattr(backend, "SERVICE")
    assert Path(seen["config"]).name == "aim_panel.yaml" and seen["env"] is None
    seen.clear()
    backend.run_task(backend.harbor_datasets_dir() / "answer-key-fixture" / "ak-arith", "oracle", None)
    assert seen["config"] is None and seen["env"] is None


def test_cli_ui_help_and_sweep_entry():
    r = subprocess.run([sys.executable, "-B", str(REPO / "bin" / "aim-deploy"), "ui", "--help"], capture_output=True,
                       text=True, timeout=60, env={"AIM_DEPLOY_NO_REEXEC": "1", "PATH": "/usr/bin:/bin"})
    assert r.returncode == 0 and "--port" in r.stdout
    r = subprocess.run([sys.executable, "-B", str(REPO / "bin" / "aim-deploy"), "harbor", "sweep", "--help"],
                       capture_output=True, text=True, timeout=60, env={"AIM_DEPLOY_NO_REEXEC": "1", "PATH": "/usr/bin:/bin"})
    assert r.returncode == 0 and "aim_panel" in r.stdout
