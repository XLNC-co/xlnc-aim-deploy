# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Resolve which calibration pack root and pack id a caller should load.

Precedence:
1. Explicit pack_id: shipped index always returns the repository root (stable replay);
   otherwise the local store, re-verified on every load.
2. active_by_scale[scale_id] in the local store when the operator selected a pack.
3. The shipped default in the repository root.
"""
from __future__ import annotations

import os
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Optional

from aim.deploy import local_packs as LP
from aim.deploy import pack_index as PI
from aim.deploy.seat_data import repo_root as shipped_repo_root

# Process-wide lock: frozen_loader_key mutates os.environ around a load.
_LOAD_LOCK = threading.RLock()


class PackSelectError(ValueError):
    def __init__(self, code: str, message: str):
        self.code = code
        self.message = message
        super().__init__(code + ": " + message)


def _repo(repo_root: Optional[Path] = None) -> Path:
    return shipped_repo_root() if repo_root is None else Path(repo_root)


def resolve(pack_id: Optional[str] = None, scale_id: str = "mhc",
            repo_root: Optional[Path] = None, store_dir: Optional[Path] = None) -> tuple:
    """(root, pack_id) for the pack a caller should load."""
    repo = _repo(repo_root)
    store = LP.store_dir(store_dir)
    try:
        index = PI.read_index(repo)
    except PI.PackChainError as exc:
        raise PackSelectError(exc.code or "SEAT_DATA_INVALID", str(exc.file or "packs/INDEX.json")) from None
    shipped_ids = {e["pack_id"] for e in index["packs"]}
    if pack_id is not None:
        if not isinstance(pack_id, str) or not pack_id:
            raise PackSelectError("PACK_UNKNOWN", "pack_id is invalid.")
        if pack_id in shipped_ids:
            return repo, pack_id
        try:
            root = LP.local_root_for(pack_id, store=store, repo_root=repo)
        except LP.LocalPackError as exc:
            raise PackSelectError(exc.code, exc.message) from None
        return root, pack_id
    try:
        registry = LP.read_registry(store)
    except LP.LocalPackError as exc:
        raise PackSelectError(exc.code, exc.message) from None
    active = (registry.get("active_by_scale") or {}).get(scale_id)
    if isinstance(active, str) and active:
        if active in shipped_ids:
            return repo, active
        try:
            root = LP.local_root_for(active, store=store, repo_root=repo)
        except LP.LocalPackError as exc:
            raise PackSelectError(exc.code, exc.message) from None
        return root, active
    return repo, index["default"]


def is_shipped_root(root: Path, repo_root: Optional[Path] = None) -> bool:
    try:
        return Path(root).resolve() == _repo(repo_root).resolve()
    except OSError:
        return False


def _as_seat_refusal(exc: PackSelectError, pack_id: Optional[str]):
    from aim.deploy import seat_data as sd
    if exc.code == "PACK_UNKNOWN":
        return sd.SeatDataRefused("PACK_UNKNOWN", pack_id)
    if exc.code in sd.REFUSALS:
        return sd.SeatDataRefused(exc.code)
    return sd.SeatDataRefused("SEAT_DATA_INVALID")


@contextmanager
def frozen_loader_key(root: Path, pack_id: str, store_dir: Optional[Path] = None) -> Iterator[None]:
    """Give the frozen seat_data loader the trusted key of a local signed pack.

    Local-store verification ignores XLNC_PACK_PUBLIC_KEY. The frozen loader still
    reads that variable when SIGNATURE.json is present, so this sets it only for
    the duration of the load and restores the previous value afterwards.
    """
    if is_shipped_root(root):
        yield
        return
    key_hex = LP.trusted_key_hex_for_installed(pack_id, store=store_dir)
    previous = os.environ.get("XLNC_PACK_PUBLIC_KEY")
    try:
        if key_hex:
            os.environ["XLNC_PACK_PUBLIC_KEY"] = key_hex
        elif "XLNC_PACK_PUBLIC_KEY" in os.environ:
            # Unsigned local packs must not pick up a foreign env key.
            os.environ.pop("XLNC_PACK_PUBLIC_KEY", None)
        yield
    finally:
        if previous is None:
            os.environ.pop("XLNC_PACK_PUBLIC_KEY", None)
        else:
            os.environ["XLNC_PACK_PUBLIC_KEY"] = previous


def load_seat_data(pack_id: Optional[str] = None, scale_id: str = "mhc",
                   repo_root: Optional[Path] = None, store_dir: Optional[Path] = None):
    """Load seat data for the resolved pack. Identical to seat_data.load_seat_data when no local pack is active."""
    from aim.deploy import seat_data as sd
    with _LOAD_LOCK:
        try:
            root, resolved = resolve(pack_id=pack_id, scale_id=scale_id, repo_root=repo_root, store_dir=store_dir)
        except PackSelectError as exc:
            raise _as_seat_refusal(exc, pack_id if pack_id is not None else None) from None
        if is_shipped_root(root, repo_root):
            if pack_id is None and resolved == PI.default_pack_id(_repo(repo_root)):
                return sd.load_seat_data()
            return sd.load_seat_data(pack_id=resolved)
        try:
            with frozen_loader_key(root, resolved, store_dir=store_dir):
                return sd.load_seat_data(root, pack_id=resolved)
        except sd.SeatDataRefused:
            raise
        except LP.LocalPackError as exc:
            raise _as_seat_refusal(PackSelectError(exc.code, exc.message), resolved) from None
