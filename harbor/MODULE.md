# The AIM Deploy Harbor add-on

AIM Deploy, a measurement harness for AI evaluation, plugs into stock [Harbor](https://pypi.org/project/harbor/)
0.28.0 as a separate add-on. The add-on changes nothing in the release itself (`aim/`, `data/`, `packs/`); it calls the
release's public scorer, `aim.deploy.severity.estimate_theta_with_caller_severities`.

## What the add-on is

| Part | Path | Harbor hook |
|---|---|---|
| Answer-key grader (pass@1) | `aim_harbor/answer_key/`, `harbor/datasets/answer-key-fixture/` | the task's own verifier container |
| AIM judge-panel verifier | `aim_harbor/verifier.py` (`AimVerifier`) | `verifier.import_path: aim_harbor.verifier:AimVerifier` |
| Release-scorer bridge | `aim_harbor/release_score.py`, `aim_harbor/release_child.py` | runs the release in `.venv` (child process) |
| Published judge severities | `aim_harbor/severity_table.py` and the published table (see Judge severities) | verifier kwarg `severities: published_table_r3` |
| Shared contract | `aim_harbor/contract.py` | error class names pinned in `override_error_policy` |
| Rasch measure beside pass@1 | `aim_harbor/icat.py`, `aim_harbor/sweep.py` | reads a finished job folder |
| Importer | `aim_harbor/importer.py` | reads `result.json`, manifests and ATIF trajectories |
| Local demo UI | `aim_harbor/ui/`, `bin/aim-deploy ui` | runs Harbor jobs through `aim_harbor/runner.py` |
| Job configs | `harbor/job_configs/` | `harbor run --config` |

Code comments and test file names call four parts of the add-on tracks:

- Track A: answer-key jobs. The grader (`aim_harbor/answer_key/`), the sweep with the Rasch measure
  (`aim_harbor/sweep.py`, `aim_harbor/icat.py`), the job runner (`aim_harbor/runner.py`), the launcher
  `bin/aim-deploy` and the job config `harbor/job_configs/answer_key.yaml`.
- Track B: AIM judge-panel jobs. The host-side verifier (`aim_harbor/verifier.py`), the release-scorer bridge
  (`aim_harbor/release_score.py`), the result summary for these jobs (`aim_harbor/aim_results.py`) and the job configs
  `harbor/job_configs/aim_panel*.yaml`. Mode 1 of the local demo UI scores through the same bridge and summary.
- Track C: the importer (`aim_harbor/importer.py`).
- Track D: the local demo UI (`aim_harbor/ui/`).

## Install

Python 3.12 or newer is required for the virtual environments below.

```
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt pytest                # the release (numpy), and pytest for the tests
python3 -m venv .venv-harbor && .venv-harbor/bin/pip install -r harbor/requirements-harbor.txt   # Harbor 0.28.0
```

Harbor jobs also need Docker with the Compose v2 plugin. The recorded-results demo and the fast tests need neither.

Settings, all optional environment variables:

| Variable | Meaning | Default |
|---|---|---|
| `AIM_HARBOR_WORK` | work folder (jobs, state) | `.harbor-work` in the repo root |
| `AIM_HARBOR_JOBS` | where Harbor job folders go | `jobs` in the work folder |
| `AIM_HARBOR_RELEASE_PYTHON` | Python that runs the release scorer | `.venv/bin/python` |
| `AIM_HARBOR_PYTHON`, `AIM_HARBOR_BIN` | Harbor's Python and command | in `.venv-harbor/bin/` |
| `AIM_HARBOR_DOCKER_CONFIG` | a Docker config folder for Harbor runs | Docker's own config |
| `AIM_HARBOR_AIM_STATE` | the release scorer's row store | in the work folder |

## Use the verifier in your own Harbor job

```yaml
verifier:
  import_path: aim_harbor.verifier:AimVerifier
  kwargs:
    waypoint: L10                      # reward 1 when the measure's level band is L10 or higher
    severities: published_table_r3     # the published judge severities at the waypoint level (L10 or L11)
    artifact_relpath: app/work_product.txt
```

Copy `override_error_policy` from `harbor/job_configs/aim_panel.yaml` as well: it pins every AIM error class so an
error never retries the agent and is never graded 0. Run Harbor from the repo root with `PYTHONPATH` set to it
(`bin/aim-deploy harbor run --config ...` does this).

A job that uses `aim_harbor.seat_verifier:AimSeatVerifier` scores each trial's fixture ratings with the Cal-2027.01 seats at the level the job config names. It writes `seat_block.json`, which holds the seat scorer's result document unchanged: the location, the standard error, the range and the label lines. It writes no pass or fail reward and no level. Its only reward value, `aim_seat_scored`, marks a scored trial; it is not a pass, and a mean of it is not a pass rate. A refusal by the scorer ends the trial as an error, never as a number. The release 1 verifier and its waypoint reward are unchanged.

## Judge severities

The release 1 verifier (`AimVerifier`) scores with the six scoring rows r3 of the published severity table (sha256 1976bc0de7340809364237cfca239429dc5c68832708db24749c0429df0d990c). In this
repository the table is `ui/severity_table/PUBLISHED_SEVERITY_TABLE.json`, its one copy. `aim_harbor/severity_table.py`
also supports a fallback copy under `aim_harbor/severity_table/` for a tree that ships no `ui/` table; that fallback is
not used in this repository. The rows are the
Oct 25, 2026 severities and standard errors of mistral-small-3-2-24b-instruct, z-ai-glm-5-3-flash and
deepseek-v4-1-flash-1017 at L10 and L11, in logits on the Oct 25, 2026 linked calibration scale. These rows are
unchanged from the earlier table r3. The same file also publishes the Cal-2027.01 calibration records (single-family
certified, L12 exploratory, no L13 cell), each with its release label and its OVERFIT and EXPLORATORY tags. Those
records are self-certified by one model family: single-family certified, not an external validity claim, and not a
credential. The release 1 verifier (`AimVerifier`) does not score with them. The seat verifier (`AimSeatVerifier`) scores with the seatable ones that have a seat standard error, and it reports a location and a range only. Positive means a harsh
judge; the add-on passes the negative of the value to the scorer. For the release 1 verifier, a changed file, a judge without a row or a level
other than L10 or L11 is refused, never defaulted. To use your own estimates instead, give `severities` as a mapping
`{judge id: value}`.

Fields of a Cal-2027.01 record that need a word:

- `overfit_tag`: `OVERFIT` when the source calibration tagged the record as overfitting (its ratings fit the model more
  closely than the model expects; in this file every such record has infit and outfit at or below 0.71), otherwise
  empty. Overfit alone does not reject a record: the fit rule rejects only infit or outfit above 1.5.
- `exploratory_tag`: `EXPLORATORY` for a record at L12 or above (`exploratory` is then true), otherwise empty.
- `seat_from`: where the record's `severity_logit` comes from. `oct25_global` (role `FIXED_ROW`): the judge's unchanged
  Oct 25 all-level value. `pass2_primary` (roles `NEW_IDENTITY` and `REPLACES_DRIFTED_OCT25_ROW`): this release's own
  estimate (`cal_2027_01_estimate_logit`), from the primary placement of the calibration's second pass.
- `c7`: the same fixed sentence in every record and in `calibrations.c7`, the release's single-family certification
  statement (certified by one model family, L12 exploratory, no L13 cell). The key name is kept as the release stores
  it.

COMMUNITY / UNSIGNED. Signed, maintained calibration updates and additional scales are available from XLNC (https://xlnc.co/aim-deploy / matt@xlnc.co).

## Today's limits

- Judges: the fixture tasks use FAKE JUDGES (test data). The Harbor add-on refuses live
  judge calls today. For live calls use the local app, the CLI or the MCP server.
- Level claims are held in this release; the reward is location only, and every gate shows NOT REPORTED.
- Harbor's `network_mode: no-network` for the verifier needs Docker buildx; the fixture tasks do not use it.

## Tests

The commands and the skip reasons are in the README's Tests section. One test scans this repository, the work folder
and the system temporary folder for a test API key that must never be written to disk. Another test run on the same
machine can write copies of the test files, which hold that key, into the shared temporary folder at the same time,
so when other test runs share the machine, run the Harbor suite with its own empty temporary folder
(`TMPDIR="$(mktemp -d)"` before the command).

## What ships

`harbor/LAYER_MANIFEST.json` records the files as they were when the add-on was first layered. Later releases changed
some of them, so it does not verify the current tree. Use the git tag instead. In
the add-on's development checkout, `harbor/ADDON_EXCLUDE.txt` (itself development-only) names the files that do not ship, and
`tests_harbor/test_addon_manifest.py` builds the shipped tree without them and runs the shipped tests there. Both
that test and `tests_harbor/test_layer_addon.py` skip in a shipped tree.

## Layer the add-on onto a release tree

```
python3 harbor/layer_addon.py --base <release tree> --out <new folder>
```

`harbor/layer_addon.py` is a development tool: it refuses to run from this published repository, which is already
its result, and stops with LAYER_NOT_DEV_CHECKOUT. It runs only in the add-on's development checkout (a git checkout
that carries `harbor/ADDON_EXCLUDE.txt`).

It layers a committed state only. It refuses with LAYER_DIRTY_TREE when a shipped file, `README.md` or
`harbor/ADDON_EXCLUDE.txt` has staged or unstaged changes, or when a file that git does not ignore is untracked under
a shipped path; commit or remove those first. The add-on files are the files git tracks under the shipped paths, minus
the files that `harbor/ADDON_EXCLUDE.txt` names.

It reads the release tree and never writes to it, copies it to a new folder, adds the add-on files and appends the
"AIM Deploy on Harbor" section to the end of its README.md. No other release file changes. It stops with
LAYER_CONFLICT if the release tree already has any add-on path or that README section. It writes
`harbor/LAYER_MANIFEST.json` in the new folder: the sha256 of every release file and of every add-on file, the
sha256 of each of those two listings (`base_listing_sha256`, `addon_listing_sha256`), the README's sha before and
after, and the published table's sha256. The manifest names no commit, no folder of the build machine and no absolute
path: the add-on is identified by the sha256 of its file listing. `tests_harbor/test_layer_addon.py` rehearses this
on the development checkout's committed copy of the release tree (pinned by its listing sha256) and runs the release's tests and the add-on's fast tests in the layered tree.

### Layout of this repository

- **One app, one Harbor view.** The release's `ui/` stays the main AIM Deploy app (an early preview; see its README) and is
  never touched by the layering. The add-on's page (`bin/aim-deploy ui`, `aim_harbor/ui/`) is the Harbor view: jobs,
  regrades and recorded results. They live in separate folders and do not share files.
- **One severity table.** This repository ships the published table at `ui/severity_table/` (sha256
  1976bc0de7340809364237cfca239429dc5c68832708db24749c0429df0d990c, note
  0fb849256b570e5fd2cda5971d358102763eef4fcb1f9c7283f9428317d43e65), so the layering step did not add the add-on's own `aim_harbor/severity_table/` folder and the
  add-on reads `ui/severity_table/`, checked against the pinned sha256. A different table there is refused at
  layering with LAYER_TABLE_DIFFERS. The manifest records which copy is used (`severity_table_copy`).
