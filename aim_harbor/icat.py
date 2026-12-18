"""Track A Rasch for Harbor answer-key jobs: the AIM Deploy inverted-CAT engine, item locations from declared MHC levels.

No AIM Pipeline code: everything here is open source in this repository.

Estimator. Each performer's measure is the release's own inverted-CAT scorer,
``aim.deploy.pinned_engine.engine._mle_theta_se(grid, items_steps, categories)`` (Fisherian MLE theta with
SE = 1/sqrt(test information), declared flags mle / mle_bisection / mle_prior_mode). It is the same
engine as the original delivery demo (only dash characters differ). It is imported
in-process through ``aim.deploy.engine_loader.pinned_engine()``, which checks the engine's git blob pin first
(engine_loader.pinned_engine). No estimation math is written here: a dichotomous item is ``steps = np.array([location])`` and
its category is the 0/1 answer.

Item locations. They are NOT fitted from the data. Each task folder's ``task.toml`` declares ``[metadata] mhc_level`` (the
task's level on the Model of Hierarchical Complexity (MHC) scale, applied to every item in the task) and optionally
``item_mhc_levels = {"item__q1" = 10.0, ...}`` (per-item override). The level becomes a location in logits with the fixed
mapping ``mhc_to_logit`` below, (level - 10.5) * 0.8. An item with no declared level is left
out of the measure and listed as NO_DECLARED_LEVEL with a null location; a location is never guessed. If no item has a
level, the rasch block carries an error string and no numbers.

Grid. The release's own DEFAULT_GRID (in aim/deploy/severity.py, -6 to 6 logits, "the pinned artifacts' grid"). The
engine uses only the bounds (they bracket the bisection fallback).

Person output. ``mle`` / ``mle_bisection`` -> status estimated, measure = theta, se = SE. ``mle_prior_mode`` (no finite
MLE on the grid: all right, all wrong, or a root beyond a grid bound) -> extreme_high / extreme_low with a NULL measure
and se; the prior mode is never reported as a number.
"""
from __future__ import annotations

import json
import math
import tomllib
from pathlib import Path
from typing import Optional

import numpy as np

from aim_harbor import paths

ITEM_PREFIX = "item__"

# --------------------------------------------------------------------------------------------------------------------
# Construct-map anchoring: an MHC level to a location in logits.
# --------------------------------------------------------------------------------------------------------------------


def mhc_to_logit(x_xx: float, center: float = 10.5, scale: float = 0.8) -> float:
    """Convert MHC stage.step to Rasch logit."""
    return (x_xx - center) * scale


MHC_LOW, MHC_HIGH = 5.0, 14.99          # the MHC range the mapping is used over
# Grid: the release's own grid, aim/deploy/severity.py DEFAULT_GRID = (-6.0, 6.0, 0.025),
# "the pinned artifacts' grid; only the bounds enter the MLE". Read from the release, never copied as numbers here.
GRID_SOURCE = "the release's DEFAULT_GRID (aim/deploy/severity.py), -6 to 6 logits"

ENGINE_LABEL = ("AIM Deploy inverted-CAT engine (aim/deploy/pinned_engine/engine.py _mle_theta_se); item locations from "
                "declared MHC levels via mhc_to_logit (center 10.5, 0.8 logits per stage), not fitted from data; "
                "grid: " + GRID_SOURCE)

ITEM_USED = "used"
ITEM_NO_LEVEL = "NO_DECLARED_LEVEL"
ITEM_BAD_LEVEL = "INVALID_DECLARED_LEVEL"
ITEM_STATUSES = (ITEM_USED, ITEM_NO_LEVEL, ITEM_BAD_LEVEL)


def grid() -> np.ndarray:
    from aim.deploy.severity import DEFAULT_GRID  # the release package in this repo
    lo, hi, by = DEFAULT_GRID
    n = int(round((hi - lo) / by)) + 1
    return np.linspace(lo, hi, n)


# --------------------------------------------------------------------------------------------------------------------
# The release engine (in-process, pinned)
# --------------------------------------------------------------------------------------------------------------------

class EngineUnavailable(RuntimeError):
    pass


def engine():
    """The release's pinned inverted-CAT engine module (pins checked by aim.deploy.engine_loader)."""
    # 'aim' is a namespace package in this repo (aim/ has no __init__.py), so every one of its search paths must be this
    # repository's aim/ folder: a second 'aim' on sys.path (for example another AIM source tree) is refused, not merged.
    import aim  # this repository's release package (aim/deploy)
    own = (paths.REPO_ROOT / "aim").resolve()
    # The same folder listed twice (e.g. PYTHONPATH=. run from the repo root) is still only this repository's aim/.
    where = list(dict.fromkeys(Path(p).resolve() for p in getattr(aim, "__path__", [])))
    if where != [own]:
        raise EngineUnavailable(f"'aim' resolves to {[str(w) for w in where]}, not only this repository's {own}")
    import aim.deploy
    if Path(aim.deploy.__file__).resolve().parent != own / "deploy":
        raise EngineUnavailable(f"aim.deploy resolved to {aim.deploy.__file__}, not this repository's release package")
    from aim.deploy.engine_loader import pinned_engine
    return pinned_engine()


def aim_commit() -> str:
    """The release engine's identity: git blob id of aim/deploy/pinned_engine/engine.py (pinned and verified)."""
    from aim.deploy.engine_loader import ENGINE_BLOB_SHA
    return ENGINE_BLOB_SHA


# --------------------------------------------------------------------------------------------------------------------
# Declared levels
# --------------------------------------------------------------------------------------------------------------------

def _level(v) -> Optional[float]:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    v = float(v)
    return v if math.isfinite(v) else None


def resolve_task_dir(task_path: Optional[str], job_dir: Path, task_name: str) -> Optional[Path]:
    """The task folder a trial ran. Harbor 0.28.0 records ``config.task.path`` in each trial's result.json (absolute,
    or relative to the directory Harbor ran in; aim_harbor.runner runs it from the repo root). Falls back to the job
    config's ``datasets[].path`` joined with the task name."""
    cands: list[Path] = []
    if task_path:
        p = Path(task_path)
        cands += [p] if p.is_absolute() else [paths.REPO_ROOT / p]
    try:
        cfg = json.loads((Path(job_dir) / "config.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cfg = {}
    for ds in (cfg.get("datasets") or []) if isinstance(cfg, dict) else []:
        dp = (ds or {}).get("path") if isinstance(ds, dict) else None
        if dp:
            d = Path(dp) if Path(dp).is_absolute() else paths.REPO_ROOT / dp
            cands.append(d / task_name)
    for c in cands:
        if (c / "task.toml").is_file():
            return c
    return None


def read_declared_levels(task_dir: Path) -> tuple[object, dict, Optional[str]]:
    """(task mhc_level as written, {item key: level as written}, problem or None) from task.toml [metadata]."""
    try:
        doc = tomllib.loads((Path(task_dir) / "task.toml").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return None, {}, f"task.toml unreadable: {type(exc).__name__}: {exc}"
    meta = doc.get("metadata") or {}
    if not isinstance(meta, dict):
        return None, {}, "task.toml [metadata] is not a table"
    over = meta.get("item_mhc_levels") or {}
    if not isinstance(over, dict):
        return meta.get("mhc_level"), {}, "item_mhc_levels is not a table"
    return meta.get("mhc_level"), dict(over), None


def _trial_task_paths(job_dir: Path) -> dict[str, Optional[str]]:
    out: dict[str, Optional[str]] = {}
    for d in sorted(p for p in Path(job_dir).iterdir() if p.is_dir() and (p / "result.json").is_file()):
        try:
            res = json.loads((d / "result.json").read_text(encoding="utf-8"))
        except ValueError:
            continue
        task = str(res.get("task_name") or d.name.split("__")[0])
        tp = (((res.get("config") or {}).get("task")) or {}).get("path")
        if out.get(task) is None:
            out[task] = str(tp) if tp else None
    return out


def item_entry(item: str, raw_level, note: Optional[str]) -> dict:
    if raw_level is None:
        return {"item": item, "mhc_level": None, "location": None, "status": ITEM_NO_LEVEL, "note": note}
    lv = _level(raw_level)
    if lv is None:
        return {"item": item, "mhc_level": None, "location": None, "status": ITEM_BAD_LEVEL,
                "note": f"declared level {raw_level!r} is not a finite number"}
    return {"item": item, "mhc_level": lv, "location": float(mhc_to_logit(lv)), "status": ITEM_USED, "note": note}


def job_item_levels(job_dir: Path, items) -> dict[str, dict]:
    """item id ("<task>/<q>") -> item entry, from the task folders the job's trials ran."""
    task_paths = _trial_task_paths(Path(job_dir))
    cache: dict[str, tuple] = {}
    out: dict[str, dict] = {}
    for item in sorted(set(items)):
        task, _, q = item.partition("/")
        if task not in cache:
            tdir = resolve_task_dir(task_paths.get(task), Path(job_dir), task)
            if tdir is None:
                cache[task] = (None, {}, f"task folder not found (config.task.path {task_paths.get(task)!r})", None)
            else:
                lv, over, problem = read_declared_levels(tdir)
                cache[task] = (lv, over, problem, tdir)
        lv, over, problem, _tdir = cache[task]
        raw = over.get(ITEM_PREFIX + q, over.get(q, lv))
        src = "item_mhc_levels" if (ITEM_PREFIX + q) in over or q in over else "task mhc_level"
        if raw is None:
            note = problem or "task.toml [metadata] declares no mhc_level for this item"
        else:
            note = problem or f"from {src}"
        out[item] = item_entry(item, raw, note)
    return out


# --------------------------------------------------------------------------------------------------------------------
# The rasch block
# --------------------------------------------------------------------------------------------------------------------

def _person(performer: str, status: str, note: Optional[str]) -> dict:
    return {"performer": performer, "measure": None, "se": None, "status": status, "note": note}


def _finite(x) -> Optional[float]:
    return float(x) if x is not None and math.isfinite(float(x)) else None


def rasch_block(rows: list[tuple], performers: list[str], item_levels: dict[str, dict]) -> dict:
    """The summary's ``rasch`` block for (performer, item, rater, score 0/1) rows. ``performers`` lists every performer to
    report (one with no rows is an error person). Never raises on data problems; never shows an error as 0."""
    rows = [(str(p), str(i), str(j), int(x)) for p, i, j, x in rows]
    performers = sorted(set(performers) | {r[0] for r in rows})
    scored = {r[0] for r in rows}
    items = sorted({r[1] for r in rows})
    entries = [item_levels.get(i) or item_entry(i, None, "no declared level was looked up for this item")
               for i in items]
    loc = {e["item"]: e["location"] for e in entries if e["status"] == ITEM_USED}
    label, commit = ENGINE_LABEL, "unknown"

    def err_block(msg: str, why: str) -> dict:
        return {"engine": label, "aim_commit": commit, "items": entries, "error": msg,
                "persons": [_person(p, "error", why) for p in performers]}

    try:
        eng = engine()
        commit = aim_commit()
    except Exception as exc:  # the release engine is missing or its pin fails: report, never invent numbers
        return err_block(f"{type(exc).__name__}: {exc}", "release engine not loaded")
    if not loc:
        msg = ("no item has a declared MHC level (task.toml [metadata] mhc_level), so no measure is estimated"
               if items else "no scored answers")
        return err_block(msg, "no item has a declared MHC level" if items else "no scored trials")

    g = grid()
    persons = []
    for p in performers:
        if p not in scored:
            persons.append(_person(p, "error", "no scored trials (every trial errored)"))
            continue
        resp = [(i, x) for q, i, _j, x in rows if q == p and i in loc]
        if not resp:
            persons.append(_person(p, "error", "no scored answers on items with a declared MHC level"))
            continue
        steps = [np.array([loc[i]], dtype=float) for i, _x in resp]
        cats = [x for _i, x in resp]
        raw, n = sum(cats), len(cats)
        theta, se, flag = eng._mle_theta_se(g, steps, cats)
        if flag == "mle_prior_mode":
            if raw >= n:
                persons.append(_person(p, "extreme_high", f"all {n} located items right: above the range "
                                                          f"(estimator flag {flag})"))
            elif raw <= 0:
                persons.append(_person(p, "extreme_low", f"all {n} located items wrong: below the range "
                                                         f"(estimator flag {flag})"))
            else:
                s_hi, _ = eng._score_and_information(float(g[-1]), steps, cats)
                high = s_hi > 0
                persons.append(_person(p, "extreme_high" if high else "extreme_low",
                                       f"{raw} of {n} located items right, but the estimate lies "
                                       f"{'above' if high else 'below'} the grid ({g[0]:.3f} to {g[-1]:.3f} logits) "
                                       f"(estimator flag {flag})"))
            continue
        th = _finite(theta)
        if th is None:
            persons.append(_person(p, "error", f"estimator returned a non-finite measure (flag {flag})"))
            continue
        persons.append({"performer": p, "measure": th, "se": _finite(se), "status": "estimated",
                        "note": f"{raw} of {n} located items right (estimator flag {flag})"})
    return {"engine": label, "aim_commit": commit, "persons": persons, "items": entries, "error": None}
