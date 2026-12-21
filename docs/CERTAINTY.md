# How certain the Cal-2027.01 results are

This file states what is known about how uncertain each result is and what the stated standard error leaves out. It does not show that the results are right. Each result is scored at one level, L8 to L12, of the Model of Hierarchical Complexity (MHC) scale. Most numbers in this file come from a script in `tools/certainty/` with a fixed seed, or from the published table. The numbers of the section "Seat versus fit" and of the second stress run come from files that are not in this repository, and those sections say so.

Each comparison below uses only the rating patterns that both sides score. The number of patterns left out, and why, is given beside each table.

## Limits

Every seatable MCpk is negative; the MCpk gap between rank 1 and rank 2 is smaller than rank 1's own MCpk standard error at 4 of the 5 levels and smaller than the standard error of the gap at all 5; 58 of the 69 seatable cells carry the OVERFIT tag; and one model family signed the calibration off, with no review by a second model family.

In the form used here one part of MCpk is never above zero, so MCpk is never above zero: the sign is not a verdict on a judge, and MCpk does not say how good a judge is.

13 seatable cells have fewer than 30 reads, among them every L12 cell, and 11 have a point-measure correlation below 0.2; four rank 1 cells are among them: `nvidia-nemotron-3-5-lightning-30b-a3b` at L9 and `mistral-small-3-2-24b-instruct` at L10 and L11 (point-measure correlation below 0.2), and `deepseek-v4-pro` at L12 (fewer than 30 reads).

For 10 identities (36 seatable cells) one or more step values were filled in and not estimated.

No independent party has checked these numbers, and there is no external validity evidence.

L12 is exploratory, and at every level, L8 and L9 included, a seat result is a location and a range only.

A result holds only if the caller names the right level, and there is no rule for a text whose level is not known; the cut values in this repository belong to the Oct 25 pack and were not set for seat results, so a seat location must not be compared with them to name a level.

The fit, the admission of each cell and its MCpk used one set of step values, and the seat uses another for those 10 identities; the section "Seat versus fit" gives the size of the difference.

This MCpk does not include a check of whether a judge's ratings measure more than one thing.

Three identities stop being pickable in December 2026 (from 2026-12-23T00:00:00Z, 2026-12-28T00:00:00Z and 2026-12-29T00:00:00Z); from the last instant the picker can seat 15, 5, 12, 14 and 11 judges at L8 to L12.

No dependence between judges was measured, so a result from two or more judges treats them as independent without evidence.

Three seatable cells have no seat standard error and are refused: `llama-3.3-70b` at L9 (rank 2), L10 (rank 4) and L11 (rank 8).

Three further checks named in the calibration's own record were still pending on Dec 18, 2026, and the 15 cells of the three identities added that day (`claude-fable-5-2`, `qwen-4-max` and `gemini-4-hydrogen`; 12 of the 15 are seatable) were not checked from their raw reads.

The 0.084 frame link term and the 0.19 link allowance are not part of the reported standard error; the section "Where the standard error comes from" shows what each would add.

Several ratings of one text by one judge are treated as independent. The release 1 stopping test has a term for the dependence between a judge and a text, set to a placeholder value; with that term the standard error would be larger, and the section "Where the standard error comes from" shows by how much for the example orders.

The standard error does not include any uncertainty in the step values, and a filled-in step has no estimate behind it at all.

The OVERFIT tag marks ratings that were more predictable than the model expects, which can make a standard error look smaller than it is; the size of that effect was not measured, and the reported standard error is not adjusted for it.

This repository does not publish the rule that turns a judge's reading of a text into a category from 0 to 8, so ratings must already be in the categories the calibration used.

LINK_UNSTABLE is a flag for an identity, not for one level: a result prints it at every level where that identity has a seat, and it does not say that the link is weaker at one level than at another.

## Seat versus fit

The numbers of this section were computed from files that are not in this repository. No script here reproduces them.

For each seatable cell of an identity with a filled-in step, the pattern set P27 is scored once with the seat and once with the step values and the shift that the fit used; the table gives the difference in location.

Pattern set P27, seed 20261219: (0,1,2,3), (4,4,4,4), (4,5,4,5), (2,6,3,5,4,4), (8,7,8,6), (0,0,0,1) and (8,8,8,7), and 20 patterns of four ratings drawn with `random.Random(20261219)`, one `randint(0, 8)` for each rating: (5,8,8,5), (8,2,2,3), (5,7,2,7), (7,8,1,5), (8,2,6,4), (3,7,4,5), (1,3,7,3), (7,1,0,0), (6,1,3,6), (7,5,8,1), (7,1,4,8), (5,8,5,7), (0,2,8,1), (1,0,0,1), (0,6,3,0), (7,4,6,0), (6,2,4,4), (0,7,8,3), (6,1,1,0) and (2,5,4,8).

| level | rank | judge | patterns both sides score | left out: EXTREME_PATTERN | left out: OUT_OF_GRID | left out: refused seat | largest absolute location difference, over the patterns both sides score | mean absolute location difference, over the patterns both sides score |
|---|---|---|---|---|---|---|---|---|
| L8 | 2 | `llama-3.3-70b@2026-12-15` | 26 | 0 | 1 | 0 | 1.582 | 0.163 |
| L8 | 3 | `qwen-4-max` | 26 | 0 | 1 | 0 | 2.745 | 0.237 |
| L8 | 4 | `amazon-ergo-1-0` | 26 | 0 | 1 | 0 | 2.726 | 0.217 |
| L8 | 5 | `gemini-4-hydrogen` | 26 | 0 | 1 | 0 | 2.301 | 0.319 |
| L8 | 6 | `claude-fable-5-2` | 26 | 0 | 1 | 0 | 2.490 | 0.206 |
| L8 | 8 | `z-ai-glm-5-3-flash@2026-12-15` | 25 | 0 | 2 | 0 | 0.725 | 0.115 |
| L8 | 10 | `qwen-4-35b-a3b` | 25 | 0 | 2 | 0 | 0.788 | 0.116 |
| L8 | 15 | `google-gemma-4-26b-a4b-it` | 25 | 0 | 2 | 0 | 0.752 | 0.113 |
| L8 | 16 | `deepseek-v4-1-flash-1214` | 25 | 0 | 2 | 0 | 0.831 | 0.127 |
| L8 | 18 | `nvidia-nemotron-3-ultra-550b-a55b` | 27 | 0 | 0 | 0 | 1.608 | 0.474 |
| L9 | 3 | `claude-fable-5-2` | 26 | 0 | 1 | 0 | 2.490 | 0.206 |
| L9 | 4 | `z-ai-glm-5-3-flash@2026-12-15` | 25 | 0 | 2 | 0 | 0.725 | 0.115 |
| L9 | 5 | `amazon-ergo-1-0` | 25 | 0 | 2 | 0 | 0.776 | 0.116 |
| L9 | 7 | `nvidia-nemotron-3-ultra-550b-a55b` | 27 | 0 | 0 | 0 | 1.608 | 0.474 |
| L10 | 5 | `amazon-ergo-1-0` | 25 | 0 | 2 | 0 | 0.776 | 0.116 |
| L10 | 6 | `z-ai-glm-5-3-flash@2026-12-15` | 25 | 0 | 2 | 0 | 0.725 | 0.115 |
| L10 | 7 | `claude-fable-5-2` | 26 | 0 | 1 | 0 | 2.490 | 0.206 |
| L10 | 8 | `qwen-4-35b-a3b` | 25 | 0 | 2 | 0 | 0.788 | 0.116 |
| L10 | 10 | `qwen-4-max` | 26 | 0 | 1 | 0 | 2.745 | 0.237 |
| L10 | 14 | `gemini-4-hydrogen` | 26 | 0 | 1 | 0 | 2.301 | 0.319 |
| L10 | 15 | `google-gemma-4-26b-a4b-it` | 25 | 0 | 2 | 0 | 0.752 | 0.113 |
| L11 | 4 | `qwen-4-max` | 25 | 0 | 2 | 0 | 0.856 | 0.136 |
| L11 | 5 | `deepseek-v4-1-flash-1214` | 25 | 0 | 2 | 0 | 0.831 | 0.127 |
| L11 | 6 | `gemini-4-hydrogen` | 25 | 0 | 2 | 0 | 0.992 | 0.240 |
| L11 | 9 | `google-gemma-4-26b-a4b-it` | 25 | 0 | 2 | 0 | 0.752 | 0.113 |
| L11 | 11 | `qwen-4-35b-a3b` | 25 | 0 | 2 | 0 | 0.788 | 0.116 |
| L11 | 12 | `claude-fable-5-2` | 26 | 0 | 1 | 0 | 2.490 | 0.206 |
| L11 | 15 | `z-ai-glm-5-3-flash@2026-12-15` | 25 | 0 | 2 | 0 | 0.725 | 0.115 |
| L11 | 17 | `amazon-ergo-1-0` | 25 | 0 | 2 | 0 | 0.776 | 0.116 |
| L12 | 2 | `z-ai-glm-5-3-flash@2026-12-15` | 25 | 0 | 2 | 0 | 0.725 | 0.115 |
| L12 | 4 | `google-gemma-4-26b-a4b-it` | 25 | 0 | 2 | 0 | 0.752 | 0.113 |
| L12 | 5 | `claude-fable-5-2` | 25 | 0 | 2 | 0 | 0.774 | 0.115 |
| L12 | 6 | `amazon-ergo-1-0` | 25 | 0 | 2 | 0 | 0.776 | 0.116 |
| L12 | 9 | `llama-3.3-70b@2026-12-15` | 26 | 0 | 1 | 0 | 1.582 | 0.163 |
| L12 | 10 | `qwen-4-35b-a3b` | 25 | 0 | 2 | 0 | 0.788 | 0.116 |
| L12 | 11 | `qwen-4-max` | 25 | 0 | 2 | 0 | 0.856 | 0.136 |

## Seats kept from Oct 25 (FIXED_ROW)

A FIXED_ROW seat is the judge's Oct 25 value. The calibration's own estimate for the same judge and level differs, and the seat standard error does not include the difference.

This section compares the two severity values only. It does not score ratings under this calibration's own step values for these judges, so it does not show how far a result would move.

| level | rank | judge | seat severity | seat SE | this calibration's own estimate | difference (own estimate minus seat) | difference smaller than the seat SE |
|---|---|---|---|---|---|---|---|
| L8 | 17 | `mistral-small-3-2-24b-instruct` | -1.222 | 0.055 | -1.310 | -0.088 | no |
| L9 | 2 | `llama-3.3-70b` | -1.413 | none | -1.391 | +0.022 | no seat SE |
| L9 | 6 | `claude-haiku-5-5` | -0.860 | 0.058 | -0.814 | +0.045 | yes |
| L10 | 1 | `mistral-small-3-2-24b-instruct` | -1.222 | 0.055 | -1.464 | -0.242 | no |
| L10 | 4 | `llama-3.3-70b` | -1.413 | none | -1.534 | -0.121 | no seat SE |
| L10 | 13 | `claude-haiku-5-5` | -0.860 | 0.058 | -0.842 | +0.018 | yes |
| L11 | 1 | `mistral-small-3-2-24b-instruct` | -1.222 | 0.055 | -1.513 | -0.291 | no |
| L11 | 8 | `llama-3.3-70b` | -1.413 | none | -1.487 | -0.074 | no seat SE |

For the judge that also has release 1 rows at these levels, each release 1 row is put on the seat's footing by adding the release 1 reference location (-1.122):

| level | rank | judge | release 1 row | release 1 row plus the reference location | seat severity | this calibration's own estimate |
|---|---|---|---|---|---|---|
| L10 | 1 | `mistral-small-3-2-24b-instruct` | -0.386 | -1.508 | -1.222 | -1.464 |
| L11 | 1 | `mistral-small-3-2-24b-instruct` | -0.150 | -1.272 | -1.222 | -1.513 |

## Rank 1 versus rank 2

A seat with no seat standard error is not scored, so it has no location here. At L9 rank 2 is such a seat; rank 1 is compared with rank 3, the next seat that is scored.

Pattern set P27, seed 20261219: (0,1,2,3), (4,4,4,4), (4,5,4,5), (2,6,3,5,4,4), (8,7,8,6), (0,0,0,1) and (8,8,8,7), and 20 patterns of four ratings drawn with `random.Random(20261219)`, one `randint(0, 8)` for each rating: (5,8,8,5), (8,2,2,3), (5,7,2,7), (7,8,1,5), (8,2,6,4), (3,7,4,5), (1,3,7,3), (7,1,0,0), (6,1,3,6), (7,5,8,1), (7,1,4,8), (5,8,5,7), (0,2,8,1), (1,0,0,1), (0,6,3,0), (7,4,6,0), (6,2,4,4), (0,7,8,3), (6,1,1,0) and (2,5,4,8).

| level | rank 1 judge | compared rank | compared judge | patterns both sides score | left out: EXTREME_PATTERN | left out: OUT_OF_GRID | left out: refused seat | mean location of rank 1, over the patterns both sides score | mean location of the compared rank, over the patterns both sides score | largest absolute location difference, over the patterns both sides score | mean absolute location difference, over the patterns both sides score | mean reported SE of rank 1, over the patterns both sides score | mean reported SE of the compared rank, over the patterns both sides score | largest absolute difference in reported SE, over the patterns both sides score | mean absolute difference in reported SE, over the patterns both sides score |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| L8 | `nvidia-nemotron-3-5-lightning-30b-a3b` | 2 | `llama-3.3-70b@2026-12-15` | 27 | 0 | 0 | 0 | -1.250 | -1.360 | 0.442 | 0.146 | 0.671 | 0.653 | 0.241 | 0.031 |
| L9 | `nvidia-nemotron-3-5-lightning-30b-a3b` | 3 | `claude-fable-5-2` | 27 | 0 | 0 | 0 | -1.627 | -1.236 | 0.871 | 0.401 | 0.648 | 0.592 | 0.256 | 0.056 |
| L10 | `mistral-small-3-2-24b-instruct` | 2 | `nvidia-nemotron-3-5-super-vl-120b-a12b` | 27 | 0 | 0 | 0 | -1.329 | -0.744 | 1.056 | 0.757 | 0.441 | 0.825 | 0.507 | 0.384 |
| L11 | `mistral-small-3-2-24b-instruct` | 2 | `inkling-2-mini` | 26 | 0 | 1 | 0 | -1.235 | -1.287 | 1.750 | 0.354 | 0.426 | 0.790 | 0.575 | 0.364 |
| L12 | `deepseek-v4-pro` | 2 | `z-ai-glm-5-3-flash@2026-12-15` | 27 | 0 | 0 | 0 | -1.145 | -1.796 | 1.719 | 0.871 | 0.752 | 0.672 | 0.315 | 0.088 |

| level | rank | judge | seat |
|---|---|---|---|
| L9 | 2 | `llama-3.3-70b` | refused, SEAT_SE_MISSING, no location |

| level | rank 1 MCpk | rank 2 MCpk | MCpk gap | rank 1 MCpk SE | rank 2 MCpk SE | MCpk SE of the gap | gap smaller than rank 1's MCpk SE | gap smaller than the MCpk SE of the gap |
|---|---|---|---|---|---|---|---|---|
| L8 | -0.231 | -0.297 | 0.066 | 0.348 | 0.316 | 0.470 | yes | yes |
| L9 | -0.114 | -0.324 | 0.210 | 0.221 | 0.297 | 0.370 | yes | yes |
| L10 | -0.126 | -0.145 | 0.018 | 0.257 | 0.302 | 0.396 | yes | yes |
| L11 | -0.200 | -0.468 | 0.268 | 0.237 | 0.439 | 0.499 | no | yes |
| L12 | -0.111 | -0.170 | 0.059 | 0.236 | 0.219 | 0.322 | yes | yes |

MCpk orders seatable judges within a level; it is not a pass mark and certifies nothing.

In the form used here one part of MCpk is never above zero, so MCpk is never above zero: the sign is not a verdict on a judge, and MCpk does not say how good a judge is.

Rank 1 is not shown to be a better judge than rank 2. The MCpk gap between rank 1 and rank 2 is smaller than rank 1's own MCpk standard error at 4 of the 5 levels, and smaller than the standard error of the gap at all 5.

## Where the standard error comes from

Variance share is 1 - (engine SE / reported SE)^2, the part of the reported variance that comes from the seat standard errors. SE share is 1 - engine SE / reported SE, the part of the reported standard error itself. The columns with 0.084 or 0.19 add that term to the reported standard error in quadrature.

Pattern (4,5,4,5) at each of the 66 scored seats; the 3 seats with no seat standard error are refused. Nothing is drawn, so no seed is needed.

| level | rank | judge | engine SE | seat SE | reported SE | variance share | SE share | reported SE with 0.084 added | reported SE with 0.19 added |
|---|---|---|---|---|---|---|---|---|---|
| L8 | 1 | `nvidia-nemotron-3-5-lightning-30b-a3b` | 0.398 | 0.478 | 0.622 | 0.590 | 0.360 | 0.627 | 0.650 |
| L8 | 2 | `llama-3.3-70b@2026-12-15` | 0.405 | 0.473 | 0.622 | 0.578 | 0.350 | 0.628 | 0.651 |
| L8 | 3 | `qwen-4-max` | 0.427 | 0.517 | 0.670 | 0.595 | 0.363 | 0.675 | 0.697 |
| L8 | 4 | `amazon-ergo-1-0` | 0.416 | 0.419 | 0.591 | 0.503 | 0.295 | 0.597 | 0.621 |
| L8 | 5 | `gemini-4-hydrogen` | 0.472 | 0.682 | 0.829 | 0.676 | 0.431 | 0.834 | 0.851 |
| L8 | 6 | `claude-fable-5-2` | 0.414 | 0.409 | 0.582 | 0.494 | 0.289 | 0.588 | 0.612 |
| L8 | 7 | `nvidia-nemotron-3-5-super-vl-120b-a12b` | 0.383 | 0.557 | 0.676 | 0.679 | 0.433 | 0.681 | 0.702 |
| L8 | 8 | `z-ai-glm-5-3-flash@2026-12-15` | 0.380 | 0.451 | 0.590 | 0.584 | 0.355 | 0.596 | 0.620 |
| L8 | 9 | `inkling-2-mini` | 0.391 | 0.527 | 0.656 | 0.645 | 0.404 | 0.661 | 0.683 |
| L8 | 10 | `qwen-4-35b-a3b` | 0.391 | 0.484 | 0.622 | 0.604 | 0.371 | 0.628 | 0.650 |
| L8 | 11 | `claude-haiku-5-5@2026-12-15` | 0.448 | 0.300 | 0.539 | 0.310 | 0.169 | 0.545 | 0.572 |
| L8 | 12 | `deepseek-v4-pro` | 0.384 | 0.457 | 0.597 | 0.586 | 0.356 | 0.603 | 0.627 |
| L8 | 13 | `qwen3-235b-a22b-instruct-2507@2026-12-15` | 0.386 | 0.273 | 0.473 | 0.333 | 0.183 | 0.481 | 0.510 |
| L8 | 14 | `deepseek-v4-1-flash-1017` | 0.432 | 0.499 | 0.660 | 0.571 | 0.345 | 0.665 | 0.687 |
| L8 | 15 | `google-gemma-4-26b-a4b-it` | 0.397 | 0.558 | 0.685 | 0.663 | 0.420 | 0.690 | 0.711 |
| L8 | 16 | `deepseek-v4-1-flash-1214` | 0.413 | 0.772 | 0.876 | 0.777 | 0.528 | 0.880 | 0.896 |
| L8 | 17 | `mistral-small-3-2-24b-instruct` | 0.376 | 0.055 | 0.380 | 0.021 | 0.010 | 0.389 | 0.425 |
| L8 | 18 | `nvidia-nemotron-3-ultra-550b-a55b` | 0.326 | 0.728 | 0.798 | 0.833 | 0.592 | 0.802 | 0.820 |
| L9 | 1 | `nvidia-nemotron-3-5-lightning-30b-a3b` | 0.398 | 0.445 | 0.597 | 0.556 | 0.334 | 0.603 | 0.626 |
| L9 | 2 | `llama-3.3-70b` | refused, SEAT_SE_MISSING, no location |  |  |  |  |  |  |
| L9 | 3 | `claude-fable-5-2` | 0.414 | 0.391 | 0.569 | 0.471 | 0.273 | 0.575 | 0.600 |
| L9 | 4 | `z-ai-glm-5-3-flash@2026-12-15` | 0.380 | 0.443 | 0.584 | 0.575 | 0.348 | 0.590 | 0.614 |
| L9 | 5 | `amazon-ergo-1-0` | 0.416 | 0.398 | 0.576 | 0.477 | 0.277 | 0.582 | 0.606 |
| L9 | 6 | `claude-haiku-5-5` | 0.376 | 0.058 | 0.380 | 0.023 | 0.012 | 0.390 | 0.425 |
| L9 | 7 | `nvidia-nemotron-3-ultra-550b-a55b` | 0.326 | 0.459 | 0.563 | 0.666 | 0.422 | 0.569 | 0.594 |
| L10 | 1 | `mistral-small-3-2-24b-instruct` | 0.376 | 0.055 | 0.380 | 0.021 | 0.010 | 0.389 | 0.425 |
| L10 | 2 | `nvidia-nemotron-3-5-super-vl-120b-a12b` | 0.383 | 0.677 | 0.778 | 0.757 | 0.507 | 0.782 | 0.801 |
| L10 | 3 | `qwen3-235b-a22b-instruct-2507@2026-12-15` | 0.386 | 0.321 | 0.502 | 0.408 | 0.231 | 0.509 | 0.537 |
| L10 | 4 | `llama-3.3-70b` | refused, SEAT_SE_MISSING, no location |  |  |  |  |  |  |
| L10 | 5 | `amazon-ergo-1-0` | 0.416 | 0.469 | 0.627 | 0.560 | 0.336 | 0.633 | 0.656 |
| L10 | 6 | `z-ai-glm-5-3-flash@2026-12-15` | 0.380 | 0.450 | 0.589 | 0.583 | 0.355 | 0.595 | 0.619 |
| L10 | 7 | `claude-fable-5-2` | 0.414 | 0.462 | 0.621 | 0.555 | 0.333 | 0.626 | 0.649 |
| L10 | 8 | `qwen-4-35b-a3b` | 0.391 | 0.556 | 0.680 | 0.668 | 0.424 | 0.685 | 0.706 |
| L10 | 9 | `inkling-2-mini` | 0.391 | 0.629 | 0.741 | 0.722 | 0.473 | 0.745 | 0.765 |
| L10 | 10 | `qwen-4-max` | 0.427 | 0.583 | 0.723 | 0.651 | 0.410 | 0.727 | 0.747 |
| L10 | 11 | `deepseek-v4-pro` | 0.384 | 0.522 | 0.648 | 0.648 | 0.407 | 0.653 | 0.675 |
| L10 | 12 | `deepseek-v4-1-flash-1017` | 0.432 | 0.553 | 0.701 | 0.621 | 0.384 | 0.706 | 0.727 |
| L10 | 13 | `claude-haiku-5-5` | 0.376 | 0.058 | 0.380 | 0.023 | 0.012 | 0.390 | 0.425 |
| L10 | 14 | `gemini-4-hydrogen` | 0.472 | 0.778 | 0.910 | 0.731 | 0.482 | 0.914 | 0.930 |
| L10 | 15 | `google-gemma-4-26b-a4b-it` | 0.397 | 0.612 | 0.730 | 0.704 | 0.456 | 0.735 | 0.754 |
| L11 | 1 | `mistral-small-3-2-24b-instruct` | 0.376 | 0.055 | 0.380 | 0.021 | 0.010 | 0.389 | 0.425 |
| L11 | 2 | `inkling-2-mini` | 0.391 | 0.632 | 0.743 | 0.723 | 0.474 | 0.747 | 0.767 |
| L11 | 3 | `qwen3-235b-a22b-instruct-2507@2026-12-15` | 0.386 | 0.313 | 0.497 | 0.396 | 0.223 | 0.504 | 0.532 |
| L11 | 4 | `qwen-4-max` | 0.427 | 0.590 | 0.728 | 0.656 | 0.414 | 0.733 | 0.752 |
| L11 | 5 | `deepseek-v4-1-flash-1214` | 0.413 | 0.908 | 0.998 | 0.829 | 0.586 | 1.001 | 1.016 |
| L11 | 6 | `gemini-4-hydrogen` | 0.472 | 0.766 | 0.900 | 0.725 | 0.476 | 0.904 | 0.920 |
| L11 | 7 | `nvidia-nemotron-3-5-lightning-30b-a3b` | 0.398 | 0.585 | 0.707 | 0.684 | 0.437 | 0.712 | 0.732 |
| L11 | 8 | `llama-3.3-70b` | refused, SEAT_SE_MISSING, no location |  |  |  |  |  |  |
| L11 | 9 | `google-gemma-4-26b-a4b-it` | 0.397 | 0.618 | 0.735 | 0.708 | 0.459 | 0.739 | 0.759 |
| L11 | 10 | `nvidia-nemotron-3-5-super-vl-120b-a12b` | 0.383 | 0.666 | 0.769 | 0.751 | 0.501 | 0.773 | 0.792 |
| L11 | 11 | `qwen-4-35b-a3b` | 0.391 | 0.552 | 0.676 | 0.665 | 0.421 | 0.682 | 0.703 |
| L11 | 12 | `claude-fable-5-2` | 0.414 | 0.452 | 0.613 | 0.543 | 0.324 | 0.618 | 0.641 |
| L11 | 13 | `claude-haiku-5-5@2026-12-15` | 0.448 | 0.315 | 0.547 | 0.330 | 0.182 | 0.554 | 0.579 |
| L11 | 14 | `deepseek-v4-pro` | 0.384 | 0.519 | 0.646 | 0.646 | 0.405 | 0.651 | 0.673 |
| L11 | 15 | `z-ai-glm-5-3-flash@2026-12-15` | 0.380 | 0.492 | 0.622 | 0.625 | 0.388 | 0.627 | 0.650 |
| L11 | 16 | `deepseek-v4-1-flash-1017` | 0.432 | 0.570 | 0.715 | 0.635 | 0.396 | 0.720 | 0.740 |
| L11 | 17 | `amazon-ergo-1-0` | 0.416 | 0.467 | 0.625 | 0.557 | 0.334 | 0.631 | 0.654 |
| L12 | 1 | `deepseek-v4-pro` | 0.384 | 0.562 | 0.681 | 0.682 | 0.436 | 0.686 | 0.707 |
| L12 | 2 | `z-ai-glm-5-3-flash@2026-12-15` | 0.380 | 0.503 | 0.630 | 0.636 | 0.397 | 0.636 | 0.658 |
| L12 | 3 | `claude-haiku-5-5@2026-12-15` | 0.448 | 0.312 | 0.546 | 0.327 | 0.180 | 0.552 | 0.578 |
| L12 | 4 | `google-gemma-4-26b-a4b-it` | 0.397 | 0.624 | 0.739 | 0.711 | 0.463 | 0.744 | 0.763 |
| L12 | 5 | `claude-fable-5-2` | 0.414 | 0.537 | 0.678 | 0.627 | 0.390 | 0.684 | 0.704 |
| L12 | 6 | `amazon-ergo-1-0` | 0.416 | 0.543 | 0.684 | 0.629 | 0.391 | 0.689 | 0.710 |
| L12 | 7 | `nvidia-nemotron-3-5-super-vl-120b-a12b` | 0.383 | 0.737 | 0.831 | 0.787 | 0.539 | 0.835 | 0.852 |
| L12 | 8 | `qwen3-235b-a22b-instruct-2507@2026-12-15` | 0.386 | 0.341 | 0.515 | 0.438 | 0.250 | 0.522 | 0.549 |
| L12 | 9 | `llama-3.3-70b@2026-12-15` | 0.405 | 0.525 | 0.663 | 0.628 | 0.390 | 0.668 | 0.690 |
| L12 | 10 | `qwen-4-35b-a3b` | 0.391 | 0.581 | 0.701 | 0.688 | 0.441 | 0.706 | 0.726 |
| L12 | 11 | `qwen-4-max` | 0.427 | 0.640 | 0.769 | 0.692 | 0.445 | 0.774 | 0.792 |
| L12 | 12 | `inkling-2-mini` | 0.391 | 0.653 | 0.761 | 0.737 | 0.487 | 0.765 | 0.784 |

The five example orders in `data/seat_orders/`, scored as the README scores them:

| order | level | judge | location | engine SE | seat SE | reported SE | variance share | SE share | reported SE with 0.084 added | reported SE with 0.19 added | stopping-test form, judge-by-text value 0 | stopping-test form, judge-by-text value 0.5 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| order_l8.json | L8 | `nvidia-nemotron-3-5-lightning-30b-a3b` | -1.746 | 0.443 | 0.478 | 0.651 | 0.537 | 0.320 | 0.657 | 0.679 | 0.651 | 0.848 |
| order_l9.json | L9 | `nvidia-nemotron-3-5-lightning-30b-a3b` | -1.509 | 0.427 | 0.445 | 0.617 | 0.521 | 0.308 | 0.623 | 0.645 | 0.617 | 0.809 |
| order_l10.json | L10 | `mistral-small-3-2-24b-instruct` | -0.862 | 0.424 | 0.055 | 0.427 | 0.016 | 0.008 | 0.436 | 0.468 | 0.427 | 0.673 |
| order_l11.json | L11 | `mistral-small-3-2-24b-instruct` | -0.463 | 0.471 | 0.055 | 0.474 | 0.013 | 0.007 | 0.482 | 0.511 | 0.474 | 0.747 |
| order_l12.json | L12 | `z-ai-glm-5-3-flash@2026-12-15` | -0.360 | 0.507 | 0.503 | 0.714 | 0.496 | 0.290 | 0.719 | 0.739 | 0.714 | 0.946 |

For the example orders the table also gives the standard error in the form the release 1 stopping test uses, with its judge-by-text value of 0.5. It is larger than the reported standard error in each case. The value 0.5 is a placeholder, not an estimate.

How the reported standard error changes when two judges are seated at L8, L9 and L12, and when a text gets 8 ratings, is in [docs/REDUCING_UNCERTAINTY.md](REDUCING_UNCERTAINTY.md).

## Simulation: the model checked against itself

These ratings were made by the same model that scores them. This check can show a coding error. It cannot show that a severity, a step value or the scale is right for real texts. It is not validation.

Draws that the scorer refuses are left out of the bias and of the root mean square error; the share of such draws is given beside them.

True locations -3, -2, -1, 0, 1, 2 and 3. For each scored seat and each true location, 2000 draws of four ratings are made from the model with the seat's own values, with `numpy.random.default_rng(20261219)`, and each draw is scored with the seat.

| level | scored seats | draws | bias | root mean square error | share of draws refused |
|---|---|---|---|---|---|
| L8 | 18 | 252000 | -0.036 | 0.520 | 0.132 |
| L9 | 6 | 84000 | -0.057 | 0.547 | 0.157 |
| L10 | 14 | 196000 | -0.039 | 0.517 | 0.125 |
| L11 | 16 | 224000 | -0.056 | 0.531 | 0.145 |
| L12 | 12 | 168000 | -0.078 | 0.551 | 0.199 |

First stress run: each draw is made with a severity drawn from a normal distribution whose mean is the seat severity and whose standard deviation is the seat standard error, and it is scored with the seat. Seed 20261219.

| level | scored seats | draws | bias | root mean square error | share of draws refused |
|---|---|---|---|---|---|
| L8 | 18 | 252000 | -0.043 | 0.704 | 0.143 |
| L9 | 6 | 84000 | -0.068 | 0.658 | 0.164 |
| L10 | 14 | 196000 | -0.052 | 0.717 | 0.136 |
| L11 | 16 | 224000 | -0.080 | 0.751 | 0.158 |
| L12 | 12 | 168000 | -0.118 | 0.765 | 0.205 |

Second stress run: for the seats of the identities with a filled-in step, each draw is made with the step values and the shift that the fit used, and it is scored with the seat. Seed 20261219.

| level | scored seats | draws | bias | root mean square error | share of draws refused |
|---|---|---|---|---|---|
| L8 | 10 | 140000 | +0.169 | 0.627 | 0.098 |
| L9 | 4 | 56000 | +0.116 | 0.594 | 0.174 |
| L10 | 7 | 98000 | +0.098 | 0.564 | 0.106 |
| L11 | 8 | 112000 | +0.047 | 0.560 | 0.119 |
| L12 | 7 | 98000 | +0.001 | 0.561 | 0.203 |

The second stress run used step values that are not in this repository. No script here reproduces its numbers.

## Tags

Each tag a result can print, as the calibration's own records define it. The same lines are in the published table under `tag_glosses`.

- `FIXED_ROW`: the seat is the judge's Oct 25 value, kept unchanged; this calibration's own estimate for the judge is a different number.
- `OVERFIT`: infit or outfit is below 0.7. The ratings were more predictable than the model expects, which can make a standard error look smaller than it is. The size of that effect was not measured.
- `EXPLORATORY`: the record is at L12, and the calibration marks every L12 record as exploratory.
- `STEPS_UNIDENTIFIED`: one or more of the identity's step values were filled in and not estimated; the step file marks which.
- `LINK_UNSTABLE`: the calibration flagged the identity's link to the scale as unstable.
- `NO_DRIFT_BASELINE`: the identity or the cell is new in this calibration, so there is no earlier value to compare it with. Its first later check becomes its baseline.
- `DRIFT_UNRESOLVED`: this calibration's own estimate at this level differs by less than 0.5 logits from an estimate for the same level made with the same procedure from Oct 25 reads of the judge (not the kept Oct 25 value), but the size of that difference plus 1.96 times the combined standard error of the two estimates is 0.5 logits or more. Drift is neither shown nor excluded.
- `NO_DRIFT_BASELINE (descriptive: DRIFT_UNRESOLVED)`: no baseline, as for NO_DRIFT_BASELINE. The calibration also notes, as a description only, that a comparison with an earlier value would read DRIFT_UNRESOLVED.
- `n_reads_below_30`: fewer than 30 reads went into the record.
- `ptmea_below_0_2`: the point-measure correlation of the record is below 0.2.
- `near_deterministic`: infit and outfit are both below 0.2. The ratings hardly vary around what the model expects.
