# Screenshots for the "Local demo UI" README section

Captured on Dec 18, 2026 from the real local UI (127.0.0.1) in headless Chrome, with outside network lookups blocked.
No real key: the wizard screen used a test value, which the page shows only as "Key set".

Two images were changed after capture, and nothing else was:

- results.png: the file paths on that page (the imported job's folder, and the folders named in Harbor's recorded
  error messages for the two errored trials) are covered with solid gray boxes. No text was added.
- mode1.png: cropped just below the "Units" line under the published judge severities. The table's note, which comes
  from `TABLE_NOTE.txt` and can change when the table is updated, is not in the image.

mode1_result.png was captured before the gate details on that page were reworded: it shows source line numbers (for
example `severity.py:216-222`) where the page now names the function that runs the check (for example
`severity.require_caller_severities`). It was not recaptured.

| File | Screen |
|---|---|
| wizard.png | Setup wizard, step 2: the API key, shown only as "Key set" once it is set |
| mode1.png | Run with AIM Deploy only (no Harbor): fake judges, a fixture text loaded, the published judge severities at L10 (cropped) |
| mode1_result.png | Result of a run with AIM Deploy only, with the fake judges: the level with its standard error, scored by the release scorer |
| mode2.png | Run with Harbor (run, re-score a saved job, import) |
| results.png | Results of an imported Harbor answer-key job: pass@1 first, errored trials shown as errors, then the Rasch measures (file paths covered) |
| recorded.png | Demo with recorded results: level on the MHC scale with its standard error, every block labeled RECORDED EXAMPLE |
| error.png | An error shown as an error, never as 0 |
