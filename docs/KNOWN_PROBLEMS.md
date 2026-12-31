# Known problems

This page lists the limits of AIM Deploy and the problems that are still open after the changes in [RELEASE_NOTES.md](RELEASE_NOTES.md). It is not a complete list: some small wording and display problems are left out. Report a new one in [Issues](https://github.com/XLNC-co/xlnc-aim-deploy/issues). Report a security problem privately, as [SECURITY.md](../SECURITY.md) describes.

## Limits of the evidence

- [CERTAINTY.md](CERTAINTY.md) says: "No independent party has checked these numbers, and there is no external validity evidence."
- [The review folder](reviews/README.md) says: "No reviews have been published yet."
- The shipped calibration and validation evidence covers AI-generated texts only.
- The bundled packs are COMMUNITY / UNSIGNED. They are not a credential, and a result scored with them is not a credential either.
- The stop rule is UNCERTIFIED. Its rho_e of 0.5 is a fixed setting, and the default pack reports a higher measured value, 0.643 (95% CI 0.502 to 0.752). The 80% and 95% in its two modes are nominal, not measured error rates.
- The 99 percent half-widths of the item banks use the r5 boundary standard errors, an exploratory candidate set that is awaiting approval. [TRUST_AND_RIGOR.md](TRUST_AND_RIGOR.md) gives the half-widths with the Oct 25, 2026 set beside them.
- In XLNC's confirmatory calibration study the unidimensionality gate failed: the ratings may reflect more than one dimension.
- Several bank figures have no standard error, and the number of performers behind the 87.5 percent replay figure is not published.
- Three judges stopped being pickable in December 2026. Ratings you already hold from them are still scored.

## Live judge calls

- **Time limit.** `--max-seconds` and the call deadline do not fully cover the connection phase. The name lookup has no limit of its own, and a very slow connection can take a run past its limit.
- **Unclear replies.** The reply check is strict. A judge that adds words after its `STAGE:` line gives a missing read, and `live_judge` and the MCP tool then set that judge aside for the rest of the run. How often judges do this has not been measured.
- **Rate limits.** A rate-limited call is tried once more. If that fails, the judge stays out for the rest of the run, also when the limit has passed.
- **Texts that hold instructions.** Such lines are flagged, not blocked. The rating prompt does not yet mark where the text begins and ends for the judge. Changing the prompt changes the measuring instrument, so it first needs a check that results stay comparable.
- **Dollar limits.** A dollar limit uses the prices in the cost table you supply, by model. If a provider charges another price, the bill differs from the estimate.
- **Runs that reach a limit.** `live_judge` exits 0 when a run ends at a call, dollar or time limit without a decision. Read the stop reason in the output, not only the exit code.
- **Two documents.** A fixed-reads run with `--score` and no `--out` prints two JSON documents, the order and then the result. Use `--out` when a script reads the output.
- **MCP.** The MCP server keeps no journal, so a run over MCP cannot be resumed. The ratings in hand are in the reply.

## Local app

- **Accessibility.** The app says that it has not passed its accessibility check yet. It was tested with a keyboard, but not with a screen reader.
- **Level.** In an adaptive run the app can score at another level than the one you named. The report gives both, as `level` and `scoring_level`.
- **Item bank.** If the current passive item bank cannot be read, the app uses the older 8-item bank. The setup screen says why. The report names the bank but not the reason, so check `item_bank_id` before you compare two reports.
- **Several texts, few reads.** In a run with several texts and a small number of reads, the selection can keep every read on the first text. Check the reads of each text in the report.
- **Exports.** The text, Markdown and HTML exports of a single-text run do not state the location. Use the JSON report.
- **Active scoring.** The run record of an active scoring run holds no order, so `verify_record` answers `CANNOT CHECK`. Its report has no evidence list.
- **Run records.** The app holds run records in memory only. Save a record before you stop the app.
- **Journals.** The app deletes no run journal and sets no size limit. Delete old files in `~/.aim-deploy/runs/` yourself.
- **Stop.** If the app answers a Stop request of an active scoring run with an error, the Stop button stays off. Stop the app to end the run.

## Packs and diagnostics

- The calibration-age notice does not yet say how to get a newer pack. Calibration age alone is not drift.
- A pack marked superseded or withdrawn in the index is scored without a notice. `packs list` shows the status.
- `doctor` lists the Python and numpy versions and the packs, but it does not say when one of them is unsuitable, and it always exits 0. Use `packs verify` to check the shipped packs.
- A run record shows accidental change, not deliberate change. It carries no signature.

## Pages with older wording

Some passages of README.md after "Get started", and of the data files, are fixed by tests and were not changed. Where they differ from the newer pages, use the newer pages:

- README.md calls the correlation term of the stop rule a placeholder that was not measured. See "Limits of the evidence" above.
- README.md starts the MCP server with `python3 -B -m aim.deploy.mcp`. Use `bin/aim-deploy-mcp`, as [MCP.md](MCP.md) describes.
- README.md says in its Harbor sections that AIM Deploy refuses live judge calls. That holds for the Harbor add-on only.
- CERTAINTY.md puts the whole variance share down to the seat standard errors. [TRUST_AND_RIGOR.md](TRUST_AND_RIGOR.md) explains that most of it can be the local-dependence correction.

Some wording on legal and commercial terms, on support and on how packs are described is under review by XLNC and was not changed.

## Tests and build

- The frozen-file check, `test_frozen_hashes_match_main` in `tests/test_calibration_age.py`, compares against an older commit, so it fails on the current code and checks no file. The change to it waits for a decision by XLNC.
- `test_check_does_not_create_venv` in `tests/test_start_sh.py` fails on a computer whose standard path has no Python 3.12 or newer.
- Five page tests of the local app fail because their stand-in page lacks two functions: three in `ui/tests/test_domain_dif_ui.py` and two in `ui/tests/test_performer_measure_ui.py`.
- The unreleased changes were tested offline with stand-in providers. No live judge was called.
- A full install from `requirements.lock` on a clean computer has not been tested.
- No software bill of materials is published with a release.
- Some lower-rated hardening work on the local app, the pack format and the build is still open. This page gives no detail on it.
