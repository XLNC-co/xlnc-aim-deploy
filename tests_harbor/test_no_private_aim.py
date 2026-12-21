"""Tracks A, C and D run with no other AIM source tree available: they import only the release (aim.deploy) and the
shipped add-on.

Each check runs in a fresh Python process (so sys.modules starts clean) with AIM_MAIN_SRC pointed at a folder that does
not exist and the working directory outside the repo. It runs the Track A sweep, the Track C importer, the one-entry
summarize_job, the UI backend's import and the renderer, then asserts by allow-list: every loaded module whose name
starts with "aim" is the release's own `aim` / `aim.deploy...` from this repo's aim/ folder, or a shipped `aim_harbor`
module from this repo's aim_harbor/ folder (a development-only module named in harbor/ADDON_EXCLUDE.txt is refused);
no module is loaded from, and no sys.path entry points into, that folder or any local work folder (the configured
AIM_HARBOR_WORK and every `.harbor-work*` folder in the repo root).
"""
from __future__ import annotations

import ast
import json
import os
import subprocess
from pathlib import Path

import pytest

from aim_harbor import paths, release_score

CHILD = r"""
import glob, json, os, sys
from pathlib import Path
repo, tests, job_root = sys.argv[1], sys.argv[2], Path(sys.argv[3])
sys.path[:0] = [repo, tests]
sys.dont_write_bytecode = True
from conftest import build_synthetic_job
job = build_synthetic_job(job_root)
from aim_harbor import importer, summary, sweep
from aim_harbor.ui import backend, render
s = sweep.sweep(job)
p = importer.import_job(job)
k = summary.summarize_job(job)
u = backend.import_run(job)
html = render.render_summary(s)
real = os.path.realpath
export = real(os.environ["AIM_MAIN_SRC"])
work = [real(w) for w in [os.environ.get("AIM_HARBOR_WORK") or os.path.join(repo, ".harbor-work")]
        + glob.glob(os.path.join(repo, ".harbor-work*")) if w]
outside = [export] + work
def inside(loc, roots):
    loc = real(loc)
    return any(loc == r or loc.startswith(r + os.sep) for r in roots)
bad_mods = []
for name, m in list(sys.modules.items()):
    f = getattr(m, "__file__", None) or ""
    locs = [f] + list(getattr(m, "__path__", []) or [])
    if any(l and inside(l, outside) for l in locs):
        bad_mods.append(name)
ex_file = Path(repo) / "harbor" / "ADDON_EXCLUDE.txt"
dev_only = {ln.strip() for ln in (ex_file.read_text().splitlines() if ex_file.is_file() else [])
            if ln.strip() and not ln.startswith("#")}
release_aim, addon = real(os.path.join(repo, "aim")), real(os.path.join(repo, "aim_harbor"))
banned = []
for name, m in list(sys.modules.items()):
    if not name.startswith("aim"):
        continue
    f = getattr(m, "__file__", None) or ""
    locs = [l for l in [f] + list(getattr(m, "__path__", []) or []) if l]
    if name == "aim" or name == "aim.deploy" or name.startswith("aim.deploy."):
        ok = bool(locs) and all(inside(l, [release_aim]) for l in locs)
    elif name == "aim_harbor" or name.startswith("aim_harbor."):
        rel = os.path.relpath(real(f), real(repo)).replace(os.sep, "/") if f else ""
        ok = bool(f) and inside(f, [addon]) and rel not in dev_only
    else:
        ok = False
    if not ok:
        banned.append(name)
bad_path = [x for x in sys.path if x and inside(x, outside)]
print(json.dumps({"bad_mods": bad_mods, "banned": banned, "bad_path": bad_path,
                  "rasch_error": s["rasch"]["error"], "persons": s["rasch"]["persons"],
                  "import_ok": p["ok"], "n_rows": len(p["rows"]), "import_rasch_same": p["summary"]["rasch"] == s["rasch"],
                  "summarize_same": k["rasch"] == s["rasch"], "ui_kind": u.get("kind"),
                  "html_has_title": "Rasch measure (AIM Deploy inverted CAT; item locations from declared MHC levels)" in html,
                  "aim_paths": list(sys.modules["aim"].__path__)}))
"""


def test_tracks_a_c_d_run_without_the_export(tmp_path):
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH",)}
    env["AIM_MAIN_SRC"] = str(tmp_path / "no-such-export")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    assert not Path(env["AIM_MAIN_SRC"]).exists()
    r = subprocess.run([str(release_score.release_python()), "-B", "-c", CHILD, str(paths.REPO_ROOT),
                        str(paths.REPO_ROOT / "tests_harbor"), str(tmp_path / "jobs")],
                       cwd=str(tmp_path), env=env, capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stderr[-3000:]
    out = json.loads(r.stdout.strip().splitlines()[-1])
    assert out["bad_mods"] == [] and out["banned"] == [] and out["bad_path"] == []
    assert out["aim_paths"] == [str(paths.REPO_ROOT / "aim")]
    assert out["rasch_error"] is None
    est = {p["performer"]: p for p in out["persons"]}
    assert est["oracle"]["status"] == "extreme_high" and est["oracle"]["measure"] is None
    assert sum(1 for p in out["persons"] if p["status"] == "estimated") == 3
    assert out["import_ok"] and out["n_rows"] == 21 and out["import_rasch_same"] and out["summarize_same"]
    assert out["ui_kind"] == "import" and out["html_has_title"]


def _dev_only() -> set:
    f = paths.REPO_ROOT / "harbor" / "ADDON_EXCLUDE.txt"     # development checkout only
    lines = f.read_text().splitlines() if f.is_file() else []
    return {ln.strip() for ln in lines if ln.strip() and not ln.startswith("#")}


def _imported_names(src: str, package: str = "") -> list:
    """Absolute names of every import in src. A relative import (level > 0) is resolved against the module's own
    package, as Python resolves it, so ``from . import x`` in aim_harbor/ui/backend.py is aim_harbor.ui.x."""
    out = []
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Import):
            out += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0:
                base = node.module
            else:
                parts = package.split(".") if package else []
                assert node.level - 1 < len(parts), f"relative import beyond the top-level package {package!r}"
                base = ".".join(parts[:len(parts) - (node.level - 1)] + ([node.module] if node.module else []))
            out += [base] + [f"{base}.{a.name}" for a in node.names]
    return out


def test_imported_names_resolves_relative_imports():
    assert _imported_names("from . import aim_client", "aim_harbor") == ["aim_harbor", "aim_harbor.aim_client"]
    assert _imported_names("from .. import aim_client", "aim_harbor.ui") == ["aim_harbor", "aim_harbor.aim_client"]
    assert _imported_names("from ..sweep import read_trial", "aim_harbor.ui") == ["aim_harbor.sweep",
                                                                                  "aim_harbor.sweep.read_trial"]
    assert _imported_names("from .render import x", "aim_harbor.ui") == ["aim_harbor.ui.render", "aim_harbor.ui.render.x"]
    assert _imported_names("from aim.deploy import severity") == ["aim.deploy", "aim.deploy.severity"]
    with pytest.raises(AssertionError):
        _imported_names("from ... import x", "aim_harbor.ui")


def test_runtime_modules_name_no_export_import():
    """Static check by allow-list: an A/C/D runtime module imports, among names starting with "aim", only the release
    (`aim.deploy...`) and shipped add-on modules (`aim_harbor...` that exist in this tree and are not development-only);
    no other AIM package."""
    runtime = ["sweep.py", "icat.py", "importer.py", "summary.py", "paths.py", "runner.py", "ui/backend.py",
               "ui/render.py", "ui/server.py", "seat_child.py", "seat_score.py", "seat_results.py", "seat_verifier.py",
               "seat_metric.py"]
    dev_only = _dev_only()
    root = paths.REPO_ROOT
    for rel in runtime:
        package = ".".join(["aim_harbor"] + list(Path(rel).parent.parts))
        for name in _imported_names((root / "aim_harbor" / rel).read_text(), package):
            if not name.startswith("aim"):
                continue
            if name == "aim" or name == "aim.deploy" or name.startswith("aim.deploy."):
                continue
            assert name == "aim_harbor" or name.startswith("aim_harbor."), f"{rel}: imports {name}"
            parts = name.split(".")
            files = {"/".join(parts[:i]) + ".py" for i in range(2, len(parts) + 1)} | \
                    {"/".join(parts[:i]) + "/__init__.py" for i in range(1, len(parts) + 1)}
            present = [f for f in files if (root / f).is_file()]
            assert present, f"{rel}: imports {name}, which is not a module of this tree"
            assert not [f for f in present if f in dev_only], f"{rel}: imports development-only {name}"


def test_export_refused_if_it_shadows_the_release_aim(tmp_path, monkeypatch):
    """If a second 'aim' (for example another AIM source tree) were merged into the namespace package, the engine is refused."""
    from aim_harbor import icat
    import aim
    monkeypatch.setattr(aim, "__path__", list(aim.__path__) + [str(tmp_path)])
    with pytest.raises(icat.EngineUnavailable):
        icat.engine()
