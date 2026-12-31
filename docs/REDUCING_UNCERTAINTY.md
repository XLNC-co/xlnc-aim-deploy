# Reducing the uncertainty of a seat result

This page is for anyone who scores ratings with the Cal-2027.01 seats (see "Score with the Cal-2027.01 seats" in the README) and wants a narrower range for one text. It changes nothing in the calibration: no step value, seat severity, seat standard error or default changes. It only says how many judges to seat and how many ratings of the text to collect. The numbers below are for the pack `cal_2027_01_b9offset_only_r5`, which publishes rho_cal_by_level. That pack is the default. An order with two or more estimated seats on `cal_2027_01_l8l12` is refused with RHO_CAL_MISSING, because that pack does not publish the field.

## The short version

| Level | Judges to seat | Ratings per text |
|---|---|---|
| L8 | 3, from different family groups (`--seats 3`) | 12, 4 from each judge |
| L9 | 3, from different family groups (`--seats 3`) | 12, 4 from each judge |
| L10 | 3, from different family groups (`--seats 3`) | 12, 4 from each judge |
| L11 | 3, from different family groups (`--seats 3`) | 12, 4 from each judge |
| L12 | 3, from different family groups (`--seats 3`) | 12, 4 from each judge |

The default stays one judge per order (`seats_per_order` is 1 in `packs/cal_2027_01_l8l12/CAL_2027_01_L8L12.json` and in `packs/cal_2027_01_b9offset_only_r5/PACK.json`). Seating more judges is a choice you make for each run. Score a multi-judge order with the default pack, or name `--pack cal_2027_01_b9offset_only_r5`.

Repeating the same prompt does not buy much certainty. Several ratings of one text by one judge are repeat calls of one prompt, and repeat calls are strongly correlated (0.974). Going from 4 to 8 ratings from one judge lowers the corrected standard error by about 0.001 to 0.002. Adding judges from other family groups is what buys certainty: the gain is largest from 1 to 2 and from 2 to 3 judges, and at 4 and 5 judges the returns diminish, because judges from different family groups are still positively correlated.

## Why it works, and what limits it

The standard error the scorer reports is corrected for local dependence (docs/CERTAINTY.md, section "Where the standard error comes from"). It has two parts:

- The engine part. It comes from your ratings of the text. Repeat calls of one prompt by one judge add little information, so more ratings from the same judge lower this part very little. Judges from other family groups add information, but less than independent judges would, because their ratings of one text move together.
- The seat part. It comes from each judge's seat standard error, weighted by that judge's share of the information in the ratings. Several judges split the weight, but the calibration errors of estimated seats are correlated, so this part shrinks less than it would if the seats were independent. A FIXED_ROW seat is independent of the calibration error of every other seat.

Beside the reported standard error, every result gives `se_independence`, the standard error that treats every rating and every judge as independent. The tables below give both. The independence value falls faster with more ratings and more judges than the corrected value, so it overstates what more ratings and more judges buy.

## The numbers

The standard error the scorer reports for one example pattern of ratings: each seated judge gives categories 4 and 5 in turn, 4 ratings from each judge (the 4, 5, 4, 5 pattern of docs/CERTAINTY.md). The judges are the ones the picker seats for pack `cal_2027_01_b9offset_only_r5` (run end 2026-12-19T00:00:00Z) and `--seats` set to the number of judges. The picker never seats two judges of the same family group. A range is the location plus or minus 2 standard errors, so its width is 4 standard errors.

Corrected standard error, the value the scorer reports:

| Level | 1 judge | 2 judges | 3 judges | 4 judges | 5 judges |
|---|---|---|---|---|---|
| L8 | 0.824 | 0.667 | 0.612 | 0.568 | 0.555 |
| L9 | 0.747 | 0.686 | 0.636 | 0.602 | 0.581 |
| L10 | 0.795 | 0.680 | 0.575 | 0.521 | 0.496 |
| L11 | 0.747 | 0.591 | 0.521 | 0.513 | 0.483 |
| L12 | 0.898 | 0.794 | 0.712 | 0.674 | 0.636 |

The same orders, standard error treating every rating and every judge as independent (`se_independence`):

| Level | 1 judge | 2 judges | 3 judges | 4 judges | 5 judges |
|---|---|---|---|---|---|
| L8 | 0.465 | 0.335 | 0.293 | 0.247 | 0.227 |
| L9 | 0.380 | 0.321 | 0.285 | 0.246 | 0.217 |
| L10 | 0.445 | 0.333 | 0.278 | 0.234 | 0.221 |
| L11 | 0.380 | 0.314 | 0.265 | 0.266 | 0.238 |
| L12 | 0.612 | 0.447 | 0.344 | 0.299 | 0.256 |

From 2026-12-28T00:00:00Z the rank 1 judge at L12 is no longer pickable, and the picker seats other judges. With them, for the same pattern, the corrected standard error is:

| Level | 1 judge | 2 judges | 3 judges | 4 judges | 5 judges |
|---|---|---|---|---|---|
| L12 | 0.891 | 0.750 | 0.695 | 0.651 | 0.625 |

`tests/test_reducing_uncertainty_doc.py` recomputes every number in these tables with the scorer and the picker of this repository, so they cannot drift from its code. Your own ratings give other numbers, because the engine part depends on the categories and on where the location falls.

More ratings from the same judges change little. With 8 ratings from each seated judge instead of 4, the corrected standard error of the one-judge order is 0.823 at L8, 0.745 at L9, 0.794 at L10, 0.745 at L11 and 0.896 at L12, against 0.824, 0.747, 0.795, 0.747 and 0.898 with 4 ratings. The independence value falls more: from 0.465 to 0.370 at L8, for example. If your several ratings of one text by one judge are ratings of distinct items, and not repeat calls of one prompt, the order can say so with the key `"ratings_are": "distinct_items"` at the top level; then the repeat-call correlation is 0, and the reported standard error of a one-judge order equals `se_independence`.

## Two judges at L10

At L10 rank 1 is an estimated seat with a seat standard error of 0.224. The next judge the picker would seat is a FIXED_ROW seat with a seat standard error of 0.055. At L11 rank 1 is a FIXED_ROW seat with a seat standard error of 0.055, and the next judge has a seat standard error of 0.286. At L10 two judges give a corrected standard error of 0.680, against 0.795 for one judge; the third judge brings it to 0.575. At L11 two judges bring it from 0.747 to 0.591, and three to 0.521.

The standard error at L11 does not include the gap between the FIXED_ROW seat and this calibration's own estimate for that judge: -0.294 at L11 (docs/CERTAINTY.md, section "Seats kept from Oct 25 (FIXED_ROW)"). The L10 FIXED_ROW seat is rank 2, and its gap is -0.280. More ratings or more judges do not remove that gap.

## How to do it

1. Seat the judges. Add `--seats 3` to the picker command from the README:

   ```
   python3 -B -m aim.deploy.tools.seat_picker --pack packs/cal_2027_01_b9offset_only_r5/PACK.json --routes packs/cal_2027_01_b9offset_only_r5/ROUTES_HOSTED.json --listing packs/cal_2027_01_l8l12/LISTING_EXAMPLE.json --pack-id cal_2027_01_b9offset_only_r5 --level 8 --run-end 2026-12-19T00:00:00Z --seats 3
   ```

   The picker never seats two judges of the same family group. The output gives `seats_asked` and `seats_seated`, and the seated judges under `orders`. If `seats_seated` is lower than `seats_asked`, fewer judges could be seated, and the column for the number seated applies.
2. Collect the ratings: 4 of the text from each seated judge. They must be read the way the calibration read them (see the README on the rating prompt and settings, which this repository does not publish).
3. Write one order that holds all the ratings. Each rating names its judge by the exact identity string the picker gave. Score it with `aim.deploy.tools.score_order --pack cal_2027_01_b9offset_only_r5` as the README shows. The result lists each judge with its number of ratings and its weight, and gives the corrected standard error and `se_independence`.

## Limits

- The correlations are conservative estimates. The correlation between judges is the 0.95 upper bound of the measured residual correlation for each level, and the correlation between repeat calls, 0.974, is a high value. The calibration-error correlation is the measured value for each level. Other texts and other judges can differ.
- The example splits the ratings evenly. An uneven split gives one judge more weight, and the seat part shrinks less.
- Several ratings of one text by one judge count as repeat calls of one prompt unless the order declares distinct items.
- Pickability cutoffs. Three identities stopped being pickable on 2026-12-23T00:00:00Z, 2026-12-28T00:00:00Z and 2026-12-29T00:00:00Z. From the last instant the picker can seat 10, 9, 8, 9 and 8 judges at L8 to L12. At L12 the seated judges changed on 2026-12-28T00:00:00Z, as the third table shows.
- Everything else in docs/CERTAINTY.md still applies: the link terms, the step values, the OVERFIT tag and the FIXED_ROW gap are not in the standard error, so the true uncertainty can be larger.

## What does not change

- Mode 1 results stay held until the panel offset fix lands.
- The L11 ceiling stays: no level above L11 is claimed. The Oct 25 pack makes level claims at L10 and L11 only, and a seat result makes no level claim at any level.
- Offline scoring of ratings you hold makes no live judge call. Live BYOK calls are opt-in.
- A result is not a credential. Bundled calibrations are COMMUNITY / UNSIGNED unless a signature is present.
