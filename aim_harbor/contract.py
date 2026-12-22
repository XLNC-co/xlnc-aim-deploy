"""The Harbor add-on's shared contract: error classes, row keys, the regrade chain and the live-judge refusal. Stdlib only.

One module holds these names for the verifier, the release-scorer bridge, the importer and the UI, so each class is
ONE object wherever it is imported from.

Imported by the host-side Harbor verifier (.venv-harbor, no numpy): nothing here imports a third-party package.

Errors. Every failure raises a subclass of AimError (never returns 0). The class names are the keys of the job
config's override_error_policy (Harbor keys policies by type(e).__name__: harbor/models/trial/result.py:40-47,
harbor/models/trial/error_policy.py:118-122).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Optional

TRIAL_LABEL = (
    "COMMUNITY / UNSIGNED. Signed, maintained calibration updates and additional "
    "scales are available from XLNC (https://xlnc.co/aim-deploy / matt@xlnc.co)."
)
STATE_ENV = "AIM_HARBOR_AIM_STATE"
JUDGE_BASE_URL_ENV = "AIM_HARBOR_JUDGE_BASE_URL"
JUDGE_KEY_ENV = "AIM_HARBOR_JUDGE_API_KEY"
JUDGE_PRESET_ENV = "AIM_HARBOR_JUDGE_PRESET"


# ----------------------------------------------------------------------------------------------------------- errors
class AimError(Exception):
    """Any reason a trial cannot be scored. Never a 0."""


class AimPreflightError(AimError):
    """Credential, license, calibration or anchor preflight failed: the trial errors."""


class AimCredentialError(AimPreflightError):
    """A credential or license was refused."""


class AimUnreachableError(AimError):
    """No answer from a service (connection refused, timeout)."""


class AimServiceRefused(AimError):
    def __init__(self, code: str, detail: str = "", status: Optional[int] = None):
        super().__init__(f"{code}: {detail}" + (f" (HTTP {status})" if status else ""))
        self.code, self.detail, self.status = code, detail, status


class AimGateFailed(AimServiceRefused):
    """AIM refused the ratings at one of its own gates."""


class AimUndecided(AimError):
    """The waypoint was not decided: an error, not 0."""


class AimNoEstimate(AimError):
    """AIM reported no estimate (stop_reason EXTREME or OUT_OF_CALIBRATED_RANGE)."""


class AimEmptyArtifact(AimError):
    """The work product is missing or empty."""


class AimResultInvalid(AimError):
    """A result is not what the contract says (no row, several rows, missing field)."""


class AimJudgeError(AimError):
    """The judge step refused (for example: the fake judges have no ratings for this text)."""


class LiveJudgeNotAuthorized(AimJudgeError):
    """A bring-your-own-key judge is configured, but live judge calls are off in this release. No call is made."""


class AimUnexpectedError(AimError):
    """Any other exception in the verifier (an OSError reading the artifact, a bad config value ...). Wrapped so that
    Harbor applies the pinned AIM error policy instead of UNKNOWN_ERROR_POLICY (retry, grade, valid reward;
    harbor/models/trial/error_policy.py:33-35)."""


ERROR_CLASSES = (AimError, AimPreflightError, AimCredentialError, AimUnreachableError, AimServiceRefused,
                 AimGateFailed, AimUndecided, AimNoEstimate, AimEmptyArtifact, AimResultInvalid, AimJudgeError,
                 LiveJudgeNotAuthorized, AimUnexpectedError)
ERROR_CLASS_NAMES = tuple(c.__name__ for c in ERROR_CLASSES)


# ---------------------------------------------------------------------------------------------------------- row key
def row_key(task_name: str, source_trial_name: str, calibration_version: str) -> str:
    return f"harbor:{task_name}:{source_trial_name}|{calibration_version}"


def row_key_sha(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


MAX_REGRADE_CHAIN = 64


def _source_trial_path(trial_dir: Path) -> Optional[Path]:
    try:
        cfg = json.loads((Path(trial_dir) / "config.json").read_text())
    except (OSError, ValueError):
        return None
    src = cfg.get("source_trial") if isinstance(cfg, dict) else None
    if isinstance(src, dict) and src.get("path"):
        return Path(src["path"])
    return None


def source_trial_name(trial_dir: Path) -> str:
    """The ORIGINAL trial's name: follow config.json source_trial.path back through every regrade.

    Harbor gives each regrade trial a new name and points source_trial.path only at its IMMEDIATE source
    (harbor/models/trial/config.py:468-495), so a regrade of a regrade would otherwise key a new row. A trial with no
    source_trial is the original. A source folder that is gone is taken as the end of the chain."""
    cur = Path(trial_dir)
    seen = set()
    for _ in range(MAX_REGRADE_CHAIN):
        nxt = _source_trial_path(cur)
        if nxt is None:
            return cur.name
        key = str(nxt.resolve()) if nxt.exists() else str(nxt)
        if key in seen:
            raise AimResultInvalid(f"the regrade chain of {Path(trial_dir).name} loops at {nxt.name}")
        seen.add(key)
        cur = nxt
        if not (cur / "config.json").is_file():
            return cur.name
    raise AimResultInvalid(f"the regrade chain of {Path(trial_dir).name} is longer than {MAX_REGRADE_CHAIN}")


def level_index(level: Optional[str]) -> int:
    """The (lowest) MHC order of a level string ("L11" -> 11, "L10-L11" -> 10). A missing claim is an error."""
    m = re.fullmatch(r"L(\d{1,2})(?:-L(\d{1,2}))?", level or "")
    if not m:
        raise AimResultInvalid(f"AIM reported no stage claim ({level!r})")
    return int(m.group(1))


def _order(level: str) -> int:
    m = re.fullmatch(r"L?(\d{1,2})", str(level).strip())
    if not m:
        raise AimResultInvalid(f"not an MHC order: {level!r}")
    return int(m.group(1))


# ------------------------------------------------------------------------------------------------------- judges
def judge_mode(environ=None) -> str:
    env = os.environ if environ is None else environ
    return "openai_compatible" if (env.get(JUDGE_BASE_URL_ENV) or env.get(JUDGE_PRESET_ENV)) else "replay"


def fixture_id_for_text(text: bytes) -> str:
    """The fake-judge fixture id of a work product: 't' + the first 40 hex of its sha256."""
    return "t" + hashlib.sha256(text).hexdigest()[:40]


LIVE_JUDGE_REFUSAL = ("LIVE_JUDGE_NOT_AUTHORIZED: an OpenAI-compatible judge is configured, but this local demo makes "
                      "no live judge calls; they are turned off in this release. No call was made. Use the fake "
                      "judges.")


def refuse_live_judges(environ=None) -> None:
    """An OpenAI-compatible judge configured in the environment is refused BEFORE any network call."""
    if judge_mode(environ) == "openai_compatible":
        raise LiveJudgeNotAuthorized(LIVE_JUDGE_REFUSAL)
