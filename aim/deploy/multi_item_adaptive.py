# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Inverted adaptive items-by-judges theta updating.

PCM sign convention matches seat_scoring.py: POSITIVE_SEVERE judge severity,
POSITIVE_HARD item difficulty, centered steps tau_jm = s_jm - mean(s_j).
The reported location solves the weighted PCM score equation once an interior category
exists, with nonnegative minimum-variance weights evaluated at the Fisherian MLE. A weakly informative EAP warm start is used only to pick the next
(item, judge) pair. No network, clock, or key.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Mapping, Optional, Sequence

from aim.deploy.mhc_items import LEVEL_MIDPOINT_DELTA, load_item_bank
from aim.deploy.seat_scoring import (
    RHO_B_CROSS_FAMILY,
    RHO_B_SAME_FAMILY,
    RHO_W_REPEAT_CALLS,
    rho_b_for,
)

PRIOR_MEAN = 0.0
PRIOR_SD = 2.0
GRID = (-6.0, 6.0, 0.025)
Z_95 = 1.96
SEVERITY_SIGN = "POSITIVE_SEVERE"
DELTA_SIGN = "POSITIVE_HARD"


def _grid_nodes():
    lo, hi, by = GRID
    nodes = []
    x = lo
    while x <= hi + 1e-12:
        nodes.append(round(x, 10))
        x += by
    return nodes


def centered_steps(steps: Sequence[float]) -> tuple:
    mean = math.fsum(float(s) for s in steps) / float(len(steps))
    return tuple(float(s) - mean for s in steps)


def item_judge_thresholds(steps: Sequence[float], severity: float, delta_i: float) -> tuple:
    """t_ijk = (s_jk - mean(s_j)) + lambda_j + delta_i for k = 1..8."""
    tau = centered_steps(steps)
    return tuple(t + float(severity) + float(delta_i) for t in tau)


def pcm_category_probs(theta: float, thresholds: Sequence[float]) -> list:
    steps = [float(t) for t in thresholds]
    c = [0.0]
    running = 0.0
    for step in steps:
        running += float(theta) - step
        c.append(running)
    peak = max(c)
    exps = [math.exp(v - peak) for v in c]
    total = math.fsum(exps)
    return [v / total for v in exps]


def fisher_information(theta: float, thresholds: Sequence[float]) -> float:
    probs = pcm_category_probs(theta, thresholds)
    ek = math.fsum(k * p for k, p in enumerate(probs))
    ek2 = math.fsum((k * k) * p for k, p in enumerate(probs))
    return max(ek2 - ek * ek, 0.0)


def _phi(z: float) -> float:
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


def load_cut_table(root: Optional[Path] = None) -> dict:
    base = Path(__file__).resolve().parents[2] if root is None else Path(root)
    path = base / "data" / "cut_se_cert_r2.json"
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out = {}
    for key, row in (doc.get("ladder") or {}).items():
        if isinstance(row, Mapping) and isinstance(row.get("cut"), (int, float)):
            out[str(key)] = {
                "boundary": row.get("boundary"),
                "cut": float(row["cut"]),
                "cut_se": float(row["cut_se"]) if isinstance(row.get("cut_se"), (int, float)) else None,
                "status": row.get("status"),
            }
    return out


def nearest_boundary(theta: float, cuts: Optional[Mapping] = None) -> Optional[dict]:
    table = dict(cuts or load_cut_table())
    best = None
    for level, row in table.items():
        cut = row.get("cut")
        if not isinstance(cut, (int, float)):
            continue
        dist = abs(float(theta) - float(cut))
        if best is None or dist < best["distance"]:
            best = dict(row)
            best["level"] = int(level) if str(level).isdigit() else level
            best["distance"] = dist
    return best


def exceedance_probability(theta: float, se_combined: float, cut: float) -> Optional[float]:
    if se_combined is None or se_combined <= 0.0:
        return None
    return _phi((float(theta) - float(cut)) / float(se_combined))


def rho_item_for(bank: Mapping, item_a: str, item_b: str) -> float:
    if item_a == item_b:
        return 1.0
    matrix = bank.get("rho_item_matrix") if isinstance(bank, Mapping) else None
    if isinstance(matrix, Mapping):
        for key in ("%s|%s" % (item_a, item_b), "%s|%s" % (item_b, item_a)):
            if key in matrix:
                return float(matrix[key])
    rho = bank.get("rho_item_within_text") if isinstance(bank, Mapping) else None
    if isinstance(rho, (int, float)) and not isinstance(rho, bool):
        return float(rho)
    return 0.15


def pair_correlation(bank, level, read_a, read_b) -> float:
    item_a, judge_a = read_a["item_id"], read_a["judge"]
    item_b, judge_b = read_b["item_id"], read_b["judge"]
    if item_a == item_b and judge_a == judge_b:
        return RHO_W_REPEAT_CALLS
    pairwise = bank.get("pair_correlations_v3") if isinstance(bank, Mapping) else None
    if isinstance(pairwise, Mapping):
        key = "%s|%s" % (item_a, item_b)
        if judge_a == judge_b:
            return float(pairwise["within"][key])
        return float(pairwise["cross"][key])
    if judge_a == judge_b:
        return rho_item_for(bank, item_a, item_b)
    rho_b = rho_b_for(int(level), read_a.get("family") or "", read_b.get("family") or "")
    rho_cross = 0.0
    if isinstance(bank, Mapping) and isinstance(bank.get("rho_item_cross_judge"), (int, float)):
        rho_cross = float(bank.get("rho_item_cross_judge") or 0.0)
    return max(rho_b, rho_cross)


def effective_n(k: int, rho: float) -> float:
    if k <= 1:
        return float(max(k, 0))
    rho = min(max(float(rho), 0.0), 0.999)
    return float(k) / (1.0 + (k - 1) * rho)


def tempered_weight(k: int, rho: float) -> float:
    if k <= 0:
        return 1.0
    return effective_n(k, rho) / float(k)


def _loglik(theta, reads) -> float:
    total = 0.0
    for read in reads:
        probs = pcm_category_probs(theta, read["thresholds"])
        cat = int(read["category"])
        p = probs[cat] if 0 <= cat < len(probs) else 0.0
        total += math.log(max(p, 1e-300))
    return total


def eap_theta(reads, *, rho_item=0.15) -> dict:
    """Weakly informative EAP on N(0, 2^2) with tempered log-likelihood."""
    nodes = _grid_nodes()
    k = len(reads)
    weight = tempered_weight(k, rho_item)
    logs = []
    for theta in nodes:
        prior = -0.5 * ((theta - PRIOR_MEAN) / PRIOR_SD) ** 2
        logs.append(prior + weight * _loglik(theta, reads))
    peak = max(logs)
    masses = [math.exp(v - peak) for v in logs]
    z = math.fsum(masses)
    mean = math.fsum(t * m for t, m in zip(nodes, masses)) / z
    var = math.fsum(((t - mean) ** 2) * m for t, m in zip(nodes, masses)) / z
    return {"theta": mean, "se": math.sqrt(max(var, 0.0)), "estimator": "eap_warm_start", "w_eff": weight}


def has_interior(reads) -> bool:
    cats = [int(r["category"]) for r in reads]
    if not cats:
        return False
    if any(1 <= c <= 7 for c in cats):
        return True
    return len(set(cats)) > 1


def all_extreme(reads) -> bool:
    cats = [int(r["category"]) for r in reads]
    return bool(cats) and all(c in (0, 8) for c in cats) and len(set(cats)) == 1


def _stdlib_mle_theta_se(items_steps, categories, tol: float = 1e-10) -> tuple:
    """Same Fisherian MLE as the pinned engine, for a Python without NumPy.

    Newton-Raphson, then bisection, then the declared prior-mode flag. Only used
    when NumPy cannot be imported; the pinned engine remains the normal path.
    """
    from aim.deploy import engine_loader as loader
    loader.verify_file(loader.PINNED_DIR / "engine.py", loader.ENGINE_BLOB_SHA)
    loader.verify_file(loader.PINNED_DIR / "artifact.py", loader.ARTIFACT_PY_BLOB_SHA)
    if not categories:
        raise ValueError("no ratings to score")
    lo, hi = float(GRID[0]), float(GRID[1])

    def score(theta):
        total_s = 0.0
        total_i = 0.0
        for steps, cat in zip(items_steps, categories):
            probs = pcm_category_probs(theta, steps)
            ek = sum(float(k) * prob for k, prob in enumerate(probs))
            ek2 = sum(float(k) * float(k) * prob for k, prob in enumerate(probs))
            total_s += float(cat) - ek
            total_i += max(ek2 - ek * ek, 0.0)
        return total_s, total_i

    def se_of(info):
        return 1.0 / math.sqrt(info) if info > 0.0 else float("inf")

    th = 0.0
    converged = False
    for _ in range(100):
        sc, info = score(th)
        if info <= 0.0:
            break
        step = sc / info
        th_new = min(max(th + step, lo), hi)
        if abs(step) < tol and lo < th_new < hi:
            th = th_new
            converged = True
            break
        if th_new == th:
            break
        th = th_new
    if converged:
        sc, info = score(th)
        if abs(sc) < 1e-6 and info > 0.0:
            return th, 1.0 / math.sqrt(info), "mle"

    s_lo, _ = score(lo)
    s_hi, _ = score(hi)
    if s_lo == 0.0:
        return lo, se_of(score(lo)[1]), "mle_bisection"
    if s_hi == 0.0:
        return hi, se_of(score(hi)[1]), "mle_bisection"
    if s_lo * s_hi < 0:
        a, b = lo, hi
        for _ in range(200):
            m = 0.5 * (a + b)
            s_m, _ = score(m)
            if abs(s_m) < tol or (b - a) < tol:
                break
            if s_lo * s_m <= 0:
                b, s_hi = m, s_m
            else:
                a, s_lo = m, s_m
        th = 0.5 * (a + b)
        return th, se_of(score(th)[1]), "mle_bisection"
    return 0.0, se_of(score(0.0)[1]), "mle_prior_mode"


def mle_theta(reads) -> dict:
    triples = [(read["thresholds"], int(read["category"]), 0.0) for read in reads]
    try:
        from aim.deploy import severity
    except ModuleNotFoundError as exc:
        if exc.name != "numpy":
            raise
        theta, se, flag = _stdlib_mle_theta_se(
            [tuple(float(t) - lam for t in steps) for steps, _cat, lam in triples],
            [cat for _steps, cat, _lam in triples],
        )
    else:
        theta, se, flag = severity.estimate_theta(triples)
    return {"theta": float(theta), "se": float(se), "flag": flag, "estimator": "mle"}


def _invert_matrix(matrix):
    n = len(matrix)
    aug = [list(row) + [1.0 if i == j else 0.0 for j in range(n)] for i, row in enumerate(matrix)]
    for col in range(n):
        pivot = col
        for row in range(col + 1, n):
            if abs(aug[row][col]) > abs(aug[pivot][col]):
                pivot = row
        if abs(aug[pivot][col]) < 1e-15:
            return None
        aug[col], aug[pivot] = aug[pivot], aug[col]
        scale = aug[col][col]
        aug[col] = [v / scale for v in aug[col]]
        for row in range(n):
            if row == col:
                continue
            factor = aug[row][col]
            aug[row] = [a - factor * b for a, b in zip(aug[row], aug[col])]
    return [row[n:] for row in aug]


def gls_pool(estimates, sigma):
    """GLS weights w* = (Sigma^-1 1) / (1^T Sigma^-1 1)."""
    inv = _invert_matrix(sigma)
    if inv is None:
        return None
    n = len(estimates)
    ones_inv = [math.fsum(inv[i][j] for j in range(n)) for i in range(n)]
    denom = math.fsum(ones_inv)
    if abs(denom) < 1e-15:
        return None
    weights = [v / denom for v in ones_inv]
    theta = math.fsum(w * est for w, est in zip(weights, estimates))
    var = 1.0 / denom
    return {"theta": theta, "variance": var, "weights": weights}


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


FLOOR_MIN_READS = 8
FLOOR_SE_DROP = 0.003


def simplex_min_variance(sigma, initial=None, tol=1e-11, max_iter=5000) -> list:
    """Minimize w^T Sigma w over w >= 0, sum(w) = 1, using only the standard library.

    Pairwise transfers preserve the simplex. The stopping test bounds the
    objective gap for a positive semidefinite covariance matrix.
    """
    n = len(sigma)
    if n == 0:
        return []
    if n == 1:
        return [1.0]
    if initial is not None and len(initial) == n:
        w = [max(0.0, float(x)) for x in initial]
        total_w = math.fsum(w)
        if total_w > 0.0:
            w = [x / total_w for x in w]
        else:
            initial = None
    if initial is None or len(initial) != n:
        best = min(range(n), key=lambda i: sigma[i][i])
        w = [0.0] * n
        w[best] = 1.0
    active = [(j, w[j]) for j in range(n) if w[j] > 0.0]
    h = [sum(row[j] * wj for j, wj in active) for row in sigma]
    for _ in range(max_iter):
        value = sum(w[i] * h[i] for i in range(n))
        lo = min(range(n), key=h.__getitem__)
        if value - h[lo] <= tol * max(1.0, abs(value)):
            break
        hi = -1
        for i in range(n):
            if w[i] > 0.0 and (hi < 0 or h[i] > h[hi]):
                hi = i
        diff = h[hi] - h[lo]
        if diff <= 0.0:
            break
        curvature = sigma[hi][hi] + sigma[lo][lo] - 2.0 * sigma[hi][lo]
        delta = w[hi] if curvature <= 1e-18 else min(w[hi], diff / curvature)
        if delta <= 0.0:
            break
        w[hi] -= delta
        w[lo] += delta
        if w[hi] < 1e-15:
            w[lo] += w[hi]
            w[hi] = 0.0
        a, b = sigma[lo], sigma[hi]
        for k in range(n):
            h[k] += delta * (a[k] - b[k])
    total_w = math.fsum(w)
    return [x / total_w for x in w]


def _rho_cal(level, rho_cal_by_level):
    if rho_cal_by_level and str(level) in {str(k) for k in rho_cal_by_level}:
        return float(rho_cal_by_level.get(str(level), rho_cal_by_level.get(level)))
    if rho_cal_by_level and level in rho_cal_by_level:
        return float(rho_cal_by_level[level])
    return None


def _calibration_covariance(a, b, seats, rho_cal, items, uncalibrated) -> tuple:
    sa, sb = seats[a["judge"]], seats[b["judge"]]
    judge = 0.0
    if a["judge"] == b["judge"]:
        judge = float(sa.severity_se or 0.0) ** 2
    elif rho_cal is not None and sa.role != "FIXED_ROW" and sb.role != "FIXED_ROW":
        judge = rho_cal * float(sa.severity_se or 0.0) * float(sb.severity_se or 0.0)
    item = 0.0
    if not uncalibrated and a["item_id"] == b["item_id"]:
        sd = (items.get(a["item_id"]) or {}).get("se_delta_i")
        item = (0.0 if sd is None else float(sd)) ** 2
    return judge, item


def weighted_theta(reads, weights, infos, start: float) -> tuple:
    """Solve sum_i (w_i / I_i) * (category_i - E[K_i | theta]) = 0."""
    terms = []
    for read, w, info in zip(reads, weights, infos):
        if w > 0.0 and info > 0.0:
            terms.append((read["thresholds"], int(read["category"]), float(w) / float(info)))
    if not terms:
        return float(start), "mle"

    def score(theta):
        sc = 0.0
        info = 0.0
        for thresholds, cat, coef in terms:
            probs = pcm_category_probs(theta, thresholds)
            ek = sum(k * prob for k, prob in enumerate(probs))
            ek2 = sum(k * k * prob for k, prob in enumerate(probs))
            sc += coef * (cat - ek)
            info += coef * max(ek2 - ek * ek, 0.0)
        return sc, info

    lo, hi = float(GRID[0]), float(GRID[1])
    th = min(max(float(start), lo), hi)
    sc, info = score(th)
    if abs(sc) < 1e-12:
        return th, "mle"
    s_lo, _ = score(lo)
    s_hi, _ = score(hi)
    if s_lo == 0.0:
        return lo, "mle"
    if s_hi == 0.0:
        return hi, "mle"
    if s_lo < 0.0:
        return lo, "mle_prior_mode"
    if s_hi > 0.0:
        return hi, "mle_prior_mode"
    for _ in range(100):
        sc, info = score(th)
        if abs(sc) < 1e-11:
            return th, "mle"
        if sc > 0.0:
            lo = th
        else:
            hi = th
        nxt = th + sc / info if info > 0.0 else 0.5 * (lo + hi)
        if not (lo < nxt < hi):
            nxt = 0.5 * (lo + hi)
        if abs(nxt - th) < 1e-11 or hi - lo < 1e-11:
            return nxt, "mle"
        th = nxt
    return 0.5 * (lo + hi), "mle_bisection"


def honest_variance(bank, level, reads, theta, seats, rho_cal_by_level=None) -> dict:
    infos = [fisher_information(theta, read["thresholds"]) for read in reads]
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
    rho_cal = _rho_cal(level, rho_cal_by_level)
    items = {item["item_id"]: item for item in (bank.get("items") or [])}
    uncalibrated = bool(bank.get("uncalibrated"))
    sigma = read_covariance(bank, level, reads, infos)
    n = len(reads)
    judge_cov = [[0.0] * n for _ in range(n)]
    item_cov = [[0.0] * n for _ in range(n)]
    sigma_total = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(i, n):
            jc, ic = _calibration_covariance(reads[i], reads[j], seats, rho_cal, items, uncalibrated)
            judge_cov[i][j] = judge_cov[j][i] = jc
            item_cov[i][j] = item_cov[j][i] = ic
            sigma_total[i][j] = sigma_total[j][i] = sigma[i][j] + jc + ic
    weights = simplex_min_variance(sigma_total)
    active = [(i, w) for i, w in enumerate(weights) if w > 0.0]

    def quadratic(matrix):
        return math.fsum(wi * wj * matrix[i][j] for i, wi in active for j, wj in active)

    var_engine = quadratic(sigma)
    var_judge = quadratic(judge_cov)
    var_item = quadratic(item_cov)

    by_judge = {}
    for read, info in zip(reads, infos):
        by_judge.setdefault(read["judge"], 0.0)
        by_judge[read["judge"]] += info
    judges = list(by_judge)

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
        "k_eff": effective_n(len(reads), rho),
        "sigma": sigma,
        "sigma_total": sigma_total,
        "weights": weights,
    }


def _item_map(bank):
    return {item["item_id"]: item for item in bank.get("items") or []}


def seat_for_judge(seats, judge, data=None, level=None):
    if judge in seats:
        return seats[judge]
    if data is not None:
        if level is not None and (judge, int(level)) in data.seats:
            return data.seats[(judge, int(level))]
        for (ident, _lv), seat in data.seats.items():
            if ident == judge:
                return seat
    return None


def check_read_bank(bank, raw_reads):
    """Refuse reads that belong to a different Passive MHC item bank."""
    if not isinstance(bank, Mapping):
        return
    bank_id = bank.get("bank_id")
    is_v3 = isinstance(bank.get("pair_correlations_v3"), Mapping)
    items = None
    for raw in raw_reads or []:
        tagged = raw.get("bank_id")
        if tagged and bank_id and tagged != bank_id:
            raise ValueError("A run cannot mix item banks.")
        if tagged and not bank_id and bank.get("schema") == "aim.deploy.mhc_items.v1" and tagged != "mhc_canonical_items_v1":
            raise ValueError("A run cannot mix item banks.")
        if is_v3:
            if items is None:
                items = _item_map(bank)
            if raw.get("item_id") not in items:
                raise ValueError("A read refers to an item outside the active item bank.")


def prepare_reads(bank, level, raw_reads, seats) -> list:
    check_read_bank(bank, raw_reads)
    items = _item_map(bank)
    prepared = []
    for raw in raw_reads:
        item = items.get(raw["item_id"])
        seat = seats.get(raw["judge"])
        if item is None or seat is None:
            continue
        prepared.append({
            "item_id": raw["item_id"],
            "judge": raw["judge"],
            "category": int(raw["category"]),
            "family": seat.family_group,
            "thresholds": item_judge_thresholds(seat.steps, seat.severity, item["delta_i"]),
            "delta_i": item["delta_i"],
        })
    return prepared


def score_reads(bank, level, raw_reads, seats, rho_cal_by_level=None, cuts=None) -> dict:
    reads = prepare_reads(bank, level, raw_reads, seats)
    if not reads:
        return {"scored": False, "location": None, "se": None, "reason": "NO_SCOREABLE_READS"}
    interior = has_interior(reads)
    warm = (len(reads) <= 2) or all_extreme(reads) or not interior
    eap = eap_theta(reads, rho_item=float(bank.get("rho_item_within_text") or 0.15))
    reported = None
    selection_theta = eap["theta"]
    estimator = "eap_warm_start"
    flag = None
    if interior and not all_extreme(reads):
        mle = mle_theta(reads)
        flag = mle["flag"]
        grid_lo, grid_hi = GRID[0], GRID[1]
        if flag == "mle_prior_mode" or mle["theta"] <= grid_lo or mle["theta"] >= grid_hi:
            return {
                "scored": False,
                "location": None,
                "se": None,
                "reason": "OUT_OF_GRID",
                "estimator": "mle",
                "flag": flag,
                "selection_theta": eap["theta"],
                "eap": eap,
            }
        reported = mle["theta"]
        selection_theta = mle["theta"]
        estimator = "mle"
    elif all_extreme(reads) and len(reads) > 2:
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
    var = honest_variance(bank, level, reads, theta_for_se, seats, rho_cal_by_level)
    if reported is not None and len(reads) > 1 and var.get("weights"):
        infos = var["infos"]
        total_info = math.fsum(infos)
        weights = var["weights"]
        proportional = total_info > 0.0 and all(
            abs(w - info / total_info) <= 1e-12 for w, info in zip(weights, infos)
        )
        if not proportional:
            fitted, fitted_flag = weighted_theta(reads, weights, infos, reported)
            if fitted_flag == "mle_prior_mode" or fitted <= GRID[0] or fitted >= GRID[1]:
                return {
                    "scored": False,
                    "location": None,
                    "se": None,
                    "reason": "OUT_OF_GRID",
                    "estimator": "mle",
                    "flag": fitted_flag,
                    "selection_theta": eap["theta"],
                    "eap": eap,
                }
            reported = fitted
            selection_theta = fitted
            estimator = "mle"
    estimates = []
    for read in reads:
        local = eap_theta([read], rho_item=0.0)
        estimates.append(local["theta"])
    gls = gls_pool(estimates, var["sigma"]) if len(estimates) >= 1 else None
    se_target = var["se_target"]
    boundary = nearest_boundary(reported if reported is not None else theta_for_se, cuts)
    se_combined = None
    p_exceed = None
    ci_clears = None
    if boundary and boundary.get("cut_se") is not None and reported is not None:
        se_combined = math.sqrt(se_target ** 2 + float(boundary["cut_se"]) ** 2)
        p_exceed = exceedance_probability(reported, se_combined, boundary["cut"])
        ci_clears = abs(reported - float(boundary["cut"])) > Z_95 * se_combined
    return {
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
        "weights": var.get("weights"),
        "variance_theta": theta_for_se,
        "gls": gls,
        "boundary": boundary,
        "p_theta_gt_cut": p_exceed,
        "ci_clears_boundary": ci_clears,
        "n_reads": len(reads),
        "reason": None if reported is not None else "WARM_START_ONLY",
    }


def candidate_pairs(bank, judges, used_pairs) -> list:
    used = set((a, b) for a, b in (used_pairs or []))
    pairs = []
    for item in bank.get("items") or []:
        for judge in judges:
            key = (item["item_id"], judge)
            if key not in used:
                pairs.append(key)
    return pairs


def dependent_pair_conflict(bank, item_id, judge, reads, text_idx=0) -> bool:
    """True when this judge already rated a locally dependent item on the same sample."""
    dependent = bank.get("dependent_items") if isinstance(bank, Mapping) else None
    if not isinstance(dependent, Mapping):
        return False
    neighbors = dependent.get(item_id) or ()
    if not neighbors:
        return False
    for read in reads or []:
        if read.get("judge") != judge or read.get("item_id") not in neighbors:
            continue
        idx = read.get("text_idx", 0) or 0
        if int(idx) == int(text_idx):
            return True
    return False


def prefer_disjoint_pairs(bank, candidates, reads, triples=False) -> list:
    """Drop locally dependent same-judge pairs unless no other candidate remains."""
    dependent = bank.get("dependent_items") if isinstance(bank, Mapping) else None
    if not isinstance(dependent, Mapping) or not candidates or not reads:
        return candidates
    blocked = set()
    for read in reads:
        idx = int(read.get("text_idx", 0) or 0)
        for neighbor in dependent.get(read.get("item_id")) or ():
            blocked.add((idx, neighbor, read.get("judge")))
    if triples:
        clean = [c for c in candidates if (c[0], c[1], c[2]) not in blocked]
    else:
        clean = [c for c in candidates if (0, c[0], c[1]) not in blocked]
    return clean if clean else candidates


def max_reads_for(bank, judges) -> int:
    return int(bank.get("item_count") or len(bank.get("items") or [])) * len(list(judges))


def _cold_start_item(bank, target_level=10):
    items = list(bank.get("items") or [])
    d1 = [it for it in items if str(it.get("dimension") or "").startswith("D1")]
    pool = d1 or items
    target = LEVEL_MIDPOINT_DELTA.get(int(target_level), LEVEL_MIDPOINT_DELTA[10])
    pool.sort(key=lambda it: (abs(float(it["delta_i"]) - target), it["item_id"]))
    return pool[0]


def _candidate_variance(bank, level, prepared, base, trial, seats, theta, rho_cal_by_level):
    """Projected variance after adding one read, extending the current covariance."""
    info = fisher_information(theta, trial["thresholds"])
    infos = list(base["infos"]) + [info]
    total = math.fsum(infos)
    if total <= 0.0:
        return float("inf")
    if "sigma_total" not in base:
        return honest_variance(bank, level, list(prepared) + [trial], theta, seats, rho_cal_by_level)["se_target"]
    rho_cal = _rho_cal(level, rho_cal_by_level)
    items = _item_map(bank)
    uncalibrated = bool(bank.get("uncalibrated"))
    new_se = 1.0 / math.sqrt(info) if info > 0.0 else 1e6
    cross = []
    for read, old_info in zip(prepared, base["infos"]):
        old_se = 1.0 / math.sqrt(old_info) if old_info > 0.0 else 1e6
        jc, ic = _calibration_covariance(read, trial, seats, rho_cal, items, uncalibrated)
        cross.append(pair_correlation(bank, level, read, trial) * old_se * new_se + jc + ic)
    jc, ic = _calibration_covariance(trial, trial, seats, rho_cal, items, uncalibrated)
    matrix = [row + [cross[i]] for i, row in enumerate(base["sigma_total"])]
    matrix.append(cross + [new_se * new_se + jc + ic])
    w = simplex_min_variance(matrix, list(base["weights"]) + [0.0])
    active = [(i, wi) for i, wi in enumerate(w) if wi > 0.0]
    variance = math.fsum(wi * wj * matrix[i][j] for i, wi in active for j, wj in active)
    by_judge = {}
    for read, inf in zip(list(prepared) + [trial], infos):
        by_judge[read["judge"]] = by_judge.get(read["judge"], 0.0) + inf
    widen = math.fsum(((inf / total) * float(seats[j].severity_se or 0.0)) ** 2 for j, inf in by_judge.items())
    return max(math.sqrt(max(variance, 0.0)), math.sqrt(1.0 / total + widen))


def _rank_candidates(bank, level, judges, seats, used_pairs, reads, *, target_level=10,
                     judge_meta=None, costs=None, rho_cal_by_level=None):
    unused = candidate_pairs(bank, judges, used_pairs)
    unused = prefer_disjoint_pairs(bank, unused, reads)
    if not unused:
        return None, None, None
    meta = judge_meta or {}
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
            if (item["item_id"], judge) in unused:
                return (item["item_id"], judge), None, None
        return unused[0], None, None

    prepared = prepare_reads(bank, level, reads, seats)
    current = None
    if prepared:
        # The selector needs only the location and variance, not the auxiliary EAP pooling.
        interior = has_interior(prepared)
        if interior and not all_extreme(prepared):
            fit = mle_theta(prepared)
            if fit["flag"] != "mle_prior_mode" and GRID[0] < fit["theta"] < GRID[1]:
                theta = fit["theta"]
                scored_current = True
            else:
                theta = eap_theta(prepared, rho_item=float(bank.get("rho_item_within_text") or 0.15))["theta"]
                scored_current = False
        else:
            theta = eap_theta(prepared, rho_item=float(bank.get("rho_item_within_text") or 0.15))["theta"]
            scored_current = False
        current = honest_variance(bank, level, prepared, theta, seats, rho_cal_by_level)
    else:
        theta = 0.0
        scored_current = False
        current = honest_variance(bank, level, prepared, theta, seats, rho_cal_by_level)
    base_se = current.get("se_target")
    base_var = (base_se ** 2) if isinstance(base_se, (int, float)) and math.isfinite(base_se) else 1e9
    scored = []
    items = _item_map(bank)
    for item_id, judge in unused:
        seat = seats[judge]
        item = items[item_id]
        trial = {
            "item_id": item_id,
            "judge": judge,
            "category": 4,
            "family": seat.family_group,
            "thresholds": item_judge_thresholds(seat.steps, seat.severity, item["delta_i"]),
            "delta_i": item["delta_i"],
        }
        projected = _candidate_variance(bank, level, prepared, current, trial, seats, theta, rho_cal_by_level)
        new_var = projected ** 2 if math.isfinite(projected) else 1e9
        gain = base_var - new_var
        scored.append((gain, item_id, judge))
    best = max(row[0] for row in scored)
    close = [row for row in scored if row[0] >= best - 0.05 * abs(best) - 1e-15]
    def tie_key(row):
        _gain, item_id, judge = row
        mcpk = meta.get(judge, {}).get("mcpk")
        mcpk = mcpk if isinstance(mcpk, (int, float)) else -1e9
        cost = None
        if isinstance(costs, Mapping):
            cost = costs.get(judge)
        cost = cost if isinstance(cost, (int, float)) else 1e9
        return (-mcpk, cost, item_id, judge)
    close.sort(key=tie_key)
    drop = None
    if isinstance(base_se, (int, float)) and math.isfinite(base_se):
        best_var = base_var - best
        if best_var >= 0.0:
            drop = base_se - math.sqrt(best_var)
    details = {
        "se_before": base_se,
        "expected_se_drop": drop,
        "scored": scored_current,
        "n_reads": len(prepared),
    }
    return (close[0][1], close[0][2]), details, current


def select_next_pair(bank, level, judges, seats, used_pairs, reads, *, target_level=10,
                     judge_meta=None, costs=None, rho_cal_by_level=None) -> Optional[tuple]:
    pair, _details, _current = _rank_candidates(
        bank, level, judges, seats, used_pairs, reads,
        target_level=target_level, judge_meta=judge_meta, costs=costs,
        rho_cal_by_level=rho_cal_by_level,
    )
    return pair


def floor_reached(details) -> bool:
    if not details or not details.get("scored"):
        return False
    drop = details.get("expected_se_drop")
    return (
        int(details.get("n_reads") or 0) >= FLOOR_MIN_READS
        and isinstance(drop, (int, float))
        and math.isfinite(drop)
        and drop < FLOOR_SE_DROP
    )


def boundary_stop(score) -> bool:
    return bool(score and score.get("ci_clears_boundary"))


def load_runtime_bank(path=None):
    """Default runtime bank is Passive v3.0. An explicit path or bank id selects that bank."""
    try:
        from aim.deploy import passive_runtime_bank as runtime
        if path is None:
            return runtime.select_runtime_bank()
        if isinstance(path, str) and path in runtime.V1_ALIASES + runtime.V3_ALIASES:
            return runtime.select_runtime_bank(path)
        if Path(path).name == runtime.v3.DEFAULT_RELATIVE.name and Path(path).resolve() == runtime.v3.default_passive_narrowband_v3_path().resolve():
            return runtime.load_v3_runtime()
        return load_item_bank(path)
    except Exception:
        return None
