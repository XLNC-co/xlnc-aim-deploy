# Comparing two targets scored by the same seats (same-panel comparison)

`python3 -B -m aim.deploy.tools.compare_same_panel --comparison PATH [--format json|text]` compares two targets, A and B, that were scored by the same seats at the same level under the same calibration release. PATH is a `aim.deploy.same_panel_comparison_order.v1` document with the `seat_result.v1` results of A and of B, each one result or `{"texts": [...]}`.

The Seat Scorer page of the local app copies and saves a result as `{"ratings_source": "supplied", "seat_result": {...}}`. The field `seat_result` holds the `seat_result.v1` document as the scorer gave it. You can put the saved object in the comparison as it is, or only the document in its `seat_result` field. When every text states its origin, the output gives it in `ratings_source`.

## What is computed

The difference is delta = mean location of A minus mean location of B. Its standard error combines:

- the engine part of each text: by default the corrected engine standard error of the seat scorer, recomputed from each result's judges (information, number of ratings, family group). `"engine_se": "independence"` uses the result's `se_engine` instead. If a result lacks the judge information needed for the corrected engine standard error, the comparison is refused with ENGINE_INPUT_MISSING.
- the seat part: when every seat has the same weight in A and in B, the shared seat severity error cancels exactly. When weights differ, the default weights policy `propagate_difference` adds the residual seat-error difference, sum_i d_i^2 s_i^2 + sum_{i != j} d_i d_j rho_ij s_i s_j with d_i = w_A,i - w_B,i, rho_cal of the level between estimated seats and 0 for a pair with a FIXED_ROW seat. `"weights_policy": "strict_weights"` refuses WEIGHTS_MISMATCH instead.

rho_cal is read from the field `rho_cal_by_level` in the manifest of the pack the results were scored with. The command finds that pack by the `calibration_version` in the results, among the shipped packs and the packs installed here, and gives its id as `pack_id`. If the pack is not installed here or cannot be read, the comparison is refused with PACK_NOT_AVAILABLE. If the pack has no value for the level, the comparison is refused with RHO_CAL_MISSING when the residual seat term needs it.

You can state your own table in the comparison document: `"rho_cal": {"by_level": {"10": 0.5}}`. It is used instead of the table of the pack, and the pack then need not be installed. The output gives the value in `rho_cal_used` and its origin in `rho_cal_source`: `pack`, or `caller` for your own table. Both are null when the comparison needed no rho_cal.

## Repeat calls or distinct items

Several ratings by one judge can be repeat calls on one text or ratings of distinct items (`ratings_are` in the seat order). Distinct items give a smaller corrected engine standard error. A `seat_result.v1` document does not say which it was, so tell the comparison in one of two ways:

- State it for each side: `"ratings_are": {"a": "distinct_items", "b": "distinct_items"}`. The allowed values are `repeat_calls` and `distinct_items`, and the value covers every text of that side.
- Give the run record (`aim.deploy.run_record.v1`, written by `score_order --record PATH`) in place of the result. The value is then read from the record. A record that was changed after it was written is refused with RECORD_CHANGED. If the document also states a different value for that side, the comparison is refused with RATINGS_ARE_MISMATCH.

If neither gives a value, repeat calls are used and the output says "assumed repeat calls". The output lists the value and its origin for each text in `ratings_are`. If a run record holds made-up ratings from a mock judge, the output starts with the same banner as the record.

## Refusals

RESULT_NOT_SCORED, LEVEL_MISMATCH, RELEASE_MISMATCH, PANEL_SEATS_MISMATCH, SEAT_VALUES_MISMATCH, WEIGHTS_MISMATCH (only with strict_weights), ENGINE_INPUT_MISSING, RHO_CAL_MISSING, PACK_NOT_AVAILABLE, RATINGS_ARE_MISMATCH, RECORD_CHANGED, COMPARE_ORDER_MALFORMED. Exit status 3.

## Disclosures

- Texts are treated as independent of each other; this is not measured.
- Judge-by-text dependence is measured: pooled rho_e = 0.643, 95% CI [0.502, 0.752]; the Mode 1 stop rule stays uncertified. Cross-family judge-pair dependence: mean -0.116, 95% CI [-0.294, 0.072]. Source: measured judge-pair residual correlation, Dec 22, 2026.
- Judge-by-text effects do not cancel between two different targets unless they are the same for both.
- The calibration-error correlation rho_cal is the cross-family value of the level, applied to every pair of estimated seats, including two seats of the same family group, because no same-family rho_cal is published.
- This comparison makes no level claim and is not a credential.
