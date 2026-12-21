"""Host-side Harbor verifier of the seat path: score a trial's fake seat ratings with the Cal-2027.01 seats. $0.

Runs inside the Harbor process (.venv-harbor, no numpy): standard library, harbor, aim_harbor.seat_score and the module
tops of aim.deploy.seat_data and aim.deploy.seat_scoring. The scoring runs in a child process
(aim_harbor.seat_score.run_seat -> .venv/bin/python -B -m aim_harbor.seat_child).

Kwargs: level (required; one of aim.deploy.seat_data.LEVELS, read here, never typed), artifact_relpath, fixtures_dir,
expected_calibration_version (optional; compared with seat_score.seat_calibration_version()), timeout_s. A waypoint
kwarg is refused: a seat job has no pass or fail.
It writes <trial>/verifier/seat_block.json for a scored trial and for a refused one. A scored trial returns the rewards
{"aim_seat_scored": 1}, which marks a scored trial and is not a pass. A refusal, a fixture without ratings, an empty
work product or any other error raises one of the AIM error classes (pinned to has_valid_reward false in the job
config), so an errored trial is never a number.
"""
from __future__ import annotations

import asyncio
import inspect
import json
from pathlib import Path
from typing import Any, Optional

from harbor.models.verifier.result import VerifierResult
from harbor.verifier.base import BaseVerifier

from aim.deploy import seat_data as sd

from aim_harbor import contract as C
from aim_harbor import seat_score as SS

_REPO = Path(__file__).resolve().parent.parent
_ABSENT = object()
_BASE_KWARGS = frozenset(n for n, p in inspect.signature(BaseVerifier.__init__).parameters.items()
                         if p.kind is inspect.Parameter.KEYWORD_ONLY)


class AimSeatVerifier(BaseVerifier):
    def __init__(self, *, level: Any = None, artifact_relpath: str = "app/work_product.txt",
                 fixtures_dir: Optional[str] = None, expected_calibration_version: Optional[str] = None,
                 timeout_s: float = 300.0, waypoint: Any = _ABSENT, **kwargs: Any) -> None:
        super().__init__(**{k: v for k, v in kwargs.items() if k in _BASE_KWARGS})
        self.unknown_kwargs = sorted(k for k in kwargs if k not in _BASE_KWARGS)
        self.level = level
        self.artifact_relpath = artifact_relpath
        fx = Path(fixtures_dir) if fixtures_dir else None
        self.fixtures_dir = (fx if fx is None or fx.is_absolute() else _REPO / fx)
        self.expected_calibration_version = expected_calibration_version
        self.timeout_s = float(timeout_s)
        self.waypoint = waypoint

    def _write_block(self, block: dict) -> None:
        d = Path(self.trial_paths.verifier_dir)
        d.mkdir(parents=True, exist_ok=True)
        (d / SS.SEAT_BLOCK_FILE).write_text(json.dumps(block, indent=1, sort_keys=True) + "\n")

    def _check_kwargs(self) -> None:
        if getattr(self, "waypoint", _ABSENT) is not _ABSENT:
            raise C.AimPreflightError("SEAT_WAYPOINT_REFUSED: a seat job has no waypoint and no pass or fail; remove "
                                      "the waypoint kwarg")
        if getattr(self, "unknown_kwargs", None):
            raise C.AimPreflightError(", ".join(self.unknown_kwargs))
        lv = self.level
        if isinstance(lv, bool) or not isinstance(lv, int) or lv not in sd.LEVELS:
            raise C.AimPreflightError(f"SEAT_LEVEL_REQUIRED: the seat verifier needs the kwarg level, one of "
                                      f"{', '.join(str(x) for x in sd.LEVELS)}; got {lv!r}")
        if self.expected_calibration_version is not None:
            got = SS.seat_calibration_version()
            if got != self.expected_calibration_version:
                raise C.AimPreflightError(f"SEAT_CALIBRATION_MISMATCH: the job config names "
                                          f"{self.expected_calibration_version!r}; the seat data in this tree is "
                                          f"{got!r}")

    def _score(self) -> dict:
        trial_dir = Path(self.trial_paths.trial_dir)
        try:
            self._check_kwargs()
            original = C.source_trial_name(trial_dir)
            art = Path(self.trial_paths.artifacts_dir) / self.artifact_relpath
            if not art.is_file():
                raise C.AimEmptyArtifact(f"the declared work product {self.artifact_relpath} is missing")
            data = art.read_bytes()
            if not data.strip():
                raise C.AimEmptyArtifact(f"the declared work product {self.artifact_relpath} is empty")
            block = SS.score_seat_work_product(data, level=self.level, fixtures_dir=self.fixtures_dir,
                                               timeout_s=self.timeout_s,
                                               key_for=lambda cal: C.row_key(self.task.name, original, str(cal)))
            self._write_block(block)
            if block["error"] is not None:
                raise SS.error_for(block["result"])
            return {"aim_seat_scored": 1}
        except C.AimError:
            raise
        except Exception as e:
            # Anything else is wrapped so that Harbor applies the pinned AIM policy, not its unknown-error policy.
            raise C.AimUnexpectedError(f"{type(e).__name__}: {e}") from e

    async def verify(self) -> VerifierResult:
        rewards = await asyncio.to_thread(self._score)
        return VerifierResult(rewards=rewards)
