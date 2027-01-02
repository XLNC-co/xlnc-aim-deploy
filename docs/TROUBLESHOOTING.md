# Troubleshooting

Each item names the symptom, a likely cause, and a fix. Commands run from the clone unless a step says otherwise. AIM Deploy adds no telemetry (apart from one optional anonymous count that is off unless you turn it on; see [PRIVACY.md](PRIVACY.md)), so keep the exact error text when you report a bug. See [SUPPORT.md](../SUPPORT.md).

To collect a sanitized local diagnostics block, run `python3 -m aim.deploy.tools.doctor` from the clone, or open **? Help** in the local UI and click **Copy diagnostics**. Both report judge provider keys as set or not set. Neither prints a key value.

After `./start.sh`, run every `python3` command on this page with `.venv/bin/python3`, or activate `.venv` first with `source .venv/bin/activate`. numpy is installed there.

## Python, operating system, and numpy

**Symptom.** `./start.sh` prints `This app runs on macOS and Linux only.` and exits 3.

**Cause.** The start script allows Darwin and Linux only.

**Fix.** Run AIM Deploy on macOS or Linux.

**Symptom.** `./start.sh` prints `Python 3.12 or newer is needed. Install it from python.org or use uv.` and exits 4.

**Cause.** No Python 3.12 or newer was found. The script looks at `AIM_PYTHON`, `.venv`, `python3.14`, `python3.13`, `python3.12`, `python3`, then `uv`.

**Fix.** Install Python 3.12 or newer, or set `AIM_PYTHON` to that interpreter. Then run `./start.sh --check`. A passing check prints `OK: operating system and Python version are fine.` or `OK: operating system is fine and uv is available for Python 3.12 or newer.`

**Symptom.** `./start.sh` or `./start.sh --check` prints `The .venv folder is incomplete. Delete it (rm -rf .venv) and run ./start.sh again.`

**Cause.** An earlier run stopped while it was creating `.venv`, or the Python that `.venv` points to was removed or is older than 3.12. The folder is there, but it holds no Python that this app can use. Your installed Python may be fine.

**Fix.** From the clone, delete the folder and start again. `.venv` holds only installed packages.

```
rm -rf .venv
./start.sh
```

**Symptom.** The seat scorer exits 5 and prints `SCORER_UNAVAILABLE: the seat scorer needs a Python that has numpy. Nothing was scored.`

**Cause.** The Python that ran the scorer has no numpy, or numpy is older than 2.5.

**Fix.** Run `./start.sh` so it creates `.venv` and installs `numpy>=2.5` from `requirements.txt`. Score with `.venv/bin/python3`. Do not use a system Python that lacks numpy.

**Symptom.** The local UI seat panel says `Scoring is off: no Python with numpy was found. The judge list still works, and so does the mock wizard. To turn scoring on, stop the app and start it again with AIM_UI_SCORER_PYTHON set to the path of a Python that has numpy.`

**Cause.** `AIM_UI_SCORER_PYTHON` is unset or names a Python without numpy.

**Fix.** Stop the app. Run `./start.sh` from the clone. That script sets `AIM_UI_SCORER_PYTHON` to `.venv`.

## API key, Venice.ai, and other providers

**Symptom.** Live judge CLI prints `live_judge refused: live calls are off. Pass --live to call judges, or --dry-run to plan with no network.`

**Cause.** The command ran with neither `--live` nor `--dry-run`. It makes no network call in that case.

**Fix.** Plan first:

```
python3 -B -m aim.deploy.tools.live_judge --dry-run --level 10 --judges JUDGE --text TEXT.txt --out ORDER.json
```

Call judges only when you intend to, with `--live`.

**Symptom.** Live judge CLI prints `live_judge refused: no key is set in VENICE_API_KEY`. MCP `aim_live_judge` returns `no key is set in VENICE_API_KEY`.

**Cause.** Live CLI and MCP live calls read `VENICE_API_KEY`. The variable is unset.

**Fix.** Set `VENICE_API_KEY` in the environment before the call. The key is never written to disk by these commands. The MCP live tool also needs `AIM_MCP_LIVE=1` in the environment of the server; without it the tool is refused with `LIVE_DISABLED`. See [MCP.md](MCP.md#limits-on-live-calls). Scoring ratings you already hold needs no key.

**Symptom.** The local UI live key screen says `Paste a Venice API key to continue, or switch to mock demo mode.` A run fails with `Set a key first.` or `No key was supplied.`

**Cause.** Live mode is the default for `./start.sh`. No session key and no usable environment key were present.

**Fix.** Paste a Venice.ai key, or set `VENICE_API_KEY` before you start the app. For an offline demo, stop the app and start it with `./start.sh --mock`. That starts demo mode for the whole session: the app opens on the Simulation view, shows `Demo mode: nothing leaves this computer.`, and cannot be switched to live. Without `--mock` the app is in live mode, and a run sends the text you enter to the judge provider you choose, using your key.

**Symptom.** The UI refuses a custom URL with `The custom base URL must be HTTPS, with no embedded credentials and no spaces.` A live call fails with `The live host is not allowed.`

**Cause.** A custom OpenAI-compatible base URL must be HTTPS, with no user name, password, or spaces. Venice live calls go only to `api.venice.ai`.

**Fix.** Use the Venice.ai preset, or enter an HTTPS base URL with no credentials in the URL. The UI provider names are Venice.ai, OpenRouter, OpenAI, xAI, and Custom OpenAI-compatible. Their environment variables are `VENICE_API_KEY`, `OPENROUTER_API_KEY`, `OPENAI_API_KEY`, `XAI_API_KEY`, and `AIM_CUSTOM_API_KEY`.

**Symptom.** A live call prints `The live call was refused with status 401.` or `The live call was refused with status 403.` The UI may print `The provider refused access (HTTP 401) for N judge(s). Check the API key and its permissions, then start a new run.`

**Cause.** The provider rejected the key or the key lacks permission for that model.

**Fix.** Check the key and its permissions. Start a new run. Do not paste the key into a public issue.

**Symptom.** Live judge CLI stops with `No judge was called.`, or with `live_judge refused: a file cannot be written in the folder of --out` and `Exit 64; nothing was called.`

**Cause.** With `--mode`, `--se-target`, or `--score`, the command checks before the first paid call that this Python has numpy and that the seats of the named judges can be scored at that level with that pack. In every run with `--out` it also checks that it can write in that folder. A `--dry-run` makes the same checks. Without `--mode`, `--se-target`, and `--score`, it only warns when the ratings could not be scored, because collecting them needs no scorer. One of these checks failed, so nothing was sent and nothing was charged. The command exits 5 when numpy is missing, exits 4 or 3 when the pack or a named judge's seat cannot be scored, and exits 64 when it cannot write in the `--out` folder.

**Fix.** Read the refusal text. For numpy, use `.venv/bin/python3`. For a seat, leave out the judge the refusal names, or choose a level where that seat can be scored. For the folder, create it or name another path in `--out`. Run the same command with `--dry-run` to check again with no network call.

**Symptom.** Live judge CLI prints `live_judge ended with partial ratings` and exits 7 (stopped early, partial ratings saved).

**Cause.** A judge call failed, and the run could not continue or a planned read is missing. `live_judge` writes each rating to `<OUT>.journal.jsonl`, beside the `--out` file, as it arrives. The journal holds judge names, categories, error codes, times, and sha256 hashes, and never the key or the text. A failed read is recorded as a missing read, never a 0. The `--out` file holds a partial seat order with the ratings collected so far; with no rating in hand, no order is written. Exit 2 still means the command refused and nothing was called.

**Fix.** Keep the journal. Correct the cause the message names, then run the same command again with `--resume JOURNAL`, where `JOURNAL` is the path of that file. The run continues with the missing reads and does not repeat a paid call. Keep the text, prompt, pack, level, and judges the same. If `--mode`, `--se-target`, or `--reads` differs from the first run, the command says so and uses the new setting. If no call is left to make, no key is needed. A new run without `--resume` never replaces an unfinished journal: it keeps it as `<OUT>.journal.jsonl.1`, `.2`, and so on. The journal of a finished run is kept once, as `<OUT>.journal.jsonl.previous`. You can also score the partial seat order as it is. Fewer ratings usually give a larger standard error.

**Symptom.** A live run stops with HTTP 402 and the message `Your provider account is out of credit or over its spending limit. Add credit with the provider, then run again.`

**Cause.** The provider refused the call for payment. That applies to the whole account, so no further judge is called. Ratings already collected are kept.

**Fix.** Add credit with the provider or raise its spending limit, then run again. From the CLI, add `--resume JOURNAL` to continue without repeating paid calls.

**Symptom.** A live run is slow, or a judge is set aside, after HTTP 429.

**Cause.** The provider limits how many calls you can make in a short time. The call waits, for the time the provider asks up to a limit, and retries once. If the second try also fails, only then is the judge set aside for the run. A judge that is set aside is not called again in that run.

**Fix.** Wait a few minutes, then run again. From the CLI, add `--resume JOURNAL` to continue a run that stopped early. If this happens often, ask the provider about the rate limit of your account.

**Symptom.** A live call prints `The live call timed out.` or `The live call could not be completed.`

**Cause.** The HTTPS call to the provider failed or timed out.

**Fix.** Check the network path to the provider host. Retry. Use `--dry-run` to confirm the plan with zero network calls.

## Judge panel and failover

**Symptom.** The release 1 picker exits 3 with `POOL_INVALID`. A request for levels 10 to 12 together is refused. The Oct 25 pack has no judge pool at L12 (`the pack has no judge pool at L12`).

**Cause.** The pool cannot seat that design. One order is seated at one level.

**Fix.** Run the picker for one level at a time. Use a level the pack offers.

**Symptom.** A run pauses with `POOL_EXHAUSTED`. The UI note says `Every distinct calibrated judge in this pack has been queried.`

**Cause.** No remaining judge in that level's pool can be seated. On the Oct 25 pack, `deepseek-v4-1-flash-1017` is never promoted during a run. If the judges above it are gone, the run pauses with `POOL_EXHAUSTED`.

**Fix.** Check the listing, the routes, and `--run-end`. A judge whose "not pickable from" instant is at or before the run end is not seated. Seat from a pack that still has a reachable judge at that level.

**Symptom.** A run in the local UI ends with the stop reason `JUDGES_UNAVAILABLE`, and the page shows a message that starts with `Partial result.` and gives the number of failed judge calls.

**Cause.** Judge calls failed, for example with HTTP 503 during a provider outage, and no judge was left to call. This says nothing about the text. The location uses only the reads that came back, so its range is wider. A failed read is a missing read, never a 0. If no read came back, there is no location.

**Fix.** Keep the partial result if its range is narrow enough for your use. Trying again later can narrow the range, because more reads usually give a smaller standard error. The exports carry the stop reason and the read counts, so a reader can see that the result is partial.

**Symptom.** A live run in the local UI was canceled or failed, and the page shows a result marked `PARTIAL`. Or the page shows `Reconnecting` during a run.

**Cause.** The run ended early with usable reads, so the page shows the location and standard error of those reads, and the stop reason. A run with no usable read has no location. A missing read is never a 0. `Reconnecting` means that a status request failed. The page tries again by itself, and the run may still be going.

A live run in the local UI also writes a local journal in the folder `~/.aim-deploy/runs/`, or in the folder that `AIM_RUNS_DIR` names. It holds judge names, categories, error codes, times and sha256 hashes. It never holds the key, and it holds the text only if you choose that. It stays on this computer, and a mock run writes none.

**Fix.** Wait while the page reconnects, or reload it to return to a run that is still going. If the app stopped during a run, start it again and choose **Show partial result**. To delete the journals, first make sure that no run is in progress. You can then no longer show the partial results. If you set `AIM_RUNS_DIR`, delete that folder instead.

```
rm -rf ~/.aim-deploy/runs
```

**Symptom.** The seat scorer refuses with `IDENTITY_STRING_MISMATCH` or `IDENTITY_NOT_SEATABLE` or `SEAT_SE_MISSING`.

**Cause.** The identity string must match the seat at that level. Some models have two identity strings. Three seats have no seat standard error: `llama-3.3-70b` at L9, L10, and L11.

**Fix.** Use the identity string the refusal names. Do not score a seat that has no seat standard error. List seats with `python3 -B -m aim.deploy.tools.score_order --list-level 10`.

**Symptom.** The seat scorer refuses with `RHO_CAL_MISSING`.

**Cause.** The order has two or more estimated seats, and the pack does not publish `rho_cal` for that level. The pack `cal_2027_01_l8l12` refuses such an order.

**Fix.** Score with the default pack `cal_2027_01_b9offset_only_r5`, or score one estimated seat.

## Pack loading and signature checks

**Symptom.** Scoring exits 4 with `PACK_UNKNOWN: <file> is not a seat pack listed in packs/INDEX.json. Nothing is scored.`

**Cause.** `--pack` named an id that is neither a shipped seat pack nor an installed local pack.

**Fix.** Run `python3 -B -m aim.deploy.tools.packs list`. Use a listed pack id, or install a local pack first.

**Symptom.** Scoring exits 4 with `SEAT_DATA_PIN_MISMATCH: <file> does not have the sha256 this code expects. Nothing is scored.`

**Cause.** A pack file, the published table, or the pin chain changed.

**Fix.** Restore the shipped files. Run `python3 -B -m aim.deploy.tools.packs verify --all`. Do not edit a pack manifest after the pack is added.

**Symptom.** Local pack verify or install refuses with `PACK_SIGNATURE_INVALID` and `The Ed25519 signature of this pack is not valid.` Other signature refusals include `SIGNATURE.json is missing fields.` and `The pack signature is not yet valid.`

**Cause.** The signature does not match the pack, the signature file is incomplete, or the local clock is before the signature window.

**Fix.** Download the pack again. Check the local clock. Do not install a pack whose signature fails.

**Symptom.** Install refuses with `PACK_UNSIGNED_OPT_IN_REQUIRED` and `An unsigned pack needs an explicit unsigned opt-in.`

**Cause.** The pack has no valid signature. Install needs an explicit opt-in.

**Fix.**

```
python3 -B -m aim.deploy.tools.local_packs install path/to/pack.aimpack --allow-unsigned
```

An unsigned pack is COMMUNITY / UNSIGNED. It is not a credential.

**Symptom.** Verify or install refuses with `PACK_APP_TOO_OLD` and `This pack needs a newer AIM Deploy than this app.`

**Cause.** `SCALE.json` sets `min_app_version` above this app.

**Fix.** Use a newer AIM Deploy, or a pack whose minimum app version this app meets. This app is 2.3.0.

**Symptom.** Scoring still prints a result, and standard error shows `Notice: calibration pack PACK_ID was created DATE, N days ago (older than 100 days). Scores still use this pack; newer calibration may be available.` or `Notice: calibration pack PACK_ID age unknown. Scores still use this pack; newer calibration may be available.` With `--strict`, the command then exits 6.

**Cause.** Pack age comes from the manifest `created` date. Age greater than 100 days is stale. A missing or invalid date is age unknown. Scoring still uses the pack.

**Fix.** Read the notice. For a signed update, see [SUPPORT.md](../SUPPORT.md). `--strict` is for jobs that must fail on a stale or unknown pack.

**Symptom.** The local UI refuses to select another pack with `PACK_SWITCH_BLOCKED`, and the pack buttons are off.

**Cause.** A pack cannot be switched while a run is in progress.

**Fix.** Wait until the run ends, or cancel it. Then select the pack and start a new run.

## Local UI port conflicts

**Symptom.** The main local app prints `Port 8765 is in use, so this app started on port 8766. Open the address shown on the next line.`

**Cause.** Port 8765 was taken. With no `--port`, the app tries 8765 through 8785.

**Fix.** Open the URL on the next line.

**Symptom.** The app prints `Port N is in use. Start the app again with another port, for example --port M.` and exits 1.

**Cause.** You passed `--port N` and that port was taken, or every port from 8765 through 8785 was taken.

**Fix.** Start again with a free port, for example `./start.sh --port 8766`. The server binds `127.0.0.1` only.

**Symptom.** The Harbor demo UI (`bin/aim-deploy ui`) prints `Port 8765 on 127.0.0.1 is in use by another program, so a free port is used instead (to choose one: bin/aim-deploy ui --port N).`

**Cause.** That demo UI uses the same default port as the main local app.

**Fix.** Open the printed URL, or start one of the two apps on another port.

## SE and certainty stop behavior

**Symptom.** Live judge CLI prints `live_judge refused: --mode must be fast or full. Exit 64; nothing was called.` or `live_judge refused: --se-target must be a positive finite float. Exit 64; nothing was called.`

**Cause.** Adaptive stop flags were present with a bad value.

**Fix.** Use `--mode fast` or `--mode full`. Use `--se-target` with a positive finite number of logits. Without `--mode` and without `--se-target`, `--reads N` is a fixed count (default 1).

**Symptom.** The local UI refuses with `Certainty must be the 80% setting, the 95% setting, the 99% setting, or left blank.`

**Cause.** The certainty field was not one of those settings and was not blank. Those names are the UI labels for the stop settings. They are not verified percentage claims.

**Fix.** Choose one of those settings, or leave the field blank.

**Symptom.** An adaptive run stops with `READ_CAP_REACHED`, `POOL_EXHAUSTED`, or `SINGLE_SAMPLE_FLOOR`. A dollar or time stop stays not decided yet.

**Cause.** `--mode` and `--se-target` turn on adaptive early stopping. `--max-calls` is a hard ceiling. `--max-dollars` needs `--cost-table`. `--max-seconds` stops before the next call when elapsed time has reached the limit. A dollar or time stop is not a certainty decision. The stop rule is marked `UNCERTIFIED`. Do not read a stopped result as a verified percentage claim. The public scorer's plain standard error is not `SE_test`.

**Fix.** Read `adaptive_stop` in the JSON: stop reason, calls made, max calls, `SE_test`, and decision status. Raise `--max-calls` only when you intend more calls. Pass `--cost-table` with `--max-dollars`. Leave dollar and time limits off to keep the default stop behavior.

**Symptom.** One page or a run output calls the stop rule's rho_e 0.5 a placeholder or says it was not measured, and another page gives a measured rho_e of 0.643.

**Cause.** The stop rule uses rho_e 0.5, a fixed setting. The default pack reports a measured pooled rho_e of 0.643 (95% CI 0.502 to 0.752, Dec 22, 2026), which is higher. The stop rule stays UNCERTIFIED. See [SAME_PANEL_COMPARISON.md](SAME_PANEL_COMPARISON.md#disclosures).

**Fix.** Do not change the setting. Read a stopped result as a location with its reported standard error, not as a verified percentage claim.

## Seat order refusals

**Symptom.** The seat scorer exits 3 and prints a code such as `NO_RATINGS`, `ORDER_MALFORMED`, `CATEGORY_INVALID`, or `LEVEL_OUT_OF_RANGE`. A refusal ends with a line that starts with `What to do:`.

**Cause.** The order file is missing, unreadable, or not a seat order. A category must be a whole number from 0 to 8. A level must be 8, 9, 10, 11, or 12. One order is scored at one level.

**Fix.** Check the order against `data/seat_orders/order_l10.json`. Run the same command with `--dry-run` to name each rating the scorer would refuse.

**Symptom.** The seat scorer prints `EXTREME_PATTERN` or `OUT_OF_GRID`.

**Cause.** Every rating is in the lowest category, every rating is in the highest category, or the location lies outside the scoring grid.

**Fix.** Score a mixed set of ratings. Nothing is reported for an extreme pattern or an out-of-grid location. A refusal is not a 0.

## Disabled judges

**Symptom.** The local UI says `No calibrated judges are active. Re-enable at least one judge before running.` A run is refused.

**Cause.** Every staying judge on the calibrated pool screen is disabled for this session.

**Fix.** Re-enable at least one judge, or click **Re-enable all judges**. Disabled judges stay off for this session and are never called.

**Symptom.** Live judge CLI refuses with `every named judge is disabled. Re-enable at least one judge.` or `--disable-judges needs at least one identity`.

**Cause.** `--disable-judges` left no named judge to call, or the flag had an empty list.

**Fix.** Pass at least one identity to disable, and leave at least one named judge enabled. Disabled judges are never called.

## Unexpected results

**Symptom.** A later run of the same model name sits at a different location, or the standard error notice says the pack is older than 100 days.

**Cause.** A provider update can change the judge behind the same model name. A 100-day notice is pack age only. Scores still use that pack. XLNC checks monthly for quiet unreported drift and weekly for better, faster, or cheaper models, and updates signed packs only when useful.

**Fix.** Read the location and SE. Do not treat a location change as a performer change until the instrument is checked. For a signed update, see [SUPPORT.md](../SUPPORT.md). Run `python3 -m aim.deploy.tools.doctor` and keep the pack id.

**Symptom.** The range looks wide.

**Cause.** Standard error measures uncertainty about the location. Few ratings, one judge, or a thin item set leave a wider range. The range is not a hard bound.

**Fix.** Add judges from other family groups, or collect more distinct items. See [REDUCING_UNCERTAINTY.md](REDUCING_UNCERTAINTY.md). Do not read a wide range as a 0 or as a pass or fail grade.

**Symptom.** Same-panel comparison refuses with `LEVEL_MISMATCH`, `RELEASE_MISMATCH`, or `PANEL_SEATS_MISMATCH`.

**Cause.** The two results were not scored at the same level, under the same calibration release, or by the same set of seats.

**Fix.** Score both targets at one level, with one pack, and with the same seats. See [SAME_PANEL_COMPARISON.md](SAME_PANEL_COMPARISON.md).

**Symptom.** A mock demo result does not match a live result.

**Cause.** Mock mode uses a placeholder score and a mock provider. Live mode scores with the calibrated seats and calls the provider you chose. Every mock result opens with `MADE-UP RATINGS. Demo only. Not a measurement.` See [VERIFY_A_RESULT.md](VERIFY_A_RESULT.md#where-the-ratings-came-from).

**Fix.** Use mock mode only as a demo. Use live mode, or score ratings you already hold, when you need a measurement.

## MCP, Harbor, and pack rollback

**Symptom.** MCP `aim_score_order` or Harbor scoring refuses a pack or an order.

**Cause.** The selected pack, the level, or the identity strings do not match. MCP starts with `bin/aim-deploy-mcp` (see [MCP.md](MCP.md)). Harbor uses the add-on in `harbor/MODULE.md`.

**Fix.** List seats for that level. Use a listed pack id. Keep the exact refusal text.

**Symptom.** A local pack should no longer be active.

**Cause.** A local pack stays selected until you change it.

**Fix.** Run `python3 -B -m aim.deploy.tools.local_packs select --shipped-default --scale mhc` to return to the shipped pack, or `python3 -B -m aim.deploy.tools.local_packs remove PACK_ID` to move a local pack aside. Shipped packs cannot be removed. See [LOCAL_PACKS.md](LOCAL_PACKS.md).
