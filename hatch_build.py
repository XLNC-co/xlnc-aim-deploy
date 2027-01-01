# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Keep tests and local private files out of both distributions.

Hatch force-include ignores .gitignore, so every forced directory is expanded here and filtered file by file.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

from hatchling.builders.hooks.plugin.interface import BuildHookInterface

LOCAL_DIRS = frozenset({
    ".git", ".hg", ".tools", ".venv", "__pycache__", ".pytest_cache", ".mypy_cache",
    ".ruff_cache", ".tox", ".nox", ".idea", ".vscode", ".hatch", ".github",
})
PRIVATE_NAMES = frozenset({
    ".env", ".netrc", ".pypirc", ".npmrc", ".ds_store", "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519",
    "credentials.json", "secrets.json", "secrets.toml",
})
PRIVATE_SUFFIXES = (".pem", ".key", ".p12", ".pfx", ".pyc", ".pyo", ".pyd", ".sqlite", ".sqlite3", ".db")


def excluded_dir(rel: str) -> bool:
    name = rel.rsplit("/", 1)[-1]
    return (
        name in LOCAL_DIRS
        or name.startswith((".venv", ".harbor-work"))
        or rel in ("tests", "tests_harbor", "ui/tests", "ui/scratch")
    )


def excluded_file(rel: str) -> bool:
    name = rel.rsplit("/", 1)[-1].lower()
    return name in PRIVATE_NAMES or name.startswith(".env.") or name.endswith(PRIVATE_SUFFIXES)


def tracked_files(root: Path):
    """Tracked paths when root is itself a git checkout; None for an extracted source distribution."""
    if not (root / ".git").exists():
        return None
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    try:
        out = subprocess.run(
            ["git", "--no-optional-locks", "-C", str(root), "ls-files", "-z"],
            capture_output=True, check=True, env=env, timeout=30,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError("Cannot list tracked files for the build. Build from a clean copy of the release.") from exc
    return {p for p in os.fsdecode(out.stdout).split(chr(0)) if p}


def distribution_files(root: Path, source: str, tracked=None):
    start = root / source

    def allowed(path: Path) -> bool:
        rel = path.relative_to(root).as_posix()
        if excluded_file(rel):
            return False
        if tracked is not None and rel not in tracked:
            return False
        if path.is_symlink():
            raise RuntimeError("Refusing to package a symbolic link: " + rel)
        return path.is_file()

    if start.is_symlink():
        raise RuntimeError("Refusing to package a symbolic link: " + source)
    if start.is_file():
        if allowed(start):
            yield source
        return
    if not start.is_dir():
        raise FileNotFoundError(source)
    for current, dirs, names in os.walk(start, followlinks=False):
        base = Path(current)
        for d in list(dirs):
            rel = (base / d).relative_to(root).as_posix()
            if (base / d).is_symlink():
                raise RuntimeError("Refusing to package a symbolic link: " + rel)
            if excluded_dir(rel):
                dirs.remove(d)
        dirs.sort()
        for name in sorted(names):
            path = base / name
            if allowed(path):
                yield path.relative_to(root).as_posix()


class FilteredBuildHook(BuildHookInterface):
    def initialize(self, version, build_data):
        import tomllib

        root = Path(self.root)
        tracked = tracked_files(root)
        config = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
        targets = config["tool"]["hatch"]["build"]["targets"]
        wheel = targets["wheel"]["force-include"]

        if self.target_name == "wheel":
            filtered = {}
            for source, target in wheel.items():
                is_dir = (root / source).is_dir()
                for rel in distribution_files(root, source, tracked):
                    dest = target if not is_dir else target.rstrip("/") + "/" + rel[len(source) + 1:]
                    filtered[str(root / rel)] = dest
            mapping = self.build_config.force_include
            mapping.clear()
            mapping.update(filtered)
            self.build_config.set_exclude_all()
        elif self.target_name == "sdist":
            filtered = build_data.setdefault("force_include", {})
            for source in targets["sdist"]["include"]:
                for rel in distribution_files(root, source.lstrip("/"), tracked):
                    filtered[str(root / rel)] = rel
            self.build_config.set_exclude_all()
