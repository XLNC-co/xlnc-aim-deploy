# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Display-only Likely MHC Stage mapping from the Oct 25 linked cuts.

Standard library only. Reads the cut file through the certified loader and maps a
logit with cuts_source.order_of. This is not a certified level claim.
"""
import math
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

DISPLAY_ONLY_NOTE = "Display only from Oct 25 linked cuts; not a certified level claim."

# Canonical names from docs/MHC_SCALE.md.
LEVEL_LABELS = {
    7: "Preoperational",
    8: "Primary",
    9: "Concrete",
    10: "Abstract",
    11: "Formal",
    12: "Systematic",
    13: "Metasystematic",
}

LEVEL_QUALIFIERS = {
    8: "display only",
    9: "display only",
    10: "held claim",
    11: "held claim",
    12: "not covered",
    13: "display only",
}


def _cuts():
    from aim.deploy.cut_se import load_cut_se
    return load_cut_se()


def _label(level):
    return LEVEL_LABELS.get(int(level), "L%s" % level)


def _qualifier(level):
    return LEVEL_QUALIFIERS.get(int(level))


def stage_scale(scale_id):
    """Config payload for the MHC scale, or None for any other scale."""
    if scale_id != "mhc":
        return None
    cuts = _cuts()
    rows = []
    for order in sorted(cuts.lower_cuts):
        lower_level = order - 1
        rows.append({
            "boundary": cuts.status_basis[order][0],
            "logit": float(cuts.lower_cuts[order]),
            "lower_level": lower_level,
            "upper_level": order,
        })
    rows.sort(key=lambda row: row["logit"])
    levels = []
    for level in range(8, 14):
        levels.append({
            "level": level,
            "label": _label(level),
            "qualifier": _qualifier(level),
        })
    return {
        "scale_id": "mhc",
        "cuts": rows,
        "levels": levels,
        "display_only_note": DISPLAY_ONLY_NOTE,
    }


def stage_for_logit(logit):
    if not isinstance(logit, (int, float)) or isinstance(logit, bool):
        return None
    cuts = _cuts()
    level = int(cuts.order_of(float(logit)))
    label = _label(level)
    qualifier = _qualifier(level)
    display = "L%d %s (display only)" % (level, label)
    return {
        "level": level,
        "label": label,
        "qualifier": qualifier,
        "display": display,
    }


def stage_ci_for_range(low, high):
    if not isinstance(low, (int, float)) or isinstance(low, bool):
        return None
    if not isinstance(high, (int, float)) or isinstance(high, bool):
        return None
    cuts = _cuts()
    low_level = int(cuts.order_of(float(low)))
    high_level = int(cuts.order_of(float(high)))
    low_label = _label(low_level)
    high_label = _label(high_level)
    display = "L%d %s to L%d %s (display only)" % (low_level, low_label, high_level, high_label)
    return {
        "low_level": low_level,
        "low_label": low_label,
        "high_level": high_level,
        "high_label": high_label,
        "display": display,
    }


def levels_covering(low, high):
    """Inclusive MHC levels touched by a closed logit interval."""
    mapped = stage_ci_for_range(low, high)
    if mapped is None:
        return []
    start = min(mapped["low_level"], mapped["high_level"])
    end = max(mapped["low_level"], mapped["high_level"])
    return [level for level in range(start, end + 1) if 8 <= level <= 12]


def attach_stage_fields(payload, *, scale_id, location=None, range_low=None, range_high=None):
    """Add stage and stage_ci to a dict. Non-MHC scales get null."""
    if not isinstance(payload, dict):
        return payload
    if scale_id != "mhc":
        payload["stage"] = None
        payload["stage_ci"] = None
        return payload
    payload["stage"] = stage_for_logit(location) if location is not None else None
    if range_low is not None and range_high is not None:
        payload["stage_ci"] = stage_ci_for_range(range_low, range_high)
    else:
        payload["stage_ci"] = None
    return payload


def _finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def interval_within_single_stage(theta, se, z):
    """True only when the whole interval lies inside one bounded MHC stage.

    Uses the same cuts as the displayed continuum. Stages are [lower, upper).
    The open-ended outer stages have no pair of cut boundaries.
    """
    if not all(_finite(v) for v in (theta, se, z)) or se < 0 or z <= 0:
        return False
    low = float(theta) - float(z) * float(se)
    high = float(theta) + float(z) * float(se)
    if not (math.isfinite(low) and math.isfinite(high)):
        return False
    cuts = _cuts()
    level = int(cuts.order_of(float(theta)))
    lower = cuts.lower(level)
    upper = cuts.upper(level)
    if lower is None or upper is None:
        return False
    return float(lower) <= low and high < float(upper)
