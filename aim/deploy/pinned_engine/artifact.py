"""Frozen calibration artifact loading + vintage-hash verification.

The scorer loads ONLY frozen artifacts. It recomputes nothing. The vintage
hash is the content hash of the calibration payload (the frozen identity);
we recompute it at boot and refuse to serve a bank whose hash does not match.

Single shared construction path: `_frozen_scale_from_payload` is the ONE place
a payload dict becomes a FrozenScale (parity note of 2026-09-03). Both the
filesystem loader (canonical service) and the text loader (Worker bundle) go
through it, so the two copies cannot drift.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class ItemBank:
    item_id: str
    delta: float
    delta_se: float
    steps: tuple[float, ...]

    @property
    def n_categories(self) -> int:
        return len(self.steps) + 1


@dataclass(frozen=True)
class FrozenScale:
    scale_id: str
    model: str
    calibrated_at: str
    synthetic_label: str
    grid_from: float
    grid_to: float
    grid_by: float
    anchor_item_count: int
    n_persons_calibration: int
    converged: bool
    items: tuple[ItemBank, ...]
    calibration_vintage_hash: str
    provenance: dict[str, Any]
    source_path: str

    @property
    def grid(self) -> tuple[float, float, float]:
        return (self.grid_from, self.grid_to, self.grid_by)


def _recompute_vintage_hash(payload: dict[str, Any]) -> str:
    """Recompute the content hash over the calibration payload (excludes the
    hash field itself and provenance), matching the Gate-C freeze routine."""
    core = {k: v for k, v in payload.items()
            if k not in ("calibration_vintage_hash", "provenance")}
    return hashlib.sha256(json.dumps(core, sort_keys=True).encode()).hexdigest()


def _frozen_scale_from_payload(payload: dict[str, Any], verify_hash: bool,
                               source: str) -> FrozenScale:
    """The ONE shared payload -> FrozenScale path (hash verify + construct).

    Both loaders below delegate here so the canonical and Worker copies of
    the verification/construction logic cannot drift (the parity note)."""
    declared = payload.get("calibration_vintage_hash", "")
    if verify_hash:
        recomputed = _recompute_vintage_hash(payload)
        if declared != recomputed:
            raise ValueError(
                f"Frozen artifact vintage-hash mismatch for {source}: "
                f"declared={declared[:16]}… recomputed={recomputed[:16]}…")

    items = tuple(
        ItemBank(
            item_id=it["item_id"],
            delta=float(it["delta"]),
            delta_se=float(it.get("delta_se", 0.0)),
            steps=tuple(float(s) for s in it["steps"]),
        )
        for it in payload["items"]
    )
    grid = payload["grid"]
    return FrozenScale(
        scale_id=payload["scale_id"],
        model=payload["model"],
        calibrated_at=payload["calibrated_at"],
        synthetic_label=payload.get("synthetic_label", ""),
        grid_from=float(grid["from"]),
        grid_to=float(grid["to"]),
        grid_by=float(grid["by"]),
        anchor_item_count=int(payload.get("anchor_item_count", 0)),
        n_persons_calibration=int(payload.get("n_persons_calibration", 0)),
        converged=bool(payload.get("converged", False)),
        items=items,
        calibration_vintage_hash=declared,
        provenance=payload.get("provenance", {}),
        source_path=source,
    )


def load_frozen_scale(path: str | Path, verify_hash: bool = True) -> FrozenScale:
    p = Path(path)
    payload = json.loads(p.read_text())
    return _frozen_scale_from_payload(payload, verify_hash=verify_hash,
                                      source=str(p))


def load_frozen_scale_from_text(text: str, source: str = "<bundled>",
                                verify_hash: bool = True) -> FrozenScale:
    """Workers-Python path: the artifact is bundled as a Text module (no local
    file reads in Pyodide). Interface-only adaptation - the vintage-hash
    verification and the FrozenScale construction are IDENTICAL to the
    certified filesystem path (shared `_frozen_scale_from_payload`)."""
    payload = json.loads(text)
    return _frozen_scale_from_payload(payload, verify_hash=verify_hash,
                                      source=source)
