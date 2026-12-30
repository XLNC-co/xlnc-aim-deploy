# Quickstart

This path takes about five minutes. It scores ratings you already hold. It needs no API key.

Python 3.12 or newer is required. The start script runs on macOS and Linux.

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

For an offline demo of the local UI, run `./start.sh --mock`. `ui/start.sh` runs the same bootstrap.

## 2. Score the example order from the CLI

From the clone, with `.venv` Python:

```
.venv/bin/python3 -B -m aim.deploy.tools.score_order --order data/seat_orders/order_l10.json --format text
```

The command prints a location, a standard error, and a range for the example ratings. A seat result is a location and a range. It is not a level claim. The bundled packs are COMMUNITY / UNSIGNED. They are not a credential.

## 3. Score the same ratings in the local UI

1. Open the URL that `./start.sh` printed.
2. Click **Advanced: Score existing ratings**.
3. Load the example order, or paste ratings for one level.
4. Score the ratings.

This panel needs no key. If the page says scoring is off, start the app again with `./start.sh` so `AIM_UI_SCORER_PYTHON` points at a Python that has numpy.

## Next steps

- Setup or runtime errors: [TROUBLESHOOTING.md](TROUBLESHOOTING.md)
- Where to ask, report a bug, or request pack updates: [SUPPORT.md](../SUPPORT.md)
- Limits of a seat result: [CERTAINTY.md](CERTAINTY.md)
- Packs: [PACKS.md](PACKS.md)
