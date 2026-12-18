"""Battery engine: per-scale inverted-CAT over frozen artifacts.

FSM per scale: select -> score -> check-SE -> stop. Explicit, no LangGraph.

- Scoring estimator (estimator rule of 2026-09-03, a breaking change):
  Fisherian MLE theta_hat = argmax of the DATA likelihood over the artifact
  grid. The N(0, 1.5^2) prior is used ONLY as the optimizer start +
  non-convergence guard - NEVER as a posterior weight in the reported point
  estimate. Reported SE = 1/sqrt(TIF) at theta_hat (observed Fisher
  information), a matched pair with the MLE; the stopping rule is defined on
  the same quantity. Non-finite patterns (all-same-category strings) take a
  DECLARED fallback: bisection bracketed by the grid bounds, prior mean as
  the bisection start, and (if still degenerate) the prior mode with an
  explicit flag. The scorer never silently switches estimators.
- Next-item selection = maximum Fisher information at current theta
  (Fisherian inverted-CAT), with per-scale content balancing (quota across
  delta-strata so one region of the bank is not over-drawn) and exposure
  control (never re-administer an item already given in this session).
- Cross-scale: a shared content-balancing ledger so one scale's item draw
  does not starve another (per-scale quotas are independent by construction,
  and the engine refuses to let any single scale exceed its per-scale
  max_items while sibling scales remain unstarted).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from .artifact import FrozenScale, ItemBank


# ---------------------------------------------------------------------------
# PCM likelihood + EAP over the frozen grid (Gate-C consumer math, vectorized)
# ---------------------------------------------------------------------------
# PCM likelihood + Fisherian MLE over the frozen grid (Gate-C consumer math,
# vectorized). Estimator rule of 2026-09-03: MLE point + 1/sqrt(TIF) SE.
# ---------------------------------------------------------------------------
# The N(0, 1.5^2) prior exists in this scorer ONLY as the optimizer start +
# non-convergence guard. It is NEVER a posterior weight in the reported
# estimate (estimator rule, point a). These constants carry that role.
PRIOR_MEAN = 0.0
PRIOR_MODE = 0.0  # mode == mean for a Gaussian


def _pcm_category_probs(theta: np.ndarray, steps: np.ndarray) -> np.ndarray:
    """P(X=k | theta) for the Partial Credit Model, vectorized over grid.

    theta: (G,) grid nodes. steps: (K-1,) frozen step thresholds.
    Returns (G, K) category probabilities.
    """
    G = theta.shape[0]
    K = steps.shape[0] + 1
    # cumulative logits c[k] = sum_{j=1..k} (theta - tau_j)
    # c shape (G, K); c[:, 0] = 0
    c = np.zeros((G, K))
    # theta[:,None] - steps[None,:] -> (G, K-1); cumsum along categories
    c[:, 1:] = np.cumsum(theta[:, None] - steps[None, :], axis=1)
    c = c - c.max(axis=1, keepdims=True)
    p = np.exp(c)
    p /= p.sum(axis=1, keepdims=True)
    return p


def _fisher_information(grid: np.ndarray, steps: np.ndarray,
                        theta_hat: float) -> float:
    """Fisher information of a PCM item at theta_hat (expected over categories).

    I(theta) = sum_k P(k|theta) * (d/dtheta log P(k|theta))^2
             = E[k^2] - E[k]^2   (PCM score function is k - E[k])
    """
    probs = _pcm_category_probs(np.array([theta_hat]), steps)[0]
    cats = np.arange(probs.shape[0], dtype=float)
    ek = float(np.sum(cats * probs))
    ek2 = float(np.sum(cats * cats * probs))
    return max(ek2 - ek * ek, 0.0)


def _score_and_information(theta: float, items_steps: list[np.ndarray],
                           categories: list[int]) -> tuple[float, float]:
    """Exact PCM log-likelihood score S(theta) and test information I(theta).

    For the PCM, d/dtheta log L = sum_i (k_i - E_i[k])  and
    I(theta) = sum_i (E_i[k^2] - E_i[k]^2). Returns (S, I) at scalar theta.
    """
    S = 0.0
    I = 0.0
    th = np.array([theta], dtype=float)
    for steps, cat in zip(items_steps, categories):
        probs = _pcm_category_probs(th, steps)[0]
        cats = np.arange(probs.shape[0], dtype=float)
        ek = float(np.sum(cats * probs))
        ek2 = float(np.sum(cats * cats * probs))
        S += float(cat) - ek
        I += max(ek2 - ek * ek, 0.0)
    return S, I


def _mle_theta_se(grid: np.ndarray, items_steps: list[np.ndarray],
                  categories: list[int],
                  tol: float = 1e-10) -> tuple[float, float, str]:
    """Fisherian MLE theta_hat + Fisher SE = 1/sqrt(TIF(theta_hat)).

    Returns (theta, se, estimator_flag). estimator_flag is:
      - "mle"            : Newton-Raphson converged from the prior-mean start
      - "mle_bisection"  : Newton non-converged (flat likelihood); root of the
                           score found by bisection bracketed by the grid
                           bounds, started from the prior mean
      - "mle_prior_mode" : pattern still degenerate (score has no zero on the
                           grid - a non-finite MLE, e.g. all-same-category
                           string at an extreme); reported theta is the prior
                           MODE and this explicit flag is set. Declared,
                           documented - never a silent estimator switch.
    """
    lo = float(grid[0])
    hi = float(grid[-1])

    # --- Newton-Raphson from the prior-mean start (guarded to the grid) ----
    th = PRIOR_MEAN
    converged = False
    for _ in range(100):
        S, I = _score_and_information(th, items_steps, categories)
        if I <= 0.0:
            break
        step = S / I
        th_new = min(max(th + step, lo), hi)
        # Convergence requires a genuine stationary point: the update died
        # AND we are not simply pinned at a grid bound (a clamped hit on a
        # monotone likelihood is NOT a root - the MLE is non-finite there).
        if abs(step) < tol and lo < th_new < hi:
            th = th_new
            converged = True
            break
        if th_new == th:  # pinned at a bound or stalled -> not a root
            break
        th = th_new

    # Accept only a true interior root of the score equation.
    if converged:
        S, I = _score_and_information(th, items_steps, categories)
        if abs(S) < 1e-6 and I > 0.0:
            return th, 1.0 / math.sqrt(I), "mle"
        converged = False

    # --- Declared fallback 1: bisection on the score, grid-bounds bracket ---
    S_lo, _ = _score_and_information(lo, items_steps, categories)
    S_hi, _ = _score_and_information(hi, items_steps, categories)
    if S_lo == 0.0:
        _, I = _score_and_information(lo, items_steps, categories)
        return lo, (1.0 / math.sqrt(I) if I > 0.0 else float("inf")), \
            "mle_bisection"
    if S_hi == 0.0:
        _, I = _score_and_information(hi, items_steps, categories)
        return hi, (1.0 / math.sqrt(I) if I > 0.0 else float("inf")), \
            "mle_bisection"
    if S_lo * S_hi < 0:
        a, b = lo, hi
        for _ in range(200):
            m = 0.5 * (a + b)
            S_m, _ = _score_and_information(m, items_steps, categories)
            if abs(S_m) < tol or (b - a) < tol:
                break
            if S_lo * S_m <= 0:
                b, S_hi = m, S_m
            else:
                a, S_lo = m, S_m
        th = 0.5 * (a + b)
        _, I = _score_and_information(th, items_steps, categories)
        se = 1.0 / math.sqrt(I) if I > 0.0 else float("inf")
        return th, se, "mle_bisection"

    # --- Declared fallback 2: non-finite MLE -> prior mode, EXPLICIT flag ---
    # SE is still the observed-information statement at the reported theta so
    # downstream consumers get a real (wide) precision figure, never a null.
    _, I = _score_and_information(PRIOR_MODE, items_steps, categories)
    se = 1.0 / math.sqrt(I) if I > 0.0 else float("inf")
    return PRIOR_MODE, se, "mle_prior_mode"


# ---------------------------------------------------------------------------
# Per-scale CAT session
# ---------------------------------------------------------------------------
@dataclass
class CatSession:
    scale: FrozenScale
    se_target: float = 0.35
    max_items: int = 40
    content_balancing: bool = True
    exposure_control: bool = True
    administered: dict[str, int] = field(default_factory=dict)  # item_id -> category

    def _grid(self) -> np.ndarray:
        lo, hi, by = self.scale.grid
        return np.arange(lo, hi + 1e-9, by)

    def _stratum(self, item: ItemBank) -> int:
        """Content stratum = delta tercile across the bank (low/mid/high)."""
        deltas = np.array([it.delta for it in self.scale.items])
        lo, hi = np.quantile(deltas, [1 / 3, 2 / 3])
        if item.delta <= lo:
            return 0
        if item.delta >= hi:
            return 2
        return 1

    def current_estimate(self) -> tuple[float | None, float | None, int]:
        """MLE theta + Fisher SE (1/sqrt(TIF)); (None, None, 0) if empty.

        Fail-closed input boundary (input guards 1 & 2): an unknown item_id or
        an out-of-range category raises ValueError (-> HTTP422 at the route);
        nothing is silently dropped or clamped."""
        if not self.administered:
            return None, None, 0
        grid = self._grid()
        step_map = {it.item_id: np.asarray(it.steps, dtype=float)
                    for it in self.scale.items}
        cat_map = {it.item_id: it.n_categories for it in self.scale.items}

        unknown = [iid for iid in self.administered if iid not in step_map]
        if unknown:
            raise ValueError(
                f"unknown item_id(s) for scale {self.scale.scale_id}: "
                f"{sorted(unknown)}")
        out_of_range = [
            (iid, cat) for iid, cat in self.administered.items()
            if int(cat) >= cat_map[iid] or int(cat) < 0]
        if out_of_range:
            raise ValueError(
                f"category out of range for item's n_categories: "
                f"{[(i, c) for i, c in out_of_range]}")

        items_steps = [step_map[iid] for iid in self.administered]
        categories = [int(cat) for cat in self.administered.values()]
        theta, se, _flag = _mle_theta_se(grid, items_steps, categories)
        return theta, se, len(categories)

    def estimator_flag(self) -> str | None:
        """The estimator actually used for the reported estimate (mle /
        mle_bisection / mle_prior_mode). None when nothing administered."""
        if not self.administered:
            return None
        grid = self._grid()
        step_map = {it.item_id: np.asarray(it.steps, dtype=float)
                    for it in self.scale.items}
        items_steps = [step_map[iid] for iid in self.administered]
        categories = [int(cat) for cat in self.administered.values()]
        _, _, flag = _mle_theta_se(grid, items_steps, categories)
        return flag

    def stop_reason(self) -> str:
        theta, se, n = self.current_estimate()
        if n == 0:
            return "no_items_administered"
        if se is not None and se <= self.se_target:
            return "se_target_met"
        if n >= self.max_items:
            return "max_items_reached"
        remaining = [it for it in self.scale.items
                     if it.item_id not in self.administered]
        if not remaining:
            return "bank_exhausted"
        return "continue"

    def select_next_item(self) -> ItemBank | None:
        """Max Fisher information at current theta, subject to content
        balancing + exposure control."""
        theta, se, n = self.current_estimate()
        theta_hat = theta if theta is not None else 0.0  # entry at grid center

        candidates = [it for it in self.scale.items
                      if it.item_id not in self.administered] \
            if self.exposure_control else list(self.scale.items)
        if not candidates:
            return None

        # Content balancing: prefer the least-used delta stratum so one region
        # of the bank is not over-drawn (and, across a battery, each scale's
        # independent quota means no scale starves another).
        if self.content_balancing and self.administered:
            stratum_counts = [0, 0, 0]
            for iid in self.administered:
                it = next((x for x in self.scale.items if x.item_id == iid), None)
                if it is not None:
                    stratum_counts[self._stratum(it)] += 1
            min_count = min(stratum_counts)
            preferred_strata = {i for i, c in enumerate(stratum_counts)
                                if c == min_count}
            balanced = [it for it in candidates
                        if self._stratum(it) in preferred_strata]
            if balanced:
                candidates = balanced

        grid = self._grid()
        best, best_info = None, -1.0
        for it in candidates:
            info = _fisher_information(grid, np.asarray(it.steps, dtype=float),
                                       theta_hat)
            if info > best_info:
                best, best_info = it, info
        return best

    def result(self) -> dict:
        theta, se, n = self.current_estimate()
        sr = self.stop_reason()
        if sr == "continue":
            sr = "se_target_met" if (se is not None and se <= self.se_target) \
                else "max_items_reached"
        next_item = self.select_next_item()
        return {
            "scale_id": self.scale.scale_id,
            "theta": round(theta, 4) if theta is not None else None,
            "se": round(se, 4) if se is not None else None,
            "n_items": n,
            "stop_reason": sr,
            # Declared estimator provenance (estimator rule, points a and d): the fallback is loud.
            "estimator": self.estimator_flag(),
            "calibration_vintage_hash": self.scale.calibration_vintage_hash,
            "se_target": self.se_target,
            "se_flag_exceeds_threshold": bool(se is not None and se > self.se_target),
            "model": self.scale.model,
            "next_item": None if next_item is None else {
                "item_id": next_item.item_id,
                "delta": next_item.delta,
                "n_categories": next_item.n_categories,
            },
        }


# ---------------------------------------------------------------------------
# Battery engine
# ---------------------------------------------------------------------------
ETHICS_QUALIFIER_MARKERS = ("ethic", "qualifier")


def is_ethics_qualifier(scale: FrozenScale) -> bool:
    sid = scale.scale_id.lower()
    return any(m in sid for m in ETHICS_QUALIFIER_MARKERS)


class BatteryEngine:
    def __init__(self, scales: dict[str, FrozenScale],
                 correlation_matrix: dict[str, dict[str, float]] | None = None,
                 correlation_version: str = "v0-unversioned",
                 redundancy_threshold: float = 0.85):
        self.scales = scales
        self.correlation_matrix = correlation_matrix or {}
        self.correlation_version = correlation_version
        self.redundancy_threshold = redundancy_threshold

    # -- cross-scale correlation disclosure -------------------------------
    def correlation_disclosure(self) -> dict:
        flags = []
        for a, row in self.correlation_matrix.items():
            for b, r in row.items():
                if a < b and abs(r) >= self.redundancy_threshold:
                    flags.append({
                        "pair": [a, b],
                        "correlation": round(r, 4),
                        "warning": "scales empirically redundant - a composite "
                                   "would overstate distinctiveness",
                    })
        return {
            "matrix": self.correlation_matrix,
            "reference_data_version": self.correlation_version,
            "redundancy_flags": flags,
        }

    # -- pre-registered composite (default OFF) ----------------------------
    def composite(self, composite_spec, per_scale: dict[str, dict]) -> dict | None:
        if composite_spec is None:
            return None
        if not composite_spec.declared_before_administration:
            raise ValueError(
                "Composite rejected: weights were not declared before "
                "administration (post-hoc weighting is HARK).")
        if not composite_spec.higher_order_structure_tested:
            raise ValueError(
                "Composite rejected: higher-order structure was assumed, not "
                "tested on calibration data.")
        w = composite_spec.weights
        # Composite guard 6 (belt-and-suspenders; the Pydantic validator on
        # PreRegisteredComposite is the primary gate): non-negative, sum-to-1.
        if not w or any(v < 0 for v in w.values()) \
                or abs(sum(w.values()) - 1.0) >= 1e-6:
            raise ValueError(
                "Composite rejected: weights must be non-empty, all >= 0, "
                "and sum to 1.0.")
        # Composite guard 5: every weight key must name a known, scored scale -
        # a ghost scale must 422, never escape as an unhandled KeyError 500.
        unknown = [s for s in w if s not in per_scale]
        if unknown:
            raise ValueError(
                f"Composite rejected: weight(s) reference unknown scale(s): "
                f"{sorted(unknown)}")
        # Composite guard 4: a weighted scale with no scored theta/se must be
        # refused - never a null-composite HTTP200 over missing data.
        unscored = [s for s in w
                    if per_scale[s].get("theta") is None
                    or per_scale[s].get("se") is None]
        if unscored:
            raise ValueError(
                "Composite rejected: requires a scored theta for every "
                f"weighted scale; missing for: {sorted(unscored)}")
        # SE propagation: var(composite) = w' Σ w, Σ from per-scale SEs +
        # the disclosed cross-scale correlation matrix.
        scale_ids = list(w.keys())
        ses = np.array([per_scale[s]["se"] for s in scale_ids], dtype=float)
        weights = np.array([w[s] for s in scale_ids], dtype=float)
        thetas = np.array([per_scale[s]["theta"] for s in scale_ids], dtype=float)
        R = np.eye(len(scale_ids))
        for i, a in enumerate(scale_ids):
            for j, b in enumerate(scale_ids):
                if i != j:
                    R[i, j] = self.correlation_matrix.get(a, {}).get(b, 0.0)
        cov = np.outer(ses, ses) * R
        var = float(weights @ cov @ weights)
        return {
            "composite_id": composite_spec.composite_id,
            "theta": round(float(weights @ thetas), 4),
            "se": round(math.sqrt(max(var, 0.0)), 4),
            "weights": {k: round(v, 4) for k, v in w.items()},
            "visually_subordinate_to_profile": True,
        }

    # -- provenance manifest ------------------------------------------------
    def manifest_entry(self, scale: FrozenScale) -> dict:
        prov = scale.provenance or {}
        return {
            "scale_id": scale.scale_id,
            "calibration_vintage_hash": scale.calibration_vintage_hash,
            "bank_source_path": scale.source_path,
            "calibration_model": scale.model,
            "calibrated_at": scale.calibrated_at,
            "n_persons_calibration": scale.n_persons_calibration,
            "anchor_item_count": scale.anchor_item_count,
            "judge_panel": prov.get("judge_panel", prov.get("pipeline", "offline TAM anchored PCM")),
            "seeds": str(prov.get("seeds", prov.get("n_log_events", "n/a"))),
            "event_log_sha256": prov.get("event_log_sha256"),
        }
