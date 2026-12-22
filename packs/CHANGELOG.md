# Calibration pack changelog

Newest first. One section for each pack that packs/INDEX.json lists; each pack's MANIFEST.json holds the same lines under "changelog".

## cal_2027_01_b9offset_only_r5

Cal-2027.01 band-9 offset only candidate r5, release 3, created 2026-12-22, parent cal_2027_01_b9offset_only_r4, update method refit.

- Cal-2027.01 band-9 offset only candidate r5 (release 3), derived from cal_2027_01_b9offset_only_r4: preserves band-9 offset g = -0.5071 (SE 0.0825), #4 posterior step-1 fill and honest SEs (primary prior E1), OUT_OF_GRID accepted as not scored, #6 disclosure (pooled rho_e = 0.643), and PE #1 scope notes.
- Folds in 49/51 usable Dec 22 HO1 reads on 3 cheap missing seats (inkling-2-mini 16/17, nvidia-nemotron-3-5-super-vl-120b-a12b 17/17, qwen-4-35b-a3b 16/17), sharply reducing L11 seat SEs (to 0.2855, 0.2179, and 0.2649 under pooled tau).
- Adds full 234-text Venice.ai calibrations for clef-api (Cloudflare, Venice /api/v1/decisions with betaModel=true; annotated in ROUTES_HOSTED.json and PROVENANCE.md) and google-gemma-4-31b-it (Google), both ADMITTED and SCORED across L8 to L12 with #4 E1 posterior step-1 fill.
- Recomputes cross-family rho_cal_by_level across all 22 identities: L8=0.211, L9=0.495, L10=0.501, L11=0.707, L12=0.406.
- Recomputes ranks and judge pool across all 112 records: 90 seatable, 87 scored, 3 refused, 22 identities.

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
