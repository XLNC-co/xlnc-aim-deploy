"""Where things live for the Harbor integration (local build, no network, no secrets).

Every location can be overridden by an environment variable so the code runs on another machine.
"""
from __future__ import annotations

import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
WORK_DIR = Path(os.environ.get("AIM_HARBOR_WORK", REPO_ROOT / ".harbor-work"))

# Pinned Harbor release (PyPI package "harbor"); installed into its own venv (.venv-harbor).
HARBOR_VERSION = "0.28.0"


def harbor_bin() -> Path:
    return Path(os.environ.get("AIM_HARBOR_BIN", REPO_ROOT / ".venv-harbor" / "bin" / "harbor"))


def harbor_python() -> Path:
    return Path(os.environ.get("AIM_HARBOR_PYTHON", REPO_ROOT / ".venv-harbor" / "bin" / "python"))


def docker_config_dir() -> Path:
    """Optional Docker config folder for Harbor runs (for example one that adds the Compose v2 plugin). It is used only
    when AIM_HARBOR_DOCKER_CONFIG is set or the default folder exists; otherwise Docker's own config applies."""
    return Path(os.environ.get("AIM_HARBOR_DOCKER_CONFIG", REPO_ROOT / ".tools" / "docker-config"))


def aim_main_src() -> Path:
    """An optional folder of other AIM code, named by AIM_MAIN_SRC (default: `aim-src` in the work folder). Only
    development tools that do not ship read it. The add-on never imports from it and never puts it on sys.path: the
    Rasch measure uses the release's own inverted-CAT engine (aim_harbor/icat.py) and the importer is a standalone
    reader. tests_harbor/test_no_private_aim.py checks that the add-on runs when the folder is absent."""
    return Path(os.environ.get("AIM_MAIN_SRC", WORK_DIR / "aim-src"))


def jobs_dir() -> Path:
    return Path(os.environ.get("AIM_HARBOR_JOBS", WORK_DIR / "jobs"))


def harbor_env(extra: dict | None = None) -> dict:
    """Environment for a Harbor subprocess: inherits the caller's env, adds the optional Docker config and turns telemetry off.

    Nothing here is ever written to a file.
    """
    env = dict(os.environ)
    cfg = docker_config_dir()
    if os.environ.get("AIM_HARBOR_DOCKER_CONFIG") or cfg.is_dir():
        env["DOCKER_CONFIG"] = str(cfg)
    env["HARBOR_TELEMETRY"] = "0"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONPATH"] = os.pathsep.join(p for p in [str(REPO_ROOT), env.get("PYTHONPATH", "")] if p)
    if extra:
        env.update(extra)
    return env
