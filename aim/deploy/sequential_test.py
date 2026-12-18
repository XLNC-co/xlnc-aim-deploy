"""AIM Deploy: Fast / Full one-sided stop against the buyer's standard. $0, pure, no network.

Rules:
  - One-sided test: the sample is above or below the standard, with 80% or 95% confidence.
  - Fast is 80% one-sided and Full is 95% one-sided.
  - Fast and Full use the same robust MCpk pool with failover and differ only in the test.

The stop certificate (CERT.md of 2026-12-04, sha256
3c9a9fa7973f5c336be73202db43b646367fcb5dfc069d9a5eb3f9564143d866; SHA256SUMS 01febcfb...) conditions coded here:
  C2  boundary_z is CONFIG (the cert values live in the stop config files, data/stop_config/ in this release, never in this module); one z for both stops;
      after the stop decision was approved for the stop only, boundary_source is "CERTIFIED:<CERT.md sha256>";
      certified_levels lists the standards the constants cover (L10-L12); any other level is labeled UNCERTIFIED_LEVEL.
  C3  a test at every read from min_reads on, and only once min_distinct_judges judges have been read.
  C4  the lower stop is NOT_SHOWN: "not shown to meet the standard at this confidence". There is no "below" verdict.
  C5  max_reads in total for a measurement, a free continue included (it keeps every read and the look count).
  C6  the 0.35-logit SE backstop, if kept, is computed on SE_test (never on the deployed / widened SE).
  C8  a non-finite estimate gives no test on that read.
  C1  the stop uses SE_test (se_test_judge_by_text), matching code/pool_boundaries.py variable v. ρ_e is a sha-pinned
      config value (0.5 placeholder until ρ is measured). The reported interval is theta +/- 2.3 x sqrt(SE_test^2 + u_offset^2). Its coverage was checked in simulation only, and the label states that coverage per judge pair.
      Buyer verdicts stay closed (NO_VERDICT_PENDING) until rho_measured, the remaining paid-run wiring (unlock key port_fix), and
      the review have passed (buyer_verdict_unlock, default closed). The stop decision's scope is "for the stop only".
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from statistics import NormalDist
from typing import Mapping, Optional, Sequence

STATUS = "UNCERTIFIED"
CERT_MD_SHA256 = "3c9a9fa7973f5c336be73202db43b646367fcb5dfc069d9a5eb3f9564143d866"
CERT_SUMS_SHA256 = "01febcfb6194afb803ba5e26867d3e4a2d372a12c4e5c592733392661085e4eb"
RULE_ONE_SIDED = "One-sided test: the sample is above or below the standard, at 80% or 95% confidence"
RULE_FAST_FULL_CONFIDENCE = "Fast is 80% one-sided and Full is 95% one-sided"
MODE_FAST = "fast"
MODE_FULL = "full"
MODE_CONFIDENCE = {MODE_FAST: 0.80, MODE_FULL: 0.95}

ABOVE = "ABOVE_STANDARD"
NOT_SHOWN = "NOT_SHOWN_TO_MEET_STANDARD"                   # CERT C4: never "below"
NOT_SHOWN_WORDING = "not shown to meet the standard at this confidence"
CONTINUE = "CONTINUE"
NOT_DECIDED_YET = "NOT_DECIDED_YET"
OUTCOMES = (ABOVE, NOT_SHOWN, CONTINUE, NOT_DECIDED_YET)

REASON_ONE_SIDED = "ONE_SIDED_BOUNDARY_CROSSED"
REASON_COST_STOP = "COST_STOP_REACHED"
REASON_READ_CAP = "READ_CAP_REACHED"
REASON_NOT_A_LOOK = "NOT_A_LOOK_STEP"
REASON_SE_BACKSTOP = "SE_TEST_BACKSTOP"
SOURCE_NOMINAL = "NOMINAL_UNCERTIFIED"                     # inv_cdf(confidence); not a calibrated boundary
LABEL_NOMINAL = "UNCERTIFIED_NOMINAL_BOUNDARY"
LABEL_UNCERTIFIED = "UNCERTIFIED_BOUNDARY"
LABEL_UNCERTIFIED_LEVEL = "UNCERTIFIED_LEVEL"
#: The boundary label of a result read from fewer than 2 distinct judges when the boundary source is a certificate digest. That
#: digest is for the two-judge boundary table, so such a result never carries CERTIFIED_BOUNDARY (stop certificate condition C2, sections 3 and 5).
LABEL_BOUNDARY_SOURCE_DIGEST_ONE_JUDGE = "BOUNDARY_SOURCE_DIGEST_ONE_JUDGE"
#: The decision status of a result whose label is LABEL_BOUNDARY_SOURCE_DIGEST_ONE_JUDGE. It is neither CERTIFIED nor
#: UNCERTIFIED: the reader reads the run output's stop_status instead (in scope, out of scope, or no scored read).
STATUS_SEE_STOP_STATUS = "SEE_STOP_STATUS"
CERTIFIED_PREFIX = "CERTIFIED:"                            # "CERTIFIED:<certificate sha256>"
BACKSTOP_OFF = "OFF"
BACKSTOP_SE_TEST = "SE_TEST"
BACKSTOP_ALLOWED = (BACKSTOP_OFF, BACKSTOP_SE_TEST)
#: The reference code/pool_boundaries.py line 45 (variable v): max(I_j, 1e-6)
INFO_FLOOR = 1e-6
POOL_BOUNDARIES_SHA256 = "3a099c789a6bf62ba781e5e6b4fc651e924fcfa36c0aa9467e21f92e15cd72e8"
#: Which reference file the info floor and SE_test follow (a label, not a path this module opens; the file is not shipped).
POOL_BOUNDARIES_SOURCE = "code/pool_boundaries.py of the stop certificate of 2026-12-04 (its sha256 is the constant POOL_BOUNDARIES_SHA256)"
RULE_STOP_AND_RHO_STUDY = "The stop decision and the ρ study are approved"
RHO_SCHEMA = "aim.deploy.rho_e.v1"
REQUIRED_KEYS = ("mode", "confidence", "boundary_z", "boundary_source", "look_every_n_steps", "look_schedule_source",
                 "min_reads", "min_distinct_judges", "max_reads", "certified_levels")
OPTIONAL_KEYS = ("se_backstop", "judge_by_text_se_enabled", "se_backstop_logit", "rho_e", "rho_e_source",
                 "rho_e_sha256", "rho_e_measured", "info_floor", "buyer_verdict_unlock")


class SequentialTestError(ValueError):
    pass


class OpenParameterUnset(SequentialTestError):
    """A parameter that must be given explicitly was not: refused."""


def nominal_one_sided_z(confidence: float) -> float:
    if not (0.5 < confidence < 1):
        raise SequentialTestError(f"confidence must be in (0.5, 1), got {confidence!r}")
    return NormalDist().inv_cdf(confidence)


def _posint(name, v, lo=1):
    if v is None:
        raise OpenParameterUnset(f"{name} must be given explicitly")
    if isinstance(v, bool) or not isinstance(v, int) or v < lo:
        raise SequentialTestError(f"{name} must be an int >= {lo}, got {v!r}")


@dataclass(frozen=True)
class OneSidedStopConfig:
    mode: str
    confidence: float
    boundary_z: float
    boundary_source: str
    look_every_n_steps: int
    look_schedule_source: str
    min_reads: int
    min_distinct_judges: int
    max_reads: int
    certified_levels: tuple
    se_backstop: str = BACKSTOP_OFF                        # CERT C6: OFF or SE_TEST (never DEPLOYED_SE)
    judge_by_text_se_enabled: bool = False                 # CERT C1: on after approval for the stop
    se_backstop_logit: Optional[float] = None              # required when se_backstop is SE_TEST
    rho_e: Optional[float] = None                          # required when C1 is on; sha-pinned in the stop config
    rho_e_source: str = ""
    rho_e_sha256: str = ""
    rho_e_measured: bool = False
    info_floor: float = INFO_FLOOR
    buyer_verdict_unlock: Optional[dict] = None            # default closed; see verdict_unlocked

    def __post_init__(self):
        if self.mode not in MODE_CONFIDENCE:
            raise SequentialTestError(f"mode {self.mode!r} not in {tuple(MODE_CONFIDENCE)}")
        if self.confidence != MODE_CONFIDENCE[self.mode]:
            raise SequentialTestError(f"{self.mode} confidence is {MODE_CONFIDENCE[self.mode]} (fixed for each mode), "
                                      f"got {self.confidence!r}")
        v = self.boundary_z
        if v is None:
            raise OpenParameterUnset("boundary_z must be given explicitly (config)")
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v <= 0:
            raise SequentialTestError(f"boundary_z must be a finite number > 0, got {v!r}")
        if not self.boundary_source:
            raise OpenParameterUnset("boundary_source is required (NOMINAL_UNCERTIFIED, UNCERTIFIED:<ref> or CERTIFIED:<sha>)")
        if self.boundary_source.startswith(CERTIFIED_PREFIX) and len(self.boundary_source) <= len(CERTIFIED_PREFIX):
            raise SequentialTestError("CERTIFIED: needs the certificate sha256")
        _posint("look_every_n_steps", self.look_every_n_steps)
        if not self.look_schedule_source:
            raise OpenParameterUnset("look_schedule_source is required (who set the look schedule)")
        _posint("min_reads", self.min_reads)
        _posint("min_distinct_judges", self.min_distinct_judges)
        _posint("max_reads", self.max_reads)
        if self.max_reads < self.min_reads:
            raise SequentialTestError("max_reads must be >= min_reads")
        if self.certified_levels is None:
            raise OpenParameterUnset("certified_levels must be given explicitly (may be empty)")
        object.__setattr__(self, "certified_levels", tuple(int(k) for k in self.certified_levels))
        if self.se_backstop not in BACKSTOP_ALLOWED:
            raise SequentialTestError(f"se_backstop must be one of {BACKSTOP_ALLOWED} (CERT C6: never on the deployed "
                                      f"SE), got {self.se_backstop!r}")
        if not isinstance(self.judge_by_text_se_enabled, bool):
            raise SequentialTestError("judge_by_text_se_enabled must be a bool")
        if self.se_backstop == BACKSTOP_SE_TEST:
            b = self.se_backstop_logit
            if b is None:
                raise OpenParameterUnset("se_backstop_logit must be given when se_backstop is SE_TEST")
            if isinstance(b, bool) or not isinstance(b, (int, float)) or not math.isfinite(b) or b <= 0:
                raise SequentialTestError(f"se_backstop_logit must be a finite number > 0, got {b!r}")
        if not isinstance(self.info_floor, (int, float)) or isinstance(self.info_floor, bool) or not math.isfinite(self.info_floor) or self.info_floor <= 0:
            raise SequentialTestError(f"info_floor must be a finite number > 0, got {self.info_floor!r}")
        if self.judge_by_text_se_enabled:
            _check_rho_e(self.rho_e)
        elif self.rho_e is not None:
            _check_rho_e(self.rho_e)
        unlock = self.buyer_verdict_unlock if self.buyer_verdict_unlock is not None else {}
        if not isinstance(unlock, dict):
            raise SequentialTestError("buyer_verdict_unlock must be a mapping or omitted")
        object.__setattr__(self, "buyer_verdict_unlock", {
            "rho_measured": bool(unlock.get("rho_measured", False)),
            "port_fix": bool(unlock.get("port_fix", False)),
            "review_passed": bool(unlock.get("review_passed", False)),
        })

    @property
    def certified(self) -> bool:
        return self.boundary_source.startswith(CERTIFIED_PREFIX)

    @property
    def label(self) -> str:
        if self.certified:
            return "CERTIFIED_BOUNDARY"
        return LABEL_NOMINAL if self.boundary_source == SOURCE_NOMINAL else LABEL_UNCERTIFIED

    def label_at(self, level: Optional[int], distinct_judges: Optional[int] = None) -> str:
        if level is not None and int(level) not in self.certified_levels:
            return LABEL_UNCERTIFIED_LEVEL
        if distinct_judges is not None and int(distinct_judges) < 2 and self.certified:
            return LABEL_BOUNDARY_SOURCE_DIGEST_ONE_JUDGE
        return self.label

    @property
    def verdict_unlocked(self) -> bool:
        """Buyer verdicts open only when ρ_measured is present, the port fix (unlock key port_fix) is accepted, and the review has passed.
        Defaults closed (the stop decision covers the stop only)."""
        u = self.buyer_verdict_unlock or {}
        return bool(u.get("rho_measured") and u.get("port_fix") and u.get("review_passed"))

    @classmethod
    def from_mapping(cls, m: Mapping) -> "OneSidedStopConfig":
        missing = [k for k in REQUIRED_KEYS if k not in m or m[k] is None]
        if missing:
            raise OpenParameterUnset(f"open parameters not set: {missing}")
        extra = sorted(set(m) - set(REQUIRED_KEYS) - set(OPTIONAL_KEYS))
        if extra:
            raise SequentialTestError(f"unknown keys: {extra}")
        return cls(**{k: m[k] for k in REQUIRED_KEYS + OPTIONAL_KEYS if k in m})

    @classmethod
    def nominal_uncertified(cls, mode: str, *, look_every_n_steps: int, look_schedule_source: str, min_reads: int,
                            min_distinct_judges: int, max_reads: int) -> "OneSidedStopConfig":
        """The uncalibrated nominal boundary (CERT: NOT CERTIFIED). For simulation and tests; labeled."""
        c = MODE_CONFIDENCE[mode]
        return cls(mode, c, nominal_one_sided_z(c), SOURCE_NOMINAL, look_every_n_steps, look_schedule_source,
                   min_reads, min_distinct_judges, max_reads, ())


def _check_rho_e(rho) -> float:
    """Refuse closed: unknown, NaN, or outside [0, 1]. 0 and 1 are allowed."""
    if rho is None:
        raise SequentialTestError("rho_e is unknown: refused closed")
    if isinstance(rho, bool) or not isinstance(rho, (int, float)) or not math.isfinite(rho) or not (0.0 <= float(rho) <= 1.0):
        raise SequentialTestError(f"rho_e must be a finite number in [0, 1], got {rho!r}")
    return float(rho)


def load_rho_e(path: str | Path, *, expected_sha256: str) -> dict:
    """A sha-pinned ``aim.deploy.rho_e.v1`` file. Mismatch or a bad ρ is refused closed."""
    import hashlib
    p = Path(path)
    data = p.read_bytes()
    got = hashlib.sha256(data).hexdigest()
    if not expected_sha256 or got != expected_sha256:
        raise SequentialTestError(f"RHO_SHA_MISMATCH: {p} is {got}, not the pinned {expected_sha256}")
    doc = json.loads(data.decode("utf-8"))
    if doc.get("schema") != RHO_SCHEMA:
        raise SequentialTestError(f"{p}: schema must be {RHO_SCHEMA}")
    rho = _check_rho_e(doc.get("rho_e"))
    floor = doc.get("info_floor", INFO_FLOOR)
    if not isinstance(floor, (int, float)) or isinstance(floor, bool) or not math.isfinite(floor) or floor <= 0:
        raise SequentialTestError(f"{p}: info_floor must be a finite number > 0")
    return {"rho_e": rho, "rho_e_source": str(doc.get("source") or p.name), "rho_e_sha256": got,
            "rho_e_measured": bool(doc.get("measured", False)), "info_floor": float(floor)}


def load_stop_config(path: str | Path, mode: str) -> OneSidedStopConfig:
    """The ``mode`` entry of an ``aim.deploy.stop_config.v1`` file. When the document pins ``rho_e_file`` /
    ``rho_e_sha256``, that file is loaded and the ρ, source, sha and info_floor are merged into the mode."""
    path = Path(path)
    doc = json.loads(path.read_text(encoding="utf-8"))
    if doc.get("schema") != "aim.deploy.stop_config.v1":
        raise SequentialTestError(f"{path}: schema must be aim.deploy.stop_config.v1")
    if mode not in (doc.get("modes") or {}):
        raise OpenParameterUnset(f"{path}: no {mode!r} entry")
    entry = dict(doc["modes"][mode], mode=mode)
    rho_file, rho_sha = doc.get("rho_e_file"), doc.get("rho_e_sha256")
    if rho_file or rho_sha:
        if not rho_file or not rho_sha:
            raise OpenParameterUnset("rho_e_file and rho_e_sha256 must be given together")
        loaded = load_rho_e(path.parent / rho_file, expected_sha256=str(rho_sha))
        for k, v in loaded.items():
            entry.setdefault(k, v)
        entry["rho_e_sha256"] = loaded["rho_e_sha256"]
        entry["rho_e"] = loaded["rho_e"]
        entry["rho_e_measured"] = loaded["rho_e_measured"]
        entry["info_floor"] = loaded["info_floor"]
        if "rho_e_source" not in entry:
            entry["rho_e_source"] = loaded["rho_e_source"]
    return OneSidedStopConfig.from_mapping(entry)


@dataclass(frozen=True)
class StopDecision:
    outcome: str
    reason: Optional[str]
    z_stat: Optional[float]
    boundary_z: float
    mode: str
    reads: int
    label: str
    wording: Optional[str] = None

    @property
    def stopped(self) -> bool:
        return self.outcome != CONTINUE

    def to_dict(self) -> dict:
        if self.label == LABEL_BOUNDARY_SOURCE_DIGEST_ONE_JUDGE:
            return dict(self.__dict__, status=STATUS_SEE_STOP_STATUS)
        return dict(self.__dict__, status="CERTIFIED" if self.label == "CERTIFIED_BOUNDARY" else STATUS)


def decide(theta: Optional[float], se: Optional[float], standard_logit: float, reads: int, distinct_judges: int,
           cfg: OneSidedStopConfig, *, level: Optional[int] = None, finite_estimate: bool = True,
           cost_stop_reached: bool = False, se_test: Optional[float] = None,
           se_widened: Optional[float] = None, by_judge: Optional[Mapping[str, Mapping[str, float]]] = None
           ) -> StopDecision:
    """One read's stop decision for one measurement. Order: cost stop -> one-sided test at a look (reads >= min_reads,
    distinct judges >= min_distinct_judges, reads a multiple of look_every_n_steps, finite estimate): ABOVE when
    z >= b, NOT_SHOWN when z <= -b (same b) -> C6 SE_test backstop (if configured) as NOT_DECIDED_YET -> read cap ->
    CONTINUE.

    The stop uses SE_test (CERT C1, approved for the stop only). Pass ``se_test``, or ``by_judge`` to compute it
    from the pinned ρ, or ``se`` as the already-computed stop SE. ``se_widened`` is accepted so callers can carry the
    reported-interval SE; it is never used for z or the C6 backstop.
    """
    if not isinstance(cfg, OneSidedStopConfig):
        raise SequentialTestError("cfg must be a OneSidedStopConfig")
    if isinstance(standard_logit, bool) or not isinstance(standard_logit, (int, float)) or not math.isfinite(standard_logit):
        raise SequentialTestError(f"standard_logit must be finite, got {standard_logit!r}")
    _posint("reads", reads, 0)
    _posint("distinct_judges", distinct_judges, 0)
    if distinct_judges > reads:
        raise SequentialTestError("distinct_judges cannot exceed reads")
    if reads > cfg.max_reads:
        raise SequentialTestError(f"reads {reads} is past max_reads {cfg.max_reads}: the loop should have stopped")
    b = float(cfg.boundary_z)
    label = cfg.label_at(level, distinct_judges)
    if cost_stop_reached:
        return StopDecision(NOT_DECIDED_YET, REASON_COST_STOP, None, b, cfg.mode, reads, label)
    if by_judge is not None:
        if cfg.rho_e is None:
            raise SequentialTestError("rho_e is unknown: refused closed")
        se_test = se_test_judge_by_text(by_judge, rho_e=cfg.rho_e, info_floor=cfg.info_floor)
    # the stop SE is SE_test; se_widened never enters z or the backstop
    stop_se = se_test if se_test is not None else se
    z = None
    if theta is not None and stop_se is not None and finite_estimate:
        if isinstance(theta, bool) or not isinstance(theta, (int, float)) or not math.isfinite(theta):
            raise SequentialTestError(f"theta must be finite, got {theta!r}")
        if isinstance(stop_se, bool) or not isinstance(stop_se, (int, float)) or not math.isfinite(stop_se) or stop_se <= 0:
            raise SequentialTestError(f"SE_test must be finite and > 0, got {stop_se!r}")
        z = (float(theta) - float(standard_logit)) / float(stop_se)
        look = (reads >= cfg.min_reads and distinct_judges >= cfg.min_distinct_judges
                and reads % cfg.look_every_n_steps == 0)
        if look:
            if z >= b:
                return StopDecision(ABOVE, REASON_ONE_SIDED, z, b, cfg.mode, reads, label)
            if z <= -b:
                return StopDecision(NOT_SHOWN, REASON_ONE_SIDED, z, b, cfg.mode, reads, label, NOT_SHOWN_WORDING)
            if cfg.se_backstop == BACKSTOP_SE_TEST and stop_se <= float(cfg.se_backstop_logit):
                return StopDecision(NOT_DECIDED_YET, REASON_SE_BACKSTOP, z, b, cfg.mode, reads, label)
    if reads >= cfg.max_reads:
        return StopDecision(NOT_DECIDED_YET, REASON_READ_CAP, z, b, cfg.mode, reads, label)
    return StopDecision(CONTINUE, None, z, b, cfg.mode, reads, label)


def se_test_judge_by_text(by_judge: Mapping[str, Mapping[str, float]], *, rho_e: float, info_floor: float) -> float:
    """CERT C1 (wired after approval, for the stop only): the stop's test SE with the persistent judge-by-text term.

    SE_test^2 = (1 - rho_e) * sum_j n_j I_j / TIF^2 + sum_j W_j^2 * (rho_e / I_j + lambda_se_j^2),
    W_j = n_j I_j / TIF, TIF = sum_j n_j I_j, I_j at theta-hat. This is exactly variable ``v`` in
    the reference code/pool_boundaries.py (sha POOL_BOUNDARIES_SHA256):

        v=(n_j[None,:]*Ij*(1-RE)).sum(1)/S**2+((w_/S[:,None])**2*(RE/np.maximum(Ij,1e-6)+s**2)).sum(1)

    ``by_judge``: {judge: {n, info, lambda_se}}. ``info_floor`` is the guard on I_j in rho_e / I_j
    (the reference code uses max(I_j, 1e-6)). ρ_e in [0, 1]; unknown, NaN or out of range is refused closed.
    """
    rho_e = _check_rho_e(rho_e)
    if not by_judge:
        raise SequentialTestError("no reads")
    rows = []
    for j, r in by_judge.items():
        n, info, lse = r["n"], r["info"], r["lambda_se"]
        if isinstance(n, bool) or not isinstance(n, int) or n < 0:
            raise SequentialTestError(f"{j}: n must be an int >= 0")
        for name, v in (("info", info), ("lambda_se", lse)):
            if not math.isfinite(v) or v < 0:
                raise SequentialTestError(f"{j}: {name} must be finite and >= 0")
        rows.append((n, float(info), float(lse)))
    tif = sum(n * i for n, i, _ in rows)
    if tif <= 0:
        raise SequentialTestError("total information is zero")
    within = (1 - rho_e) * sum(n * i for n, i, _ in rows) / tif ** 2
    between = sum(((n * i) / tif) ** 2 * (rho_e / max(i, info_floor) + lse ** 2) for n, i, lse in rows)
    return math.sqrt(within + between)


# Not-scoreable reads stay out of the test. A read is scoreable only when it
# carries an integer category; NS (and NA, INPUT_MISMATCH, a read dropped by the served-model guard) carries none.
# NS reads are still billed, so the read cap counts billed reads.
@dataclass(frozen=True)
class Read:
    judge_id: str
    category: Optional[int]
    code: Optional[str] = None          # e.g. "NS"; None for a scored read

    @property
    def scoreable(self) -> bool:
        return isinstance(self.category, int) and not isinstance(self.category, bool)


def scoreable_reads(reads: Sequence[Read]) -> list:
    """The reads theta-hat is fitted on: scoreable ones only (never NS)."""
    return [r for r in reads if r.scoreable]


def scoreable_counts(reads: Sequence[Read]) -> tuple:
    """(scoreable reads, distinct judges among them): the counts min_reads and min_distinct_judges apply to."""
    s = scoreable_reads(reads)
    return len(s), len({r.judge_id for r in s})


def decide_on_reads(theta: Optional[float], se: Optional[float], standard_logit: float, reads: Sequence[Read],
                    cfg: OneSidedStopConfig, *, level: Optional[int] = None, finite_estimate: bool = True,
                    cost_stop_reached: bool = False, se_test: Optional[float] = None,
                    se_widened: Optional[float] = None, by_judge: Optional[Mapping[str, Mapping[str, float]]] = None
                    ) -> StopDecision:
    """``decide`` with min_reads, distinct judges and the look step counted on scoreable reads only; theta and the
    stop SE must come from ``scoreable_reads(reads)``. The read cap (max_reads) counts every billed read, NS included.
    ``se`` / ``se_test`` / ``by_judge`` follow ``decide`` (the stop uses SE_test)."""
    n, d = scoreable_counts(reads)
    billed = len(reads)
    if billed > cfg.max_reads:
        raise SequentialTestError(f"billed reads {billed} is past max_reads {cfg.max_reads}: the loop should have stopped")
    if n == 0:
        theta = se = se_test = None
        by_judge = None
    out = decide(theta, se, standard_logit, n, d, cfg, level=level, finite_estimate=finite_estimate,
                 cost_stop_reached=cost_stop_reached, se_test=se_test, se_widened=se_widened, by_judge=by_judge)
    if out.outcome == CONTINUE and billed >= cfg.max_reads:
        return StopDecision(NOT_DECIDED_YET, REASON_READ_CAP, out.z_stat, out.boundary_z, cfg.mode, n, out.label)
    return out


#: Buyer-facing gate: no verdict until rho_measured, the remaining paid-run wiring (unlock key port_fix), and the review have passed.
#: The stop decision is approved for the stop only; it does not open buyer verdicts.
NO_VERDICT_PENDING = "NO_VERDICT_PENDING"


def buyer_verdict(decision: StopDecision, cfg: OneSidedStopConfig) -> dict:
    """What a buyer may be shown. While ``buyer_verdict_unlock`` is closed (the default), always
    ``{"verdict": None, "status": NO_VERDICT_PENDING}``. The unlock requires ρ_measured, the port fix (unlock key port_fix),
    and the review passed. A certified boundary and a wired C1 stop are not enough (the stop decision is for the stop only).
    The internal outcome is kept for the record, never for the buyer, until the gate opens."""
    if not cfg.verdict_unlocked:
        return {"verdict": None, "status": NO_VERDICT_PENDING, "internal_outcome": decision.outcome,
                "internal_label": decision.label}
    # gate open: the buyer may see the stop outcome (still no separate "below" verdict; C4 wording stands)
    if decision.outcome == ABOVE:
        return {"verdict": ABOVE, "status": "VERDICT", "internal_outcome": decision.outcome,
                "internal_label": decision.label}
    if decision.outcome == NOT_SHOWN:
        return {"verdict": NOT_SHOWN, "status": "VERDICT", "wording": NOT_SHOWN_WORDING,
                "internal_outcome": decision.outcome, "internal_label": decision.label}
    return {"verdict": None, "status": NO_VERDICT_PENDING, "internal_outcome": decision.outcome,
            "internal_label": decision.label}


__all__ = ["STATUS", "CERT_MD_SHA256", "CERT_SUMS_SHA256", "RULE_ONE_SIDED", "RULE_FAST_FULL_CONFIDENCE",
           "RULE_STOP_AND_RHO_STUDY", "MODE_FAST", "MODE_FULL",
           "MODE_CONFIDENCE", "ABOVE", "NOT_SHOWN", "NOT_SHOWN_WORDING", "CONTINUE", "NOT_DECIDED_YET", "OUTCOMES",
           "REASON_ONE_SIDED", "REASON_COST_STOP", "REASON_READ_CAP", "REASON_SE_BACKSTOP", "SOURCE_NOMINAL",
           "LABEL_NOMINAL",
           "LABEL_UNCERTIFIED", "LABEL_UNCERTIFIED_LEVEL", "LABEL_BOUNDARY_SOURCE_DIGEST_ONE_JUDGE", "STATUS_SEE_STOP_STATUS", "CERTIFIED_PREFIX", "BACKSTOP_OFF", "BACKSTOP_SE_TEST",
           "BACKSTOP_ALLOWED", "INFO_FLOOR", "POOL_BOUNDARIES_SHA256", "POOL_BOUNDARIES_SOURCE", "RHO_SCHEMA",
           "REQUIRED_KEYS",
           "SequentialTestError", "OpenParameterUnset", "nominal_one_sided_z", "_check_rho_e", "load_rho_e",
           "OneSidedStopConfig",
           "load_stop_config", "StopDecision", "decide", "se_test_judge_by_text", "Read", "scoreable_reads",
           "scoreable_counts", "decide_on_reads", "NO_VERDICT_PENDING", "buyer_verdict"]
