"""Tests of the replay file tests/seat_replay.json: every pair through the function and the command, the scored pairs
against the vectors, the codes it covers, its pins and its example orders. Standard library unittest only; no network,
no clock, no key."""
import os as _os_packs
import tempfile as _tempfile_packs
_AIM_PACKS_EMPTY = _tempfile_packs.mkdtemp(prefix="aim-packs-empty-")
import atexit as _atexit_packs
import shutil as _shutil_packs
_atexit_packs.register(_shutil_packs.rmtree, _AIM_PACKS_EMPTY, True)
_os_packs.environ["AIM_PACKS_DIR"] = _AIM_PACKS_EMPTY
import json
import subprocess
import sys
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))

from aim.deploy import seat_data as sd        # noqa: E402
from aim.deploy import seat_scoring as ss     # noqa: E402

TOL = 1e-9
ENV = {"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1", "AIM_PACKS_DIR": _AIM_PACKS_EMPTY,
       "AIM_CALIBRATION_NOW_UTC": "2026-12-28T12:00:00Z"}
EXACT = ("block_lines", "refusal", "warnings")


def _replay():
    return json.loads((TREE / "tests" / "seat_replay.json").read_text(encoding="utf-8"))


def _vectors():
    return json.loads((TREE / "tests" / "seat_vectors.json").read_text(encoding="utf-8"))["vectors"]


def _cli(text):
    out = subprocess.run([sys.executable, "-B", "-m", "aim.deploy.tools.score_order", "--order", "-"], cwd=str(TREE),
                         input=text.encode("utf-8"), capture_output=True, env=ENV)
    return out.returncode, out.stdout.decode("utf-8"), out.stderr.decode("utf-8")


class SeatReplayTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.data = sd.load_seat_data()
        cls.replay = _replay()

    def _same(self, got, want, where):
        """The comparison rule of every route: floats within 1e-9 at any depth, everything else exactly."""
        if isinstance(want, bool) or want is None or isinstance(want, str):
            self.assertEqual(got, want, where)
        elif isinstance(want, float):
            self.assertIsInstance(got, float, where)
            self.assertLessEqual(abs(got - want), TOL, where)
        elif isinstance(want, int):
            self.assertEqual((type(got), got), (int, want), where)
        elif isinstance(want, list):
            self.assertEqual(len(got), len(want), where)
            for i, (g, w) in enumerate(zip(got, want)):
                self._same(g, w, where + (i,))
        else:
            self.assertEqual(list(got), list(want), where)
            for key in want:
                self._same(got[key], want[key], where + (key,))

    def _compare(self, doc, stored, name):
        self.assertEqual(sorted(doc), sorted(ss.RESULT_KEYS), name)
        for key in EXACT:
            self.assertEqual(doc[key], stored[key], (name, key))
        self._same(json.loads(ss.dumps_document(doc)), stored, (name,))

    def test_replay_pairs_through_the_function_and_the_command(self):
        self.assertEqual(len(self.replay["pairs"]), 26)
        for pair in self.replay["pairs"]:
            text = pair["order_text"]
            doc = ss.score_order_document(text)
            self._compare(doc, pair["result"], pair["name"])
            status, out, err = _cli(text)
            self.assertEqual(out, ss.dumps_document(doc), pair["name"])
            self._compare(json.loads(out), pair["result"], pair["name"])
            self.assertEqual((status, err), (ss.exit_status_of(pair["result"]), ""), pair["name"])
        self.assertEqual(sum(1 for p in self.replay["pairs"] if p["result"]["scored"]), 8)

    def test_replay_scored_pairs_agree_with_the_vectors(self):
        rows = _vectors()
        n = 0
        for pair in self.replay["pairs"]:
            result = pair["result"]
            if not result["scored"]:
                continue
            order = json.loads(pair["order_text"])
            level = order["level"]
            grouped = {}
            for r in order["ratings"]:
                grouped.setdefault(r["identity"], []).append(r["category"])
            judges = [{"rank_within_order": self.data.seats[(i, level)].rank_within_order, "categories": cats}
                      for i, cats in grouped.items()]
            match = [row for row in rows if row["level"] == level and row["judges"] == judges]
            self.assertEqual(len(match), 1, pair["name"])
            (row,) = match
            self.assertEqual(row["expect"], "scored")
            self.assertLessEqual(abs(result["location"] - row["location"]), TOL, pair["name"])
            self.assertLessEqual(abs(result["se_engine"] - row["se_engine"]), TOL, pair["name"])
            self.assertLessEqual(abs(result["se_independence"] - row["se_reported"]), TOL, pair["name"])
            n += 1
        self.assertEqual(n, 8)

    def test_replay_covers_every_order_refusal_code(self):
        codes = {p["result"]["refusal"]["code"] for p in self.replay["pairs"] if not p["result"]["scored"]}
        want = {code for code, (kind, _t, _r) in sd.REFUSALS.items() if kind in ("order", "no_estimate")}
        want.discard("ORDER_UNREADABLE")
        want.discard("SEAT_RETIRED")    # only a pack that retires a seat refuses with it; tests/test_pack_lifecycle.py
        want.discard("RHO_CAL_MISSING")  # default-pack replay orders are one seat; tests/test_score_order_rho_cal.py
        self.assertEqual(codes, want)
        self.assertEqual(len(codes), 12)
        self.assertEqual(sum(1 for p in self.replay["pairs"] if not p["result"]["scored"]), 18)

    def test_replay_file_pins_equal_the_data_pins(self):
        self.assertEqual(list(self.replay), ["schema", "table_sha256", "step_values_sha256", "calibration_version",
                                             "pairs"])
        self.assertEqual(self.replay["schema"], "aim.deploy.seat_replay.v1")
        self.assertEqual(self.replay["table_sha256"], sd.TABLE_SHA256)
        self.assertEqual(self.replay["step_values_sha256"], sd.STEP_FILE_SHA256)
        self.assertEqual(self.replay["calibration_version"], self.data.calibration_version)
        for pair in self.replay["pairs"]:
            self.assertEqual(list(pair), ["name", "order_text", "result"])
            self.assertEqual(pair["result"]["calibration_version"], self.data.calibration_version)

    def test_replay_orders_equal_the_shipped_example_orders(self):
        by_name = {p["name"]: p for p in self.replay["pairs"]}
        names = [p["name"] for p in self.replay["pairs"]]
        self.assertEqual(names[:5], ["example_l%d" % level for level in sd.LEVELS])
        for level in sd.LEVELS:
            text = (TREE / "data" / "seat_orders" / ("order_l%d.json" % level)).read_text(encoding="utf-8")
            self.assertEqual(by_name["example_l%d" % level]["order_text"], text)
        r8 = by_name["rating_ids_l8"]["result"]
        e8 = by_name["example_l8"]["result"]
        for key in ("location", "se", "se_engine", "block_lines"):
            self.assertEqual(r8[key], e8[key], key)

    def test_replay_has_a_result_with_a_warning_and_one_without(self):
        by_name = {p["name"]: p["result"] for p in self.replay["pairs"]}
        cutoff = by_name["cutoff_judge_l12"]
        self.assertTrue(cutoff["scored"])
        self.assertEqual(len(cutoff["warnings"]), 1)
        (w,) = cutoff["warnings"]
        self.assertEqual(list(w), sorted(ss.WARNING_KEYS))
        self.assertEqual(w["code"], "NOT_PICKABLE_AFTER")
        self.assertEqual(w["identity"], cutoff["judges"][0]["identity"])
        self.assertTrue(by_name["example_l10"]["scored"])
        self.assertEqual(by_name["example_l10"]["warnings"], [])
        for name, result in by_name.items():
            if not result["scored"]:
                self.assertEqual(result["warnings"], [], name)


if __name__ == "__main__":
    unittest.main()
