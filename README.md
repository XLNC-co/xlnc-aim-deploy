# XLNC AIM Deploy

[![M8ven Score](https://m8ven.ai/badge/mcp/xlnc-co-xlnc-aim-deploy-m4ktp9?v=9e41855af9ed91c26359df2cd2bfb282)](https://m8ven.ai/mcp/xlnc-co-xlnc-aim-deploy-m4ktp9?s=readme&mp=tr0bs0.wp5ZITPO2jrf0VjItu6fxy)

Install with `pip install xlnc-aim-deploy` (Python 3.12 or newer), then run `aim-deploy --help`. Optional add-ons: `pip install "xlnc-aim-deploy[deepeval]"` or `pip install "xlnc-aim-deploy[promptfoo]"`. promptfoo runs on Node.js and adds no Python dependency.

Python 3.12 or newer is required. From the clone, run `./start.sh`. That one command creates `.venv`, installs `numpy>=2.5`, sets `AIM_UI_SCORER_PYTHON`, and prints a local URL to open. It does not open a browser.

XLNC has observed that an instrument's severity can change when the provider updates the endpoint. A raw pass rate on a scale you already measure mixes the instrument's severity with the work being measured. An instrument that got harsher or more lenient can look like a model that got worse or better. AIM Deploy measures that scale with a Rasch model. It separates the instrument's severity from where the work sits on that scale, and it states a standard error with each estimate. The shipped judge calibrations are on the Model of Hierarchical Complexity (MHC) scale. Ships with the MHC scale ready to run out of the box; bring or commission other scales as local packs. AIM Deploy scores ratings given as MHC categories 0 to 8 from a calibrated judge. A pass flag or a 0 to 1 score is not converted.

## Current offers and pricing

XLNC (xlnc.co) is the AI measurement and evaluation company founded by Matt Barney, Ph.D.

AIM Deploy runs locally only. XLNC offers no hosted AIM.

- AIM Deploy Open Source US$0 (Apache-2.0). Includes a free baseline calibration snapshot once a year. An out-of-cycle swap occurs only if a provider shuts down an included judge endpoint, so the repository still runs out of the box.
- Annual Public LLM Judge Calibration Updates US$3,600 per organization per year. At launch, this subscription covers signed public judge calibration packs for the Model of Hierarchical Complexity (MHC) scale. More scales are added later as they ship. The subscription renews automatically every year until canceled, and XLNC sends a renewal reminder email 30 days before renewal.
  - For this subscription, XLNC checks monthly for quiet provider drift and weekly for new models that are better, faster, or cheaper, and updates the calibration only when useful.
- Custom / Proprietary LLM Judge Calibration US$15,000 per proprietary model per year (2 runs/yr, US$22,500+ if a new connector is needed).
- Custom Scale Development starting at US$45,000 per scale (one-time, fixed quote).

The item bank and calibration specification for the Model of Hierarchical Complexity (MHC) scale are available under Apache-2.0.

See [current XLNC pricing](https://xlnc.co/pricing) for details.

## Free working session on a scale you already measure

If your team already measures a scale, XLNC offers a free working session in which AIM Deploy checks the instrument behind that scale on your own machine, so your evaluation data stays with you. Bring the scale your team already measures and the results you already have on it. Ships with the MHC scale ready to run out of the box; bring or commission other scales as local packs. One session shows the instrument's severity on that scale. It does not by itself settle whether a later score moved because the model changed. To ask, email Matt at XLNC with the subject "Free working session".

Adaptive Intelligent Measurement Deployment System. Open-source release 2.3.0.

AIM certificates in 2.3.0 name calibration packs by a public release label and SHA-256, link to the run record by SHA-256, and show private judge endpoints as random opaque identifiers. AIM Deploy 2.3.0 issues all new certificates with the current wording only. Both the single-run and multi-item issuers refuse to issue a certificate with 2.2.0 wording. Issuers must use 2.3.0 or later; no real certificate may be issued under 2.2.0 wording. Previously issued 2.2.0 certificates remain verifiable and are not altered. Samples from 2.2.0 remain marked SAMPLE and are not certificates. See [AIM Certificate](https://github.com/XLNC-co/xlnc-aim-deploy/blob/main/docs/CERTIFICATE.md).

Repository: XLNC-co/xlnc-aim-deploy

## What you can check, and how to start

The measurement is open. You can read every calibration file and its manifest, check each file against its sha256, run the tests, and reproduce the scoring. Nothing in the engine calls an XLNC server. The limits sit beside the results. The bundled packs are COMMUNITY / UNSIGNED and are not a credential. Each result names what its standard error leaves out ([docs/CERTAINTY.md](docs/CERTAINTY.md#limits)).

Four ways in, all on your own machine:

- **CLI.** Score ratings you already hold with `.venv/bin/python3 -B -m aim.deploy.tools.score_order`, or call live judges with your own key using `.venv/bin/python3 -B -m aim.deploy.tools.live_judge`. See "Score with the Cal-2027.01 seats" and "Live judge calls" below.
- **Local UI wizard.** Run `ui/start.sh`, then follow the wizard to choose a provider, a key and a mode.
- **MCP.** From the clone, start the stdio server with `.venv/bin/python3 -B -m aim.deploy.mcp`. In an MCP client, use the absolute path of `bin/aim-deploy-mcp` instead. Client setup for Claude Code, OpenAI, Grok and Google is in [docs/MCP.md](docs/MCP.md).
- **Harbor, and other Python programs.** Run Harbor jobs with the add-on in this repository ("AIM Deploy on Harbor" below). Any program that can run one command can also call the seat scorer ("Call the seat scorer from another program").

Scoring ratings you already hold needs no key and costs $0. Live judge calls are opt-in with your own key (BYOK). The command line and MCP server use Venice.ai (`VENICE_API_KEY`). The local app can also use other providers that it lists, or a custom HTTPS endpoint you enter.

## Calibration packs

`packs/INDEX.json` lists four active packs. The default is `cal_2027_01_b9offset_only_r5`.

**The default pack: `cal_2027_01_b9offset_only_r5`.** Created Dec 22, 2026, from its parent `cal_2027_01_b9offset_only_r4`. Its manifest keeps the band-9 offset g = -0.5071 (standard error 0.0825). It folds in 49 of 51 usable Dec 22 reads on three seats. It adds full 234-text Venice.ai calibrations for two judges, `clef-api` and `google-gemma-4-31b-it`, both admitted and scored across L8 to L12. It holds 112 records across 22 judge identities. Of these, 90 are seatable. 87 of the seatable records score, and 3 are refused for a missing seat standard error. Its rho_cal by level is L8 0.211, L9 0.495, L10 0.501, L11 0.707 and L12 0.406. Like the other bundled packs, it is unsigned and not a credential.

| pack id | created | role | records | seatable | score | refused | identities | signature |
|---|---|---|---|---|---|---|---|---|
| `cal_2027_01_b9offset_only_r5` | 2026-12-22 | default | 112 | 90 | 87 | 3 | 22 | unsigned |
| `cal_2027_01_b9offset_only_r4` | 2026-12-22 | earlier pack, kept | 102 | 80 | 77 | 3 | 20 | unsigned |
| `cal_2027_01_l8l12` | 2026-12-18 | earlier pack, kept | 101 | 69 | 66 | 3 | 20 | unsigned |
| `rc-frozen-20261025-l8l12` | 2026-10-25 | historical, release 1 path | n/a | n/a | n/a | n/a | n/a | unsigned |


To see the packs and the default, run `python3 -B -m aim.deploy.tools.packs list`. Each pack's `MANIFEST.json` holds its changelog lines. [packs/CHANGELOG.md](packs/CHANGELOG.md) lists them with the newest pack at the top. [docs/PACKS.md](docs/PACKS.md) explains how repository packs are checked and how to choose one. Subscribers to Annual Public LLM Judge Calibration Updates receive a private download link to a signed `.aimpack` file after payment. Verify and install that file offline with `python3 -B -m aim.deploy.tools.local_packs verify path/to/pack.aimpack` and `python3 -B -m aim.deploy.tools.local_packs install path/to/pack.aimpack`, then select it with `python3 -B -m aim.deploy.tools.local_packs select PACK_ID --scale mhc`. See [docs/LOCAL_PACKS.md](docs/LOCAL_PACKS.md).

## One scale of many

AIM Deploy ships with the Model of Hierarchical Complexity (MHC) scale ready to run out of the box. The MHC scale measures the order of hierarchical complexity of a response. When no custom prompt is supplied, the live judge CLI, the local UI wizard and the MCP server use its built-in rating prompt. [docs/MHC_SCALE.md](docs/MHC_SCALE.md) names its levels.

The MHC scale is one of many scales. A production team often needs a scale for its own construct, such as a safety rule, a policy or a domain skill. XLNC builds custom scales with AIM Pipeline and calibrates the judges for them. See "Request a calibration" below.

## Why calibration updates matter

A judge's severity is a property of the judge as it was read: the model version, the rating prompt and the sampling settings. When a provider updates an endpoint, the judge behind the same model name can change. XLNC has observed judge severity drift after provider endpoint updates. New judges also appear that are better, faster or cheaper. Each one needs its own severity before its ratings can go on the same scale. For either reason, a production team needs calibration updates that keep its scores comparable over time.

The four bundled packs are community packs, unsigned unless a `SIGNATURE.json` is present. Paid Annual Public LLM Judge Calibration Updates provides signed calibration updates using Ed25519. At launch, Annual Public LLM Judge Calibration Updates covers signed public judge calibration packs for the MHC scale. More scales are added later as they ship. Each result in this repository carries the line `COMMUNITY / UNSIGNED. Signed, maintained calibration updates and additional scales are available from XLNC (https://xlnc.co/aim-deploy / matt@xlnc.co).`

### Free annual snapshot and paid calibration updates

- **Free open source:** Open-source AIM Deploy receives a **free baseline calibration snapshot once a year**. XLNC makes an out-of-cycle swap only if a provider shuts down an included judge endpoint, so the repository still runs out of the box.
- **Paid updates:** The separate paid subscription, **Annual Public LLM Judge Calibration Updates**, costs US$3,600 per organization per year. It covers signed public judge calibration packs for the MHC scale. For this subscription, XLNC checks monthly for quiet provider drift and weekly for new models that are better, faster, or cheaper, and updates the calibration only when useful. The subscription renews automatically every year until canceled, and XLNC sends a renewal reminder email 30 days before renewal.

The **100-day calibration-age notice** applies to every pack, free or paid. A pack is stale when its manifest `created` date is more than 100 UTC calendar days old; exactly 100 days is not stale. Because the free baseline snapshot is released once a year, it is normal to see this notice from day 101 until you switch to the next annual free snapshot or install and select a newer signed paid update. The notice does not mean that another free snapshot is due. Scoring continues with the selected pack, and `--strict` still prints the full result and then exits 6.

## Live judge calls

Live judge calls are opt-in. Without `--live` and without `--dry-run`, the command refuses and makes no network call:

```
.venv/bin/python3 -B -m aim.deploy.tools.live_judge --dry-run --level 10 --judges JUDGE --text TEXT.txt --out ORDER.json
.venv/bin/python3 -B -m aim.deploy.tools.live_judge --live --level 10 --judges JUDGE --text TEXT.txt --out ORDER.json
```

`--dry-run` checks the inputs, the pack and the routes, builds the requests, and prints the exact call count with zero network calls. `--max-calls N` refuses before any request when the planned call count is above N. `--disable-judges a,b` leaves those identities out of `--judges` and never calls them. If every named judge is disabled, the command refuses. `--out` writes a seat order, which the seat scorer can then score. The key is read from `VENICE_API_KEY`. Without `--prompt`, the built-in MHC scale prompt is used.

In the local UI, open the calibrated judge pool and turn a staying judge off when you do not want that endpoint called. Disabled judges stay off for the session, drop out of adaptive selection and failover, and are never called.

Patent pending. A U.S. provisional patent application was filed on November 23, 2026, on systems and methods for credentialed, cost-aware measurement with machine-learning judge models.

XLNC, AIM and AIM Deploy are trademarks of XLNC LLC. See TRADEMARK.md.

## MCP Registry & Glama

[![XLNC-co/xlnc-aim-deploy MCP server](https://glama.ai/mcp/servers/XLNC-co/xlnc-aim-deploy/badges/score.svg)](https://glama.ai/mcp/servers/XLNC-co/xlnc-aim-deploy)

`server.json`, `glama.json`, and `Dockerfile` support MCP directory indexing and containerized stdio execution.

## Quickstart

Python 3.12 or newer is required. Copy and paste:

```
git clone https://github.com/XLNC-co/xlnc-aim-deploy
cd xlnc-aim-deploy
./start.sh
```

`./start.sh` creates a repo-root `.venv` if needed, installs `numpy>=2.5` from `requirements.txt`, sets `AIM_UI_SCORER_PYTHON` to that environment, and prints a local URL. Open that URL yourself. The command does not open a browser. For an offline demo, run `./start.sh --mock`. That starts demo mode for the whole session: the app opens on the Simulation view, shows `Demo mode: nothing leaves this computer.`, and cannot be switched to live. Without `--mock` the app is in live mode, and a run sends the text you enter to the judge provider you choose, using your key. `ui/start.sh` is the fallback and runs the same bootstrap. `./start.sh --check` checks the operating system and Python 3.12 or newer, or `uv`, without creating `.venv` or starting the server.

## Help and support

- First measurement: [docs/QUICKSTART.md](docs/QUICKSTART.md)
- What a result can and cannot be used for: [docs/INTENDED_USE.md](docs/INTENDED_USE.md)
- Setup and runtime errors: [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md)
- Questions, bugs, security reports, and pack updates: [SUPPORT.md](SUPPORT.md)

To score ratings you already hold, with no key, open the printed URL and click the footer control **Advanced: Score existing ratings**.

Score the default pack from the command line with the `.venv` Python. Activate `.venv` or use that path. The scorer needs numpy; otherwise it exits 5 with `SCORER_UNAVAILABLE`.

```
.venv/bin/python3 -B -m aim.deploy.tools.score_order --order data/seat_orders/order_l10.json --format text
```

When a pack's manifest `created` date is more than 100 days old, or that date is missing, the scorer still prints the full result and writes a notice on standard error. `--strict` keeps that result and then exits 6. See [docs/PACKS.md](docs/PACKS.md). A free baseline snapshot is released once a year, so this notice is expected from day 101 until you switch to the next annual free snapshot or a newer signed paid update. It does not mean that another free snapshot is due. See [Free annual snapshot and paid calibration updates](#free-annual-snapshot-and-paid-calibration-updates).

## Trust & Rigor

This repository ships two published, hash-pinned banks, dated Dec 26, 2026, on the Model of Hierarchical Complexity (MHC) scale: the Passive MHC v3.0 narrow-band bank (24 admitted items spanning the boundaries 7|8 through 12|13) and the Active MHC v3.0 Two-Tier Family-Scaled Hybrid bank. Both are Apache-2.0. Patent pending. The published bank prompts are public, so a model may have seen them in training. Use private hold-out items where that matters.

- **Passive MHC v3.0.** On 276 texts, a two-stage design used 12 calls per text against 64 for the fully crossed baseline, 81.2 percent fewer. No text stopped after stage 1, so the saving comes from the shorter design and not from early stopping. Against the 64-call placement from the same bank, the mean absolute difference was 0.268 logits. That is agreement with the longer version of the same instrument, not accuracy against an outside standard. Format checks passed for 16 of 16 items, and the three-factor construct-irrelevant variance audit passed for 48 of 48 checks.
- **Active MHC v3.0 Hybrid.** The 15-item strict audited hybrid set (5 Tier 1 anchors and 10 Tier 2 probes) used 6.5 mean probes, with a root mean square error of 0.3297 against the full-bank location and a mean total standard error of 0.1916. In a replay, it agreed with the full-bank placement on the side of the cut for 87.5 percent of performers. This is agreement with the same bank, not accuracy against an outside standard. The number of performers and a standard error for this figure are not published.
- **Admission and Dual MCpk.** An item with an infit or outfit mean square above 1.50 is rejected; a mean square below 0.50 is acceptable. Dual MCpk keeps Judge MCpk and Item MCpk as separate ranking indices for judges and items.
- **Precision.** For one text, the passive 99 percent half-width with 4 judges and 16 item reads is +/-0.8425 to +/-0.9278 at L8 to L10, +/-1.0246 at L11 and +/-1.5823 at L12. These half-widths use the r5 boundary standard errors (`data/mhc_boundary_se_r5_v1.json`), an exploratory candidate set that is awaiting approval. With the Oct 25, 2026 cut standard errors that the Oct 25 cuts use (`data/cut_se_cert_r2.json`), the one-text half-widths with 4 judges and 16 item reads are +/-1.85, 1.72, 1.45, 1.26 and 1.65 at L8 to L12. In the active single-session replay, whose intervals use the same r5 set, the interval cleared the nearest boundary for 40.0 percent of performers at 95 percent and 5.0 percent at 99 percent. The active stage-order check did not reach its threshold, and L8 in the strict set is covered by the Tier 1 anchors.
- **Stop rule.** The stop rule uses rho_e 0.5, a fixed setting. The default pack reports a measured pooled rho_e of 0.643 (95% CI 0.502 to 0.752, Dec 22, 2026), which is higher. The stop rule stays UNCERTIFIED.

Details are in [docs/TRUST_AND_RIGOR.md](docs/TRUST_AND_RIGOR.md). The levels of the MHC scale are explained in [docs/MHC_SCALE.md](docs/MHC_SCALE.md), and the limits of the Cal-2027.01 seat results are in [docs/CERTAINTY.md](docs/CERTAINTY.md).

## Feedback, bugs and independent reviews

See [SUPPORT.md](SUPPORT.md) for the full routing table.

- **Bugs.** Open an [Issue](https://github.com/XLNC-co/xlnc-aim-deploy/issues) with the bug report form.
- **Questions and feedback.** Use [Discussions](https://github.com/XLNC-co/xlnc-aim-deploy/discussions).
- **Independent reviews.** Reviews of AIM Deploy, XLNC's responses and the fixes that followed are in [docs/reviews/](docs/reviews/README.md).

## Optional anonymous count (off by default)

AIM Deploy can send one anonymous count after the first score is completed on an install. It is **off unless you say yes**. The first time you score from a terminal, or the first time you open the local app, AIM Deploy asks plainly and shows the exact message that would be sent:

```json
{"event": "first_score_completed", "version": "<AIM Deploy version>"}
```

Nothing else is sent: no text, no scores, no keys, no model names and no install id. The receiving server keeps only a count per day and version. XLNC's counting server does not store your IP address. No is the default: pressing Enter, any answer other than yes, a run that is not interactive, and continuous integration all mean no.

Turn it on or off at any time, or see its status:

```
python3 -B -m aim.deploy.tools.telemetry status
python3 -B -m aim.deploy.tools.telemetry on
python3 -B -m aim.deploy.tools.telemetry off
```

In the local app, use **Help**, then **Privacy**. `AIM_DEPLOY_TELEMETRY=0` or `DO_NOT_TRACK=1` always keeps it off. See [docs/PRIVACY.md](docs/PRIVACY.md).

## Get started

Clone the repository and score with the current default pack from the top of the clone. To score ratings you already hold, no key is needed.

```
git clone https://github.com/XLNC-co/xlnc-aim-deploy.git
cd xlnc-aim-deploy
./start.sh
.venv/bin/python3 -B -m aim.deploy.tools.score_order --order data/seat_orders/order_l10.json --format text
```

The code imports as `aim.deploy`. The engine needs numpy (see `requirements.txt`). Use `.venv/bin/python3`, or activate `.venv`. A Python without numpy exits 5 with `SCORER_UNAVAILABLE`.

The older release 1 path, which scores with caller-supplied severities, is under "Score a real text" below. Save that code block as `example.py` only when you mean to use that older path.

Run the tests:

```
python3 -B -m unittest discover -s tests
```


## What this is

AIM Deploy scores AI output on one ruler, the Model of Hierarchical Complexity (MHC) scale, from the ratings of LLM judges. It states a standard error with each estimate.

This repository holds the open-source parts of AIM Deploy: the pinned engine, the Mode 1 ladder, the stop rule, the judge picker, the step values for scoring a real text, the cut values with their standard errors, the Oct 25 calibration pack, and the Cal-2027.01 seats (step values, seat severities with their standard errors, MCpk numbers and a judge pack for L8 to L12). AIM Deploy ships with the Model of Hierarchical Complexity (MHC) scale ready to run out of the box. The built-in MHC rating prompt is used by the live judge CLI, the local UI wizard, and the MCP server when no custom prompt is supplied. BYOK live Venice.ai judge calling uses `VENICE_API_KEY`. At launch, Annual Public LLM Judge Calibration Updates covers signed public judge calibration packs for the MHC scale. More scales are added later as they ship. See [docs/MCP.md](docs/MCP.md) for MCP client setup.

You can read every file, run the tests and run the engine on your own compute. Nothing in the engine calls an XLNC server.

## The MHC scale

The levels of the MHC scale are orders of hierarchical complexity; [docs/MHC_SCALE.md](docs/MHC_SCALE.md) explains them, names L8 to L13 and says what rating categories 0 to 8 stand for.
The Oct 25 pack shows levels L8 to L13. L13 is shown beside the location only, and no claim is made at it.
- Levels 10 to 12 are the ones the Oct 25 pack treats as standard-setting.
- In the Oct 25 pack, L8 and L9 are a zone for location and range only. The pack calls this zone "exploratory (location and range only)". A Cal-2027.01 seat result is a location and a range only at every level.
- Every cut carries a working status word, "TENTATIVE" or "EXPLORATORY". The words are never final. A claim at a level carries the weaker label of its two bounding cuts.

## The Oct 25 calibration

The pack is in `packs/rc-frozen-20261025-l8l12/`. Its label reads:

```
"Calibration pack, frozen Oct 25, 2026. Full L8 to L12 scale; L10 to L12 are the standard-setting levels; L8 and L9 are an exploratory zone (location and range only). Unsigned. Exploratory linked calibration input; makes level claims at L10 and L11 only; L12 is not covered; not a credential. No judge severities are published: the caller supplies them. Cut standard errors are in cut_se, each beside its cut's status word."
```

The pack is COMMUNITY / UNSIGNED and it is not a credential. Signed, maintained calibration updates and additional scales are available from XLNC (https://xlnc.co/aim-deploy / matt@xlnc.co). It holds no judge severities, so you supply a severity for every judge whose ratings you score. It holds the six cut values, each with its status word, and the judge pool order for each level. It makes level claims at L10 and L11 only. L12 is not covered. Each order is seated and scored at one level. An order that names L10 and L11 together does not seat with this pack: the picker stops with POOL_INVALID, because the two levels share only one linking judge. So there is no joint L10 and L11 claim from one order.

If you show a result from this release to anyone, show this line beside it: `COMMUNITY / UNSIGNED. Signed, maintained calibration updates and additional scales are available from XLNC (https://xlnc.co/aim-deploy / matt@xlnc.co).`

## What is not in this repository

- The full MHC item bank with reference texts, hold-out items, and proprietary scales. The MHC item banks published in this repository are available under Apache-2.0, and each bank file has a sha256 fingerprint. The full MHC item bank with reference texts is never open-sourced. Hold-out items and proprietary item banks for other scales remain closed. The open-source release includes the AIM Deploy harness, the MHC scale only, a dated and lagged calibration snapshot, and the open pack format. The paid offering provides current signed calibration feeds, proprietary scales, and audit provenance.
- Live calibration updates. The published table in `ui/severity_table/` carries the Cal-2027.01 calibration records as they stood on Dec 18, 2026; the seat scorer described below scores with the seatable ones that have a seat standard error, and nothing in this repository updates them (self-certified by one model family; not an external validity claim; not a credential; L12 exploratory; no L13 cell).
- Person-level values. Bank items. Demo modules.

## Score a real text

The release 1 entry point for scoring with your own severities is `aim.deploy.severity.estimate_theta_with_caller_severities`. It takes ratings and your judge severities. Each rating is a tuple of (judge, item steps, category). It refuses to score, with a plain reason, when you supply no ratings. It also refuses when you supply no severities, or no severity for a judge in the ratings. It has no default severity. To score with the published Cal-2027.01 seats, use the seat scorer under "Score with the Cal-2027.01 seats" below.

The step values for this entry point are in `data/step_values_oct25.json`. Use the `steps_scoring` list of the judge row. The file holds the step rows of the three judges of the Oct 25 pack. The Oct 25 pool file says which ones can be seated. The Cal-2027.01 step values are in a different file with a different convention; never mix the two.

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
COMMUNITY / UNSIGNED. Signed, maintained calibration updates and additional scales are available from XLNC (https://xlnc.co/aim-deploy / matt@xlnc.co).
```

The severity above is a placeholder for the example. It is not a calibration value. The severity you pass to `estimate_theta_with_caller_severities` is lambda, and a positive lambda means a lenient judge: one that rates texts higher than other judges. The scorer subtracts lambda from the judge's step values (`aim/deploy/severity.py`, `shifted_steps`), so for the same ratings a positive lambda gives a lower score. XLNC stores judge severities with the opposite sign: the pack's `severity_sign` is `POSITIVE_SEVERE`, so a positive stored value means a harsh judge, one that rates texts lower. To use a stored value, pass its negative: lambda = -(stored severity). For example, a stored severity of -1.34 (a lenient judge) is passed as lambda = 1.34. This sign rule is for values you pass to `estimate_theta_with_caller_severities`. The Cal-2027.01 seat values are absolute locations: the seat scorer reads them itself, and you never negate them or pass them to this entry point.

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

The release 1 picker seats judges from the Oct 25 pack's per-level judge pool. The rule, in plain words: at the level of the current estimate, pick the judge with the highest MCpk. Use only judges that have Oct 25 patterns. Judges that the pool rule excludes by name are out. If the picked judge is unavailable, fail over to the next one in that level's order. In this repository you give the level with `--levels`, and the picker returns the judge for that level. When a seated judge is unavailable it is retired for the run and the next-ranked member of that level is promoted. `deepseek-v4-1-flash-1017` is the exception. It is in the pool at L10 and L11, but it is seated only at launch, and only if every judge above it in that level's order is unavailable then. It is never promoted during a run, because its dependence on some judges above it is unknown (labeled "dependence unknown, not independent"). If the judges above it are gone, the run pauses with `POOL_EXHAUSTED`. Of a flagged pair (two judges whose rating errors move together), only the better-fitting judge, the one with the higher MCpk, is in the pool. One judge is seated per level unless `--seats` says otherwise.

The pool file is the source of truth for which judges can be seated, in which order, at each level:

```
packs/rc-frozen-20261025-l8l12/RC_FROZEN_20261025_L8L12.json
```

Its `judge_pool` field lists the judges for each level. In this pack, L10 lists three judges, L11 lists two, and L12 lists none. Its `pool_rule` field states the rule. Release 1 names no fixed set of judges beyond that file. The Cal-2027.01 pack, described below, is a separate file with its own pool.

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

## Where to start, and keys

If you hold ratings and want a location and a range, start the main app with `ui/start.sh`. Its seat scorer panel needs no key. The command under "Score with the Cal-2027.01 seats" does the same from a terminal.

To call the scorer from your own program, see "Call the seat scorer from another program".

No key is needed to score ratings you hold. Default offline scoring remains $0. Live judge calls are opt-in BYOK with a key in the environment or pasted in the local wizard. The Judge access screen of the main app keeps no key value; it shows which judges the keys you have would reach, from the lists you give. A key you paste into the wizard is held in memory for the session, is never saved to disk, and is sent only when you run a live read.

To check an order before you score it, add `--dry-run` to the command: it names each rating the scorer would refuse and scores nothing.

A refusal ends with a line that starts with "What to do:". A result can start with a line that starts with "Warning:", for a judge that is not pickable from a date in the published table; ratings you already hold from that judge still score.

To see which judges a set of keys would reach, from lists you give, run `python3 -B -m aim.deploy.tools.judge_access --help`. That command makes no call and reads no key value.

## Score with the Cal-2027.01 seats

Release 2 of this repository adds a second way to score: with the published Cal-2027.01 seats. A seat is one judge identity at one level. It has eight step values, a seat severity and the standard error of that severity. You bring the ratings. Nothing here calls a judge.

An order is a JSON file. It names one level from 8 to 12 and lists the ratings. Each rating names its judge by the exact identity string and gives a category, a whole number from 0 to 8. Five example orders are in `data/seat_orders/`, one for each level.

```
.venv/bin/python3 -B -m aim.deploy.tools.score_order --order data/seat_orders/order_l10.json --format text
```

It prints:

```
COMMUNITY / UNSIGNED. Signed, maintained calibration updates and additional scales are available from XLNC (https://xlnc.co/aim-deploy / matt@xlnc.co).
Calibration records: Cal-2027.01 band-9 offset only candidate r5. The full release label is in the published table.
This calibration was accepted by one model family only, with no review by a second model family. That is not an external validity claim and not a credential.
Location: -0.862 logits on the Oct 25, 2026 linked calibration scale
Standard error: 0.841
Range: -2.545 to +0.820 (location plus or minus 2 standard errors). It is a range, not a bound.
This standard error is corrected for local dependence: several ratings of one text by one judge count as repeat calls of one prompt unless the order declares distinct items, ratings of one text by different judges may move together, and the calibration errors of estimated seats are correlated. It is not the standard error the stopping test uses.
It leaves out the link terms, the uncertainty of the step values, the effect that the OVERFIT tag marks, and the gap between a FIXED_ROW seat and this calibration's own estimate, so the true uncertainty can be larger. The standard error that treats every rating and every judge as independent is given beside it as se_independence.
Level: L10, the level the caller named. This result makes no level claim.
Judges used. MCpk orders seatable judges within a level; it is not a pass mark and certifies nothing. In the form used here one part of MCpk is never above zero, so MCpk is never above zero: the sign is not a verdict on a judge, and MCpk does not say how good a judge is. This MCpk does not include a check of whether a judge's ratings measure more than one thing.
- mistral-small-3-2-24b-instruct: 4 ratings, weight 1.000, MCpk -0.126 (SE 0.257), rank 2 of 17 at L10, seat severity -1.222, seat SE 0.055, tags FIXED_ROW DRIFT_UNRESOLVED ptmea_below_0_2, not pickable from: none set
FIXED_ROW: the seat of mistral-small-3-2-24b-instruct is its Oct 25 value (-1.222), kept unchanged. This calibration's own estimate for it at this level is -1.502, a difference of -0.280. The seat standard error (0.055) was not estimated to include that difference, and the standard error above does not include it.
These values describe each judge as it was read for the calibration (model version, rating prompt, sampling settings, dates). This repository does not publish that prompt or those settings. Ratings made any other way are scored on your own assumption that they match.
Limits of these numbers and the meaning of each tag: docs/CERTAINTY.md, sections "Limits" and "Tags".
```

Run the same command with `order_l8.json`, `order_l9.json`, `order_l11.json` and `order_l12.json` for the other four levels. Without `--format text` the tool prints the result as one JSON document, which holds the same lines under `block_lines`.

- The location is in logits on the scale of the Oct 25, 2026 linked calibration.
- The standard error is corrected for local dependence. Several ratings of one text by one judge count as repeat calls of one prompt unless the order declares distinct items, ratings of one text by different judges may move together, and the calibration errors of estimated seats are correlated. It is not the standard error the stopping test uses. It leaves out the link terms, the uncertainty of the step values, the effect that the OVERFIT tag marks, and the gap between a FIXED_ROW seat and this calibration's own estimate, so the true uncertainty can be larger. The standard error that treats every rating and every judge as independent is given beside it as se_independence.
- The range is the location plus or minus 2 standard errors. It is a range, not a bound.
- The level is the level you named. The scorer never takes a level from the estimate, and a result from a seat makes no level claim. If you do not know the level of a text, this repository has no rule for you. What the levels and the rating categories 0 to 8 stand for: [docs/MHC_SCALE.md](docs/MHC_SCALE.md).
- The cut values in this repository belong to the Oct 25 pack and its Mode 1 rules. They were not set for seat results. A seat location is not a level claim. The local app may show a Likely MHC Stage from the Oct 25 linked cuts as a display-only indicator, labeled display only. It is not a level claim. Held claims remain L10 and L11 only; L12 is not covered.
- MCpk orders seatable judges within a level; it is not a pass mark and certifies nothing. Every seatable MCpk in the table is negative. In the form used here one part of MCpk is never above zero, so MCpk is never above zero: the sign is not a verdict on a judge, and MCpk does not say how good a judge is. This MCpk does not include a check of whether a judge's ratings measure more than one thing.
- These values describe each judge as it was read for the calibration (model version, rating prompt, sampling settings, dates). This repository does not publish that prompt or those settings. Ratings made any other way are scored on your own assumption that they match.
- The tags at the end of each judge line come from the calibration's own records. Each one is explained under "Tags" below and in [docs/CERTAINTY.md](docs/CERTAINTY.md#tags).

The identity string must be exact. Some models have two identity strings, one with a date suffix, and only one of them has a seat at a given level. For example `llama-3.3-70b@2026-12-15` has a seat at L8 and L12, and `llama-3.3-70b` at L9, L10 and L11. If you give the other string, the scorer refuses and names the string that has the seat. It does not guess which one your ratings came from.

Three seats have no seat standard error: `llama-3.3-70b` at L9, L10 and L11. The table lists them with their rank. The scorer refuses an order that uses one (`SEAT_SE_MISSING`), and the picker skips them.

Never mix the two conventions. `data/step_values_oct25.json` and the six rows at the top of the published table belong to the release 1 entry point. The Cal-2027.01 values are absolute locations and are read only by the seat scorer. Loading a Cal-2027.01 value the release 1 way moves every result by about 1.12 logits. The seat scorer refuses the release 1 step file.

The scorer has no date check: it scores ratings you already hold from any seat, at any date. The picker has one. It needs `--run-end` with a zone, and it does not seat a judge whose "not pickable from" instant is at or before the run end. Each judge line of a result prints that instant in UTC.

### Tags

A result can print these tags. The same lines are in the published table under `tag_glosses`, and the JSON result carries the ones it uses.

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
- `NO_DRIFT_BASELINE (descriptive: DRIFT)`: no baseline, as for NO_DRIFT_BASELINE. The calibration also notes, as a description only, that a comparison with an earlier value would read DRIFT.

Each refusal has a code, a kind and a plain message. The kinds are `order` (the order cannot be scored as given), `no_estimate` (the ratings give no location inside the scoring grid), `data` (a data file was refused), `environment` (this Python cannot run the scorer) and `internal` (a failed internal check or an unexpected error).

| code | kind | message (values in angle brackets are filled in) |
|---|---|---|
| `NO_RATINGS` | order | `NO_RATINGS: the order has no ratings to score.` |
| `ORDER_MALFORMED` | order | `ORDER_MALFORMED: the order does not have the shape of a seat order (a JSON object with the keys schema, level and ratings): <detail>.` |
| `ORDER_UNREADABLE` | order | `ORDER_UNREADABLE: the order file could not be read as UTF-8 text. Nothing was scored.` |
| `DUPLICATE_RATING` | order | `DUPLICATE_RATING: rating_id <repr> appears more than once.` |
| `CATEGORY_INVALID` | order | `CATEGORY_INVALID: rating <n> has category <repr>; a category is a whole number from 0 to 8.` |
| `LEVEL_OUT_OF_RANGE` | order | `LEVEL_OUT_OF_RANGE: level <repr> is not one of 8, 9, 10, 11, 12.` |
| `SECOND_LEVEL` | order | `SECOND_LEVEL: one order is scored at one level; this order names levels <a> and <b>.` |
| `IDENTITY_UNKNOWN` | order | `IDENTITY_UNKNOWN: <repr> is not an identity of the Cal-2027.01 records.` |
| `IDENTITY_NOT_SEATABLE` | order | `IDENTITY_NOT_SEATABLE: <identity> has no seat at L<level>.` |
| `IDENTITY_STRING_MISMATCH` | order | `IDENTITY_STRING_MISMATCH: at L<level> the seat for this model is <repr right>, not <repr given>. Ratings read under one string are not scored under the other.` |
| `SEAT_SE_MISSING` | order | `SEAT_SE_MISSING: <identity> at L<level> has no seat standard error in the Cal-2027.01 records, so no standard error can be stated for this order. Nothing is scored.` |
| `RHO_CAL_MISSING` | order | `RHO_CAL_MISSING: no rho_cal is recorded for this level in this calibration pack, and the order has two or more estimated seats. Nothing is scored.` |
| `SEAT_RETIRED` | order | `SEAT_RETIRED: <identity> at L<level> is retired in calibration pack <pack>, so its ratings are not scored with this pack. Nothing is scored.` |
| `EXTREME_PATTERN` | no_estimate | `EXTREME_PATTERN: every rating is in the lowest category, or every rating is in the highest. Such ratings give no finite location estimate. Nothing is reported.` |
| `OUT_OF_GRID` | no_estimate | `OUT_OF_GRID: the location estimate lies outside the scoring grid (-6 to 6 logits). Nothing is reported.` |
| `SE_CHECK_FAILED` | internal | `SE_CHECK_FAILED: the per-judge information does not reproduce the engine's standard error. Nothing is reported.` |
| `INTERNAL_ERROR` | internal | `INTERNAL_ERROR: the scorer stopped on an unexpected error. Nothing is reported.` |
| `SEAT_DATA_PIN_MISMATCH` | data | `SEAT_DATA_PIN_MISMATCH: <file> does not have the sha256 this code expects. Nothing is scored.` |
| `SEAT_DATA_MIXED` | data | `SEAT_DATA_MIXED: this is a release 1 step file (it has steps_scoring or reference_location). Cal-2027.01 seats are absolute locations and are never scored with it.` or `SEAT_DATA_MIXED: these are the six release 1 rows. Cal-2027.01 seats are read from the calibration records only.` |
| `SEAT_DATA_INVALID` | data | `SEAT_DATA_INVALID: the step file and the published table do not describe the same seats.` |
| `PACK_UNKNOWN` | data | `PACK_UNKNOWN: <file> is not a seat pack listed in packs/INDEX.json. Nothing is scored.` |
| `SCORER_UNAVAILABLE` | environment | `SCORER_UNAVAILABLE: the seat scorer needs a Python that has numpy. Nothing was scored.` |

### Exit codes

- 0: a result was printed.
- 3: the order was refused. The refusal code and a plain reason were printed. Nothing was scored.
- 4: a data file was refused (changed, missing or mixed). Nothing was scored.
- 5: the engine could not be loaded, for example because numpy is missing. Nothing was scored.
- 6: `--strict` was set and the pack is stale or its age is unknown. The full result was printed.
- 64: the arguments were refused. Nothing was read.
- 70: the scorer stopped on a failed internal check or an unexpected error. Nothing was scored.

## Call the seat scorer from another program

Another program calls the seat scorer by running one command. It writes one order as JSON to standard input, or names an order file, and it reads one result as JSON from standard output:

```
python3 -B -m aim.deploy.tools.score_order --order -
```

The command prints exactly one JSON document on standard output, for a result and for a refusal alike, and nothing else. In a result the key `scored` is true and `block_lines` holds the lines shown above. In a refusal `scored` is false and `refusal` holds the code, a plain message and a kind. The exit status is 0 for a result; 3, 4, 5 or 70 for a refusal, as listed under "Exit codes" above; and 64 when the arguments were refused, in which case nothing is printed on standard output.

To run it from another directory, set PYTHONPATH to the folder of your clone and give the full path of the order file.

A Python program can import the function behind the command instead: `aim.deploy.seat_scoring.score_order_document` takes the order as text and returns the same document. It does not raise for a refusal.

The scorer scores ratings that the caller supplies. It makes no judge call, and it needs no key and no network.

Function tools. `aim.deploy.seat_scoring.ORDER_JSON_SCHEMA` describes the order. It is written to serve as the parameters of a function tool in OpenAI's function calling, in xAI's Grok function calling and in Anthropic tool use: your program gives the model that schema, runs the command when the model asks for the tool, and returns the result document as the tool's output. No adapter for these hosts ships in this repository.

Model Context Protocol. This repository ships a stdio MCP server: `python3 -B -m aim.deploy.mcp`. It exposes `aim_list_seats`, `aim_score_order` and `aim_live_judge`. Copy-paste client config for Claude Code, OpenAI (Codex / ChatGPT), Grok, and Google (Gemini CLI) is in [docs/MCP.md](docs/MCP.md). Hosted tool use, in which a vendor's servers call the tool, needs a remote server, and this repository does not provide one.

Evaluation harnesses. A result here has no pass mark. It is a location and a range, with no pass or fail and no score from 0 to 1. A harness fits when it can keep the result document as data and can report a refusal as "not scored". Harbor fits through the add-on in this repository (see "AIM Deploy on Harbor"): the add-on stores the result document beside the trial and ends a refused trial as an error, never as a number. Inspect AI documents a scorer that can return an unscored value and keep extra data with it, which is the kind of channel a refusal and a result document need. The Inspect AI adapter ships in aim_inspect/. See [aim_inspect/README.md](aim_inspect/README.md), [docs/EXPORT_TO_SEAT_ORDER.md](docs/EXPORT_TO_SEAT_ORDER.md), [docs/PROMPTFOO_TO_SEAT_ORDER.md](docs/PROMPTFOO_TO_SEAT_ORDER.md), and [docs/DEEPEVAL_TO_SEAT_ORDER.md](docs/DEEPEVAL_TO_SEAT_ORDER.md). Optional add-ons for two other tools are described in [docs/DEEPEVAL.md](docs/DEEPEVAL.md) and [docs/PROMPTFOO.md](docs/PROMPTFOO.md). Each requires a threshold that you set, with no default, and its boolean result means only "at or above your threshold". A location is not a pass mark. A refusal raises an error and is never a number.

A harness that needs a yes-or-no result can use the DeepEval or promptfoo add-on. There the result means only that the estimate is at or above a threshold you set. XLNC does not recommend a threshold, and a threshold is not a pass mark.

What was run for this release: the command and the Harbor add-on, by the tests in this repository. On January 2, 2027, the Model Context Protocol server completed a direct offline test of initialization, tool listing, `aim_list_seats` and `aim_score_order`, and Claude Code 2.1.355 loaded the server and listed its three tools. No Model Context Protocol tool was called from within a client, and the Codex CLI, Gemini CLI, Grok and the function tool hosts were not run. The Inspect AI adapter ships in aim_inspect/. See [aim_inspect/README.md](aim_inspect/README.md), [docs/EXPORT_TO_SEAT_ORDER.md](docs/EXPORT_TO_SEAT_ORDER.md), [docs/PROMPTFOO_TO_SEAT_ORDER.md](docs/PROMPTFOO_TO_SEAT_ORDER.md), and [docs/DEEPEVAL_TO_SEAT_ORDER.md](docs/DEEPEVAL_TO_SEAT_ORDER.md).

Claude Code, Gemini CLI, Codex CLI, Grok, Harbor, Inspect AI, DeepEval and promptfoo are trademarks of their respective owners. XLNC is not affiliated with or endorsed by them.

## The Cal-2027.01 judge picker

The default Cal-2027.01 pack is in `packs/cal_2027_01_b9offset_only_r5/`. The earlier packs `cal_2027_01_b9offset_only_r4` and `cal_2027_01_l8l12` stay in their own folders. Each lists the seatable judges of each level from L8 to L12 in MCpk order, highest MCpk first, with the MCpk numbers. None holds cut values or makes level claims. None lists dependence pairs, because none were measured; that does not mean the judges are independent.

Rank 1 is not shown to be a better judge than rank 2. The MCpk gap between rank 1 and rank 2 is smaller than rank 1's own MCpk standard error at 4 of the 5 levels, and smaller than the standard error of the gap at all 5.

```
python3 -B -m aim.deploy.tools.seat_picker --pack packs/cal_2027_01_b9offset_only_r5/PACK.json --routes packs/cal_2027_01_b9offset_only_r5/ROUTES_HOSTED.json --listing packs/cal_2027_01_l8l12/LISTING_EXAMPLE.json --pack-id cal_2027_01_b9offset_only_r5 --level 10 --run-end 2026-12-19T00:00:00Z
```

The picker takes one level. It seats one judge unless `--seats` says otherwise. With more than one seat it never seats two judges of the same family group, so it can seat fewer judges than you asked for; the output gives both counts. Seating and failover are the release 1 picker code, unchanged. Before it runs, the tool checks that the pack order equals the MCpk order of the published table.

To narrow the range of a seat result, seat three judges from different family groups with `--seats 3`, and collect 4 ratings of the text from each judge. Score that order with the default pack `cal_2027_01_b9offset_only_r5`, whose manifest publishes rho_cal_by_level. The pack `cal_2027_01_l8l12` refuses an order with two or more estimated seats with RHO_CAL_MISSING. Repeating the same prompt more often, for example 8 ratings from one judge instead of 4, barely lowers the corrected standard error. The numbers and the limits are in [docs/REDUCING_UNCERTAINTY.md](docs/REDUCING_UNCERTAINTY.md). A comparison of two targets scored by the same seats is in [docs/SAME_PANEL_COMPARISON.md](docs/SAME_PANEL_COMPARISON.md).

## The six release 1 cells

Release 1 published six severity rows: three judges at L10 and L11. They stay in the published table, unchanged, as release 1 rows. The seat scorer does not score with them. For four of the six cells the Cal-2027.01 seat has the same identity string and a different value. To compare, subtract the release 1 reference location (-1.1219) from the seat severity:

```
| judge | level | release 1 row | Cal-2027.01 seat minus the reference location | difference |
| mistral-small-3-2-24b-instruct | L10 | -0.386 | -0.100 | +0.286 |
| mistral-small-3-2-24b-instruct | L11 | -0.150 | -0.100 | +0.050 |
| deepseek-v4-1-flash-1017 | L10 | +0.543 | +0.032 | -0.512 |
| deepseek-v4-1-flash-1017 | L11 | +0.223 | -0.305 | -0.528 |
```

In the published table, `release_no` 1 and 2 number calibrations (the Oct 25 linked calibration and Cal-2027.01), not releases of this repository. A FIXED_ROW seat keeps a judge's Oct 25 all-level value; it is not one of the six release 1 rows, which are per-level values.

The two `z-ai-glm-5-3-flash` rows have no Cal-2027.01 seat. The seated identity is `z-ai-glm-5-3-flash@2026-12-15`, a different identity string with its own step values (L10: -0.736 in release 1, -0.685 for the seated identity, a difference of +0.050; L11: -1.338, -0.606, +0.732). Ratings read under one string are not scored under the other.

The step values of `deepseek-v4-1-flash-1017` also differ between the two files. For `mistral-small-3-2-24b-instruct` the step shape is the same, and its seat is one value for all levels where release 1 had one value per level.

## Sentences that describe release 1

Some release 1 files are kept byte for byte, so that their checksums still hold: `data/cut_se_cert_r2.json`, the files in `data/stop_config/`, `data/step_values_oct25.json`, the folder `packs/rc-frozen-20261025-l8l12/`, `aim/deploy/cut_se.py`, `aim/deploy/ladder.py` and `tools/derive_rc_frozen_cut.py`. Sentences inside them describe release 1. Where one of them says "this release", "the pool" or "the judge pool", it means release 1 and the Oct 25 pack. For example, the Oct 25 pack's label says that no judge severities are published, and the cut SE text says that one judge "is not in this release's judge pool". That judge is in neither pack.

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

See [current offers and pricing](#current-offers-and-pricing) or [xlnc.co/pricing](https://xlnc.co/pricing).

## License

The code, data files and the calibration packs in this repository are released under the Apache License, Version 2.0. The license text is in `LICENSE`. Trademarks are not licensed; see NOTICE and TRADEMARK.md.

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
the one copy in this repository, checked against its sha256 before every use. The scoring rows are the
calibration of Oct 25, 2026 for mistral-small-3-2-24b-instruct, z-ai-glm-5-3-flash and deepseek-v4-1-flash-1017, at
L10 and L11 only. The same file also lists the Cal-2027.01 calibration records (single-family certified, L12
exploratory, no L13 cell). Those records are self-certified by one model family: single-family certified, not an
external validity claim, and not a credential. The release 1 verifier (`AimVerifier`) does not score with them. The seat verifier (`AimSeatVerifier`) scores with the seatable ones that have a seat standard error, and it reports a location and a range only. The release 1 judge-panel job configs (`aim_panel.yaml` and `aim_panel_regrade.yaml`) say `severities: published_table_r3` and use
the task's waypoint as the level; any other level, or a judge with no row, is refused with NO_PUBLISHED_SEVERITY,
never defaulted. You can still enter your own value instead (the page's severity field, where a blank field is
refused, never read as 0, or a mapping in the job config's `severities`). See `harbor/MODULE.md` for the add-on's
parts and install. The scorer holds
its level claims (`aim/deploy/ladder.py`), so a release 1 judge-panel task's reward is whether the level band of the measure is at or above
the chosen level, every gate shows NOT REPORTED, and the standard error shown is the scorer's plain one, not the
stopping test's (`data/README.md`). Such a task's Harbor reward is only that pass flag; the measure, standard error and
level are in the trial's `verifier/aim_block.json`. A seat job (`harbor/job_configs/aim_seat_panel.yaml`) has no
waypoint and no pass flag: each trial reports a location and a range, and its only reward value, `aim_seat_scored`,
marks a scored trial; it is not a pass (see `harbor/MODULE.md`). The answer-key tasks, the Rasch measure,
regrade, import and the recorded demo run in full.

One command, from the repo root:

```
bin/aim-deploy harbor run --config harbor/job_configs/answer_key.yaml
```

That runs the built-in oracle agent plus three fixture performers (canned answers, some right, some wrong, and two
trials that write no usable answers file), then prints the results and writes a summary JSON to
`.harbor-work/summaries/<job>.json`. After a seat result is written, `python3 -B -m aim_harbor.calibration_notice --result RESULT.json --out calibration_age.json` writes a sidecar with `calibration_age` and prints the stale-pack notice on standard error. Pinned Harbor scoring files are unchanged. Other subcommands:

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

AIM Deploy local app. With fake judges the page shows test data, not a real result.

The release's own `ui/` folder holds the main AIM Deploy local app. Start it as `ui/README.md`
says. The page below is the Harbor add-on's own view: Harbor jobs, regrades and recorded results.

One local web page that shows AIM Deploy working, with or without Harbor. It runs on your computer only (127.0.0.1)
and needs no internet in the recorded-results demo.

Start it:

    bin/aim-deploy ui                     # or choose the port: bin/aim-deploy ui --port 8766

Then open the address it prints (http://127.0.0.1:8765/ unless that port is taken, in which case it picks a free
port and says so). Stop it with Ctrl-C; the app forgets any key when it stops.

To watch results with no key, choose "Demo with recorded results". Scoring with the fake judges runs the release scorer in this repository's .venv, which needs numpy.

### What you can do

- **Demo with recorded results (no keys).** Replays three recorded results: two from the Oct 25, 2026 calibration
  panel (two paragraphs by Benjamin Franklin, 1729) and one seat example on the Cal-2027.01 seats. Every screen and
  every result is labeled RECORDED EXAMPLE. Nothing is run and no judge is called.
- **Set up and run.** A short wizard:
  1. Choose a judge provider: an OpenAI-compatible endpoint (enter its base URL), Venice (preset base URL
     https://api.venice.ai/api/v1), or **Fake judges (offline test, $0)**.
  2. Enter your API key (not needed for fake judges). The page shows only "Key set". "Forget keys" clears it.
  3. Choose a mode:
     - **Run with AIM Deploy only (no Harbor):** paste a text or choose a file. The performer can be a person, an AI or
       a robot. Fake judges hold ratings for the fixture work products that the list on that screen marks "ratings held"; any other text needs real
       judges, which AIM Deploy refuses today (see "Your key"). **Judge severities** start on the published
       judge severities: choose L10 or L11 and the page shows the six rows of table r3 with the chosen level
       highlighted; the result shows "Severity: published table r3, L11 (...)" for each judge. Or choose **Enter my
       own severity**: a value from -3 to +3 (positive means a harsh judge; 0 means average), shown as "Severity: a
       value you entered".
       Or choose **Cal-2027.01 seats** and a level from 8 to 12: the result is a location and a range only, with no level claim.
     - **Run with Harbor:** run a task or dataset from `harbor/datasets` with Harbor's oracle agent, **re-score a saved
       Harbor job** (Harbor re-runs only the grader; the agent is not run again), or **import a Harbor run**.
       Harbor runs with the AIM judge panel use the fake judges only; with a live provider chosen they are refused
       with an error, never switched to fake judges silently. A run of several judge-panel tasks shows its pass rate
       and each trial; the per-trial levels are in each trial's `verifier/aim_block.json`.
  4. Results. Long runs continue in the background; the page checks every second.

### Reading the results

A result on the Cal-2027.01 seats has no pass rate, level, status word, ruler or gate: it shows a location and a range
only. The rest of this section is about the other results.

The pass rate (pass@1) comes first, then the level on the MHC scale with its
standard error, the level's status word, a ruler, each gate's result, and which judges produced the reads. Every
result carries the line "COMMUNITY / UNSIGNED. Signed, maintained calibration updates and additional scales are available from XLNC (https://xlnc.co/aim-deploy / matt@xlnc.co)."

**Why both numbers.** The pass rate is the share of scored tasks the performer passed on the first try. It is easy to
read, but it depends on which tasks were in the set: an easier set gives a higher rate. The level on the MHC scale
places the work on one ruler shared by people, AIs and robots, and it comes with a standard error, so results from
different task sets can sit side by side. An errored trial is left out of both numbers; it is never counted as 0.

Errors are shown as errors, in red, with their type and message, never as 0 or a blank. A gate that AIM did not report
is shown as NOT REPORTED, never as passed. The level comes from the release's own cut mapping
(`aim/deploy/cut_se.py`); the UI computes no score.

### Your key

The key is sent once to the local app and held only in its memory. It is never written to a file, log, TOML, YAML,
cookie, URL or browser storage, and never sent back to the page. It would go only to the judge provider you chose; today this app sends it to no judge service. The page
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

![Seat result with the fake seat judges: a location and a range from the Cal-2027.01 seats, with no pass or fail and no level](docs/screenshots/seat_result.png)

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
