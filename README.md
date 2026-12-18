# XLNC AIM Deploy

Adaptive Intelligent Measurement Deployment System. Open-source release 1, an early preview.

Repository: XLNC-co/xlnc-aim-deploy

> Status of this release. Early preview, not a scoring product yet. The calibration in this repository is a trial calibration, frozen Oct 25, 2026. It is unsigned. It is not a credential. Results from it are tentative.

Patent pending. A U.S. provisional patent application was filed on November 23, 2026, on systems and methods for credentialed, cost-aware measurement with machine-learning judge models.

XLNC, AIM and AIM Deploy are trademarks of XLNC LLC. See TRADEMARK.md.

## Get started

Clone the repository and run the example from the top of the clone.

```
git clone https://github.com/XLNC-co/xlnc-aim-deploy.git
cd xlnc-aim-deploy
```

The code imports as `aim.deploy`. The engine needs numpy (see `requirements.txt`). Use a Python environment that already has numpy.

Save the code block under "Score a real text" as `example.py` in the top folder. Then run it with the command below, which deletes `example.py` afterwards so the clone stays as it was. It scores three ratings from one judge. The severity in it is a placeholder, so replace it with your own estimate for that judge.

```
python3 -B example.py && rm example.py
```

Run the tests:

```
python3 -B -m unittest discover -s tests
```


## What this is

AIM Deploy scores AI output on one ruler, the Model of Hierarchical Complexity (MHC) scale, from the ratings of LLM judges. It states a standard error with each estimate.

This repository holds the open-source parts of AIM Deploy: the pinned engine, the Mode 1 ladder, the stop rule, the judge picker, the step values for scoring a real text, the cut values with their standard errors, and the Oct 25 calibration pack.

You can read every file, run the tests and run the engine on your own compute. Nothing in the engine calls an XLNC server.

## The MHC scale

The levels of the MHC scale are orders of hierarchical complexity. This release shows levels L8 to L13. L13 is shown beside the location only, and no claim is made at it.

- Levels 10 to 12 are the ones this release treats as standard-setting.
- L8 and L9 are a zone for location and range only. The pack calls this zone "exploratory (location and range only)".
- Every cut carries a working status word, "TENTATIVE" or "EXPLORATORY". The words are never final. A claim at a level carries the weaker label of its two bounding cuts.

## The trial calibration

The pack is in `packs/rc-frozen-20261025-l8l12/`. Its label reads:

```
"Trial calibration, frozen Oct 25, 2026. Full L8 to L12 scale; L10 to L12 are the standard-setting levels; L8 and L9 are an exploratory zone (location and range only). Unsigned. Exploratory linked calibration input; makes level claims at L10 and L11 only; L12 is not covered; not a credential. No judge severities are published: the caller supplies them. Cut standard errors are in cut_se, each beside its cut's status word."
```

The pack is unsigned and it is not a credential. It holds no judge severities, so you supply a severity for every judge whose ratings you score. It holds the six cut values, each with its status word, and the judge pool order for each level. It makes level claims at L10 and L11 only. L12 is not covered. Each order is seated and scored at one level. An order that names L10 and L11 together does not seat with this pack: the picker stops with POOL_INVALID, because the two levels share only one linking judge. So there is no joint L10 and L11 claim from one order.

If you show a result from this release to anyone, show this line beside it: `Trial calibration. Unsigned and tentative. Not for decisions.`

## What is not in this repository

- Sealed item banks and hold-out items. They stay sealed so that no model can learn them from public data.
- Live calibration updates. The published table in `ui/severity_table/` carries the Cal-2027.01 calibration records for reading only; nothing in this release scores with them (self-certified by one model family; not an external validity claim; not a credential; L12 exploratory; no L13 cell).
- Person-level values. Bank items. Demo modules.

## Score a real text

The public entry point for scoring is `aim.deploy.severity.estimate_theta_with_caller_severities`. It takes ratings and your judge severities. Each rating is a tuple of (judge, item steps, category). It refuses to score, with a plain reason, when you supply no ratings. It also refuses when you supply no severities, or no severity for a judge in the ratings. It has no default severity.

The step values for each judge are in `data/step_values_oct25.json`. Use the `steps_scoring` list of the judge row. The file holds the step rows of the three judges this release publishes. The pool file says which ones can be seated.

You can score ratings from any number of judges by supplying their step values and severities.

```python
import json
from aim.deploy.severity import estimate_theta_with_caller_severities


steps = json.load(open("data/step_values_oct25.json"))["judges"]

judge = "mistral-small-3-2-24b-instruct"               # a key of the "judges" object
severity = 0.0                              # replace with your own estimate for this judge
ratings = [(judge, steps[judge]["steps_scoring"], c) for c in (5, 6, 4)]  # categories 0 to 8
result = estimate_theta_with_caller_severities(ratings, {judge: severity})
theta, se, method = result
print(result)
```

The call returns the location, its standard error and the method name, with the result label. With the severity above, `python3 -B example.py` prints:

```
-0.9338885790739966 0.46744289823548063 mle
Trial calibration. Unsigned and tentative. Not for decisions.
```

The severity above is a placeholder for the example. It is not a calibration value. The severity you pass to `estimate_theta_with_caller_severities` is lambda, and a positive lambda means a lenient judge: one that rates texts higher than other judges. The scorer subtracts lambda from the judge's step values (`aim/deploy/severity.py`, `shifted_steps`), so for the same ratings a positive lambda gives a lower score. XLNC stores judge severities with the opposite sign: the pack's `severity_sign` is `POSITIVE_SEVERE`, so a positive stored value means a harsh judge, one that rates texts lower. To use a stored value, pass its negative: lambda = -(stored severity). For example, a stored severity of -1.34 (a lenient judge) is passed as lambda = 1.34.

The scorer's plain standard error is not the standard error the stop rule needs. See "Mode 1 and the ladder" below.

## What the data files hold

`data/README.md` describes every field. These lines from it matter most for scoring. They are quoted as they appear there.

The last line is about the step file only. The six cut values are in the pack and in `data/cut_se_cert_r2.json`.

```
- `judges`: 3 scale rows (mistral-small-3-2-24b-instruct, z-ai-glm-5-3-flash, deepseek-v4-1-flash-1017), keyed by judge name. Each row has 8 step values (9 rating categories). Scoring does not need a row here for a judge: you can score ratings from any number of judges by supplying their step values and severities.
  - `common_steps`: true when the row uses the common steps. Rows with their own steps: deepseek-v4-1-flash-1017.
- No cuts. Cuts are LOC-1 on the record panel rows (the record fit rows, sha256 23a2ee14, not shipped), reference intercepts as the record's reference means; do not recompute them from the Oct 25 linked rows.
```

Cut values and cut standard errors are in `data/cut_se_cert_r2.json`. `aim.deploy.cut_se.load_cut_se` refuses the file when it does not match the certification record it names (`item10_cut_se_cert_r2_2026-12-10`).

## The stop rule

`aim/deploy/sequential_test.py` holds the one-sided stop rule that tests a measurement against a standard. Its rule, in plain words:

```
One-sided test: the sample is above or below the standard. The 80% setting uses boundary 1.65 and the 95% setting uses boundary 2.55.
The 80% setting and the 95% setting are the two stopping settings. They differ only in the boundary. In the code and the stop config files they are the modes `fast` and `full`.
```

The 80% and 95% settings use the same judge pool with failover. They differ only in the test.

The 80% and 95% are the names of the two modes, as the code words them. They are nominal. The file marks the rule `STATUS = "UNCERTIFIED"`, and the correlation term it needs (rho_e 0.5) is a placeholder, not a measured value. Do not read a result stopped by this rule as a verified 80% or 95% claim. For Mode 1 at the 95% setting, use the Mode 1 labels below.

## Mode 1 and the ladder

Mode 1 reports the highest level the texts clear in the 95% one-sided stopping test. It is in the code and its results are held. These two lines come from `data/README.md`:

```
`aim.deploy.ladder.decide_ladder` is internal. Its results are not release 1 output: Mode 1 results stay held until the panel offset fix lands.
est.se_test must be SE_test with the rho_e 0.5 judge-by-text term, as in canonical Mode 1. The public scorer's plain SE is not SE_test and must not be passed as se_test.
```

### Mode 1 labels (show these with any Mode 1 result)

- Mode 1 reports the highest MHC level, L10 or L11, that the texts clear in the 95% one-sided stopping test, lowest level first. This open pack makes level claims at L10 and L11 only. L12 is not covered. A level clears only when theta - 2.55 x sqrt(SE_test^2 + se_cut^2) is at or above the level's cut.
- SE_test is the judge-by-text test standard error with rho_e 0.5 (a placeholder, not measured). A Mode 1 result built on any other standard error is not covered by XLNC's simulation study.
- In simulation, a claim of a level the texts do not reach happened in at most 0.24% of runs (judge-by-text share up to 0.5) and at most 4.06% (up to 0.8), with no estimate bias. With the per-cut shifts observed in an earlier stage of the study, the rate is at most 5.29% at rho 0.8. Most measurements clear no level.
- The range is theta +/- 2.3 x sqrt(SE_test^2 + 0.715^2). The value 0.715 logit is an allowance for the panel offset. We checked its coverage in simulation only. We did not check it on real texts with known values. The simulated texts were within 0.3 logit of a waypoint. In the least favorable simulated condition, the range held the true value in 95.15% of runs for the Deploy judge pair (mistral-small-3-2-24b-instruct with z-ai-glm-5-3-flash) and in 94.82% of runs for the two-judge L11 pair used in the simulation. For the L12 judge pair it was 90.0%, and that pair prints no 95% wording. A second simulation used texts far from the cut. It failed for the Deploy and L11 pairs. After 40 reads, a text far from the cut can get a printed score within 0.3 logit of the cut, and then its range can miss the true value. So release 1 prints "not yet calibrated" with the range and makes no claim of 95% coverage. It is a range, not a bound.
- At L11 this open pack seats one judge, mistral-small-3-2-24b-instruct, alone. We did not simulate the coverage of a range from one judge. The 94.82% figure above is for the two-judge L11 pair used in the simulation, not for one judge. A result from one judge uses the range theta +/- 2 x the standard error used by the stopping test, and it prints no coverage figure. With one judge, an error in the severity you supply moves the score one for one, because no second judge averages it. It is a range, not a bound.
- Stop settings. This open pack ships its own stop config, data/stop_config/open_pack_r1.json, and the code loads it from disk (aim/deploy/ladder.py, open_pack_stop_config). It lets the stopping test look when only one judge has been read. XLNC's simulation study checked a one-judge stop for mistral-small-3-2-24b-instruct alone, at L10 and at L11, with the 95% one-sided stopping test, for a judge-by-text share of read variance of 0.5 or lower. That share has not been measured, and the study assumed no bias in the estimate. The study checked stops made by the stopping test after at least 4 reads, and stops at the 40-read cap. A stop for any other reason, such as running out of items or reaching the cost stop, is outside that scope. A stop inside that scope carries the status IN_SIMULATION_STUDY_SCOPE. A stop with fewer than two distinct judges read outside that scope carries the status UNCERTIFIED_ONE_JUDGE_STOP, and no error rate is claimed for it. A one-judge result is shown as a range (the run output's one_judge field, line L4d): theta +/- 2 x the standard error used by the stopping test, with no coverage figure. Many one-judge orders end at the read cap with no level claimed, and in the simulations a one-judge L11 order never claimed L11 at any true level tested. The run output also carries a note to check the severity you supplied for that judge. L12 is not covered, and an L12 order is refused.
- Judge counts covered by the simulation study. XLNC's simulation study checked stops with two or more distinct judges read, and stops with one judge read when that judge is Mistral Small 3.2 24B at L10 or at L11. It used the 95% one-sided stopping test, a share of read variance from a persistent judge-by-text effect of 0.5 or lower (that share has not been measured), and no bias in the estimate. A stop with fewer than two distinct judges read outside that scope is UNCERTIFIED.
- The key certified_levels, in data/stop_config/open_pack_r1.json and in the frozen pack file, is a field name. It lists the levels that the file covers. It does not mean that a result at those levels is certified, and it says nothing about a result read from one judge. For a one-judge stop, read stop_status.
- NOT_SHOWN means not shown to meet the level's cut. It is never "below".
- Mode 1 results are held until the panel offset fix lands. The study behind these labels is XLNC's own internal simulation study. It is not an independent review. It is not a credential.

## The judge picker

The picker seats judges from the pack's per-level judge pool. The rule, in plain words: at the level of the current estimate, pick the judge with the highest MCpk. Use only judges that have Oct 25 patterns. Judges that the pool rule excludes by name are out. If the picked judge is unavailable, fail over to the next one in that level's order. In this repository you give the level with `--levels`, and the picker returns the judge for that level. When a seated judge is unavailable it is retired for the run and the next-ranked member of that level is promoted. `deepseek-v4-1-flash-1017` is the exception. It is in the pool at L10 and L11, but it is seated only at launch, and only if every judge above it in that level's order is unavailable then. It is never promoted during a run, because its dependence on some judges above it is unknown (labeled "dependence unknown, not independent"). If the judges above it are gone, the run pauses with `POOL_EXHAUSTED`. Of a flagged pair (two judges whose rating errors move together), only the better-fitting judge, the one with the higher MCpk, is in the pool. One judge is seated per level unless `--seats` says otherwise.

The pool file is the source of truth for which judges can be seated, in which order, at each level:

```
packs/rc-frozen-20261025-l8l12/RC_FROZEN_20261025_L8L12.json
```

Its `judge_pool` field lists the judges for each level. In this pack, L10 lists three judges, L11 lists two, and L12 lists none. Its `pool_rule` field states the rule. This release names no fixed set of judges beyond that file.

```
python3 -m aim.deploy.tools.pool_seating --pack packs/rc-frozen-20261025-l8l12/RC_FROZEN_20261025_L8L12.json \
    --routes ROUTES.json --listing LISTING.json --levels 10 --run-end ISO_INSTANT [--seats N] [--drop MODEL_ID,...]
```

The pack carries the pool order, the tie groups, the pairs whose dependence is unknown (labeled "dependence unknown, not independent") and the seat rules. `--routes` names each judge's provider and model id. `--listing` is a saved provider listing. `--run-end` is the latest instant the run could still read, with a zone.

Run the picker for one level at a time. With this pool, a request for levels 10 to 12 together in one design is refused with `POOL_INVALID` (exit 3).

### Exit codes

- 0: a seating was printed.
- 3: the rule paused or refused (`POOL_EXHAUSTED`, `POOL_INVALID`, or a level that is not offered).
- 64: the arguments were refused. Nothing was read.

## Run the tests

The tests need Python and numpy (see `requirements.txt`). They run offline and need no keys.

```
python3 -B -m unittest discover -s tests
```

## Request a calibration

A calibration gives the judge severities for a named scale and level range. With those severities you can score ratings with the code in this repository.

XLNC offers existing calibrations and custom calibrations for a scale. XLNC also builds custom scales with AIM Pipeline.

To ask, email matt@xlnc.co with the subject "Request a calibration". Please include four facts:

- What you measure: the construct or the task.
- The model or agent types you want to measure.
- The rough number of measurements per month.
- Who owns the budget or the timeline.

## License

The code, data files and the Oct 25 trial calibration pack in this repository are released under the Apache License, Version 2.0. The license text is in `LICENSE`. Trademarks are not licensed; see NOTICE and TRADEMARK.md.

## Contact

xlnc.co

## AIM Deploy on Harbor

AIM Deploy ships two small fixture datasets that run on stock [Harbor](https://pypi.org/project/harbor/) 0.28.0, the
task format agent benchmarks use. Everything runs locally, costs $0, needs no API key and uploads nothing: the wrapper
refuses `--upload`, `--share`, `--share-user`, `--launch`, `--public`, `--one-off-secret`, `--export-push` and
`--export-repo`, and Harbor telemetry is off.

- **Answer-key tasks** (`harbor/datasets/answer-key-fixture`, 6 tasks). Each task asks the performer to write
  `/app/answers.json` and is graded by a deterministic answer key (standard-library Python, no network, no model
  calls). The golden key lives only in the separate verifier container, never in the performer's image.
- **AIM judge-panel tasks** (`harbor/datasets/aim-panel-fixture`, 5 tasks). A host-side verifier
  (`aim_harbor.verifier:AimVerifier`) scores the work product with the open-source release scorer in this repo
  (`aim.deploy.severity.estimate_theta_with_caller_severities`) and reads back the measure and its standard error;
  the level shown is the band of the release's cut mapping (`aim/deploy/cut_se.py`) that holds the measure. The job
  config pins Harbor's error policy so an AIM error never retries the agent and is never scored 0. The ratings come
  from FAKE JUDGES (`harbor/datasets/aim-panel-fixture/_judges/fake`), test data that is not a calibration.

Limits today: the AIM judge-panel tasks and the "AIM Deploy only" text score run end to end with the open-source
release scorer and fake judges only; live judges are refused before any call. Judge severities come from the
scoring rows r3 of the published judge severity table, `ui/severity_table/PUBLISHED_SEVERITY_TABLE.json`. It is
the one copy in this repository, checked against its sha256 before every use. The scoring rows are the trial
calibration of Oct 25, 2026 for mistral-small-3-2-24b-instruct, z-ai-glm-5-3-flash and deepseek-v4-1-flash-1017, at
L10 and L11 only. The same file also lists the Cal-2027.01 calibration records (single-family certified, L12
exploratory, no L13 cell). Those records are self-certified by one model family: single-family certified, not an
external validity claim, and not a credential. The add-on does not score with them. The shipped job configs say `severities: published_table_r3` and use
the task's waypoint as the level; any other level, or a judge with no row, is refused with NO_PUBLISHED_SEVERITY,
never defaulted. You can still enter your own value instead (the page's severity field, where a blank field is
refused, never read as 0, or a mapping in the job config's `severities`). See `harbor/MODULE.md` for the add-on's
parts and install. The scorer holds
its level claims (`aim/deploy/ladder.py`), so a task's reward is whether the level band of the measure is at or above
the chosen level, every gate shows NOT REPORTED, and the standard error shown is the scorer's plain one, not the
stopping test's (`data/README.md`). A task's Harbor reward is only that pass flag; the measure, standard error and
level are in the trial's `verifier/aim_block.json`. The answer-key tasks, the Rasch measure,
regrade, import and the recorded demo run in full.

One command, from the repo root:

```
bin/aim-deploy harbor run --config harbor/job_configs/answer_key.yaml
```

That runs the built-in oracle agent plus three fixture performers (canned answers, some right, some wrong, and two
trials that write no usable answers file), then prints the results and writes a summary JSON to
`.harbor-work/summaries/<job>.json`. Other subcommands:

```
bin/aim-deploy harbor run --config harbor/job_configs/aim_panel.yaml   # AIM judge panel (release scorer, fake judges)
bin/aim-deploy harbor sweep   <job_dir>     # pass@1, then the Rasch measure or the level, for a finished job
bin/aim-deploy harbor regrade <job_dir>     # re-verify the saved artifacts into a new job folder; the agent is not re-run
bin/aim-deploy harbor import  <job_dir>     # the same job as evidence rows (xlnc.ingest.evidence.v1)
```

The answer-key path (sweep, Rasch measure, import) uses only code in this repository. To install the two Python
environments, and for Docker and the settings, see `harbor/MODULE.md`.

### What you get: pass@1 first, the Rasch measure beside it

**pass@1** comes first. It is the share of scored trials in which the performer got every item on a task right.
A trial that ended in an error (for example, no answers file) is shown as an error and left out of pass@1; it is
never counted as 0.

**The Rasch measure (AIM Deploy inverted CAT; item locations from declared MHC levels)** sits beside it: a measure in
logits with its standard error for each performer. It is estimated by this release's own inverted-CAT engine
(`aim/deploy/pinned_engine/engine.py`, `_mle_theta_se`: maximum likelihood, standard error 1/sqrt(test information)),
the engine the release itself ships, from the performer's right and wrong answers. The item locations are not
fitted from the data. Each task declares its level on the MHC scale in `task.toml`:

```
[metadata]
mhc_level = 10.0                                 # applies to every item in the task
item_mhc_levels = {"item__q3" = 11.0}            # optional per-item override
```

The level becomes the item's location by a fixed mapping, `(level - 10.5) * 0.8` logits
(`aim_harbor/icat.py`). An item with no declared level is listed as
NO_DECLARED_LEVEL and left out of the measure; its location is never guessed. If no item has a level, the measure is
an error, never 0. A performer who got every item right (or every one wrong) is shown as above (or below) the range,
with no number. The levels in `harbor/datasets/answer-key-fixture` are fixture values set by the task author for the
demo, not calibrated, so the measure is only as good as those declared levels. The importer (`aim-deploy harbor
import`) writes the same scored answers as evidence rows and shows the same measure.

On the fixture run, two performers both have pass@1 0.0, yet their Rasch measures differ by about 1.3 logits
(0.33 and -1.01), because one of them got 10 of 15 items right and the other 6 of 15.

### Why both numbers appear

pass@1 comes first because it is the number Harbor and Kaggle leaderboards already use: the share of scored trials
in which a performer got every item on a task right. Trials that ended in an error are left out of it, never counted
as 0. The Rasch measure sits beside it. It is a measure in logits with a standard error, estimated from the same right
and wrong answers with each item placed at its task's declared MHC level, so it uses every item rather than only the
all-correct flag. Two performers with the same pass@1 can therefore still be told apart, and any gap can be read
against its uncertainty. A performer who got every item right, or every one wrong, has no finite measure: it is shown
as above or below the range, never as a number.

## Local demo UI

Early preview, not a scoring product yet. With fake judges the page shows test data, not a real result.

The release's own `ui/` folder holds the main AIM Deploy local app (also an early preview); start it as `ui/README.md`
says. The page below is the Harbor add-on's own view: Harbor jobs, regrades and recorded results.

One local web page that shows AIM Deploy working, with or without Harbor. It runs on your computer only (127.0.0.1)
and needs no internet in the recorded-results demo.

Start it:

    bin/aim-deploy ui                     # or choose the port: bin/aim-deploy ui --port 8766

Then open the address it prints (http://127.0.0.1:8765/ unless that port is taken, in which case it picks a free
port and says so). Stop it with Ctrl-C; the app forgets any key when it stops.

### What you can do

- **Demo with recorded results (no keys).** Replays two recorded results (Oct 25, 2026 calibration panel, two
  paragraphs by Benjamin Franklin, 1729). Every screen and every result is labeled RECORDED EXAMPLE. Nothing is run and
  no judge is called.
- **Set up and run.** A short wizard:
  1. Choose a judge provider: an OpenAI-compatible endpoint (enter its base URL), Venice (preset base URL
     https://api.venice.ai/api/v1), or **Fake judges (offline test, $0)**.
  2. Enter your API key (not needed for fake judges). The page shows only "Key set". "Forget keys" clears it.
  3. Choose a mode:
     - **Run with AIM Deploy only (no Harbor):** paste a text or choose a file. The performer can be a person, an AI or
       a robot. Fake judges can score the fixture work products listed on that screen; any other text needs real
       judges, which AIM Deploy refuses today (see "Your key"). **Judge severities** start on the published
       judge severities: choose L10 or L11 and the page shows the six rows of table r3 with the chosen level
       highlighted; the result shows "Severity: published table r3, L11 (...)" for each judge. Or choose **Enter my
       own severity**: a value from -3 to +3 (positive means a harsh judge; 0 means average), shown as "Severity: a
       value you entered".
     - **Run with Harbor:** run a task or dataset from `harbor/datasets` with Harbor's oracle agent, **re-score a saved
       Harbor job** (Harbor re-runs only the grader; the agent is not run again), or **import a Harbor run**.
       Harbor runs with the AIM judge panel use the fake judges only; with a live provider chosen they are refused
       with an error, never switched to fake judges silently. A run of several judge-panel tasks shows its pass rate
       and each trial; the per-trial levels are in each trial's `verifier/aim_block.json`.
  4. Results. Long runs continue in the background; the page checks every second.

### Reading the results

The pass rate (pass@1) comes first, then the level on the MHC scale with its
standard error, the level's status word, a ruler, each gate's result, and which judges produced the reads. Every
result carries the line "Trial calibration. Unsigned and tentative. Not for decisions."

**Why both numbers.** The pass rate is the share of scored tasks the performer passed on the first try. It is easy to
read, but it depends on which tasks were in the set: an easier set gives a higher rate. The level on the MHC scale
places the work on one ruler shared by people, AIs and robots, and it comes with a standard error, so results from
different task sets can sit side by side. An errored trial is left out of both numbers; it is never counted as 0.

Errors are shown as errors, in red, with their type and message, never as 0 or a blank. A gate that AIM did not report
is shown as NOT REPORTED, never as passed. The level comes from the release's own cut mapping
(`aim/deploy/cut_se.py`); the UI computes no score.

### Your key

The key is sent once to the local app and held only in its memory. It is never written to a file, log, TOML, YAML,
cookie, URL or browser storage, and never sent back to the page. It goes only to the judge provider you chose. The page
loads nothing from the internet (Content-Security-Policy `connect-src 'self'`) and sends no telemetry. Today AIM Deploy
refuses live judge calls, so a real key is refused before any call is made, and the result shows that refusal as an error.

### Branding

Every screen carries the XLNC Plumb Line mark and the XLNC Platinum palette, set in one file
(`aim_harbor/ui/brand.py`). The two logo PNGs in `aim_harbor/ui/static/` are exact copies of the final logo files, pinned by
sha256 in `brand.py` and checked by `tests_harbor/test_brand.py`. The marks are used here for the local demo only.

### Screenshots

![Setup wizard, step 2: the API key, shown only as "Key set" once it is set](docs/screenshots/wizard.png)

![Run with AIM Deploy only: score a text with the published judge severities at L10 (cropped below the units line)](docs/screenshots/mode1.png)

![Result of a run with AIM Deploy only, with the fake judges: the level with its standard error, scored by the release scorer](docs/screenshots/mode1_result.png)

![Run with Harbor: run, re-score or import a Harbor job](docs/screenshots/mode2.png)

![Results of an imported Harbor answer-key job: pass@1 first, errored trials shown as errors, then the Rasch measures from the AIM Deploy inverted CAT; file paths are covered with gray boxes](docs/screenshots/results.png)

![Demo with recorded results: the level on the MHC scale with its standard error, labeled RECORDED EXAMPLE](docs/screenshots/recorded.png)

![An error shown as an error, never as 0](docs/screenshots/error.png)

### Tests

Install the two Python environments first, from the top folder of the repository (the same commands as the Install
section of `harbor/MODULE.md`):

    python3 -m venv .venv && .venv/bin/pip install -r requirements.txt pytest
    python3 -m venv .venv-harbor && .venv-harbor/bin/pip install -r harbor/requirements-harbor.txt

Then run the tests:

    .venv/bin/python -B -m pytest -q -p no:cacheprovider tests_harbor -m "not docker"   # fast
    .venv/bin/python -B -m pytest -q -p no:cacheprovider tests_harbor                   # also runs real Harbor jobs (Docker)

The fast run needs no Docker, no key and no network. A test that runs code in Harbor's own Python is skipped, with the
reason ".venv-harbor missing", when `.venv-harbor` is not installed. The Docker tests are skipped when Docker, Docker
Compose or the Harbor command is not available, or when `AIM_HARBOR_SKIP_DOCKER=1` is set. A few tests read a saved
Harbor job that is not part of this repository; they are skipped with that reason. The manifest and layering tests
need the add-on's development checkout and are skipped here with the reason "development checkout only". One logo
test compares the logo PNGs with the original logo files in a folder named by `XLNC_LOGO_FINALS_DIR`; it is skipped
with the reason "XLNC_LOGO_FINALS_DIR is not set to a folder on this machine" when that variable does not name a
folder, and the sha256 pins in `brand.py` remain the check. Every skip prints its reason with `-rs`.

One test checks that a test API key is never written to disk: it scans this repository, the work folder and the
system temporary folder for that key. Another test run on the same machine can write copies of the test files,
which hold the key, into the shared temporary folder at the same time. When other test runs share the machine, give
this run its own empty temporary folder, for example by starting the command with `TMPDIR="$(mktemp -d)"`.
