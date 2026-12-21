"""The Harbor add-on is modular: the shipped tree works without the development-only files (harbor/ADDON_EXCLUDE.txt).

Builds the shipped tree in a temporary folder (every file git tracks, minus the exclude list),
then, in that tree: every shipped aim_harbor module imports; no shipped module names an excluded module in an import;
and the shipped fast tests pass with the release venv. $0, no Docker, no key. The release's own files (aim/, data/,
packs/) are copied unchanged.
"""
from __future__ import annotations

import ast
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from aim_harbor import paths

REPO = paths.REPO_ROOT
EXCLUDE_FILE = REPO / "harbor" / "ADDON_EXCLUDE.txt"


def excludes() -> list:
    # The exclude list names itself, so a shipped or layered tree does not carry it: no list, nothing to exclude.
    if not EXCLUDE_FILE.is_file():
        return []
    return [ln.strip() for ln in EXCLUDE_FILE.read_text().splitlines() if ln.strip() and not ln.startswith("#")]


def _excluded(rel: str, ex: list) -> bool:
    return any(rel == e or (e.endswith("/") and rel.startswith(e)) for e in ex)


def shipped_files() -> list:
    """Every file git tracks, minus the exclude list: what harbor/layer_addon.py layers (untracked files never ship)."""
    out = subprocess.run(["git", "ls-files", "--cached"], cwd=REPO,
                         capture_output=True, text=True, check=True).stdout.splitlines()
    ex = excludes()
    return sorted(f for f in out if (REPO / f).is_file() and not _excluded(f, ex))


def _exclude_list_tracked() -> bool:
    """True when this is a git checkout whose index tracks harbor/ADDON_EXCLUDE.txt (the development checkout)."""
    try:
        r = subprocess.run(["git", "ls-files", "--error-unmatch", "harbor/ADDON_EXCLUDE.txt"], cwd=REPO,
                           capture_output=True, text=True)
    except OSError:
        return False
    return r.returncode == 0


def in_development_checkout() -> bool:
    """True in the add-on's development checkout. A shipped or layered tree does not carry the exclude list (and a git
    checkout of a layered tree does not track it), so the tests of this module have nothing to build from there. A
    checkout that tracks the list but has lost it, or has lost an excluded file, is an error, not a skip."""
    if not EXCLUDE_FILE.is_file():
        if _exclude_list_tracked():
            raise RuntimeError("harbor/ADDON_EXCLUDE.txt is tracked by git but missing on disk")
        return False
    missing = [e for e in excludes() if not (REPO / e.rstrip("/")).exists()]
    if missing:
        raise RuntimeError(f"development checkout: excluded files are missing (delete nothing): {missing}")
    return True


pytestmark = pytest.mark.skipif(not in_development_checkout(),
                                reason="development checkout only: this tree is already the shipped tree")


def test_every_excluded_path_exists_and_is_kept():
    for e in excludes():
        assert (REPO / e.rstrip("/")).exists(), e          # delete nothing: excluded files stay on the branch


def test_no_shipped_module_imports_an_excluded_one():
    ex_mods = {e[:-3].replace("/", ".") for e in excludes() if e.endswith(".py")}
    bad = []
    for f in shipped_files():
        if not f.endswith(".py") and f != "bin/aim-deploy":
            continue
        tree = ast.parse((REPO / f).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module] + [f"{node.module}.{a.name}" for a in node.names]
            bad += [(f, n) for n in names if n in ex_mods or n.split(".")[-1] in {m.split(".")[-1] for m in ex_mods}
                    and n.startswith("aim_harbor")]
            if isinstance(node, ast.ImportFrom) and node.module == "aim_harbor":
                bad += [(f, a.name) for a in node.names if f"aim_harbor.{a.name}" in ex_mods]
    assert not bad, bad


def test_shipped_tree_imports_and_passes_its_fast_tests(tmp_path):
    root = tmp_path / "shipped"
    for f in shipped_files():
        dst = root / f
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO / f, dst)
    for e in excludes():
        assert not (root / e.rstrip("/")).exists(), e
    check_tree(root, tmp_path, skip={"tests_harbor/test_addon_manifest.py", "tests_harbor/test_layer_addon.py"})


def check_tree(root: Path, tmp_path: Path, skip: set) -> None:
    """In a tree built from the shipped files (alone, or layered onto a release tree): every aim_harbor module imports,
    and the shipped fast tests pass. Also used by tests_harbor/test_layer_addon.py."""
    # A user installs the venvs into the shipped tree (harbor/MODULE.md); here they are linked, never copied.
    for venv in (".venv", ".venv-harbor"):
        if (REPO / venv).is_dir() and not (root / venv).exists():
            (root / venv).symlink_to(REPO / venv, target_is_directory=True)
    py = str(REPO / ".venv" / "bin" / "python")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("AIM_HARBOR_", "AIM_MAIN"))}
    env.update({"PYTHONPATH": str(root), "PYTHONDONTWRITEBYTECODE": "1", "AIM_MAIN_SRC": str(tmp_path / "none"),
                "AIM_HARBOR_RELEASE_PYTHON": py, "AIM_HARBOR_BIN": str(paths.harbor_bin()),
                "AIM_HARBOR_PYTHON": str(paths.harbor_python()), "AIM_HARBOR_WORK": str(tmp_path / "work")})
    files = sorted(p.relative_to(root).as_posix() for p in root.rglob("*")
                   if p.is_file() and not p.relative_to(root).parts[0].startswith(".venv"))
    # Modules that import Harbor itself (the verifier, the fixture agent) load in Harbor's venv; the rest in the
    # release venv. Each set must import cleanly from the tree alone.
    mods = [f for f in files if f.startswith("aim_harbor/") and f.endswith(".py")]
    needs_harbor = sorted(f[:-3].replace("/", ".") for f in mods
                          if "from harbor." in (root / f).read_text() or "import harbor" in (root / f).read_text())
    plain = sorted(f[:-3].replace("/", ".") for f in mods if f[:-3].replace("/", ".") not in needs_harbor)
    assert "aim_harbor.verifier" in needs_harbor
    assert "aim_harbor.seat_verifier" in needs_harbor
    code = "import importlib,sys\nfor m in sys.argv[1:]: importlib.import_module(m)\nprint('ok', len(sys.argv)-1)"
    for interp, group in ((py, plain), (str(paths.harbor_python()), needs_harbor)):
        r = subprocess.run([interp, "-B", "-c", code, *group], cwd=root, env=env, capture_output=True, text=True)
        assert r.returncode == 0 and r.stdout.startswith("ok"), r.stderr[-2000:]
    tests = sorted(f for f in files if f.startswith("tests_harbor/test_") and f.endswith(".py") and f not in skip)
    r = subprocess.run([py, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider", "-m", "not docker", *tests],
                       cwd=root, env=env, capture_output=True, text=True, timeout=900)
    assert r.returncode == 0, r.stdout[-4000:] + r.stderr[-2000:]
