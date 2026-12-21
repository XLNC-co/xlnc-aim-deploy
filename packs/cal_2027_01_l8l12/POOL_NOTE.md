# Cal-2027.01 judge pool, L8 to L12

This pack lists, for each level from L8 to L12, the seatable judges of the Cal-2027.01 calibration in MCpk order, highest MCpk first. The numbers are the stored MCpk values of the calibration; nothing was refit. MCpk orders seatable judges within a level; it is not a pass mark and certifies nothing. Every MCpk here is negative. In the form used here one part of MCpk is never above zero, so MCpk is never above zero: the sign is not a verdict on a judge, and MCpk does not say how good a judge is. Rank 1 is not shown to be a better judge than rank 2. The MCpk gap between rank 1 and rank 2 is smaller than rank 1's own MCpk standard error at 4 of the 5 levels, and smaller than the standard error of the gap at all 5. This MCpk does not include a check of whether a judge's ratings measure more than one thing.

The MCpk numbers, their standard errors and the ranks are in `CAL_2027_01_L8L12.json` and in the published table. `python3 -B -m aim.deploy.tools.score_order --list-level 10` prints them for one level.

The routes file gives every member the provider `hosted` and a model id equal to its identity string without the date suffix. Three identities stop being pickable at a set instant; the routes file carries it as `removes_at` in UTC, and the picker does not seat a judge whose instant is at or before the run end. With more than one seat the picker never seats two judges of one family group, so it can seat fewer judges than were asked for.

`LISTING_EXAMPLE.json` is a made-up provider listing for the example command. It is not a statement that any provider lists these models.

These values describe each judge as it was read for the calibration (model version, rating prompt, sampling settings, dates). This repository does not publish that prompt or those settings. Ratings made any other way are scored on the user's own assumption that they match.
