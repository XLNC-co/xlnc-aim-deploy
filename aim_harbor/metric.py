# /// script
# dependencies = []
# ///
"""Harbor dataset metric for AIM judge-panel trials: errors are excluded, a genuine 0 is kept.

Contract (harbor 0.28.0): `uv run metric.py -i rewards.jsonl -o metric.json`, one JSON reward object or `null` per
trial in, one JSON object of numbers out (harbor/metrics/uv_script.py:31-48). Harbor's own template turns `null` into
0 (harbor/cli/template-metric/metric.py:16-17); this metric does NOT: an errored trial is never a 0.
Local datasets do not load a metric.py automatically in 0.28.0 (harbor/job.py:895-923), so the job config wires this
file as `metrics: [{type: uv-script, kwargs: {script_path: aim_harbor/metric.py}}]` (relative to the repo root, the runner's cwd) (harbor/models/metric/config.py:8-10).

What Harbor hands this script: ONLY the rewards of trials with a valid reward. Harbor drops every trial whose
reward_valid is false before any metric runs (harbor/job.py:1209-1215, then metric.compute(rewards) at :1229), and
every AIM error class is pinned to has_valid_reward false in the job config. So errored trials never reach this
script: it cannot count them, and it does not pretend to. The job's errored count is in the job's own result.json
stats and in the aim_harbor.summary.v1 document (aim_results.summary_from_job), which reads every trial folder.

A received row counts only when it is an object with aim_scored == 1 and a reward of exactly 0 or 1 (the verifier
writes those only for a scored trial). null, {} or anything else that does arrive is counted in n_not_scored and
excluded from every denominator, never 0.
Output: n_received (rows Harbor handed over), n_valid, n_not_scored, n_genuine_zero, and, only when n_valid > 0,
pass_at_1 (the mean of AIM's own waypoint decisions over scored trials). No other statistic is computed here (no new
aggregate of MHC levels: levels are ordinal and AIM reports them per trial). With no valid row pass_at_1 is left out,
never 0 (Harbor's metric output must be numbers, so a null cannot be written).
"""
import argparse
import json
import math
from pathlib import Path


def _num(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def is_scored(row) -> bool:
    return (isinstance(row, dict) and row.get("aim_scored") == 1 and _num(row.get("reward"))
            and row.get("reward") in (0, 1))


def aggregate(rows: list) -> dict:
    valid = [r for r in rows if is_scored(r)]
    out = {"n_received": len(rows), "n_valid": len(valid), "n_not_scored": len(rows) - len(valid),
           "n_genuine_zero": sum(1 for r in valid if r["reward"] == 0)}
    if valid:
        out["pass_at_1"] = sum(r["reward"] for r in valid) / len(valid)
    return out


def read_rows(path: Path) -> list:
    rows = []
    for line in Path(path).read_text().splitlines():
        if not line.strip():
            continue
        try:
            rows.append(json.loads(line))
        except ValueError:
            rows.append(None)          # unreadable = errored, never 0
    return rows


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("-i", "--input-path", type=Path, required=True)
    p.add_argument("-o", "--output-path", type=Path, required=True)
    a = p.parse_args(argv)
    a.output_path.write_text(json.dumps(aggregate(read_rows(a.input_path)), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
