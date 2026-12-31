# Trust and rigor of the published, hash-pinned v3.0 banks on the Model of Hierarchical Complexity (MHC) scale

This page describes the two published, hash-pinned banks, dated Dec 26, 2026, on the Model of Hierarchical Complexity (MHC) scale: the Passive MHC v3.0 narrow-band bank (`data/mhc_passive_narrowband_v3.json`) and the Active MHC v3.0 Two-Tier Family-Scaled Hybrid bank (`data/mhc_active_hybrid_v3.json`). Both are Apache-2.0. Patent pending. The published bank prompts are public, so a model may have seen them in training. Use private hold-out items where that matters.

The figures below describe each bank as an instrument on the MHC scale. They are not a level claim, and neither bank is a credential. [docs/MHC_SCALE.md](MHC_SCALE.md) explains the levels of the MHC scale, and [docs/CERTAINTY.md](CERTAINTY.md) gives the limits of the Cal-2027.01 seat results.

## Passive MHC v3.0 narrow-band bank

The passive bank measures where a job-task text sits on the MHC scale. It holds 24 admitted items: 21 narrow-band items and 3 universal equating anchors. The narrow-band items span the boundaries 7|8 through 12|13 and fill 17 of the 36 boundary-by-facet cells.

- **Calls per text.** On 276 texts, a two-stage design used 12 calls per text against 64 for the fully crossed baseline, 81.2 percent fewer. No text stopped after stage 1, so the saving comes from the shorter design and not from early stopping. Against the 64-call placement from the same bank, the mean absolute difference was 0.268 logits. That is agreement with the longer version of the same instrument, not accuracy against an outside standard. These figures are for the 99 percent setting, and the two stages used disjoint judges. At the 95 percent setting the mean was 11.95 calls, and no text stopped after stage 1 there either.
- **Back-translation audit.** Three LLM raters that did not see the intended boundary audited 11 of the 24 items. They are also judges in XLNC's calibrations, so this is not an independent or human expert review. Their mean boundary agreement with the intended boundary was a quadratic weighted kappa of 0.9173, and their mean inter-rater boundary agreement was 0.8441. Facet agreement (Fleiss kappa) was 1.0000, and agreement on the computer-science primitive was 1.0000. Agreement on the occupational code was 0.1111, and 8 of the 11 audited items passed the two-of-three rule. The data file stores this audit under the key `blind_sme_backtranslation_summary`. The raters were not human subject matter experts; the key name stays until the next bank version.
- **Format check.** Format differential item functioning passed for 16 of 16 tested items.
- **Construct-irrelevant variance.** The three-factor audit passed for 48 of 48 item-by-factor checks: 16 items on each of jargon density, length and stylistic polish.
- **Domain routing.** Across 52 item-by-domain checks on four domains, 9 passed, 30 were disclosed and 13 were routed around for that domain. Dual MCpk uses this result: an item with a disclosed negative Item MCpk margin for a domain is routed around that domain.

## Active MHC v3.0 Two-Tier Family-Scaled Hybrid bank

The active bank probes a candidate model on the MHC scale. The shipped pack holds 5 Tier 1 anchors scored on the 0 to 8 scale and 60 Tier 2 probes scored 0, 1 or 2. The figures below are for the 15-item strict audited hybrid set: the 5 Tier 1 anchors plus 10 Tier 2 probes.

- **Replay.** In a replay of the Two-Tier hybrid procedure, the 15-item set used 6.5 mean probes and had a root mean square error of 0.3297 against the full-bank location. In a replay, it agreed with the full-bank placement on the side of the cut for 87.5 percent of performers. This is agreement with the same bank, not accuracy against an outside standard. The number of performers and a standard error for this figure are not published.
- **Construct-irrelevant variance.** Response-side construct-irrelevant variance passed for 59 of 60 checks (98.33 percent).
- **Invariance.** Domain-matched differential item functioning and isomorphic checks passed for 72 of 90 (80.0 percent).
- **Local independence.** The mean within-stage residual correlation (Q3) was 0.0656.
- **Span.** The native span of 7.0087 logits is the span of all 60 Tier 2 probes. The strict audited Tier 2 set spans 3.6960 native logits.
- **Caveat on stage order.** The stage-order check (G1) did not reach its threshold of +0.70: the correlation on the strict audited probes was +0.5997. Neither audited L8 Tier 2 probe cleared every differential-item-functioning and isomorphic check, so in the strict set L8 is covered by the Tier 1 anchors.

## Precision of the Passive MHC v3.0 bank

Single-text precision is the precision of one text (M = 1). A batch of several texts is more precise, because each added text adds information. The table gives the 99 percent combined confidence-interval half-widths, by number of judges (J) and number of item reads (K), with two sets of boundary standard errors. The r5 columns are as published in the bank. The Oct 25 columns combine the bank's published reading standard errors with the Oct 25 cut standard errors, and are given to two decimals.

These half-widths use the r5 boundary standard errors (`data/mhc_boundary_se_r5_v1.json`), an exploratory candidate set that is awaiting approval. With the Oct 25, 2026 cut standard errors that the Oct 25 cuts use (`data/cut_se_cert_r2.json`), the one-text half-widths with 4 judges and 16 item reads are +/-1.85, 1.72, 1.45, 1.26 and 1.65 at L8 to L12.

The Oct 25 file gives its standard errors at the 8|9 and 12|13 boundaries, which the L8 and L12 rows use, as display only. They are shown here for comparison and support no level claim.

| stage | J | K | r5, one text (M = 1) | r5, two texts (M = 2) | Oct 25, one text (M = 1) | Oct 25, two texts (M = 2) |
|---|---|---|---|---|---|---|
| L8 | 4 | 12 | +/-0.9770 | +/-0.7511 | +/-1.88 | +/-1.77 |
| L9 | 4 | 12 | +/-0.8830 | +/-0.6996 | +/-1.74 | +/-1.66 |
| L10 | 4 | 12 | +/-0.9038 | +/-0.7409 | +/-1.48 | +/-1.38 |
| L11 | 4 | 12 | +/-1.0702 | +/-0.8642 | +/-1.30 | +/-1.14 |
| L12 | 4 | 12 | +/-1.6638 | +/-1.2875 | +/-1.73 | +/-1.37 |
| L8 | 4 | 16 | +/-0.9278 | +/-0.7189 | +/-1.85 | +/-1.76 |
| L9 | 4 | 16 | +/-0.8425 | +/-0.6738 | +/-1.72 | +/-1.65 |
| L10 | 4 | 16 | +/-0.8673 | +/-0.7184 | +/-1.45 | +/-1.37 |
| L11 | 4 | 16 | +/-1.0246 | +/-0.8358 | +/-1.26 | +/-1.12 |
| L12 | 4 | 16 | +/-1.5823 | +/-1.2349 | +/-1.65 | +/-1.32 |
| L8 | 8 | 12 | +/-0.9133 | +/-0.6999 | +/-1.85 | +/-1.75 |
| L9 | 8 | 12 | +/-0.8313 | +/-0.6596 | +/-1.72 | +/-1.64 |
| L10 | 8 | 12 | +/-0.8590 | +/-0.7082 | +/-1.45 | +/-1.36 |
| L11 | 8 | 12 | +/-1.0193 | +/-0.8292 | +/-1.26 | +/-1.11 |
| L12 | 8 | 12 | +/-1.5739 | +/-1.2238 | +/-1.64 | +/-1.31 |
| L8 | 8 | 16 | +/-0.8605 | +/-0.6652 | +/-1.82 | +/-1.74 |
| L9 | 8 | 16 | +/-0.7882 | +/-0.6321 | +/-1.70 | +/-1.63 |
| L10 | 8 | 16 | +/-0.8205 | +/-0.6847 | +/-1.43 | +/-1.35 |
| L11 | 8 | 16 | +/-0.9713 | +/-0.7996 | +/-1.22 | +/-1.09 |
| L12 | 8 | 16 | +/-1.4874 | +/-1.1682 | +/-1.56 | +/-1.26 |

With the r5 set, 4 judges and 16 item reads, the single-text half-width is +/-0.8425 to +/-0.9278 at L8 to L10, +/-1.0246 at L11 and +/-1.5823 at L12. One text reaches a half-width of +/-1.00 at L11 only with 8 judges and 16 item reads, and does not reach it at L12 in any row. L12 is the least precise stage with this set, because its boundary standard error is the largest there and the item information is the smallest. With the Oct 25 set, one text does not reach +/-1.00 at any level in any row, and L8 is the least precise stage.

## Precision of the Active MHC v3.0 Hybrid bank

For the 15-item strict audited hybrid set, the replay gave a mean total standard error of 0.1916 and a mean 99 percent combined confidence-interval half-width of +/-0.5584. The total standard error combines the measurement standard error with the standard error of the link between the Tier 2 probes and the Tier 1 anchors. The combined interval also uses the same r5 boundary standard errors as the passive bank, so the exploratory status described above applies to it and to the replay percentages below. It has not been recomputed with the Oct 25 set.

In the same single-session replay, the combined confidence interval cleared the nearest boundary for 40.0 percent of performers at 95 percent and for 5.0 percent of performers at 99 percent. Most single sessions therefore do not settle which side of a boundary a performer is on, and a result near a boundary should be read with its interval.

The stage-order caveat applies here too. The stage-order check reached a correlation of +0.5997 on the strict audited probes, below its threshold of +0.70, and L8 in the strict set is covered by the Tier 1 anchors, because neither audited L8 Tier 2 probe cleared every differential-item-functioning and isomorphic check.

## Known weaknesses

- **Category order.** 16 of 24 passive items have disordered category steps.
- **Passive local dependence.** Within one judge, the mean residual correlation between items is 0.18 and the largest is 0.64, so 16 item reads by that judge carry the information of about 4.4 independent reads.
- **Active local dependence.** The active bank's largest within-stage residual correlation is 0.5743, against the mean of 0.0656 given above.
- **Figures without a standard error.** These bank summary figures on this page are published without a standard error: 87.5 percent, 81.2 percent, 0.268 logits, 0.3297 logits and the kappa of 0.9173. Every measured location carries its standard error and its calibration date.

## Known limits

- **Dimensionality.** In XLNC's confirmatory calibration study, five of six pre-registered gates passed and the unidimensionality gate failed: the ratings may reflect more than one dimension. A check against outside human experts is not complete. The gate result is for the study's own [public dataset](https://doi.org/10.5281/zenodo.25736936). It is not a test of the packs or banks in this repository.

## Reading the variance share in docs/CERTAINTY.md

Variance share is 1 - (engine SE / reported SE)^2, the part of the reported variance added by the seat standard error and the local-dependence correction together. For judges with a small seat standard error, nearly all of it is the local-dependence correction.

For the example order `data/seat_orders/order_l10.json`, the engine SE is 0.424, the seat SE is 0.055 and the reported SE is 0.841. The variance share is 0.746, and the seat SE alone is 0.004 of the reported variance. A smaller seat SE would therefore narrow that result very little. [REDUCING_UNCERTAINTY.md](REDUCING_UNCERTAINTY.md) shows what narrows a range.

## Admission rule and Dual MCpk

An item is rejected when its infit or outfit mean square is above 1.50. A mean square below 0.50 is acceptable. An item is also rejected for multidimensionality or a same-boundary residual correlation above 0.25, for differential item functioning, and for a negative point-measure correlation.

Dual MCpk keeps two ranking indices apart. Judge MCpk orders judges, and Item MCpk orders items. Neither is a pass mark or a credential. For location estimation, the next item is chosen near the current location estimate among items that pass the quality gate, preferring the higher Item MCpk. For a decision against a business standard, the target is that standard rather than the current estimate.

## How instrument quality stays apart from location

The Rasch admission rule and Dual MCpk decide which items and judges may measure on the MHC scale. These checks act on the instrument. The location of the measured text or model is then estimated on the shared MHC scale from the admitted items, with its standard error, so a difference in how well an item or judge fits is not read as a difference in location.

## Independent reviews and feedback

Independent reviews of AIM Deploy are recorded in [docs/reviews/](reviews/README.md). Each review names the exact commit it examined and lists the findings, XLNC's point-by-point response, and links to the Issues, pull requests and commits that fixed each finding. A review records what a reviewer found and how XLNC responded. It is not an approval of AIM Deploy or of any calibration pack.

Report a bug in [Issues](https://github.com/XLNC-co/xlnc-aim-deploy/issues). Ask a question or give feedback in [Discussions](https://github.com/XLNC-co/xlnc-aim-deploy/discussions).
