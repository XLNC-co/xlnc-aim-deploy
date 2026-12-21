# /// script
# dependencies = []
# ///
"""Harbor dataset metric for seat trials: counts only, no rate.

Contract (harbor 0.28.0): `uv run seat_metric.py -i rewards.jsonl -o metric.json`, one JSON reward object or `null` per
trial in, one JSON object of numbers out (the same contract as aim_harbor/metric.py). Harbor hands a metric only the
rewards of trials with a valid reward, and every AIM error class is pinned to has_valid_reward false in the seat job
config, so errored trials never reach this script; the seat summary counts them (aim_harbor/seat_results.py).

A received row counts as seat scored only when it is exactly {"aim_seat_scored": 1}. That value marks a scored trial;
it is not a pass. Output: n_received, n_seat_scored, n_not_scored. No pass rate, no mean and no other statistic.
"""
import argparse
import json
from pathlib import Path


def is_seat_scored(row) -> bool:
    return isinstance(row, dict) and row == {"aim_seat_scored": 1} and not isinstance(row["aim_seat_scored"], bool)


def aggregate(rows: list) -> dict:
    n = sum(1 for r in rows if is_seat_scored(r))
    return {"n_received": len(rows), "n_seat_scored": n, "n_not_scored": len(rows) - n}


def read_rows(path: Path) -> list:
    rows = []
    for line in Path(path).read_text().splitlines():
        if not line.strip():
            continue
        try:
            rows.append(json.loads(line))
        except ValueError:
            rows.append(None)          # unreadable: not scored, never 0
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
