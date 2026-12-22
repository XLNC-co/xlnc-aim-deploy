"""Tests of the guarded severity update of the packs command: the closed form, the drift guard, the prior weight, the
linked frame, FIXED_ROW seats and the MCpk order, with fixed inputs. Standard library unittest only (numpy for the
order check, as the picker needs); no network, no clock, no key."""
import json
import math
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))

from aim.deploy import pack_index as PI      # noqa: E402
from aim.deploy import pack_tools as PT      # noqa: E402
from aim.deploy import seat_data as sd       # noqa: E402

PRIOR = "cal_2027_01_l8l12"
SEAT = ("amazon-ergo-1-0", 8)


def _copy_tree(dst: Path) -> Path:
    for name in ("aim", "data", "packs", "tools"):
        shutil.copytree(TREE / name, dst / name, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(TREE / "ui" / "severity_table", dst / "ui" / "severity_table")
    (dst / "tests").mkdir()
    shutil.copy2(TREE / "tests" / "seat_replay.json", dst / "tests" / "seat_replay.json")
    replay_dir = TREE / "tests" / "replay"
    if replay_dir.is_dir():
        shutil.copytree(replay_dir, dst / "tests" / "replay")
    return dst


def _estimates(path: Path, data, rows, frame=None) -> Path:
    doc = {"schema": PT.ESTIMATES_SCHEMA,
           "frame": frame or {"step_values_sha256": data.step_values_sha256, "release_label": data.release_label},
           "estimates": rows}
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


class PosteriorTests(unittest.TestCase):

    def test_closed_form(self):
        for b0, se0, b1, se1, a0 in ((-0.8621, 0.41913, -0.70, 0.30, 1.0), (1.0, 0.5, 1.2, 0.25, 0.5),
                                     (-2.0, 0.1, -2.3, 2.0, 1.0), (0.0, 1.0, 0.49, 1.0, 0.25)):
            got = PT.posterior(b0, se0, b1, se1, a0=a0)
            w0, w1 = a0 / se0 ** 2, 1 / se1 ** 2
            self.assertEqual(got["method"], "pooled")
            self.assertLessEqual(abs(got["se"] - 1 / math.sqrt(w0 + w1)), 1e-12)
            self.assertLessEqual(abs(got["severity"] - (w0 * b0 + w1 * b1) / (w0 + w1)), 1e-12)
            self.assertLess(got["se"], min(se0 / math.sqrt(a0), se1))

    def test_the_worked_example_of_the_design(self):
        data = sd.load_seat_data(pack_id=PRIOR)
        seat = data.seats[SEAT]
        self.assertLessEqual(abs(seat.severity_se - 0.41913), 5e-6)
        got = PT.posterior(seat.severity, seat.severity_se, seat.severity + 0.1, 0.30)
        self.assertLessEqual(abs(1 / seat.severity_se ** 2 - 5.692), 5e-4)
        self.assertLessEqual(abs(1 / 0.30 ** 2 - 11.111), 5e-4)
        self.assertEqual(round(got["se"], 4), 0.2439)
        self.assertEqual(round(100 * (1 - got["se"] / seat.severity_se), 1), 41.8)

    def test_drift_of_half_a_logit_or_more_replaces(self):
        for delta in (0.5, 0.75, -0.5, -3.0):
            got = PT.posterior(-1.0, 0.4, -1.0 + delta, 0.3)
            self.assertEqual(got, {"severity": -1.0 + delta, "se": 0.3, "method": "replaced"})
        self.assertEqual(PT.posterior(-1.0, 0.4, -1.0 + 0.4999, 0.3)["method"], "pooled")

    def test_prior_weight_and_bad_values_are_refused(self):
        for a0 in (0.0, -0.1, 1.0001, float("nan")):
            with self.assertRaises(PT.PackToolError):
                PT.posterior(0.0, 0.4, 0.1, 0.3, a0=a0)
        for args in ((0.0, 0.0, 0.1, 0.3), (0.0, 0.4, 0.1, -0.3), (float("inf"), 0.4, 0.1, 0.3), (True, 0.4, 0.1, 0.3)):
            with self.assertRaises(PT.PackToolError):
                PT.posterior(*args)
        self.assertEqual(PT.posterior(0.0, 0.4, 0.1, 0.3, a0=1)["method"], "pooled")
        weak = PT.posterior(0.0, 0.4, 0.4, 0.4, a0=0.25)
        self.assertLessEqual(abs(weak["severity"] - 0.32), 1e-12)


class UpdateTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = _copy_tree(Path(cls.tmp.name) / "tree")
        cls.data = sd.load_seat_data(cls.root, pack_id=PRIOR)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def _update(self, pack_id, **kw):
        kw.setdefault("label", "Cal-2027.0x")
        kw.setdefault("created", "2027-01-15")
        return PT.build_update(self.root, prior=PRIOR, pack_id=pack_id, **kw)

    def test_a_frame_mismatch_is_refused(self):
        for frame in ({"step_values_sha256": "0" * 64, "release_label": self.data.release_label},
                      {"step_values_sha256": self.data.step_values_sha256, "release_label": "Oct 25"}, {}):
            path = _estimates(self.root / "f.json", self.data,
                              [{"identity": SEAT[0], "level": SEAT[1], "severity": -0.8, "se": 0.3}], frame or None)
            if not frame:
                doc = json.loads(path.read_text())
                doc["frame"] = {}
                path.write_text(json.dumps(doc))
            with self.assertRaises(PT.PackToolError) as caught:
                self._update("frame-x", estimates_path=path)
            self.assertEqual(caught.exception.code, "FRAME_MISMATCH")
            self.assertFalse((self.root / "packs" / "frame-x").exists())

    def test_a_fixed_row_seat_is_refused(self):
        fixed = sorted(k for k, s in self.data.seats.items() if s.role == "FIXED_ROW")[0]
        path = _estimates(self.root / "x.json", self.data,
                          [{"identity": fixed[0], "level": fixed[1], "severity": -1.0, "se": 0.3}])
        with self.assertRaises(PT.PackToolError) as caught:
            self._update("fixed-x", estimates_path=path)
        self.assertEqual(caught.exception.code, "FIXED_ROW_NOT_UPDATED")

    def test_unknown_twice_and_unseated_estimates_are_refused(self):
        cases = [[{"identity": "nobody", "level": 10, "severity": 0.0, "se": 0.3}],
                 [{"identity": SEAT[0], "level": SEAT[1], "severity": 0.0, "se": 0.3}] * 2,
                 [{"identity": SEAT[0], "level": SEAT[1], "severity": 0.0}], []]
        cases += [[{"identity": k[0], "level": k[1], "severity": 0.0, "se": 0.3}] for k, s in self.data.seats.items()
                  if s.severity_se is None and s.role != "FIXED_ROW"]
        for rows in cases:
            path = _estimates(self.root / "u.json", self.data, rows)
            with self.assertRaises(PT.PackToolError) as caught:
                self._update("bad-x", estimates_path=path)
            self.assertEqual(caught.exception.code, "ESTIMATES_INVALID", rows)

    def test_update_writes_the_posterior_and_records_every_seat(self):
        seat = self.data.seats[SEAT]
        far = self.data.seats[("amazon-ergo-1-0", 10)]
        path = _estimates(self.root / "e.json", self.data, [
            {"identity": SEAT[0], "level": SEAT[1], "severity": seat.severity + 0.1, "se": 0.30},
            {"identity": far.identity, "level": far.level, "severity": far.severity + 0.6, "se": 0.25}])
        summary = self._update("upd-a", estimates_path=path, a0=0.8)
        self.assertEqual((summary["update_method"], summary["seats_updated"], summary["release_no"]),
                         ("bayes_severity_update", 2, 3))
        draft = json.loads((self.root / "packs" / "upd-a" / "MANIFEST.json").read_text())
        bayes = draft["bayes_update"]
        self.assertEqual((bayes["a0"], bayes["drift_limit_logit"]), (0.8, 0.5))
        self.assertEqual([s["method"] for s in bayes["seats"]], ["pooled", "replaced"])
        want = PT.posterior(seat.severity, seat.severity_se, seat.severity + 0.1, 0.30, a0=0.8)
        self.assertLessEqual(abs(bayes["seats"][0]["se"] - want["se"]), 1e-12)
        self.assertEqual(draft["files"]["step_values"], json.loads(
            (self.root / "packs" / PRIOR / "MANIFEST.json").read_text())["files"]["step_values"])
        self.assertEqual((draft["calibration_version_format"], draft["parent_pack_id"]), ("2", PRIOR))
        self.assertTrue(draft["single_family"] and draft["not_external_validity"])
        table = json.loads((self.root / draft["files"]["table"]["path"]).read_text())
        rel = [r for r in table["calibrations"]["releases"] if r["release_no"] == 3][0]
        row = [r for r in rel["rows"] if (r["identity"], r["order"]) == SEAT][0]
        self.assertLessEqual(abs(row["severity_logit"] - want["severity"]), 1e-12)
        self.assertEqual(row["severity_logit"], row["cal_2027_01_estimate_logit"])
        self.assertEqual({r["c7"] for r in rel["rows"]}, {r["c7"] for r in table["calibrations"]["releases"][1]["rows"]})
        # the prior release is in the new table unchanged
        prior_table = json.loads((self.root / "ui" / "severity_table" / "PUBLISHED_SEVERITY_TABLE.json").read_text())
        self.assertEqual(table["calibrations"]["releases"][:2], prior_table["calibrations"]["releases"])
        shutil.rmtree(self.root / "packs" / "upd-a")

    def test_new_mcpk_values_reorder_the_level_and_the_pack(self):
        top = sorted((s for s in self.data.seats.values() if s.level == 12 and s.role != "FIXED_ROW"
                      and s.severity_se is not None), key=lambda s: s.rank_within_order)[-1]
        path = _estimates(self.root / "m.json", self.data, [
            {"identity": top.identity, "level": 12, "severity": top.severity, "se": top.severity_se,
             "mcpk": 0.0, "mcpk_se": 0.01}])
        self._update("upd-m", estimates_path=path)
        PT.ingest(self.root, self.root / "packs" / "upd-m")
        data = sd.load_seat_data(self.root, pack_id="upd-m")
        self.assertEqual(data.seats[(top.identity, 12)].rank_within_order, 1)
        self.assertEqual(PT.verify(self.root, "upd-m"), {"upd-m": []})
        pack = json.loads((self.root / "packs" / "upd-m" / "PACK.json").read_text())
        self.assertEqual(pack["judge_pool"]["12"][0], top.identity)
        self.assertNotEqual(data.calibration_version, self.data.calibration_version)

    def test_rank_rebuild_reproduces_the_published_ranks(self):
        table = json.loads((self.root / "ui" / "severity_table" / "PUBLISHED_SEVERITY_TABLE.json").read_text())
        rows = table["calibrations"]["releases"][1]["rows"]
        want = [(r["rank_within_order"], r["rank_after_hosting_cutoffs"]) for r in rows]
        PT._rank_rows(rows, sd.LEVELS)
        self.assertEqual([(r["rank_within_order"], r["rank_after_hosting_cutoffs"]) for r in rows], want)
        pack = json.loads(PI.read_pack_file(self.root, PI.load_chain(self.root, PRIOR)[2], "pack"))
        before = json.dumps(pack, sort_keys=True)
        PT._pack_order(pack, rows, sd.LEVELS)
        self.assertEqual(json.dumps(pack, sort_keys=True), before)

    def test_arguments_are_checked_before_anything_is_written(self):
        for kw in ({"pack_id": "Bad Id"}, {"pack_id": "ok-id", "created": "Jan 15"},
                   {"pack_id": "ok-id", "label": "/abs"}, {"pack_id": "ok-id"},
                   {"pack_id": PRIOR, "deprecate": ["qwen-4-max"]},
                   {"pack_id": "ok-id", "retire": ["qwen-4-max"]},
                   {"pack_id": "ok-id", "retire": ["nobody@2027-01-01T00:00:00Z"]},
                   {"pack_id": "ok-id", "deprecate": ["qwen-4-max"], "reason": "cost 5 USD"}):
            with self.assertRaises(PT.PackToolError, msg=str(kw)):
                self._update(**kw)
            self.assertFalse((self.root / "packs" / "ok-id").exists())


if __name__ == "__main__":
    unittest.main()
