# Use on a computer with no network

Scoring ratings you already hold needs no key and makes no network call. Getting ratings is the part that needs a network: live judge calls go to a hosted provider. This page shows how to collect ratings on a connected computer, carry the order file across, and score it on a computer with no network. It also lists the conditions a rating must meet.

## 1. Collect ratings on a connected computer

Plan first. A dry run makes no network call. Then collect with your own key in `VENICE_API_KEY`:

```
.venv/bin/python3 -B -m aim.deploy.tools.live_judge --dry-run --level 10 --judges JUDGE --text TEXT.txt --out ORDER.json
.venv/bin/python3 -B -m aim.deploy.tools.live_judge --live --level 10 --judges JUDGE --text TEXT.txt --out ORDER.json
```

A live run sends the text to the provider. If the text may not leave your site, do not use this step.

`ORDER.json` is the seat order: the level, the judge identities and their categories. It does not hold the text. The run record beside it, `ORDER.json.record.json`, holds the model that answered, the settings sent and the hashes. See [VERIFY_A_RESULT.md](VERIFY_A_RESULT.md).

## 2. Carry the files across

Copy `ORDER.json` and `ORDER.json.record.json`. Print the sha256 of each file on both computers and compare:

```
shasum -a 256 ORDER.json ORDER.json.record.json
```

The computer with no network needs a copy of this repository and numpy. On a connected computer with the same operating system, processor type and Python version, download numpy from the top of the clone:

```
python3 -m pip download --only-binary :all: --require-hashes -r requirements.lock -d wheels
```

Copy the clone, without `.venv`, and the `wheels` folder. Then, on the computer with no network:

```
python3 -m venv .venv
.venv/bin/python3 -m pip install --no-index --find-links wheels --require-hashes -r requirements.lock
```

### Install from PyPI files instead

On the connected computer, download the package and numpy together:

```
python3 -m pip download --only-binary :all: xlnc-aim-deploy -d wheels
```

Copy the `wheels` folder to the computer with no network, then run:

```
python3 -m venv .venv
.venv/bin/python3 -m pip install --no-index --find-links wheels xlnc-aim-deploy
.venv/bin/aim-deploy demo
```

## 3. Score with no network

```
.venv/bin/python3 -B -m aim.deploy.tools.score_order --order ORDER.json --format text
```

The result is a location and a range. It makes no level claim. A refusal is not a 0, a pass or a fail.

## Rating conditions the seat values assume

A judge's severity belongs to the judge as it was read. The seat values apply only to ratings made under these conditions, which `live_judge` sets for you:

| Condition | Value |
|---|---|
| Prompt | the built-in MHC rating prompt, used when `--prompt` is not given (`aim/deploy/live/mhc_prompt.py`) |
| Model id | the `model_id` that the pack's `ROUTES_HOSTED.json` gives for the judge identity |
| Host | `api.venice.ai` |
| `temperature` | 1.0 |
| `top_p` | 0.9 |
| `max_tokens` | 4500 |

The provider's own system prompt is turned off. A judge whose route has a `surface` ending in `/decisions` picks from a fixed list of choices instead. That request carries no `temperature`, `top_p` or `max_tokens`.

Ratings from any other model, host, prompt or settings are outside the calibration. A model you host yourself is outside the calibration too, even when it has the same name. The scorer cannot see how a rating was made: it scores any order that names a seat identity and holds categories 0 to 8. Do not write a seat identity beside a rating that came from something else.

One limit: this repository does not publish the calibration items or the exact prompt and settings the calibration judges used. See [MHC_SCALE.md](MHC_SCALE.md) and [CERTAINTY.md](CERTAINTY.md). The table states what the code sends, which you can check. It does not show that the calibration run used the same prompt word for word.

If ratings can never come from the provider, the shipped seats do not cover them. See [LOCAL_PACKS.md](LOCAL_PACKS.md) for how a pack with other judges is installed.
