# SPDX-License-Identifier: Apache-2.0
# Copyright 2027 XLNC LLC
"""Evaluator cross-check scores (ISO 13528 style z and zeta) for XLNC AIM certificates.

An evaluator is a judge (a model endpoint) that reads anchor texts. The checked
quantity for judge j is its paired severity shift x_j between stored baseline
reads and fresh reads. Scores:

- z against 0 with the panel SD: z_j = x_j / sd(x), sd across judges (ddof=1).
- z against the robust median with the robust spread: (x_j - median) / (1.4826 * MAD).
- zeta against the assigned value 0 (no change, u(x_pt) = 0): zeta_j = x_j / u(x_j),
  where u(x_j) is the posterior SD of the judge's paired shift.
- E_n,j = x_j / U(x_j) with U = 2 u, so E_n = zeta / 2.

Action limits (ISO 13528 convention): |score| <= 2 satisfactory;
2 < |score| < 3 warning (questionable); |score| >= 3 action.

zeta is the primary cross-check; z is reported beside it. Warning and action
scores are flagged for review only. Scores are local surveillance results and
are not printed on a customer certificate unless XLNC decides to print them.
These cross-checks are informed by ISO/IEC 17043; they are not ISO/IEC 17043
proficiency tests.

Offline only. Standard library plus numpy.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

import numpy as np

from aim.deploy import certificate as CERT

SCHEMA = "xlnc.aim.evaluator_crosscheck.v1"
ROBUST_SD_FACTOR = 1.4826
ASSIGNED_VALUE_NO_CHANGE = 0.0
PRIMARY_SCORE = "zeta_vs_zero"
SCOPE_NOTE = (
    "Cross-checks between evaluators using z-scores, informed by ISO/IEC 17043; "
    "these are not ISO/IEC 17043 proficiency tests."
)
LIMITS = (
    "The judge shifts share texts, so they are not independent.",
    "With a small panel, the robust spread is itself uncertain.",
    "A satisfactory score means no change detected for that judge over the checked window. "
    "It does not show long-term stability.",
    "Warning and action scores are flagged for review only; no seat is retired or refit from a score "
    "without a decision by XLNC.",
    "Scores are local surveillance results and are not printed on a customer certificate "
    "unless XLNC decides to print them.",
)


def classify_score(score: Optional[float]) -> Optional[str]:
    """ISO 13528 action limits on |score|."""
    if score is None:
        return None
    a = abs(float(score))
    if a <= 2.0:
        return "satisfactory"
    if a < 3.0:
        return "warning"
    return "action"


def _finite(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(float(x))


def panel_reference(shifts: Sequence[float]) -> dict[str, Any]:
    """Robust median, panel SD (ddof=1) and robust spread (1.4826 x MAD) of judge shifts."""
    v = np.asarray([float(x) for x in shifts], dtype=float)
    if v.size < 2:
        raise CERT.CertificateError("At least two judge shifts are needed for a panel reference")
    med = float(np.median(v))
    mad = float(np.median(np.abs(v - med)))
    return {
        "n_judges": int(v.size),
        "assigned_value_no_change": ASSIGNED_VALUE_NO_CHANGE,
        "robust_median": med,
        "sd_across_judges": float(np.std(v, ddof=1)),
        "robust_sd_norm_mad": ROBUST_SD_FACTOR * mad,
    }


def score_panel(judges: Sequence[Mapping[str, Any]], *, source: Optional[str] = None) -> dict[str, Any]:
    """Score one panel of judge shifts.

    Each judge mapping needs: judge (non-empty str), mean (finite shift in logits),
    posterior_sd (positive finite), and optionally n (pair count).
    """
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for i, j in enumerate(judges):
        if not isinstance(j, Mapping):
            raise CERT.CertificateError(f"judges[{i}] must be a mapping")
        jid = j.get("judge")
        if not isinstance(jid, str) or not jid.strip():
            raise CERT.CertificateError(f"judges[{i}].judge must be a non-empty string")
        if jid in seen:
            raise CERT.CertificateError(f"Duplicate judge {jid!r}")
        seen.add(jid)
        if not _finite(j.get("mean")):
            raise CERT.CertificateError(f"judges[{i}].mean must be a finite number")
        u = j.get("posterior_sd")
        if not _finite(u) or float(u) <= 0.0:
            raise CERT.CertificateError(f"judges[{i}].posterior_sd must be a positive finite number")
        rows.append({"judge": jid, "mean": float(j["mean"]), "posterior_sd": float(u), "n": j.get("n")})

    ref = panel_reference([r["mean"] for r in rows])
    sdj = ref["sd_across_judges"]
    rsd = ref["robust_sd_norm_mad"]
    med = ref["robust_median"]

    out_rows = []
    flags = []
    for r in rows:
        x = r["mean"]
        z0 = x / sdj if sdj > 0 else None
        zr = (x - med) / rsd if rsd > 0 else None
        zeta = x / r["posterior_sd"]
        en = zeta / 2.0
        classes = {
            "z_vs_zero_panel_sd": classify_score(z0),
            "z_vs_robust_median": classify_score(zr),
            "zeta_vs_zero": classify_score(zeta),
        }
        out_rows.append(
            {
                "judge": r["judge"],
                "n": r["n"],
                "mean": x,
                "posterior_sd": r["posterior_sd"],
                "z_vs_zero_panel_sd": z0,
                "z_vs_robust_median": zr,
                "zeta_vs_zero": zeta,
                "e_n": en,
                "classification": classes,
            }
        )
        for name, cls in classes.items():
            if cls in ("warning", "action"):
                flags.append({"judge": r["judge"], "score": name, "classification": cls, "review_only": True})

    return {
        "schema": SCHEMA,
        "source": source,
        "scope_note": SCOPE_NOTE,
        "primary_score": PRIMARY_SCORE,
        "reference": ref,
        "judges": out_rows,
        "review_flags": flags,
        "limits": list(LIMITS),
    }


def score_sources(panels: Mapping[str, Sequence[Mapping[str, Any]]]) -> dict[str, Any]:
    """Score several sources (for example onboarding, HO1, both_sources)."""
    return {
        "schema": SCHEMA,
        "scope_note": SCOPE_NOTE,
        "sources": {name: score_panel(rows, source=name) for name, rows in panels.items()},
    }


def write_crosscheck(path: str | Path, doc: Mapping[str, Any]) -> None:
    Path(path).write_text(json.dumps(doc, indent=2, sort_keys=True, ensure_ascii=True) + "\n", encoding="utf-8")
