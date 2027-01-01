# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""The one version source of AIM Deploy, and the build id of the running tree.

VERSION equals the version in pyproject.toml (a test compares them). In a git checkout the build id also names the
commit, and says when tracked files were changed after it. An installed package has no git data: its commit is
"unknown" and the build id says so. Local files and the local git program only; no network.
"""
from __future__ import annotations

import functools
import os
import re
import subprocess
from pathlib import Path

VERSION = "2.1.2"
UNKNOWN = "unknown"
TREE = Path(__file__).resolve().parents[2]
_COMMIT = re.compile(r"[0-9a-f]{40}([0-9a-f]{24})?\Z")


def _git(root: Path, *args):
    """The output of one read-only git command, or None. GIT_ variables are dropped: they can name another tree."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    try:
        out = subprocess.run(["git", "--no-optional-locks", "-C", str(root)] + list(args), capture_output=True,
                             stdin=subprocess.DEVNULL, timeout=10, check=False, env=env)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None
    return os.fsdecode(out.stdout) if out.returncode == 0 else None


@functools.lru_cache(maxsize=8)
def _state(root: Path) -> tuple:
    top = _git(root, "rev-parse", "--show-toplevel")
    # A package installed inside another project's checkout must not report that project's commit.
    if not top or Path(top.rstrip("\n")).resolve() != root:
        return UNKNOWN, None
    commit = (_git(root, "rev-parse", "HEAD") or "").strip()
    if not _COMMIT.match(commit):
        return UNKNOWN, None
    changed = _git(root, "status", "--porcelain", "--untracked-files=no")
    return commit, None if changed is None else bool(changed.strip())


def build_info(root=None) -> dict:
    """{"version", "commit", "dirty", "build_id"}. dirty is true when tracked files differ from the commit, false
    when they do not, and "unknown" without git data. Read once per process and tree."""
    commit, dirty = _state(TREE if root is None else Path(root).resolve())
    if commit == UNKNOWN:
        build_id = VERSION + "+unknown"
    else:
        build_id = VERSION + "+g" + commit[:12] + {True: ".dirty", False: "", None: ".state-unknown"}[dirty]
    return {"version": VERSION, "commit": commit, "dirty": UNKNOWN if dirty is None else dirty, "build_id": build_id}
