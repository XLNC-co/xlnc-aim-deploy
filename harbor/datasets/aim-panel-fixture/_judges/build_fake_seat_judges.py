"""Build the FAKE SEAT JUDGES fixture for the aim-panel-fixture tasks. Deterministic, $0, no network, no model call.

Run: .venv/bin/python -B harbor/datasets/aim-panel-fixture/_judges/build_fake_seat_judges.py
It writes _judges/fake_seats/FAKE_SEAT_JUDGES.json. A file with the same bytes is left alone; a file whose bytes would
change is refused (nothing is overwritten silently).

FAKE SEAT JUDGES. These ratings are hand-chosen test values. They are not ratings of any text by any judge. They exist
so that the seat path of the add-on (aim_harbor/seat_score.py, the seat verifier and the demo page) can be run end to
end through the release's seat scorer at $0.

Each text has ratings for each level from 8 to 12, each a rating object of the seat order ({"identity", "category"}).
The identity strings are real seat identities: the builder refuses an identity that has no seat with a seat standard
error at that level in the seat data of this tree (aim.deploy.seat_data). aim-panel-gatefail carries a 9 at every
level on purpose, so the seat scorer refuses it.
The fixture id of a work product is aim_harbor.contract.fixture_id_for_text(its bytes).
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
from aim.deploy import seat_data  # noqa: E402
from aim_harbor.contract import fixture_id_for_text  # noqa: E402
from aim_harbor.seat_score import FAKE_SEAT_LABEL, FAKE_SEAT_SCHEMA  # noqa: E402

OUT = HERE / "fake_seats" / "FAKE_SEAT_JUDGES.json"
LIGHTNING = "nvidia-nemotron-3-5-lightning-30b-a3b"
MISTRAL = "mistral-small-3-2-24b-instruct"
SUPER = "nvidia-nemotron-3-5-super-vl-120b-a12b"
GLM_DATED = "z-ai-glm-5-3-flash@2026-12-15"
JUDGES_BY_LEVEL = {8: (LIGHTNING, LIGHTNING), 9: (LIGHTNING, LIGHTNING), 10: (MISTRAL, SUPER), 11: (MISTRAL, SUPER),
                   12: (GLM_DATED, GLM_DATED)}
# task -> four categories; the first two go to the first judge of the level, the last two to the second.
CATEGORIES = {"aim-panel-a": (5, 6, 6, 5), "aim-panel-b": (4, 3, 4, 4), "aim-panel-gatefail": (5, 9, 4, 5)}


def build() -> bytes:
    data = seat_data.load_seat_data()
    fixtures = {}
    for task, cats in CATEGORIES.items():
        levels = {}
        for level, (first, second) in JUDGES_BY_LEVEL.items():
            for identity in (first, second):
                seat = data.seats.get((identity, level))
                if seat is None or seat.severity_se is None:
                    raise SystemExit(f"refused: {identity} has no seat with a seat standard error at L{level}")
            judges = (first, first, second, second)
            levels[json.dumps(level)] = [{"identity": j, "category": c} for j, c in zip(judges, cats)]
        text = (DATASET / task / "solution" / "work_product.txt").read_bytes()
        fixtures[fixture_id_for_text(text)] = {"task": task, "levels": levels}
    doc = {"schema": FAKE_SEAT_SCHEMA, "label": FAKE_SEAT_LABEL, "data_label": "FAKE",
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
