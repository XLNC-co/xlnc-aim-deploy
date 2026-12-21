# Reducing the uncertainty of a seat result

This page is for anyone who scores ratings with the Cal-2027.01 seats (see "Score with the Cal-2027.01 seats" in the README) and wants a narrower range for one text. It changes nothing in the calibration: no step value, seat severity, seat standard error or default changes. It only says how many judges to seat and how many ratings of the text to collect.

## The short version

| Level | Judges to seat | Ratings per text |
|---|---|---|
| L8 | 2, from different family groups (`--seats 2`) | 8, 4 from each judge |
| L9 | 2, from different family groups (`--seats 2`) | 8, 4 from each judge |
| L10 | 1, the default (`--seats 1` or no `--seats`) | 8 from the one judge |
| L11 | 1, the default (`--seats 1` or no `--seats`) | 8 from the one judge |
| L12 | 2, from different family groups (`--seats 2`) | 8, 4 from each judge |

The default stays one judge per order (`seats_per_order` is 1 in `packs/cal_2027_01_l8l12/CAL_2027_01_L8L12.json`). Seating two judges is a choice you make for each run.

## Why it works

The standard error the scorer prints has two parts (docs/CERTAINTY.md, section "Where the standard error comes from"):

- The engine part. It comes from your ratings of the text, and it falls as you add ratings. With 4 ratings it is about 0.38 to 0.40 at the rank 1 seats; with 8 ratings it is about 0.27 to 0.28.
- The seat part. It comes from each judge's seat standard error, weighted by that judge's share of the information in the ratings.

In symbols: reported SE squared = engine SE squared + the sum over judges of (weight × seat SE) squared, where a judge's weight is the information of its ratings divided by the information of all the ratings. With one judge the weight is 1, so that judge's whole seat standard error passes into the result, and more ratings from the same judge do not lower it. With two judges of similar seat standard error each weight is close to one half, so the seat part shrinks by close to the square root of 2. More ratings lower the engine part; a second judge lowers the seat part.

## The numbers

The standard error the scorer prints for one example pattern of ratings: each seated judge gives categories 4 and 5 in turn (the 4, 5, 4, 5 pattern of docs/CERTAINTY.md, split evenly between the judges). The judges are the ones the picker seats with the README's picker command (run end 2026-12-19T00:00:00Z). A range is the location plus or minus 2 standard errors, so its width is 4 standard errors.

| Level | 1 judge, 4 ratings (default) | 1 judge, 8 ratings | 2 judges, 4 ratings | 2 judges, 8 ratings | Use |
|---|---|---|---|---|---|
| L8 | 0.622 | 0.554 | 0.525 | 0.441 | 2 judges, 8 ratings |
| L9 | 0.597 | 0.527 | 0.500 | 0.414 | 2 judges, 8 ratings |
| L10 | 0.380 | 0.271 | 0.540 | 0.436 | 1 judge, 8 ratings |
| L11 | 0.380 | 0.271 | 0.499 | 0.411 | 1 judge, 8 ratings |
| L12 | 0.681 | 0.625 | 0.571 | 0.484 | 2 judges, 8 ratings |

`tests/test_reducing_uncertainty_doc.py` recomputes every number in this table and in the next one with the scorer and the picker of this repository, so they cannot drift from its code. Your own ratings give other numbers, because the engine part depends on the categories and on where the location falls. The weights here are not exactly one half: they come from the information of each judge's ratings at the location.

From 2026-12-28T00:00:00Z the rank 1 judge at L12 is no longer pickable, and the picker seats two other judges. With them, for the same pattern:

| Level | 1 judge, 4 ratings (default) | 1 judge, 8 ratings | 2 judges, 4 ratings | 2 judges, 8 ratings | Use |
|---|---|---|---|---|---|
| L12 | 0.630 | 0.570 | 0.533 | 0.443 | 2 judges, 8 ratings |

## Keep one judge at L10 and L11

Do not seat two judges at L10 or L11. Rank 1 at both levels is a FIXED_ROW seat with a seat standard error of 0.055. The next judge the picker would seat has a seat standard error of 0.677 at L10 and 0.632 at L11. Seated beside rank 1 it takes close to half the weight, so the seat part grows instead of shrinking: with 4 ratings the standard error goes from 0.380 to 0.540 at L10 and from 0.380 to 0.499 at L11. Even with 8 ratings two judges (0.436 and 0.411) do worse than one judge (0.271). At these two levels more ratings from the one judge are what helps.

The standard error at L10 and L11 does not include the gap between the FIXED_ROW seat and this calibration's own estimate for that judge: -0.242 at L10 and -0.291 at L11 (docs/CERTAINTY.md, section "Seats kept from Oct 25 (FIXED_ROW)"). More ratings do not remove that gap.

## How to do it

1. Seat the judges. At L8, L9 and L12 add `--seats 2` to the picker command from the README:

   ```
   python3 -B -m aim.deploy.tools.seat_picker --pack packs/cal_2027_01_l8l12/CAL_2027_01_L8L12.json --routes packs/cal_2027_01_l8l12/ROUTES_HOSTED.json --listing packs/cal_2027_01_l8l12/LISTING_EXAMPLE.json --level 8 --run-end 2026-12-19T00:00:00Z --seats 2
   ```

   The picker never seats two judges of the same family group. The output gives `seats_asked` and `seats_seated`, and the seated judges under `orders`. If `seats_seated` is 1, only one judge could be seated, and the one-judge numbers apply. At L10 and L11 leave `--seats` out, or give `--seats 1`.
2. Collect the ratings: 4 of the text from each of the two judges, or 8 from the one judge at L10 and L11. They must be read the way the calibration read them (see the README on the rating prompt and settings, which this repository does not publish).
3. Write one order that holds all 8 ratings. Each rating names its judge by the exact identity string the picker gave. Score it with `aim.deploy.tools.score_order` as the README shows. The result lists each judge with its number of ratings and its weight.

## Limits

- Judge independence is not measured. No dependence between judges was measured (docs/CERTAINTY.md, section "Limits"), so a result from two judges treats their seat errors as independent without evidence. If the two judges' errors move together, the seat part shrinks less, and at worst not at all. Treat the two-judge numbers as an upper bound on the gain until dependence is measured.
- The example splits the ratings evenly. An uneven split gives one judge more weight, and the seat part shrinks less.
- Several ratings of one text by one judge are treated as independent (docs/CERTAINTY.md, section "Limits"). If they are not, 8 ratings help less than the table shows.
- Pickability cutoffs. Three identities stop being pickable from 2026-12-23T00:00:00Z, 2026-12-28T00:00:00Z and 2026-12-29T00:00:00Z. From the last instant the picker can seat 15, 5, 12, 14 and 11 judges at L8 to L12. L9 then has only 5 judges, which leaves few judges for failover and for a second seat from another family group. At L12 the seated pair changes on 2026-12-28T00:00:00Z, as the second table shows.
- Everything else in docs/CERTAINTY.md still applies: the link terms, the step values, the OVERFIT tag and the FIXED_ROW gap are not in the standard error, so the true uncertainty can be larger.

## What does not change

- Mode 1 results stay held until the panel offset fix lands.
- The L11 ceiling stays: no level above L11 is claimed. The Oct 25 pack makes level claims at L10 and L11 only, and a seat result makes no level claim at any level.
- No live judge calls are made. You bring the ratings; nothing here calls a judge.
- A result is not a credential. The calibrations are trial calibrations, unsigned and tentative.
