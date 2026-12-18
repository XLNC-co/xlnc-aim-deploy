"""Tests of the public judge picker (pool from the calibration pack, seating, failover). Standard library unittest only.

Everything runs on files written to a temporary folder (routes and a provider listing made from the pack's own judge ids);
the pack is the one shipped in packs/. No network, no clock, no keys.
"""
import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))

from aim.deploy import pool_picker as JP       # noqa: E402
from aim.deploy import pool_wiring as PF    # noqa: E402
from aim.deploy import pool_pack as PP        # noqa: E402

PACK_PATH = TREE / "packs" / "rc-frozen-20261025-l8l12" / "RC_FROZEN_20261025_L8L12.json"
RUN_END = "2026-12-10T16:00:00+00:00"
AT = "2026-12-10T12:00:00+00:00"
M = "mistral-small-3-2-24b-instruct"
G = "z-ai-glm-5-3-flash"
D17 = "deepseek-v4-1-flash-1017"
DF = "test-judge-k"     # synthetic: stands in for a fourth judge, see widen()
H = "test-judge-h"       # synthetic: stands in for a fifth judge, see widen()
UNKNOWN = "dependence unknown, not independent"


def widen(pack):
    """Tests only. The shipped pack lists the three open judges, so L12 has no pool and L11 cannot seat two judges. The picker's
    mechanics (failover at L11 and L12, a pair that may not sit together) still need a wider pool, so these tests add two
    synthetic judges, H and DF, to a copy of the pack, in the places a wider pool would put them. The shipped pack is not changed."""
    p = copy.deepcopy(pack)
    p["judge_pool"] = {"10": [M, G, D17], "11": [H, DF, M, D17], "12": [H, DF]}
    rows = {r["id"]: r for r in p["judges"]}
    rows[M]["levels"]["11"]["pool_position"] = 3
    rows[D17]["levels"]["11"]["pool_position"] = 4
    new = [{"family": "test-h", "id": H, "levels": {"11": {"pool_position": 1, "tie_group": 0, "use_label": "test"},
                                                    "12": {"pool_position": 1, "tie_group": 0, "use_label": "test"}}},
           {"family": "test-df", "id": DF, "levels": {"11": {"pool_position": 2, "tie_group": 0, "use_label": "test"},
                                                      "12": {"pool_position": 2, "tie_group": 1, "use_label": "test"}}}]
    p["judges"] = list(rows.values()) + new
    ps = p["pool_seating"]
    ps["dependence_unknown_pairs"]["11"] = [
        {"judges": sorted([DF, D17]), "label": UNKNOWN, "reason": PF.PAIR_TOO_THIN + ": test pair"}] + ps["dependence_unknown_pairs"]["11"]
    fr = ps["seat_rules"]["pcm_frame_judges"]
    ps["seat_rules"]["pcm_frame_judges"] = sorted(fr + [H, DF])
    return p


def routes_for(pack):
    ids = sorted({j for v in pack["judge_pool"].values() for j in v})
    return {j: {"provider": "hosted", "model_id": j, "removes_at": None} for j in ids}


def listing_without(routes, drop=()):
    have = [r["model_id"] for r in routes.values() if r["model_id"] not in set(drop)]
    return lambda model: None if model in have else f"{model} is not listed"


def design_and_seating(pack, levels, seats=1, drop=(), rules=None):
    rules = rules or PP.rules_from_pack(pack)
    routes = routes_for(pack)
    design = PF.build_design(pack, levels, routes, seats=seats, rules=rules)
    listed = listing_without(routes, drop)
    seating = PF.launch(design, routes, listed, rules=rules, run_end=RUN_END)
    return design, seating, routes, listed, rules


def with_min_seated(pack, n):
    p = copy.deepcopy(pack)
    p["pool_seating"]["seat_rules"]["min_seated_per_order"] = n
    return p


def run_failovers(pack, level, retire, seats=1):
    """Launch, then retire the judges in turn; returns the list of (judge, seated_after or the pause code)."""
    design, seating, routes, listed, rules = design_and_seating(pack, [level], seats=seats)
    avail = PF.deploy_availability(design, routes, listed, rules, run_end=RUN_END)
    pool = design["judge_pool"]
    state = JP.new_state(pool, seating, 1, AT)
    plan = [JP.PlannedRead(0, "item", "person", j, level) for j in seating["seated"][str(level)]]
    out = []
    for j in retire:
        before = json.dumps(state, sort_keys=True)
        try:
            ev = JP.failover(pool, design, state, j, {"code": "TEST", "detail": ""}, avail, plan, lambda i: False, AT)
            out.append((j, ev["seated_after"][str(level)]))
        except JP.PoolError as exc:
            out.append((j, exc.code))
            assert json.dumps(state, sort_keys=True) == before, "state must be untouched when the pool is exhausted"
    return out


class PackData(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pack = PP.load_pack(PACK_PATH)

    def test_pool_order_is_the_certified_order(self):
        self.assertEqual(self.pack["judge_pool"], {"10": [M, G, D17], "11": [M, D17], "12": []})

    def test_tie_groups_are_in_sequence(self):
        ties = {}
        for row in self.pack["judges"]:
            for lv, cell in row["levels"].items():
                ties[(lv, row["id"])] = cell["tie_group"]
        for lv, ids in self.pack["judge_pool"].items():
            groups = [ties[(lv, j)] for j in ids]
            if groups:
                self.assertEqual(groups[0], 0)
            self.assertTrue(all(b - a in (0, 1) for a, b in zip(groups, groups[1:])), (lv, groups))

    def test_unknown_dependence_pairs_are_labeled_and_apart(self):
        ps = self.pack["pool_seating"]
        self.assertEqual(ps["dependence_unknown_label"], UNKNOWN)
        self.assertEqual(self.pack["rater_pair_terms"], [])
        got = {lv: [tuple(p["judges"]) for p in ps["dependence_unknown_pairs"][lv]] for lv in ("10", "11", "12")}
        self.assertEqual(got["10"], [(D17, M), (D17, G)])
        self.assertEqual(got["11"], [(D17, M)])
        self.assertEqual(got["12"], [])
        for pairs in ps["dependence_unknown_pairs"].values():
            for p in pairs:
                self.assertEqual(p["label"], UNKNOWN)
                self.assertTrue(p["reason"].startswith(PF.PAIR_TOO_THIN))

    def test_the_pack_lists_only_the_three_open_judges(self):
        open_judges = {M, G, D17}
        ps = self.pack["pool_seating"]
        self.assertEqual({j for v in self.pack["judge_pool"].values() for j in v}, open_judges)
        self.assertEqual({r["id"] for r in self.pack["judges"]}, open_judges)
        self.assertEqual(set(ps["seat_rules"]["pcm_frame_judges"]), open_judges)
        self.assertEqual(ps["aliases"], {})
        for pairs in ps["dependence_unknown_pairs"].values():
            for p in pairs:
                self.assertTrue(set(p["judges"]) <= open_judges)

    def test_pack_holds_no_severity_or_price(self):
        text = json.dumps(self.pack).lower()
        for word in ("price", "usd", "severity_value", "host"):
            self.assertNotIn(word, text)

    def test_the_picker_has_no_ranking_code(self):
        self.assertFalse(hasattr(JP, "rank_at"))
        self.assertFalse(hasattr(JP, "build_pool"))


class Seating(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pack = widen(PP.load_pack(PACK_PATH))

    def test_one_judge_per_level_by_default(self):
        for level, first in ((10, M), (11, H), (12, H)):
            _d, seating, *_ = design_and_seating(self.pack, [level])
            self.assertEqual(seating["seated"], {str(level): [first]}, level)

    def test_first_reachable_member_is_taken_when_earlier_ones_are_not_listed(self):
        cases = {(10, (M,)): G, (10, (M, G)): D17, (11, (H,)): DF, (11, (H, DF)): M, (12, (H,)): DF}
        for (level, drop), want in cases.items():
            _d, seating, *_ = design_and_seating(self.pack, [level], drop=drop)
            self.assertEqual(seating["seated"], {str(level): [want]}, (level, drop))

    def test_two_seats_never_seat_the_unknown_dependence_pair_together_at_l11(self):
        _d, seating, *_ = design_and_seating(self.pack, [11], seats=2, drop=(H, M))
        self.assertEqual(seating["seated"]["11"], [DF])
        why = [s["reason"] for s in seating["skipped"] if s["judge_id"] == D17]
        self.assertTrue(why and why[0].startswith("NEVER_TOGETHER"), why)

    def test_a_pool_that_cannot_link_levels_is_refused(self):
        with self.assertRaises(JP.PoolError) as ctx:
            design_and_seating(self.pack, [10, 11, 12])
        self.assertEqual(ctx.exception.code, JP.POOL_INVALID)

    def test_seats_must_be_a_positive_integer(self):
        for bad in (0, -1, True, "1"):
            with self.assertRaises(JP.PoolError):
                PF.build_design(self.pack, [11], routes_for(self.pack), seats=bad, rules=PP.rules_from_pack(self.pack))

    def test_a_member_without_a_route_is_not_silently_dropped(self):
        routes = routes_for(self.pack)
        del routes[M]
        with self.assertRaises(JP.PoolError):
            PF.build_design(self.pack, [11], routes, seats=1, rules=PP.rules_from_pack(self.pack))

    def test_a_member_on_another_provider_is_skipped_as_unreachable(self):
        routes = routes_for(self.pack)
        routes[H]["provider"] = "elsewhere"
        rules = PP.rules_from_pack(self.pack)
        design = PF.build_design(self.pack, [11], routes, seats=1, rules=rules)
        seating = PF.launch(design, routes, listing_without(routes), rules=rules, run_end=RUN_END)
        self.assertEqual(seating["seated"]["11"], [DF])
        self.assertTrue(seating["skipped"][0]["reason"].startswith(JP.SKIP_UNREACHABLE_PROVIDER))

    def test_run_end_without_a_zone_is_refused(self):
        design, _s, routes, listed, rules = design_and_seating(self.pack, [11])
        with self.assertRaises(PF.RunEndNotZoned):
            PF.launch(design, routes, listed, rules=rules, run_end="2026-12-11T00:00:00")

    def test_a_route_that_is_removed_before_the_run_ends_is_skipped(self):
        routes = routes_for(self.pack)
        routes[H]["removes_at"] = "2026-12-10T15:00:00+00:00"
        rules = PP.rules_from_pack(self.pack)
        design = PF.build_design(self.pack, [12], routes, seats=1, rules=rules)
        seating = PF.launch(design, routes, listing_without(routes), rules=rules, run_end=RUN_END)
        self.assertEqual(seating["seated"]["12"], [DF])
        self.assertTrue(seating["skipped"][0]["reason"].startswith(PF.SKIP_REMOVES_BEFORE_RUN_END))


class Failover(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pack = widen(PP.load_pack(PACK_PATH))

    def test_l10_failover_after_each_position(self):
        self.assertEqual(run_failovers(self.pack, 10, [M, G]), [(M, [G]), (G, JP.POOL_EXHAUSTED)])

    def test_l11_failover_after_each_position(self):
        # the fourth member, deepseek-v4-1-flash-1017, is never taken after the other made-up judge or mistral has read
        got = run_failovers(self.pack, 11, [H, DF, M])
        self.assertEqual(got, [(H, [DF]), (DF, [M]), (M, JP.POOL_EXHAUSTED)])

    def test_l11_too_thin_refusal_is_recorded_in_the_failover_event(self):
        design, seating, routes, listed, rules = design_and_seating(self.pack, [11], seats=2)
        pool = design["judge_pool"]
        state = JP.new_state(pool, seating, 1, AT)
        avail = PF.deploy_availability(design, routes, listed, rules, run_end=RUN_END)
        plan = [JP.PlannedRead(i, "item", "person", j, 11) for i, j in enumerate(seating["seated"]["11"])]
        JP.failover(pool, design, state, H, {"code": "TEST"}, avail, plan, lambda i: False, AT)
        ev = JP.failover(pool, design, state, DF, {"code": "TEST"}, avail, plan, lambda i: False, AT)
        self.assertEqual(ev["seated_after"]["11"], [M])
        why = [s["reason"] for s in ev["skipped"] if s["judge_id"] == D17]
        self.assertTrue(why and why[0].startswith("NEVER_TOGETHER"), why)

    def test_l12_failover_down_to_none(self):
        self.assertEqual(run_failovers(self.pack, 12, [H, DF]), [(H, [DF]), (DF, JP.POOL_EXHAUSTED)])

    def test_two_seats_l12_down_to_one_then_none(self):
        self.assertEqual(run_failovers(self.pack, 12, [H, DF], seats=2), [(H, [DF]), (DF, JP.POOL_EXHAUSTED)])

    def test_one_seat_of_two_pauses_the_order_when_two_are_required(self):
        pack = with_min_seated(self.pack, 2)
        _d, seating, _r, _l, rules = design_and_seating(pack, [12], seats=2, drop=(H,), rules=PP.rules_from_pack(pack))
        st = PF.order_status(seating["seated"], rules, seating=seating, run_end=RUN_END)["12"]
        self.assertEqual(st["status"], PF.ORDER_PAUSED_AWAITING_JUDGES)
        self.assertIn("seats 1 of 2", st["reason"])

    def test_one_seat_is_enough_when_one_is_required(self):
        _d, seating, _r, _l, rules = design_and_seating(self.pack, [12], seats=2, drop=(H,))
        self.assertEqual(PF.order_status(seating["seated"], rules, seating=seating, run_end=RUN_END)["12"]["status"],
                         PF.ORDER_OK)

    def test_none_left_is_pool_exhausted(self):
        with self.assertRaises(JP.PoolExhausted) as ctx:
            design_and_seating(self.pack, [12], drop=(H, DF))
        self.assertEqual(ctx.exception.code, JP.POOL_EXHAUSTED)

    def test_state_round_trips_through_the_run_folder(self):
        design, seating, routes, listed, rules = design_and_seating(self.pack, [11])
        pool = design["judge_pool"]
        state = JP.new_state(pool, seating, 1, AT)
        avail = PF.deploy_availability(design, routes, listed, rules, run_end=RUN_END)
        JP.failover(pool, design, state, H, {"code": "TEST"}, avail, [JP.PlannedRead(0, "i", "p", H, 11)],
                    lambda i: False, AT)
        with tempfile.TemporaryDirectory() as d:
            JP.write_state(Path(d), state)
            self.assertEqual(JP.load_state(Path(d), pool), json.loads(json.dumps(state)))
            other = copy.deepcopy(pool)
            other["seats_per_order"] = 2
            with self.assertRaises(JP.PoolError):
                JP.load_state(Path(d), other)


class Cli(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pack = widen(PP.load_pack(PACK_PATH))
        cls.dir = tempfile.TemporaryDirectory()
        d = Path(cls.dir.name)
        routes = routes_for(cls.pack)
        (d / "routes.json").write_text(json.dumps({"schema": "aim.deploy.pool_failover_judge_routes.v1", "routes": routes}))
        (d / "listing.json").write_text(json.dumps({"data": [{"id": r["model_id"]} for r in routes.values()]}))
        (d / "pack.json").write_text(json.dumps(cls.pack))
        cls.d = d

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def run_cli(self, *extra, levels="11", seats=None):
        cmd = [sys.executable, "-B", "-m", "aim.deploy.tools.pool_seating", "--pack", str(self.d / "pack.json"),
               "--routes", str(self.d / "routes.json"), "--listing", str(self.d / "listing.json"),
               "--levels", levels, "--run-end", RUN_END]
        if seats:
            cmd += ["--seats", str(seats)]
        cmd += list(extra)
        r = subprocess.run(cmd, cwd=str(TREE), capture_output=True, text=True)
        return r.returncode, r.stdout, r.stderr

    def test_default_is_one_judge_and_exit_zero(self):
        rc, out, _ = self.run_cli()
        doc = json.loads(out)
        self.assertEqual((rc, doc["seats_per_order"], doc["order_status"]["11"]["seated"]), (0, 1, [H]))

    def test_exhausted_pool_exits_three_with_pool_exhausted(self):
        rc, out, _ = self.run_cli("--drop", f"{H},{DF}", levels="12")
        doc = json.loads(out)
        self.assertEqual((rc, doc["pause"]), (3, JP.POOL_EXHAUSTED))
        self.assertEqual(doc["order_status"]["12"]["status"], PF.ORDER_PAUSED_AWAITING_JUDGES)

    def test_a_level_outside_the_offer_pauses(self):
        rc, out, _ = self.run_cli(levels="9")
        self.assertEqual((rc, json.loads(out)["pause"]), (3, PF.LEVEL_NOT_OFFERED))

    def test_refusals_exit_64_with_nothing_on_stdout(self):
        for extra in (["--help"], ["-h"], ["positional"], ["--seats", "2", "--seats", "3"], ["--drop"]):
            rc, out, err = self.run_cli(*extra)
            self.assertEqual((rc, out), (64, ""), extra)
            self.assertIn("refused", err)

    def test_same_output_twice(self):
        a = self.run_cli("--drop", H, seats=2)
        b = self.run_cli("--drop", H, seats=2)
        self.assertEqual(a, b)


class Imports(unittest.TestCase):
    """The picker needs numpy and the standard library only, and nothing outside aim.deploy."""
    FILES = ("pool_picker.py", "pool_wiring.py", "pool_pack.py", "connectivity.py", "tools/pool_seating.py")
    STD = {"copy", "hashlib", "itertools", "json", "os", "sys", "typing", "pathlib", "dataclasses", "datetime",
           "__future__", "numpy"}

    def test_imports(self):
        import ast
        for name in self.FILES:
            tree = ast.parse((TREE / "aim" / "deploy" / name).read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                mods = []
                if isinstance(node, ast.Import):
                    mods = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom):
                    mods = [node.module or ""]
                for m in mods:
                    ok = m.split(".")[0] in self.STD or m.startswith("aim.deploy")
                    self.assertTrue(ok, (name, m))


if __name__ == "__main__":
    unittest.main()
