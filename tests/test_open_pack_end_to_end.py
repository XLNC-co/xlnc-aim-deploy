"""The open pack, end to end, offline. Standard library unittest only; no network, no keys. Run from the tree root:
python3 -B -m unittest discover -s tests

What it checks: the shipped pack lists three judges and min_seated_per_order is 1. At each level the pool_seating tool seats judges from
fixture routes and a fixture provider listing, and the Mode 1 ladder runs on fixture reads from the seated judges. The panel offset hold is lifted
in memory only (as in test_ladder_public_output_c4.py); the file keeps it False, so no Mode 1 result leaves the open code as shipped.
What happens at each level: L10 seats the pair mistral + glm and makes an L10 claim. L11 seats one judge (mistral alone; the other L11 pool
member may not sit with it) and makes an L11 claim on that one judge: min_seated_per_order is 1, so one judge seats, and the shipped stop config (data/stop_config/open_pack_r1.json, loaded from disk) has min_distinct_judges 1, so the stopping test looks. L12 lists no judge and stops with
ORDER_PAUSED_AWAITING_JUDGES (pause POOL_INVALID, rc 3). The tests state what happens; they add no claim cap.
"""
import dataclasses
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))

from aim.deploy import cut_se as CSE            # noqa: E402
from aim.deploy import ladder as LD             # noqa: E402
from aim.deploy import pool_pack as PP          # noqa: E402
from aim.deploy import sequential_test as SQ    # noqa: E402

PACK_PATH = TREE / "packs" / "rc-frozen-20261025-l8l12" / "RC_FROZEN_20261025_L8L12.json"
RUN_END = "2026-12-13T16:00:00+00:00"
M, G, D17 = "mistral-small-3-2-24b-instruct", "z-ai-glm-5-3-flash", "deepseek-v4-1-flash-1017"
CUTS = CSE.load_cut_se()


@dataclasses.dataclass
class Est:
    theta: object
    se_test: object
    se_widened: object
    finite: bool


def claim_run(level, seated):
    """Run the ladder on 40 fixture reads from the seated judges, with a theta that clears the cut of `level` and not the next one."""
    stop = LD.open_pack_stop_config(SQ.MODE_FULL)       # the shipped file, loaded from disk

    def thr(k):
        return float(CUTS.lower(k)) + 2.55 * (0.2 ** 2 + float(CUTS.se(k)) ** 2) ** 0.5
    theta = (thr(level) + thr(level + 1)) / 2
    n = {"i": 0}

    def nxt(lv, reads):
        n["i"] += 1
        return "item%d" % n["i"] if n["i"] <= 40 else None

    def read_one(item):
        return LD.OpenRead(seated[int(item[4:]) % len(seated)], 2, None, item)
    with mock.patch.object(LD, "HOLD_FIX_LANDED", True):
        out = LD.run_between((10, 11, 12), CUTS, stop, level=level, next_item=nxt, read_one=read_one,
                             estimator=lambda lv, reads: Est(theta, 0.2, 0.3, True))
    return out["ladder"]["highest_cleared_level"]


class OpenPackEndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory()
        d = Path(cls.dir.name)
        ids = sorted({j for v in PP.load_pack(PACK_PATH)["judge_pool"].values() for j in v})
        routes = {j: {"provider": "hosted", "model_id": j, "removes_at": None} for j in ids}
        (d / "routes.json").write_text(json.dumps({"schema": "aim.deploy.pool_failover_judge_routes.v1", "routes": routes}))
        (d / "listing.json").write_text(json.dumps({"data": [{"id": j} for j in ids]}))
        cls.d = d

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def seat(self, level, seats):
        cmd = [sys.executable, "-B", "-m", "aim.deploy.tools.pool_seating", "--pack", str(PACK_PATH),
               "--routes", str(self.d / "routes.json"), "--listing", str(self.d / "listing.json"),
               "--levels", str(level), "--run-end", RUN_END, "--seats", str(seats)]
        r = subprocess.run(cmd, cwd=str(TREE), capture_output=True, text=True)
        return r.returncode, json.loads(r.stdout)

    def test_min_seated_per_order_is_one_in_the_pack(self):
        self.assertEqual(PP.load_pack(PACK_PATH)["pool_seating"]["seat_rules"]["min_seated_per_order"], 1)

    def test_l10_seats_mistral_and_glm_and_makes_a_claim(self):
        rc, doc = self.seat(10, 2)
        st = doc["order_status"]["10"]
        self.assertEqual((rc, st["status"], st["seated"]), (0, "ORDER_OK", [M, G]))
        self.assertEqual(claim_run(10, st["seated"]), 10)

    def test_l10_with_one_seat_seats_mistral(self):
        rc, doc = self.seat(10, 1)
        self.assertEqual((rc, doc["order_status"]["10"]["seated"]), (0, [M]))

    def test_l11_seats_mistral_alone_and_makes_a_claim(self):
        # the only other L11 pool member, deepseek-v4-1-flash-1017, is a pair whose dependence is unknown with mistral: never seated together
        for seats in (1, 2):
            rc, doc = self.seat(11, seats)
            st = doc["order_status"]["11"]
            self.assertEqual((rc, st["status"], st["seated"]), (0, "ORDER_OK", [M]), seats)
            self.assertEqual(claim_run(11, st["seated"]), 11, seats)
        self.assertEqual([tuple(p["judges"]) for p in PP.load_pack(PACK_PATH)["pool_seating"]["dependence_unknown_pairs"]["11"]],
                         [(D17, M)])

    def test_l12_stops_with_awaiting_judges(self):
        for seats in (1, 2):
            rc, doc = self.seat(12, seats)
            self.assertEqual((rc, doc["pause"], doc["detail"]), (3, "POOL_INVALID", "the pack has no judge pool at L12"))
            st = doc["order_status"]["12"]
            self.assertEqual((st["status"], st["seated"]), ("ORDER_PAUSED_AWAITING_JUDGES", []))
            self.assertTrue(st["reason"].startswith("AWAITING_JUDGES"), st["reason"])

    def test_l10_and_l11_together_do_not_seat_rc_3(self):
        # Each level alone seats (rc 0); one order naming both fails the cross-level linking rule (B2): L10 and L11 share one linking judge only.
        for seats in (1, 2):
            rc, doc = self.seat("10,11", seats)
            self.assertEqual((rc, doc["pause"]), (3, "POOL_INVALID"), seats)
            self.assertIn("fewer than two linking judges", doc["detail"])
            for k in ("10", "11"):
                self.assertEqual(doc["order_status"][k]["status"], "ORDER_PAUSED_AWAITING_JUDGES", (seats, k))
            self.assertEqual(self.seat(10, seats)[0], 0)
            self.assertEqual(self.seat(11, seats)[0], 0)
            rc, doc = self.seat("10,11,12", seats)
            self.assertEqual((rc, doc["pause"], doc["detail"]), (3, "POOL_INVALID", "the pack has no judge pool at L12"))

    def test_readme_and_pack_scope_never_imply_a_joint_l10_and_l11_claim(self):
        pack = json.loads(PACK_PATH.read_text(encoding="utf-8"))
        readme = (TREE / "README.md").read_text(encoding="utf-8")
        self.assertIn("An order that names L10 and L11 together does not seat with this pack", readme)
        self.assertIn("So there is no joint L10 and L11 claim from one order.", readme)
        for text in (pack["labels"], pack["scope"], CSE.SCOPE_LABEL):
            for word in ("together", "joint", "jointly", "both", "and L11 in one"):
                self.assertNotIn(word, text)

    def test_the_hold_is_still_on_in_the_file(self):
        self.assertIs(LD.HOLD_FIX_LANDED, False)

    def test_pack_label_scope_readme_and_pool_note_say_l10_and_l11_only_l12_not_covered(self):
        pack = json.loads(PACK_PATH.read_text(encoding="utf-8"))
        readme = (TREE / "README.md").read_text(encoding="utf-8")
        note = (PACK_PATH.parent / "POOL_NOTE.md").read_text(encoding="utf-8")
        said = "makes level claims at L10 and L11 only; L12 is not covered"
        self.assertIn(said, pack["labels"])
        self.assertIn(said, pack["scope"])
        self.assertIn(said, CSE.SCOPE_LABEL)
        self.assertIn(said, readme)
        self.assertIn("Calibration pack, frozen Oct 25, 2026.", readme)
        self.assertIn("It makes level claims at L10 and L11 only. L12 is not covered.", readme)
        self.assertIn("the open pack makes level claims at L10 and L11. L12 is not covered.", note)
        for text in (pack["labels"], pack["scope"], readme, note, CSE.SCOPE_LABEL):
            self.assertNotIn("valid L10 to L12", text)
            self.assertNotIn("L10 only", text)


def ladder_run(level, theta, judges, ladder=(10, 11, 12), patch_hold=True, stop="shipped", reads_of=None):
    """run_between on 40 fixture reads from the given judges, every cut scored at the same theta (se_test 0.2)."""
    if stop == "shipped":
        stop = LD.open_pack_stop_config(SQ.MODE_FULL)       # the shipped file, loaded from disk; None lets run_between load it
    n = {"i": 0}

    def nxt(lv, reads):
        n["i"] += 1
        return "item%d" % n["i"] if n["i"] <= 40 else None

    def read_one(item):
        if reads_of is not None:
            return reads_of(int(item[4:]), item)
        return LD.OpenRead(judges[int(item[4:]) % len(judges)], 2, None, item)
    with mock.patch.object(LD, "HOLD_FIX_LANDED", patch_hold):
        return LD.run_between(ladder, CUTS, stop, level=level, next_item=nxt, read_one=read_one,
                              estimator=lambda lv, reads: Est(theta, 0.2, 0.3, True))


def clears(k):
    return float(CUTS.lower(k)) + 2.55 * (0.2 ** 2 + float(CUTS.se(k)) ** 2) ** 0.5


class ClaimCeiling(unittest.TestCase):
    """An order claims no level above its own, and none above L11. A theta that clears every cut changes nothing."""

    def test_an_l10_order_that_clears_l11_and_l12_returns_l10(self):
        for theta in (clears(11) + 0.05, clears(12) + 0.5, clears(12) + 5.0):
            out = ladder_run(10, theta, [M, G])
            self.assertEqual(out["ladder"]["highest_cleared_level"], 10, theta)
            self.assertEqual([r["level"] for r in out["ladder"]["per_cut"]], [10], theta)
            self.assertEqual(out["ladder"]["ladder"], [10])

    def test_an_l10_order_cannot_be_given_a_ladder_with_only_higher_cuts(self):
        with self.assertRaises(LD.LadderError) as cm:
            ladder_run(10, clears(12) + 1.0, [M, G], ladder=(11, 12))
        self.assertEqual(cm.exception.code, LD.CONFIG_INVALID)

    def test_an_l11_single_judge_order_returns_l11_at_most(self):
        for theta in ((clears(11) + clears(12)) / 2, clears(12) + 0.5, clears(12) + 5.0):
            out = ladder_run(11, theta, [M])
            self.assertEqual(out["ladder"]["highest_cleared_level"], 11, theta)
            self.assertEqual([r["level"] for r in out["ladder"]["per_cut"]], [10, 11], theta)

    def test_an_l11_order_that_clears_only_l10_returns_l10(self):
        out = ladder_run(11, (clears(10) + clears(11)) / 2, [M])
        self.assertEqual(out["ladder"]["highest_cleared_level"], 10)

    def test_an_l12_order_is_refused_with_claim_level_not_covered_held_or_not(self):
        for hold in (True, False):
            with self.assertRaises(LD.LadderError) as cm:
                ladder_run(12, clears(12) + 1.0, [M], patch_hold=hold)
            self.assertEqual(cm.exception.code, LD.CLAIM_LEVEL_NOT_COVERED, hold)
        self.assertEqual(LD.CLAIM_LEVEL_NOT_COVERED, "CLAIM_LEVEL_NOT_COVERED")
        self.assertEqual(LD.OPEN_PACK_TOP_CLAIM_LEVEL, 11)

    def test_the_hold_still_refuses_an_l10_or_l11_order_when_it_is_not_lifted(self):
        for level in (10, 11):
            with self.assertRaises(LD.LadderError) as cm:
                ladder_run(level, clears(11), [M], patch_hold=False)
            self.assertEqual(cm.exception.code, LD.MODE1_HELD)

    def test_a_one_judge_l11_result_gets_l4d_never_l4b_even_after_n1_closes(self):
        out = ladder_run(11, clears(11) + 0.05, [M])
        self.assertEqual(out["ladder"]["highest_cleared_level"], 11)
        pair = LD.pair_id_from_judges([M] * 40)
        self.assertEqual(pair, LD.PAIR_NO_ROW)
        cut = float(CUTS.lower(11))
        stop_path = LD.STOP_RULE_STOPPING_TEST
        for n1 in (True, False):
            r = LD.range_line(LD.MODE_HYPOTHESIS, cut + 0.1, 0.2, float(CUTS.se(11)), cut, pair, stop_path, n1_closed=n1)
            self.assertEqual(r["line"], "L4d", n1)
            r = LD.range_line(LD.MODE_HYPOTHESIS, cut + 0.1, 0.2, float(CUTS.se(11)), cut, "cert_l11", stop_path, n1_closed=n1, n_judges=1)
            self.assertEqual(r["line"], "L4d", n1)



class OneJudgeStopLook(unittest.TestCase):
    """The open pack ships its own stop config (data/stop_config/open_pack_r1.json), loaded from disk and pinned by sha256. It is a separate
    file from XLNC's stop config of record (min_distinct_judges 2). Its only value differences: min_distinct_judges 1 and certified_levels [10, 11]; for publication some names and label strings were reworded.
    So a one-judge L10 or L11 order reaches a stopping-test look and can claim early, shown as an L4d range with no coverage figure."""

    CONFIG = TREE / "data" / "stop_config" / "open_pack_r1.json"
    # The shipped modes, field by field. Every value except min_distinct_judges and certified_levels is the stop config of record's; the look_schedule_source label and the review_passed and port_fix key names were reworded for publication.
    MODE_COMMON = {"look_every_n_steps": 1, "look_schedule_source": "stop certificate C3 (2026-12-04)", "min_reads": 4, "min_distinct_judges": 1,
                   "max_reads": 40, "certified_levels": [10, 11], "se_backstop": "SE_TEST", "judge_by_text_se_enabled": True,
                   "se_backstop_logit": 0.35,
                   "buyer_verdict_unlock": {"rho_measured": False, "port_fix": False, "review_passed": False},
                   "boundary_source": "CERTIFIED:3c9a9fa7973f5c336be73202db43b646367fcb5dfc069d9a5eb3f9564143d866"}
    EXPECTED_MODES = {"fast": dict(MODE_COMMON, confidence=0.8, boundary_z=1.65), "full": dict(MODE_COMMON, confidence=0.95, boundary_z=2.55)}

    def mid(self, level):
        return (clears(level) + clears(level + 1)) / 2

    def test_the_config_is_a_file_in_the_tree_pinned_by_sha_and_loaded_from_disk(self):
        import hashlib
        self.assertTrue(self.CONFIG.is_file())
        self.assertEqual(hashlib.sha256(self.CONFIG.read_bytes()).hexdigest(), LD.OPEN_PACK_STOP_CONFIG_SHA256)
        self.assertEqual(Path(LD.__file__).resolve().parents[2].joinpath(*LD.OPEN_PACK_STOP_CONFIG_PARTS), self.CONFIG)
        cfg = LD.open_pack_stop_config(SQ.MODE_FULL)
        self.assertIsInstance(cfg, SQ.OneSidedStopConfig)
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            for name in ("open_pack_r1.json", "rho_e_placeholder_0.5.json"):
                (d / name).write_bytes((self.CONFIG.parent / name).read_bytes())
            self.assertEqual(LD.open_pack_stop_config("full", path=d / "open_pack_r1.json").min_distinct_judges, 1)
            (d / "open_pack_r1.json").write_bytes(self.CONFIG.read_bytes() + b" ")
            with self.assertRaises(LD.LadderError) as cm:
                LD.open_pack_stop_config("full", path=d / "open_pack_r1.json")
            self.assertEqual(cm.exception.code, LD.OPEN_PACK_STOP_CONFIG_CHANGED)

    def test_every_field_is_pinned_and_min_distinct_judges_is_1_at_each_level(self):
        doc = json.loads(self.CONFIG.read_text(encoding="utf-8"))
        self.assertEqual(sorted(doc), ["modes", "rho_e_file", "rho_e_sha256", "schema", "source"])
        self.assertEqual(doc["schema"], "aim.deploy.stop_config.v1")
        self.assertEqual(doc["modes"], self.EXPECTED_MODES)
        self.assertEqual(doc["rho_e_sha256"], "955acccefc355645e872fca1078730f441944fff4a4eb6d03d3174704edd6684")
        for mode in ("fast", "full"):
            cfg = LD.open_pack_stop_config(mode)
            self.assertEqual(cfg.min_distinct_judges, 1, mode)
            self.assertEqual(sorted(cfg.certified_levels), [10, 11], mode)
            for level in (10, 11):
                self.assertNotEqual(cfg.label_at(level), SQ.LABEL_UNCERTIFIED_LEVEL, (mode, level))
            self.assertEqual(cfg.label_at(12), SQ.LABEL_UNCERTIFIED_LEVEL, mode)

    def test_a_one_judge_l11_order_above_the_boundary_claims_l11_before_the_read_cap(self):
        out = ladder_run(11, self.mid(11), [M])
        self.assertEqual(out["decision"]["reason"], "ONE_SIDED_BOUNDARY_CROSSED")
        self.assertLess(out["reads"], 40)
        self.assertEqual(out["reads"], 4)
        self.assertEqual(out["ladder"]["highest_cleared_level"], 11)
        self.assertEqual({r["level"]: r["claim"] for r in out["ladder"]["per_cut"]}, {10: "ABOVE", 11: "ABOVE"})

    def test_a_one_judge_l10_order_above_the_boundary_claims_l10_before_the_read_cap(self):
        out = ladder_run(10, self.mid(10), [M])
        self.assertEqual((out["decision"]["reason"], out["reads"], out["ladder"]["highest_cleared_level"]), ("ONE_SIDED_BOUNDARY_CROSSED", 4, 10))

    def test_the_run_without_a_config_loads_the_shipped_one(self):
        out = ladder_run(11, self.mid(11), [M], stop=None)
        self.assertEqual((out["reads"], out["ladder"]["highest_cleared_level"]), (4, 11))

    def test_the_one_judge_claim_prints_l4d_with_no_coverage_figure_and_the_severity_note(self):
        out = ladder_run(11, self.mid(11), [M])
        oj = out["one_judge"]
        self.assertEqual(oj["line"], "L4d")
        self.assertIsNone(oj["range"]["label"])
        self.assertEqual(oj["range"]["k"], 2)
        self.assertEqual(oj["text"], LD.L4D_ONE_JUDGE_TEXT)
        self.assertEqual(oj["severity_note"], LD.ONE_JUDGE_SEVERITY_NOTE)
        self.assertIn("coverage was not simulated for a one-judge panel", oj["text"])
        self.assertIn("Check the severity you supplied for that judge", oj["severity_note"])
        for text in (oj["text"], oj["severity_note"]):
            self.assertNotIn("94.82", text)
            self.assertNotIn("%", text)
        line = LD.range_line(LD.MODE_HYPOTHESIS, self.mid(11), 0.2, float(CUTS.se(11)), float(CUTS.lower(11)), "cert_l11",
                             LD.STOP_RULE_STOPPING_TEST, n1_closed=True, n_judges=1)
        self.assertEqual(line["line"], "L4d")
        self.assertFalse(line["calibrated"])
        self.assertTrue(line["prints"])

    def test_a_one_judge_order_below_the_boundary_stops_early_with_no_claim(self):
        out = ladder_run(11, float(CUTS.lower(10)) - 3.0, [M])
        self.assertEqual((out["decision"]["reason"], out["reads"]), ("ONE_SIDED_BOUNDARY_CROSSED", 4))
        self.assertIsNone(out["ladder"]["highest_cleared_level"])
        self.assertNotIn("ABOVE", [r["claim"] for r in out["ladder"]["per_cut"]])
        self.assertEqual(out["one_judge"]["line"], "L4d")

    def test_a_one_judge_order_at_the_cut_runs_to_the_read_cap_with_no_claim(self):
        out = ladder_run(11, float(CUTS.lower(10)), [M])
        self.assertEqual((out["decision"]["reason"], out["reads"]), ("READ_CAP_REACHED", 40))
        self.assertIsNone(out["ladder"]["highest_cleared_level"])
        self.assertNotIn("ABOVE", [r["claim"] for r in out["ladder"]["per_cut"]])

    def test_l12_is_refused(self):
        with self.assertRaises(LD.LadderError) as cm:
            ladder_run(12, clears(12) + 1.0, [M])
        self.assertEqual(cm.exception.code, LD.CLAIM_LEVEL_NOT_COVERED)

    def test_a_two_judge_run_has_no_one_judge_output(self):
        self.assertNotIn("one_judge", ladder_run(11, self.mid(11), [M, G]))
        self.assertNotIn("one_judge", ladder_run(10, self.mid(10), [M, G]))

    # The final sealed sentences (the one-judge stop certificate, CERT.md sha256 1187ae5c; its in-scope and
    # out-of-scope sentences). ASCII, no percent sign, no "95", no "confidence".
    IN_SCOPE = ("This stop used one judge, Mistral Small 3.2 24B. XLNC's simulation study checked a stop with that one judge at L10 and at L11, "
                "for a judge-by-text share of read variance of 0.5 or lower. That share has not been measured, and the study assumed no bias in the estimate.")
    OUT_OF_SCOPE = ("This stop used one judge. XLNC's simulation study did not check a stop with this judge or at this level, "
                    "so this stop is UNCERTIFIED and no error rate is claimed for it.")
    NO_SCORED = ("No read was scored in this run. XLNC's simulation study did not check this case, so this stop is UNCERTIFIED and no error rate is claimed for it.")
    MARK = ""      # ONE_JUDGE_WORDING_APPROVED is True, so the run output carries no CANDIDATE marker

    def cases(self):
        return [("claim", self.mid(11)), ("below the boundary", float(CUTS.lower(10)) - 3.0), ("at the cut, read cap", float(CUTS.lower(10)))]

    def test_the_two_stop_sentences_are_the_sealed_words_and_the_status_is_unchanged(self):
        self.assertEqual(LD.ONE_JUDGE_STOP_SENTENCE_IN_SCOPE, self.IN_SCOPE)
        self.assertEqual(LD.ONE_JUDGE_STOP_SENTENCE_OUT_OF_SCOPE, self.OUT_OF_SCOPE)
        self.assertEqual(LD.ONE_JUDGE_STOP_STATUS, "UNCERTIFIED_ONE_JUDGE_STOP")
        self.assertEqual(LD.ONE_JUDGE_STOP_STATUS_IN_SCOPE, "IN_SIMULATION_STUDY_SCOPE")
        self.assertEqual(LD.ONE_JUDGE_STOP_SENTENCE_NO_SCORED_READ, self.NO_SCORED)
        self.assertFalse(hasattr(LD, "ONE_JUDGE_STOP_SENTENCE"))        # the interim sentence is gone
        self.assertEqual((LD.STOP_STUDY_JUDGE_ID, LD.STOP_STUDY_LEVELS), (M, (10, 11)))

    def test_mistral_alone_at_l10_and_l11_in_the_full_setting_gets_the_in_scope_sentence(self):
        for level in (10, 11):
            for name, theta in self.cases():
                for judges in ([M], [M, M]):          # [M, M]: two seats listed, one distinct judge read
                    out = ladder_run(level, theta, judges)
                    self.assertEqual(out["stop_status"], "IN_SIMULATION_STUDY_SCOPE", (level, name, judges))      # Mistral alone at L10 or L11 with the shipped Full config: in scope
                    self.assertEqual(out["stop_sentence"], self.MARK + self.IN_SCOPE, (level, name, judges))
                    self.assertEqual(out["one_judge"]["line"], "L4d", (level, name))

    def test_another_judge_alone_gets_the_out_of_scope_sentence(self):
        for judge in (G, D17):
            for level in (10, 11):
                for name, theta in self.cases():
                    out = ladder_run(level, theta, [judge])
                    self.assertEqual(out["stop_status"], "UNCERTIFIED_ONE_JUDGE_STOP", (judge, level, name))
                    self.assertEqual(out["stop_sentence"], self.MARK + self.OUT_OF_SCOPE, (judge, level, name))

    def test_the_fast_mode_gets_the_out_of_scope_sentence_even_for_mistral_at_l10_and_l11(self):
        fast = LD.open_pack_stop_config(SQ.MODE_FAST)
        self.assertEqual(fast.mode, "fast")
        for level in (10, 11):
            for name, theta in self.cases():
                out = ladder_run(level, theta, [M], stop=fast)
                self.assertEqual(out["stop_status"], "UNCERTIFIED_ONE_JUDGE_STOP", (level, name))
                self.assertEqual(out["stop_sentence"], self.MARK + self.OUT_OF_SCOPE, (level, name))

    def test_l12_is_out_of_scope_and_an_l12_order_is_refused(self):
        r = [LD.OpenRead(M, 2, None, "item1")]
        self.assertFalse(LD.stop_in_study_scope(r, 12, SQ.MODE_FULL))
        self.assertEqual(LD.one_judge_stop_sentence(r, 12, SQ.MODE_FULL), self.MARK + self.OUT_OF_SCOPE)
        with self.assertRaises(LD.LadderError) as cm:
            ladder_run(12, clears(12) + 1.0, [M])
        self.assertEqual(cm.exception.code, LD.CLAIM_LEVEL_NOT_COVERED)

    def test_the_scope_rule_by_judge_level_and_mode(self):
        def rs(*judges):
            js = list(judges)
            while js and len(js) < 4:      # a stop is in scope only with at least 4 scored reads
                js.append(js[-1])
            return [LD.OpenRead(j, 2, None, "item%d" % i) for i, j in enumerate(js, 1)]
        table = [("Mistral, L10, full", rs(M, M), 10, "full", True), ("Mistral, L11, full", rs(M), 11, "full", True),
                 ("Mistral, L12, full", rs(M), 12, "full", False), ("Mistral, L9, full", rs(M), 9, "full", False),
                 ("Mistral, L10, fast", rs(M), 10, "fast", False), ("Mistral, L11, fast", rs(M), 11, "fast", False),
                 ("Mistral, L11, other mode", rs(M), 11, "x", False),
                 ("GLM, L10, full", rs(G), 10, "full", False), ("GLM, L11, full", rs(G), 11, "full", False),
                 ("the other L11 judge, L11, full", rs(D17), 11, "full", False),
                 ("Mistral then GLM, L10, full", rs(M, G), 10, "full", False), ("no reads", [], 10, "full", False)]
        for name, reads, level, mode, want in table:
            self.assertIs(LD.stop_in_study_scope(reads, level, mode, reason=SQ.REASON_ONE_SIDED), want, name)
            self.assertIsInstance(want, bool)
            self.assertEqual(LD.one_judge_stop_sentence(reads, level, mode, reason=SQ.REASON_ONE_SIDED), self.MARK + (self.IN_SCOPE if want else self.OUT_OF_SCOPE), name)

    def test_a_second_judge_read_even_unscored_and_a_run_with_no_scored_read_are_out_of_scope(self):
        # the narrowest reading: Mistral must be the only judge read, and must have scored at least once
        out = ladder_run(11, self.mid(11), [M], reads_of=lambda i, item: LD.OpenRead(G if i == 1 else M, None if i == 1 else 2, "NS" if i == 1 else None, item))
        self.assertEqual(out["stop_status"], "UNCERTIFIED_ONE_JUDGE_STOP")
        self.assertEqual(out["stop_sentence"], self.MARK + self.OUT_OF_SCOPE)
        out = ladder_run(11, self.mid(11), [M], reads_of=lambda i, item: LD.OpenRead(M, None, "NS", item))
        self.assertEqual(out["stop_status"], "UNCERTIFIED_ONE_JUDGE_STOP")
        self.assertEqual(out["stop_sentence"], self.MARK + self.NO_SCORED)      # no scored read: its own sentence
        self.assertEqual(out["reads"], 40)
        self.assertIsNone(out["ladder"]["highest_cleared_level"])

    def test_a_stop_that_read_two_or_more_distinct_judges_is_not_marked(self):
        for level in (10, 11):
            for name, theta in self.cases():
                out = ladder_run(level, theta, [M, G])
                for key in ("stop_status", "stop_sentence", "one_judge"):
                    self.assertNotIn(key, out, (level, name, key))

    def test_the_stop_sentence_has_no_digit_no_percent_and_no_confidence_wording(self):
        for text in (self.IN_SCOPE, self.OUT_OF_SCOPE, LD.ONE_JUDGE_STOP_SENTENCE_IN_SCOPE, LD.ONE_JUDGE_STOP_SENTENCE_OUT_OF_SCOPE):
            self.assertTrue(text.isascii())
            for bad in ("%", "95", "confidence", "per cent", "percent", "certified level", "certified range"):
                self.assertNotIn(bad, text)
        self.assertFalse(any(c.isdigit() for c in self.OUT_OF_SCOPE))
        rest = self.IN_SCOPE
        for allowed in ("3.2 24B", "L10", "L11", "0.5"):         # the only digits the covered sentence may carry
            rest = rest.replace(allowed, "")
        self.assertFalse(any(c.isdigit() for c in rest), rest)
        out = ladder_run(11, self.mid(11), [M])
        for text in (out["stop_sentence"], out["one_judge"]["text"], out["one_judge"]["severity_note"]):
            self.assertNotIn("%", text)
            self.assertNotIn("confidence", text.lower())

    def test_the_config_texts_say_uncertified_and_carry_no_message_id_time_zone_or_price(self):
        doc = json.loads(self.CONFIG.read_text(encoding="utf-8"))
        self.assertIn("A stop with fewer than two distinct judges read outside that scope is UNCERTIFIED, and no error rate is claimed for it.", doc["source"])
        self.assertIn("The Fast entry is outside XLNC's Mode 1 simulation study.", doc["source"])
        self.assertIn("one-judge stop (certificate CERT.md sha256 1187ae5ca6ddec14ba8c8a86ffea283c08721431082342c2ad31567e1d97f9e8)", doc["source"])
        self.assertNotIn("widened SE", doc["source"])              # the stale clause is gone
        self.assertNotIn("stays on", doc["source"])
        self.assertNotIn("wait for", doc["source"])
        self.assertNotIn("95%", doc["source"])
        rho = json.loads((self.CONFIG.parent / "rho_e_placeholder_0.5.json").read_text(encoding="utf-8"))
        self.assertTrue(rho["source"].startswith("Placeholder, not measured. SE variant R with rho_e = 0.5"))
        for text in (rho["source"], doc["source"]):
            self.assertNotIn("$", text)
            self.assertNotRegex(text, r"[tT]\d{3,}|\b[A-Z][a-z]+/[A-Z][A-Za-z_]+|\+\d\d:?\d\d\b")
        self.assertEqual((rho["rho_e"], rho["measured"], rho["status"], rho["info_floor"]), (0.5, False, "CONFIG_PLACEHOLDER", 1e-06))

    def test_the_readme_has_the_final_stop_settings_bullet_and_no_simulation_figures(self):
        readme = (TREE / "README.md").read_text(encoding="utf-8")
        i = readme.index("- Stop settings. This open pack ships its own stop config")
        bullet = readme[i:readme.index("\n", i)]
        self.assertIn("Many one-judge orders end at the read cap with no level claimed, and in the simulations a one-judge L11 order never claimed L11 at any true level tested.", bullet)
        self.assertIn("XLNC's simulation study checked a one-judge stop for mistral-small-3-2-24b-instruct alone, at L10 and at L11, with the 95% one-sided stopping test", bullet)
        self.assertIn("The study checked stops made by the stopping test after at least 4 reads, and stops at the 40-read cap. A stop for any other reason, such as running out of items or reaching the cost stop, is outside that scope.", bullet)
        self.assertIn("A stop with fewer than two distinct judges read outside that scope carries the status UNCERTIFIED_ONE_JUDGE_STOP, and no error rate is claimed for it.", bullet)
        bare = bullet.replace("with the 95% one-sided stopping test", "")      # the final text names the test this way, once
        self.assertEqual(bullet.count("95"), 1)
        for bad in ("%", "95", "confidence", "Expect most", "certified"):
            self.assertNotIn(bad, bare)
        self.assertNotIn("CANDIDATE wording (", readme)
        self.assertNotIn("stop-rule certificate covers two or more judges", readme)
        figures = ("87" + "%", "98" + "%", "about 1" + "%", "87 to 98", "Monte Carlo")
        for rel in ("README.md", "aim/deploy/ladder.py", "data/stop_config/open_pack_r1.json", "data/stop_config/rho_e_placeholder_0.5.json", "data/README.md"):
            text = (TREE / rel).read_text(encoding="utf-8")
            for fig in figures:
                self.assertNotIn(fig, text, (rel, fig))

    def test_the_mode_1_label_line_has_no_confidence_percentage(self):
        readme = (TREE / "README.md").read_text(encoding="utf-8")
        line = [l for l in readme.splitlines() if l.startswith("- Mode 1 reports the highest MHC level, L10 or L11")]
        self.assertEqual(len(line), 1)
        self.assertTrue(line[0].startswith("- Mode 1 reports the highest MHC level, L10 or L11, that the texts clear in the 95% one-sided stopping test, lowest level first. "))
        self.assertNotIn("confidence", line[0])
        self.assertNotIn("at 95%", readme)

    def test_the_public_text_never_calls_the_clipped_ladder_or_a_range_certified(self):
        import re
        for rel in ("README.md", "aim/deploy/ladder.py", "data/stop_config/open_pack_r1.json", "data/README.md"):
            text = (TREE / rel).read_text(encoding="utf-8")
            self.assertIsNone(re.search(r"(?<!un)certified (level|range)", text, re.I), rel)
            for ln in text.splitlines():
                if "clip" in ln.lower():
                    self.assertIsNone(re.search(r"(?<!un)certified", ln, re.I), (rel, ln))


    def test_a_run_with_no_scored_read_gets_its_own_sentence_and_keeps_the_uncertified_status(self):
        # no scored read: its own sentence, and the status UNCERTIFIED_ONE_JUDGE_STOP is kept
        self.assertEqual(LD.ONE_JUDGE_STOP_SENTENCE_NO_SCORED_READ, self.NO_SCORED)
        for level in (10, 11):
            for judges in ([M], [G]):
                out = ladder_run(level, self.mid(level), judges, reads_of=lambda i, item: LD.OpenRead(judges[0], None, "NS", item))
                self.assertEqual(out["stop_status"], "UNCERTIFIED_ONE_JUDGE_STOP", (level, judges))
                self.assertEqual(out["stop_sentence"], self.MARK + self.NO_SCORED, (level, judges))
                self.assertNotIn("used one judge", out["stop_sentence"])
                self.assertEqual(out["reads"], 40)
                self.assertIsNone(out["ladder"]["highest_cleared_level"])
        r = [LD.OpenRead(M, None, "NS", "item1")]
        self.assertTrue(LD.no_read_was_scored(r))
        self.assertFalse(LD.no_read_was_scored([LD.OpenRead(M, 2, None, "item1")]))
        self.assertFalse(LD.no_read_was_scored([]))
        self.assertEqual(LD.one_judge_stop_sentence(r, 11, SQ.MODE_FULL), self.MARK + self.NO_SCORED)

    def test_a_caller_config_with_mode_full_and_boundary_1_0_is_out_of_scope(self):
        # in scope also requires the shipped open pack Full config (stop_config_is_shipped_full)
        shipped = LD.open_pack_stop_config(SQ.MODE_FULL)
        other = dataclasses.replace(shipped, boundary_z=1.0)
        self.assertEqual((other.mode, other.boundary_z), ("full", 1.0))
        self.assertNotEqual(other, shipped)
        self.assertTrue(LD.stop_config_is_shipped_full(None))
        self.assertTrue(LD.stop_config_is_shipped_full(shipped))
        self.assertFalse(LD.stop_config_is_shipped_full(other))
        self.assertFalse(LD.stop_config_is_shipped_full(LD.open_pack_stop_config(SQ.MODE_FAST)))
        for level in (10, 11):
            for name, theta in self.cases():
                out = ladder_run(level, theta, [M], stop=other)
                self.assertEqual(out["stop_status"], "UNCERTIFIED_ONE_JUDGE_STOP", (level, name))
                self.assertEqual(out["stop_sentence"], self.MARK + self.OUT_OF_SCOPE, (level, name))
        # the same config object as the shipped one, handed in explicitly, is in scope
        out = ladder_run(11, self.mid(11), [M], stop=LD.open_pack_stop_config(SQ.MODE_FULL))
        self.assertEqual(out["stop_status"], "IN_SIMULATION_STUDY_SCOPE")
        self.assertEqual(out["stop_sentence"], self.MARK + self.IN_SCOPE)
        # and a run with no config handed in (None) loads the shipped file and is in scope
        out = ladder_run(11, self.mid(11), [M], stop=None)
        self.assertEqual(out["stop_status"], "IN_SIMULATION_STUDY_SCOPE")
        self.assertEqual(out["stop_sentence"], self.MARK + self.IN_SCOPE)
        # other fields that differ from the shipped Full config are out of scope too
        for field, value in (("min_reads", 1), ("max_reads", 41)):
            out = ladder_run(11, self.mid(11), [M], stop=dataclasses.replace(shipped, **{field: value}))
            self.assertEqual(out["stop_status"], "UNCERTIFIED_ONE_JUDGE_STOP", field)

    def test_the_stop_status_key_by_scope(self):
        # stop_status by scope: in scope IN_SIMULATION_STUDY_SCOPE; out of scope UNCERTIFIED_ONE_JUDGE_STOP;
        # two or more distinct judges: neither key
        for level in (10, 11):
            for name, theta in self.cases():
                out = ladder_run(level, theta, [M])
                self.assertEqual(out["stop_status"], "IN_SIMULATION_STUDY_SCOPE", (level, name))
                self.assertIn("stop_sentence", out)
        for judges in ([G], [D17]):
            out = ladder_run(11, self.mid(11), judges)
            self.assertEqual(out["stop_status"], "UNCERTIFIED_ONE_JUDGE_STOP", judges)
        out = ladder_run(11, self.mid(11), [M], stop=LD.open_pack_stop_config(SQ.MODE_FAST))
        self.assertEqual(out["stop_status"], "UNCERTIFIED_ONE_JUDGE_STOP")
        for level in (10, 11):
            out = ladder_run(level, self.mid(level), [M, G])
            self.assertNotIn("stop_status", out, level)
            self.assertNotIn("stop_sentence", out, level)
        for value in (LD.ONE_JUDGE_STOP_STATUS_IN_SCOPE, LD.ONE_JUDGE_STOP_STATUS):
            self.assertNotIn("certified", value.lower().replace("uncertified", ""))
            self.assertNotIn("confidence", value.lower())

    def test_the_readme_stop_settings_bullet_has_no_candidate_prefix_now_the_flag_is_true(self):
        # with ONE_JUDGE_WORDING_APPROVED True the README's stop settings bullet carries no CANDIDATE prefix
        self.assertIs(LD.ONE_JUDGE_WORDING_APPROVED, True)
        readme = (TREE / "README.md").read_text(encoding="utf-8").splitlines()
        bullets = [l for l in readme if l.startswith("- Stop settings")]
        self.assertEqual(len(bullets), 1)
        self.assertTrue(bullets[0].startswith("- Stop settings. This open pack ships its own stop config"))
        self.assertNotIn("- Stop settings (CANDIDATE wording", "\n".join(readme))

    def test_the_readme_has_the_judge_counts_bullet_directly_after_the_stop_settings_bullet(self):
        # the README's judge counts bullet follows the stop settings bullet directly
        readme = (TREE / "README.md").read_text(encoding="utf-8").splitlines()
        i = [k for k, l in enumerate(readme) if l.startswith("- Stop settings")]
        self.assertEqual(len(i), 1)
        want = ("- Judge counts covered by the simulation study. XLNC's simulation study checked stops with two or more distinct judges read, and stops with one judge read when that judge is Mistral Small 3.2 24B at L10 or at L11. "
                "It used the 95% one-sided stopping test, a share of read variance from a persistent judge-by-text effect of 0.5 or lower (that share has not been measured), and no bias in the estimate. "
                "A stop with fewer than two distinct judges read outside that scope is UNCERTIFIED.")
        self.assertEqual(readme[i[0] + 1], want)
        self.assertTrue(readme[i[0] + 3].startswith("- NOT_SHOWN means not shown to meet the level's cut."))   # the certified_levels bullet sits between

    def test_the_readme_lines_with_the_confidence_wording_are_word_for_word(self):
        # the README's confidence wording: the plain-words lead-in and the two stopping-setting lines, word for word
        # anchored on the line text, not on fixed line indexes
        readme = (TREE / "README.md").read_text(encoding="utf-8").splitlines()
        lead = [l for l in readme if l.endswith("Its rule, in plain words:")]
        self.assertEqual(len(lead), 1)
        self.assertTrue(lead[0].startswith("\x60aim/deploy/sequential_test.py\x60 holds the one-sided stop rule"))
        self.assertNotIn("Its rule text reads:", "\n".join(readme))
        one_sided = [l for l in readme if l.startswith("One-sided test: the sample is above or below the standard.")]
        self.assertEqual(one_sided, ["One-sided test: the sample is above or below the standard. The 80% setting uses boundary 1.65 and the 95% setting uses boundary 2.55."])   # by text
        stopping = [l for l in readme if "are the two stopping settings. They differ only in the boundary." in l]
        self.assertEqual(stopping, ["The 80% setting and the 95% setting are the two stopping settings. They differ only in the boundary. In the code and the stop config files they are the modes \x60fast\x60 and \x60full\x60."])   # by text
        mode1 = [l for l in readme if l.startswith("Mode 1 reports the highest level the texts clear in the ")]
        self.assertEqual(mode1, ["Mode 1 reports the highest level the texts clear in the 95% one-sided stopping test. It is in the code and its results are held. These two lines come from \x60data/README.md\x60:"])   # by text
        not_shown = [l for l in readme if l.startswith("- NOT_SHOWN means not shown to meet the level's cut.")]
        self.assertEqual(not_shown, ["- NOT_SHOWN means not shown to meet the level's cut. It is never \"below\"."])
        names = [l for l in readme if l.startswith("The 80% and 95% are the names of the two modes, as the code words them.")]
        self.assertEqual(len(names), 1)
        ranges = [l for l in readme if l.startswith("- The range is theta +/- 2.3 x sqrt(SE_test^2 + 0.715^2).")]
        self.assertEqual(len(ranges), 1)
        claims = [l for l in readme if l.startswith("- Mode 1 reports the highest MHC level, L10 or L11")]
        self.assertEqual(len(claims), 1)
        for line in (lead[0], one_sided[0], stopping[0], mode1[0], claims[0], not_shown[0]):
            self.assertNotIn("confidence", line.lower(), line)


class CandidateWordingGuard(unittest.TestCase):
    """The one-judge wording is approved: ONE_JUDGE_WORDING_APPROVED is True in the file. It still leaves the code only through
    candidate_text, which would add the marker if ONE_JUDGE_WORDING_APPROVED were set back to False."""

    def test_the_flag_is_true_in_the_file(self):
        self.assertIs(LD.ONE_JUDGE_WORDING_APPROVED, True)
        src = (TREE / "aim" / "deploy" / "ladder.py").read_text(encoding="utf-8").splitlines()
        self.assertEqual([l for l in src if l.startswith("ONE_JUDGE_WORDING_APPROVED")], ["ONE_JUDGE_WORDING_APPROVED = True"])

    def test_no_emission_carries_the_marker_now_the_flag_is_set(self):
        line = LD.range_line(LD.MODE_HYPOTHESIS, 1.0, 0.2, 0.3, 1.0, "no_row", LD.STOP_RULE_STOPPING_TEST, n_judges=1)
        self.assertEqual(line["text"], LD.L4D_ONE_JUDGE_TEXT)
        out = ladder_run(11, (clears(11) + clears(12)) / 2, [M])
        for text in (out["one_judge"]["text"], out["one_judge"]["severity_note"], out["stop_sentence"]):
            self.assertFalse(text.startswith(LD.CANDIDATE_MARKER), text)
        with mock.patch.object(LD, "ONE_JUDGE_WORDING_APPROVED", True):
            line2 = LD.range_line(LD.MODE_HYPOTHESIS, 1.0, 0.2, 0.3, 1.0, "no_row", LD.STOP_RULE_STOPPING_TEST, n_judges=1)
            self.assertEqual(line2["text"], LD.L4D_ONE_JUDGE_TEXT)
            self.assertEqual(LD.candidate_text(LD.ONE_JUDGE_SEVERITY_NOTE), LD.ONE_JUDGE_SEVERITY_NOTE)
            self.assertEqual(LD.candidate_text(LD.ONE_JUDGE_STOP_SENTENCE_IN_SCOPE), LD.ONE_JUDGE_STOP_SENTENCE_IN_SCOPE)
            self.assertEqual(LD.candidate_text(LD.ONE_JUDGE_STOP_SENTENCE_OUT_OF_SCOPE), LD.ONE_JUDGE_STOP_SENTENCE_OUT_OF_SCOPE)
            r = [LD.OpenRead(M, 2, None, "item%d" % k) for k in range(1, 5)]      # at least 4 scored reads and a stopping-test reason
            self.assertEqual(LD.one_judge_stop_sentence(r, 11, SQ.MODE_FULL, reason=SQ.REASON_ONE_SIDED), LD.ONE_JUDGE_STOP_SENTENCE_IN_SCOPE)
            self.assertEqual(LD.one_judge_stop_sentence(r, 12, SQ.MODE_FULL, reason=SQ.REASON_ONE_SIDED), LD.ONE_JUDGE_STOP_SENTENCE_OUT_OF_SCOPE)
        with mock.patch.object(LD, "ONE_JUDGE_WORDING_APPROVED", False):      # the guard still marks the text if the flag is set back to False
            self.assertTrue(LD.candidate_text("x").startswith(LD.CANDIDATE_MARKER))

    def test_the_two_constants_are_used_only_through_candidate_text(self):
        src = (TREE / "aim" / "deploy" / "ladder.py").read_text(encoding="utf-8").splitlines()
        for name in ("L4D_ONE_JUDGE_TEXT", "ONE_JUDGE_SEVERITY_NOTE", "ONE_JUDGE_STOP_SENTENCE_IN_SCOPE", "ONE_JUDGE_STOP_SENTENCE_OUT_OF_SCOPE"):
            for i, l in enumerate(src, 1):
                if name not in l or l.startswith("#") or l.startswith(name + " = "):
                    continue
                self.assertIn("candidate_text(" + name + ")", l, "ladder.py line %d uses %s outside candidate_text" % (i, name))
            self.assertTrue(any(l.startswith(name + " = ") for l in src))

    def test_the_readme_carries_the_final_stop_settings_bullet_without_the_candidate_prefix(self):
        # The final bullet word for word, with the CANDIDATE prefix removed and ONE_JUDGE_WORDING_APPROVED True; the run output carries no marker
        readme = (TREE / "README.md").read_text(encoding="utf-8")
        self.assertIn("- Stop settings. This open pack ships its own stop config", readme)
        self.assertNotIn("slower but valid", readme)
        self.assertNotIn("stop_note", readme)


if __name__ == "__main__":
    unittest.main()
