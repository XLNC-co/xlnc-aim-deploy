# Comparing two targets scored by the same seats (same-panel comparison)

`python3 -B -m aim.deploy.tools.compare_same_panel --comparison PATH [--format json|text]` compares two targets, A and B, that were scored by the same seats at the same level under the same calibration release. PATH is a `aim.deploy.same_panel_comparison_order.v1` document with the `seat_result.v1` results of A and of B, each one result or `{"texts": [...]}`.

## What is computed

The difference is delta = mean location of A minus mean location of B. Its standard error combines:

- the engine part of each text: by default the corrected engine standard error of the seat scorer, recomputed from each result's judges (information, number of ratings, family group). `"engine_se": "independence"` uses the result's `se_engine` instead. If a result lacks the judge information needed for the corrected engine standard error, the comparison is refused with ENGINE_INPUT_MISSING.
- the seat part: when every seat has the same weight in A and in B, the shared seat severity error cancels exactly. When weights differ, the default weights policy `propagate_difference` adds the residual seat-error difference, sum_i d_i^2 s_i^2 + sum_{i != j} d_i d_j rho_ij s_i s_j with d_i = w_A,i - w_B,i, rho_cal of the level between estimated seats and 0 for a pair with a FIXED_ROW seat. `"weights_policy": "strict_weights"` refuses WEIGHTS_MISMATCH instead.

rho_cal is read from the pack manifest field `rho_cal_by_level`. If the level has no value, the comparison is refused with RHO_CAL_MISSING when the residual seat term needs it.

## Refusals

RESULT_NOT_SCORED, LEVEL_MISMATCH, RELEASE_MISMATCH, PANEL_SEATS_MISMATCH, SEAT_VALUES_MISMATCH, WEIGHTS_MISMATCH (only with strict_weights), ENGINE_INPUT_MISSING, RHO_CAL_MISSING, COMPARE_ORDER_MALFORMED. Exit status 3.

## Disclosures

- Texts are treated as independent of each other; this is not measured.
- Judge-by-text dependence is measured: pooled rho_e = 0.643, 95% CI [0.502, 0.752]; the Mode 1 stop rule stays uncertified. Cross-family judge-pair dependence: mean -0.116, 95% CI [-0.294, 0.072]. Source: measured judge-pair residual correlation, Dec 22, 2026.
- Judge-by-text effects do not cancel between two different targets unless they are the same for both.
- The calibration-error correlation rho_cal is the cross-family value of the level, applied to every pair of estimated seats, including two seats of the same family group, because no same-family rho_cal is published.
- This comparison makes no level claim and is not a credential.
