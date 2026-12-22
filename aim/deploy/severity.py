"""AIM Deploy public severity module (derived; release 1, early preview).

Copied definition by definition from the canonical aim/deploy/severity.py (sha256 e43eb8c5). For publication some
names and label strings were reworded; every number and code path is unchanged.
Only the definitions the public scoring path needs are here: no calibration data, no severity tables and no
path based engine loader. The pinned engine comes from aim.deploy.engine_loader (a static import, blob checked).
"""

from __future__ import annotations
import math
from dataclasses import dataclass, fields
from typing import Any, Iterable, Mapping, Optional, Sequence
import numpy as np

from aim.deploy.engine_loader import pinned_engine   # added: the static loader supplies the pinned engine


DATA_LABEL_MOCK = "MOCK"


CARRYOVER_L7_L9 = ("L7 to L9: exploratory and WIDE, not a credential (cert 37cb1570 C1, C7); seated under the Oct 28 "
                   "seating rule, not yet verified by a security review. "
                   "These cells can be picked in Deploy but are never shown as a credential.")


CPK_NOT_RULED = "spec not ruled"


Z95 = 1.959964


MHC_ORDERS = range(7, 14)


DEFAULT_GRID = (-6.0, 6.0, 0.025)   # the pinned artifacts' grid; only the bounds enter the MLE


THETA_RESULT_FIELDS = (
    "customer_run_id", "performer_id", "mhc_order", "theta", "se", "ci95_low", "ci95_high",
    "se_excl_severity_se", "n_items", "n_ratings", "judges", "severity_source_sha256", "severity_file_sha256",
    "scale_artifact_sha256", "engine_sha", "stop_reason", "data_label", "carryover_label", "cpk",
)


NULL_ESTIMATE_STOP_REASONS = ("EXTREME", "OUT_OF_CALIBRATED_RANGE")


SE_PRIMARY_RULE = "The widened SE (incl. severity) is the primary SE and interval"   # widened SE (incl. severity) is primary


class SeverityError(Exception):
    """Base for every gap 2 refusal."""


class SeverityMissing(SeverityError, LookupError):
    """A scored rating has no (rater_id, mhc_order) severity entry. Never defaulted to zero."""


class IntakeRowInvalid(SeverityError, ValueError):
    """An IntakeRow does not conform to the intake row contract, or is not scorable (leak code, range, duplicate)."""


@dataclass(frozen=True)
class ThetaResult:
    """The result contract. theta, se, the CI and se_excl_severity_se are logits, or None when stop_reason is in
    NULL_ESTIMATE_STOP_REASONS (no estimate is shown as a number). se is the PRIMARY SE (SE_PRIMARY_RULE): the
    1/sqrt(TIF) SE widened by the judge-severity SE (widen_se), and it drives ci95_low/ci95_high.
    se_excl_severity_se is the secondary plain 1/sqrt(TIF) SE, never above se. severity_source_sha256 is the table's
    declared source_sha256; severity_file_sha256 is the sha256 of the table file's bytes (None only for a table
    validated from an in-memory object with no bytes)."""
    customer_run_id: str
    performer_id: str
    mhc_order: int
    theta: Optional[float]
    se: Optional[float]
    ci95_low: Optional[float]
    ci95_high: Optional[float]
    se_excl_severity_se: Optional[float]
    n_items: int
    n_ratings: int
    judges: tuple
    severity_source_sha256: str
    severity_file_sha256: Optional[str]
    scale_artifact_sha256: str
    engine_sha: str
    stop_reason: Optional[str]
    data_label: str
    carryover_label: str
    cpk: str

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> "ThetaResult":
        kw = {f.name: d[f.name] for f in fields(cls)}
        kw["judges"] = tuple(kw["judges"])
        kw["stop_reason"] = kw["stop_reason"] or None
        kw["carryover_label"] = kw["carryover_label"] or ""
        return cls(**kw)

    def to_dict(self) -> dict:
        d = {f.name: getattr(self, f.name) for f in fields(self)}
        d["judges"] = list(self.judges)
        return d


def _is_num(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


@dataclass(frozen=True)
class ScaleSteps:
    """item_id -> PCM step thresholds (logits, including the item location), plus the artifact sha and grid."""
    scale_artifact_sha256: str
    items: Mapping[str, Sequence[float]]
    grid: tuple[float, float, float] = DEFAULT_GRID

    @classmethod
    def from_frozen_scale(cls, fs: Any) -> "ScaleSteps":
        return cls(fs.calibration_vintage_hash, {it.item_id: tuple(it.steps) for it in fs.items}, tuple(fs.grid))

    def grid_nodes(self) -> np.ndarray:
        lo, hi, by = self.grid
        return np.arange(lo, hi + 1e-9, by)   # identical construction to CatSession._grid


def shifted_steps(steps: Sequence[float], lam: float) -> np.ndarray:
    """Engine steps for a rating by a judge with severity lam: s_m - lam (pcm3 sign: positive lam = lenient)."""
    return np.asarray(steps, dtype=float) - lam


def estimate_theta(ratings: Iterable[tuple[Sequence[float], int, float | None]],
                   grid: np.ndarray | None = None) -> tuple[float, float, str]:
    """MLE theta, SE = 1/sqrt(TIF) and the engine's estimator flag for (item_steps, category, lambda) triples.

    Calls the pinned engine's _mle_theta_se on severity-shifted steps. lambda None refuses (SeverityMissing)."""
    eng = pinned_engine()
    g = ScaleSteps("", {}).grid_nodes() if grid is None else np.asarray(grid, dtype=float)
    steps_l, cats = [], []
    for steps, cat, lam in ratings:
        if lam is None or not _is_num(lam):
            raise SeverityMissing("rating without a finite lambda; refusing the theta update")
        steps_l.append(shifted_steps(steps, lam))
        cats.append(int(cat))
    if not cats:
        raise IntakeRowInvalid("no ratings to score")
    return eng._mle_theta_se(g, steps_l, cats)


def _stop_reason(theta: float, flag: str, grid: np.ndarray) -> str | None:
    if flag == "mle_prior_mode":
        return "EXTREME"
    if theta <= float(grid[0]) or theta >= float(grid[-1]):
        return "OUT_OF_CALIBRATED_RANGE"
    return None


def widen_se(se: float, info_by_judge: Mapping[str, float], lambda_se_by_judge: Mapping[str, float]) -> float:
    """sqrt(se^2 + sum_j (I_j / I)^2 lambda_se_j^2): the delta-method SE of lambda_uncertainty_diagnostic (judges
    independent, d theta_hat / d lambda_j = -I_j / I). Equals se when every lambda_se_j is 0; never below se."""
    tot = sum(info_by_judge.values())
    add = sum((v / tot * lambda_se_by_judge[j]) ** 2 for j, v in info_by_judge.items())
    return math.sqrt(float(se) ** 2 + add)


# Added for release 1: caller-supplied judge severities are required. Input validation only; the scoring math
# above is unchanged. Release 1 publishes no judge severities, so the caller must supply them.

CALLER_SEVERITIES_REQUIRED = (
    "Cannot score: the caller must supply a judge severity for every judge in the ratings. "
    "This release publishes no judge severities and does not use a default in their place."
)


class CallerSeveritiesRequired(SeverityMissing):
    """Scoring refused: the caller did not supply a finite judge severity for every judge in the ratings."""

    code = "CALLER_SEVERITIES_REQUIRED"


def _has_finite_severity(severities: Mapping[str, float], judge: Any) -> bool:
    return judge in severities and _is_num(severities[judge])


def require_caller_severities(judges: Iterable[Any], severities: Optional[Mapping[str, float]]) -> None:
    """Refuse (CallerSeveritiesRequired) unless severities is a mapping with a finite severity for every judge.
    A severity of 0 is a supplied value and is accepted; None, a missing key or a non-finite value is refused."""
    names = list(dict.fromkeys(judges))
    if severities is None or not isinstance(severities, Mapping):
        raise CallerSeveritiesRequired(CALLER_SEVERITIES_REQUIRED)
    missing = [str(j) for j in names if not _has_finite_severity(severities, j)]
    if missing:
        raise CallerSeveritiesRequired(CALLER_SEVERITIES_REQUIRED + " No usable severity for: " + ", ".join(missing) + ".")


def estimate_theta_with_caller_severities(
        ratings: Iterable[tuple[Any, Sequence[float], int]],
        severities: Optional[Mapping[str, float]],
        grid: np.ndarray | None = None) -> tuple[float, float, str]:
    """Public scoring entry for release 1: (judge, item_steps, category) ratings plus the caller's judge severities.

    Refuses before any scoring if the caller supplied no severities, or a judge in the ratings has none. Otherwise
    calls estimate_theta with (item_steps, category, severity) triples, so the scores are the same as before."""
    rows = list(ratings)
    require_caller_severities((r[0] for r in rows), severities)
    return estimate_theta([(steps, cat, severities[judge]) for judge, steps, cat in rows], grid)



# Added later: empty ratings are refused before the engine loads. Append-only: the two functions
# below replace the earlier definitions of the same names; the text above is unchanged. estimate_theta is unchanged.

NO_RATINGS_SUPPLIED = "Cannot score: no ratings were supplied."

_require_caller_severities_base = require_caller_severities
_estimate_theta_with_caller_severities_base = estimate_theta_with_caller_severities


def require_caller_severities(judges: Iterable[Any], severities: Optional[Mapping[str, float]]) -> None:  # noqa: F811
    """Refuse (CallerSeveritiesRequired) when no judge is named (no ratings were supplied), otherwise as the earlier definition:
    unless severities is a mapping with a finite severity for every judge. A severity of 0 is a supplied value."""
    names = list(dict.fromkeys(judges))
    if not names:
        raise CallerSeveritiesRequired(NO_RATINGS_SUPPLIED)
    _require_caller_severities_base(names, severities)


def estimate_theta_with_caller_severities(  # noqa: F811
        ratings: Iterable[tuple[Any, Sequence[float], int]],
        severities: Optional[Mapping[str, float]],
        grid: np.ndarray | None = None) -> tuple[float, float, str]:
    """Public scoring entry for release 1: (judge, item_steps, category) ratings plus the caller's judge severities.

    Refuses before any scoring, and before the engine loads, if no ratings were supplied, if the caller supplied no
    severities, or if a judge in the ratings has none. Otherwise calls estimate_theta with (item_steps, category,
    severity) triples, so the scores are the same as before."""
    rows = list(ratings)
    require_caller_severities((r[0] for r in rows), severities)
    return _estimate_theta_with_caller_severities_base(rows, severities, grid)


# Added for the result label: the public score carries the result label.
# Append-only: the definition below replaces the earlier definition of the same name; the text above is unchanged, and the
# scoring math and the three returned values are unchanged. The returned value is still a 3-tuple of (theta, se, method),
# so every existing caller, unpacking and comparison behaves as before; it also carries the label, which str() prints
# on its own line after the three values.

RESULT_LABEL = (
    "COMMUNITY / UNSIGNED. Signed, maintained calibration updates and additional "
    "scales are available from XLNC (https://xlnc.co/aim-deploy / matt@xlnc.co)."
)


class LabeledScore(tuple):
    """(theta, se, method) with the result label. Equal to, and unpacks like, the plain tuple of the same three values."""

    def __new__(cls, score):
        return super().__new__(cls, tuple(score))

    @property
    def result_label(self) -> str:
        return RESULT_LABEL

    def __str__(self) -> str:
        return " ".join(str(v) for v in tuple.__iter__(self)) + "\n" + RESULT_LABEL


_estimate_theta_with_caller_severities_unlabeled = estimate_theta_with_caller_severities


def estimate_theta_with_caller_severities(  # noqa: F811
        ratings: Iterable[tuple[Any, Sequence[float], int]],
        severities: Optional[Mapping[str, float]],
        grid: np.ndarray | None = None) -> LabeledScore:
    """Public scoring entry for release 1, as before, returning a LabeledScore: the same (theta, se, method), carrying
    RESULT_LABEL. Refusals are unchanged."""
    return LabeledScore(_estimate_theta_with_caller_severities_unlabeled(ratings, severities, grid))


# Added for the category range fix: a rating category outside the
# item's valid range is refused before any scoring. Append-only: the definitions below replace the earlier definition of
# the public entry; the text above is unchanged, and the scoring math, the calibration values and the three returned
# values are unchanged. Valid ratings give the same result as before.
# The valid categories for a rating are the whole numbers 0 to len(item steps). The engine's partial credit model has
# one more category than it has step thresholds (pinned_engine/engine.py, _pcm_category_probs: K = len(steps) + 1). Each
# published judge row has 8 steps (data/step_values_oct25.json, "categories": 9), so the valid categories are 0 to 8.

class RatingCategoryOutOfRange(IntakeRowInvalid):
    """Scoring refused: a rating's category is not a whole number from 0 to the number of that item's steps."""

    code = "RATING_CATEGORY_OUT_OF_RANGE"


def _whole_category(cat: Any) -> Optional[int]:
    """The category as a plain int when it is a whole number (int, numpy integer, or an integral finite float);
    None for anything else (bool, string, None, NaN, infinity, a fraction)."""
    if isinstance(cat, bool):
        return None
    if isinstance(cat, (int, np.integer)):
        return int(cat)
    if isinstance(cat, (float, np.floating)) and math.isfinite(cat) and float(cat) == math.floor(float(cat)):
        return int(cat)
    return None


def require_valid_rating_categories(rows: Sequence[tuple[Any, Sequence[float], Any]]) -> None:
    """Refuse (RatingCategoryOutOfRange, a ValueError) unless every rating's category is a whole number from 0 to
    len(its item steps). The message is one line and names the rating, its judge and the valid range."""
    for position, (judge, steps, cat) in enumerate(rows, start=1):
        try:
            top = len(steps)
        except TypeError:
            continue   # not a step list: left to the unchanged scoring path
        whole = _whole_category(cat)
        if whole is None or whole < 0 or whole > top:
            shown = repr(cat)
            if len(shown) > 40:
                shown = shown[:37] + "..."
            raise RatingCategoryOutOfRange(
                "Cannot score: rating %d (judge %r) has category %s; each category must be a whole number from 0 to %d."
                % (position, judge, shown, top))


_estimate_theta_with_caller_severities_labeled = estimate_theta_with_caller_severities


def estimate_theta_with_caller_severities(  # noqa: F811
        ratings: Iterable[tuple[Any, Sequence[float], int]],
        severities: Optional[Mapping[str, float]],
        grid: Optional[np.ndarray] = None) -> LabeledScore:
    """Public scoring entry for release 1, as above, with one added refusal: a rating category outside 0 to
    len(item steps), or not a whole number, is refused (RatingCategoryOutOfRange) before any scoring. The earlier
    refusals (no ratings, no severities, a judge without one) come first and are unchanged."""
    rows = list(ratings)
    require_caller_severities((r[0] for r in rows), severities)
    require_valid_rating_categories(rows)
    return _estimate_theta_with_caller_severities_labeled(rows, severities, grid)
