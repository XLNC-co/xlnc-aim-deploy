# Release notes

These notes list what changed in the software and its pages. Calibration packs have their own changelog, [packs/CHANGELOG.md](../packs/CHANGELOG.md). Open problems are in [KNOWN_PROBLEMS.md](KNOWN_PROBLEMS.md), and the requirements with their tests are in [REQUIREMENTS.md](REQUIREMENTS.md).

## Unreleased (local branch)

- Added the one-page signed result wrapper, deterministic PDF and QR renderer, CLI, JSON schemas, and GUM uncertainty module in `aim/deploy/` with offline tests.
- Research uncertainty sign-off hashes (2027-01-02): `SHA256SUMS` `7fe79294166041fe8b6c885555f415cb328d518feea94ee4b7c9eaad29640f6f`, `U_C_METHOD.md` `c3c1e589c754fc5df3f71b6b74243eb3a929840f2bb2fead167fa49206db3174`, `LINKING_ERROR_TABLE.csv` `c0faf30a37c78561f1f504362968dada750cdebb493aa1161cdee2f4c8a70cc7`, and `DECISION_RULE_SCOPE.md` `800ce4d07d1108cc65ca8db5502d1ee33250d5fdcf25183f14fc2d27ee915707`.

## 2.3.0

- New certificates state that no decision rule applies and that the certificate makes no pass or fail decision.
- Issuers refuse to issue a real certificate when the calibration pack is not signed or when the document is a sample.

- New single-run and multi-item certificates omit internal signing, storage, and uncertainty-calculation details.
- The reported uncertainty values, their labels, and the partial-range warning remain.
- Certificates show a public release label and SHA-256 for the calibration pack, and link to the run record with `record_sha256`.
- Calibration packs and data files are unchanged.
- Known public judge endpoints remain unchanged.
- Other judge endpoints receive a random opaque identifier; the mapping is kept only in the issuer's private run record or issuance log.
- AIM Deploy 2.3.0 issues all new certificates with the current wording only.
- Both the single-run and multi-item issuers refuse to issue a certificate with 2.2.0 wording.
- Issuers must use 2.3.0 or later; no real certificate may be issued under 2.2.0 wording.
- Previously issued 2.2.0 certificates remain verifiable and are not altered.
- Samples from 2.2.0 remain marked SAMPLE and are not certificates.
- The flat CSV and JSON exports and evidence-pack exports no longer include the removed uncertainty details.
- The certificate PDF shows the result first, directly under the header, with the measured LLM and version, the scale, the location, the standard error (SE), the partial range with its label, and the uncertainty status, and repeats those values in the details below to 2 decimals without changing the signed certificate data.
- PDFs printed with the 2.2.0 layout still pass the re-render check.
- Added `docs/VERIFY_IN_CI.md`, which explains how to verify an AIM certificate in CI, with an example script `docs/examples/verify_certificate_ci.py` and a GitHub Actions snippet to copy into your own workflow.
- Added a DeepEval metric (`aim_deepeval`) and a promptfoo assertion (`aim_promptfoo`), with guides in `docs/DEEPEVAL.md` and `docs/PROMPTFOO.md` and examples under `examples/`.
- Added a generator for a synthetic multi-item SAMPLE certificate, `tools/make_multi_sample.py`, signed with the public SAMPLE test key only.
DeepEval, promptfoo and GitHub Actions are trademarks of their respective owners. XLNC is not affiliated with or endorsed by them.

## 2.2.0

- 2.2.0 adds the AIM certificate, a one-page signed record of an AIM measurement of a named AI model, with a command-line tool to issue and check it and a matching PDF.
- The certificate states its scope and limits, shows "not yet measured" for uncertainty parts that are not measured yet, and can be checked against a signed public status list.
- Later additions cover certificates for runs with several items, managing entries in the status list, CSV and JSON exports, before-and-after comparisons when a model changes, and fields for policy details.
- Research inputs are stored with the certificate code: an interim drift value, degrees of freedom for each uncertainty part, evaluator cross-check scores, and a reference anchor list that holds no anchor text.

## 2.1.2

- 2.1.2 adds the opt-in, off-by-default anonymous first-score count.
- The Active CAT pack's scope wording changed; `data/mhc_active_cat_v1.json` SHA-256 is `04a18b78cbbe1ce9c5b7f5328ad572d6bb7e257a8ad0358dac649d47ebe5a3fb`: scope_boundary wording changed per owner ruling Jan 2, 2027; item parameters unchanged.

## 2.1.1

- Install from PyPI with `pip install xlnc-aim-deploy`; adds the `aim-deploy` command; tagged project links.

This entry also covers the changes made after commit `fe6ae0b6`. Changes between the 2.1.0 tag and that commit are in the git history and are not listed here.

No calibration pack, item bank, cut, estimate, standard error formula or stop rule changed. The same seat order and pack give the same result document as before.

### Changes that can affect how you use it

- A judge reply counts as a rating only when it ends with one clear `STAGE:` line; any other reply is a missing read, never a 0.
- A live run that a fault ends early, or that leaves a planned read missing, now saves the ratings it has and exits 7.
- A live run that ends at a call, dollar or time limit still exits 0.
- `live_judge` writes a journal and a run record beside its `--out` file.
- The MCP tool `aim_live_judge` is off unless the person who runs the server sets `AIM_MCP_LIVE=1`.
- The MCP server refuses arguments it does not know, and it reads prompt and price files only from a folder the operator names.
- Every `/api` request to the local app needs the session token in the address that the app prints at start, so open the whole address.
- The local app's HTTP API refuses `prompt_path` and `surfaces_path`.
- The file that the Seat Scorer page saves now holds `ratings_source` and `seat_result`, and the same-panel comparison reads both the old and the new form.
- Same-panel comparison refuses when the pack of the results is not installed and no rho_cal table is given.
- Installing another build of an installed pack id needs `--replace`, and an unsigned build never replaces a signed one.
- A signature must be in `SIGNATURE.json` and must cover the whole pack.
- `packs verify` exits 4 in a tree where packs were added or changed, because the index is then not the released one.
- A live run asks for consent before an unsigned pack sends a judge to another model than the shipped packs do.

### Live judge calls

- The scorer, the seat data and the output path are checked before the first judge call, so a run that could not be scored or saved calls no judge.
- Paid ratings are kept when a live run fails, and `--resume` makes only the missing calls.
- A run stops at the first reply that says the provider account is out of credit.
- A rate-limit reply is followed by a wait and one more try, and Stop ends that wait in the local app.
- Each judge call has one deadline, which `--max-seconds` also bounds; [KNOWN_PROBLEMS.md](KNOWN_PROBLEMS.md) gives the part it does not cover.
- The local app reports the HTTP error a compatible host returned instead of a general network error.
- The local app sends the routed model id of the pack on every live call.
- Lines of a text that look like rating instructions are named before a live run and recorded, and the text is sent unchanged.
- The help and the pages call the stop settings nominal and the stop rule UNCERTIFIED.

### Local app

- An app started with `--mock` stays in demo mode for the whole session, and the start line says which mode is on.
- A fixed-reads report is scored with the pack of its own run, also when another pack is selected meanwhile.
- The app shows the true number of calls, refuses a limit it cannot read, and has limits on by default.
- Active scoring shows the number of calls and asks before the first one.
- The samples of one comparison share one spending limit.
- A run ends with one final status, and an outage gives a partial result with the reason.
- The reads of a stopped or failed run are kept in a local journal and can be turned into a partial report.
- A comparison keeps the samples it scored when another sample fails or the run is stopped, and it can measure only the missing ones.
- Each report, except the active scoring report, lists its evidence: reads used, reads left out with the reason, disabled judges, failovers and the seat behind each judge.
- Selecting or removing a pack is refused while a run is in progress.
- A pack that fails its check is listed as `FAILED VERIFICATION`.
- The calibration-age notice has the warning color on every screen.
- Dialogs are modal, the workflow can be used by keyboard, and run status is announced in one quiet live region.
- The log hides encoded forms of a key and does not show raw paths.
- The page states who the scale is designed for and that the shipped evidence covers AI-generated texts only.

### Records and checks

- `score_order --record`, `live_judge`, the MCP tools and the local app can give a run record with the build, the pack, the hashes and the facts of every call.
- `verify_record` checks a record or a multi-item export by scoring its order again.
- Made-up ratings are labeled on every report, export and result view.
- `packs verify` and `doctor` compare the pack index with a release anchor held in the code.
- A pack with unusable numbers, or with a label that an unsigned pack may not carry, is refused.
- Each change of the selected pack adds one line to a local history file.
- Same-panel comparison honors distinct items and reads rho_cal from the pack of the results.

### Install and start

- `requirements.lock` pins numpy by hash.
- `bin/aim-deploy-mcp` starts the MCP server from a clone and never imports from the current folder.
- `start.sh` says when a `.venv` folder is incomplete instead of asking for another Python.

### Pages

- New pages: [INTENDED_USE.md](INTENDED_USE.md), [VERIFY_A_RESULT.md](VERIFY_A_RESULT.md), [OFFLINE_USE.md](OFFLINE_USE.md), [KNOWN_PROBLEMS.md](KNOWN_PROBLEMS.md), [REQUIREMENTS.md](REQUIREMENTS.md) and this page.
- [TRUST_AND_RIGOR.md](TRUST_AND_RIGOR.md) states which boundary standard errors the 99 percent half-widths use, the known weaknesses of the item banks, and the study gate that failed.
- The measured pooled rho_e is given beside the fixed setting of the stop rule.
- [SECURITY.md](../SECURITY.md) covers shared computers, texts that hold instructions, and where live calls go.
- The Harbor pages say that only the Harbor add-on refuses live judge calls.
- The package page matches README.md in six sections: "Free working session on a scale you already measure", "One scale of many", "Free annual snapshot and paid calibration updates", "Live judge calls", "MCP Registry & Glama" and "Trust & Rigor".
- Other sections of the two pages still differ, among them "Get started" and "The stop rule".
