"""Thin subprocess wrapper around the pinned Harbor CLI: ``harbor run`` and ``harbor job regrade``.

Every call goes through aim_harbor.paths.harbor_env() (Docker Compose config, HARBOR_TELEMETRY=0, repo root
on PYTHONPATH so custom agents and verifiers import). Nothing is uploaded or shared: ``--upload``, ``--share``,
``--launch`` and ``--public`` are refused before Harbor starts. The run's console output goes to
``<work>/logs/runner/<job_name>.log`` (Harbor's own output only; the environment is never written anywhere).

Harbor facts relied on (harbor 0.28.0, installed source):
- ``harbor run`` == ``harbor job start``; ``-p`` local task or dataset dir, ``-c`` config, ``-o`` jobs dir,
  ``--job-name``, ``-a/--agent`` (name or ``module:Class``), ``-n`` concurrent trials, ``-y`` (harbor/cli/jobs.py).
  A path is a task when Task.is_valid_dir() holds, else a dataset (harbor/cli/jobs.py:1964-1987).
- ``harbor job regrade SOURCE_JOB_DIR [-p TASK_PATH]... [-o JOBS_DIR] [--job-name NAME] [-n N]``; the source is never
  modified and the agent environment is not started (harbor/trial/regrade.py in the Harbor 0.28.0 source).
- The forbidden list (FORBIDDEN_FLAGS) also covers --share-user, --one-off-secret, --export-push and --export-repo.
- The job exits 0 even when trials fail; trial errors live in each trial's result.json ``exception_info``.
"""
from __future__ import annotations

import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from aim_harbor import paths

# Publishing options of harbor 0.28.0 `harbor run` (harbor/cli/jobs.py): --upload :1356, --launch :1364,
# --one-off-secret :1429 (Hub, needs --launch), --public :1474, --share :1483, --share-user :1493 (hidden),
# --export-push :1295 (pushes exported traces to the HF Hub, used at :2464-2472), --export-repo :1303 (its target).
FORBIDDEN_FLAGS = ("--upload", "--share", "--share-user", "--launch", "--public", "--one-off-secret",
                   "--export-push", "--export-repo")


class RunnerError(RuntimeError):
    pass


@dataclass
class HarborRun:
    job_dir: Path
    returncode: int
    log_path: Path
    argv: list[str]


def _refuse_forbidden(args: Sequence[str]) -> None:
    for a in args:
        if any(a == f or a.startswith(f + "=") for f in FORBIDDEN_FLAGS):
            raise RunnerError(f"refused: {a} would publish results; this integration never uploads or shares")


def _default_job_name(prefix: str) -> str:
    return f"{prefix}-{time.strftime('%Y%m%d-%H%M%S')}"


def _run(argv: list[str], job_dir: Path, log_name: str, timeout: float | None,
         env_extra: dict | None = None) -> HarborRun:
    _refuse_forbidden(argv)
    log_dir = paths.WORK_DIR / "logs" / "runner"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / f"{log_name}.log"
    with open(log_path, "w", encoding="utf-8") as log:
        log.write("$ " + " ".join(argv) + "\n")
        log.flush()
        proc = subprocess.run(argv, cwd=str(paths.REPO_ROOT), env=paths.harbor_env(env_extra), stdout=log,
                              stderr=subprocess.STDOUT, timeout=timeout, check=False)
    if proc.returncode != 0 or not (job_dir / "result.json").is_file():
        tail = log_path.read_text(encoding="utf-8", errors="replace")[-2000:]
        raise RunnerError(f"harbor exited {proc.returncode}; job dir {job_dir} "
                          f"{'has no result.json' if not (job_dir / 'result.json').is_file() else ''}\n{tail}")
    return HarborRun(job_dir=job_dir, returncode=proc.returncode, log_path=log_path, argv=argv)


def run_job(*, config: str | Path | None = None, path: str | Path | None = None, agent: str | None = None,
            agent_kwargs: dict | None = None, job_name: str | None = None, jobs_dir: str | Path | None = None,
            n_concurrent: int | None = None, extra_args: Sequence[str] = (), timeout: float | None = 3600,
            env_extra: dict | None = None) -> HarborRun:
    """Start a Harbor job and return its folder. Give ``config`` (job YAML) and/or ``path`` (task or dataset dir).

    With both, ``-p`` replaces the config's tasks/datasets (harbor/cli/jobs.py:1964-1987). ``env_extra`` (in memory
    only, e.g. AIM_HARBOR_AIM_STATE for the release scorer's row store) is added to the Harbor process env."""
    if config is None and path is None:
        raise RunnerError("give a job config or a task/dataset path")
    job_name = job_name or _default_job_name("aim-harbor")
    jobs = Path(jobs_dir) if jobs_dir else paths.jobs_dir()
    jobs.mkdir(parents=True, exist_ok=True)
    job_dir = jobs / job_name
    if job_dir.exists():
        raise RunnerError(f"job folder already exists: {job_dir} (pick a new job name; nothing is overwritten)")
    argv = [str(paths.harbor_bin()), "run", "-y", "-o", str(jobs), "--job-name", job_name]
    if config is not None:
        argv += ["-c", str(config)]
    if path is not None:
        argv += ["-p", str(path)]
    if agent is not None:
        argv += ["-a", agent]
    for k, v in (agent_kwargs or {}).items():
        argv += ["--ak", f"{k}={v}"]
    if n_concurrent is not None:
        argv += ["-n", str(int(n_concurrent))]
    argv += list(extra_args)
    return _run(argv, job_dir, job_name, timeout, env_extra)


def regrade_job(source_job_dir: str | Path, *, task_paths: Sequence[str | Path] = (), dataset_path: str | Path | None = None,
                job_name: str | None = None, jobs_dir: str | Path | None = None, n_concurrent: int | None = None,
                extra_args: Sequence[str] = (), timeout: float | None = 3600, env_extra: dict | None = None) -> HarborRun:
    """Regrade a finished Harbor job into a NEW job folder (the source is never modified)."""
    src = Path(source_job_dir)
    if not (src / "result.json").is_file():
        raise RunnerError(f"not a finished Harbor job folder: {src}")
    job_name = job_name or _default_job_name(src.name + "-regrade")
    jobs = Path(jobs_dir) if jobs_dir else paths.jobs_dir()
    jobs.mkdir(parents=True, exist_ok=True)
    job_dir = jobs / job_name
    if job_dir.exists():
        raise RunnerError(f"job folder already exists: {job_dir}")
    argv = [str(paths.harbor_bin()), "job", "regrade", str(src), "-o", str(jobs), "--job-name", job_name]
    for p in task_paths:
        argv += ["-p", str(p)]
    if dataset_path is not None:
        argv += ["-p", str(dataset_path)]
    if n_concurrent is not None:
        argv += ["-n", str(int(n_concurrent))]
    argv += list(extra_args)
    return _run(argv, job_dir, job_name, timeout, env_extra)
