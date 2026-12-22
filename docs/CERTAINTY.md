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

The dependence between judges on one text and the correlation of the calibration errors of estimated seats were measured on later reads of this calibration. The reported standard error corrects for both with conservative values, as the section "Where the standard error comes from" says.

Three seatable cells have no seat standard error and are refused: `llama-3.3-70b` at L9 (rank 2), L10 (rank 4) and L11 (rank 8).

Three further checks named in the calibration's own record were still pending on Dec 18, 2026, and the 15 cells of the three identities added that day (`claude-fable-5-2`, `qwen-4-max` and `gemini-4-hydrogen`; 12 of the 15 are seatable) were not checked from their raw reads.

The 0.084 frame link term and the 0.19 link allowance are not part of the reported standard error; the section "Where the standard error comes from" shows what each would add.

Several ratings of one text by one judge count as repeat calls of one prompt unless the order declares that they are distinct items, and the reported standard error corrects for the dependence between repeat calls. The release 1 stopping test has its own term for the dependence between a judge and a text, set to a placeholder value; the section "Where the standard error comes from" gives the standard error in the stopping test's form for the example orders.

The standard error does not include any uncertainty in the step values, and a filled-in step has no estimate behind it at all.

The OVERFIT tag marks ratings that were more predictable than the model expects, which can make a standard error look smaller than it is; the size of that effect was not measured, and the reported standard error is not adjusted for it.

Rating categories 0 to 8 stand for the MHC order a judge read in a text; [docs/MHC_SCALE.md](MHC_SCALE.md) gives a plain-language summary. This repository does not publish the items, the rating prompt or the full scoring rubric, so ratings must already be in the categories the calibration used.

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
| L8 | `nvidia-nemotron-3-5-lightning-30b-a3b` | 2 | `llama-3.3-70b@2026-12-15` | 27 | 0 | 0 | 0 | -1.250 | -1.360 | 0.442 | 0.146 | 1.040 | 1.008 | 0.518 | 0.074 |
| L9 | `nvidia-nemotron-3-5-lightning-30b-a3b` | 3 | `claude-fable-5-2` | 27 | 0 | 0 | 0 | -1.627 | -1.236 | 0.871 | 0.401 | 1.024 | 0.963 | 0.505 | 0.091 |
| L10 | `mistral-small-3-2-24b-instruct` | 2 | `nvidia-nemotron-3-5-super-vl-120b-a12b` | 27 | 0 | 0 | 0 | -1.329 | -0.744 | 1.056 | 0.757 | 0.873 | 1.143 | 0.682 | 0.317 |
| L11 | `mistral-small-3-2-24b-instruct` | 2 | `inkling-2-mini` | 26 | 0 | 1 | 0 | -1.235 | -1.287 | 1.750 | 0.354 | 0.843 | 1.124 | 0.864 | 0.281 |
| L12 | `deepseek-v4-pro` | 2 | `z-ai-glm-5-3-flash@2026-12-15` | 27 | 0 | 0 | 0 | -1.145 | -1.796 | 1.719 | 0.871 | 1.127 | 1.007 | 0.670 | 0.160 |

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

The reported standard error is corrected for local dependence. Several ratings of one text by one judge count as repeat calls of one prompt, with correlation 0.974, unless the order holds "ratings_are": "distinct_items". Ratings of one text by two judges of different family groups have the residual correlation 0.251 at L8, 0.326 at L9, 0.146 at L10, 0.061 at L11 and 0.337 at L12, the 0.95 upper bounds measured on later reads of this calibration; two judges of the same family group have 0.295, or the level's value for different family groups when that is higher. The calibration errors of two estimated seats have the correlation rho_cal of the level, read from the pack manifest field rho_cal_by_level. The pack cal_2027_01_b9offset_only_r4 publishes 0.204 at L8, 0.458 at L9, 0.538 at L10, 0.685 at L11 and 0.385 at L12. A pack that does not publish the field refuses an order with two or more estimated seats with RHO_CAL_MISSING. A FIXED_ROW seat is independent of the calibration error of every other seat. The cross-family rho_cal of the level is applied to every pair of estimated seats, including two seats of the same family group, because no same-family rho_cal is published. The result also holds the standard error that treats every rating and every judge as independent, as se_independence. The reported standard error is never below se_independence. A result with one rating from one judge has the same value in both. The tables of this section give the corrected standard error.

Variance share is 1 - (engine SE / reported SE)^2, the part of the reported variance that comes from the seat standard errors. SE share is 1 - engine SE / reported SE, the part of the reported standard error itself. The columns with 0.084 or 0.19 add that term to the reported standard error in quadrature.

Pattern (4,5,4,5) at each of the 66 scored seats; the 3 seats with no seat standard error are refused. Nothing is drawn, so no seed is needed.

| level | rank | judge | engine SE | seat SE | reported SE | variance share | SE share | reported SE with 0.084 added | reported SE with 0.19 added |
|---|---|---|---|---|---|---|---|---|---|
| L8 | 1 | `nvidia-nemotron-3-5-lightning-30b-a3b` | 0.398 | 0.478 | 0.921 | 0.814 | 0.568 | 0.925 | 0.941 |
| L8 | 2 | `llama-3.3-70b@2026-12-15` | 0.405 | 0.473 | 0.930 | 0.811 | 0.565 | 0.934 | 0.950 |
| L8 | 3 | `qwen-4-max` | 0.427 | 0.517 | 0.990 | 0.814 | 0.569 | 0.994 | 1.008 |
| L8 | 4 | `amazon-ergo-1-0` | 0.416 | 0.419 | 0.925 | 0.797 | 0.550 | 0.929 | 0.944 |
| L8 | 5 | `gemini-4-hydrogen` | 0.472 | 0.682 | 1.157 | 0.834 | 0.592 | 1.160 | 1.172 |
| L8 | 6 | `claude-fable-5-2` | 0.414 | 0.409 | 0.916 | 0.796 | 0.548 | 0.920 | 0.936 |
| L8 | 7 | `nvidia-nemotron-3-5-super-vl-120b-a12b` | 0.383 | 0.557 | 0.941 | 0.834 | 0.593 | 0.945 | 0.960 |
| L8 | 8 | `z-ai-glm-5-3-flash@2026-12-15` | 0.380 | 0.451 | 0.878 | 0.812 | 0.567 | 0.882 | 0.898 |
| L8 | 9 | `inkling-2-mini` | 0.391 | 0.527 | 0.936 | 0.826 | 0.583 | 0.939 | 0.955 |
| L8 | 10 | `qwen-4-35b-a3b` | 0.391 | 0.484 | 0.914 | 0.816 | 0.572 | 0.918 | 0.933 |
| L8 | 11 | `claude-haiku-5-5@2026-12-15` | 0.448 | 0.300 | 0.936 | 0.771 | 0.522 | 0.940 | 0.955 |
| L8 | 12 | `deepseek-v4-pro` | 0.384 | 0.457 | 0.888 | 0.813 | 0.567 | 0.892 | 0.908 |
| L8 | 13 | `qwen3-235b-a22b-instruct-2507@2026-12-15` | 0.386 | 0.273 | 0.813 | 0.774 | 0.524 | 0.817 | 0.835 |
| L8 | 14 | `deepseek-v4-1-flash-1017` | 0.432 | 0.499 | 0.990 | 0.810 | 0.564 | 0.994 | 1.008 |
| L8 | 15 | `google-gemma-4-26b-a4b-it` | 0.397 | 0.558 | 0.964 | 0.830 | 0.588 | 0.968 | 0.983 |
| L8 | 16 | `deepseek-v4-1-flash-1214` | 0.413 | 0.772 | 1.125 | 0.865 | 0.633 | 1.128 | 1.141 |
| L8 | 17 | `mistral-small-3-2-24b-instruct` | 0.376 | 0.055 | 0.747 | 0.746 | 0.496 | 0.751 | 0.770 |
| L8 | 18 | `nvidia-nemotron-3-ultra-550b-a55b` | 0.326 | 0.728 | 0.973 | 0.888 | 0.665 | 0.976 | 0.991 |
| L9 | 1 | `nvidia-nemotron-3-5-lightning-30b-a3b` | 0.398 | 0.445 | 0.905 | 0.807 | 0.560 | 0.909 | 0.925 |
| L9 | 2 | `llama-3.3-70b` | refused, SEAT_SE_MISSING, no location |  |  |  |  |  |  |
| L9 | 3 | `claude-fable-5-2` | 0.414 | 0.391 | 0.908 | 0.792 | 0.544 | 0.912 | 0.928 |
| L9 | 4 | `z-ai-glm-5-3-flash@2026-12-15` | 0.380 | 0.443 | 0.874 | 0.811 | 0.565 | 0.878 | 0.894 |
| L9 | 5 | `amazon-ergo-1-0` | 0.416 | 0.398 | 0.915 | 0.793 | 0.545 | 0.919 | 0.935 |
| L9 | 6 | `claude-haiku-5-5` | 0.376 | 0.058 | 0.747 | 0.747 | 0.497 | 0.751 | 0.771 |
| L9 | 7 | `nvidia-nemotron-3-ultra-550b-a55b` | 0.326 | 0.459 | 0.792 | 0.831 | 0.589 | 0.796 | 0.814 |
| L10 | 1 | `mistral-small-3-2-24b-instruct` | 0.376 | 0.055 | 0.747 | 0.746 | 0.496 | 0.751 | 0.770 |
| L10 | 2 | `nvidia-nemotron-3-5-super-vl-120b-a12b` | 0.383 | 0.677 | 1.017 | 0.858 | 0.623 | 1.020 | 1.034 |
| L10 | 3 | `qwen3-235b-a22b-instruct-2507@2026-12-15` | 0.386 | 0.321 | 0.830 | 0.783 | 0.534 | 0.834 | 0.851 |
| L10 | 4 | `llama-3.3-70b` | refused, SEAT_SE_MISSING, no location |  |  |  |  |  |  |
| L10 | 5 | `amazon-ergo-1-0` | 0.416 | 0.469 | 0.949 | 0.807 | 0.561 | 0.953 | 0.968 |
| L10 | 6 | `z-ai-glm-5-3-flash@2026-12-15` | 0.380 | 0.450 | 0.878 | 0.812 | 0.567 | 0.882 | 0.898 |
| L10 | 7 | `claude-fable-5-2` | 0.414 | 0.462 | 0.941 | 0.807 | 0.560 | 0.945 | 0.960 |
| L10 | 8 | `qwen-4-35b-a3b` | 0.391 | 0.556 | 0.954 | 0.832 | 0.590 | 0.957 | 0.972 |
| L10 | 9 | `inkling-2-mini` | 0.391 | 0.629 | 0.997 | 0.847 | 0.608 | 1.001 | 1.015 |
| L10 | 10 | `qwen-4-max` | 0.427 | 0.583 | 1.027 | 0.827 | 0.584 | 1.030 | 1.044 |
| L10 | 11 | `deepseek-v4-pro` | 0.384 | 0.522 | 0.923 | 0.826 | 0.583 | 0.926 | 0.942 |
| L10 | 12 | `deepseek-v4-1-flash-1017` | 0.432 | 0.553 | 1.018 | 0.820 | 0.576 | 1.022 | 1.036 |
| L10 | 13 | `claude-haiku-5-5` | 0.376 | 0.058 | 0.747 | 0.747 | 0.497 | 0.751 | 0.771 |
| L10 | 14 | `gemini-4-hydrogen` | 0.472 | 0.778 | 1.216 | 0.849 | 0.612 | 1.219 | 1.231 |
| L10 | 15 | `google-gemma-4-26b-a4b-it` | 0.397 | 0.612 | 0.997 | 0.841 | 0.602 | 1.001 | 1.015 |
| L11 | 1 | `mistral-small-3-2-24b-instruct` | 0.376 | 0.055 | 0.747 | 0.746 | 0.496 | 0.751 | 0.770 |
| L11 | 2 | `inkling-2-mini` | 0.391 | 0.632 | 0.999 | 0.847 | 0.609 | 1.002 | 1.016 |
| L11 | 3 | `qwen3-235b-a22b-instruct-2507@2026-12-15` | 0.386 | 0.313 | 0.827 | 0.782 | 0.533 | 0.831 | 0.849 |
| L11 | 4 | `qwen-4-max` | 0.427 | 0.590 | 1.030 | 0.829 | 0.586 | 1.034 | 1.048 |
| L11 | 5 | `deepseek-v4-1-flash-1214` | 0.413 | 0.908 | 1.222 | 0.886 | 0.662 | 1.225 | 1.237 |
| L11 | 6 | `gemini-4-hydrogen` | 0.472 | 0.766 | 1.209 | 0.848 | 0.610 | 1.211 | 1.223 |
| L11 | 7 | `nvidia-nemotron-3-5-lightning-30b-a3b` | 0.398 | 0.585 | 0.981 | 0.836 | 0.595 | 0.985 | 0.999 |
| L11 | 8 | `llama-3.3-70b` | refused, SEAT_SE_MISSING, no location |  |  |  |  |  |  |
| L11 | 9 | `google-gemma-4-26b-a4b-it` | 0.397 | 0.618 | 1.000 | 0.842 | 0.603 | 1.004 | 1.018 |
| L11 | 10 | `nvidia-nemotron-3-5-super-vl-120b-a12b` | 0.383 | 0.666 | 1.010 | 0.856 | 0.621 | 1.013 | 1.028 |
| L11 | 11 | `qwen-4-35b-a3b` | 0.391 | 0.552 | 0.952 | 0.831 | 0.589 | 0.955 | 0.970 |
| L11 | 12 | `claude-fable-5-2` | 0.414 | 0.452 | 0.936 | 0.804 | 0.558 | 0.940 | 0.955 |
| L11 | 13 | `claude-haiku-5-5@2026-12-15` | 0.448 | 0.315 | 0.941 | 0.774 | 0.524 | 0.945 | 0.960 |
| L11 | 14 | `deepseek-v4-pro` | 0.384 | 0.519 | 0.921 | 0.826 | 0.583 | 0.925 | 0.941 |
| L11 | 15 | `z-ai-glm-5-3-flash@2026-12-15` | 0.380 | 0.492 | 0.900 | 0.821 | 0.577 | 0.904 | 0.919 |
| L11 | 16 | `deepseek-v4-1-flash-1017` | 0.432 | 0.570 | 1.028 | 0.823 | 0.580 | 1.031 | 1.045 |
| L11 | 17 | `amazon-ergo-1-0` | 0.416 | 0.467 | 0.947 | 0.807 | 0.561 | 0.951 | 0.966 |
| L12 | 1 | `deepseek-v4-pro` | 0.384 | 0.562 | 0.946 | 0.835 | 0.594 | 0.950 | 0.965 |
| L12 | 2 | `z-ai-glm-5-3-flash@2026-12-15` | 0.380 | 0.503 | 0.906 | 0.824 | 0.580 | 0.910 | 0.925 |
| L12 | 3 | `claude-haiku-5-5@2026-12-15` | 0.448 | 0.312 | 0.940 | 0.773 | 0.524 | 0.944 | 0.959 |
| L12 | 4 | `google-gemma-4-26b-a4b-it` | 0.397 | 0.624 | 1.004 | 0.843 | 0.604 | 1.007 | 1.022 |
| L12 | 5 | `claude-fable-5-2` | 0.414 | 0.537 | 0.980 | 0.822 | 0.578 | 0.984 | 0.999 |
| L12 | 6 | `amazon-ergo-1-0` | 0.416 | 0.543 | 0.987 | 0.822 | 0.578 | 0.991 | 1.005 |
| L12 | 7 | `nvidia-nemotron-3-5-super-vl-120b-a12b` | 0.383 | 0.737 | 1.058 | 0.869 | 0.638 | 1.061 | 1.075 |
| L12 | 8 | `qwen3-235b-a22b-instruct-2507@2026-12-15` | 0.386 | 0.341 | 0.838 | 0.787 | 0.539 | 0.842 | 0.859 |
| L12 | 9 | `llama-3.3-70b@2026-12-15` | 0.405 | 0.525 | 0.958 | 0.822 | 0.578 | 0.962 | 0.977 |
| L12 | 10 | `qwen-4-35b-a3b` | 0.391 | 0.581 | 0.969 | 0.837 | 0.596 | 0.973 | 0.987 |
| L12 | 11 | `qwen-4-max` | 0.427 | 0.640 | 1.060 | 0.838 | 0.598 | 1.063 | 1.077 |
| L12 | 12 | `inkling-2-mini` | 0.391 | 0.653 | 1.012 | 0.851 | 0.614 | 1.016 | 1.030 |

The five example orders in `data/seat_orders/`, scored as the README scores them:

| order | level | judge | location | engine SE | seat SE | reported SE | variance share | SE share | reported SE with 0.084 added | reported SE with 0.19 added | stopping-test form, judge-by-text value 0 | stopping-test form, judge-by-text value 0.5 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| order_l8.json | L8 | `nvidia-nemotron-3-5-lightning-30b-a3b` | -1.746 | 0.443 | 0.478 | 0.999 | 0.803 | 0.557 | 1.002 | 1.017 | 0.651 | 0.848 |
| order_l9.json | L9 | `nvidia-nemotron-3-5-lightning-30b-a3b` | -1.509 | 0.427 | 0.445 | 0.956 | 0.800 | 0.553 | 0.959 | 0.974 | 0.617 | 0.809 |
| order_l10.json | L10 | `mistral-small-3-2-24b-instruct` | -0.862 | 0.424 | 0.055 | 0.841 | 0.746 | 0.496 | 0.846 | 0.863 | 0.427 | 0.673 |
| order_l11.json | L11 | `mistral-small-3-2-24b-instruct` | -0.463 | 0.471 | 0.055 | 0.935 | 0.746 | 0.496 | 0.939 | 0.954 | 0.474 | 0.747 |
| order_l12.json | L12 | `z-ai-glm-5-3-flash@2026-12-15` | -0.360 | 0.507 | 0.503 | 1.122 | 0.796 | 0.549 | 1.125 | 1.138 | 0.714 | 0.946 |

For the example orders the table also gives the standard error in the form the release 1 stopping test uses, with its judge-by-text value of 0.5. It is smaller than the reported standard error, which is corrected for local dependence, in each case. The value 0.5 is a placeholder, not an estimate.

How the reported standard error changes with one to five judges from different family groups, and with 8 ratings instead of 4, is in [docs/REDUCING_UNCERTAINTY.md](REDUCING_UNCERTAINTY.md).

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
