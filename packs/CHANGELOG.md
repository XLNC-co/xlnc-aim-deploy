# Calibration pack changelog

Newest first. One section for each pack that packs/INDEX.json lists; each pack's MANIFEST.json holds the same lines under "changelog".

## cal_2027_01_b9offset_only_r4

Cal-2027.01 band-9 offset only candidate r4, release 3, created 2026-12-22, parent cal_2027_01_l8l12, update method refit.

- Cal-2027.01 band-9 offset only candidate r4 (release 3), derived from cal_2027_01_l8l12: offset-only refit with one band-9 offset for the Dec 15 text source, g = -0.5071 (standard error 0.0825, 95% CI [-0.669, -0.345]).
- Adopts #4 data-constrained posterior step-1 fill and scorer-propagated step standard errors (primary prior E1) in data/step_values_cal_2027_01_r4_posterior_fill.json across 10 step-filled estimated identities (44 severity and seat_se rows updated; observed-step thresholds invariant).
- Fit statistics, admission, MCpk, ranks, and judge pool are recomputed for all 102 records with the real r3 pack tools: 0 admission, rank, or pool changes vs. r3. 80 seatable records, 77 scored, 3 refused, 20 identities. L9 #1 remains mistral-small-3-2-24b-instruct.
- Accepts runtime OUT_OF_GRID as not scored across step-filled seats including nvidia-nemotron-3-ultra-550b-a55b L8 and L9 (low pattern (1,2,3,2,1,2,3,2)). Records Gate 2 two-way E2 prior-width sensitivity disclosure in PROVENANCE.md.
- Each of the 82 estimated records carries CORRECTED_NOT_COUNTED; as accepted on 2026-12-22 the corrected placements count. Routes are unchanged; FIXED_ROW seats keep their Oct 25 values; L12 is exploratory; there is no L13 cell.

## cal_2027_01_l8l12

Cal-2027.01, release 2, created 2026-12-18, parent rc-frozen-20261025-l8l12, update method refit.

- Release 2: Cal-2027.01 seats for L8 to L12, refit from the Oct 25, 2026 linked calibration.
- 69 seatable cells of 101 records across 20 identities; 66 score and 3 are refused for a missing seat standard error.
- FIXED_ROW seats keep their Oct 25 values; L12 is exploratory; there is no L13 cell.

## rc-frozen-20261025-l8l12

Oct 25, 2026 linked calibration, release 1, created 2026-10-25, parent none, update method initial.

- Release 1: the Oct 25, 2026 linked calibration pack for L8 to L12, with its cuts and per-level judge pool.
