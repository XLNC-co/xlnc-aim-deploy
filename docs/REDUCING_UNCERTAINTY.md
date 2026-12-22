# Reducing the uncertainty of a seat result

This page is for anyone who scores ratings with the Cal-2027.01 seats (see "Score with the Cal-2027.01 seats" in the README) and wants a narrower range for one text. It changes nothing in the calibration: no step value, seat severity, seat standard error or default changes. It only says how many judges to seat and how many ratings of the text to collect.

## The short version

| Level | Judges to seat | Ratings per text |
|---|---|---|
| L8 | 3, from different family groups (`--seats 3`) | 12, 4 from each judge |
| L9 | 3, from different family groups (`--seats 3`) | 12, 4 from each judge |
| L10 | 3, from different family groups (`--seats 3`) | 12, 4 from each judge |
| L11 | 3, from different family groups (`--seats 3`) | 12, 4 from each judge |
| L12 | 3, from different family groups (`--seats 3`) | 12, 4 from each judge |

The default stays one judge per order (`seats_per_order` is 1 in `packs/cal_2027_01_l8l12/CAL_2027_01_L8L12.json`). Seating more judges is a choice you make for each run.

Repeating the same prompt does not buy much certainty. Several ratings of one text by one judge are repeat calls of one prompt, and repeat calls are strongly correlated (0.974). Going from 4 to 8 ratings from one judge lowers the corrected standard error by about 0.001 to 0.002. Adding judges from other family groups is what buys certainty: the gain is largest from 1 to 2 and from 2 to 3 judges, and at 4 and 5 judges the returns diminish, because judges from different family groups are still positively correlated. At L11 the corrected standard error is smallest with 3 judges and grows a little with 4 or 5.

## Why it works, and what limits it

The standard error the scorer reports is corrected for local dependence (docs/CERTAINTY.md, section "Where the standard error comes from"). It has two parts:

- The engine part. It comes from your ratings of the text. Repeat calls of one prompt by one judge add little information, so more ratings from the same judge lower this part very little. Judges from other family groups add information, but less than independent judges would, because their ratings of one text move together.
- The seat part. It comes from each judge's seat standard error, weighted by that judge's share of the information in the ratings. Several judges split the weight, but the calibration errors of estimated seats are correlated, so this part shrinks less than it would if the seats were independent. A FIXED_ROW seat is independent of the calibration error of every other seat.

Beside the reported standard error, every result gives `se_independence`, the standard error that treats every rating and every judge as independent. The tables below give both. The independence value falls faster with more ratings and more judges than the corrected value, so it overstates what more ratings and more judges buy.

## The numbers

The standard error the scorer reports for one example pattern of ratings: each seated judge gives categories 4 and 5 in turn, 4 ratings from each judge (the 4, 5, 4, 5 pattern of docs/CERTAINTY.md). The judges are the ones the picker seats with the README's picker command (run end 2026-12-19T00:00:00Z) and `--seats` set to the number of judges. The picker never seats two judges of the same family group. At L9 `--seats 5` seats only 4 judges, so L9 has no value for 5 judges. A range is the location plus or minus 2 standard errors, so its width is 4 standard errors.

Corrected standard error, the value the scorer reports:

| Level | 1 judge | 2 judges | 3 judges | 4 judges | 5 judges |
|---|---|---|---|---|---|
| L8 | 0.921 | 0.732 | 0.664 | 0.617 | 0.607 |
| L9 | 0.905 | 0.756 | 0.696 | 0.674 | not seated |
| L10 | 0.747 | 0.739 | 0.620 | 0.582 | 0.552 |
| L11 | 0.747 | 0.651 | 0.561 | 0.585 | 0.592 |
| L12 | 0.946 | 0.826 | 0.742 | 0.715 | 0.692 |

The same orders, standard error treating every rating and every judge as independent (`se_independence`):

| Level | 1 judge | 2 judges | 3 judges | 4 judges | 5 judges |
|---|---|---|---|---|---|
| L8 | 0.622 | 0.441 | 0.369 | 0.315 | 0.294 |
| L9 | 0.597 | 0.414 | 0.337 | 0.292 | not seated |
| L10 | 0.380 | 0.436 | 0.333 | 0.295 | 0.265 |
| L11 | 0.380 | 0.411 | 0.325 | 0.331 | 0.313 |
| L12 | 0.681 | 0.484 | 0.374 | 0.339 | 0.305 |

From 2026-12-28T00:00:00Z the rank 1 judge at L12 is no longer pickable, and the picker seats other judges. With them, for the same pattern, the corrected standard error is:

| Level | 1 judge | 2 judges | 3 judges | 4 judges | 5 judges |
|---|---|---|---|---|---|
| L12 | 0.906 | 0.775 | 0.732 | 0.699 | 0.696 |

`tests/test_reducing_uncertainty_doc.py` recomputes every number in these tables with the scorer and the picker of this repository, so they cannot drift from its code. Your own ratings give other numbers, because the engine part depends on the categories and on where the location falls.

More ratings from the same judges change little. With 8 ratings from each seated judge instead of 4, the corrected standard error of the one-judge order is 0.920 at L8, 0.904 at L9, 0.745 at L10, 0.745 at L11 and 0.945 at L12, against 0.921, 0.905, 0.747, 0.747 and 0.946 with 4 ratings. The independence value falls more: from 0.622 to 0.554 at L8, for example. If your several ratings of one text by one judge are ratings of distinct items, and not repeat calls of one prompt, the order can say so with the key `"ratings_are": "distinct_items"` at the top level; then the repeat-call correlation is 0, and the reported standard error of a one-judge order equals `se_independence`.

## Two judges at L10

At L10 and L11 rank 1 is a FIXED_ROW seat with a seat standard error of 0.055. The next judge the picker would seat has a seat standard error of 0.677 at L10 and 0.632 at L11. Seated beside rank 1 it takes close to half the weight. At L10 two judges give a corrected standard error of 0.739, against 0.747 for one judge, so the second judge alone buys very little; the third judge brings it to 0.620. At L11 two judges bring it from 0.747 to 0.651, and three to 0.561.

The standard error at L10 and L11 does not include the gap between the FIXED_ROW seat and this calibration's own estimate for that judge: -0.242 at L10 and -0.291 at L11 (docs/CERTAINTY.md, section "Seats kept from Oct 25 (FIXED_ROW)"). More ratings or more judges do not remove that gap.

## How to do it

1. Seat the judges. Add `--seats 3` to the picker command from the README:

   ```
   python3 -B -m aim.deploy.tools.seat_picker --pack packs/cal_2027_01_l8l12/CAL_2027_01_L8L12.json --routes packs/cal_2027_01_l8l12/ROUTES_HOSTED.json --listing packs/cal_2027_01_l8l12/LISTING_EXAMPLE.json --level 8 --run-end 2026-12-19T00:00:00Z --seats 3
   ```

   The picker never seats two judges of the same family group. The output gives `seats_asked` and `seats_seated`, and the seated judges under `orders`. If `seats_seated` is lower than `seats_asked`, fewer judges could be seated, and the column for the number seated applies.
2. Collect the ratings: 4 of the text from each seated judge. They must be read the way the calibration read them (see the README on the rating prompt and settings, which this repository does not publish).
3. Write one order that holds all the ratings. Each rating names its judge by the exact identity string the picker gave. Score it with `aim.deploy.tools.score_order` as the README shows. The result lists each judge with its number of ratings and its weight, and gives the corrected standard error and `se_independence`.

## Limits

- The correlations are conservative estimates. The correlation between judges is the 0.95 upper bound of the measured residual correlation for each level, and the correlation between repeat calls, 0.974, is a high value. The calibration-error correlation is the measured value for each level. Other texts and other judges can differ.
- The example splits the ratings evenly. An uneven split gives one judge more weight, and the seat part shrinks less.
- Several ratings of one text by one judge count as repeat calls of one prompt unless the order declares distinct items.
- Pickability cutoffs. Three identities stop being pickable from 2026-12-23T00:00:00Z, 2026-12-28T00:00:00Z and 2026-12-29T00:00:00Z. From the last instant the picker can seat 15, 5, 12, 14 and 11 judges at L8 to L12. L9 then has only 5 judges, which leaves few judges for failover and for seats from other family groups, and at L9, in the listing this page uses, the picker seats no more than 4 judges at once. At L12 the seated judges change on 2026-12-28T00:00:00Z, as the third table shows.
- Everything else in docs/CERTAINTY.md still applies: the link terms, the step values, the OVERFIT tag and the FIXED_ROW gap are not in the standard error, so the true uncertainty can be larger.

## What does not change

- Mode 1 results stay held until the panel offset fix lands.
- The L11 ceiling stays: no level above L11 is claimed. The Oct 25 pack makes level claims at L10 and L11 only, and a seat result makes no level claim at any level.
- No live judge calls are made. You bring the ratings; nothing here calls a judge.
- A result is not a credential. The calibrations are trial calibrations, unsigned and tentative.
