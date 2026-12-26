# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC. Patent pending.
"""Opt-in or automatic precision-gated escalation for Passive MHC v3.0.

This additive module reads sealed local calibration data only. Scoring is done
by callbacks supplied by the caller. It makes no network call, sends no
telemetry, and writes nothing. MCpk values are ranking indices, never a
credential.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
import re
from dataclasses import asdict, dataclass, fields, replace
from functools import lru_cache
from pathlib import Path
from statistics import NormalDist
from types import MappingProxyType
from typing import Any, Callable, Iterable, Mapping, Optional, Sequence

from aim.deploy import dual_mcpk, pack_index, pool_picker, seat_data
from aim.deploy import mhc_boundary_se_r5 as r5
from aim.deploy import mhc_passive_narrowband_v3 as passive

LICENSE = "Apache-2.0"
PATENT_NOTICE = "Patent pending"
SCALE_ID = "MHC"
BASELINE_JUDGES = 4
CERTAINTIES = (0.80, 0.95, 0.99)
Z_VALUES = MappingProxyType({
    0.80: NormalDist().inv_cdf(0.90),
    0.95: NormalDist().inv_cdf(0.975),
    0.99: 2.5758293,
})
SCOPES = ("single_text", "single_document_multi_section", "multi_sample_performer")

# The sealed Passive v3.0 table was computed with these reference judges, items,
# and judge-calibration correlations. The current r5 manifest carries different
# correlations at some levels; using those would not reproduce the sealed table.
REFERENCE_JUDGES = (
    "mistral-small-3-2-24b-instruct",
    "qwen-4-35b-a3b",
    "nvidia-nemotron-3-5-super-vl-120b-a12b",
    "google-gemma-4-31b-it",
)
REFERENCE_ITEMS = (
    "MHC-V3B-0708-F4C", "MHC-P1B-0809-F2", "MHC-V3B-0809-F1C", "MHC-P1B-0910-F3B",
    "MHC-P1B-0910-F5A", "MHC-V3B-0910-F2A", "MHC-P1B-1011-F4A", "MHC-P1B-1011-F5B",
    "MHC-P1B-1011-F6B", "MHC-V3B-1011-F5B", "MHC-P1B-1112-F2B", "MHC-V3B-1112-F4B",
    "MHC-V3B-1213-F4C", "MHC-L08-D3", "MHC-L10-D2", "MHC-L12-D1",
)
SEALED_RHO_CAL = MappingProxyType({8: 0.211, 9: 0.422, 10: 0.619, 11: 0.707, 12: 0.435})

DISCLOSURES = MappingProxyType({
    "single_text": (
        "Single-text measurement: precision of one MHC measurement of one text. "
        "It is not a multi-sample estimate of performer capability."
    ),
    "single_document_multi_section": (
        "Single-document measurement: precision aggregated across distinct sections "
        "of one document. Sections are not independent samples of a performer, and "
        "this result is not a multi-sample estimate of performer capability."
    ),
    "multi_sample_performer": (
        "Multi-sample performer measurement: aggregated across separate performer "
        "samples, including variation between those samples. It is distinct from "
        "the precision of a single text or of sections within one document."
    ),
})


class PrecisionEscalationError(ValueError):
    """Invalid escalation input or configuration."""


class JudgeReadError(RuntimeError):
    """A judge read failed. The executor tries the next failover judge."""


def _num(value: Any, name: str, *, minimum: Optional[float] = None, positive: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise PrecisionEscalationError("%s must be a finite number." % name)
    v = float(value)
    if positive and v <= 0:
        raise PrecisionEscalationError("%s must be positive." % name)
    if minimum is not None and v < minimum:
        raise PrecisionEscalationError("%s must be at least %s." % (name, minimum))
    return v


def _finite(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)


def _int(value: Any, name: str, *, minimum: int = 0, choices: Optional[Sequence[int]] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise PrecisionEscalationError("%s must be an integer of at least %d." % (name, minimum))
    if choices is not None and value not in choices:
        raise PrecisionEscalationError("%s must be one of %s." % (name, ", ".join(map(str, choices))))
    return value


def _z(certainty: float) -> float:
    c = _num(certainty, "certainty")
    if c not in Z_VALUES:
        raise PrecisionEscalationError("certainty must be 0.80, 0.95, or 0.99.")
    return Z_VALUES[c]


def _root() -> Path:
    return Path(__file__).resolve().parents[2]


@lru_cache(maxsize=1)
def _default_context() -> dict:
    root = _root()
    loaded = passive.load_passive_narrowband_v3()
    raw = Path(loaded["path"]).read_bytes()
    if hashlib.sha256(raw).hexdigest() != loaded["sha256"]:
        raise PrecisionEscalationError("Passive MHC v3.0 pack changed while it was being read.")
    doc = json.loads(raw.decode("utf-8"))
    bounds = r5.boundaries()
    seats = seat_data.load_seat_data(pack_id=passive.CALIBRATION_PACK_ID)
    _, _, manifest, _ = pack_index.load_chain(root, passive.CALIBRATION_PACK_ID)
    pack = json.loads(pack_index.read_pack_file(root, manifest, "pack").decode("utf-8"))
    routes = json.loads(pack_index.read_pack_file(root, manifest, "routes").decode("utf-8"))["routes"]
    by_item = {i["item_id"]: i for i in doc["items"]}
    mean_item_se = math.fsum(float(by_item[i]["se_delta_i"]) for i in REFERENCE_ITEMS) / len(REFERENCE_ITEMS)
    table = json.loads(pack_index.read_pack_file(root, manifest, "table").decode("utf-8"))
    release_no = manifest["files"]["table"]["release_no"]
    release = next(r for r in table["calibrations"]["releases"] if r["release_no"] == release_no)
    reference_se = {
        (r["identity"], int(r["order"])): float(r["severity_se_logit"])
        for r in release["rows"]
        if r["identity"] in REFERENCE_JUDGES and r.get("severity_se_logit") is not None
    }
    levels = {}
    for row in doc["single_output_se1_99pct_summary"]:
        key = row["upper_cut"]
        if key in levels:
            continue
        level = int(row["stage"][1:])
        # Historical reference values reproduce the sealed table. A reference
        # judge that is no longer seatable is still excluded from new panels.
        ses = [reference_se[(j, level)] for j in REFERENCE_JUDGES]
        levels[key] = {
            "level": level,
            "information": float(row["I_item_at_cut"]),
            "judge_se": math.fsum(ses) / len(ses),
            "rho_cal": SEALED_RHO_CAL[level],
        }
    return {
        "doc": doc,
        "bounds": bounds,
        "seats": seats,
        "pack": pack,
        "routes": routes,
        "levels": levels,
        "mean_item_se": mean_item_se,
        "rho_within": max(0.0, float(doc["q3_summary"]["v3_admitted_plus_anchors_within"]["mean_q3"])),
        "rho_cross": max(0.0, float(doc["q3_summary"]["v3_admitted_plus_anchors_cross"]["mean_q3"])),
    }


def _context() -> dict:
    return _default_context()


def _cut(boundary: str) -> float:
    row = _context()["bounds"][boundary]
    return float(row.get("exploratory_r5_boundary_logit", row["oct25_canonical_bayesian_boundary_logit"]))


def _boundary(boundary: str) -> str:
    if not isinstance(boundary, str) or boundary not in r5.BOUNDARY_KEYS:
        raise PrecisionEscalationError("Unknown MHC boundary: %r." % (boundary,))
    return boundary


def _level(boundary: str) -> int:
    return max(8, int(_boundary(boundary).split("|")[0]))


def _se_cut(boundary: str, supplied: Optional[float]) -> float:
    floor = float(_context()["bounds"][boundary]["se_cut_r5_logit"])
    if supplied is None:
        return floor
    return max(floor, _num(supplied, "se_cut_logit", minimum=0.0))


def _interval(theta: float, se_theta: float, cut: float, se_cut: float, certainty: float) -> dict:
    z = _z(certainty)
    combined = r5.r5_matched_panel_combined_se(se_theta, se_cut, 0.0)
    hw = r5.ci99_half_width(combined, z=z)
    return {
        "theta_logit": theta,
        "se_theta_logit": se_theta,
        "cut_logit": cut,
        "se_cut_logit": se_cut,
        "se_comb": combined,
        "certainty": float(certainty),
        "hw": hw,
        "hw99": r5.Z_99 * combined if certainty != 0.99 else hw,
        "ci_low": theta - hw,
        "ci_high": theta + hw,
        "straddles_cut": theta - hw <= cut <= theta + hw,
        "scale_id": SCALE_ID,
    }


def passive_precision(
    J: int = 4,
    M: int = 1,
    K: int = 8,
    *,
    boundary: str = "12|13",
    certainty: float = 0.99,
) -> dict:
    """Passive v3.0 variance model. K is the number of reads per text or section.

    Only the engine variance is reduced by additional sections. Judge and item
    calibration variances are shared, and the cut variance is added once.
    """
    J = _int(J, "J", minimum=1)
    M = _int(M, "M", minimum=1)
    K = _int(K, "K", minimum=1)
    boundary = _boundary(boundary)
    ctx = _context()
    if boundary not in ctx["levels"]:
        raise PrecisionEscalationError("Passive MHC v3.0 has no sealed precision model for %s." % boundary)
    p = ctx["levels"][boundary]
    m = K / float(J)
    engine = (
        (1.0 + max(0.0, m - 1.0) * ctx["rho_within"] + (K - m) * ctx["rho_cross"])
        / (K * p["information"])
    ) / float(M)
    judge = (p["judge_se"] ** 2) * (1.0 + (J - 1) * p["rho_cal"]) / J
    item = (ctx["mean_item_se"] ** 2) / K
    se = math.sqrt(engine + judge + item)
    cut = _cut(boundary)
    se_cut = _se_cut(boundary, None)
    out = _interval(cut, se, cut, se_cut, certainty)
    out.pop("theta_logit")
    out.pop("ci_low")
    out.pop("ci_high")
    out.pop("straddles_cut")
    scope = "single_text" if M == 1 else "single_document_multi_section"
    out.update({
        "boundary": boundary,
        "J": J,
        "M": M,
        "K": K,
        "variance_components": {
            "engine": engine,
            "judge_calibration": judge,
            "item_calibration": item,
        },
        "se_cut_floor_hw99": Z_VALUES[0.99] * se_cut,
        "measurement_scope": scope,
        "disclosure": DISCLOSURES[scope],
    })
    return out


LEGACY_JUDGE_LIMITS = (4, 6, 8)


def _max_judges(value: Any) -> int | str:
    if isinstance(value, str) and value.lower() == "all":
        return "all"
    if isinstance(value, bool) or not isinstance(value, int) or value < BASELINE_JUDGES:
        raise PrecisionEscalationError(
            'max_judges must be "all" or an integer of at least 4.'
        )
    return value


def _extended(max_judges: Any) -> bool:
    return isinstance(max_judges, str) or max_judges not in LEGACY_JUDGE_LIMITS


def _step_sizes(limit: int, judge_step: Any = None) -> tuple[int, ...]:
    step = 2 if judge_step is None else judge_step
    out = [BASELINE_JUDGES]
    if isinstance(step, int):
        n = BASELINE_JUDGES + step
        while n < limit:
            out.append(n)
            n += step
    else:
        out.extend(n for n in step if BASELINE_JUDGES < n < limit)
    if limit > BASELINE_JUDGES:
        out.append(limit)
    return tuple(out)


@dataclass(frozen=True)
class EscalationConfig:
    mode: str = "opt_in"
    certainty: float = 0.99
    target_boundaries: Optional[tuple[str, ...]] = None
    max_judges: int | str = 8
    max_sections: int = 3
    max_extra_calls: Optional[int] = None
    max_hw_logit: Optional[float] = None
    K: int = 8
    two_section_min_words: int = 600
    three_section_min_words: int = 900
    min_section_words: int = 200
    prefer_diversity: bool = False
    read_policy: str = "additive"
    judge_step: Optional[int | tuple[int, ...]] = None

    def __post_init__(self):
        if self.mode not in ("off", "opt_in", "auto"):
            raise PrecisionEscalationError("mode must be off, opt_in, or auto.")
        _z(self.certainty)
        if self.target_boundaries is not None:
            if isinstance(self.target_boundaries, str):
                raise PrecisionEscalationError("target_boundaries must be a sequence of boundaries.")
            object.__setattr__(self, "target_boundaries", tuple(_boundary(b) for b in self.target_boundaries))
        object.__setattr__(self, "max_judges", _max_judges(self.max_judges))
        if self.judge_step is not None:
            if isinstance(self.judge_step, int) and not isinstance(self.judge_step, bool):
                _int(self.judge_step, "judge_step", minimum=1)
            elif isinstance(self.judge_step, (tuple, list)) and len(self.judge_step) > 0:
                steps = tuple(_int(n, "judge_step", minimum=BASELINE_JUDGES + 1) for n in self.judge_step)
                if any(b <= a for a, b in zip(steps, steps[1:])):
                    raise PrecisionEscalationError("judge_step panel sizes must be strictly increasing.")
                object.__setattr__(self, "judge_step", steps)
            else:
                raise PrecisionEscalationError(
                    "judge_step must be a positive integer or an increasing sequence of panel sizes."
                )
        _int(self.max_sections, "max_sections", choices=(1, 2, 3))
        if self.max_extra_calls is not None:
            _int(self.max_extra_calls, "max_extra_calls", minimum=0)
        if self.max_hw_logit is not None:
            _num(self.max_hw_logit, "max_hw_logit", positive=True)
        _int(self.K, "K", minimum=4)
        if self.read_policy not in ("additive", "fixed_k"):
            raise PrecisionEscalationError("read_policy must be additive or fixed_k.")
        if self.read_policy == "additive" and self.K % BASELINE_JUDGES:
            raise PrecisionEscalationError("K must be divisible by 4 for additive reads.")
        if self.read_policy == "fixed_k" and not _extended(self.max_judges) and self.K < self.max_judges:
            raise PrecisionEscalationError("K must be at least max_judges for fixed_k reads.")
        a = _int(self.two_section_min_words, "two_section_min_words", minimum=2)
        b = _int(self.three_section_min_words, "three_section_min_words", minimum=3)
        if b < a:
            raise PrecisionEscalationError("three_section_min_words must be at least two_section_min_words.")
        _int(self.min_section_words, "min_section_words", minimum=1)
        if not isinstance(self.prefer_diversity, bool):
            raise PrecisionEscalationError("prefer_diversity must be a boolean.")


PrecisionEscalationConfig = EscalationConfig


def _stepwise(cfg: EscalationConfig) -> bool:
    return _extended(cfg.max_judges) or cfg.judge_step is not None


def judge_panel_schedule(
    boundary: str = "12|13",
    *,
    max_judges: int | str = "all",
    judge_step: Optional[int | tuple[int, ...]] = None,
) -> tuple[int, ...]:
    """Panel sizes from the baseline four through the boundary's calibrated limit."""
    cfg = EscalationConfig(max_judges=max_judges, judge_step=judge_step)
    boundary = _boundary(boundary)
    n = len(calibrated_judges(boundary))
    limit = n if cfg.max_judges == "all" else min(int(cfg.max_judges), n)
    return _step_sizes(limit, cfg.judge_step)


def _config(config: Optional[EscalationConfig | Mapping], overrides: Mapping) -> EscalationConfig:
    if config is None:
        cfg = EscalationConfig()
    elif isinstance(config, EscalationConfig):
        cfg = config
    elif isinstance(config, Mapping):
        try:
            cfg = EscalationConfig(**dict(config))
        except TypeError as exc:
            raise PrecisionEscalationError(str(exc)) from exc
    else:
        raise PrecisionEscalationError("config must be an EscalationConfig or a mapping.")
    names = {f.name for f in fields(EscalationConfig)}
    unknown = set(overrides) - names
    if unknown:
        raise PrecisionEscalationError("Unknown escalation option: %s." % ", ".join(sorted(unknown)))
    return replace(cfg, **dict(overrides)) if overrides else cfg


def precision_gate(
    initial: Optional[Mapping[str, Any]] = None,
    *,
    theta_logit: Optional[float] = None,
    se_theta_logit: Optional[float] = None,
    target_boundary: Optional[str] = None,
    cut_logit: Optional[float] = None,
    se_cut_logit: Optional[float] = None,
    config: Optional[EscalationConfig | Mapping] = None,
    opted_in: bool = False,
    **options: Any,
) -> dict:
    """Evaluate the precision gate for an initial Passive MHC v3.0 result."""
    src = {} if initial is None else initial
    if not isinstance(src, Mapping):
        raise PrecisionEscalationError("initial must be a mapping.")
    if src.get("scale_id", SCALE_ID) != SCALE_ID:
        raise PrecisionEscalationError("The initial result must use the canonical MHC scale.")
    if not isinstance(opted_in, bool):
        raise PrecisionEscalationError("opted_in must be a boolean.")
    cfg = _config(config, options)
    certainty = cfg.certainty
    if "certainty" not in options and config is None and src.get("certainty") is not None:
        certainty = src["certainty"]
    _z(certainty)

    def pick(name, value):
        return value if value is not None else src.get(name)

    theta = _num(pick("theta_logit", theta_logit), "theta_logit")
    se = _num(pick("se_theta_logit", se_theta_logit), "se_theta_logit", minimum=0.0)
    boundary = pick("target_boundary", target_boundary)
    if boundary is None or boundary == "nearest":
        candidates = r5.BOUNDARY_KEYS if cfg.target_boundaries is None else cfg.target_boundaries
        if not candidates:
            candidates = r5.BOUNDARY_KEYS
        boundary = min(candidates, key=lambda b: abs(theta - _cut(b)))
    boundary = _boundary(boundary)
    supplied_cut = pick("cut_logit", cut_logit)
    cut = _cut(boundary) if supplied_cut is None else _num(supplied_cut, "cut_logit")
    se_cut = _se_cut(boundary, pick("se_cut_logit", se_cut_logit))
    out = _interval(theta, se, cut, se_cut, certainty)
    exceeds = cfg.max_hw_logit is not None and out["hw"] > cfg.max_hw_logit
    allowed = cfg.target_boundaries is None or boundary in cfg.target_boundaries
    needed = bool(allowed and (out["straddles_cut"] or exceeds))
    enabled = cfg.mode == "auto" or (cfg.mode == "opt_in" and opted_in)
    triggered = bool(enabled and needed)
    if cfg.mode == "off":
        reason = "off"
    elif not enabled:
        reason = "not_opted_in"
    elif not allowed:
        reason = "boundary_filtered"
    elif out["straddles_cut"]:
        reason = "interval_straddles_cut"
    elif exceeds:
        reason = "half_width_exceeds_target"
    else:
        reason = "sufficient_precision"
    out.update({
        "target_boundary": boundary,
        "mode": cfg.mode,
        "needs_precision": needed,
        "triggered": triggered,
        "reason": reason,
    })
    return out


def calibrated_judges(boundary: str = "12|13") -> list[dict]:
    """Calibrated r5 judges for a boundary, in the sealed pool's MCpk order."""
    ctx = _context()
    level = _level(boundary)
    pack = ctx["pack"]
    seats = ctx["seats"]
    meta = {j["id"]: j for j in pack["judges"]}
    frame = set(pack["pool_seating"]["seat_rules"]["pcm_frame_judges"])
    out = []
    for jid in pack["judge_pool"].get(str(level), []):
        seat = seats.seats.get((jid, level))
        if (
            seat is None
            or jid not in frame
            or seat.seat_scoring != "SCORED"
            or seat.status == "retired"
            or seat.severity_se is None
            or seat.mcpk is None
        ):
            continue
        route = ctx["routes"].get(jid, {})
        family = meta.get(jid, {}).get("family") or seat.family_group
        out.append({
            "judge_id": jid,
            "mcpk_judge": float(seat.mcpk),
            "available": True,
            "calibrated": True,
            "severity": float(seat.severity),
            "steps": tuple(seat.steps),
            "provider": route.get("provider", "hosted"),
            "family": family,
            "model_id": route.get("model_id", jid),
            "pool_rank": len(out) + 1,
        })
    return out


def _candidate_rows(judges: Any, boundary: str) -> tuple[list[dict], list[tuple[str, str]]]:
    conflicts: list[tuple[str, str]] = []
    if judges is None:
        judges = calibrated_judges(boundary)
    if isinstance(judges, Mapping) and "orders" in judges:
        level = _level(boundary)
        entry = judges["orders"].get(str(level))
        if entry is None:
            raise PrecisionEscalationError("The judge pool has no entry for L%d." % level)
        canonical = {j["judge_id"]: j for j in calibrated_judges(boundary)}
        rows = []
        for member in pool_picker.members_at(judges, level):
            jid = member["judge_id"]
            base = dict(canonical.get(jid, {}))
            base.update(dict(member))
            if "mcpk_judge" not in base and "mcpk" in base:
                base["mcpk_judge"] = base["mcpk"]
            if "mcpk_judge" not in base:
                base["calibrated"] = False
            rows.append(base)
        for pair in entry.get("never_together") or []:
            a, b = pair["judges"]
            conflicts.append((str(a), str(b)))
        judges = rows
    if isinstance(judges, (str, bytes, Mapping)):
        raise PrecisionEscalationError("judges must be a sequence of judge candidates or a judge pool.")
    out = []
    for j in judges:
        if isinstance(j, dual_mcpk.JudgeCandidate):
            row = asdict(j)
        elif isinstance(j, Mapping):
            row = dict(j)
        else:
            raise PrecisionEscalationError("Unsupported judge candidate.")
        jid = row.get("judge_id")
        if not isinstance(jid, str) or not jid:
            raise PrecisionEscalationError("Every judge candidate needs a judge_id.")
        if "mcpk_judge" not in row and "mcpk" in row:
            row["mcpk_judge"] = row["mcpk"]
        out.append(row)
    return out, conflicts


def _identity(row: Mapping) -> str:
    return str(row.get("model_id") or row["judge_id"])


def _diversity_key(row: Mapping) -> Optional[str]:
    provider = row.get("provider")
    if provider and provider != "hosted":
        return "provider:" + str(provider)
    family = row.get("family")
    if family and str(family).lower() != "unknown":
        return "family:" + str(family)
    return None


def _routing_item(boundary: str) -> dual_mcpk.RoutingItem:
    ctx = _context()
    for item in ctx["doc"]["items"]:
        if item.get("target_boundary") == boundary:
            return dual_mcpk.RoutingItem(
                item_id=item["item_id"],
                delta_i=float(item["delta_i"]),
                se_delta_i=float(item["se_delta_i"]),
                mcpk_item=item.get("mcpk_item"),
                admissibility_status=item.get("admissibility_status", "ADMISSIBLE"),
                facet_id=item.get("facet_id", "UNMAPPED"),
                boundary=boundary,
            )
    return dual_mcpk.RoutingItem(
        item_id="MHC-boundary", delta_i=0.0, se_delta_i=0.0, mcpk_item=None,
        admissibility_status="ADMISSIBLE", boundary=boundary,
    )


def _rank_judges(
    rows: Sequence[dict],
    seated: Sequence[dict],
    boundary: str,
    *,
    unavailable: Iterable[str] = (),
    conflicts: Sequence[tuple[str, str]] = (),
    prefer_diversity: bool = False,
) -> tuple[list[dict], list[dict]]:
    """Return the full canonical selection and failover order."""
    used_ids = {r["judge_id"] for r in seated}
    used_models = {_identity(r) for r in seated}
    down = set(unavailable)
    remaining: list[dict] = []
    skipped: list[dict] = []
    seen_ids = set(used_ids)
    seen_models = set(used_models)
    for row in rows:
        jid = row["judge_id"]
        model = _identity(row)
        why = None
        if jid in used_ids or model in used_models:
            why = "already_in_panel"
        elif jid in seen_ids or model in seen_models:
            why = "duplicate_candidate"
        elif jid in down or row.get("available", True) is not True:
            why = "unavailable"
        elif row.get("calibrated", True) is not True:
            why = "not_calibrated"
        elif not _finite(row.get("mcpk_judge")):
            why = "missing_mcpk"
        if why:
            skipped.append({"judge_id": jid, "reason": why})
            continue
        seen_ids.add(jid)
        seen_models.add(model)
        remaining.append(row)

    item = _routing_item(boundary)
    ordered: list[dict] = []
    company = list(seated)
    while remaining:
        company_ids = {r["judge_id"] for r in company}
        eligible = []
        for row in list(remaining):
            jid = row["judge_id"]
            clash = any((a == jid and b in company_ids) or (b == jid and a in company_ids) for a, b in conflicts)
            if clash:
                skipped.append({"judge_id": jid, "reason": "never_together"})
                remaining.remove(row)
            else:
                eligible.append(row)
        if not eligible:
            break
        groups = {_diversity_key(r) for r in company}
        pool = eligible
        if prefer_diversity:
            diverse = [r for r in eligible if _diversity_key(r) is not None and _diversity_key(r) not in groups]
            if diverse:
                pool = diverse
        candidates = []
        for row in pool:
            steps = row.get("steps")
            candidates.append(dual_mcpk.JudgeCandidate(
                judge_id=row["judge_id"],
                mcpk_judge=float(row["mcpk_judge"]),
                available=True,
                severity=float(row.get("severity") or 0.0),
                steps=tuple(steps) if steps is not None else None,
            ))
        if not prefer_diversity:
            # Canonical MCpk order wins; diversity only breaks exact MCpk ties.
            top = max(c.mcpk_judge for c in candidates)
            tied = [r for r in pool if float(r["mcpk_judge"]) == top]
            diverse_ties = [
                r for r in tied
                if _diversity_key(r) is not None and _diversity_key(r) not in groups
            ]
            if len(tied) > 1 and diverse_ties:
                keep = {r["judge_id"] for r in diverse_ties}
                candidates = [c for c in candidates if c.judge_id in keep]
        chosen, _ = dual_mcpk.select_disjoint_judge(item, candidates, dual_mcpk.SessionState())
        if chosen is None:
            break
        row = next(r for r in pool if r["judge_id"] == chosen.judge_id)
        ordered.append(row)
        company.append(row)
        remaining.remove(row)
    return ordered, skipped


def _public_judge(row: Mapping) -> dict:
    return {
        "judge_id": row["judge_id"],
        "mcpk_judge": float(row["mcpk_judge"]) if _finite(row.get("mcpk_judge")) else None,
        "provider": row.get("provider"),
        "family": row.get("family"),
    }


def widen_judge_panel(
    initial_judges: Optional[Sequence[Any]] = None,
    judges: Any = None,
    *,
    max_judges: int | str = 8,
    boundary: str = "12|13",
    unavailable: Iterable[str] = (),
    prefer_diversity: bool = False,
) -> dict:
    """Add the next calibrated judges without repeating any initial judge."""
    max_judges = _max_judges(max_judges)
    extended = _extended(max_judges)
    boundary = _boundary(boundary)
    rows, conflicts = _candidate_rows(judges, boundary)
    excluded: list[dict] = []
    canonical: dict[str, dict] = {}
    if extended:
        # Extended panels use only judges seated and calibrated for this boundary.
        canonical = {j["judge_id"]: j for j in calibrated_judges(boundary)}
        filtered = []
        for row in rows:
            jid = row["judge_id"]
            why = None
            if jid not in canonical:
                why = "not_calibrated_for_boundary"
            elif row.get("calibrated", True) is not True:
                why = "not_calibrated"
            elif row.get("credentialed", True) is not True:
                why = "not_credentialed"
            if why:
                excluded.append({"judge_id": jid, "reason": why})
                continue
            merged = dict(canonical[jid])
            if row.get("available", True) is not True:
                merged["available"] = False
            filtered.append(merged)
        rows = filtered
    lookup = {}
    for row in rows:
        lookup.setdefault(row["judge_id"], row)
    down = tuple(unavailable)
    if initial_judges is None:
        initial, _ = _rank_judges(
            rows, [], boundary, unavailable=down, conflicts=conflicts, prefer_diversity=prefer_diversity
        )
        seated = initial[:BASELINE_JUDGES]
        if len(seated) < BASELINE_JUDGES:
            raise PrecisionEscalationError("Fewer than four calibrated judges are available for the initial panel.")
    else:
        if isinstance(initial_judges, (str, bytes)):
            raise PrecisionEscalationError("initial_judges must be a sequence.")
        seated = []
        for j in initial_judges:
            if isinstance(j, str):
                jid = j
                row = dict(lookup.get(jid, {"judge_id": jid}))
            elif isinstance(j, dual_mcpk.JudgeCandidate):
                row = asdict(j)
            elif isinstance(j, Mapping):
                jid = j.get("judge_id")
                row = dict(lookup.get(jid, {}))
                row.update(dict(j))
            else:
                raise PrecisionEscalationError("Unsupported initial judge.")
            if not isinstance(row.get("judge_id"), str) or not row.get("judge_id"):
                raise PrecisionEscalationError("Every initial judge needs a judge_id.")
            seated.append(row)
        if len(seated) != BASELINE_JUDGES:
            raise PrecisionEscalationError("The initial panel must contain four judges.")
        if (
            len({r["judge_id"] for r in seated}) != BASELINE_JUDGES
            or len({_identity(r) for r in seated}) != BASELINE_JUDGES
        ):
            raise PrecisionEscalationError("The initial panel contains duplicate judges.")
        if extended:
            checked = []
            excluded_ids = {e["judge_id"] for e in excluded}
            for row in seated:
                jid = row["judge_id"]
                if (
                    jid not in canonical
                    or jid in excluded_ids
                    or row.get("calibrated", True) is not True
                    or row.get("credentialed", True) is not True
                ):
                    raise PrecisionEscalationError(
                        "The initial panel contains a judge that is not calibrated for %s: %s."
                        % (boundary, jid)
                    )
                checked.append(dict(canonical[jid]))
            seated = checked

    ordered, skipped = _rank_judges(
        rows, seated, boundary, unavailable=down, conflicts=conflicts, prefer_diversity=prefer_diversity
    )
    limit = max_judges
    if extended:
        available_count = len(seated) + len(ordered)
        limit = available_count if max_judges == "all" else min(int(max_judges), available_count)
        skipped = excluded + skipped
    added = ordered[: int(limit) - BASELINE_JUDGES]
    failover = ordered[len(added):]
    panel = seated + added
    out = {
        "initial_judges": [_public_judge(r) for r in seated],
        "added_judges": [_public_judge(r) for r in added],
        "panel": [_public_judge(r) for r in panel],
        "judge_ids": [r["judge_id"] for r in panel],
        "failover": [_public_judge(r) for r in failover],
        "skipped": skipped,
        "J": len(panel),
        "requested_J": max_judges,
        "shortfall": int(limit) - len(panel),
        "pool_exhausted": len(panel) < int(limit),
    }
    if extended:
        capped = max_judges != "all" and int(max_judges) > int(limit)
        out.update({
            "calibrated_pool_size": len(canonical),
            "available_pool_size": len(seated) + len(ordered),
            "effective_pool_size": int(limit),
            "effective_max_judges": int(limit),
            "capped": capped,
            "pool_exhausted": capped,
        })
    return out


def _balanced_cuts(boundaries: Sequence[int], n: int, m: int, minimum: int) -> Optional[list[int]]:
    """Dynamic programming over allowed boundaries; minimize squared imbalance."""
    points = sorted(set([0, n] + [b for b in boundaries if 0 < b < n]))
    target = n / float(m)
    states: dict[int, tuple[float, tuple[int, ...]]] = {0: (0.0, ())}
    for _ in range(m):
        nxt: dict[int, tuple[float, tuple[int, ...]]] = {}
        for i, (cost, cuts) in states.items():
            for j in range(i + 1, len(points)):
                size = points[j] - points[i]
                if size < minimum:
                    continue
                c = cost + (size - target) ** 2
                if j not in nxt or c < nxt[j][0]:
                    nxt[j] = (c, cuts + (points[j],))
        states = nxt
        if not states:
            return None
    end = states.get(len(points) - 1)
    return None if end is None else list(end[1][:-1])


def split_document(
    text: str,
    *,
    max_sections: int = 3,
    two_section_min_words: int = 600,
    three_section_min_words: int = 900,
    min_section_words: int = 200,
) -> list[dict]:
    """Split a document into contiguous, non-overlapping sections.

    Paragraph boundaries are preferred. Word boundaries are used only when
    paragraph boundaries cannot produce sections of the required length.
    Concatenating the returned sections reproduces the original text.
    """
    if not isinstance(text, str):
        raise PrecisionEscalationError("text must be a string.")
    _int(max_sections, "max_sections", choices=(1, 2, 3))
    _int(two_section_min_words, "two_section_min_words", minimum=2)
    _int(three_section_min_words, "three_section_min_words", minimum=3)
    _int(min_section_words, "min_section_words", minimum=1)
    if three_section_min_words < two_section_min_words:
        raise PrecisionEscalationError("three_section_min_words must be at least two_section_min_words.")
    words = list(re.finditer(r"\S+", text))
    n = len(words)
    desired = 1
    if n >= three_section_min_words:
        desired = 3
    elif n >= two_section_min_words:
        desired = 2
    desired = min(desired, max_sections)

    paragraph = []
    for i in range(1, n):
        gap = text[words[i - 1].end():words[i].start()]
        if re.search(r"\r?\n[ \t]*\r?\n", gap):
            paragraph.append(i)

    cuts: list[int] = []
    method = "none"
    for m in range(desired, 1, -1):
        if n < m * min_section_words:
            continue
        found = _balanced_cuts(paragraph, n, m, min_section_words) if paragraph else None
        if found is not None:
            cuts, method = found, "paragraph"
            break
        found = [round(n * i / m) for i in range(1, m)]
        edges = [0] + found + [n]
        if all(edges[i + 1] - edges[i] >= min_section_words for i in range(m)):
            cuts, method = found, "word"
            break

    word_edges = [0] + cuts + [n]
    char_edges = [0] + [words[c].start() for c in cuts] + [len(text)]
    out = []
    for i in range(len(char_edges) - 1):
        out.append({
            "id": "section-%d" % (i + 1),
            "index": i,
            "start": char_edges[i],
            "end": char_edges[i + 1],
            "word_count": word_edges[i + 1] - word_edges[i],
            "text": text[char_edges[i]:char_edges[i + 1]],
            "split_method": method,
        })
    return out


def aggregate_mhc(
    measurements: Sequence[Mapping[str, Any]],
    *,
    measurement_scope: Optional[str] = None,
    boundary: str = "12|13",
    certainty: float = 0.99,
    cut_logit: Optional[float] = None,
    se_cut_logit: Optional[float] = None,
    shared_variance: Optional[float] = None,
) -> dict:
    """Inverse-variance aggregation on the canonical MHC logit ruler.

    When measurements carry Passive v3.0 variance components, only engine
    variance is treated as independent. Calibration variance shared by the
    measurements and the cut variance are each included once.
    """
    rows = list(measurements)
    if not rows:
        raise PrecisionEscalationError("At least one measurement is required.")
    boundary = _boundary(boundary)
    n = len(rows)
    if measurement_scope is None:
        measurement_scope = "single_text" if n == 1 else "single_document_multi_section"
    if measurement_scope not in SCOPES:
        raise PrecisionEscalationError("Unknown measurement_scope.")
    if measurement_scope == "single_text" and n != 1:
        raise PrecisionEscalationError("single_text requires exactly one measurement.")
    if measurement_scope != "single_text" and n < 2:
        raise PrecisionEscalationError("%s requires at least two measurements." % measurement_scope)

    ids = []
    values = []
    reducible = []
    shared_parts = []
    component_flags = []
    for i, row in enumerate(rows):
        if not isinstance(row, Mapping):
            raise PrecisionEscalationError("Each measurement must be a mapping.")
        if row.get("scale_id", SCALE_ID) != SCALE_ID:
            raise PrecisionEscalationError("All measurements must use the canonical MHC scale.")
        ident = row.get("id", str(i + 1))
        if ident in ids:
            raise PrecisionEscalationError("Duplicate measurement id: %r." % (ident,))
        ids.append(ident)
        values.append(_num(row.get("theta_logit"), "theta_logit"))
        comps = row.get("variance_components")
        component_flags.append(comps is not None)
        if comps is not None:
            if not isinstance(comps, Mapping):
                raise PrecisionEscalationError("variance_components must be a mapping.")
            reducible.append(_num(comps.get("engine"), "engine variance", positive=True))
            shared_parts.append(
                _num(comps.get("judge_calibration", 0.0), "judge calibration variance", minimum=0.0)
                + _num(comps.get("item_calibration", 0.0), "item calibration variance", minimum=0.0)
            )
        else:
            if row.get("se_theta_logit") is not None:
                se = _num(row["se_theta_logit"], "se_theta_logit", positive=True)
                var = se * se
            elif row.get("fisher_information") is not None:
                var = 1.0 / _num(row["fisher_information"], "fisher_information", positive=True)
            else:
                raise PrecisionEscalationError("Each measurement needs a standard error or Fisher information.")
            reducible.append(var)
    if any(component_flags) and not all(component_flags):
        raise PrecisionEscalationError("Either all measurements or none must carry variance components.")

    shared = 0.0
    if all(component_flags):
        if shared_variance is not None:
            raise PrecisionEscalationError("shared_variance cannot be combined with variance components.")
        shared = max(shared_parts)
    elif shared_variance is not None:
        shared = _num(shared_variance, "shared_variance", minimum=0.0)
        reducible = [v - shared for v in reducible]
        if any(v <= 0 for v in reducible):
            raise PrecisionEscalationError("shared_variance must be smaller than each measurement variance.")

    weights = [1.0 / v for v in reducible]
    total = math.fsum(weights)
    theta = math.fsum(w * v for w, v in zip(weights, values)) / total
    variance = 1.0 / total
    q = math.fsum(w * (v - theta) ** 2 for w, v in zip(weights, values))
    between = 0.0
    if measurement_scope == "multi_sample_performer":
        c = total - math.fsum(w * w for w in weights) / total
        if c > 0:
            between = max(0.0, (q - (n - 1)) / c)
        if between > 0:
            weights = [1.0 / (v + between) for v in reducible]
            total = math.fsum(weights)
            theta = math.fsum(w * v for w, v in zip(weights, values)) / total
            variance = 1.0 / total

    cut = _cut(boundary) if cut_logit is None else _num(cut_logit, "cut_logit")
    sc = _se_cut(boundary, se_cut_logit)
    out = _interval(theta, math.sqrt(variance + shared), cut, sc, certainty)
    out.update({
        "target_boundary": boundary,
        "measurement_scope": measurement_scope,
        "disclosure": DISCLOSURES[measurement_scope],
        "n_measurements": n,
        "weights": [w / total for w in weights],
        "fisher_information": total,
        "shared_calibration_variance": shared,
        "between_sample_variance": between,
        "heterogeneity_q": q,
        "heterogeneity_df": n - 1,
    })
    return out


def aggregate_performer_samples(measurements: Sequence[Mapping[str, Any]], **kwargs: Any) -> dict:
    """Aggregate separate samples as a multi-sample performer measurement."""
    kwargs.pop("measurement_scope", None)
    return aggregate_mhc(measurements, measurement_scope="multi_sample_performer", **kwargs)


def call_accounting(baseline_calls: int, extra_calls: int) -> dict:
    b = _int(baseline_calls, "baseline_calls", minimum=1)
    e = _int(extra_calls, "extra_calls", minimum=0)
    return {
        "baseline_calls": b,
        "extra_calls": e,
        "total_calls": b + e,
        "call_multiplier": (b + e) / float(b),
    }


def _design(cfg: EscalationConfig, J: int, M: int) -> tuple[int, int]:
    """Return (effective K per section, extra calls) for a design."""
    if J == BASELINE_JUDGES and M == 1:
        return cfg.K, 0
    if cfg.read_policy == "additive":
        per_judge = cfg.K // BASELINE_JUDGES
        effective = per_judge * J
        if M == 1:
            return effective, per_judge * (J - BASELINE_JUDGES)
        return effective, M * effective
    if M == 1:
        return cfg.K, cfg.K
    return cfg.K, M * cfg.K


def _assignments(judge_ids: Sequence[str], reads: int) -> list[dict]:
    if not judge_ids:
        return []
    base, rem = divmod(reads, len(judge_ids))
    return [
        {"judge_id": j, "reads": base + (1 if i < rem else 0)}
        for i, j in enumerate(judge_ids)
        if base + (1 if i < rem else 0) > 0
    ]


def _pool_metadata(panel: Mapping[str, Any]) -> dict:
    keys = (
        "calibrated_pool_size", "available_pool_size", "effective_pool_size",
        "effective_max_judges", "capped",
    )
    return {k: panel[k] for k in keys if k in panel}


def _stage_units(cfg: EscalationConfig, text: Optional[str], m: int, splits: Mapping[int, list]) -> list[dict]:
    if m == 1:
        return [{
            "id": "section-1", "index": 0, "text": text,
            "combine_with_initial": cfg.read_policy == "additive",
        }]
    return [{
        "id": s["id"], "index": s["index"], "text": s["text"],
        "combine_with_initial": False,
    } for s in splits[m]]


def _seat_reads(cfg: EscalationConfig, j: int, m: int) -> list[tuple[int, int]]:
    """(panel seat, reads) required from each unit at a stepwise stage."""
    if cfg.read_policy == "additive":
        per_judge = cfg.K // BASELINE_JUDGES
        start = BASELINE_JUDGES if m == 1 else 0
        return [(i, per_judge) for i in range(start, j)]
    base, rem = divmod(cfg.K, j)
    return [(i, base + (1 if i < rem else 0)) for i in range(j) if base + (1 if i < rem else 0) > 0]


def _plan_stepwise(
    initial: Mapping[str, Any],
    text: Optional[str],
    cfg: EscalationConfig,
    plan: dict,
    *,
    judges: Any,
    initial_judges: Optional[Sequence[Any]],
    unavailable: Iterable[str],
) -> dict:
    gate = plan["gate"]
    boundary = gate["target_boundary"]
    if initial_judges is None:
        initial_judges = initial.get("judge_ids")
    panel = widen_judge_panel(
        initial_judges, judges, max_judges=cfg.max_judges, boundary=boundary,
        unavailable=tuple(unavailable), prefer_diversity=cfg.prefer_diversity,
    )
    metadata = _pool_metadata(panel)
    limit = panel["J"]
    fixed_limited = cfg.read_policy == "fixed_k" and limit > cfg.K
    if fixed_limited:
        # Every judge in a fixed-K panel needs at least one read.
        limit = cfg.K
        metadata["effective_max_judges"] = limit
        metadata["effective_pool_size"] = limit
        metadata["capped"] = True
    metadata["fixed_k_limited"] = fixed_limited
    plan.update(metadata)

    splits: dict[int, list] = {1: []}
    if text is not None and cfg.max_sections > 1:
        split_args = dict(
            two_section_min_words=cfg.two_section_min_words,
            three_section_min_words=cfg.three_section_min_words,
            min_section_words=cfg.min_section_words,
        )
        largest = split_document(text, max_sections=cfg.max_sections, **split_args)
        for m in range(2, len(largest) + 1):
            sections = largest if m == len(largest) else split_document(text, max_sections=m, **split_args)
            if len(sections) == m:
                splits[m] = sections

    sizes = _step_sizes(limit, cfg.judge_step)
    candidates = [(j, 1) for j in sizes if j > BASELINE_JUDGES]
    # Long documents first try the less expensive single-text widening. If that
    # does not resolve the cut, distinct sections are scored with the full panel.
    for m in sorted(splits):
        if m > 1:
            candidates.append((limit, m))

    baseline = passive_precision(4, 1, cfg.K, boundary=boundary, certainty=gate["certainty"])
    best_se = min(baseline["se_theta_logit"], gate["se_theta_logit"])
    schedule = []
    cumulative = 0
    previous_m = None
    previous_j = BASELINE_JUDGES
    budget_blocked = False

    for j, m in candidates:
        effective, standalone = _design(cfg, j, m)
        pred = passive_precision(j, m, effective, boundary=boundary, certainty=gate["certainty"])
        if pred["se_theta_logit"] >= best_se - 1e-15:
            continue
        if cfg.read_policy == "additive" and previous_m == m:
            incremental = m * (cfg.K // BASELINE_JUDGES) * (j - previous_j)
        else:
            incremental = standalone
        if cfg.max_extra_calls is not None and cumulative + incremental > cfg.max_extra_calls:
            budget_blocked = True
            break
        cumulative += incremental
        combined = math.sqrt(pred["se_theta_logit"] ** 2 + gate["se_cut_logit"] ** 2)
        pred.update({
            "cut_logit": gate["cut_logit"],
            "se_cut_logit": gate["se_cut_logit"],
            "se_comb": combined,
            "hw": _z(gate["certainty"]) * combined,
            "hw99": Z_VALUES[0.99] * combined,
            "se_cut_floor_hw99": Z_VALUES[0.99] * gate["se_cut_logit"],
        })
        schedule.append({
            "J": j,
            "M": m,
            "effective_K": effective,
            "incremental_calls": incremental,
            "cumulative_extra_calls": cumulative,
            "measurement_scope": pred["measurement_scope"],
            "predicted": pred,
        })
        best_se = pred["se_theta_logit"]
        previous_m, previous_j = m, j

    plan["panel_shortfall"] = panel["shortfall"]
    plan["skipped_judges"] = panel["skipped"]
    plan["schedule"] = [
        {k: v for k, v in stage.items() if k != "predicted"}
        for stage in schedule
    ]
    if not schedule:
        plan["status"] = "budget_exhausted" if budget_blocked else "no_feasible_escalation"
        return plan

    last = schedule[-1]
    j, m = last["J"], last["M"]
    ids = panel["judge_ids"][:j]
    # Judges beyond a fixed-K limit remain available as failover replacements.
    failover = panel["added_judges"][j - BASELINE_JUDGES:] + panel["failover"]
    units = []
    for unit in _stage_units(cfg, text, m, splits):
        units.append({
            **unit,
            "assignments": [
                {"judge_id": ids[i], "reads": n}
                for i, n in _seat_reads(cfg, j, m)
            ],
        })
    scope = "single_text" if m == 1 else "single_document_multi_section"
    plan.update({
        "escalated": True,
        "status": "escalated",
        "J": j,
        "M": m,
        "effective_K": last["effective_K"],
        "judge_ids": ids,
        "added_judges": panel["added_judges"][: j - BASELINE_JUDGES],
        "failover": failover,
        "sections": splits[m],
        "units": units,
        "predicted": last["predicted"],
        "measurement_scope": scope,
        "disclosure": DISCLOSURES[scope],
        "budget_limited": budget_blocked,
        "stepwise": True,
        "initial_judge_ids": [r["judge_id"] for r in panel["initial_judges"]],
        "panel_order": list(panel["judge_ids"][:limit]),
        "section_splits": {str(k): v for k, v in splits.items()},
        **call_accounting(cfg.K, cumulative),
    })
    return plan


class _StepStop(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def _execute_stepwise(
    initial: Mapping[str, Any],
    text: str,
    cfg: EscalationConfig,
    plan: dict,
    score_read: Callable[[str, str], Any],
    estimate: Callable[[Mapping[str, Any]], Any],
) -> dict:
    gate = plan["gate"]
    boundary = gate["target_boundary"]
    metadata = _pool_metadata(plan)
    if "fixed_k_limited" in plan:
        metadata["fixed_k_limited"] = plan["fixed_k_limited"]

    events: list[dict] = []
    history: list[dict] = []
    extra = 0
    last: Optional[dict] = None

    def finish(reason: str) -> dict:
        if last is not None:
            out = dict(last)
            out.update({
                "stop_reason": reason,
                "steps": list(history),
                "failover_events": list(events),
                **metadata,
                **call_accounting(cfg.K, extra),
            })
            return out
        out = dict(gate)
        out.update({
            "status": reason if reason in (
                "budget_exhausted_during_execution", "judges_exhausted_during_execution"
            ) else plan["status"],
            "triggered": plan["triggered"],
            "escalated": False,
            "J": BASELINE_JUDGES,
            "M": 1,
            "measurement_scope": "single_text",
            "disclosure": DISCLOSURES["single_text"],
            "failover_events": list(events),
            "stop_reason": reason,
            "steps": list(history),
            **metadata,
            **call_accounting(cfg.K, extra),
        })
        return out

    if not plan["escalated"]:
        return finish(plan["status"])

    active = list(plan["initial_judge_ids"])
    queue = list(plan["panel_order"][BASELINE_JUDGES:])
    for f in plan["failover"]:
        if f["judge_id"] not in active and f["judge_id"] not in queue:
            queue.append(f["judge_id"])
    splits = {int(k): v for k, v in plan["section_splits"].items()}
    # Cached reads are indexed by unit and panel seat.
    cache: dict[int, dict[int, list[dict]]] = {}
    cached_m: Optional[int] = None

    for stage in plan["schedule"]:
        m = stage["M"]
        target = stage["J"]
        while len(active) < target and queue:
            active.append(queue.pop(0))
        j = len(active)
        if last is not None and m == last["M"] and j == last["J"]:
            continue

        if cfg.read_policy == "fixed_k" or cached_m != m:
            cache = {}
        cached_m = m
        units = _stage_units(cfg, text, m, splits)
        seats = _seat_reads(cfg, j, m)

        needed = 0
        for u in range(len(units)):
            for seat, count in seats:
                have = len(cache.get(u, {}).get(seat, []))
                needed += max(0, count - have)
        if cfg.max_extra_calls is not None and extra + needed > cfg.max_extra_calls:
            return finish("budget_exhausted_during_execution")

        try:
            complete = False
            while not complete:
                complete = True
                for u, unit in enumerate(units):
                    unit_cache = cache.setdefault(u, {})
                    for seat, count in seats:
                        if len(unit_cache.get(seat, [])) >= count:
                            continue
                        jid = active[seat]
                        batch = []
                        failed = False
                        for _ in range(count):
                            if cfg.max_extra_calls is not None and extra >= cfg.max_extra_calls:
                                raise _StepStop("budget_exhausted_during_execution")
                            extra += 1
                            try:
                                value = score_read(jid, unit["text"])
                            except JudgeReadError:
                                failed = True
                                break
                            batch.append({"judge_id": jid, "value": value})
                        if not failed:
                            unit_cache[seat] = batch
                            continue
                        replacement = queue.pop(0) if queue else None
                        events.append({
                            "failed_judge": jid,
                            "replacement_judge": replacement,
                            "unit": unit["id"],
                        })
                        if replacement is None:
                            raise _StepStop("judges_exhausted_during_execution")
                        active[seat] = replacement
                        # All units must use the same panel. Discard the failed
                        # judge's reads and obtain them from its replacement.
                        for stored in cache.values():
                            stored.pop(seat, None)
                        complete = False
                        break
                    if not complete:
                        break
        except _StepStop as stop:
            return finish(stop.reason)

        effective = cfg.K if cfg.read_policy == "fixed_k" else (cfg.K // BASELINE_JUDGES) * j
        unit_model = passive_precision(j, 1, effective, boundary=boundary, certainty=gate["certainty"])
        measurements = []
        for u, unit in enumerate(units):
            reads = []
            for seat, _ in seats:
                reads.extend(cache[u][seat])
            request = {
                "id": unit["id"],
                "index": unit["index"],
                "text": unit["text"],
                "reads": reads,
                "judge_ids": list(active),
                "combine_with_initial": unit["combine_with_initial"],
                "initial": dict(initial) if unit["combine_with_initial"] else None,
                "target_boundary": boundary,
                "scale_id": SCALE_ID,
            }
            value = estimate(request)
            if isinstance(value, Mapping):
                if value.get("scale_id", SCALE_ID) != SCALE_ID:
                    raise PrecisionEscalationError("The estimator must return the canonical MHC scale.")
                value = value.get("theta_logit")
            measurements.append({
                "id": unit["id"],
                "theta_logit": _num(value, "estimated theta_logit"),
                "variance_components": dict(unit_model["variance_components"]),
                "scale_id": SCALE_ID,
            })
        scope = "single_text" if m == 1 else "single_document_multi_section"
        out = aggregate_mhc(
            measurements,
            measurement_scope=scope,
            boundary=boundary,
            certainty=gate["certainty"],
            cut_logit=gate["cut_logit"],
            se_cut_logit=gate["se_cut_logit"],
        )
        resolved = not out["straddles_cut"] and (
            cfg.max_hw_logit is None or out["hw"] <= cfg.max_hw_logit
        )
        out.update({
            "status": "escalated",
            "triggered": True,
            "escalated": True,
            "J": j,
            "M": m,
            "effective_K": effective,
            "judge_ids": list(active),
            "resolved": resolved,
        })
        last = out
        history.append({
            "J": j,
            "M": m,
            "effective_K": effective,
            "hw": out["hw"],
            "hw99": out["hw99"],
            "resolved": resolved,
            "measurement_scope": scope,
            "extra_calls": extra,
        })
        if resolved:
            return finish("certainty_reached")

    if plan.get("budget_limited"):
        return finish("budget_exhausted")
    return finish("schedule_exhausted")


def plan_escalation(
    initial: Mapping[str, Any],
    text: Optional[str] = None,
    *,
    config: Optional[EscalationConfig | Mapping] = None,
    opted_in: bool = False,
    judges: Any = None,
    initial_judges: Optional[Sequence[Any]] = None,
    unavailable: Iterable[str] = (),
    **options: Any,
) -> dict:
    """Plan the most precise escalation that fits the configured limits."""
    cfg = _config(config, options)
    gate = precision_gate(initial, config=cfg, opted_in=opted_in)
    boundary = gate["target_boundary"]
    scope = "single_text"
    plan = {
        "gate": gate,
        "triggered": gate["triggered"],
        "escalated": False,
        "status": gate["reason"],
        "J": BASELINE_JUDGES,
        "M": 1,
        "K": cfg.K,
        "effective_K": cfg.K,
        "read_policy": cfg.read_policy,
        "judge_ids": [],
        "added_judges": [],
        "failover": [],
        "sections": [],
        "units": [],
        "predicted": None,
        "measurement_scope": scope,
        "disclosure": DISCLOSURES[scope],
        **call_accounting(cfg.K, 0),
    }
    if not gate["triggered"]:
        if _extended(cfg.max_judges) and boundary in _context()["levels"]:
            n = len(calibrated_judges(boundary))
            limit = n if cfg.max_judges == "all" else min(int(cfg.max_judges), n)
            fixed_limited = cfg.read_policy == "fixed_k" and limit > cfg.K
            if fixed_limited:
                limit = cfg.K
            plan.update({
                "calibrated_pool_size": n,
                "effective_pool_size": limit,
                "effective_max_judges": limit,
                "capped": fixed_limited or (cfg.max_judges != "all" and int(cfg.max_judges) > n),
                "fixed_k_limited": fixed_limited,
                "schedule": [],
            })
        return plan
    if boundary not in _context()["levels"]:
        plan["status"] = "no_sealed_precision_model"
        return plan

    if _stepwise(cfg):
        return _plan_stepwise(
            initial, text, cfg, plan, judges=judges,
            initial_judges=initial_judges, unavailable=unavailable,
        )

    if initial_judges is None:
        initial_judges = initial.get("judge_ids")
    panel = widen_judge_panel(
        initial_judges, judges, max_judges=cfg.max_judges, boundary=boundary,
        unavailable=tuple(unavailable), prefer_diversity=cfg.prefer_diversity,
    )
    available_j = panel["J"]
    judge_sizes = {BASELINE_JUDGES}
    for size in (6, 8):
        if size <= available_j:
            judge_sizes.add(size)
    if BASELINE_JUDGES < available_j < cfg.max_judges:
        judge_sizes.add(available_j)

    splits: dict[int, list] = {1: []}
    if text is not None and cfg.max_sections > 1:
        split_args = dict(
            two_section_min_words=cfg.two_section_min_words,
            three_section_min_words=cfg.three_section_min_words,
            min_section_words=cfg.min_section_words,
        )
        largest = split_document(text, max_sections=cfg.max_sections, **split_args)
        for m in range(2, len(largest) + 1):
            s = largest if m == len(largest) else split_document(text, max_sections=m, **split_args)
            if len(s) == m:
                splits[m] = s

    baseline = passive_precision(4, 1, cfg.K, boundary=boundary, certainty=gate["certainty"])
    best = None
    budget_blocked = False
    for m in sorted(splits):
        for j in sorted(judge_sizes):
            if j == BASELINE_JUDGES and m == 1:
                continue
            effective, extra = _design(cfg, j, m)
            if cfg.max_extra_calls is not None and extra > cfg.max_extra_calls:
                budget_blocked = True
                continue
            pred = passive_precision(j, m, effective, boundary=boundary, certainty=gate["certainty"])
            pred_se_comb = math.sqrt(pred["se_theta_logit"] ** 2 + gate["se_cut_logit"] ** 2)
            pred["cut_logit"] = gate["cut_logit"]
            pred["se_cut_logit"] = gate["se_cut_logit"]
            pred["se_comb"] = pred_se_comb
            pred["hw"] = _z(gate["certainty"]) * pred_se_comb
            pred["hw99"] = Z_VALUES[0.99] * pred_se_comb
            pred["se_cut_floor_hw99"] = Z_VALUES[0.99] * gate["se_cut_logit"]
            if pred["se_theta_logit"] >= min(baseline["se_theta_logit"], gate["se_theta_logit"]) - 1e-15:
                continue
            key = (round(pred["hw"], 12), extra, m, j)
            if best is None or key < best[0]:
                best = (key, j, m, effective, extra, pred)

    plan["panel_shortfall"] = panel["shortfall"]
    plan["skipped_judges"] = panel["skipped"]
    if best is None:
        plan["status"] = "budget_exhausted" if budget_blocked else "no_feasible_escalation"
        return plan

    _, j, m, effective, extra, pred = best
    ids = panel["judge_ids"][:j]
    added = panel["added_judges"][: j - BASELINE_JUDGES]
    failover = panel["added_judges"][j - BASELINE_JUDGES:] + panel["failover"]
    units = []
    if m == 1:
        if cfg.read_policy == "additive":
            assign = _assignments([a["judge_id"] for a in added], extra)
        else:
            assign = _assignments(ids, effective)
        units.append({
            "id": "section-1", "index": 0, "text": text,
            "combine_with_initial": cfg.read_policy == "additive",
            "assignments": assign,
        })
    else:
        for s in splits[m]:
            units.append({
                "id": s["id"], "index": s["index"], "text": s["text"],
                "combine_with_initial": False,
                "assignments": _assignments(ids, effective),
            })
    scope = "single_text" if m == 1 else "single_document_multi_section"
    plan.update({
        "escalated": True,
        "status": "escalated",
        "J": j,
        "M": m,
        "effective_K": effective,
        "judge_ids": ids,
        "added_judges": added,
        "failover": failover,
        "sections": splits[m],
        "units": units,
        "predicted": pred,
        "measurement_scope": scope,
        "disclosure": DISCLOSURES[scope],
        "budget_limited": budget_blocked,
        **call_accounting(cfg.K, extra),
    })
    return plan


def execute_precision_escalation(
    initial: Mapping[str, Any],
    text: str,
    *,
    score_read: Callable[[str, str], Any],
    estimate: Callable[[Mapping[str, Any]], Any],
    config: Optional[EscalationConfig | Mapping] = None,
    opted_in: bool = False,
    judges: Any = None,
    initial_judges: Optional[Sequence[Any]] = None,
    unavailable: Iterable[str] = (),
    **options: Any,
) -> dict:
    """Execute an escalation with caller-supplied canonical scoring callbacks.

    score_read(judge_id, text) performs one read and raises JudgeReadError
    when that judge fails. estimate(unit) turns the reads of one unit into
    a canonical MHC logit, or a mapping with theta_logit. For additive
    single-text widening, the unit also carries the initial result and
    combine_with_initial is true; the estimator must combine both.
    Failed reads count against the extra-call budget.
    """
    cfg = _config(config, options)
    plan = plan_escalation(
        initial, text, config=cfg, opted_in=opted_in, judges=judges,
        initial_judges=initial_judges, unavailable=unavailable,
    )
    gate = plan["gate"]
    if _stepwise(cfg):
        return _execute_stepwise(initial, text, cfg, plan, score_read, estimate)

    def retained(status: str, extra: int, failures: list) -> dict:
        out = dict(gate)
        out.update({
            "status": status,
            "triggered": plan["triggered"],
            "escalated": False,
            "J": BASELINE_JUDGES,
            "M": 1,
            "measurement_scope": "single_text",
            "disclosure": DISCLOSURES["single_text"],
            "failover_events": failures,
            **call_accounting(cfg.K, extra),
        })
        return out

    if not plan["escalated"]:
        return retained(plan["status"], 0, [])

    boundary = gate["target_boundary"]
    unit_model = passive_precision(
        plan["J"], 1, plan["effective_K"], boundary=boundary, certainty=gate["certainty"]
    )
    failover = [f["judge_id"] for f in plan["failover"]]
    replacements: dict[str, str] = {}
    active = list(plan["judge_ids"])
    events: list[dict] = []
    extra = 0
    measurements = []

    def current(jid: str) -> str:
        while jid in replacements:
            jid = replacements[jid]
        return jid

    for unit in plan["units"]:
        reads = []
        for assignment in unit["assignments"]:
            original = assignment["judge_id"]
            while True:
                jid = current(original)
                batch = []
                failed = False
                for _ in range(assignment["reads"]):
                    if cfg.max_extra_calls is not None and extra >= cfg.max_extra_calls:
                        return retained("budget_exhausted_during_execution", extra, events)
                    extra += 1
                    try:
                        value = score_read(jid, unit["text"])
                    except JudgeReadError:
                        failed = True
                        break
                    batch.append({"judge_id": jid, "value": value})
                if not failed:
                    reads.extend(batch)
                    break
                replacement = None
                while failover:
                    candidate = failover.pop(0)
                    if candidate not in active:
                        replacement = candidate
                        break
                events.append({"failed_judge": jid, "replacement_judge": replacement, "unit": unit["id"]})
                if replacement is None:
                    return retained("judges_exhausted_during_execution", extra, events)
                replacements[jid] = replacement
                active[active.index(jid)] = replacement
        request = {
            "id": unit["id"],
            "index": unit["index"],
            "text": unit["text"],
            "reads": reads,
            "judge_ids": list(active),
            "combine_with_initial": unit["combine_with_initial"],
            "initial": dict(initial) if unit["combine_with_initial"] else None,
            "target_boundary": boundary,
            "scale_id": SCALE_ID,
        }
        value = estimate(request)
        if isinstance(value, Mapping):
            if value.get("scale_id", SCALE_ID) != SCALE_ID:
                raise PrecisionEscalationError("The estimator must return the canonical MHC scale.")
            value = value.get("theta_logit")
        measurements.append({
            "id": unit["id"],
            "theta_logit": _num(value, "estimated theta_logit"),
            "variance_components": dict(unit_model["variance_components"]),
            "scale_id": SCALE_ID,
        })

    out = aggregate_mhc(
        measurements,
        measurement_scope=plan["measurement_scope"],
        boundary=boundary,
        certainty=gate["certainty"],
        cut_logit=gate["cut_logit"],
        se_cut_logit=gate["se_cut_logit"],
    )
    out.update({
        "status": "escalated",
        "triggered": True,
        "escalated": True,
        "J": plan["J"],
        "M": plan["M"],
        "effective_K": plan["effective_K"],
        "judge_ids": active,
        "failover_events": events,
        "resolved": not out["straddles_cut"] and (
            cfg.max_hw_logit is None or out["hw"] <= cfg.max_hw_logit
        ),
        **call_accounting(cfg.K, extra),
    })
    return out


def _sample_sd(values: Sequence[float]) -> float:
    mean = math.fsum(values) / len(values)
    return math.sqrt(math.fsum((v - mean) ** 2 for v in values) / (len(values) - 1))


def _simulate_measurement(rng: random.Random, truth: float, J: int, M: int, K: int) -> dict:
    unit = passive_precision(J, 1, K)
    comps = unit["variance_components"]
    shared = rng.gauss(0.0, math.sqrt(comps["judge_calibration"] + comps["item_calibration"]))
    rows = []
    for i in range(M):
        rows.append({
            "id": "section-%d" % (i + 1),
            "theta_logit": truth + shared + rng.gauss(0.0, math.sqrt(comps["engine"])),
            "variance_components": dict(comps),
            "scale_id": SCALE_ID,
        })
    return aggregate_mhc(rows)


def run_benchmark(*, seed: int = 20261227, trials: int = 400, n_texts: int = 300) -> dict:
    """Deterministic offline parity and simulation benchmark at 12|13.

    The main table holds K fixed, as the sealed Passive v3.0 table does. A
    widened fixed-K panel rescores the text because the initial reads were
    distributed over the original four judges. The additive columns instead
    retain the initial reads and give every additional judge K / 4 reads.
    """
    _int(seed, "seed", minimum=0)
    _int(trials, "trials", minimum=2)
    _int(n_texts, "n_texts", minimum=1)
    rng = random.Random(seed)
    z = Z_VALUES[0.99]
    cut = _cut("12|13")
    se_cut = _se_cut("12|13", None)
    floor = z * se_cut
    table = []
    for k in (8, 12, 16):
        base = passive_precision(4, 1, k)
        for m in (1, 2, 3):
            for j in (4, 6, 8):
                row = {
                    "K": k, "J": j, "M": m,
                    "measurement_scope": "single_text" if m == 1 else "single_document_multi_section",
                    "se_cut_floor_hw99": floor,
                }
                for policy in ("fixed_k", "additive"):
                    cfg = EscalationConfig(mode="auto", K=k, read_policy=policy)
                    effective, extra = _design(cfg, j, m)
                    p = passive_precision(j, m, effective)
                    errors = []
                    for _ in range(trials):
                        sim = _simulate_measurement(rng, cut, j, m, effective)
                        errors.append(sim["theta_logit"] - (cut + rng.gauss(0.0, se_cut)))
                    result = {
                        "effective_K": effective,
                        "se_theta_logit": p["se_theta_logit"],
                        "hw99": p["hw99"],
                        "reduction_hw99": base["hw99"] - p["hw99"],
                        "reduction_pct": 100.0 * (base["hw99"] - p["hw99"]) / base["hw99"],
                        "excess_over_floor_hw99": p["hw99"] - floor,
                        "simulated_hw99": z * _sample_sd(errors),
                        **call_accounting(k, extra),
                    }
                    if policy == "fixed_k":
                        row.update(result)
                    else:
                        row["additive"] = result
                table.append(row)

    parity_max = 0.0
    parity_count = 0
    for sealed in _context()["doc"]["single_output_se1_99pct_summary"]:
        for k in (8, 12, 16):
            p = passive_precision(sealed["J"], sealed["M"], k, boundary=sealed["upper_cut"])
            parity_max = max(
                parity_max,
                abs(p["se_theta_logit"] - sealed["se1_k%d" % k]),
                abs(p["hw99"] - sealed["hw99_comb_k%d" % k]),
            )
            parity_count += 2

    documents = {
        1: " ".join(["sample"] * 300),
        2: "\n\n".join([" ".join(["sample"] * 350)] * 2),
        3: "\n\n".join([" ".join(["sample"] * 400)] * 3),
    }
    judges = calibrated_judges("12|13")
    initial_ids = [j["judge_id"] for j in judges[:4]]
    population = []
    for i in range(n_texts):
        population.append({
            "truth": cut + rng.uniform(-4.0, 4.0),
            "length": (1, 2, 3)[i % 3],
            "z": rng.gauss(0.0, 1.0),
        })

    simulations = []
    for k in (8, 12, 16):
        base = passive_precision(4, 1, k)
        for certainty in CERTAINTIES:
            cfg = EscalationConfig(mode="auto", certainty=certainty, K=k)
            triggered = []
            quiet = []
            designs: dict[str, int] = {}
            for sample in population:
                initial = {
                    "theta_logit": sample["truth"] + sample["z"] * base["se_theta_logit"],
                    "se_theta_logit": base["se_theta_logit"],
                    "target_boundary": "12|13",
                }
                plan = plan_escalation(
                    initial, documents[sample["length"]], config=cfg,
                    judges=judges, initial_judges=initial_ids,
                )
                if plan["triggered"]:
                    triggered.append(plan)
                    label = "J%d_M%d" % (plan["J"], plan["M"])
                    designs[label] = designs.get(label, 0) + 1
                else:
                    quiet.append(plan)

            def stats(plans):
                extras = [p["extra_calls"] for p in plans]
                baseline_total = sum(p["baseline_calls"] for p in plans)
                extra_total = sum(extras)
                return {
                    "n": len(plans),
                    "escalated": sum(1 for p in plans if p["escalated"]),
                    "baseline_calls": baseline_total,
                    "extra_calls": extra_total,
                    "total_calls": baseline_total + extra_total,
                    "mean_extra_calls": extra_total / len(plans) if plans else 0.0,
                    "max_extra_calls": max(extras) if extras else 0,
                    "call_multiplier": (baseline_total + extra_total) / baseline_total if plans else 1.0,
                }

            simulations.append({
                "K": k,
                "certainty": certainty,
                "n_texts": n_texts,
                "trigger_rate": len(triggered) / n_texts,
                "triggered": stats(triggered),
                "non_triggered": stats(quiet),
                "designs": dict(sorted(designs.items())),
            })

    return {
        "boundary": "12|13",
        "seed": seed,
        "trials_per_design": trials,
        "se_cut_logit": se_cut,
        "se_cut_floor_hw99": floor,
        "table": table,
        "parity": {"values_checked": parity_count, "max_abs_difference": parity_max},
        "simulations": simulations,
        "note": (
            "Synthetic offline simulation. No configuration removes the sealed cut "
            "uncertainty, so every combined half-width remains above the cut floor."
        ),
    }


def run_full_pool_benchmark() -> dict:
    """Deterministic offline comparison of baseline, eight-judge, and full panels.

    Each row describes one standalone design. Stepwise execution can use fewer
    calls by stopping early; moving from a single text to sections adds the
    calls of the earlier stages. Fixed-K designs with more judges than reads
    are reported for the mathematical model and marked infeasible, because
    not every judge would receive a read.
    """
    boundaries = []
    table = []
    for boundary in _context()["levels"]:
        panel = widen_judge_panel(boundary=boundary, max_judges="all")
        full = panel["J"]
        se_cut = _se_cut(boundary, None)
        floor = Z_VALUES[0.99] * se_cut
        boundaries.append({
            "boundary": boundary,
            "calibrated_pool_size": full,
            "se_cut_logit": se_cut,
            "se_cut_floor_hw99": floor,
            "schedule": list(judge_panel_schedule(boundary)),
        })
        for k in (8, 12, 16):
            base = passive_precision(4, 1, k, boundary=boundary)
            for label, j, m in (
                ("baseline", 4, 1),
                ("eight_judges", 8, 1),
                ("full_pool_single_text", full, 1),
                ("full_pool_three_sections", full, 3),
            ):
                row = {
                    "boundary": boundary,
                    "design": label,
                    "K": k,
                    "J": j,
                    "M": m,
                    "measurement_scope": "single_text" if m == 1 else "single_document_multi_section",
                    "se_cut_floor_hw99": floor,
                }
                for policy in ("fixed_k", "additive"):
                    cfg = EscalationConfig(mode="auto", K=k, read_policy=policy, max_judges="all")
                    effective, extra_calls = _design(cfg, j, m)
                    p = passive_precision(j, m, effective, boundary=boundary)
                    result = {
                        "effective_K": effective,
                        "se_theta_logit": p["se_theta_logit"],
                        "hw99": p["hw99"],
                        "reduction_hw99": base["hw99"] - p["hw99"],
                        "reduction_pct": 100.0 * (base["hw99"] - p["hw99"]) / base["hw99"],
                        "feasible": policy == "additive" or j <= k,
                        **call_accounting(k, extra_calls),
                    }
                    if not result["feasible"]:
                        capped_j = k
                        cp = passive_precision(capped_j, m, k, boundary=boundary)
                        _, ce = _design(cfg, capped_j, m)
                        result["capped_execution"] = {
                            "J": capped_j,
                            "hw99": cp["hw99"],
                            "reduction_pct": 100.0 * (base["hw99"] - cp["hw99"]) / base["hw99"],
                            **call_accounting(k, ce),
                        }
                    row[policy] = result
                table.append(row)

    parity_max = 0.0
    parity_count = 0
    for sealed in _context()["doc"]["single_output_se1_99pct_summary"]:
        for k in (8, 12, 16):
            p = passive_precision(sealed["J"], sealed["M"], k, boundary=sealed["upper_cut"])
            parity_max = max(
                parity_max,
                abs(p["se_theta_logit"] - sealed["se1_k%d" % k]),
                abs(p["hw99"] - sealed["hw99_comb_k%d" % k]),
            )
            parity_count += 2
    return {
        "boundaries": boundaries,
        "table": table,
        "parity": {"values_checked": parity_count, "max_abs_difference": parity_max},
    }


def _freeze(value: Any) -> Any:
    if isinstance(value, Mapping):
        return MappingProxyType({k: _freeze(v) for k, v in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(v) for v in value)
    return value


def public_summary() -> Mapping[str, Any]:
    """Read-only summary of the escalation feature and its default behavior."""
    cfg = EscalationConfig()
    base = passive_precision(4, 1, cfg.K)
    return _freeze({
        "license": LICENSE,
        "patent_notice": PATENT_NOTICE,
        "scale_id": SCALE_ID,
        "passive_version": passive.VERSION,
        "calibration_pack_id": passive.CALIBRATION_PACK_ID,
        "default_mode": cfg.mode,
        "modes": ("off", "opt_in", "auto"),
        "certainties": CERTAINTIES,
        "default_certainty": cfg.certainty,
        "max_judges": (4, 6, 8),
        "max_sections": (1, 2, 3),
        "measurement_scopes": SCOPES,
        "baseline_12_13_hw99": base["hw99"],
        "se_cut_floor_12_13_hw99": base["se_cut_floor_hw99"],
        "network_calls": False,
        "telemetry": False,
    })


def format_benchmark(report: Mapping[str, Any]) -> str:
    lines = [
        "12|13 Passive MHC v3.0 precision benchmark (fixed K)",
        "K  J  M  HW99    reduction  floor   extra calls  total calls  multiplier  additive HW99  additive extra",
    ]
    for r in report["table"]:
        a = r["additive"]
        lines.append(
            "%-2d %-2d %-2d %.4f  %6.2f%%    %.4f  %11d  %11d  %10.2f  %13.4f  %14d"
            % (
                r["K"], r["J"], r["M"], r["hw99"], r["reduction_pct"],
                r["se_cut_floor_hw99"], r["extra_calls"], r["total_calls"],
                r["call_multiplier"], a["hw99"], a["extra_calls"],
            )
        )
    lines.append("")
    lines.append("K  certainty  trigger rate  triggered extra  non-triggered extra")
    for s in report["simulations"]:
        lines.append(
            "%-2d %9.2f  %11.2f%%  %15d  %19d"
            % (s["K"], s["certainty"], 100 * s["trigger_rate"],
               s["triggered"]["extra_calls"], s["non_triggered"]["extra_calls"])
        )
    return "\n".join(lines)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Offline Passive MHC v3.0 precision escalation benchmark.")
    parser.add_argument("--json", action="store_true", help="Print the full benchmark as JSON.")
    args = parser.parse_args()
    result = run_benchmark()
    print(json.dumps(result, indent=2) if args.json else format_benchmark(result))
