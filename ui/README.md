<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright 2026 XLNC LLC -->
# XLNC AIM Deploy local app

**Early preview, not a scoring product yet.**

This folder holds an early preview of a local app for XLNC AIM Deploy. It runs on your own computer and answers only at 127.0.0.1. It uses mock judges with made-up replies, and its score is a placeholder: a plain mean of the 0 to 8 categories. A placeholder score is not a result and not a measurement.

## What is in this folder

- `aimui/`: the local server, the mock provider, the placeholder scoring, the labels and the brand strings.
- `static/`: the page (`index.html`), its stylesheets and its script.
- `tests/`: offline tests. They need no network and no key.
- `start.sh`: starts the app on macOS or Linux with Python 3.12 or newer.
- `severity_table/`: the published Oct 25, 2026 scoring rows (the judge severities at L10 and L11) and their note, plus the Cal-2027.01 calibration records (single-family certified, L12 exploratory, no L13 cell). Those records are self-certified by one model family; they are not evidence of external validity and not a credential. This app does not score with the Cal-2027.01 records.

## Run it

    ./start.sh

Then open the address it prints. `./start.sh --check` only checks the operating system and the Python version.

## Tests

Run from this folder (`ui/`) with Python 3.12 or newer as `python3`. The command clears the environment, so no key set in your shell reaches the tests, and it works on macOS and Linux:

    env -i PATH=/usr/bin:/bin PYTHONDONTWRITEBYTECODE=1 "$(command -v python3)" -B tests/run_all.py

On Linux you can also run it with no network by putting `unshare -rn` in front of the interpreter:

    env -i PATH=/usr/bin:/bin PYTHONDONTWRITEBYTECODE=1 unshare -rn "$(command -v python3)" -B tests/run_all.py

The tests remove the scratch files they create (`scratch/testtmp/`), so the folder is left as it was.

## Keys

The key comes from an environment variable or is pasted for the session. It is held in memory only, never saved to disk and never shown again.

## Judges

Only the three open judges are offered: mistral-small-3-2-24b-instruct, z-ai-glm-5-3-flash and deepseek-v4-1-flash-1017.

## Severity sign

Positive means a harsh judge. The scorer takes the negative of this value; this preview's placeholder score does not use severities.

## Limits of this preview

- The provider is a mock. Nothing is sent anywhere, and live provider calls are not built.
- The score is a placeholder and is labeled as one.
- Level claims are held in release 1. L12 is not covered.
