<!-- SPDX-License-Identifier: Apache-2.0 -->
<!-- Copyright 2026 XLNC LLC -->
# XLNC AIM Deploy local app

Python 3.12 or newer is required. From the top of the clone, run `./start.sh`. That command creates `.venv`, installs numpy, sets `AIM_UI_SCORER_PYTHON`, and prints a local URL to open. It does not open a browser. For an offline demo, run `./start.sh --mock`. From this folder, `./start.sh` is the fallback and runs the same bootstrap. Click the footer control **Advanced: Score existing ratings** to open the keyless scorer.

This folder holds the local app for XLNC AIM Deploy. It runs on your own computer and answers only at 127.0.0.1. Its wizard can run mock demo reads with a placeholder score, or opt-in live BYOK reads that score with the Cal-2027.01 seats. A placeholder score is not a result and not a measurement. A separate panel, the seat scorer, gives a location and a range from ratings you paste, with the Cal-2027.01 seats; read the limits in docs/CERTAINTY.md first.

## What is in this folder

- `aimui/`: the local server, the mock provider, the placeholder scoring, the pipe to the seat scorer (`seats.py`), the pipe to the reach command of the Judge access screen (`access.py`), the labels and the brand strings.
- `static/`: the page (`index.html`), its stylesheets and its scripts (`app.js`, `seats.js`, `access.js`).
- `tests/`: offline tests. They need no network and no key.
- `start.sh`: starts the app on macOS or Linux with Python 3.12 or newer.
- `severity_table/`: the six release 1 rows (the Oct 25, 2026 judge severities at L10 and L11) and their note, plus the Cal-2027.01 calibration records (single-family certified, L12 exploratory, no L13 cell). Those records are self-certified by one model family; they are not evidence of external validity and not a credential. The wizard does not score with the Cal-2027.01 records. The seat scorer panel does, for the seatable records that have a seat standard error.

## Run it

    ./start.sh

Then open the full address it prints, with the part after the # sign. That part is a random token for this session: the app refuses every request that does not have it, so a program or account that was not given the address cannot use the app. It changes each time the app starts. The command does not open a browser. `./start.sh --check` only checks the operating system and the Python version.

You can also start it from the top of the clone with `ui/start.sh`. It needs Python 3.12 or newer as `python3`; `ui/start.sh --check` tells you whether yours qualifies. If your `python3` is older than 3.12 and you have a newer one, start the app with it by name from the `ui` folder, for example `python3.12 -B -m aimui`.

## Seat scorer panel

The seat scorer panel lists the Cal-2027.01 judges of each level with MCpk, rank and tags, and gives a location and a range for ratings you paste for one level. It runs the repository's seat scorer in a child process. The limits of those numbers and the meaning of each tag are in docs/CERTAINTY.md, sections "Limits" and "Tags".

The seat scorer panel needs no key.

The seat scorer panel also needs numpy in some Python. If none is found the panel says so when the page loads, and scoring is off. The judge list and the mock wizard still work. To turn scoring on, start the app with AIM_UI_SCORER_PYTHON set to the path of a Python that has numpy.

An example of starting the app with a Python that has numpy, from the `ui` folder: `AIM_UI_SCORER_PYTHON=/path/to/python3 ./start.sh`. The path is made up; put the path of your own Python in its place.

## Tests

Run from this folder (`ui/`) with Python 3.12 or newer as `python3`. The command clears the environment, so no key set in your shell reaches the tests, and it works on macOS and Linux:

    env -i PATH=/usr/bin:/bin PYTHONDONTWRITEBYTECODE=1 AIM_UI_SCORER_PYTHON=/path/to/python3 "$(command -v python3)" -B tests/run_all.py

On Linux you can also run it with no network by putting `unshare -rn` in front of the interpreter:

    env -i PATH=/usr/bin:/bin PYTHONDONTWRITEBYTECODE=1 AIM_UI_SCORER_PYTHON=/path/to/python3 unshare -rn "$(command -v python3)" -B tests/run_all.py

In both commands, put the path of a Python that has numpy in the place of the made-up `/path/to/python3`: the tests that run the seat scorer or the reach command need it, and without it they fail and do not skip.

The tests remove the scratch files they create (`scratch/testtmp/`), so the folder is left as it was.

## Help and diagnostics

The local UI has a **? Help** button in the header. It opens an offline drawer with the three-step workflow, reading a result, judges, packs, privacy, further reading, and Diagnostics. Inline **?** tips sit beside the main measurement controls. Links in Further reading open online pages only when you click them.

**Copy diagnostics** in that drawer asks the local app for the same sanitized block as `python3 -m aim.deploy.tools.doctor`. Keys are reported as set or not set. Key values are never included. The check stays on this computer.

## Keys

The key comes from an environment variable or is pasted for the session. It is held in memory only, never saved to disk and never shown again.

The mock demo wizard asks for a key only to show where one would go. It checks that one was supplied, and the key does not leave this computer. Live mode sends the key only to the allowed judge host, and only when you run a live read. Leave the prompt blank to use the built-in Model of Hierarchical Complexity (MHC) scale prompt.

The Judge access screen keeps no key value and has no field for one. It is told only whether a variable is set, and it shows which judges your keys would reach, from the lists you give. This screen makes no live judge call.

The form of a saved listing file is in the help of the reach command: `python3 -B -m aim.deploy.tools.judge_access --help`, run from the top of the clone. A relative path that you type on the screen is taken from the top of the clone.

## Run journal

A live run writes one append-only journal file, so that a stop or a crash does not lose the ratings you paid for. The folder is `~/.aim-deploy/runs`. To use another folder, set `AIM_RUNS_DIR` before you start the app. A mock run writes no journal.

- The journal holds the judges, the categories, the error codes, the times, the settings of the run and the sha256 of your text and of the prompt. It holds the text only if you ask for that, and never the key.
- If you tick **Also keep my text**, the text goes to a second file beside the journal, with the same name and the ending `.text.json`.
- A canceled or failed run with at least one usable read shows a report labeled **Partial result**, with its own standard error and the stop reason.
- If the app or the computer stops during a run, start the app again. The page lists the runs that did not finish, each with **Show partial result**. That result comes from the ratings in the journal, and no judge is called.
- If you reload the page during a run, the page follows that run again.

The app deletes no journal. To remove one, delete its file.

## Judges

Mock demo mode offers only the three judges of the Oct 25 pack: mistral-small-3-2-24b-instruct, z-ai-glm-5-3-flash and deepseek-v4-1-flash-1017. Live mode lists the judges of L8 to L12 from the active pack. The seat scorer panel lists the Cal-2027.01 judges of each level from the published table.

On the calibrated judge pool screen, each staying judge has an Enabled/Disabled switch. A disabled judge stays off for this session, is left out of adaptive selection and failover, and is never called. Re-enable all judges restores the full pool. The page keeps this choice in memory only. A run is refused when every staying judge is disabled. With one active judge left, the screen warns that failover has no replacement and that a one-judge result is not a precision claim.

Each report has an `evidence` block. It counts the reads attempted, usable and used in the score, gives a reason for each read that was left out, and names the judges that were turned off, each failover, and the seat used for each judge. When a judge has no seat at the scoring level, a multi-item score uses its seat from the nearest level, and the report says so, for example `seat from L11 used at L10`. The page and the text, Markdown and HTML exports show the same sentences.

Each export says which calibration pack was used and how it was chosen (`named by caller`, `selected pack` or `shipped default`), and how the text was read: with one overall prompt, or item by item. A live report that was read item by item holds its ratings as an `aim.deploy.multi_item_order.v1` order, which `score_order` does not accept, with the units, the calibration version and the sha256 of each data file. While a run is in progress the app refuses to switch or remove a pack (`PACK_SWITCH_BLOCKED`, HTTP 409). Another program on this computer, such as the command line, can still change the selection; a run keeps the pack it started with.

## Severity sign

Positive means a harsh judge. The scorer takes the negative of this value; this preview's placeholder score does not use severities.

## Limits of this preview

- Mock demo mode uses a mock provider. Nothing is sent anywhere. Live BYOK calls are opt-in.
- The mock wizard's score is a placeholder and is labeled as one. Live reads score with the calibrated seats.
- Level claims are held. In the Oct 25 pack L12 is not covered. A seat result makes no level claim.
