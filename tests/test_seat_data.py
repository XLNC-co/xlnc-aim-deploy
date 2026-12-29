"""Tests of the seat loader, aim.deploy.seat_data: counts, pins, refusals of changed or mixed files, seats, tags and
instants. Standard library unittest only; no network, no clock, no key."""
import os as _os_packs
import tempfile as _tempfile_packs
_AIM_PACKS_EMPTY = _tempfile_packs.mkdtemp(prefix="aim-packs-empty-")
import atexit as _atexit_packs
import shutil as _shutil_packs
_atexit_packs.register(_shutil_packs.rmtree, _AIM_PACKS_EMPTY, True)
_os_packs.environ["AIM_PACKS_DIR"] = _AIM_PACKS_EMPTY
import dataclasses
import hashlib
import json
import math
import re
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))

from aim.deploy import seat_data as sd        # noqa: E402
from aim.deploy import seat_scoring as ss     # noqa: E402
import seat_checks                            # noqa: E402

FORBIDDEN_MODULES = ("socket", "ssl", "http.client", "urllib.request", "aimui", "aim_harbor", "aim.deploy.ladder",
                     "aim.deploy.cut_se", "aim.deploy.cuts_source", "aim.deploy.sequential_test")
DATA_README_HEADING = "## Cal-2027.01 step values (`step_values_cal_2027_01.json`)"
# sha256 of lines 1 and 3 of data/README.md and of each line that is not empty of its Cal-2027.01 section.
DATA_README_SHA256 = (
    "80d04bf8aa81efa2a63924147baaed9e52304f8eb52ce7cf7ac5bc62e442311e",
    "03835ff4fd075fdc58ef1112d9db7b53774b34aeee4fcc16e49b98293b6dc668",
    "8273f720a5ce9165c87fbaec2b48f3c2dab1c7f49b1a9890e328d25b7d2b5566",
    "e431ac0d6afde700de2309be89a969b2ea22d1d476d0f479768049606f0bc212",
    "5f24ba66d1f83821f8c1622aa237e1a23c713017f774207f38da03e2c068be83",
    "35eedbde993fe028020b81e1b7c9466562a45b59fcba24781d768f51d91fb0e2",
    "38f17a702fe4fb8f33cde71b5997dbcab633cb79e0fde6ab719bb07580e7b505",
)


def _table():
    return json.loads((TREE / sd.TABLE_FILE).read_text(encoding="utf-8"))


def _records():
    return _table()["calibrations"]["releases"][2]["rows"]


def _child(code: str, numpy_blocked: bool):
    head = "import sys\n" + ("sys.modules['numpy'] = None\n" if numpy_blocked else "")
    return subprocess.run([sys.executable, "-B", "-c", head + code], cwd=str(TREE), capture_output=True, text=True,
                          env={"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1", "AIM_PACKS_DIR": _AIM_PACKS_EMPTY,
                               "AIM_CALIBRATION_NOW_UTC": "2026-12-28T12:00:00Z"})


def _changed_copy(folder: Path, rel: str) -> Path:
    raw = (TREE / rel).read_bytes()
    path = folder / Path(rel).name
    path.write_bytes(raw.rstrip(b"\n") + b" \n")
    return path


class SeatDataTests(unittest.TestCase):

    def setUp(self):
        self.data = sd.load_seat_data()

    def test_counts_80_seats_20_identities_77_scored(self):
        self.assertEqual(len(self.data.seats), 90)
        self.assertEqual(len({identity for identity, _level in self.data.seats}), 22)
        self.assertEqual(sum(1 for s in self.data.seats.values() if s.seat_scoring == "SCORED"), 87)
        self.assertEqual(sum(1 for s in self.data.seats.values() if s.severity_se is None), 3)
        self.assertEqual(len(self.data.table_identities), 25)
        steps = json.loads((TREE / sd.STEP_FILE).read_text(encoding="utf-8"))
        self.assertEqual(len(steps["identities"]), 22)
        self.assertEqual({level for _i, level in self.data.seats}, set(sd.LEVELS))
        # data/README.md states these counts; its lines of the seat scorer hold their stored digests.
        lines = (TREE / "data" / "README.md").read_text(encoding="utf-8").split("\n")
        start = lines.index(DATA_README_HEADING)
        held = [lines[0], lines[2]] + [line for line in lines[start:] if line]
        self.assertEqual([hashlib.sha256(line.encode("utf-8")).hexdigest() for line in held],
                         list(DATA_README_SHA256))
        text = "\n".join(lines[start:])
        n_identities = len({identity for identity, _level in self.data.seats})
        self.assertIn("holds the step values of the %d identities that have a Cal-2027.01 seat." % n_identities, text)
        sizes = {(len(s.steps), len(s.filled_in)) for s in self.data.seats.values()}
        self.assertEqual(sizes, {(8, 8)})
        self.assertIn("Each identity has 8 step values and 8 `filled_in` marks.", text)
        orders = sorted(p.name for p in (TREE / "data" / "seat_orders").iterdir())
        self.assertEqual(orders, ["order_l%d.json" % level for level in sorted(sd.LEVELS, key=str)])
        self.assertIn("`seat_orders/` holds five example orders, one for each level from L%d to L%d." % (
            min(sd.LEVELS), max(sd.LEVELS)), text)
        self.assertEqual(len(orders), 5)

    def test_step_file_and_table_pins_match_the_bytes(self):
        self.assertEqual(hashlib.sha256((TREE / sd.STEP_FILE).read_bytes()).hexdigest(), sd.STEP_FILE_SHA256)
        self.assertEqual(hashlib.sha256((TREE / sd.TABLE_FILE).read_bytes()).hexdigest(), sd.TABLE_SHA256)
        self.assertEqual(self.data.step_values_sha256, sd.STEP_FILE_SHA256)
        self.assertEqual(self.data.table_sha256, sd.TABLE_SHA256)

    def test_changed_step_file_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = _changed_copy(Path(tmp), sd.STEP_FILE)
            with self.assertRaises(sd.SeatDataRefused) as cm:
                sd.load_seat_data(step_path=path)
        self.assertEqual(cm.exception.code, "SEAT_DATA_PIN_MISMATCH")
        self.assertEqual(cm.exception.file, sd.STEP_FILE)
        self.assertEqual(cm.exception.message, sd.REFUSALS["SEAT_DATA_PIN_MISMATCH"][1].replace("<file>", sd.STEP_FILE))

    def test_changed_table_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = _changed_copy(Path(tmp), sd.TABLE_FILE)
            with self.assertRaises(sd.SeatDataRefused) as cm:
                sd.load_seat_data(table_path=path)
            missing = Path(tmp) / "absent.json"
            with self.assertRaises(sd.SeatDataRefused) as cm2:
                sd.load_seat_data(table_path=missing)
        self.assertEqual(cm.exception.code, "SEAT_DATA_PIN_MISMATCH")
        self.assertEqual(cm.exception.file, sd.TABLE_FILE)
        self.assertEqual(cm2.exception.code, "SEAT_DATA_INVALID")
        self.assertEqual(cm2.exception.file, sd.TABLE_FILE)

    def test_loader_refuses_release_1_step_file(self):
        with self.assertRaises(sd.SeatDataRefused) as cm:
            sd.load_seat_data(step_path=TREE / "data" / "step_values_oct25.json")
        self.assertEqual(cm.exception.code, "SEAT_DATA_MIXED")
        self.assertEqual(cm.exception.file, sd.STEP_FILE)
        self.assertTrue(cm.exception.message.startswith("SEAT_DATA_MIXED: this is a release 1 step file"))
        doc = ss.refusal_document(cm.exception.code, detail=cm.exception.detail, file=cm.exception.file)
        self.assertEqual(doc["refusal"]["message"], cm.exception.message)
        self.assertEqual(doc["refusal"]["exit_status"], 4)

    def test_loader_refuses_the_six_rows_as_seats(self):
        rows = _table()["rows"]
        self.assertEqual(len(rows), 6)
        with self.assertRaises(sd.SeatDataRefused) as cm:
            sd.refuse_release_1_rows(rows)
        self.assertEqual(cm.exception.code, "SEAT_DATA_MIXED")
        self.assertEqual(cm.exception.file, sd.TABLE_FILE)
        self.assertTrue(cm.exception.message.startswith("SEAT_DATA_MIXED: these are the six release 1 rows."))
        sd.refuse_release_1_rows(_records())   # the calibration records pass
        self.assertEqual([sorted(row) for row in rows], [["judge", "level", "severity", "standard_error"]] * 6)
        table = _table()
        table["calibrations"]["releases"][2]["rows"] = rows
        steps = json.loads((TREE / sd.STEP_FILE).read_text(encoding="utf-8"))
        with self.assertRaises(sd.SeatDataRefused) as cm:
            sd._build(steps, table, sd.STEP_FILE_SHA256, sd.TABLE_SHA256)
        self.assertEqual((cm.exception.code, cm.exception.file), ("SEAT_DATA_MIXED", sd.TABLE_FILE))
        self.assertEqual(cm.exception.message, "SEAT_DATA_MIXED: " + sd._MIXED_ROWS)

    def test_seats_come_only_from_the_calibration_records(self):
        recs = {(r["identity"], r["order"]): r for r in _records() if r["seatable"]}
        self.assertEqual(set(recs), set(self.data.seats))
        for key, seat in self.data.seats.items():
            self.assertEqual(seat.severity, recs[key]["severity_logit"])
            self.assertEqual(seat.severity_se, recs[key]["severity_se_logit"])
            self.assertEqual(seat.own_estimate, recs[key]["cal_2027_01_estimate_logit"])
        for row in _table()["rows"]:
            seat = self.data.seats.get((row["judge"], row["level"]))
            if seat is not None:
                self.assertNotEqual(seat.severity, row["severity"])

    def test_fixed_row_steps_mean_equals_seat_severity(self):
        fixed = [s for s in self.data.seats.values() if s.role == "FIXED_ROW"]
        self.assertTrue(fixed)
        for s in fixed:
            self.assertLessEqual(abs(math.fsum(s.steps) / 8.0 - s.severity), 1e-12)
            self.assertNotIn(True, s.filled_in)

    def test_filled_marks_match_the_steps_unidentified_tag(self):
        with_filled = 0
        for s in self.data.seats.values():
            self.assertEqual(any(s.filled_in), "STEPS_UNIDENTIFIED" in s.tags, (s.identity, s.level))
            with_filled += any(s.filled_in)
        self.assertGreater(with_filled, 0)
        steps = json.loads((TREE / sd.STEP_FILE).read_text(encoding="utf-8"))["identities"]
        for (identity, _level), s in self.data.seats.items():
            self.assertEqual(list(s.filled_in), steps[identity]["filled_in"])

    def test_thresholds_formula(self):
        for s in self.data.seats.values():
            t = s.thresholds()
            mean = math.fsum(s.steps) / 8.0
            self.assertEqual(len(t), 8)
            for k in range(8):
                self.assertEqual(t[k], s.steps[k] - mean + s.severity)
            self.assertLessEqual(abs(math.fsum(t) / 8.0 - s.severity), 1e-12)

    def test_seat_data_imports_without_numpy(self):
        out = _child("import aim.deploy.seat_data as s\nd = s.load_seat_data()\n"
                     "print(len(d.seats), sys.modules.get('numpy') is not None)\n", numpy_blocked=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.strip(), "90 False")

    def test_import_closure_of_the_seat_modules(self):
        report = ("import json\nnames = %r\nsys.stderr.write(json.dumps([n for n in names if n in sys.modules]))\n"
                  % (FORBIDDEN_MODULES,))
        blocked = _child("import aim.deploy.seat_data, aim.deploy.seat_scoring\n"
                         "from aim.deploy.tools import score_order\n"
                         "status = score_order.main(['--list-level', '10'])\n" + report + "sys.exit(status)\n",
                         numpy_blocked=True)
        self.assertEqual(blocked.returncode, 0, blocked.stderr)
        self.assertEqual(json.loads(blocked.stdout)["level"], 10)
        self.assertEqual(json.loads(blocked.stderr), [])
        scoring = _child("from aim.deploy.tools import score_order\n"
                         "status = score_order.main(['--order', 'data/seat_orders/order_l10.json'])\n" + report
                         + "sys.exit(status)\n", numpy_blocked=False)
        self.assertEqual(scoring.returncode, 0, scoring.stderr)
        self.assertTrue(json.loads(scoring.stdout)["scored"])
        self.assertEqual(json.loads(scoring.stderr), [])

    def test_calibration_version_is_in_results_and_refusals(self):
        step = hashlib.sha256((TREE / sd.STEP_FILE).read_bytes()).hexdigest()
        table = hashlib.sha256((TREE / sd.TABLE_FILE).read_bytes()).hexdigest()
        want = sd.calibration_version_2(self.data.pack_id, self.data.manifest_sha256)
        self.assertEqual(self.data.calibration_version, want)
        order = (TREE / "data" / "seat_orders" / "order_l10.json").read_text(encoding="utf-8")
        self.assertEqual(ss.score_order_document(order)["calibration_version"], want)
        refused = ss.score_order_document(json.dumps({"schema": ss.ORDER_SCHEMA, "level": 10, "ratings": []}))
        self.assertEqual(refused["refusal"]["code"], "NO_RATINGS")
        self.assertEqual(refused["calibration_version"], want)
        listing = subprocess.run([sys.executable, "-B", "-m", "aim.deploy.tools.score_order", "--list-level", "9"],
                                 cwd=str(TREE), capture_output=True, text=True,
                                 env={"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1", "AIM_PACKS_DIR": _AIM_PACKS_EMPTY})
        self.assertEqual(json.loads(listing.stdout)["calibration_version"], want)
        refusal = sd.SeatDataRefused("SEAT_DATA_PIN_MISMATCH", sd.STEP_FILE)
        with mock.patch.object(sd, "load_seat_data", side_effect=refusal):
            data_doc = ss.score_order_document(order)
        self.assertEqual(data_doc["refusal"]["kind"], "data")
        self.assertIsNone(data_doc["calibration_version"])
        self.assertNotEqual(sd.calibration_version("0" * 64, table), want)
        self.assertNotEqual(sd.calibration_version(step, "0" * 64), want)

    def test_loads_once_and_seats_are_read_only(self):
        self.assertIs(sd.load_seat_data(), self.data)
        self.assertIsNot(sd.load_seat_data(root=TREE), self.data)
        key = next(iter(self.data.seats))
        with self.assertRaises(TypeError):
            self.data.seats[key] = None
        with self.assertRaises(TypeError):
            self.data.tag_glosses["FIXED_ROW"] = ""
        with self.assertRaises(dataclasses.FrozenInstanceError):
            self.data.seats[key].severity = 0.0
        with self.assertRaises(dataclasses.FrozenInstanceError):
            self.data.calibration_version = ""

    def test_family_group_labels_follow_the_public_rule(self):
        labels = {}
        for r in _records():
            labels.setdefault(r["identity"], set()).add(r["family_group"])
        for identity, found in labels.items():
            self.assertEqual(len(found), 1, identity)
        values = set()
        for identity in sorted(labels):
            (label,) = labels[identity]
            self.assertIsInstance(label, str, identity)
            self.assertTrue(label == "unknown" or (len(label) > 0 and not re.fullmatch(r"group-\d{2}", label)), label)
            values.add(label)
        self.assertEqual(len(values), 11)
        for (identity, _level), s in self.data.seats.items():
            self.assertEqual({s.family_group}, labels[identity])

    def test_ranks_are_mcpk_order_and_every_seatable_mcpk_is_negative(self):
        for level in sd.LEVELS:
            seats = sorted((s for (_i, lv), s in self.data.seats.items() if lv == level),
                           key=lambda s: s.rank_within_order)
            self.assertEqual([s.rank_within_order for s in seats], list(range(1, len(seats) + 1)))
            for a, b in zip(seats, seats[1:]):
                self.assertTrue(a.mcpk > b.mcpk or abs(a.mcpk - b.mcpk) <= 1e-9)
            for s in seats:
                self.assertLess(s.mcpk, 0.0)
                self.assertEqual(s.n_at_level, len(seats))

    def test_utc_form_equals_the_table_instant(self):
        seen = set()
        for s in self.data.seats.values():
            if s.not_pickable_after is None:
                self.assertIsNone(s.not_pickable_after_utc)
                continue
            want = (datetime.fromisoformat(s.not_pickable_after).astimezone(timezone.utc)
                    .strftime("%Y-%m-%dT%H:%M:%SZ"))
            self.assertEqual(s.not_pickable_after_utc, want)
            seen.add(want)
        self.assertEqual(len(seen), 3)
        self.assertEqual(sorted(seen), seat_checks.table_instants_utc(_table()))
        source = (TREE / "aim" / "deploy" / "seat_data.py").read_text(encoding="utf-8")
        self.assertEqual(seat_checks.utc_literals(source), [])

    def test_every_tag_a_block_can_print_has_a_gloss(self):
        tags = {t for s in self.data.seats.values() for t in s.tags}
        self.assertEqual(len(self.data.tag_glosses), 12)
        self.assertEqual(tags, set(self.data.tag_glosses))
        self.assertEqual(list(self.data.tag_glosses), list(_table()["calibrations"]["tag_glosses"]))
        for key, value in self.data.tag_glosses.items():
            self.assertTrue(value.startswith(key + ":"), key)


if __name__ == "__main__":
    unittest.main()
