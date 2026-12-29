# Trust and rigor of the sealed v3.0 banks on the Model of Hierarchical Complexity (MHC) scale

This page describes the two sealed banks, dated Dec 26, 2026, on the Model of Hierarchical Complexity (MHC) scale: the Passive MHC v3.0 narrow-band bank (`data/mhc_passive_narrowband_v3.json`) and the Active MHC v3.0 Two-Tier Family-Scaled Hybrid bank (`data/mhc_active_hybrid_v3.json`). Both are Apache-2.0. Patent pending.

The figures below describe each bank as an instrument on the MHC scale. They are not a level claim, and neither bank is a credential. [docs/MHC_SCALE.md](MHC_SCALE.md) explains the levels of the MHC scale, and [docs/CERTAINTY.md](CERTAINTY.md) gives the limits of the Cal-2027.01 seat results.

## Passive MHC v3.0 narrow-band bank

The passive bank measures where a job-task text sits on the MHC scale. It holds 24 admitted items: 21 narrow-band items and 3 universal equating anchors. The narrow-band items span the boundaries 7|8 through 12|13 and fill 17 of the 36 boundary-by-facet cells.

- **Adaptive calls.** On 276 texts, a two-stage adaptive procedure with disjoint judges used 12.0 mean calls per text at the 99 percent stopping setting, against 64 calls per text for the fully crossed baseline. That is a call reduction of 81.2 percent, with a mean absolute error of 0.268 logits against the full placement.
- **Blind back-translation audit.** Three blind raters audited 11 items. Their mean boundary agreement with the intended boundary was a quadratic weighted kappa of 0.9173, and their mean inter-rater boundary agreement was 0.8441. Facet agreement (Fleiss kappa) was 1.0000, and agreement on the computer-science primitive was 1.0000. Agreement on the occupational code was 0.1111, and 8 of the 11 audited items passed the two-of-three rule.
- **Format check.** Format differential item functioning passed for 16 of 16 tested items.
- **Construct-irrelevant variance.** The three-factor audit passed for 48 of 48 item-by-factor checks: 16 items on each of jargon density, length and stylistic polish.
- **Domain routing.** Across 52 item-by-domain checks on four domains, 9 passed, 30 were disclosed and 13 were routed around for that domain. Dual MCpk uses this result: an item with a disclosed negative Item MCpk margin for a domain is routed around that domain.

## Active MHC v3.0 Two-Tier Family-Scaled Hybrid bank

The active bank probes a candidate model on the MHC scale. The shipped pack holds 5 Tier 1 anchors scored on the 0 to 8 scale and 60 Tier 2 probes scored 0, 1 or 2. The figures below are for the 15-item strict audited hybrid set: the 5 Tier 1 anchors plus 10 Tier 2 probes.

- **Replay.** In a replay of the Two-Tier hybrid procedure, the 15-item set used 6.5 mean probes, reached 87.5 percent cut accuracy, and had a root mean square error of 0.3297 against the full location.
- **Construct-irrelevant variance.** Response-side construct-irrelevant variance passed for 59 of 60 checks (98.33 percent).
- **Invariance.** Domain-matched differential item functioning and isomorphic checks passed for 72 of 90 (80.0 percent).
- **Local independence.** The mean within-stage residual correlation (Q3) was 0.0656.
- **Span.** The native span of 7.0087 logits is the span of all 60 Tier 2 probes. The strict audited Tier 2 set spans 3.6960 native logits.
- **Caveat on stage order.** The stage-order check (G1) did not reach its threshold of +0.70: the correlation on the strict audited probes was +0.5997. Neither audited L8 Tier 2 probe cleared every differential-item-functioning and isomorphic check, so in the strict set L8 is covered by the Tier 1 anchors.

## Precision of the Passive MHC v3.0 bank

Single-text precision is the precision of one text (M = 1). A batch of several texts is more precise, because each added text adds information. The table gives the 99 percent combined confidence-interval half-widths, by number of judges (J) and number of item reads (K), as sealed in the bank.

| stage | J | K | half-width, one text (M = 1) | half-width, two texts (M = 2) |
|---|---|---|---|---|
| L8 | 4 | 12 | +/-0.9770 | +/-0.7511 |
| L9 | 4 | 12 | +/-0.8830 | +/-0.6996 |
| L10 | 4 | 12 | +/-0.9038 | +/-0.7409 |
| L11 | 4 | 12 | +/-1.0702 | +/-0.8642 |
| L12 | 4 | 12 | +/-1.6638 | +/-1.2875 |
| L8 | 4 | 16 | +/-0.9278 | +/-0.7189 |
| L9 | 4 | 16 | +/-0.8425 | +/-0.6738 |
| L10 | 4 | 16 | +/-0.8673 | +/-0.7184 |
| L11 | 4 | 16 | +/-1.0246 | +/-0.8358 |
| L12 | 4 | 16 | +/-1.5823 | +/-1.2349 |
| L8 | 8 | 12 | +/-0.9133 | +/-0.6999 |
| L9 | 8 | 12 | +/-0.8313 | +/-0.6596 |
| L10 | 8 | 12 | +/-0.8590 | +/-0.7082 |
| L11 | 8 | 12 | +/-1.0193 | +/-0.8292 |
| L12 | 8 | 12 | +/-1.5739 | +/-1.2238 |
| L8 | 8 | 16 | +/-0.8605 | +/-0.6652 |
| L9 | 8 | 16 | +/-0.7882 | +/-0.6321 |
| L10 | 8 | 16 | +/-0.8205 | +/-0.6847 |
| L11 | 8 | 16 | +/-0.9713 | +/-0.7996 |
| L12 | 8 | 16 | +/-1.4874 | +/-1.1682 |

With 4 judges and 16 item reads, the single-text half-width is +/-0.8425 to +/-0.9278 at L8 to L10, +/-1.0246 at L11 and +/-1.5823 at L12. One text does not reach a half-width of +/-1.00 at L11 or L12 in any row of this table. L12 is the least precise stage, because the boundary standard error there is the largest and the item information is the smallest.

## Precision of the Active MHC v3.0 Hybrid bank

For the 15-item strict audited hybrid set, the replay gave a mean total standard error of 0.1916 and a mean 99 percent combined confidence-interval half-width of +/-0.5584. The total standard error combines the measurement standard error with the standard error of the link between the Tier 2 probes and the Tier 1 anchors.

In the same single-session replay, the combined confidence interval cleared the nearest boundary for 40.0 percent of performers at 95 percent and for 5.0 percent of performers at 99 percent. Most single sessions therefore do not settle which side of a boundary a performer is on, and a result near a boundary should be read with its interval.

The stage-order caveat applies here too. The stage-order check reached a correlation of +0.5997 on the strict audited probes, below its threshold of +0.70, and L8 in the strict set is covered by the Tier 1 anchors, because neither audited L8 Tier 2 probe cleared every differential-item-functioning and isomorphic check.

## Admission rule and Dual MCpk

An item is rejected when its infit or outfit mean square is above 1.50. A mean square below 0.50 is acceptable. An item is also rejected for multidimensionality or a same-boundary residual correlation above 0.25, for differential item functioning, and for a negative point-measure correlation.

Dual MCpk keeps two ranking indices apart. Judge MCpk orders judges, and Item MCpk orders items. Neither is a pass mark or a credential. For location estimation, the next item is chosen near the current location estimate among items that pass the quality gate, preferring the higher Item MCpk. For a decision against a business standard, the target is that standard rather than the current estimate.

## How instrument quality stays apart from location

The Rasch admission rule and Dual MCpk decide which items and judges may measure on the MHC scale. These checks act on the instrument. The location of the measured text or model is then estimated on the shared MHC scale from the admitted items, with its standard error, so a difference in how well an item or judge fits is not read as a difference in location.

## Independent reviews and feedback

Independent reviews of AIM Deploy are recorded in [docs/reviews/](reviews/README.md). Each review names the exact commit it examined and lists the findings, XLNC's point-by-point response, and links to the Issues, pull requests and commits that fixed each finding. A review records what a reviewer found and how XLNC responded. It is not an approval of AIM Deploy or of any calibration pack.

Report a bug in [Issues](https://github.com/XLNC-co/xlnc-aim-deploy/issues). Ask a question or give feedback in [Discussions](https://github.com/XLNC-co/xlnc-aim-deploy/discussions).
