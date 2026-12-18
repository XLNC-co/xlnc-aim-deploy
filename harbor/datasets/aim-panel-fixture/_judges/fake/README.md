# FAKE JUDGES (test data, not a calibration)

`FAKE_JUDGES.json` holds hand-chosen test ratings for the AIM judge-panel fixture tasks. They are test data only.
They are not a calibration, not a measurement of any model, and they cost $0: no judge is called.

- Built by `../build_fake_judges.py` (deterministic, create-only; re-running it reports "unchanged").
- Judge ids come only from `data/step_values_oct25.json` (the release's step values). A judge without step values
  is an error, never silently dropped.
- Each text is keyed by the sha256 of its bytes. A text not in the file is an error (FAKE_JUDGE_FIXTURE_UNKNOWN).
- Ratings are on the release's 0..8 category scale. `aim-panel-gatefail` carries a 9 on purpose, so the release
  refuses it (RATING_CATEGORY_OUT_OF_RANGE).

The scorer is the open-source release scorer in this repo:
`aim.deploy.severity.estimate_theta_with_caller_severities`, called by `aim_harbor/release_score.py` in a `.venv`
child process (`aim_harbor/release_child.py`). Judge severities come from the scoring rows of the published judge
severity table at the task's waypoint (L10 or L11; job config `severities: published_table_r3`), or from a value you
enter (positive means a harsh judge). There is no default: a judge or level without a row, or a blank value, is
refused, never read as 0.
