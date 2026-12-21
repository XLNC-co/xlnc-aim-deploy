"""Host-side Harbor verifier: score a trial's work product with the OPEN-SOURCE AIM Deploy release scorer in this repo
(aim.deploy.severity.estimate_theta_with_caller_severities) and FAKE JUDGES, $0. Runs inside the Harbor process
(.venv-harbor, no numpy), so it is standard library + harbor only; the release runs in a child process
(aim_harbor.release_score -> .venv/bin/python -B -m aim_harbor.release_child).

Only the open-source AIM Deploy is involved: this verifier calls no hosted service.

Harbor behavior relied on (harbor 0.28.0, installed source):
  - BaseVerifier keyword-only constructor and `async def verify(self) -> VerifierResult` (harbor/verifier/base.py:14-43);
    a job selects it with verifier.import_path and passes verifier.kwargs to the constructor
    (harbor/verifier/factory.py:15-43, 76).
  - verify() runs under wait_for_real_time and an exception propagates with its own type
    (harbor/trial/trial.py:1006-1016); Harbor records type(e).__name__ (harbor/models/trial/result.py:40-47) and
    looks the policy up by that name (harbor/models/trial/error_policy.py:118-122). Unknown names are retried and
    graded as valid (error_policy.py UNKNOWN_ERROR_POLICY), so the job config pins every AIM class name to
    should_retry/should_grade/has_valid_reward false.
  - Host copy of declared artifacts: <trial>/artifacts/<container path without the leading slash>
    (harbor/models/trial/paths.py:224-255).
  - Regrade: the new trial's config.json carries source_trial {action: regrade, type: local, path, trial_id}
    (harbor/models/trial/config.py:468-495, 547-560), and the source's artifacts are seeded into the new trial.
  - VerifierResult(rewards: dict[str, float|int] | None) (harbor/models/verifier/result.py:4).

Rules (result invariants): an empty or missing work product, a preflight failure (release files, the cut file's
certification gate, engine pins, a pinned calibration version that differs, no severity set for a judge or one
outside -3..+3), a release refusal of the ratings (a gate failure), a judge without step values, an undecided waypoint or no estimate RAISES
(an errored trial, excluded from every mean), never 0. Any non-AIM exception is wrapped as AimUnexpectedError so the
pinned error policy applies.
reward: 1 when the release cut-mapping level of the measure is at or above the waypoint, else 0 (location only; the
release's level test is held, so the level_claim gate is NOT REPORTED; release_score.waypoint_reward).
Rewards: only {reward, aim_scored}; the numbers live in <trial>/verifier/aim_block.json.
Severity: verifier kwarg `severities`: "published_table_r3" (the shipped job configs) takes each judge's severity from
the scoring rows r3 of the published table (sha256 1976bc0de7340809364237cfca239429dc5c68832708db24749c0429df0d990c; in this repository
ui/severity_table/PUBLISHED_SEVERITY_TABLE.json, see aim_harbor/severity_table.py; its Cal-2027.01 calibration
records are not used) at `severity_level`, default the waypoint; the table covers L10 and L11, and any other level or judge is
refused (NO_PUBLISHED_SEVERITY), never defaulted. Or a mapping {judge id: your own value, positive = harsh}.
release_score.release_lambda is the one sign flip. Row key: harbor:<task>:<ORIGINAL trial name>|<calibration version>, following source_trial back
through every regrade; the row store makes a regrade (or a regrade of a regrade) re-score the same row and require the
identical result, with no second row.
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any, Optional

from harbor.models.verifier.result import VerifierResult
from harbor.verifier.base import BaseVerifier

from aim_harbor import contract as C
from aim_harbor import release_score as RS

_REPO = Path(__file__).resolve().parent.parent
BLOCK_FILE = "aim_block.json"
REWARD_RULE = ("1 when the release cut-mapping level of the measure is at or above the waypoint, else 0; location "
               "only (the release's level test is held: aim/deploy/ladder.py HOLD_FIX_LANDED)")


source_trial_name = C.source_trial_name
level_index = C.level_index


class AimVerifier(BaseVerifier):
    def __init__(self, *, scale_id: str = "mhc-l713", waypoint: Optional[str] = None,
                 artifact_relpath: str = "app/work_product.txt", fixtures_dir: Optional[str] = None,
                 severities: Any = None, expected_calibration_version: Optional[str] = None,
                 timeout_s: float = 300.0, severity_level: Optional[str] = None, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.scale_id = scale_id
        # severities: "published_table_r3" scores with the published table's scoring rows r3 (severity_table.py) at
        # severity_level, which defaults to the waypoint (L10 or L11; any other level is refused, never defaulted);
        # or a mapping {judge id: value} set in the job config (the user's own estimates, positive = harsh).
        self.severity_level = severity_level or waypoint
        self.waypoint = waypoint
        self.artifact_relpath = artifact_relpath
        fx = Path(fixtures_dir) if fixtures_dir else None
        self.fixtures_dir = (fx if fx is None or fx.is_absolute() else _REPO / fx)
        self.severities = severities
        self.expected_calibration_version = expected_calibration_version
        self.timeout_s = float(timeout_s)

    def _write_block(self, block: dict) -> None:
        try:
            d = Path(self.trial_paths.verifier_dir)
            d.mkdir(parents=True, exist_ok=True)
            (d / BLOCK_FILE).write_text(json.dumps(block, indent=1, sort_keys=True) + "\n")
        except OSError:
            pass

    def _score(self) -> dict:
        trial_dir = Path(self.trial_paths.trial_dir)
        cal, key = None, None
        try:
            if not self.waypoint:
                raise C.AimUndecided("no waypoint configured (verifier kwarg waypoint, e.g. L10)")
            cal = RS.calibration_version(RS.preflight(self.expected_calibration_version))   # before the artifact
            original = source_trial_name(trial_dir)
            key = C.row_key(self.task.name, original, cal)
            art = Path(self.trial_paths.artifacts_dir) / self.artifact_relpath
            if not art.is_file():
                raise C.AimEmptyArtifact(f"the declared work product {self.artifact_relpath} is missing")
            data = art.read_bytes()
            if not data.strip():
                raise C.AimEmptyArtifact(f"the declared work product {self.artifact_relpath} is empty")
            # The waypoint decision runs on the release's answer BEFORE the row is stored, so an undecided waypoint
            # leaves no row behind.
            out = RS.score_work_product(data, key_for=lambda c: C.row_key(self.task.name, original, c),
                                        severities=self.severities, fixtures_dir=self.fixtures_dir,
                                        expected_calibration_version=self.expected_calibration_version,
                                        timeout_s=self.timeout_s, severity_source="job_config",
                                        severity_level=getattr(self, "severity_level", None) or self.waypoint,
                                        check=lambda a: RS.waypoint_reward(a["level_order"], self.waypoint,
                                                                           a["ladder_levels"]))
            block, ok = out["block"], out["ok"]
            key = out["key"]
            decision = RS.waypoint_reward(ok["level_order"], self.waypoint, ok["ladder_levels"])
            # Rewards carry ONLY the decision and the scored flag. Harbor averages every reward key
            # when a job has no metrics config (the CLI `harbor job regrade --verifier` route), which would publish a
            # mean of ordinal levels, measures and SEs the scorer never produced. The measure, SE and level are in
            # <trial>/verifier/aim_block.json, which aim_results reads.
            rewards = {"reward": decision, "aim_scored": 1}
            self._write_block({"aim": block, "waypoint": self.waypoint, "reward": decision, "reward_rule": REWARD_RULE,
                               "reused_row": out["reused"], "engine": RS.RELEASE_ENGINE,
                               "details": {"method": ok.get("method"), "zone": ok.get("zone"),
                                           "cut_se_at_level": ok.get("cut_se_at_level"), "files": ok.get("files"),
                                           "n_ratings": ok.get("n_ratings"), "severities": out["severities"],
                                           "fixture": out["fixture"]}})
            return rewards
        except C.AimError as e:
            self._write_block({"aim": RS.error_block(e, calibration_version=cal, key=key), "waypoint": self.waypoint,
                               "engine": RS.RELEASE_ENGINE})
            raise
        except Exception as e:
            # Anything else (OSError on the artifact, a bad kwarg ...) is wrapped so Harbor applies the pinned AIM
            # policy, not UNKNOWN_ERROR_POLICY (retry, grade, valid reward; error_policy.py:33-35).
            w = C.AimUnexpectedError(f"{type(e).__name__}: {e}")
            self._write_block({"aim": RS.error_block(w, calibration_version=cal, key=key), "waypoint": self.waypoint,
                               "engine": RS.RELEASE_ENGINE})
            raise w from e

    async def verify(self) -> VerifierResult:
        rewards = await asyncio.to_thread(self._score)
        return VerifierResult(rewards=rewards)
