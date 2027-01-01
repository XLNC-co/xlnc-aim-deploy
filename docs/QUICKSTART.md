# Quickstart

This path takes about five minutes. It scores ratings you already hold. It needs no API key.

Python 3.12 or newer is required. The start script runs on macOS and Linux.

After `./start.sh`, run every `python3` command on this page with `.venv/bin/python3`, or activate `.venv` first with `source .venv/bin/activate`. numpy is installed there.

## Install from PyPI

```
pip install xlnc-aim-deploy
aim-deploy demo
aim-deploy ui --mock
```

If your system Python does not allow direct installs, create a virtual environment with `python3 -m venv .venv`, activate it, and run the same commands. These commands work from any folder.

- `aim-deploy demo` scores the bundled example ratings offline.
- `aim-deploy example > order.json` writes a copy of that example. Edit the copy, then run `aim-deploy score --order order.json --format text`.
- `aim-deploy ui --mock` starts the main local app in demo mode. `aim-deploy ui` starts it in its usual live mode. Open the whole address that the app prints.
- Update with `pip install --upgrade xlnc-aim-deploy`.

The installed package does not include the test suite. Clone the repository to run the tests. The rest of this page describes the clone.

## 1. Clone and start

```
git clone https://github.com/XLNC-co/xlnc-aim-deploy.git
cd xlnc-aim-deploy
./start.sh
```

`./start.sh` creates `.venv` if needed, installs `numpy>=2.5` from `requirements.txt`, sets `AIM_UI_SCORER_PYTHON`, and prints a local URL. Open that URL yourself. The command does not open a browser.

To check the operating system and Python first, without starting the app:

```
./start.sh --check
```

For an offline demo of the local UI, run `./start.sh --mock`. The app then stays in demo mode until you stop it. `ui/start.sh` runs the same bootstrap.

Demo mode makes up its ratings. Every mock export and every mock result view opens with `MADE-UP RATINGS. Demo only. Not a measurement.` Exports and run records also say where the ratings came from: `ratings_source` is `mock`, `live` or `supplied`.

For a reproducible install use the hash-pinned lock: `.venv/bin/python3 -m pip install --require-hashes -r requirements.lock`

## 2. Score the example order from the CLI

From the clone, with `.venv` Python:

```
.venv/bin/python3 -B -m aim.deploy.tools.score_order --order data/seat_orders/order_l10.json --format text
```

The command prints a location, a standard error, and a range for the example ratings. A seat result is a location and a range. It is not a level claim. The bundled packs are COMMUNITY / UNSIGNED. They are not a credential.

To keep a record that can be checked later, add `--record PATH`. See [VERIFY_A_RESULT.md](VERIFY_A_RESULT.md).

## Read your result

Read the location and the standard error on the named scale. The range is not a hard bound. A refusal is not a 0. Measurement and a later decision are separate. See [CONCEPTS.md](CONCEPTS.md).

## Choose the level

You name the level. An order names one level from 8 to 12, and its ratings are scored with the seats of that level. [CERTAINTY.md](CERTAINTY.md) states the limit: "A result holds only if the caller names the right level, and there is no rule for a text whose level is not known".

The same ratings can give different locations at different levels. So name the level before you score, from what you already know about the task or the text, and write down why you chose it. Do not score at several levels and keep the result you prefer. If you do not know the level, a seat result cannot tell you which one is right.

A result makes no level claim. It is a location and a range, never a pass or a fail.

## 3. Score the same ratings in the local UI

1. Open the URL that `./start.sh` printed.
2. Click **Advanced: Score existing ratings**.
3. Load the example order, or paste ratings for one level.
4. Score the ratings.

This panel needs no key. If the page says scoring is off, start the app again with `./start.sh` so `AIM_UI_SCORER_PYTHON` points at a Python that has numpy.

## Measure your own task and compare performers

This path uses the main UI. Live reads need a key. For an offline demo, start with `./start.sh --mock`. That starts demo mode for the whole session: the app opens on the Simulation view, shows `Demo mode: nothing leaves this computer.`, and cannot be switched to live. Without `--mock` the app is in live mode, and a run sends the text you enter to the judge provider you choose, using your key.

1. Measure what the task requires on MHC. Paste a representative sample of task statements, or a work sample, and run Measure a sample.
2. Save that location as a target standard if you want a comparison point. Then open Evaluate Performer and measure candidate performers on the same ruler.
3. Check each other quality standard on its own scale. Only MHC ships ready to run here.

On the calibrated judge pool screen, turn a judge off if you do not want that endpoint called. From the live judge CLI, pass `--disable-judges` with the identities to leave out. A disabled judge is never called.

Select the calibration pack before you start a run. It cannot be switched while a run is in progress (`PACK_SWITCH_BLOCKED`). Every export says how the pack was chosen: named for the run, selected, or the default.

The order block of a multi-item export has the schema `aim.deploy.multi_item_order.v1`. Check it with `verify_record`, not `score_order`. See [Multi-item exports](VERIFY_A_RESULT.md#multi-item-exports).

## Next steps

- Concepts: [CONCEPTS.md](CONCEPTS.md)
- Setup or runtime errors: [TROUBLESHOOTING.md](TROUBLESHOOTING.md)
- Where to ask, report a bug, or request pack updates: [SUPPORT.md](../SUPPORT.md)
- Computers with no network, and the rating conditions the seat values assume: [OFFLINE_USE.md](OFFLINE_USE.md)
- Run records and how to check one: [VERIFY_A_RESULT.md](VERIFY_A_RESULT.md)
- Limits of a seat result: [CERTAINTY.md](CERTAINTY.md)
- Packs: [PACKS.md](PACKS.md) and [LOCAL_PACKS.md](LOCAL_PACKS.md)
- MCP: [MCP.md](MCP.md)
- Harbor: [../harbor/MODULE.md](../harbor/MODULE.md)
- Inspect AI: [../aim_inspect/README.md](../aim_inspect/README.md)
- Same-panel comparison: [SAME_PANEL_COMPARISON.md](SAME_PANEL_COMPARISON.md)
