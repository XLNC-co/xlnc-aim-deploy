"""Release 1 cut SE tests. Standard library unittest only; no network, model or key.

1. the shipped values and labels equal the certification's, as literal text (no float round trip);
2. the certification gate refuses on a missing file, a missing or different certification id, a different sha256, a different
   value, a different label, or a cut SE at a display-only level;
3. L8, L9 and L13 carry a display-only cut SE (display_cut_se, flagged display_only) and no claim: se(k) is None there and the
   ladder refuses those levels;
4. Mode 1 refuses cuts that did not pass the gate (no test-SE fallback), and decide_ladder re-runs the gate itself: a forged
   cuts object (right binding, one value changed) is refused there too;
4b. every key in the cut SE file is known: an unknown key anywhere refuses;
5. every output that uses the values carries the status beside each cut SE, the C2-T sentence once, no pin word, and the band
   label on a claim at L10, L11 or L12 (check_c2t).
"""
import copy
import dataclasses
import json
import math
import sys
import tempfile
import types
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))

from aim.deploy import cut_se as CSE          # noqa: E402
from aim.deploy import cuts_source as CS      # noqa: E402
from aim.deploy import ladder as LD           # noqa: E402
from aim.deploy import sequential_test as SQ  # noqa: E402

FILE = TREE / "data" / "cut_se_cert_r2.json"
# Literal text from the certification (r2 addendum section 3 and the r1 table): number text, status.
CERT_LADDER = {"10": ("9|10", "-1.33885829110746", "0.5879", "TENTATIVE"),
               "11": ("10|11", "-0.642123378365257", "0.4595", "TENTATIVE"),
               "12": ("11|12", "0.359633012707497", "0.3087", "EXPLORATORY")}
CERT_DISPLAY = {"8": ("7|8", "-2.33159005515219", "0.4822", "EXPLORATORY"),
                "9": ("8|9", "-1.65368823056762", "0.6288", "TENTATIVE"),
                "13": ("12|13", "1.80897145818697", "0.2831", "EXPLORATORY")}
CERT_ID = "item10_cut_se_cert_r2_2026-12-10"
SENTENCE = ("Cut SEs reproduced from sealed draws by Research; refits rerun on Dec 11 and byte-identical. Cut SE: combined SE of the cut (text bootstrap "
            "plus panel-composition jackknife), most likely conservative for the combined SE of (theta - cut); its size is "
            "imprecise. Mostly from one judge on the Oct 25 calibration panel. That judge is not in this "
            "release's judge pool, and its data is part of these numbers. Not a credential.")


def raw_json():
    """The file with every number kept as its literal text."""
    return json.loads(FILE.read_bytes().decode("utf-8"), parse_float=str, parse_int=str)


@dataclasses.dataclass
class Est:
    theta: object
    se_test: object
    se_widened: object
    finite: bool


STOP = SQ.OneSidedStopConfig.nominal_uncertified(SQ.MODE_FULL, look_every_n_steps=1, look_schedule_source="test",
                                                 min_reads=4, min_distinct_judges=3, max_reads=40)
READS = [LD.OpenRead(f"j{i % 3}", 2, None, f"item{i}") for i in range(1, 9)]


class ValuesAndLabels(unittest.TestCase):
    def test_ladder_values_and_labels_equal_the_certification_text(self):
        o = raw_json()
        for k, (boundary, cut, se, status) in CERT_LADDER.items():
            row = o["ladder"][k]
            self.assertEqual((row["boundary"], row["cut"], row["cut_se"], row["status"]), (boundary, cut, se, status))

    def test_display_rows_equal_the_certification_text_and_carry_only_a_display_cut_se(self):
        o = raw_json()
        for k, (boundary, cut, se, status) in CERT_DISPLAY.items():
            row = o["display_only"][k]
            self.assertEqual((row["boundary"], row["cut"], row["display_cut_se"], row["status"]), (boundary, cut, se, status))
            self.assertEqual(row["display_only"], True)
            self.assertEqual(sorted(row), ["boundary", "cut", "display_cut_se", "display_only", "status"])

    def test_certification_id_and_sha_values(self):
        o = raw_json()
        self.assertEqual(o["cert"]["id"], CERT_ID)
        self.assertEqual(o["cert"]["sha256"], "f3bba4800582dbf0ddda14093e1b66dda2c66cb9d9b388221eb6baa60e044422")
        self.assertEqual(o["cert"]["r1_sha256"], "98547fc9c458c51a7919a310896b1201cc3d74bda1af049715a3b0d2e58a3d85")
        self.assertEqual(o["cert"]["real_cuts_sha256"], "9688a39b33eb51f6a3d2fd2161080c4078ab85e0c231f37339d31f3b74b61b3b")
        self.assertEqual(o["cert"]["frame_sha256"], "775ed8c5f659817e7aab3bc87f0d578ea2cc1e6f29f0cf20f965c78109a6401f")
        self.assertEqual(o["cert"]["record_fit_sha256"], "23a2ee14fdd93a6e1db7aea269f5c384de9ea9a8050a9ced612daae6b8adce56")
        self.assertEqual(o["c2t_sentence"], SENTENCE)
        self.assertEqual(CSE.C2T_SENTENCE, SENTENCE)

    def test_loaded_cuts_have_the_certified_values(self):
        c = CSE.load_cut_se()
        self.assertEqual({k: c.se(k) for k in (10, 11, 12)}, {10: 0.5879, 11: 0.4595, 12: 0.3087})
        self.assertEqual({k: c.status(k) for k in (8, 9, 10, 11, 12, 13)},
                         {8: "EXPLORATORY", 9: "TENTATIVE", 10: "TENTATIVE", 11: "TENTATIVE", 12: "EXPLORATORY",
                          13: "EXPLORATORY"})
        self.assertTrue(CSE.cert_binding_ok(c))
        for k in (10, 11, 12):
            self.assertEqual(c.lower(k), float(CERT_LADDER[str(k)][1]))
        for k in (8, 9, 13):
            self.assertEqual(c.lower(k), float(CERT_DISPLAY[str(k)][1]))
            self.assertIsNone(c.se(k))
            self.assertEqual(c.display_cut_se(k), float(CERT_DISPLAY[str(k)][2]))

    def test_band_labels_are_the_weaker_bounding_cut(self):
        c = CSE.load_cut_se()
        self.assertEqual([CSE.band_label(c, k) for k in (10, 11, 12)], ["TENTATIVE", "EXPLORATORY", "EXPLORATORY"])


class CertificationGate(unittest.TestCase):
    def refuse(self, mutate, code):
        o = json.loads(FILE.read_bytes().decode("utf-8"))
        mutate(o)
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "cut_se_cert_r2.json"
            p.write_text(json.dumps(o), encoding="utf-8")
            with self.assertRaises(CSE.CutSeRefused) as cm:
                CSE.load_cut_se(p)
        self.assertEqual(cm.exception.code, code)

    def test_unchanged_copy_loads(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "cut_se_cert_r2.json"
            p.write_bytes(FILE.read_bytes())
            self.assertTrue(CSE.cert_binding_ok(CSE.load_cut_se(p)))

    def test_missing_file_refuses(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(CSE.CutSeRefused) as cm:
                CSE.load_cut_se(Path(d) / "absent.json")
        self.assertEqual(cm.exception.code, CSE.CUT_SE_FILE_MISSING)

    def test_missing_certification_id_refuses(self):
        self.refuse(lambda o: o["cert"].pop("id"), CSE.CUT_SE_CERT_ID_MISSING)
        self.refuse(lambda o: o.pop("cert"), CSE.CUT_SE_CERT_ID_MISSING)
        self.refuse(lambda o: o["cert"].update(id=""), CSE.CUT_SE_CERT_ID_MISSING)

    def test_different_certification_id_refuses(self):
        self.refuse(lambda o: o["cert"].update(id="item10_cut_se_cert_2026-12-10"), CSE.CUT_SE_CERT_ID_MISMATCH)
        self.refuse(lambda o: o["cert"].update(id=CERT_ID + "x"), CSE.CUT_SE_CERT_ID_MISMATCH)

    def test_different_sha_refuses(self):
        for key in ("sha256", "r1_sha256", "real_cuts_sha256", "frame_sha256", "record_fit_sha256"):
            self.refuse(lambda o, key=key: o["cert"].update({key: "0" * 64}), CSE.CUT_SE_CERT_SHA_MISMATCH)
            self.refuse(lambda o, key=key: o["cert"].update({key: o["cert"][key][:8]}), CSE.CUT_SE_CERT_SHA_MISMATCH)
            self.refuse(lambda o, key=key: o["cert"].pop(key), CSE.CUT_SE_CERT_SHA_MISMATCH)

    def test_different_value_refuses(self):
        self.refuse(lambda o: o["ladder"]["10"].update(cut_se=0.5880), CSE.CUT_SE_VALUE_MISMATCH)
        self.refuse(lambda o: o["ladder"]["11"].update(cut_se=0.4596), CSE.CUT_SE_VALUE_MISMATCH)
        self.refuse(lambda o: o["ladder"]["12"].update(cut_se=0.3088), CSE.CUT_SE_VALUE_MISMATCH)
        self.refuse(lambda o: o["ladder"]["12"].update(cut=0.36), CSE.CUT_SE_VALUE_MISMATCH)
        self.refuse(lambda o: o["display_only"]["13"].update(cut=1.81), CSE.CUT_SE_VALUE_MISMATCH)
        self.refuse(lambda o: o["display_only"]["13"].update(display_cut_se=0.3), CSE.CUT_SE_VALUE_MISMATCH)
        self.refuse(lambda o: o["display_only"]["8"].pop("display_cut_se"), CSE.CUT_SE_VALUE_MISMATCH)
        self.refuse(lambda o: o["ladder"].pop("11"), CSE.CUT_SE_VALUE_MISMATCH)

    def test_different_label_refuses(self):
        self.refuse(lambda o: o["ladder"]["12"].update(status="TENTATIVE"), CSE.CUT_SE_LABEL_MISMATCH)
        self.refuse(lambda o: o["ladder"]["10"].update(status="EXPLORATORY"), CSE.CUT_SE_LABEL_MISMATCH)
        self.refuse(lambda o: o["ladder"]["11"].update(status="FINAL"), CSE.CUT_SE_LABEL_MISMATCH)
        self.refuse(lambda o: o["display_only"]["9"].update(status="EXPLORATORY"), CSE.CUT_SE_LABEL_MISMATCH)
        self.refuse(lambda o: o.update(c2t_sentence=SENTENCE.replace("most likely ", "")), CSE.CUT_SE_LABEL_MISMATCH)
        self.refuse(lambda o: o.update(pack_wording="Cuts certified."), CSE.CUT_SE_LABEL_MISMATCH)

    def test_a_cut_se_at_a_display_only_level_refuses(self):
        for k in ("8", "9", "13"):
            self.refuse(lambda o, k=k: o["display_only"][k].update(cut_se=0.3), CSE.CUT_SE_DISPLAY_ONLY_CLAIM)
            self.refuse(lambda o, k=k: o["display_only"][k].update(se_cut=0.3), CSE.CUT_SE_DISPLAY_ONLY_CLAIM)

    def test_a_display_row_must_stay_flagged_display_only(self):
        for k in ("8", "9", "13"):
            self.refuse(lambda o, k=k: o["display_only"][k].update(display_only=False), CSE.CUT_SE_DISPLAY_ONLY_CLAIM)
            self.refuse(lambda o, k=k: o["display_only"][k].pop("display_only"), CSE.CUT_SE_DISPLAY_ONLY_CLAIM)

    def test_display_only_note_is_checked(self):
        self.refuse(lambda o: o.update(display_only_note="L8, L9 and L13 cut SEs may be used."), CSE.CUT_SE_LABEL_MISMATCH)

    def test_not_json_refuses(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.json"
            p.write_text("not json", encoding="utf-8")
            with self.assertRaises(CSE.CutSeRefused) as cm:
                CSE.load_cut_se(p)
        self.assertEqual(cm.exception.code, CSE.CUT_SE_FILE_SHAPE)


class UnknownKeys(unittest.TestCase):
    """The file gate refuses an extra key anywhere: top level, cert block, ladder rows and display rows."""
    def refuse_unknown(self, mutate):
        o = json.loads(FILE.read_bytes().decode("utf-8"))
        mutate(o)
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "cut_se_cert_r2.json"
            p.write_text(json.dumps(o), encoding="utf-8")
            with self.assertRaises(CSE.CutSeRefused) as cm:
                CSE.load_cut_se(p)
        self.assertEqual(cm.exception.code, CSE.CUT_SE_UNKNOWN_KEY)
        return cm.exception

    def test_an_unknown_key_in_each_ladder_row_refuses(self):
        for k in ("10", "11", "12"):
            for key in ("note", "se_cut", "extra"):
                e = self.refuse_unknown(lambda o, k=k, key=key: o["ladder"][k].update({key: 1}))
                self.assertIn(key, e.detail)

    def test_an_unknown_key_in_each_display_row_refuses(self):
        for k in ("8", "9", "13"):
            self.refuse_unknown(lambda o, k=k: o["display_only"][k].update(note="x"))

    def test_an_unknown_key_in_the_cert_block_or_top_level_refuses(self):
        self.refuse_unknown(lambda o: o["cert"].update(extra="x"))
        self.refuse_unknown(lambda o: o.update(extra="x"))

    def test_a_changed_number_still_refuses_and_the_shipped_value_stands(self):
        o = json.loads(FILE.read_bytes().decode("utf-8"))
        o["ladder"]["10"]["cut_se"] = 0.05
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "cut_se_cert_r2.json"
            p.write_text(json.dumps(o), encoding="utf-8")
            with self.assertRaises(CSE.CutSeRefused):
                CSE.load_cut_se(p)
        self.assertEqual(CSE.load_cut_se().se(10), 0.5879)


class DisplayOnlyLevelsMakeNoClaim(unittest.TestCase):
    def test_no_usable_cut_se_at_l8_l9_l13(self):
        c = CSE.load_cut_se()
        for k in (8, 9, 13):
            self.assertIsNone(c.se(k))
        rows = {r["order"]: r for r in c.export_rows()}
        for k in (8, 9, 13):
            self.assertIsNone(rows[k]["cut_se"])
            self.assertTrue(rows[k]["display_only"])
            self.assertEqual(rows[k]["display_cut_se"], float(CERT_DISPLAY[str(k)][2]))
        for k in (10, 11, 12):
            self.assertIsNotNone(rows[k]["cut_se"])
            self.assertFalse(rows[k]["display_only"])
            self.assertIsNone(rows[k]["display_cut_se"])

    def test_the_ladder_refuses_a_display_only_level(self):
        c = CSE.load_cut_se()
        for ladder in ((8,), (9, 10), (12, 13), (8, 9, 10, 11, 12, 13)):
            with self.assertRaises(LD.LadderError) as cm:
                LD.require_cuts(c, ladder)
            self.assertEqual(cm.exception.code, LD.CUT_SE_REQUIRED)
            with self.assertRaises(LD.LadderError) as cm2:
                LD.decide_ladder(ladder, c, READS, STOP, Est(0.0, 0.2, 0.3, True))
            self.assertEqual(cm2.exception.code, LD.CUT_SE_REQUIRED)

    def test_a_ladder_record_has_rows_for_l10_to_l12_only(self):
        c = CSE.load_cut_se()
        _, rec = LD.decide_ladder((10, 11, 12), c, READS, STOP, Est(5.0, 0.2, 0.3, True))
        self.assertEqual([r["level"] for r in rec["per_cut"]], [10, 11, 12])
        self.assertEqual([r["level"] for r in rec["per_level"]], [10, 11, 12])


class DecideLadderChecksTheCertification(unittest.TestCase):
    """decide_ladder runs the certification gate itself. Every forged object below is refused with CUT_SE_CERT_REQUIRED and no
    record is made. Before this change decide_ladder accepted the first one and wrote its cut SE into the record."""
    def call(self, cuts, ladder=(10, 11, 12)):
        return LD.decide_ladder(ladder, cuts, READS, STOP, Est(0.0, 0.2, 0.3, True))

    def refused(self, cuts):
        with self.assertRaises(LD.LadderError) as cm:
            self.call(cuts)
        self.assertEqual(cm.exception.code, LD.CUT_SE_CERT_REQUIRED)
        return cm.exception

    def test_the_certified_cuts_still_pass(self):
        decision, rec = self.call(CSE.load_cut_se())
        self.assertEqual(rec["cut_se_cert"], CSE.cert_binding())

    def test_a_forged_cut_se_with_the_right_binding_is_refused(self):
        c = CSE.load_cut_se()
        forged = dataclasses.replace(c, cut_se={10: 0.05, 11: 0.4595, 12: 0.3087})
        self.assertTrue(CSE.cert_binding_ok(forged))           # the binding alone cannot tell: the values must be checked
        e = self.refused(forged)
        self.assertIn("L10", e.detail)

    def test_a_forged_cut_value_or_status_is_refused(self):
        c = CSE.load_cut_se()
        self.refused(dataclasses.replace(c, lower_cuts={**c.lower_cuts, 10: -1.2}))
        sb = dict(c.status_basis)
        sb[12] = (sb[12][0], "TENTATIVE", sb[12][2])
        self.refused(dataclasses.replace(c, status_basis=sb))

    def test_a_forged_display_level_is_refused(self):
        c = CSE.load_cut_se()
        self.refused(dataclasses.replace(c, cut_se={**c.cut_se, 9: 0.3}))
        self.refused(dataclasses.replace(c, display_se={**c.display_se, 8: 0.1}))
        self.refused(dataclasses.replace(c, display_se=None))

    def test_a_forged_scope_label_is_refused(self):
        self.refused(dataclasses.replace(CSE.load_cut_se(), c6_scope_label="Certified."))

    def test_no_binding_or_a_wrong_binding_is_refused(self):
        c = CSE.load_cut_se()
        self.refused(dataclasses.replace(c, cut_se_cert=None))
        self.refused(dataclasses.replace(c, cut_se_cert=dict(CSE.cert_binding(), cert_sha256="1" * 64)))

    def test_hand_built_and_look_alike_objects_are_refused(self):
        c = CSE.load_cut_se()
        syn = CS.CertifiedCuts(lower_cuts=dict(c.lower_cuts), cut_se={10: .5879, 11: .4595, 12: .3087},
                               status_basis=dict(c.status_basis), c6_scope_label=c.c6_scope_label,
                               file_sha256="0" * 64, cert_sha256=())
        self.refused(syn)
        like = types.SimpleNamespace(**{f.name: getattr(c, f.name) for f in dataclasses.fields(c)})
        like.se, like.lower, like.status, like.order_of = c.se, c.lower, c.status, c.order_of
        self.refused(like)

    def test_forged_cuts_are_refused_in_the_other_entry_points_too(self):
        c = CSE.load_cut_se()
        forged = dataclasses.replace(c, cut_se={10: 0.05, 11: 0.4595, 12: 0.3087})
        with self.assertRaises(LD.LadderError) as cm:
            LD.require_cuts(forged, (10, 11, 12))
        self.assertEqual(cm.exception.code, LD.CUT_SE_CERT_REQUIRED)
        with self.assertRaises(LD.LadderError) as cm:
            LD.run_between((10, 11, 12), forged, STOP, level=10, next_item=lambda lv, r: None,
                           read_one=lambda i: None, estimator=lambda k, r: None)
        self.assertEqual(cm.exception.code, LD.CUT_SE_CERT_REQUIRED)

    def test_the_gate_reports_why(self):
        self.assertIsNone(CSE.cuts_not_certified(CSE.load_cut_se()))
        self.assertIn("not the object", CSE.cuts_not_certified(object()))


class ModeOneRefusesWithoutTheCertifiedFile(unittest.TestCase):
    def call(self, cuts):
        return LD.run_between((10, 11, 12), cuts, STOP, level=10, next_item=lambda lv, r: None,
                              read_one=lambda i: None, estimator=lambda k, r: None)

    def test_synthetic_or_test_cut_ses_are_refused(self):
        syn = CS.CertifiedCuts(lower_cuts={8: -2.0, 9: -1.5, 10: -1.0, 11: -0.5, 12: 0.0, 13: 0.5},
                               cut_se={8: .5, 9: .5, 10: .5, 11: .4, 12: .3, 13: .3},
                               status_basis={k: CS.CUT_STATUS_BASIS[k] for k in CS.CUT_ORDERS}, c6_scope_label="synthetic",
                               file_sha256="0" * 64, cert_sha256=())
        with self.assertRaises(LD.LadderError) as cm:
            self.call(syn)
        self.assertEqual(cm.exception.code, LD.CUT_SE_CERT_REQUIRED)

    def test_cuts_with_a_forged_binding_are_refused(self):
        c = CSE.load_cut_se()
        for bad in ({}, dict(CSE.cert_binding(), cert_id="other"), dict(CSE.cert_binding(), cert_sha256="1" * 64)):
            forged = dataclasses.replace(c, cut_se_cert=bad)
            with self.assertRaises(LD.LadderError) as cm:
                self.call(forged)
            self.assertEqual(cm.exception.code, LD.CUT_SE_CERT_REQUIRED)

    def test_no_cuts_is_refused(self):
        with self.assertRaises(LD.LadderError) as cm:
            self.call(None)
        self.assertEqual(cm.exception.code, LD.CUTS_REQUIRED)

    def test_certified_cuts_pass_the_gate_and_the_mode1_hold_still_applies(self):
        c = CSE.load_cut_se()
        LD.require_cuts(c, (10, 11, 12))
        with self.assertRaises(LD.LadderError) as cm:
            self.call(c)
        self.assertEqual(cm.exception.code, LD.MODE1_HELD)


class LabelsInEveryOutput(unittest.TestCase):
    THETAS = {"far_below": -3.0, "mid": -0.7, "just_under_l10": -1.2, "clears_all": 5.0}

    def records(self):
        c = CSE.load_cut_se()
        for name, theta in self.THETAS.items():
            yield name, LD.decide_ladder((10, 11, 12), c, READS, STOP, Est(theta, 0.2, 0.3, True))[1]

    def test_combined_se_uses_the_certified_cut_se(self):
        for _, rec in self.records():
            for row in rec["per_cut"]:
                want = math.sqrt(0.2 ** 2 + CSE.LADDER_ROWS[row["level"]][2] ** 2)
                self.assertAlmostEqual(row["se_combined"], want, places=12)
                self.assertEqual(row["cut_se"], CSE.LADDER_ROWS[row["level"]][2])

    def test_every_ladder_record_passes_c2t(self):
        for name, rec in self.records():
            self.assertEqual(CSE.check_c2t(rec), [], name)
            self.assertEqual(rec["cut_se_cert"], CSE.cert_binding())

    def test_claims_carry_the_band_label_on_the_claim(self):
        seen = set()
        for _, rec in self.records():
            for row in rec["per_cut"]:
                self.assertEqual(row["claim_label"], {10: "TENTATIVE", 11: "EXPLORATORY", 12: "EXPLORATORY"}[row["level"]])
                self.assertEqual(row["cut_status"], CSE.LADDER_ROWS[row["level"]][3])
                seen.add((row["level"], row["claim"]))
            if rec["highest_cleared_level"] is not None:
                self.assertEqual(rec["highest_cleared_label"],
                                 "TENTATIVE" if rec["highest_cleared_level"] == 10 else "EXPLORATORY")
        self.assertIn((12, "ABOVE"), seen)
        self.assertIn((10, "NOT_SHOWN"), seen)

    def test_export_record_and_text_table_pass_c2t(self):
        c = CSE.load_cut_se()
        self.assertEqual(CSE.check_c2t(CSE.export_record(c)), [])
        self.assertEqual(CSE.check_c2t(CSE.render_table(c)), [])

    def test_no_output_calls_a_label_final_or_a_cut_a_pin(self):
        c = CSE.load_cut_se()
        text = CSE.render_table(c) + json.dumps(CSE.export_record(c)) + FILE.read_text(encoding="utf-8")
        low = text.lower()
        for word in ("final", "certified", "cuts certified"):
            self.assertNotIn(word, low)
        self.assertEqual(CSE.check_c2t(CSE.render_table(c)), [])

    def test_c2t_catches_each_failure(self):
        c = CSE.load_cut_se()
        _, rec = LD.decide_ladder((10, 11, 12), c, READS, STOP, Est(5.0, 0.2, 0.3, True))
        def bad(mut):
            r = copy.deepcopy(rec)
            mut(r)
            return CSE.check_c2t(r)
        self.assertTrue(any(p.startswith("b") for p in bad(lambda r: r.pop("cut_se_note"))))
        self.assertTrue(any(p.startswith("b") for p in bad(lambda r: r.update(extra=SENTENCE))))
        self.assertTrue(any(p.startswith("c") for p in bad(lambda r: r.update(note="this cut is a pin"))))
        self.assertTrue(any(p.startswith("a") for p in bad(lambda r: r["per_cut"][0].pop("cut_status"))))
        self.assertTrue(any(p.startswith("a") for p in bad(lambda r: r["per_cut"][2].update(cut_status="TENTATIVE"))))
        self.assertTrue(any(p.startswith("d") for p in bad(lambda r: r["per_cut"][2].update(claim_label="TENTATIVE"))))
        self.assertTrue(any(p.startswith("d") for p in bad(lambda r: r["per_cut"][1].pop("claim_label"))))
        self.assertTrue(any(p.startswith("d") for p in bad(lambda r: r.update(highest_cleared_label="TENTATIVE"))))
        self.assertTrue(CSE.check_c2t(CSE.render_table(c).replace("cut SE 0.5879  status TENTATIVE", "cut SE 0.5879  status ")))
        # display levels: the display cut SE needs its status beside it, and it is never a usable cut SE
        exp = CSE.export_record(c)
        self.assertEqual(CSE.check_c2t(exp), [])

        def bad_exp(mut):
            e = copy.deepcopy(exp)
            mut(e)
            return CSE.check_c2t(e)
        self.assertTrue(any(p.startswith("a") for p in bad_exp(lambda e: e["rows"][0].pop("status"))))
        self.assertTrue(any(p.startswith("a") for p in bad_exp(lambda e: e["rows"][1].update(status="EXPLORATORY"))))
        self.assertTrue(any(p.startswith("a") for p in bad_exp(lambda e: e["rows"][0].update(cut_se=0.4822))))
        self.assertTrue(any(p.startswith("a") for p in bad_exp(lambda e: e["rows"][0].update(display_only=False))))
        self.assertTrue(CSE.check_c2t(CSE.render_table(c).replace("cut SE 0.4822 (display only)  status EXPLORATORY",
                                                                  "cut SE 0.4822 (display only)  status ")))


if __name__ == "__main__":
    unittest.main()
