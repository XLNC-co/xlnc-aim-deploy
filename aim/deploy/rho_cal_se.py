"""rho_cal-aware seat variance and the pack-manifest rho_cal_by_level field.

Pure standard library. No clock, no environment, no network.

seat_variance: general form for k judges with weights w_i (sum w_i = 1):
    Var = sum_i w_i^2 s_i^2 + sum_{i != j} w_i w_j rho_ij s_i s_j
which is s^2 * (rho + (1 - rho) / k) when w_i = 1/k, s_i = s and rho_ij = rho.

- rho_cal by level is carried in the pack manifest as the optional field "rho_cal_by_level"
  ({"8": 0.204, ...}, string level keys), covered by the manifest sha256 in packs/INDEX.json.
- A missing level, a missing field or an unusable value raises RhoCalMissing (typed code RHO_CAL_MISSING),
  never KeyError, and never falls back to rho = 0.
- Same-family disclosure: the cross-family rho_cal is applied to every estimated pair, same-family pairs
  included, while no same-family rho_cal is published (SAME_FAMILY_DISCLOSURE).

rho_ij rules:
- a pair with a FIXED_ROW seat: rho_ij = 0;
- otherwise rho_ij = rho_cal of the level.
"""
from __future__ import annotations

import math
from typing import Mapping, Optional, Sequence

FIXED_ROW = "FIXED_ROW"
MANIFEST_RHO_CAL_KEY = "rho_cal_by_level"
LEVELS = (8, 9, 10, 11, 12)

SAME_FAMILY_DISCLOSURE = (
    "The calibration-error correlation rho_cal is the cross-family value of the level, applied to every pair of "
    "estimated seats, including two seats of the same family group, because no same-family rho_cal is published. "
    "A FIXED_ROW seat is independent of every other seat.")


class RhoCalMissing(ValueError):
    """No usable rho_cal for this level in this pack. Fail closed. Typed refusal code RHO_CAL_MISSING."""

    code = "RHO_CAL_MISSING"


class RhoCalManifestInvalid(ValueError):
    """The manifest field rho_cal_by_level is present but malformed. Pack data refusal (SEAT_DATA_INVALID)."""

    code = "SEAT_DATA_INVALID"


class SeatInputInvalid(ValueError):
    code = "SEAT_INPUT_INVALID"


def _finite(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def validate_manifest_rho_cal(manifest: Mapping) -> Optional[dict]:
    """Validate the optional manifest field rho_cal_by_level.

    Returns None when the field is absent (older packs; a multi-judge order on such a pack is refused later with
    RHO_CAL_MISSING when it needs rho_cal). Returns {level:int -> rho:float} when valid.
    Raises RhoCalManifestInvalid when present but not an object of known level keys with finite values in [0, 1],
    or when a level the manifest lists is missing from it.
    """
    if not isinstance(manifest, Mapping) or MANIFEST_RHO_CAL_KEY not in manifest:
        return None
    field = manifest[MANIFEST_RHO_CAL_KEY]
    if not isinstance(field, Mapping) or not field:
        raise RhoCalManifestInvalid("rho_cal_by_level must be a non-empty object")
    out = {}
    for key, value in field.items():
        if not isinstance(key, str) or not key.isdigit() or int(key) not in LEVELS or str(int(key)) != key:
            raise RhoCalManifestInvalid("rho_cal_by_level key %r is not a level 8 to 12" % (key,))
        if not _finite(value) or not (0.0 <= value <= 1.0):
            raise RhoCalManifestInvalid("rho_cal_by_level[%s] must be a finite number from 0 to 1" % key)
        out[int(key)] = float(value)
    levels = manifest.get("levels")
    if isinstance(levels, list):
        missing = [lv for lv in levels if lv not in out]
        if missing:
            raise RhoCalManifestInvalid("rho_cal_by_level lacks level(s) %s" % ", ".join(str(x) for x in missing))
    return out


def rho_cal_table_from_manifest(manifest: Mapping) -> Optional[dict]:
    """The rho_cal table {"by_level": {...}} a scorer passes on, or None when the manifest has no field."""
    table = validate_manifest_rho_cal(manifest)
    return None if table is None else {"by_level": table, "source": "pack_manifest"}


def check_judges(judges: Sequence[Mapping], tol: float = 1e-9, unit_weights: bool = True) -> None:
    if not judges:
        raise SeatInputInvalid("no judges")
    ids = [j["identity"] for j in judges]
    if len(set(ids)) != len(ids):
        raise SeatInputInvalid("a judge appears twice")
    for j in judges:
        if not _finite(j["weight"]) or (unit_weights and j["weight"] < 0.0):
            raise SeatInputInvalid("weight not finite or negative: %s" % j["identity"])
        if not _finite(j["seat_se"]) or j["seat_se"] < 0.0:
            raise SeatInputInvalid("seat_se not finite or negative: %s" % j["identity"])
    if unit_weights and abs(math.fsum(j["weight"] for j in judges) - 1.0) > tol:
        raise SeatInputInvalid("weights do not sum to 1")


def rho_cal_for(rho_cal: Optional[Mapping], level: int) -> float:
    """rho_cal of the level. Raises RhoCalMissing (never KeyError) when absent or unusable."""
    try:
        table = rho_cal.get("by_level") if isinstance(rho_cal, Mapping) else None
        if not isinstance(table, Mapping):
            raise RhoCalMissing("no rho_cal_by_level for this pack")
        value = table.get(level, table.get(str(level)))
    except RhoCalMissing:
        raise
    except Exception:
        raise RhoCalMissing("unreadable rho_cal table")
    if not _finite(value) or not (-1.0 <= value <= 1.0):
        raise RhoCalMissing("no usable rho_cal for level %s" % level)
    return float(value)


def pair_rho(a: Mapping, b: Mapping, level: int, rho_cal: Optional[Mapping]) -> float:
    if a.get("role") == FIXED_ROW or b.get("role") == FIXED_ROW:
        return 0.0
    return rho_cal_for(rho_cal, level)


def needs_rho_cal(judges: Sequence[Mapping]) -> bool:
    """True when some pair of judges is two estimated seats, so rho_cal enters the variance."""
    est = [j for j in judges if j.get("role") != FIXED_ROW]
    return len(est) >= 2


def quadratic_form(judges: Sequence[Mapping], level: int, rho_cal: Optional[Mapping]) -> float:
    """sum_i w_i^2 s_i^2 + sum_{i != j} w_i w_j rho_ij s_i s_j, weights not required to sum to 1."""
    var = math.fsum((j["weight"] * j["seat_se"]) ** 2 for j in judges)
    for a_i, a in enumerate(judges):
        for b in judges[a_i + 1:]:
            var += 2.0 * pair_rho(a, b, level, rho_cal) * a["weight"] * b["weight"] * a["seat_se"] * b["seat_se"]
    return var


def seat_variance(judges: Sequence[Mapping], level: int, rho_cal: Optional[Mapping]) -> float:
    check_judges(judges)
    if not needs_rho_cal(judges):
        return math.fsum((j["weight"] * j["seat_se"]) ** 2 for j in judges)
    return quadratic_form(judges, level, rho_cal)


def seat_variance_independence(judges: Sequence[Mapping]) -> float:
    check_judges(judges)
    return math.fsum((j["weight"] * j["seat_se"]) ** 2 for j in judges)


def seat_variance_equal(s: float, rho: float, k: int) -> float:
    if k < 1:
        raise SeatInputInvalid("k must be at least 1")
    return s * s * (rho + (1.0 - rho) / k)
