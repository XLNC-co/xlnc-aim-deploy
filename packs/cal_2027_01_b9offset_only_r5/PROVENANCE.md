# Provenance: cal_2027_01_b9offset_only_r5

Candidate calibration pack, derived from cal_2027_01_b9offset_only_r4 (Cal-2027.01, release 3). Not approved, unsigned, not a credential.
This is the fifth candidate (r5) of the Release 3 band-9 offset refit. It builds on r4 as accepted on 2026-12-22 by folding in two sealed Dec 22 datasets:
(1) 49/51 usable Oct 25-linked HO1 reads on 3 cheap missing seats (inkling-2-mini,
nvidia-nemotron-3-5-super-vl-120b-a12b, qwen-4-35b-a3b) from option_b_and_screens_run_2026-12-22; and
(2) full 234-text Venice.ai calibrations for clef-api (Cloudflare) and google-gemma-4-31b-it (Google) from
clef_gemma4_full_cal_2026-12-22.

## What changed vs. r4

1. HO1 reads folded into 3 cheap seats (49/51 usable reads across bands 10, 11, and 12; 0 band-9 reads):
   - inkling-2-mini (+16 HO1 reads), nvidia-nemotron-3-5-super-vl-120b-a12b (+17 HO1 reads), and
     qwen-4-35b-a3b (+16 HO1 reads) are refit with direct_link4 (pooled tau, band-9 offset g = -0.5071,
     SE = 0.0825), #4 E1 posterior step-1 fill (for qwen-4-35b-a3b, which has 0 k=0 reads), and
     refit_driver (4999 null draws, 400 bootstrap draws).
   - Adding real HO1 reads sharply reduces the between-source uncertainty on L11 under the b9offset_only
     pooled-tau estimator (L11 se_source drops to 0.2312 for inkling-2-mini, 0.1791 for
     nvidia-nemotron-3-5-super-vl-120b-a12b, and 0.2421 for qwen-4-35b-a3b; under per_level_tau=True,
     L11 per-level se_source collapses to 0.0000), pulling L11 seat SEs down across all three seats.
2. Two new full 234-text Venice.ai judges added (both ADMITTED and SCORED at all 5 levels L8 to L12):
   - clef-api (family_group: Cloudflare, 234/234 usable, not_pickable_after: null).
   - google-gemma-4-31b-it (family_group: Google, 234/234 usable, not_pickable_after: null).
   - Both judges have 0 reads in category k=0 and receive the exact #4 data-constrained posterior step-1
     fill and scorer-propagated honest step standard errors under primary prior E1 in data/step_values_cal_2027_01_r5_posterior_fill.json
     (sha256 8c2849c1a0f06ef85048975a23ed76b948476e2a0e8c7fe57aad6dc3268a3505).
3. Cross-family rho_cal_by_level recomputed across all 22 identities (20 r4 identities with updated HO1
   reads plus clef-api and google-gemma-4-31b-it):
   - L8: 0.211, L9: 0.495, L10: 0.501,
     L11: 0.707, L12: 0.406 (all levels: 0.401).
4. Ranks and judge pools recomputed across all 112 records (90 seatable, 87 scored,
   3 refused, 22 identities). The 17 untouched r4 identities retain their exact r4
   severities, standard errors, fit statistics, and MCpk values.

## Runtime surface note for clef-api (Engineering & Process Excellence)

- clef-api uses Venice.ai's /api/v1/decisions endpoint (typed choice menu) with betaModel=true, NOT the
  standard /api/v1/chat/completions surface used by all other hosted seats.
- This is explicitly annotated in ROUTES_HOSTED.json (surface: "venice:/api/v1/decisions", beta_model: true,
  surface_note). Engineering and Process Excellence should decide whether xlnc-aim-deploy adds a runtime
  decisions-surface adapter for clef-api or keeps clef-api excluded from live hosted chat-completions
  dispatch until that adapter is built and verified.

## Preserved r4 rulings and disclosures

- Band-9 source offset: g = -0.5071, standard error 0.0825 (95% CI [-0.669, -0.345]), held fixed from
  r3/r4 (0 band-9 reads in the HO1 addition). Each estimated record carries CORRECTED_NOT_COUNTED; as accepted on 2026-12-22 corrected placements count.
- #4 posterior step-1 fill and scorer-propagated honest step standard errors (primary prior E1): applied
  consistently across all 12 step-filled estimated identities (the 10 r4 step-filled identities including
  updated qwen-4-35b-a3b, plus clef-api and google-gemma-4-31b-it).
- Runtime OUT_OF_GRID acceptance (as accepted on 2026-12-22): OUT_OF_GRID is accepted as "not
  scored" across step-filled seats including nvidia-nemotron-3-ultra-550b-a55b L8 and L9.
- Gate 2 two-way E2 prior-width sensitivity disclosure (inherited from r4): under wider E2 Oct 25 prior
  sensitivity, 3 additional FIXED_ROW cells drop below the 0.5 drift cut (llama-3.3-70b L12,
  z-ai-glm-5-3-flash L9 and L12); under primary prior E1 they stay refused.
- #6 judge-by-text error correlation disclosure (sealed Venice run, 2026-12-22): pooled cross-family
  judge-by-text residual correlation rho_e = 0.643 (95% CI [0.502, 0.752]). Multi-judge panels on the same
  texts share text-level error; adding texts reduces text-level variance more effectively than adding judges
  beyond 3 on a fixed text set.
- PE #1 boundary standard error scope notes (sealed addendum, 2026-12-22): (a) the panel-jackknife term is
  retained in the z denominator; (b) the seat proxy uses Oct 25 judges rather than Release 3 seats; and
  (c) FIXED_ROW placements and the replacement cell use unmeasured leave-own-out locator sets.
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
- Decision rule: a seat decision is clear only when its 95% interval, with the combined standard error of
  the seat and the canonical Bayesian boundary estimate, does not overlap the cut.
- L12 is exploratory. There is no L13 cell.

Expected counts: 112 records, 90 seatable, 87 scored, 3 refused, 22 identities.

The pack is unsigned. It is not a credential.
