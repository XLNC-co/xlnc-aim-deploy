# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""PLACEHOLDER scoring. This is NOT the release scorer and NOT a measurement.
No cut scores appear anywhere in this file and none are invented.

Not built yet: call the release's estimate_theta_with_caller_severities on
(judge, steps, 0 to 8 category) ratings plus the caller's severities; match it to 1e-9.
Severity sign: positive means a harsh judge. The scorer takes the negative of this value; this preview's placeholder score does not use severities.
The stub applies NO sign and does not use the severities in the score."""
import math


def placeholder_score(categories):
    n = len(categories)
    if n == 0:
        return {"state": "NO_SCOREABLE_READS", "location": None, "standard_error": None, "n_scoreable": 0}
    if len(set(categories)) == 1:
        return {"state": "EXTREME", "location": None, "standard_error": None, "n_scoreable": n}
    mean = sum(categories) / n
    if n < 2:
        se = None
    else:
        var = sum((c - mean) ** 2 for c in categories) / (n - 1)
        se = math.sqrt(var / n)
    return {
        "state": "PLACEHOLDER",
        "location": round(mean, 4),
        "standard_error": None if se is None else round(se, 4),
        "n_scoreable": n,
    }
