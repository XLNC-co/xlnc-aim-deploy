# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Passive multi-text / portfolio pooling on the MHC items-by-judges engine.

Within each text the empirical rho_item_matrix covariance from
multi_item_adaptive.py is preserved. Across distinct texts, text-level
measurement residuals are treated as conditionally independent
(rho_item = 0), so engine variance shrinks as texts accumulate. Shared
judge-calibration and item-calibration variance stay honest floors and are
never divided by the text count. When T == 1 the scorer delegates to
multi_item_adaptive.score_reads so location, SE components, CIs, and
P(theta > c_L | data) match exactly. No network, clock, or key.
"""
from __future__ import annotations

import math
from typing import Mapping, Optional

from aim.deploy import multi_item_adaptive as mia
from aim.deploy.mhc_boundary_se_r5 import attach_boundary_se_r5
from aim.deploy.mhc_items import LEVEL_MIDPOINT_DELTA
from aim.deploy.seat_scoring import rho_b_for

Z_80 = 1.2815515655446004
Z_95 = 1.96
Z_99 = 2.5758293035489004


def _text_idx(read) -> int:
    value = read.get("text_idx", 0) if isinstance(read, Mapping) else 0
    if isinstance(value, bool) or not isinstance(value, int):
        try:
            value = int(value)
        except (TypeError, ValueError):
            return 0
    return value if value >= 0 else 0


def pair_correlation(bank, level, read_a, read_b) -> float:
    """Within-text: exact multi_item_adaptive correlation. Across texts: rho_item = 0."""
    if _text_idx(read_a) != _text_idx(read_b):
        judge_a, judge_b = read_a["judge"], read_b["judge"]
        if judge_a == judge_b:
            return 0.0
        return float(rho_b_for(int(level), read_a.get("family") or "", read_b.get("family") or ""))
    return mia.pair_correlation(bank, level, read_a, read_b)


def max_reads_for(bank, judges, n_texts=1) -> int:
    texts = int(n_texts) if isinstance(n_texts, int) and not isinstance(n_texts, bool) and n_texts >= 1 else 1
    return texts * mia.max_reads_for(bank, judges)


def candidate_triples(bank, judges, used_triples, n_texts) -> list:
    used = set(tuple(row) for row in (used_triples or []))
    triples = []
    texts = int(n_texts) if isinstance(n_texts, int) and n_texts >= 1 else 1
    for text_idx in range(texts):
        for item in bank.get("items") or []:
            for judge in judges:
                key = (text_idx, item["item_id"], judge)
                if key not in used:
                    triples.append(key)
    return triples


def prepare_reads(bank, level, raw_reads, seats) -> list:
    mia.check_read_bank(bank, raw_reads)
    items = mia._item_map(bank)
    prepared = []
    for raw in raw_reads:
        item = items.get(raw["item_id"])
        seat = seats.get(raw["judge"])
        if item is None or seat is None:
            continue
        prepared.append({
            "text_idx": _text_idx(raw),
            "item_id": raw["item_id"],
            "judge": raw["judge"],
            "category": int(raw["category"]),
            "family": seat.family_group,
            "thresholds": mia.item_judge_thresholds(seat.steps, seat.severity, item["delta_i"]),
            "delta_i": item["delta_i"],
        })
    return prepared


def read_covariance(bank, level, reads, infos) -> list:
    n = len(reads)
    sigma = [[0.0] * n for _ in range(n)]
    ses = []
    for info in infos:
        ses.append(1.0 / math.sqrt(info) if info > 0.0 else 1e6)
    for i in range(n):
        sigma[i][i] = ses[i] * ses[i]
        for j in range(i + 1, n):
            rho = pair_correlation(bank, level, reads[i], reads[j])
            cov = rho * ses[i] * ses[j]
            sigma[i][j] = cov
            sigma[j][i] = cov
    return sigma


def honest_variance(bank, level, reads, theta, seats, rho_cal_by_level=None) -> dict:
    infos = [mia.fisher_information(theta, read["thresholds"]) for read in reads]
    total = math.fsum(infos)
    if total <= 0.0:
        return {
            "var_engine": float("inf"),
            "var_judge_cal": 0.0,
            "var_item_cal": 0.0,
            "se_independence": float("inf"),
            "se_target": float("inf"),
            "infos": infos,
            "k_eff": 0.0,
        }
    engine_num = math.fsum(infos)
    for i, read_i in enumerate(reads):
        for j, read_j in enumerate(reads):
            if i == j:
                continue
            rho = pair_correlation(bank, level, read_i, read_j)
            engine_num += rho * math.sqrt(max(infos[i], 0.0) * max(infos[j], 0.0))
    var_engine = engine_num / (total * total)

    by_judge = {}
    for read, info in zip(reads, infos):
        by_judge.setdefault(read["judge"], 0.0)
        by_judge[read["judge"]] += info
    var_judge = 0.0
    judges = list(by_judge)
    for judge in judges:
        seat = seats[judge]
        w = by_judge[judge] / total
        se_l = float(seat.severity_se or 0.0)
        var_judge += (w * se_l) ** 2
    rho_cal = None
    if rho_cal_by_level and str(level) in {str(k) for k in rho_cal_by_level}:
        rho_cal = float(rho_cal_by_level.get(str(level), rho_cal_by_level.get(level)))
    elif rho_cal_by_level and level in rho_cal_by_level:
        rho_cal = float(rho_cal_by_level[level])
    for a_i, ja in enumerate(judges):
        for jb in judges[a_i + 1:]:
            if seats[ja].role == "FIXED_ROW" or seats[jb].role == "FIXED_ROW":
                continue
            if rho_cal is None:
                continue
            wa, wb = by_judge[ja] / total, by_judge[jb] / total
            var_judge += 2.0 * rho_cal * wa * wb * float(seats[ja].severity_se or 0.0) * float(seats[jb].severity_se or 0.0)

    by_item = {}
    se_delta = {}
    items = {item["item_id"]: item for item in (bank.get("items") or [])}
    for read, info in zip(reads, infos):
        by_item.setdefault(read["item_id"], 0.0)
        by_item[read["item_id"]] += info
        item = items.get(read["item_id"]) or {}
        se_delta[read["item_id"]] = 0.0 if item.get("se_delta_i") is None else float(item["se_delta_i"])
    var_item = 0.0
    if not bank.get("uncalibrated"):
        for item_id, info in by_item.items():
            u = info / total
            var_item += (u * se_delta.get(item_id, 0.0)) ** 2

    se_ind_engine = 1.0 / math.sqrt(total)
    widen = 0.0
    for judge in judges:
        w = by_judge[judge] / total
        widen += (w * float(seats[judge].severity_se or 0.0)) ** 2
    se_independence = math.sqrt(se_ind_engine ** 2 + widen)
    se_target = max(math.sqrt(max(var_engine + var_judge + var_item, 0.0)), se_independence)
    rho = float(bank.get("rho_item_within_text") or 0.15)
    return {
        "var_engine": var_engine,
        "var_judge_cal": var_judge,
        "var_item_cal": var_item,
        "se_independence": se_independence,
        "se_target": se_target,
        "infos": infos,
        "k_eff": mia.effective_n(len(reads), rho),
        "sigma": read_covariance(bank, level, reads, infos),
    }


def _plain_reads(raw_reads):
    return [
        {"item_id": raw["item_id"], "judge": raw["judge"], "category": raw["category"]}
        for raw in raw_reads
    ]


def _ci_pair(theta, se, z):
    if theta is None or se is None:
        return None
    return (float(theta) - float(z) * float(se), float(theta) + float(z) * float(se))


def _sqrt_or_none(value):
    if value is None:
        return None
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    if not math.isfinite(value) or value < 0.0:
        return None
    return math.sqrt(value)


def _n_texts_of(raw_reads, n_texts):
    if isinstance(n_texts, int) and not isinstance(n_texts, bool) and n_texts >= 1:
        return n_texts
    if not raw_reads:
        return 1
    return max(_text_idx(raw) for raw in raw_reads) + 1


def _between_text_sd(locations):
    vals = [float(v) for v in locations if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)]
    if len(vals) < 2:
        return None
    mean = math.fsum(vals) / float(len(vals))
    var = math.fsum((v - mean) ** 2 for v in vals) / float(len(vals) - 1)
    return math.sqrt(max(var, 0.0))


def _per_text_summaries(bank, level, raw_reads, seats, rho_cal_by_level, cuts, n_texts):
    grouped = {idx: [] for idx in range(n_texts)}
    for raw in raw_reads:
        idx = _text_idx(raw)
        if idx not in grouped:
            grouped[idx] = []
        grouped[idx].append({
            "item_id": raw["item_id"],
            "judge": raw["judge"],
            "category": raw["category"],
        })
    rows = []
    for idx in range(max(n_texts, (max(grouped) + 1) if grouped else 1)):
        chunk = grouped.get(idx) or []
        if not chunk:
            rows.append({
                "text_idx": idx,
                "theta_t": None,
                "se_engine_t": None,
                "n_reads": 0,
            })
            continue
        scored = mia.score_reads(bank, level, chunk, seats, rho_cal_by_level, cuts)
        se_engine = _sqrt_or_none(scored.get("var_engine"))
        rows.append({
            "text_idx": idx,
            "theta_t": scored.get("location") if scored.get("location") is not None else scored.get("selection_theta"),
            "se_engine_t": se_engine,
            "n_reads": scored.get("n_reads") or len(chunk),
        })
    return rows


def _finite_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _capability_unavailable(reason, **extra):
    out = {
        "available": False,
        "reason": reason,
        "lsl": extra.get("lsl"),
        "target": extra.get("target"),
        "n_scored_texts": extra.get("n_scored_texts", 0),
        "theta_bar": extra.get("theta_bar"),
        "s_between": extra.get("s_between"),
        "s_total": extra.get("s_total"),
        "tau": extra.get("tau"),
        "cpl": None,
        "cpl_measurement_adjusted": None,
        "cpm": None,
        "cpm_lower": None,
        "taguchi_shortfall_loss": extra.get("taguchi_shortfall_loss"),
        "se_cpl": None,
        "cpl_ci_95": None,
        "note": (
            "Capability indices stay continuous. They are not a pass/fail gate "
            "and they are not a credential."
        ),
    }
    return out


def compute_capability(per_text, lsl=None, target=None) -> dict:
    """One-sided lower Taguchi capability for a larger-is-better MHC portfolio.

    Uses per-text locations. Never returns a binary pass/fail or a certification.
    """
    rows = []
    for row in per_text or []:
        theta = row.get("theta_t") if isinstance(row, Mapping) else None
        if not _finite_number(theta):
            continue
        se = row.get("se_engine_t") if isinstance(row, Mapping) else None
        rows.append((float(theta), float(se) if _finite_number(se) else 0.0))
    n = len(rows)
    lsl_value = float(lsl) if _finite_number(lsl) else None
    target_value = float(target) if _finite_number(target) else lsl_value
    if lsl_value is None:
        return _capability_unavailable(
            "Needs a business goal lower limit and at least 2 scored texts.",
            n_scored_texts=n,
        )
    if n < 2:
        return _capability_unavailable(
            "Needs a business goal lower limit and at least 2 scored texts.",
            lsl=lsl_value,
            target=target_value,
            n_scored_texts=n,
        )
    thetas = [theta for theta, _se in rows]
    theta_bar = math.fsum(thetas) / float(n)
    s_between = math.sqrt(math.fsum((theta - theta_bar) ** 2 for theta in thetas) / float(n - 1))
    mean_se2 = math.fsum(se * se for _theta, se in rows) / float(n)
    s_total = math.sqrt(s_between ** 2 + mean_se2)
    tau = math.sqrt(s_between ** 2 + (theta_bar - target_value) ** 2)
    loss = math.fsum(max(0.0, lsl_value - theta) ** 2 for theta in thetas) / float(n)
    if s_between <= 0.0:
        return _capability_unavailable(
            "Between-text dispersion is zero, so Cpl is undefined.",
            lsl=lsl_value,
            target=target_value,
            n_scored_texts=n,
            theta_bar=theta_bar,
            s_between=0.0,
            s_total=s_total,
            tau=tau,
            taguchi_shortfall_loss=loss,
        )
    cpl = (theta_bar - lsl_value) / (3.0 * s_between)
    cpl_adj = (theta_bar - lsl_value) / (3.0 * s_total) if s_total > 0.0 else None
    cpm = (theta_bar - lsl_value) / (3.0 * tau) if tau > 0.0 else None
    se_cpl = math.sqrt(1.0 / (9.0 * n) + (cpl ** 2) / (2.0 * (n - 1)))
    return {
        "available": True,
        "reason": None,
        "lsl": lsl_value,
        "target": target_value,
        "n_scored_texts": n,
        "theta_bar": theta_bar,
        "s_between": s_between,
        "s_total": s_total,
        "tau": tau,
        "cpl": cpl,
        "cpl_measurement_adjusted": cpl_adj,
        "cpm": cpm,
        "cpm_lower": cpm,
        "taguchi_shortfall_loss": loss,
        "se_cpl": se_cpl,
        "cpl_ci_95": (cpl - Z_95 * se_cpl, cpl + Z_95 * se_cpl),
        "note": (
            "Capability indices stay continuous. They are not a pass/fail gate "
            "and they are not a credential."
        ),
    }


def _decorate(doc, per_text, n_texts, lsl=None, target=None):
    theta = doc.get("location")
    se = doc.get("se") if doc.get("se") is not None else doc.get("se_target")
    scored_locations = [row.get("theta_t") for row in per_text if row.get("n_reads")]
    out = dict(doc)
    out["theta_hat"] = theta
    out["n_texts"] = n_texts
    out["se_engine"] = _sqrt_or_none(doc.get("var_engine"))
    out["se_judge_cal"] = _sqrt_or_none(doc.get("var_judge_cal"))
    out["se_item_cal"] = _sqrt_or_none(doc.get("var_item_cal"))
    out["ci_80"] = _ci_pair(theta, se, Z_80)
    out["ci_95"] = _ci_pair(theta, se, Z_95)
    out["ci_99"] = _ci_pair(theta, se, Z_99)
    out["per_text"] = per_text
    out["between_text_sd"] = _between_text_sd(scored_locations) if n_texts >= 2 else None
    out["scoring_mode"] = "portfolio" if n_texts > 1 else "multi_item"
    out["capability"] = compute_capability(per_text, lsl=lsl, target=target)
    return out


def score_portfolio(bank, level, raw_reads, seats, rho_cal_by_level=None, cuts=None, n_texts=None,
                    lsl=None, target=None) -> dict:
    texts = _n_texts_of(raw_reads, n_texts)
    per_text = _per_text_summaries(bank, level, raw_reads, seats, rho_cal_by_level, cuts, texts)
    if texts == 1:
        doc = mia.score_reads(bank, level, _plain_reads(raw_reads), seats, rho_cal_by_level, cuts)
        return attach_boundary_se_r5(
            _decorate(doc, per_text, 1, lsl=lsl, target=target),
            level=level,
        )

    reads = prepare_reads(bank, level, raw_reads, seats)
    if not reads:
        empty = {"scored": False, "location": None, "se": None, "reason": "NO_SCOREABLE_READS"}
        return attach_boundary_se_r5(
            _decorate(empty, per_text, texts, lsl=lsl, target=target),
            level=level,
        )
    interior = mia.has_interior(reads)
    warm = (len(reads) <= 2) or mia.all_extreme(reads) or not interior
    eap = mia.eap_theta(reads, rho_item=float(bank.get("rho_item_within_text") or 0.15))
    reported = None
    selection_theta = eap["theta"]
    estimator = "eap_warm_start"
    flag = None
    if interior and not mia.all_extreme(reads):
        mle = mia.mle_theta(reads)
        flag = mle["flag"]
        grid_lo, grid_hi = mia.GRID[0], mia.GRID[1]
        if flag == "mle_prior_mode" or mle["theta"] <= grid_lo or mle["theta"] >= grid_hi:
            failed = {
                "scored": False,
                "location": None,
                "se": None,
                "reason": "OUT_OF_GRID",
                "estimator": "mle",
                "flag": flag,
                "selection_theta": eap["theta"],
                "eap": eap,
            }
            return attach_boundary_se_r5(
                _decorate(failed, per_text, texts, lsl=lsl, target=target),
                level=level,
            )
        reported = mle["theta"]
        selection_theta = mle["theta"]
        estimator = "mle"
    elif mia.all_extreme(reads) and len(reads) > 2:
        failed = {
            "scored": False,
            "location": None,
            "se": None,
            "reason": "OUT_OF_GRID",
            "estimator": "mle_prior_mode",
            "flag": "mle_prior_mode",
            "selection_theta": eap["theta"],
            "eap": eap,
        }
        return attach_boundary_se_r5(
            _decorate(failed, per_text, texts, lsl=lsl, target=target),
            level=level,
        )
    theta_for_se = reported if reported is not None else eap["theta"]
    var = honest_variance(bank, level, reads, theta_for_se, seats, rho_cal_by_level)
    estimates = []
    for read in reads:
        local = mia.eap_theta([read], rho_item=0.0)
        estimates.append(local["theta"])
    gls = mia.gls_pool(estimates, var["sigma"]) if len(estimates) >= 1 else None
    se_target = var["se_target"]
    boundary = mia.nearest_boundary(theta_for_se, cuts)
    se_combined = None
    p_exceed = None
    ci_clears = None
    if boundary and boundary.get("cut_se") is not None and reported is not None:
        se_combined = math.sqrt(se_target ** 2 + float(boundary["cut_se"]) ** 2)
        p_exceed = mia.exceedance_probability(reported, se_combined, boundary["cut"])
        ci_clears = abs(reported - float(boundary["cut"])) > Z_95 * se_combined
    doc = {
        "scored": reported is not None,
        "location": reported,
        "se": se_target if reported is not None else None,
        "se_target": se_target,
        "se_combined": se_combined,
        "selection_theta": selection_theta,
        "estimator": estimator,
        "warm_start": warm and estimator != "mle",
        "eap": eap,
        "flag": flag,
        "var_engine": var["var_engine"],
        "var_judge_cal": var["var_judge_cal"],
        "var_item_cal": var["var_item_cal"],
        "se_independence": var["se_independence"],
        "k_eff": var["k_eff"],
        "gls": gls,
        "boundary": boundary,
        "p_theta_gt_cut": p_exceed,
        "ci_clears_boundary": ci_clears,
        "n_reads": len(reads),
        "reason": None if reported is not None else "WARM_START_ONLY",
    }
    return attach_boundary_se_r5(
        _decorate(doc, per_text, texts, lsl=lsl, target=target),
        level=level,
    )


def _cold_start_item(bank, target_level=10):
    items = list(bank.get("items") or [])
    d1 = [it for it in items if str(it.get("dimension") or "").startswith("D1")]
    pool = d1 or items
    target = LEVEL_MIDPOINT_DELTA.get(int(target_level), LEVEL_MIDPOINT_DELTA[10])
    pool.sort(key=lambda it: (abs(float(it["delta_i"]) - target), it["item_id"]))
    return pool[0]


def select_next_triple(bank, level, judges, seats, used_triples, reads, *, n_texts=1,
                       target_level=10, judge_meta=None, costs=None) -> Optional[tuple]:
    unused = candidate_triples(bank, judges, used_triples, n_texts)
    unused = mia.prefer_disjoint_pairs(bank, unused, reads, triples=True)
    if not unused:
        return None
    meta = judge_meta or {}
    texts = int(n_texts) if isinstance(n_texts, int) and n_texts >= 1 else 1
    if not reads:
        item = _cold_start_item(bank, target_level)
        ranked = sorted(
            judges,
            key=lambda j: (
                -(meta.get(j, {}).get("mcpk") if isinstance(meta.get(j, {}).get("mcpk"), (int, float)) else -1e9),
                meta.get(j, {}).get("seat_se") if isinstance(meta.get(j, {}).get("seat_se"), (int, float)) else 1e9,
                j,
            ),
        )
        for judge in ranked:
            key = (0, item["item_id"], judge)
            if key in unused:
                return key
        return unused[0]

    current = score_portfolio(bank, level, reads, seats, n_texts=texts)
    theta = current.get("selection_theta")
    if theta is None:
        theta = 0.0
    base_var = current.get("se_target")
    base_var = (base_var ** 2) if isinstance(base_var, (int, float)) and math.isfinite(base_var) else 1e9
    counts = [0] * texts
    for raw in reads:
        idx = _text_idx(raw)
        if 0 <= idx < texts:
            counts[idx] += 1
    items = mia._item_map(bank)
    scored = []
    prepared = prepare_reads(bank, level, reads, seats)
    for text_idx, item_id, judge in unused:
        seat = seats[judge]
        item = items[item_id]
        trial_reads = prepared + [{
            "text_idx": text_idx,
            "item_id": item_id,
            "judge": judge,
            "category": 4,
            "family": seat.family_group,
            "thresholds": mia.item_judge_thresholds(seat.steps, seat.severity, item["delta_i"]),
            "delta_i": item["delta_i"],
        }]
        var = honest_variance(bank, level, trial_reads, theta, seats)
        new_var = var["se_target"] ** 2 if math.isfinite(var["se_target"]) else 1e9
        gain = base_var - new_var
        scored.append((gain, counts[text_idx], text_idx, item_id, judge))
    best = max(row[0] for row in scored)
    close = [row for row in scored if row[0] >= best - 0.05 * abs(best) - 1e-15]

    def tie_key(row):
        _gain, n_on_text, text_idx, item_id, judge = row
        mcpk = meta.get(judge, {}).get("mcpk")
        mcpk = mcpk if isinstance(mcpk, (int, float)) else -1e9
        cost = None
        if isinstance(costs, Mapping):
            cost = costs.get(judge)
        cost = cost if isinstance(cost, (int, float)) else 1e9
        return (n_on_text, -mcpk, cost, text_idx, item_id, judge)

    close.sort(key=tie_key)
    chosen = close[0]
    return (chosen[2], chosen[3], chosen[4])


def clamp_active_rho(rho) -> float:
    """Negative active-task correlations clamp to 0 so variance never goes negative."""
    if not _finite_number(rho):
        return 0.0
    value = float(rho)
    return 0.0 if value < 0.0 else value


def active_pack_as_bank(pack) -> dict:
    items = []
    for task in pack.get("tasks") or []:
        items.append({
            "item_id": task["task_id"],
            "task_id": task["task_id"],
            "target_level": task["target_level"],
            "dimension": task.get("family"),
            "delta_i": float(task["delta_i"]),
            "se_delta_i": float(task["se_delta_i"]),
            "infit_mnsq": task.get("infit_mnsq"),
            "outfit_mnsq": task.get("outfit_mnsq"),
            "discrimination_r": task.get("discrimination_r"),
        })
    clamped_matrix = {}
    for key, value in (pack.get("rho_item_matrix") or {}).items():
        clamped_matrix[key] = clamp_active_rho(value)
    return {
        "schema": pack.get("schema"),
        "scale_id": pack.get("scale_id"),
        "items": items,
        "item_count": len(items),
        "rho_item_within_text": clamp_active_rho(pack.get("rho_item_within_judge")),
        "rho_item_within_judge": pack.get("rho_item_within_judge"),
        "rho_item_cross_judge": clamp_active_rho(pack.get("rho_item_cross_judge")),
        "rho_item_matrix": clamped_matrix,
        "k_eff": pack.get("k_eff"),
        "uncalibrated": False,
    }


def _active_task_id(read) -> str:
    if not isinstance(read, Mapping):
        return ""
    value = read.get("task_id") or read.get("item_id") or ""
    return str(value)


def active_pair_correlation(pack, read_a, read_b) -> float:
    """Same-task judge dependence stays; cross-task rho is independent after clamping negatives to 0."""
    task_a, judge_a = _active_task_id(read_a), read_a["judge"]
    task_b, judge_b = _active_task_id(read_b), read_b["judge"]
    if task_a == task_b and judge_a == judge_b:
        return float(mia.RHO_W_REPEAT_CALLS)
    if task_a != task_b:
        # Active tasks are independent. Pack and matrix values at or below 0 clamp to 0.
        return 0.0
    rho_b = rho_b_for(
        int(read_a.get("target_level") or read_b.get("target_level") or 10),
        read_a.get("family") or "",
        read_b.get("family") or "",
    )
    rho_cross = clamp_active_rho(pack.get("rho_item_cross_judge") if isinstance(pack, Mapping) else 0.0)
    return max(float(rho_b), float(rho_cross))


def _seat_for_task(data, judge, level, fallback_level=None):
    if data is None:
        return None
    seat = data.seats.get((judge, int(level)))
    if seat is not None:
        return seat
    if fallback_level is not None:
        seat = data.seats.get((judge, int(fallback_level)))
        if seat is not None:
            return seat
    for (name, _lv), candidate in data.seats.items():
        if name == judge:
            return candidate
    return None


def prepare_active_reads(pack, raw_reads, seats_by_level, fallback_level=None) -> list:
    tasks = {task["task_id"]: task for task in pack.get("tasks") or []}
    prepared = []
    for raw in raw_reads or []:
        task_id = _active_task_id(raw)
        task = tasks.get(task_id)
        if task is None:
            continue
        judge = raw.get("judge")
        level = int(task["target_level"])
        seats = seats_by_level.get(level) or {}
        seat = seats.get(judge)
        if seat is None and fallback_level is not None:
            seat = (seats_by_level.get(int(fallback_level)) or {}).get(judge)
        if seat is None:
            continue
        category = raw.get("category")
        if isinstance(category, bool) or not isinstance(category, int) or category < 0 or category > 8:
            continue
        prepared.append({
            "task_id": task_id,
            "item_id": task_id,
            "judge": judge,
            "category": int(category),
            "family": seat.family_group,
            "target_level": level,
            "thresholds": mia.item_judge_thresholds(seat.steps, seat.severity, task["delta_i"]),
            "delta_i": float(task["delta_i"]),
            "se_delta_i": float(task["se_delta_i"]),
            "seat": seat,
        })
    return prepared


def active_honest_variance(pack, reads, theta, rho_cal_by_level=None) -> dict:
    infos = [mia.fisher_information(theta, read["thresholds"]) for read in reads]
    total = math.fsum(infos)
    if total <= 0.0:
        return {
            "var_engine": float("inf"),
            "var_judge_cal": 0.0,
            "var_item_cal": 0.0,
            "se_independence": float("inf"),
            "se_target": float("inf"),
            "infos": infos,
            "k_eff": 0.0,
        }
    engine_num = math.fsum(infos)
    for i, read_i in enumerate(reads):
        for j, read_j in enumerate(reads):
            if i == j:
                continue
            rho = active_pair_correlation(pack, read_i, read_j)
            engine_num += rho * math.sqrt(max(infos[i], 0.0) * max(infos[j], 0.0))
    var_engine = engine_num / (total * total)
    if var_engine < 0.0:
        var_engine = 0.0

    by_judge = {}
    seats = {}
    for read, info in zip(reads, infos):
        by_judge.setdefault(read["judge"], 0.0)
        by_judge[read["judge"]] += info
        seats[read["judge"]] = read["seat"]
    var_judge = 0.0
    judges = list(by_judge)
    for judge in judges:
        seat = seats[judge]
        w = by_judge[judge] / total
        se_l = float(seat.severity_se or 0.0)
        var_judge += (w * se_l) ** 2
    rho_cal = None
    levels = {int(read["target_level"]) for read in reads}
    level_key = str(sorted(levels)[0]) if levels else None
    if rho_cal_by_level and level_key is not None:
        if level_key in {str(k) for k in rho_cal_by_level}:
            rho_cal = float(rho_cal_by_level.get(level_key, rho_cal_by_level.get(int(level_key))))
        elif int(level_key) in rho_cal_by_level:
            rho_cal = float(rho_cal_by_level[int(level_key)])
    for a_i, ja in enumerate(judges):
        for jb in judges[a_i + 1:]:
            if seats[ja].role == "FIXED_ROW" or seats[jb].role == "FIXED_ROW":
                continue
            if rho_cal is None:
                continue
            wa, wb = by_judge[ja] / total, by_judge[jb] / total
            var_judge += 2.0 * rho_cal * wa * wb * float(seats[ja].severity_se or 0.0) * float(seats[jb].severity_se or 0.0)

    by_item = {}
    se_delta = {}
    for read, info in zip(reads, infos):
        by_item.setdefault(read["task_id"], 0.0)
        by_item[read["task_id"]] += info
        se_delta[read["task_id"]] = float(read.get("se_delta_i") or 0.0)
    var_item = 0.0
    for item_id, info in by_item.items():
        u = info / total
        var_item += (u * se_delta.get(item_id, 0.0)) ** 2

    se_ind_engine = 1.0 / math.sqrt(total)
    widen = 0.0
    for judge in judges:
        w = by_judge[judge] / total
        widen += (w * float(seats[judge].severity_se or 0.0)) ** 2
    se_independence = math.sqrt(se_ind_engine ** 2 + widen)
    se_target = max(math.sqrt(max(var_engine + var_judge + var_item, 0.0)), se_independence)
    n_tasks = len({read["task_id"] for read in reads})
    return {
        "var_engine": var_engine,
        "var_judge_cal": var_judge,
        "var_item_cal": var_item,
        "se_independence": se_independence,
        "se_target": se_target,
        "infos": infos,
        "k_eff": float(n_tasks) if n_tasks else 0.0,
    }


def _score_active_reads(pack, reads, rho_cal_by_level=None, cuts=None) -> dict:
    if not reads:
        return {"scored": False, "location": None, "se": None, "reason": "NO_SCOREABLE_READS"}
    interior = mia.has_interior(reads)
    warm = (len(reads) <= 2) or mia.all_extreme(reads) or not interior
    rho_within = clamp_active_rho(pack.get("rho_item_within_judge"))
    eap = mia.eap_theta(reads, rho_item=rho_within)
    reported = None
    selection_theta = eap["theta"]
    estimator = "eap_warm_start"
    flag = None
    if interior and not mia.all_extreme(reads):
        mle = mia.mle_theta(reads)
        flag = mle["flag"]
        grid_lo, grid_hi = mia.GRID[0], mia.GRID[1]
        if flag == "mle_prior_mode" or mle["theta"] <= grid_lo or mle["theta"] >= grid_hi:
            failed = {
                "scored": False,
                "location": None,
                "se": None,
                "reason": "OUT_OF_GRID",
                "estimator": "mle",
                "flag": flag,
                "selection_theta": eap["theta"],
                "eap": eap,
            }
            return failed
        reported = mle["theta"]
        selection_theta = mle["theta"]
        estimator = "mle"
    elif mia.all_extreme(reads) and len(reads) > 2:
        return {
            "scored": False,
            "location": None,
            "se": None,
            "reason": "OUT_OF_GRID",
            "estimator": "mle_prior_mode",
            "flag": "mle_prior_mode",
            "selection_theta": eap["theta"],
            "eap": eap,
        }
    theta_for_se = reported if reported is not None else eap["theta"]
    var = active_honest_variance(pack, reads, theta_for_se, rho_cal_by_level)
    se_target = var["se_target"]
    boundary = mia.nearest_boundary(theta_for_se, cuts)
    se_combined = None
    p_exceed = None
    ci_clears = None
    location_for_ci = reported if reported is not None else selection_theta
    if boundary and boundary.get("cut_se") is not None and location_for_ci is not None:
        se_combined = math.sqrt(se_target ** 2 + float(boundary["cut_se"]) ** 2)
        p_exceed = mia.exceedance_probability(location_for_ci, se_combined, boundary["cut"])
        ci_clears = abs(location_for_ci - float(boundary["cut"])) > Z_95 * se_combined
    return {
        "scored": reported is not None or selection_theta is not None,
        "location": reported if reported is not None else selection_theta,
        "se": se_target,
        "se_target": se_target,
        "se_combined": se_combined,
        "selection_theta": selection_theta,
        "estimator": estimator,
        "warm_start": warm and estimator != "mle",
        "eap": eap,
        "flag": flag,
        "var_engine": var["var_engine"],
        "var_judge_cal": var["var_judge_cal"],
        "var_item_cal": var["var_item_cal"],
        "se_independence": var["se_independence"],
        "k_eff": var["k_eff"],
        "boundary": boundary,
        "p_theta_gt_cut": p_exceed,
        "ci_clears_boundary": ci_clears,
        "n_reads": len(reads),
        "reason": None if (reported is not None or selection_theta is not None) else "WARM_START_ONLY",
        "reported_mle": reported is not None,
    }


def _seats_by_level(data, judges, levels):
    out = {}
    for level in levels:
        row = {}
        for judge in judges:
            seat = _seat_for_task(data, judge, level)
            if seat is not None:
                row[judge] = seat
        out[int(level)] = row
    return out


def _per_task_summaries(pack, prepared, rho_cal_by_level, cuts):
    grouped = {}
    for read in prepared:
        grouped.setdefault(read["task_id"], []).append(read)
    rows = []
    for task in pack.get("tasks") or []:
        chunk = grouped.get(task["task_id"]) or []
        if not chunk:
            rows.append({
                "task_id": task["task_id"],
                "text_idx": len(rows),
                "theta_t": None,
                "se_engine_t": None,
                "n_reads": 0,
                "target_level": task["target_level"],
            })
            continue
        scored = _score_active_reads(pack, chunk, rho_cal_by_level, cuts)
        theta = scored.get("location")
        if theta is None:
            theta = scored.get("selection_theta")
        rows.append({
            "task_id": task["task_id"],
            "text_idx": len(rows),
            "theta_t": theta,
            "se_engine_t": _sqrt_or_none(scored.get("var_engine")),
            "n_reads": scored.get("n_reads") or len(chunk),
            "target_level": task["target_level"],
            "delta_i": task["delta_i"],
            "se_delta_i": task["se_delta_i"],
        })
    return rows


def score_active_portfolio(pack, raw_reads, seats_by_level=None, data=None, judges=None,
                           rho_cal_by_level=None, cuts=None, lsl=None, target=None,
                           fallback_level=None) -> dict:
    """Pool active-task ratings with independent tasks and Taguchi capability.

    Partial sets of the active tasks are allowed. Capability activates at >= 2 scored
    tasks when a business-goal LSL is supplied. Indices stay continuous.
    """
    tasks = list(pack.get("tasks") or [])
    levels = sorted({int(task["target_level"]) for task in tasks})
    if seats_by_level is None:
        judge_ids = list(judges or [])
        if not judge_ids:
            judge_ids = sorted({raw.get("judge") for raw in (raw_reads or []) if raw.get("judge")})
        if data is None:
            from aim.deploy.pack_select import load_seat_data
            data = load_seat_data()
        seats_by_level = _seats_by_level(data, judge_ids, levels)
        if rho_cal_by_level is None:
            rho_cal_by_level = data.rho_cal_by_level
    prepared = prepare_active_reads(pack, raw_reads, seats_by_level, fallback_level=fallback_level)
    per_task = _per_task_summaries(pack, prepared, rho_cal_by_level, cuts)
    scored_rows = [row for row in per_task if row.get("n_reads")]
    capability_rows = [
        {"text_idx": row["text_idx"], "theta_t": row["theta_t"], "se_engine_t": row["se_engine_t"], "n_reads": row["n_reads"]}
        for row in scored_rows
        if _finite_number(row.get("theta_t"))
    ]
    if not prepared:
        empty = {
            "scored": False,
            "location": None,
            "theta_hat": None,
            "se": None,
            "reason": "NO_SCOREABLE_READS",
            "n_tasks": 0,
            "n_scored_tasks": 0,
            "per_task": per_task,
            "capability": compute_capability(capability_rows, lsl=lsl, target=target),
            "scale_id": pack.get("scale_id"),
            "pack_sha256": pack.get("sha256"),
        }
        return attach_boundary_se_r5(empty, level=fallback_level)
    pooled = _score_active_reads(pack, prepared, rho_cal_by_level, cuts)
    theta = pooled.get("location")
    se = pooled.get("se") if pooled.get("se") is not None else pooled.get("se_target")
    capability = compute_capability(capability_rows, lsl=lsl, target=target)
    if capability.get("available") is False and lsl is not None and len(capability_rows) < 2:
        capability = dict(capability)
        capability["reason"] = "Needs a business goal lower limit and at least 2 scored tasks."
    elif capability.get("available") is False and lsl is None:
        capability = dict(capability)
        capability["reason"] = "Needs a business goal lower limit and at least 2 scored tasks."
    out = dict(pooled)
    out["theta_hat"] = theta
    out["n_tasks"] = len(scored_rows)
    out["n_scored_tasks"] = len(capability_rows)
    out["se_engine"] = _sqrt_or_none(pooled.get("var_engine"))
    out["se_judge_cal"] = _sqrt_or_none(pooled.get("var_judge_cal"))
    out["se_item_cal"] = _sqrt_or_none(pooled.get("var_item_cal"))
    out["ci_80"] = _ci_pair(theta, se, Z_80)
    out["ci_95"] = _ci_pair(theta, se, Z_95)
    out["ci_99"] = _ci_pair(theta, se, Z_99)
    out["per_task"] = per_task
    out["between_task_sd"] = _between_text_sd([row.get("theta_t") for row in scored_rows]) if len(scored_rows) >= 2 else None
    out["scoring_mode"] = "active_portfolio"
    out["capability"] = capability
    out["scale_id"] = pack.get("scale_id")
    out["pack_sha256"] = pack.get("sha256")
    out["k_eff_pack"] = pack.get("k_eff")
    out["rho_item_within_judge"] = pack.get("rho_item_within_judge")
    out["rho_item_cross_judge"] = pack.get("rho_item_cross_judge")
    out["note"] = (
        "Active-task scores and Taguchi capability indices stay continuous. "
        "They are not a pass/fail gate and they are not a credential."
    )
    return attach_boundary_se_r5(out, level=fallback_level)


def ratings_from_responses(pack, responses, judges, provider, key="mock"):
    """Turn per-task performer responses into judge ratings. Offline mock providers only unless a live provider is supplied."""
    ratings = []
    tasks = task_order(pack)
    read_index = 0
    response_map = responses if isinstance(responses, Mapping) else {}
    for task in tasks:
        text = response_map.get(task["task_id"])
        if not isinstance(text, str) or not text.strip():
            continue
        for judge in judges:
            reply = provider.complete(judge=judge, text=text, key=key, read_index=read_index)
            read_index += 1
            category = None
            if isinstance(reply, str) and reply.strip().isdigit():
                value = int(reply.strip())
                if 0 <= value <= 8:
                    category = value
            if category is None:
                continue
            ratings.append({
                "task_id": task["task_id"],
                "judge": judge,
                "category": category,
            })
    return ratings


def task_order(pack):
    return list(pack.get("tasks") or [])


def parse_active_import(payload, pack) -> dict:
    """Parse JSON keyed by task_id into responses and optional ratings."""
    known = {task["task_id"] for task in pack.get("tasks") or []}
    responses = {}
    ratings = []
    if isinstance(payload, str):
        payload = json_loads_safe(payload)
    if not isinstance(payload, Mapping):
        raise ValueError("Active import must be a JSON object.")
    raw_responses = payload.get("responses") if isinstance(payload.get("responses"), Mapping) else payload
    if isinstance(raw_responses, Mapping):
        for key, value in raw_responses.items():
            if key in known and isinstance(value, str):
                responses[key] = value
            elif key in known and isinstance(value, Mapping) and isinstance(value.get("response"), str):
                responses[key] = value.get("response")
                for rating in value.get("ratings") or []:
                    if isinstance(rating, Mapping):
                        ratings.append({
                            "task_id": key,
                            "judge": rating.get("judge"),
                            "category": rating.get("category"),
                        })
    for rating in payload.get("ratings") or []:
        if isinstance(rating, Mapping) and rating.get("task_id") in known:
            ratings.append({
                "task_id": rating.get("task_id"),
                "judge": rating.get("judge"),
                "category": rating.get("category"),
            })
    return {"responses": responses, "ratings": ratings}


def json_loads_safe(text):
    import json
    return json.loads(text)
