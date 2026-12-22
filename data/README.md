# Data files: step values and cut SEs

`step_values_oct25.json` holds the step values of the Oct 25 linked calibration. It is data only: the aim.deploy code does not read it (callers load it and pass the steps in, as the README example does), and it is not a credential.

## What is in the file

- `judges`: 3 scale rows (mistral-small-3-2-24b-instruct, z-ai-glm-5-3-flash, deepseek-v4-1-flash-1017), keyed by judge name. Each row has 8 step values (9 rating categories). Scoring does not need a row here for a judge: you can score ratings from any number of judges by supplying their step values and severities.
  - `steps_own_raw`: the row's own steps, `AXsi[k-1] - AXsi[k]` for k = 1 to 8.
  - `steps_scoring`: the steps used for scoring. Each row's own steps, minus their mean, plus `reference_location`.
  - `common_steps`: true when the row uses the common steps. Rows with their own steps: deepseek-v4-1-flash-1017.
- `common_steps_1_to_8`: the common steps. For a common row, `steps_scoring` equals these plus
  `reference_intercept_term` (0.084172), to 1e-6.
- `reference_location`: the mean step of the reference means.

## Reading the steps

The steps are partial credit step parameters. They are not required to increase from one step to the next. In the common
steps, step 3 is below step 2 and step 5 is below step 4. Scoring uses them as given.

## What is not in the file

- No judge severity values. Callers must supply a judge severity for every judge in the ratings.
- The release 1 public entry point for scoring is `aim.deploy.severity.estimate_theta_with_caller_severities`. It takes
  (judge, item steps, category) ratings and the caller's judge severities. It refuses to score, with a plain-English reason,
  when no ratings are supplied, when no severities are supplied, or when a judge in the ratings has none, and it does not use a
  default. The older `aim.deploy.severity.estimate_theta` is unchanged and is kept for the parity harness; use the public entry
  point above.
- No cut SEs are in this file. The cut SEs are in their own file, `cut_se_cert_r2.json` (see below). If a ladder level's cut is loaded without its cut SE, Mode 1 refuses that level.
- No cuts. Cuts are LOC-1 on the record panel rows (the record fit rows, sha256 23a2ee14, not shipped), reference intercepts as the record's reference means; do not recompute them from the Oct 25 linked rows.
- No person-level values, no bank items and no demo modules.

## Cut SEs (`cut_se_cert_r2.json`)

`cut_se_cert_r2.json` holds the cut values and the cut SEs that Mode 1 uses. It names the certification it was built
from, by id (`item10_cut_se_cert_r2_2026-12-10`) and by the full sha256 of that certification's SHA256SUMS file, and it cites the
sha256 of the cut file the SEs belong to. `aim.deploy.cut_se.load_cut_se` refuses (with a typed reason) when the file is missing,
when the certification id is missing or different, when any sha256 differs, when any value or label differs from the
certification, or when the file has a key it does not know. Mode 1 uses no other cut SE: there is no default and no fallback.

| Level | Cut | Cut SE | Status |
|---|---|---|---|
| L10 (cut 9\|10) | -1.338858 | 0.5879 | TENTATIVE |
| L11 (cut 10\|11) | -0.642123 | 0.4595 | TENTATIVE |
| L12 (cut 11\|12) | +0.359633 | 0.3087 | EXPLORATORY |

L8, L9 and L13 have a cut value, a status and a display-only cut SE in the file (L8 0.4822 EXPLORATORY, L9 0.6288 TENTATIVE,
L13 0.2831 EXPLORATORY). They are shown beside the location only: the ladder does not use them and no claim uses one.

The certification text is in the file as `c2t_sentence` (sealed, byte for byte). In plain words: the cut SEs were reproduced from sealed draws, and refits rerun on Dec 11 were byte-identical. Cut SE: combined SE of the cut (text bootstrap plus
panel-composition jackknife), most likely conservative for the combined SE of (theta - cut); its size is imprecise. Mostly from one
judge on the Oct 25 calibration panel. That judge is not in this release's judge pool, and its data is part of these numbers. Not a credential.

TENTATIVE and EXPLORATORY are working labels, never final. A claim at a level carries the weaker label of its two bounding cuts:
TENTATIVE at L10, EXPLORATORY at L11 and L12.

Why the cuts are not recomputed from the Oct 25 rows (see "No cuts." above): the Oct 25 file replaced one panel judge's row and
kept the record cuts, so a recompute gives different cuts (by up to 0.11 logit).

`aim.deploy.ladder.decide_ladder` is internal. Its results are not release 1 output: Mode 1 results stay held until the panel offset fix lands.
est.se_test must be SE_test with the rho_e 0.5 judge-by-text term, as in canonical Mode 1. The public scorer's plain SE is not SE_test and must not be passed as se_test.

## Cal-2027.01 step values (`step_values_cal_2027_01.json`)

`step_values_cal_2027_01.json` holds the step values of the 20 identities that have a Cal-2027.01 seat. The default pack reads `step_values_cal_2027_01_r4_posterior_fill.json`. `aim.deploy.seat_data` reads the default pack's step file and refuses it when its sha256 differs. Each identity has 8 step values and 8 `filled_in` marks. A mark that is true means that step value was filled in and not estimated from that judge's ratings.

The convention is absolute. For a seat, the scoring thresholds are the steps, minus their mean, plus the seat severity (`severity_logit` of the record for that identity and level in the published table). The scorer adds no further shift. Do not use these steps with `estimate_theta_with_caller_severities` or with `reference_location`: that counts the reference location twice, about 1.12 logits.

The steps are not required to increase from one step to the next. Scoring uses them as given.

`seat_orders/` holds five example orders, one for each level from L8 to L12. The ratings in them are made up for the example. They are not ratings of any text.
