# SPDX-License-Identifier: Apache-2.0
# Copyright 2027 XLNC LLC
"""GUM combined uncertainty (u_c), Welch-Satterthwaite nu_eff, coverage factor k, and linking-error lookup.

Implements the Research-signed uncertainty method:
  u_c = sqrt(se_reported^2 + u_step_obs^2 + u_link_net^2 + u_drift^2 + u_model^2)

Non-double-counting and degrees-of-freedom rules:
- se_reported already includes correlated seat calibration SE; never add u_seat again.
- For rc-frozen-20261025-l8l12 L10/L11, deepseek-v4-1-flash-1017 already folds the 0.19 logit
  Deming C2 link allowance into severity_se_total_logit; u_link_net is 0.0 for that seat.
- Interim u_drift (0.0178 logits pooled for all levels, Type B, nu=2) is stored in
  schemas/u_c_components_v1.json, but u_c, nu_eff, k, and interval_95 remain null
  (printing "not yet measured") until every component and its nu are measured.
- Missing component degrees of freedom (nu) are never defaulted to 30.
- For location minus cut (theta - c_L), propagates matched-panel frame-to-cut covariance:
  var_frame_minus_cut = u_link^2 + u_cut^2 - 2 * cov_theta_cut (or explicit var_theta_minus_cut).
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

_TABLE_PATH = Path(__file__).resolve().parent / "schemas" / "linking_error_table_v1.json"
_COMPONENTS_PATH = Path(__file__).resolve().parent / "schemas" / "u_c_components_v1.json"

INTERIM_U_DRIFT_LOGIT = 0.0178
INTERIM_U_DRIFT_NU = 2
INTERIM_U_DRIFT_LABEL = (
    "interim: 12-day window (Dec 18 to Dec 30, 2026); long-term drift monitoring in progress"
)

# Exact two-sided 95% Student-t quantiles t_{0.975, df} rounded up to 2 decimal places (df = 1..29).
_T_975_CEIL_2DP: dict[int, float] = {
    1: 12.71, 2: 4.31, 3: 3.19, 4: 2.78, 5: 2.58,
    6: 2.45, 7: 2.37, 8: 2.31, 9: 2.27, 10: 2.23,
    11: 2.21, 12: 2.18, 13: 2.17, 14: 2.15, 15: 2.14,
    16: 2.12, 17: 2.11, 18: 2.11, 19: 2.10, 20: 2.09,
    21: 2.08, 22: 2.08, 23: 2.07, 24: 2.07, 25: 2.06,
    26: 2.06, 27: 2.06, 28: 2.05, 29: 2.05,
}


@dataclass(frozen=True)
class UncertaintyResult:
    u_c: Optional[float]
    nu_eff: Optional[int]
    k: Optional[float]
    expanded_uncertainty_95_logit: Optional[float]
    interval_95: Optional[list[float]]
    label: str
    all_measured: bool
    component_dofs: Optional[dict[str, Optional[float]]] = None


def student_t_975(df: int) -> float:
    """Two-sided 95% Student-t coverage factor, rounded up to 2 decimal places."""
    if df < 1:
        raise ValueError("Degrees of freedom must be >= 1")
    if df >= 30:
        return 2.00
    return _T_975_CEIL_2DP[df]


def welch_satterthwaite_nu_eff(components: Sequence[tuple[float, Optional[float]]]) -> Optional[int]:
    """Compute floor(u_c^4 / sum(u_m^4 / nu_m)) for (u_m, nu_m) pairs.

    Components with u_m == 0 contribute nothing; components with infinite nu_m contribute 0
    to the denominator. If any non-zero component has nu_m is None, returns None (never
    defaults nu_m to 30). Returns None if total u_c == 0.
    """
    u_sq = sum(u * u for u, _nu in components if u > 0.0)
    if u_sq <= 0.0:
        return None
    denom = 0.0
    for u, nu in components:
        if u <= 0.0:
            continue
        if nu is None:
            return None
        if math.isinf(nu):
            continue
        if nu <= 0.0:
            raise ValueError("Degrees of freedom must be positive")
        denom += (u ** 4) / nu
    if denom == 0.0:
        return 1000000  # effectively infinite (>= 30 -> k = 2.00)
    return max(1, int(math.floor((u_sq ** 2) / denom)))


def load_linking_error_table(path: Optional[Path] = None) -> list[dict[str, Any]]:
    data = json.loads((path or _TABLE_PATH).read_text(encoding="utf-8"))
    return list(data.get("rows") or [])


def load_u_c_components(path: Optional[Path] = None) -> dict[str, Any]:
    """Load stored u_c component specifications (including interim u_drift and per-component nu)."""
    return json.loads((path or _COMPONENTS_PATH).read_text(encoding="utf-8"))


def lookup_linking_error(
    pack_id: str,
    level: int,
    judge_identities: Sequence[str],
    *,
    table_rows: Optional[Sequence[Mapping[str, Any]]] = None,
    allow_unapproved: bool = False,
) -> dict[str, Any]:
    """Look up linking error for (pack_id, level, judge_identities).

    Returns dict with keys:
      measured: bool (True only when status == MEASURED and display_enabled or allow_unapproved)
      linking_error_logit: Optional[float]
      u_link_net_logit: Optional[float] (0.0 when already folded into se_reported)
      last_checked_utc: Optional[str]
      already_in_se_reported: bool
    """
    rows = table_rows if table_rows is not None else load_linking_error_table()
    match = None
    for row in rows:
        if row.get("pack") == pack_id and int(row.get("level", -1)) == int(level):
            match = row
            break
    if match is None or match.get("status") != "MEASURED":
        return {
            "measured": False,
            "linking_error_logit": None,
            "u_link_net_logit": None,
            "last_checked_utc": None,
            "already_in_se_reported": False,
        }
    if not allow_unapproved and not match.get("display_enabled"):
        return {
            "measured": False,
            "linking_error_logit": None,
            "u_link_net_logit": None,
            "last_checked_utc": None,
            "already_in_se_reported": False,
        }

    linked_id = match.get("linked_seat_identity")
    already_in_se = bool(match.get("already_in_se_reported"))
    if linked_id is not None:
        if linked_id in set(judge_identities):
            val = float(match["linking_error_logit"])
            u_net = 0.0 if already_in_se else val
        else:
            val = float(match.get("native_seat_linking_error_logit") or 0.0)
            u_net = val
    else:
        val = float(match["linking_error_logit"])
        u_net = 0.0 if already_in_se else val

    return {
        "measured": True,
        "linking_error_logit": val,
        "u_link_net_logit": u_net,
        "last_checked_utc": str(match.get("last_checked_utc") or ""),
        "already_in_se_reported": already_in_se and (linked_id in set(judge_identities)),
    }


def compute_u_c(
    *,
    se_reported: float,
    u_step_obs: Optional[float] = None,
    u_link_net: Optional[float] = None,
    u_drift: Optional[float] = None,
    u_model: Optional[float] = None,
    location: Optional[float] = None,
    df_reported: Optional[float] = None,
    df_step_obs: Optional[float] = None,
    df_link: Optional[float] = None,
    df_drift: Optional[float] = None,
    df_model: Optional[float] = None,
    pack_id: Optional[str] = None,
    judge_identities: Sequence[str] = (),
    # Optional location-minus-cut covariance propagation:
    cut_se: Optional[float] = None,
    cov_theta_cut: Optional[float] = None,
    var_theta_minus_cut: Optional[float] = None,
) -> UncertaintyResult:
    """Compute GUM combined standard uncertainty u_c, nu_eff, k, and 95% expanded uncertainty.

    - Never adds u_seat on top of se_reported.
    - Prevents double-counting the 0.19 logit Deming C2 link allowance on
      rc-frozen-20261025-l8l12 when deepseek-v4-1-flash-1017 is in judge_identities.
    - Never defaults missing component degrees of freedom (nu) to 30.
    - If any component is None OR any non-zero component's nu is None, returns
      u_c=None, nu_eff=None, k=None, expanded_uncertainty_95_logit=None, interval_95=None.
    """
    if se_reported < 0:
        raise ValueError("se_reported must be non-negative")

    comp_dofs: dict[str, Optional[float]] = {
        "u_reported": df_reported,
        "u_step_obs": df_step_obs,
        "u_link_net": df_link,
        "u_drift": df_drift,
        "u_model": df_model,
    }

    # Guard against double-counting the 0.19 link term on rc-frozen linked seat.
    eff_u_link = u_link_net
    if (
        pack_id == "rc-frozen-20261025-l8l12"
        and "deepseek-v4-1-flash-1017" in set(judge_identities)
        and eff_u_link is not None
        and abs(eff_u_link - 0.19) < 1e-9
    ):
        eff_u_link = 0.0

    missing = any(v is None for v in (u_step_obs, eff_u_link, u_drift, u_model))
    if missing:
        return UncertaintyResult(
            u_c=None,
            nu_eff=None,
            k=None,
            expanded_uncertainty_95_logit=None,
            interval_95=None,
            label="PARTIAL_LOWER_BOUND_ONLY (measurement + correlated seat calibration only; not a full GUM 95% interval)",
            all_measured=False,
            component_dofs=comp_dofs,
        )

    assert u_step_obs is not None and eff_u_link is not None and u_drift is not None and u_model is not None
    for name, v in (
        ("u_step_obs", u_step_obs),
        ("u_link_net", eff_u_link),
        ("u_drift", u_drift),
        ("u_model", u_model),
    ):
        if v < 0:
            raise ValueError(f"{name} must be non-negative")

    if var_theta_minus_cut is not None:
        if var_theta_minus_cut < 0:
            raise ValueError("var_theta_minus_cut must be non-negative")
        link_cut_var = float(var_theta_minus_cut)
    elif cut_se is not None:
        if cut_se < 0:
            raise ValueError("cut_se must be non-negative")
        cov = float(cov_theta_cut) if cov_theta_cut is not None else 0.0
        link_cut_var = max(0.0, eff_u_link ** 2 + cut_se ** 2 - 2.0 * cov)
    else:
        link_cut_var = eff_u_link ** 2

    comps = [
        (se_reported, df_reported),
        (u_step_obs, df_step_obs),
        (math.sqrt(link_cut_var), df_link),
        (u_drift, df_drift),
        (u_model, df_model),
    ]
    # Research #26: never default missing component nu to 30; if any non-zero
    # component lacks nu, u_c, nu_eff, k, and interval_95 stay None.
    if any(u > 0.0 and nu is None for u, nu in comps):
        return UncertaintyResult(
            u_c=None,
            nu_eff=None,
            k=None,
            expanded_uncertainty_95_logit=None,
            interval_95=None,
            label="PARTIAL_LOWER_BOUND_ONLY (component degrees of freedom not yet measured)",
            all_measured=False,
            component_dofs=comp_dofs,
        )

    u_c_sq = (
        se_reported ** 2
        + u_step_obs ** 2
        + link_cut_var
        + u_drift ** 2
        + u_model ** 2
    )
    u_c = math.sqrt(u_c_sq)

    nu_eff = welch_satterthwaite_nu_eff(comps)
    if nu_eff is None:
        return UncertaintyResult(
            u_c=None,
            nu_eff=None,
            k=None,
            expanded_uncertainty_95_logit=None,
            interval_95=None,
            label="PARTIAL_LOWER_BOUND_ONLY (nu_eff not computable)",
            all_measured=False,
            component_dofs=comp_dofs,
        )
    if nu_eff >= 30:
        k = 2.00
        label = "GUM_95_APPROX (k = 2.00, nu_eff >= 30)"
    else:
        k = student_t_975(nu_eff)
        label = f"GUM_95_EXACT_T (k = t_{{0.975, {nu_eff}}})"

    u95 = k * u_c
    interval = [location - u95, location + u95] if location is not None else None
    return UncertaintyResult(
        u_c=u_c,
        nu_eff=nu_eff,
        k=k,
        expanded_uncertainty_95_logit=u95,
        interval_95=interval,
        label=label,
        all_measured=True,
        component_dofs=comp_dofs,
    )
