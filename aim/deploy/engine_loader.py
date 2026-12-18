"""Static loader for the pinned CAT engine (AIM Deploy public release 1, early preview).

The engine (engine.py) and its sibling (artifact.py) ship byte for byte as pinned, in the package
aim.deploy.pinned_engine. This module checks both files' git blob ids against the pins first, then imports the engine
with a plain import statement. There is no path based or dynamic loading, so the import closure is provable by
reading the source.

Pins (git blob ids, sha1 of b"blob <len>" + NUL + content):
  engine.py    d145bd03a23c684e439cd2135369b2391ae46b9c
  artifact.py  43c7fced3cdad38074f51e83383c1c3c4d05938d
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

ENGINE_BLOB_SHA = "d145bd03a23c684e439cd2135369b2391ae46b9c"
ARTIFACT_PY_BLOB_SHA = "43c7fced3cdad38074f51e83383c1c3c4d05938d"
PINNED_DIR = Path(__file__).resolve().parent / "pinned_engine"
ENGINE_MODULE = "aim.deploy.pinned_engine.engine"
ARTIFACT_MODULE = "aim.deploy.pinned_engine.artifact"


class PinnedEngineMismatch(RuntimeError):
    """A pinned engine file differs from its pin, or the module in memory is not the verified file."""


def git_blob_sha(data: bytes) -> str:
    """git's blob id: sha1 of b'blob <len>' + NUL + content."""
    return hashlib.sha1(b"blob %d\x00" % len(data) + data).hexdigest()


def verify_file(path: Path, expected: str) -> None:
    got = git_blob_sha(Path(path).read_bytes())
    if got != expected:
        raise PinnedEngineMismatch(f"{Path(path).name}: git blob {got} != pinned {expected}")


def _check_loaded(name: str, path: Path) -> None:
    mod = sys.modules.get(name)
    if mod is not None and Path(getattr(mod, "__file__", "") or "").resolve() != path.resolve():
        raise PinnedEngineMismatch(f"{name} in memory is not the verified file")


_ENGINE = None


def pinned_engine():
    """The pinned engine module. Verifies both pins before the first import; on later calls returns the same module."""
    global _ENGINE
    if _ENGINE is None:
        eng_path, art_path = PINNED_DIR / "engine.py", PINNED_DIR / "artifact.py"
        verify_file(eng_path, ENGINE_BLOB_SHA)
        verify_file(art_path, ARTIFACT_PY_BLOB_SHA)
        _check_loaded(ENGINE_MODULE, eng_path)
        _check_loaded(ARTIFACT_MODULE, art_path)
        from aim.deploy.pinned_engine import engine as _eng
        _check_loaded(ENGINE_MODULE, eng_path)
        _check_loaded(ARTIFACT_MODULE, art_path)
        _ENGINE = _eng
    return _ENGINE


__all__ = ["ENGINE_BLOB_SHA", "ARTIFACT_PY_BLOB_SHA", "PinnedEngineMismatch", "git_blob_sha", "verify_file", "pinned_engine"]
