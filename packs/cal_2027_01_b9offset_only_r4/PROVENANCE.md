# Provenance: cal_2027_01_b9offset_only_r4

Candidate calibration pack, derived from cal_2027_01_l8l12 (Cal-2027.01, release 2). Not approved, unsigned, not a credential.
This is the fourth candidate (r4) of the Release 3 band-9 offset refit. It supersedes r3 by adopting the #4
data-constrained posterior step-1 fill and scorer-propagated step standard errors (primary prior E1).

## What changed

1. Band-9 source offset (inherited from r3): the refit applies one band-9 offset for the Dec 15 text source to the
   band-9 new texts: g = -0.5071, standard error 0.0825 (identity level, 20 identities), 95% CI [-0.669, -0.345].
   The linking engine subtracts the offset from the text location, so the band-9 new texts move up by 0.5071 logit.
2. Posterior step-1 fill and scorer-propagated step standard errors (#4, primary prior E1):
   - Ten step-filled estimated identities receive data-constrained posterior step estimates under primary prior E1
     in data/step_values_cal_2027_01_r4_posterior_fill.json (sha256 0a97b11e73eab4b2e842c78c7399ab3088bbafde21bcd773d395d1155c2b0a29): amazon-ergo-1-0 [step 1], claude-fable-5-2 [1],
     deepseek-v4-1-flash-1214 [1], gemini-4-hydrogen [1, 8], google-gemma-4-26b-a4b-it [1],
     llama-3.3-70b@2026-12-15 [1], nvidia-nemotron-3-ultra-550b-a55b [1, 2, 3, 8], qwen-4-35b-a3b [1],
     qwen-4-max [1], and z-ai-glm-5-3-flash@2026-12-15 [1].
   - Across the 44 estimated rows belonging to those 10 identities, severity_logit (and cal_2027_01_estimate_logit)
     shifts by the exact mean step change (up to 1.9775 logit on nvidia-nemotron-3-ultra-550b-a55b), keeping every
     observed-step scoring threshold invariant (max diff <= 1e-15).
   - Across those same 44 rows, the ad hoc FILL_SD link standard error is replaced by the scorer-propagated posterior
     step standard error, reducing seat_se by 0.0444 to 0.2027 logit while keeping the source term and band-9 offset
     standard error propagation seat_se = sqrt(se_total^2 + u^2) intact.
   - The shared release 2 step file data/step_values_cal_2027_01.json is not edited; r4 points to its own step file
     data/step_values_cal_2027_01_r4_posterior_fill.json.
3. Fit statistics, admission, MCpk, ranks, and judge pool (unchanged vs. r3):
   - Infit, outfit, ptmea_obs, MCpk, and bootstrap MCpk SE are recomputed across all 102 records with the real r3
     pack tools. Admission, refusal reasons, fit gates, ranks at L8 to L12, and the judge pool have 0 changes vs. r3.
   - 11 L9 records that release 2 refused only for PTMEA_OBS_NOT_POSITIVE remain admitted: deepseek-v4-1-flash-1017 (NEW_IDENTITY), deepseek-v4-1-flash-1214 (NEW_IDENTITY), deepseek-v4-pro (NEW_IDENTITY), gemini-4-hydrogen (NEW_IDENTITY), google-gemma-4-26b-a4b-it (NEW_IDENTITY), inkling-2-mini (NEW_IDENTITY), mistral-small-3-2-24b-instruct (FIXED_ROW), nvidia-nemotron-3-5-super-vl-120b-a12b (NEW_IDENTITY), qwen-4-35b-a3b (NEW_IDENTITY), qwen-4-max (NEW_IDENTITY), qwen3-235b-a22b-instruct-2507@2026-12-15 (NEW_IDENTITY).
   - L9 #1 seat remains mistral-small-3-2-24b-instruct (top 3: mistral-small-3-2-24b-instruct,
     qwen3-235b-a22b-instruct-2507@2026-12-15, z-ai-glm-5-3-flash@2026-12-15).
   - FIXED_ROW drift stays as in r3: claude-haiku-5-5 L9 drifts from d = 0.371 to d = 0.514, is refused
     (DRIFT_GE_0.5), and is replaced by claude-haiku-5-5@2026-12-15 L9. All 20 FIXED_ROW own estimates
     (cal_2027_01_estimate_logit) are refreshed with the offset; FIXED_ROW seat values stay the Oct 25 values.
4. Corrected placements count, as accepted on 2026-12-22. Each of the 82 estimated records (seatable or not)
   carries CORRECTED_NOT_COUNTED in placement_tags. The seat loader reads only STEPS_UNIDENTIFIED and LINK_UNSTABLE
   from placement_tags, so CORRECTED_NOT_COUNTED stays in the table and is glossed here.

## Tag gloss

CORRECTED_NOT_COUNTED: the placement uses a source offset, here the band-9 offset for the Dec 15 text source. The
linking engine marks such a placement as corrected and not counted. As accepted on 2026-12-22 the corrected
placements count in this candidate, and each corrected record keeps the tag so the correction stays visible.

## Disclosures

- Runtime OUT_OF_GRID acceptance (2026-12-22): under the posterior step fill, low rating
  patterns on step-filled seats can fall outside the calibrated scoring grid and return OUT_OF_GRID. In particular,
  nvidia-nemotron-3-ultra-550b-a55b L8 and L9 (whose posterior steps 1 to 3 shift down by 4.7 to 6.2 logit) return
  OUT_OF_GRID on the low rating pattern (1,2,3,2,1,2,3,2). OUT_OF_GRID is accepted as "not scored"
  across step-filled seats; this is a runtime scoring refusal rather than a seat admission change.
- Gate 2 two-way E2 prior-width sensitivity disclosure (sealed Oct 25-side drift recompute, 2026-12-22):
  when the posterior step fill is applied symmetrically on both the Oct 25 and Cal-2027.01 sides under primary prior
  E1, 0 of 20 FIXED_ROW refusal or admission decisions change; 1 of 20 drift flags flips
  (z-ai-glm-5-3-flash L10 moves from DRIFT to DRIFT_UNRESOLVED, d = +0.5775 to +0.1095) while staying refused for
  INFIT_ABOVE_1.5 and OUTFIT_ABOVE_1.5. Four cells sit within 0.12 logit of the 0.5 cut (z-ai-glm-5-3-flash L9
  +0.5102, L12 +0.5149, L11 +0.6104; llama-3.3-70b L10 -0.4618). Under the wider E2 Oct 25 prior sensitivity,
  3 additional cells drop below the 0.5 cut (llama-3.3-70b L12 +0.3956, z-ai-glm-5-3-flash L9 +0.4151, and
  z-ai-glm-5-3-flash L12 +0.4198), of which llama-3.3-70b L12 and z-ai-glm-5-3-flash L12 have no other refusal
  reason and would become seatable (dropping their replacement rows). Under primary prior E1 they stay refused.
  This sensitivity reflects missing Oct 25 category 0 to 2 reads for those judges.
- g is estimated in sample: 16 of the 17 seat identities also enter the estimate of g. The largest leave-one-identity-out
  change of a seat severity is 0.016 logit.
- The standard error of g is an identity-level standard error. It treats the 20 identities as independent, but they
  read the same band-9 texts. A text cluster bootstrap would be more honest; it was not run.
- 17 of the 72 seatable estimated seats have no source term after the offset (the pooled between-source term is 0
  for 3 identities and not estimable for 1 identity). Their seat standard error is the link standard error plus the
  offset term only, and may be too small.
- The L8 residual source gap, g8 = +0.174 (standard error 0.094, 95% CI [-0.011, +0.359]), is not corrected, because
  its interval overlaps 0. It stays in the pooled between-source term and is not modeled separately.
- L12 is exploratory. The L12 seat standard error drop comes from band 9 through the pooled between-source term, not
  from L12 data. The per-level between-source term is not estimable at L12.
- Cross-family rho_cal stays positive after the offset (all levels +0.534 to +0.394), so shared calibration error is
  still present and adding judges cannot average it away.
- A seat decision is clear only when its 95% interval, with the combined standard error of the seat and the canonical
  Bayesian boundary estimate, does not overlap the cut. This rule is unchanged.

## What did not change

The routes file, the shared release 2 step file (data/step_values_cal_2027_01.json), and release 2 of the table,
which are kept unchanged. The candidate is release 3 of the table in this folder.

Expected counts: 102 records, 80 seatable, 77 scored, 3 refused, 20 identities.

The pack is unsigned. It is not a credential.
