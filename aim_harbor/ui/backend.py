"""Thin backend for the demo UI: calls the other tracks' functions LAZILY and returns summary dicts (schema in aim_harbor/summary.py).

Nothing here scores, grades or decides anything. Every call imports its module inside the function, so the UI starts
even when a track is not written yet. A missing module or function returns an error object, never a fake result:
    {"error": {"type": "BackendMissing", "message": "..."}}

Interfaces used (first name found wins; checked against the files as written):
- Track B  aim_harbor.release_score.score_text(text, scale_id, *, fixtures_dir, severity, environ, ...) -> the
           'aim' block of the result summary; errors come back as an 'aim' block with an error object and null numbers. Mode 1 scores with the release scorer in this repo
           (aim.deploy.severity.estimate_theta_with_caller_severities, run in a .venv child process by
           release_score) and FAKE JUDGES from harbor/datasets/aim-panel-fixture/_judges/fake/FAKE_JUDGES.json. No AIM
           service is started.
           Judge settings travel ONLY in the `environ` mapping given to score_text, using Track B's names
           (aim_harbor/contract.py: AIM_HARBOR_JUDGE_BASE_URL / _API_KEY / _PRESET). os.environ is never changed, so the
           key never reaches a child process this UI did not ask for. A live (OpenAI-compatible) judge is refused
           before any network call (LiveJudgeNotAuthorized, release_score.refuse_live_judges): shown as an error.
           A text with no fake-judge fixture is an error (shown as such), never a 0. The severity comes from the
           scoring rows of the published table at the chosen level (L10 or L11), or is the value the user entered
           (stored convention, positive = harsh, -3 to +3). There is no default: a missing value is refused.
           A third source, the Cal-2027.01 seats, does not go through score_text: score_seat_text scores the text
           through the seat path (aim_harbor/seat_score.py, FAKE SEAT JUDGES) and returns a seat summary
           (aim_harbor/seat_results.py) with a location and a range only.
- Track A  aim_harbor.runner.run_job(*, path, agent, jobs_dir) / regrade_job(src, *, jobs_dir) -> HarborRun(.job_dir)
           (runner.run_job, runner.regrade_job); then aim_harbor.summary.summarize_job | summarize | build_summary | from_job_dir(job_dir)
           builds the summary.
- Track C  aim_harbor.importer.import_harbor_run | import_run | import_job(path) -> summary dict.
Options are passed by keyword only when the target's signature names them (or takes **kwargs).
"""
from __future__ import annotations

import importlib
import inspect
import os
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

from aim_harbor import paths
from aim_harbor.ui.render import SCHEMA, DEFAULT_WHY_BOTH

SCORE_TEXT = ("aim_harbor.release_score", ("score_text",))
RUN = ("aim_harbor.runner", ("run_job", "run_task", "run"))
REGRADE = ("aim_harbor.runner", ("regrade_job", "regrade"))
SUMMARIZE = ("aim_harbor.summary", ("summarize_job", "summarize", "build_summary", "from_job_dir"))
IMPORT = ("aim_harbor.importer", ("import_harbor_run", "import_run", "import_job"))

# Track B's environment names (aim_harbor/contract.py). Used only inside the per-call `environ` mapping.
ENV_BASE_URL = "AIM_HARBOR_JUDGE_BASE_URL"
ENV_API_KEY = "AIM_HARBOR_JUDGE_API_KEY"
ENV_PRESET = "AIM_HARBOR_JUDGE_PRESET"
JUDGE_ENV_NAMES = (ENV_BASE_URL, ENV_API_KEY, ENV_PRESET, "AIM_HARBOR_JUDGE_MODEL")


def fake_judges_dir() -> Path:
    """The FAKE JUDGES fixture the release scorer reads for Mode 1 (test data, not a calibration)."""
    return paths.REPO_ROOT / "harbor" / "datasets" / "aim-panel-fixture" / "_judges" / "fake"


def error(type_: str, message: str) -> dict:
    return {"error": {"type": type_, "message": message}}


def _find(spec) -> tuple[Optional[Callable], Optional[dict]]:
    mod_name, names = spec
    try:
        mod = importlib.import_module(mod_name)
    except ImportError as e:
        return None, error("BackendMissing", f"{mod_name} is not available yet ({e.__class__.__name__}: {e})")
    for n in names:
        fn = getattr(mod, n, None)
        if callable(fn):
            return fn, None
    return None, error("BackendMissing", f"{mod_name} has none of: {', '.join(names)}")


def _call(fn: Callable, primary: Any, primary_names: Sequence[str], opts: dict) -> Any:
    """Call fn with the primary argument (by keyword if fn names it so, else first positional) and the options fn accepts."""
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return fn(primary)
    var_kw = any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())
    kw = {k: v for k, v in opts.items() if v is not None and (var_kw or k in params)}
    for n in primary_names:
        if n in params and params[n].kind is not inspect.Parameter.POSITIONAL_ONLY:
            kw[n] = primary
            return fn(**kw)
    return fn(primary, **kw)


def _is_summary(x: Any) -> bool:
    return isinstance(x, dict) and (x.get("schema") == SCHEMA or _is_seat_summary(x))


def _is_seat_summary(x: Any) -> bool:
    """A seat summary (aim_harbor/seat_results.py); the seat path is imported only when asked."""
    if not isinstance(x, dict) or x.get("schema") == SCHEMA:
        return False
    try:
        from aim_harbor import seat_results
    except ImportError:
        return False
    return x.get("schema") == seat_results.SEAT_SUMMARY_SCHEMA


def _is_aim_block(x: Any) -> bool:
    return isinstance(x, dict) and "measure" in x and "gates" in x and "schema" not in x


def _live(summary: dict) -> dict:
    # A live call never claims to be recorded unless the builder says so; recorded files never reach this path.
    if summary.get("source") not in ("live", "recorded_example"):
        summary["source"] = "live"
    return summary


def wrap_aim_block(aim: dict, performer: str = "") -> dict:
    """A Mode 1 result in summary shape: no Harbor trials, so pass@1 is null with n_total 0 (shown 'Not applicable').

    Built by Track B's aim_results.summary_for_text (validates the aim block and the summary) and checked again with
    summary.validate_summary, so nothing outside the schema reaches the page. The performer name is not a schema field
    and is not carried."""
    from aim_harbor import aim_results, summary
    doc = aim_results.summary_for_text(aim, source="live")
    summary.validate_summary(doc)
    return doc


def _as_summary(result: Any) -> dict:
    if _is_seat_summary(result):
        # A seat summary is checked by its own validator and keeps its source (job or seat_text).
        from aim_harbor import seat_results
        seat_results.validate_seat_summary(result)
        return result
    if _is_summary(result):
        return _live(result)
    if isinstance(result, dict) and result.get("error") and set(result) <= {"error"}:
        return result
    job_dir = getattr(result, "job_dir", result)       # runner returns HarborRun(job_dir=...) (runner.HarborRun)
    if isinstance(job_dir, (str, Path)) and Path(job_dir).is_dir():
        fn, err = _find(SUMMARIZE)
        if err:
            return error(err["error"]["type"], err["error"]["message"] + f" (the Harbor job folder is {job_dir})")
        out = _call(fn, Path(job_dir), ("job_dir", "path"), {})
        return _as_summary(out) if _is_summary(out) else error("SchemaError", "summary builder returned no summary dict")
    return error("SchemaError", f"backend returned {type(result).__name__}, not a {SCHEMA} summary")


def _guard(fn: Callable[[], dict]) -> dict:
    try:
        return fn()
    except Exception as e:  # shown to the user as an error object, never as 0
        return error(type(e).__name__, str(e) or repr(e))


# ------------------------------------------------------------------------------------------------ no AIM service
def stop_service() -> None:
    """Nothing to stop: the release scorer (aim_harbor.release_score) runs in a child process per call and this UI
    starts no service. Kept so callers that stop the UI can call it unconditionally."""
    return None


def judge_environ(judge: Optional[dict], service_env: Optional[dict] = None) -> dict:
    """The mapping handed to release_score.score_text(environ=...). In memory only; os.environ is not changed."""
    env = {k: v for k, v in os.environ.items() if k not in JUDGE_ENV_NAMES}
    env.update(service_env or {})
    if judge and judge.get("kind") in ("openai_compatible", "venice"):
        if judge.get("kind") == "venice":
            env[ENV_PRESET] = "venice"
        if judge.get("base_url"):
            env[ENV_BASE_URL] = judge["base_url"]
        if judge.get("api_key"):
            env[ENV_API_KEY] = judge["api_key"]
    return env


# ------------------------------------------------------------------------------------------------ public calls
def score_text(text: str, performer: str, performer_kind: str, judge: Optional[dict], source_name: str = "",
               severity: Any = None, severity_level: Any = None) -> dict:
    """Mode 1: one text scored by the open-source release scorer with the fake judges (no Harbor, no AIM service).
    severity has no default: a missing value is refused by the scorer, never scored as 0.0.
    severity: the value the user entered for each fake judge (stored convention, positive = harsh), or
    "published_table_r3" with severity_level 10 or 11 for the published table's scoring rows r3 (aim_harbor/severity_table.py)."""
    def go():
        fn, err = _find(SCORE_TEXT)
        if err:
            return err
        environ = judge_environ(judge)
        opts = {"environ": environ, "fixtures_dir": fake_judges_dir(), "severity": severity,
                "severity_level": severity_level,
                "performer": performer, "performer_kind": performer_kind}
        res = _call(fn, text, ("text",), opts)
        if _is_aim_block(res):
            return wrap_aim_block(res, f"{performer} ({performer_kind})")
        return _as_summary(res)
    return _guard(go)


def fake_seat_judges_dir() -> Path:
    """The FAKE SEAT JUDGES fixture the seat path reads (test data, not ratings of any text by any judge)."""
    return paths.REPO_ROOT / "harbor" / "datasets" / "aim-panel-fixture" / "_judges" / "fake_seats"


def score_seat_text(text: str, performer: str, level: Any) -> dict:
    """One text scored with the Cal-2027.01 seats at the level the user chose: a seat summary with a location and a
    range only, or an error. The level is handed on unchecked; a level with no seat ends as an error, never as a
    result. No provider and no key take part (the judge choice of step 1 is not passed)."""
    def go():
        from aim_harbor import contract, seat_results, seat_score
        try:
            block = seat_score.score_seat_text(text.encode("utf-8"), level=level, fixtures_dir=fake_seat_judges_dir())
        except contract.AimError as e:
            return error(type(e).__name__, str(e))
        return _as_summary(seat_results.seat_summary_for_text(block, performer=performer))
    return _guard(go)


AIM_PANEL_DATASET = "aim-panel-fixture"


def _aim_panel_config() -> Path:
    return paths.REPO_ROOT / "harbor" / "job_configs" / "aim_panel.yaml"


def _live_judge_refusal(judge: Optional[dict]) -> Optional[dict]:
    """AIM judge-panel Harbor runs use the fake judges their job config names; the judge key is never passed
    to Harbor. A run with a live provider chosen is refused with an error instead of silently using fake judges."""
    if judge and judge.get("kind") in ("openai_compatible", "venice"):
        return error("LiveJudgeNotAuthorized",
                     "Harbor runs with the AIM judge panel use the fake judges only; this local demo makes no live "
                     "judge calls yet. Nothing was run. Choose 'Fake judges' in step 1 to run this task.")
    return None


def _is_aim_panel_path(p: Path) -> bool:
    root = (harbor_datasets_dir() / AIM_PANEL_DATASET).resolve()
    rp = Path(p).resolve()
    return rp == root or root in rp.parents


def run_task(task_path: Path, agent: str, judge: Optional[dict]) -> dict:
    """Mode 2: a Harbor task or dataset with the oracle agent.

    Answer-key tasks run on stock Harbor (``-p`` + ``-a oracle``). AIM judge-panel tasks run with
    harbor/job_configs/aim_panel.yaml (host-side AimVerifier, AIM error policy, metric) and ``-p`` narrowing it to the
    chosen task (harbor/cli/jobs.py:1964-1987). The verifier scores with the open-source release scorer and the fake
    judges the job config names; no AIM service, URL or token is involved The judge key is NOT
    passed to Harbor runs."""
    def go():
        fn, err = _find(RUN)
        if err:
            return err
        opts = {"agent": agent, "jobs_dir": paths.jobs_dir()}
        if _is_aim_panel_path(task_path):
            refused = _live_judge_refusal(judge)
            if refused:
                return refused
            opts.update(config=_aim_panel_config())
        return _as_summary(_call(fn, Path(task_path), ("path", "task_path"), opts))
    return _guard(go)


def _is_aim_panel_job(job_dir: Path) -> bool:
    try:
        from aim_harbor import summary
        return summary.job_kind(job_dir)[0] == "aim_panel"
    except Exception:
        return False


SEAT_REGRADE_REFUSED = "regrade refused: a seat job has no reward to regrade."


def _is_seat_panel_job(job_dir: Path) -> bool:
    try:
        from aim_harbor import summary
        return summary.job_kind(job_dir)[0] == "seat_panel"
    except Exception:
        return False


def regrade(job_dir: Path, judge: Optional[dict]) -> dict:
    """Re-score a saved job with no agent re-run. AIM judge-panel jobs use the config route
    (aim_results.write_regrade_config): the CLI regrade drops the error policy and metrics (harbor/cli/jobs.py:3315-3328)."""
    def go():
        if _is_seat_panel_job(job_dir):
            return error("RegradeRefused", SEAT_REGRADE_REFUSED)
        if _is_aim_panel_job(job_dir):
            refused = _live_judge_refusal(judge)
            if refused:
                return refused
            from aim_harbor import aim_results, runner
            import time as _t
            name = f"{Path(job_dir).name}-uiregrade-{_t.strftime('%Y%m%d-%H%M%S')}"
            cfg = aim_results.write_regrade_config(job_dir, paths.jobs_dir() / "_configs" / f"{name}.yaml")
            return _as_summary(runner.run_job(config=cfg, job_name=name, jobs_dir=paths.jobs_dir()))
        fn, err = _find(REGRADE)
        if err:
            return err
        return _as_summary(_call(fn, Path(job_dir), ("source_job_dir", "job_dir"),
                                 {"jobs_dir": paths.jobs_dir(), "task_paths": source_task_paths(job_dir)}))
    return _guard(go)


def source_task_paths(job_dir: Path) -> list:
    """The task/dataset folders a saved job ran, from its config.json. ``harbor job regrade`` needs at least one
    ``-p`` (harbor/cli/jobs.py:3203-3208); relative paths are resolved against the repo root (runner's cwd)."""
    import json
    cfg = json.loads((Path(job_dir) / "config.json").read_text(encoding="utf-8"))
    out = []
    for e in list(cfg.get("tasks") or []) + list(cfg.get("datasets") or []):
        if e.get("path"):
            q = Path(e["path"])
            out.append(q if q.is_absolute() else paths.REPO_ROOT / q)
    if not out:
        raise ValueError(f"{job_dir} names no local task or dataset folder to re-verify against")
    return out


def import_run(path: Path) -> dict:
    def go():
        fn, err = _find(IMPORT)
        if err:
            return err
        return _as_summary(_call(fn, Path(path), ("path", "job_dir"), {}))
    return _guard(go)


# ------------------------------------------------------------------------------------------------ listings (read only)
def harbor_datasets_dir() -> Path:
    return paths.REPO_ROOT / "harbor" / "datasets"


def list_tasks() -> list[dict]:
    """Tasks and datasets under harbor/datasets: a folder with task.toml is a task; a folder of such folders is a
    dataset (its tasks are listed too, as dataset/task)."""
    root = harbor_datasets_dir()
    out = []
    if not root.is_dir():
        return out
    for d in sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith((".", "_"))):
        if (d / "task.toml").is_file():
            out.append({"id": d.name, "kind": "task", "n_tasks": 1})
            continue
        subs = sorted(c for c in d.iterdir() if c.is_dir() and (c / "task.toml").is_file())
        if subs:
            out.append({"id": d.name, "kind": "dataset", "n_tasks": len(subs)})
            out += [{"id": f"{d.name}/{c.name}", "kind": "task", "n_tasks": 1} for c in subs]
    return out


def task_path(task_id: str) -> Optional[Path]:
    ids = {t["id"] for t in list_tasks()}
    return harbor_datasets_dir() / task_id if task_id in ids else None


def fixture_texts() -> list[dict]:
    """Work products of the aim-panel fixture tasks. The fake judges (_judges/fake) hold ratings for the ones whose
    `ratings_held` is true; any other text ends in an error."""
    root = harbor_datasets_dir() / "aim-panel-fixture"
    out = []
    if not root.is_dir():
        return out
    lookup, _ = _find(("aim_harbor.release_score", ("fake_ratings",)))
    for wp in sorted(root.glob("*/solution/work_product.txt")):
        text = wp.read_text(encoding="utf-8")
        held = lookup is not None
        if held:
            try:
                lookup(text.encode("utf-8"), fake_judges_dir())
            except Exception:
                held = False
        out.append({"id": wp.parent.parent.name, "text": text, "ratings_held": held})
    return out


def list_jobs() -> list[dict]:
    """Saved Harbor job folders (a job folder holds config.json; result.json once finished)."""
    root = paths.jobs_dir()
    out = []
    if not root.is_dir():
        return out
    for d in sorted((p for p in root.iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime, reverse=True):
        if (d / "config.json").is_file() or (d / "result.json").is_file():
            out.append({"id": d.name, "finished": (d / "result.json").is_file()})
    return out


def job_path(job_id: str) -> Optional[Path]:
    ids = {j["id"] for j in list_jobs()}
    return paths.jobs_dir() / job_id if job_id in ids else None
