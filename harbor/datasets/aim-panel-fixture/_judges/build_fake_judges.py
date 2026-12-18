"""Build the FAKE JUDGES fixture for the aim-panel-fixture tasks. Deterministic, $0, no network, no model call.

Run: .venv/bin/python -B harbor/datasets/aim-panel-fixture/_judges/build_fake_judges.py
It writes _judges/fake/FAKE_JUDGES.json. A file with the same bytes is left alone; a file whose bytes would change is
refused (nothing is overwritten silently).

FAKE JUDGES. These ratings are hand-chosen test values for offline runs. They are not a calibration, not any judge's
real ratings and not a read of the text. They exist so that Track B (the Harbor verifier) and Mode 1 of the local UI
can be run end to end through the open-source release scorer
(aim.deploy.severity.estimate_theta_with_caller_severities) at $0.

Judge ids (only the open-source AIM Deploy is involved): the release scorer can use only judges that have a row in
the release's data/step_values_oct25.json. Every judge id below is a key of that file's "judges" object; the
builder refuses any other id.

Each rating is (judge id, read label, category). The release scores a rating with the judge's steps_scoring row
(data/README.md "Score a real text"), so the read label is provenance only. Categories are whole numbers 0 to 8
(9 categories, data/step_values_oct25.json "categories": 9), except where a task exists to show a refusal.

The fixture id of a work product is aim_harbor.contract.fixture_id_for_text(its bytes): 't' + the first 40 hex of its sha256.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATASET = HERE.parent
REPO = DATASET.parent.parent.parent
sys.path.insert(0, str(REPO))
from aim_harbor.contract import fixture_id_for_text  # noqa: E402

OUT = HERE / "fake" / "FAKE_JUDGES.json"
STEP_VALUES = REPO / "data" / "step_values_oct25.json"
SCHEMA = "aim_harbor.fake_judges.v1"
LABEL = ("FAKE JUDGES. Hand-chosen test ratings for offline $0 runs: not a calibration, not any judge's real ratings, "
         "not a read of the text.")
# Two judges of the release's Deploy pair (the PAIR_DEPLOY comment in aim/deploy/ladder.py); both have step rows.
J1, J2 = "mistral-small-3-2-24b-instruct", "z-ai-glm-5-3-flash"

# task -> list of (judge, category). Hand-chosen; what the release scorer makes of them is checked by the tests.
RATINGS = {
    "aim-panel-a": [(J1, 5), (J1, 6), (J1, 5), (J1, 6), (J2, 6), (J2, 5), (J2, 6), (J2, 5)],
    "aim-panel-b": [(J1, 4), (J1, 4), (J1, 3), (J1, 4), (J2, 3), (J2, 4), (J2, 4), (J2, 4)],
    # category 9 is outside 0..8: the release refuses it (severity.py RatingCategoryOutOfRange) -> a gate failure
    "aim-panel-gatefail": [(J1, 5), (J1, 9), (J2, 4), (J2, 5)],
}


def build() -> bytes:
    steps = json.loads(STEP_VALUES.read_bytes())["judges"]
    fixtures = {}
    for task, rows in RATINGS.items():
        for j, _c in rows:
            if j not in steps or not isinstance(steps[j].get("steps_scoring"), list):
                raise SystemExit(f"refused: judge {j!r} has no step row in {STEP_VALUES.name}")
        text = (DATASET / task / "solution" / "work_product.txt").read_bytes()
        fixtures[fixture_id_for_text(text)] = {
            "task": task,
            "ratings": [{"judge": j, "read": f"fake-read-{i + 1}", "category": c} for i, (j, c) in enumerate(rows)],
        }
    doc = {"schema": SCHEMA, "label": LABEL, "data_label": "FAKE",
           "judge_ids_from": "data/step_values_oct25.json",
           "step_values_sha256": hashlib.sha256(STEP_VALUES.read_bytes()).hexdigest(),
           "fixtures": dict(sorted(fixtures.items()))}
    return (json.dumps(doc, indent=1, sort_keys=True) + "\n").encode()


def main() -> int:
    data = build()
    if OUT.exists():
        if OUT.read_bytes() != data:
            raise SystemExit(f"refused: {OUT} exists with other bytes (move it aside first)")
        print(f"unchanged: {OUT}")
        return 0
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_bytes(data)
    print(f"wrote {OUT} sha256 {hashlib.sha256(data).hexdigest()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
