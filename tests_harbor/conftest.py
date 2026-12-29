"""Shared pytest setup for tests_harbor.

- Registers the ``docker`` marker. Docker tests run real Harbor jobs (one job at a time, through aim_harbor.runner);
  they are skipped when Docker/Compose is unavailable. Fast tests never need Docker.
- ``synthetic_job`` builds a small Harbor-0.28.0-shaped job folder (the same files the sweep and importer read,
  copied in shape from real Harbor jobs) so the fast tests need no container. Each trial
  records ``config.task.path`` (as Harbor 0.28.0 does) pointing at a synthetic task folder whose task.toml declares
  ``[metadata] mhc_level`` (SYNTH_LEVELS), which the Rasch measure reads (aim_harbor/icat.py).
- Nothing here needs AIM source code (Tracks A, C and D run without it).
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import tempfile as _tempfile_packs
_AIM_PACKS_EMPTY = _tempfile_packs.mkdtemp(prefix="aim-packs-empty-")
import atexit as _atexit_packs
import shutil as _shutil_packs
_atexit_packs.register(_shutil_packs.rmtree, _AIM_PACKS_EMPTY, True)
os.environ["AIM_PACKS_DIR"] = _AIM_PACKS_EMPTY

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

SENTINEL = "sk-TEST-SENTINEL-DO-NOT-USE-0000"
FIXTURES = Path(__file__).resolve().parent / "fixtures"


def pytest_configure(config):
    config.addinivalue_line("markers", "docker: runs real Harbor jobs in Docker (slow; needs Docker Compose)")


def docker_available() -> bool:
    from aim_harbor import paths
    if not shutil.which("docker") or not paths.harbor_bin().exists():
        return False
    try:
        r = subprocess.run(["docker", "compose", "version"], env=paths.harbor_env(), capture_output=True, timeout=30)
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def pytest_collection_modifyitems(config, items):
    docker_items = [i for i in items if "docker" in i.keywords]
    if not docker_items:
        return
    if not os.environ.get("AIM_HARBOR_SKIP_DOCKER") and docker_available():
        return
    skip = pytest.mark.skip(reason="Docker/Compose not available (or AIM_HARBOR_SKIP_DOCKER set)")
    for item in items:
        if "docker" in item.keywords:
            item.add_marker(skip)


# ---------------------------------------------------------------------------------------------------------------
# Synthetic Harbor job folder
# ---------------------------------------------------------------------------------------------------------------

def _agent_cfg(performer: str) -> dict:
    if performer == "oracle":
        return {"name": "oracle", "import_path": None, "model_name": None, "kwargs": {}}
    return {"name": None, "import_path": "aim_harbor.answer_key.fixture_agent:FixtureAgent", "model_name": None,
            "kwargs": {"performer": performer}}


def write_trial(job: Path, trial: str, task: str, performer: str, items: dict | None = None,
                exception: tuple[str, str] | None = None, reward_valid: bool | None = None,
                rewards_override: dict | None = None, atif: Path | None = None, grade_error: dict | None = None,
                task_path: str | None = None):
    d = job / trial
    (d / "verifier").mkdir(parents=True)
    (d / "agent").mkdir()
    (d / "artifacts" / "app").mkdir(parents=True)
    rewards = None
    if items is not None:
        rewards = {"reward": int(all(items.values())), "n_items": len(items), "n_correct": sum(items.values())}
        rewards.update({f"item__{k}": v for k, v in items.items()})
    if rewards_override is not None:
        rewards = rewards_override
    if rewards is not None:
        (d / "verifier" / "reward.json").write_text(json.dumps(rewards))
    if grade_error is not None:
        (d / "verifier" / "grade_error.json").write_text(json.dumps(grade_error))
    manifest = [{"source": "/logs/artifacts", "destination": "artifacts/logs/artifacts", "type": "directory",
                 "status": "ok", "service": None, "exclude": []}]
    if items is not None:
        (d / "artifacts" / "app" / "answers.json").write_text(json.dumps({k: "x" for k in items}))
        manifest.append({"source": "/app/answers.json", "destination": "artifacts/app/answers.json", "type": "file",
                         "status": "ok", "service": None, "exclude": []})
    (d / "artifacts" / "manifest.json").write_text(json.dumps(manifest))
    if atif is not None:
        shutil.copyfile(atif, d / "agent" / "trajectory.json")
    exc = None
    if exception:
        exc = {"exception_type": exception[0], "exception_message": exception[1], "exception_traceback": "",
               "occurred_at": "2026-12-16T00:00:00Z", "policy": {}}
    result = {
        "id": f"id-{trial}", "task_name": task, "trial_name": trial, "trial_uri": f"file://{d}",
        "config": {"agent": _agent_cfg(performer), **({"task": {"path": task_path}} if task_path else {})},
        "agent_info": {"name": "oracle" if performer == "oracle" else "aim-fixture-performer", "version": "1.0.0"},
        "exception_info": exc,
        "verifier_result": None if rewards is None else {"rewards": rewards},
        "reward_valid": (rewards is not None) if reward_valid is None else reward_valid,
        "verifier_environment_mode": "separate",
    }
    (d / "result.json").write_text(json.dumps(result))
    (d / "config.json").write_text(json.dumps({"agent": _agent_cfg(performer)}))
    return d


# performer -> task -> items (None = errored trial: no answers file)
SYNTH = {
    "oracle": {"t-one": {"q1": 1, "q2": 1, "q3": 1}, "t-two": {"q1": 1, "q2": 1, "q3": 1}},
    "fixture-strong": {"t-one": {"q1": 1, "q2": 1, "q3": 1}, "t-two": {"q1": 1, "q2": 0, "q3": 1}},
    "fixture-mid": {"t-one": None, "t-two": {"q1": 1, "q2": 0, "q3": 0}},
    "fixture-weak": {"t-one": {"q1": 1, "q2": 0, "q3": 0}, "t-two": {"q1": 1, "q2": 0, "q3": 1}},
}


# task -> declared MHC level written to the synthetic task.toml [metadata] (None = no mhc_level line)
SYNTH_LEVELS = {"t-one": 9.0, "t-two": 10.0}


def write_task(dir_: Path, mhc_level=None, item_levels: dict | None = None) -> Path:
    """A minimal task folder whose task.toml declares the given MHC level(s) in [metadata]."""
    dir_.mkdir(parents=True, exist_ok=True)
    lines = ['schema_version = "1.4"', "", "[metadata]", 'category = "synthetic"']
    if mhc_level is not None:
        lines.append(f"mhc_level = {json.dumps(mhc_level)}")
    if item_levels:
        lines.append("item_mhc_levels = {" + ", ".join(f'"{k}" = {json.dumps(v)}' for k, v in item_levels.items()) + "}")
    (dir_ / "task.toml").write_text("\n".join(lines) + "\n")
    return dir_


def build_synthetic_job(root: Path, name: str = "synthetic-job", with_atif: bool = True,
                        levels: dict | None = None, item_levels: dict | None = None) -> Path:
    levels = SYNTH_LEVELS if levels is None else levels
    tasks_root = root / f"{name}-tasks"
    for task in {t for tasks in SYNTH.values() for t in tasks}:
        write_task(tasks_root / task, levels.get(task), (item_levels or {}).get(task))
    job = root / name
    job.mkdir(parents=True)
    (job / "config.json").write_text(json.dumps({"job_name": name}))
    (job / "result.json").write_text(json.dumps({"id": "00000000-synthetic", "n_total_trials": 8, "stats": {}}))
    k = 0
    for performer, tasks in SYNTH.items():
        for task, items in tasks.items():
            k += 1
            trial = f"{task}__S{k:03d}"
            if items is None:
                write_trial(job, trial, task, performer, None,
                            exception=("RewardFileNotFoundError", "No reward file found"),
                            reward_valid=False,
                            grade_error={"error_type": "AnswersFileMissing", "message": "no answers file"},
                            task_path=str(tasks_root / task))
            else:
                atif = FIXTURES / "atif_trajectory.json" if (with_atif and performer == "fixture-strong"
                                                              and task == "t-one") else None
                write_trial(job, trial, task, performer, items, atif=atif, task_path=str(tasks_root / task))
    return job


@pytest.fixture
def synthetic_job(tmp_path) -> Path:
    return build_synthetic_job(tmp_path)


def tree_contains(root: Path, needle: str) -> list[str]:
    hits = []
    for p in Path(root).rglob("*"):
        if p.is_file():
            try:
                if needle.encode() in p.read_bytes():
                    hits.append(str(p))
            except OSError:
                pass
    return hits
