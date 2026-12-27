# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC. Patent pending.
"""Offline tests for precision-gated escalation of Passive MHC v3.0."""
import ast
import json
import math
import sys
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))

from aim.deploy import dual_mcpk as dm  # noqa: E402
from aim.deploy import precision_escalation as pe  # noqa: E402


def doc(paragraphs, words):
    return "\n\n".join(" ".join(["word"] * words) for _ in range(paragraphs))


def judges(n=10):
    return [
        {"judge_id": "J%02d" % i, "mcpk_judge": 1.0 - i / 20.0,
         "provider": "provider-%d" % (i % 3), "calibrated": True}
        for i in range(n)
    ]


def initial(offset=0.0, k=8):
    p = pe.passive_precision(4, 1, k)
    return {
        "theta_logit": p["cut_logit"] + offset,
        "se_theta_logit": p["se_theta_logit"],
        "target_boundary": "12|13",
        "cut_logit": p["cut_logit"],
        "se_cut_logit": p["se_cut_logit"],
    }


class GateTests(unittest.TestCase):
    def test_certainty_levels(self):
        base = initial()
        comb = math.sqrt(base["se_theta_logit"] ** 2 + base["se_cut_logit"] ** 2)
        for certainty in (0.80, 0.95, 0.99):
            hw = pe.Z_VALUES[certainty] * comb
            inside = pe.precision_gate(initial(hw - 0.001), mode="auto", certainty=certainty)
            outside = pe.precision_gate(initial(hw + 0.001), mode="auto", certainty=certainty)
            self.assertTrue(inside["triggered"])
            self.assertFalse(outside["triggered"])
            self.assertAlmostEqual(inside["se_comb"], comb)
            self.assertAlmostEqual(inside["hw"], hw)
        middle = initial(1.5)
        self.assertFalse(pe.precision_gate(middle, mode="auto", certainty=0.80)["triggered"])
        self.assertFalse(pe.precision_gate(middle, mode="auto", certainty=0.95)["triggered"])
        self.assertTrue(pe.precision_gate(middle, mode="auto")["triggered"])

    def test_modes(self):
        x = initial()
        self.assertFalse(pe.precision_gate(x)["triggered"])
        self.assertFalse(pe.precision_gate(x, mode="off", opted_in=True)["triggered"])
        self.assertTrue(pe.precision_gate(x, mode="opt_in", opted_in=True)["triggered"])
        self.assertTrue(pe.precision_gate(x, mode="auto")["triggered"])
        for mode in ("off", "opt_in"):
            p = pe.plan_escalation(x, doc(3, 400), mode=mode)
            self.assertEqual(p["extra_calls"], 0)
            self.assertEqual(p["call_multiplier"], 1.0)

    def test_nearest_filter_and_width_target(self):
        x = initial()
        x.pop("target_boundary")
        x.pop("cut_logit")
        x.pop("se_cut_logit")
        self.assertEqual(pe.precision_gate(x, mode="auto")["target_boundary"], "12|13")
        g = pe.precision_gate(x, mode="auto", target_boundaries=["11|12"])
        self.assertEqual(g["target_boundary"], "11|12")
        g = pe.precision_gate(initial(), mode="auto", target_boundaries=["11|12"])
        self.assertFalse(g["triggered"])
        self.assertEqual(g["reason"], "boundary_filtered")
        far = initial(3.0)
        self.assertFalse(pe.precision_gate(far, mode="auto")["triggered"])
        self.assertTrue(pe.precision_gate(far, mode="auto", max_hw_logit=1.0)["triggered"])

    def test_cut_floor_and_validation(self):
        x = initial()
        x["se_cut_logit"] = 0.01
        g = pe.precision_gate(x, mode="auto")
        self.assertEqual(g["se_cut_logit"], 0.2147)
        for bad in (
            {"mode": "always"}, {"certainty": 0.90}, {"max_judges": 3},
            {"max_sections": 4}, {"max_extra_calls": -1}, {"max_hw_logit": 0},
        ):
            with self.assertRaises(pe.PrecisionEscalationError):
                pe.EscalationConfig(**bad)
        with self.assertRaises(pe.PrecisionEscalationError):
            pe.precision_gate(dict(initial(), theta_logit=float("nan")))

    def test_budget_caps(self):
        x = initial()
        text = doc(3, 400)
        full = pe.plan_escalation(x, text, mode="auto")
        self.assertEqual((full["J"], full["M"]), (8, 3))
        self.assertEqual(full["extra_calls"], 48)
        for cap in (0, 3, 4, 8, 16, 24, 32, 36, 47, 48):
            p = pe.plan_escalation(x, text, mode="auto", max_extra_calls=cap)
            self.assertLessEqual(p["extra_calls"], cap)
            self.assertEqual(p["total_calls"], p["baseline_calls"] + p["extra_calls"])
            assigned = sum(a["reads"] for u in p["units"] for a in u["assignments"])
            self.assertEqual(assigned, p["extra_calls"])
        zero = pe.plan_escalation(x, text, mode="auto", max_extra_calls=0)
        self.assertFalse(zero["escalated"])
        self.assertEqual(zero["status"], "budget_exhausted")

    def test_non_triggered_plan_has_zero_extra_calls(self):
        p = pe.plan_escalation(initial(3.0), doc(3, 400), mode="auto")
        self.assertFalse(p["triggered"])
        self.assertEqual((p["baseline_calls"], p["extra_calls"], p["total_calls"]), (8, 0, 8))

    def test_disabled_paths(self):
        p = pe.plan_escalation(initial(), doc(3, 400), mode="auto", max_judges=4, max_sections=1)
        self.assertFalse(p["escalated"])
        self.assertEqual(p["extra_calls"], 0)


class JudgeTests(unittest.TestCase):
    def test_widening_four_six_eight(self):
        pool = judges()
        ids = [j["judge_id"] for j in pool[:4]]
        for size in (4, 6, 8):
            p = pe.widen_judge_panel(ids, list(reversed(pool)), max_judges=size)
            self.assertEqual(p["J"], size)
            self.assertEqual(p["judge_ids"], [j["judge_id"] for j in pool[:size]])
            self.assertEqual(len(set(p["judge_ids"])), size)
        six = pe.widen_judge_panel(ids, pool, max_judges=6)
        self.assertEqual(six["failover"][0]["judge_id"], "J06")

    def test_failover_ranking_and_duplicates(self):
        pool = judges()
        pool[5]["available"] = False
        pool[6]["calibrated"] = False
        pool.append(dict(pool[7]))
        p = pe.widen_judge_panel(
            [j["judge_id"] for j in pool[:4]], pool, max_judges=8, unavailable=["J04"]
        )
        self.assertEqual([j["judge_id"] for j in p["added_judges"]], ["J07", "J08", "J09"])
        self.assertTrue(p["pool_exhausted"])
        self.assertEqual(p["J"], 7)

    def test_small_pools(self):
        for n in (4, 5, 6, 7):
            pool = judges(n)
            p = pe.widen_judge_panel([j["judge_id"] for j in pool[:4]], pool, max_judges=8)
            self.assertEqual(p["J"], n)
            self.assertEqual(p["shortfall"], 8 - n)
            plan = pe.plan_escalation(
                initial(), doc(1, 100), mode="auto", judges=pool,
                initial_judges=[j["judge_id"] for j in pool[:4]],
            )
            self.assertEqual(plan["J"], n)

    def test_diversity(self):
        pool = judges(8)
        for j in pool:
            j["provider"] = "a"
        pool[7]["provider"] = "b"
        ids = [j["judge_id"] for j in pool[:4]]
        strict = pe.widen_judge_panel(ids, pool, max_judges=6)
        diverse = pe.widen_judge_panel(ids, pool, max_judges=6, prefer_diversity=True)
        self.assertEqual([j["judge_id"] for j in strict["added_judges"]], ["J04", "J05"])
        self.assertEqual([j["judge_id"] for j in diverse["added_judges"]], ["J07", "J04"])

    def test_canonical_default_pool(self):
        calibrated = pe.calibrated_judges("12|13")
        self.assertGreaterEqual(len(calibrated), 8)
        scores = [j["mcpk_judge"] for j in calibrated]
        self.assertEqual(scores, sorted(scores, reverse=True))
        p = pe.widen_judge_panel(max_judges=8)
        self.assertEqual(p["judge_ids"], [j["judge_id"] for j in calibrated[:8]])
        pool = {
            "orders": {
                "12": {
                    "members": [
                        {"judge_id": j["judge_id"], "provider": j["provider"]} for j in calibrated
                    ],
                    "never_together": [{
                        "judges": [calibrated[0]["judge_id"], calibrated[4]["judge_id"]],
                        "reason": "test",
                    }],
                }
            }
        }
        q = pe.widen_judge_panel(
            [j["judge_id"] for j in calibrated[:4]], pool, max_judges=6
        )
        self.assertEqual(
            [j["judge_id"] for j in q["added_judges"]],
            [calibrated[5]["judge_id"], calibrated[6]["judge_id"]],
        )

    def test_canonical_candidate_objects_and_duplicate_initial(self):
        pool = [dm.JudgeCandidate("J%d" % i, mcpk_judge=-0.1 * i) for i in range(8)]
        p = pe.widen_judge_panel(pool[:4], pool, max_judges=8)
        self.assertEqual(p["J"], 8)
        with self.assertRaises(pe.PrecisionEscalationError):
            pe.widen_judge_panel(["J0", "J0", "J1", "J2"], pool)


class DocumentTests(unittest.TestCase):
    def test_split_sizes_and_paragraphs(self):
        for paragraphs, words, expected in ((1, 599, 1), (2, 300, 2), (3, 299, 2), (3, 300, 3)):
            text = doc(paragraphs, words)
            sections = pe.split_document(text)
            self.assertEqual(len(sections), expected)
            self.assertEqual("".join(s["text"] for s in sections), text)
            self.assertEqual(sum(s["word_count"] for s in sections), paragraphs * words)
            for a, b in zip(sections, sections[1:]):
                self.assertEqual(a["end"], b["start"])
            if expected > 1:
                self.assertTrue(all(s["split_method"] == "paragraph" for s in sections))

    def test_short_text_and_fallback(self):
        self.assertEqual(len(pe.split_document("")), 1)
        self.assertEqual(len(pe.split_document(doc(1, 50))), 1)
        text = "  " + " ".join(["word"] * 950) + "  "
        sections = pe.split_document(text)
        self.assertEqual(len(sections), 3)
        self.assertEqual("".join(s["text"] for s in sections), text)
        self.assertTrue(all(s["split_method"] == "word" for s in sections))
        self.assertEqual(len(pe.split_document(text, max_sections=1)), 1)
        self.assertEqual(len(pe.split_document(text, min_section_words=500)), 1)
        self.assertEqual(
            len(pe.split_document(doc(2, 100), two_section_min_words=200,
                                  three_section_min_words=300, min_section_words=100)),
            2,
        )

    def test_inverse_variance_aggregation(self):
        rows = [
            {"id": "a", "theta_logit": 1.0, "se_theta_logit": 0.2},
            {"id": "b", "theta_logit": 2.0, "fisher_information": 25.0 / 4.0},
        ]
        a = pe.aggregate_mhc(rows)
        w = [25.0, 6.25]
        self.assertAlmostEqual(a["theta_logit"], (w[0] * 1.0 + w[1] * 2.0) / sum(w))
        self.assertAlmostEqual(a["se_theta_logit"], math.sqrt(1.0 / sum(w)))
        self.assertAlmostEqual(a["se_comb"], math.sqrt(1.0 / sum(w) + 0.2147 ** 2))
        self.assertEqual(a["scale_id"], "MHC")

    def test_shared_components_match_model(self):
        for j in (4, 6, 8):
            for m in (2, 3):
                for k in (8, 12, 16):
                    unit = pe.passive_precision(j, 1, k)
                    rows = [
                        {"id": i, "theta_logit": 1.8, "variance_components": unit["variance_components"]}
                        for i in range(m)
                    ]
                    a = pe.aggregate_mhc(rows)
                    expected = pe.passive_precision(j, m, k)
                    self.assertAlmostEqual(a["se_theta_logit"], expected["se_theta_logit"])
                    self.assertAlmostEqual(a["hw99"], expected["hw99"])

    def test_scope_distinction(self):
        rows = [
            {"id": "a", "theta_logit": 1.0, "se_theta_logit": 0.3},
            {"id": "b", "theta_logit": 2.5, "se_theta_logit": 0.3},
        ]
        single = pe.aggregate_mhc(rows[:1])
        multi = pe.aggregate_mhc(rows)
        performer = pe.aggregate_performer_samples(rows)
        self.assertEqual(single["measurement_scope"], "single_text")
        self.assertEqual(multi["measurement_scope"], "single_document_multi_section")
        self.assertEqual(performer["measurement_scope"], "multi_sample_performer")
        self.assertIn("not a multi-sample estimate", multi["disclosure"])
        self.assertGreater(performer["se_theta_logit"], multi["se_theta_logit"])
        for result in (single, multi, performer):
            self.assertGreater(result["hw99"], pe.Z_VALUES[0.99] * 0.2147)

    def test_reject_invalid_aggregation(self):
        row = {"id": "a", "theta_logit": 1.0, "se_theta_logit": 0.3}
        with self.assertRaises(pe.PrecisionEscalationError):
            pe.aggregate_mhc([row, dict(row)])
        with self.assertRaises(pe.PrecisionEscalationError):
            pe.aggregate_mhc([dict(row, scale_id="other")])
        with self.assertRaises(pe.PrecisionEscalationError):
            pe.aggregate_performer_samples([row])


class ExecutionTests(unittest.TestCase):
    def test_execute_sections_independently(self):
        seen = []

        def score(judge, text):
            seen.append((judge, text))
            return 1.5

        def estimate(unit):
            return sum(r["value"] for r in unit["reads"]) / len(unit["reads"])

        text = "\n\n".join(" ".join([name] * 400) for name in ("first", "second", "third"))
        out = pe.execute_precision_escalation(
            initial(), text, score_read=score, estimate=estimate, mode="auto"
        )
        self.assertEqual(out["measurement_scope"], "single_document_multi_section")
        self.assertEqual(out["extra_calls"], len(seen))
        self.assertEqual(out["extra_calls"], 48)
        self.assertEqual(len(set(t for _, t in seen)), 3)
        self.assertAlmostEqual(out["theta_logit"], 1.5)

    def test_no_callback_when_not_triggered(self):
        def fail(*args):
            raise AssertionError("callback should not run")

        out = pe.execute_precision_escalation(
            initial(3.0), doc(3, 400), score_read=fail, estimate=fail, mode="auto"
        )
        self.assertEqual(out["extra_calls"], 0)

    def test_runtime_failover(self):
        pool = judges()
        ids = [j["judge_id"] for j in pool[:4]]

        def score(judge, text):
            if judge == "J04":
                raise pe.JudgeReadError("unavailable")
            return 2.0

        out = pe.execute_precision_escalation(
            initial(), doc(1, 100), score_read=score, estimate=lambda u: 2.0,
            mode="auto", judges=pool, initial_judges=ids, max_judges=6,
        )
        self.assertTrue(out["escalated"])
        self.assertEqual(out["judge_ids"], ["J00", "J01", "J02", "J03", "J06", "J05"])
        self.assertEqual(out["extra_calls"], 5)
        self.assertEqual(len(out["failover_events"]), 1)

        capped = pe.execute_precision_escalation(
            initial(), doc(1, 100), score_read=score, estimate=lambda u: 2.0,
            mode="auto", judges=pool, initial_judges=ids, max_judges=6, max_extra_calls=4,
        )
        self.assertFalse(capped["escalated"])
        self.assertEqual(capped["extra_calls"], 4)
        self.assertEqual(capped["status"], "budget_exhausted_during_execution")

    def test_fixed_k_policy(self):
        out = pe.execute_precision_escalation(
            initial(), doc(1, 100), score_read=lambda j, t: 1.8,
            estimate=lambda u: 1.8, mode="auto", read_policy="fixed_k",
        )
        self.assertEqual(out["J"], 8)
        self.assertEqual(out["effective_K"], 8)
        self.assertEqual(out["extra_calls"], 8)
        self.assertAlmostEqual(out["hw99"], pe.passive_precision(8, 1, 8)["hw99"])


class BenchmarkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = pe.run_benchmark(trials=100, n_texts=60)

    def test_sealed_parity(self):
        data = json.loads((TREE / "data" / "mhc_passive_narrowband_v3.json").read_text())
        rows = [r for r in data["single_output_se1_99pct_summary"] if r["upper_cut"] == "12|13"]
        self.assertEqual(len(rows), 4)
        for sealed in data["single_output_se1_99pct_summary"]:
            for k in (8, 12, 16):
                p = pe.passive_precision(sealed["J"], sealed["M"], k, boundary=sealed["upper_cut"])
                self.assertAlmostEqual(p["se_theta_logit"], sealed["se1_k%d" % k], delta=0.0001)
                self.assertAlmostEqual(p["hw99"], sealed["hw99_comb_k%d" % k], delta=0.0001)
        self.assertAlmostEqual(pe.passive_precision()["hw99"], 1.8160, delta=0.0001)

    def test_benchmark_grid(self):
        table = self.report["table"]
        expected = {(k, j, m) for k in (8, 12, 16) for j in (4, 6, 8) for m in (1, 2, 3)}
        self.assertEqual({(r["K"], r["J"], r["M"]) for r in table}, expected)
        self.assertEqual(len(table), 27)
        floor = 2.5758293 * 0.2147
        self.assertAlmostEqual(self.report["se_cut_floor_hw99"], floor)
        for r in table:
            for v in (r, r["additive"]):
                self.assertGreater(v["hw99"], floor)
                self.assertAlmostEqual(v["simulated_hw99"] / v["hw99"], 1.0, delta=0.35)
                self.assertEqual(v["total_calls"], v["baseline_calls"] + v["extra_calls"])
                self.assertAlmostEqual(v["call_multiplier"], v["total_calls"] / v["baseline_calls"])

    def test_simulation_calls_and_determinism(self):
        for s in self.report["simulations"]:
            self.assertEqual(s["triggered"]["n"] + s["non_triggered"]["n"], 60)
            self.assertGreater(s["triggered"]["n"], 0)
            self.assertGreater(s["non_triggered"]["n"], 0)
            self.assertEqual(s["non_triggered"]["extra_calls"], 0)
            self.assertGreater(s["triggered"]["extra_calls"], 0)
        a = pe.run_benchmark(trials=2, n_texts=6)
        b = pe.run_benchmark(trials=2, n_texts=6)
        self.assertEqual(a, b)

    def test_summary_is_read_only_and_module_is_offline(self):
        summary = pe.public_summary()
        with self.assertRaises(TypeError):
            summary["default_mode"] = "auto"
        tree = ast.parse((TREE / "aim" / "deploy" / "precision_escalation.py").read_text())
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        self.assertFalse(imported & {"socket", "urllib", "http", "requests", "subprocess"})


class FullPoolTests(unittest.TestCase):
    EXPECTED = {"8|9": 20, "9|10": 19, "10|11": 16, "11|12": 18, "12|13": 14}

    def start(self, boundary, k=8, offset=0.0):
        p = pe.passive_precision(4, 1, k, boundary=boundary)
        return {
            "theta_logit": p["cut_logit"] + offset,
            "se_theta_logit": p["se_theta_logit"],
            "target_boundary": boundary,
        }

    def run_at(self, boundary, text, *, k=8, offset=0.0, score=None, **options):
        calls = []

        def score_read(judge, unit_text):
            calls.append((judge, unit_text))
            if score is not None:
                return score(judge, unit_text)
            return 0.0

        cut = pe.passive_precision(4, 1, k, boundary=boundary)["cut_logit"]
        options.setdefault("max_judges", "all")
        out = pe.execute_precision_escalation(
            self.start(boundary, k, offset), text,
            score_read=score_read, estimate=lambda unit: cut + offset,
            mode="auto", K=k, **options,
        )
        self.assertEqual(out["extra_calls"], len(calls))
        self.assertEqual(out["total_calls"], k + len(calls))
        return out, calls

    def test_full_pool_all_boundaries(self):
        data = json.loads((TREE / "data" / "mhc_passive_narrowband_v3.json").read_text())
        ctx = pe._context()
        self.assertEqual(data["calibration_pack_id"], "cal_2027_01_b9offset_only_r5")
        self.assertEqual(set(self.EXPECTED), {r["upper_cut"] for r in data["single_output_se1_99pct_summary"]})
        for boundary, expected in self.EXPECTED.items():
            with self.subTest(boundary=boundary):
                level = int(boundary.split("|")[0])
                sealed = []
                frame = set(ctx["pack"]["pool_seating"]["seat_rules"]["pcm_frame_judges"])
                for jid in ctx["pack"]["judge_pool"][str(level)]:
                    seat = ctx["seats"].seats.get((jid, level))
                    if (
                        seat is not None and jid in frame and seat.seat_scoring == "SCORED"
                        and seat.status != "retired" and seat.severity_se is not None
                        and seat.mcpk is not None
                    ):
                        sealed.append(jid)
                self.assertEqual(len(sealed), expected)
                pool = pe.calibrated_judges(boundary)
                self.assertEqual([j["judge_id"] for j in pool], sealed)
                legacy = pe.widen_judge_panel(boundary=boundary, max_judges=8)
                for value in ("all", "ALL", "All", expected):
                    panel = pe.widen_judge_panel(boundary=boundary, max_judges=value)
                    self.assertEqual(panel["J"], expected)
                    self.assertEqual(set(panel["judge_ids"]), set(sealed))
                    self.assertEqual(panel["judge_ids"][:8], legacy["judge_ids"])
                    self.assertEqual(panel["failover"], [])
                    self.assertEqual(panel["calibrated_pool_size"], expected)
                    self.assertEqual(panel["effective_pool_size"], expected)
                    scores = [j["mcpk_judge"] for j in panel["panel"]]
                    self.assertEqual(scores, sorted(scores, reverse=True))

                    text = doc(1, 599)
                    out, calls = self.run_at(boundary, text, max_judges=value)
                    self.assertEqual((out["J"], out["M"]), (expected, 1))
                    self.assertEqual(out["judge_ids"], panel["judge_ids"])
                    self.assertEqual(out["measurement_scope"], "single_text")
                    self.assertFalse(out["resolved"])
                    self.assertEqual(out["stop_reason"], "schedule_exhausted")
                    schedule = list(range(6, expected + 1, 2))
                    if schedule[-1] != expected:
                        schedule.append(expected)
                    self.assertEqual([step["J"] for step in out["steps"]], schedule)
                    self.assertEqual(len(calls), 2 * (expected - 4))
                    self.assertEqual({t for _, t in calls}, {text})
                    self.assertFalse({j for j, _ in calls} & set(panel["judge_ids"][:4]))
                    model = pe.passive_precision(expected, 1, 2 * expected, boundary=boundary)
                    self.assertAlmostEqual(out["hw99"], model["hw99"])
                    self.assertEqual(out["se_cut_logit"], model["se_cut_logit"])

    def test_short_text_never_splits(self):
        for boundary, expected in self.EXPECTED.items():
            for k in (8, 12, 16):
                with self.subTest(boundary=boundary, k=k):
                    text = doc(2, 299) + " word"
                    self.assertEqual(len(text.split()), 599)
                    plan = pe.plan_escalation(
                        self.start(boundary, k), text, mode="auto", K=k, max_judges="all"
                    )
                    self.assertEqual(plan["sections"], [])
                    self.assertTrue(all(step["M"] == 1 for step in plan["schedule"]))
                    out, calls = self.run_at(boundary, text, k=k)
                    self.assertEqual((out["J"], out["M"]), (expected, 1))
                    self.assertEqual(out["measurement_scope"], "single_text")
                    self.assertEqual(len(calls), (k // 4) * (expected - 4))
                    self.assertEqual({t for _, t in calls}, {text})
                    self.assertEqual(plan["extra_calls"], out["extra_calls"])

    def test_early_stop_at_each_certainty(self):
        for boundary, expected in self.EXPECTED.items():
            for certainty in (0.80, 0.95, 0.99):
                with self.subTest(boundary=boundary, certainty=certainty):
                    # Resolve at the third escalation step, J=10.
                    before = pe.passive_precision(8, 1, 16, boundary=boundary, certainty=certainty)
                    at = pe.passive_precision(10, 1, 20, boundary=boundary, certainty=certainty)
                    self.assertLess(at["hw"], before["hw"])
                    for sign in (-1, 1):
                        offset = sign * (before["hw"] + at["hw"]) / 2.0
                        out, calls = self.run_at(
                            boundary, doc(1, 300), offset=offset, certainty=certainty
                        )
                        self.assertEqual([s["J"] for s in out["steps"]], [6, 8, 10])
                        self.assertEqual([s["resolved"] for s in out["steps"]], [False, False, True])
                        self.assertLess(out["J"], expected)
                        self.assertTrue(out["resolved"])
                        self.assertEqual(out["stop_reason"], "certainty_reached")
                        self.assertEqual(len(calls), 12)
                        self.assertEqual(out["total_calls"], 20)
                        self.assertEqual([s["extra_calls"] for s in out["steps"]], [4, 8, 12])

    def test_long_documents_combine_full_pool_and_sections(self):
        for boundary, expected in self.EXPECTED.items():
            for paragraphs, words, m in ((2, 350, 2), (3, 400, 3)):
                with self.subTest(boundary=boundary, m=m):
                    text = "\n\n".join(
                        " ".join(["section%d" % i] * words) for i in range(paragraphs)
                    )
                    out, calls = self.run_at(boundary, text)
                    self.assertEqual((out["J"], out["M"]), (expected, m))
                    self.assertEqual(out["measurement_scope"], "single_document_multi_section")
                    self.assertEqual(len(set(out["judge_ids"])), expected)
                    expected_calls = 2 * (expected - 4) + sum(
                        sections * 2 * expected for sections in range(2, m + 1)
                    )
                    self.assertEqual(len(calls), expected_calls)
                    model = pe.passive_precision(expected, m, 2 * expected, boundary=boundary)
                    self.assertAlmostEqual(out["hw99"], model["hw99"])
                    self.assertEqual(out["se_cut_logit"], model["se_cut_logit"])
                    final_sections = pe.split_document(text, max_sections=m)
                    for section in final_sections:
                        self.assertEqual(
                            {j for j, t in calls if t == section["text"]},
                            set(out["judge_ids"]),
                        )

    def test_long_document_stops_before_sections_when_resolved(self):
        boundary = "12|13"
        a = pe.passive_precision(6, 1, 12, boundary=boundary)["hw99"]
        b = pe.passive_precision(4, 1, 8, boundary=boundary)["hw99"]
        out, calls = self.run_at(boundary, doc(3, 400), offset=(a + b) / 2.0)
        self.assertEqual((out["J"], out["M"]), (6, 1))
        self.assertEqual(out["measurement_scope"], "single_text")
        self.assertEqual(len(calls), 4)

    def test_long_document_stops_at_two_sections(self):
        boundary = "12|13"
        single = pe.passive_precision(14, 1, 28, boundary=boundary)["hw99"]
        two = pe.passive_precision(14, 2, 28, boundary=boundary)["hw99"]
        out, calls = self.run_at(boundary, doc(3, 400), offset=(single + two) / 2.0)
        self.assertEqual((out["J"], out["M"]), (14, 2))
        self.assertTrue(out["resolved"])
        self.assertEqual(len(calls), 20 + 56)

    def test_capping_and_configurable_steps(self):
        for boundary, expected in self.EXPECTED.items():
            panel = pe.widen_judge_panel(boundary=boundary, max_judges=100)
            self.assertEqual(panel["J"], expected)
            self.assertEqual(panel["requested_J"], 100)
            self.assertEqual(panel["effective_pool_size"], expected)
            self.assertTrue(panel["capped"])
            out, _ = self.run_at(boundary, doc(1, 100), max_judges=100)
            self.assertEqual(out["J"], expected)
            self.assertEqual(out["effective_max_judges"], expected)
            self.assertTrue(out["capped"])

        out, calls = self.run_at("12|13", doc(1, 100), judge_step=3)
        self.assertEqual([s["J"] for s in out["steps"]], [7, 10, 13, 14])
        self.assertEqual(len(calls), 20)
        out, _ = self.run_at("12|13", doc(1, 100), judge_step=(5, 9, 12))
        self.assertEqual([s["J"] for s in out["steps"]], [5, 9, 12, 14])
        out, calls = self.run_at("12|13", doc(1, 100), max_judges=9)
        self.assertEqual([s["J"] for s in out["steps"]], [6, 8, 9])
        self.assertEqual(len(calls), 10)
        out, calls = self.run_at("12|13", doc(1, 100), max_judges=8, judge_step=2)
        self.assertEqual([s["J"] for s in out["steps"]], [6, 8])
        self.assertEqual(len(calls), 8)
        self.assertEqual(pe.judge_panel_schedule("9|10"), (4, 6, 8, 10, 12, 14, 16, 18, 19))

    def test_excludes_uncalibrated_and_uncredentialed_judges(self):
        boundary = "12|13"
        pool = [dict(j) for j in pe.calibrated_judges(boundary)]
        other = {j["judge_id"] for j in pe.calibrated_judges("8|9")} - {j["judge_id"] for j in pool}
        outsider = sorted(other)[0]
        pool[4]["calibrated"] = False
        pool[5]["credentialed"] = False
        pool[6]["available"] = False
        pool.append({"judge_id": outsider, "mcpk_judge": 100.0, "calibrated": True})
        pool.append({"judge_id": "unknown-judge", "mcpk_judge": 100.0, "calibrated": True})
        panel = pe.widen_judge_panel(judges=pool, boundary=boundary, max_judges="all")
        expected = [j["judge_id"] for i, j in enumerate(pool[:14]) if i not in (4, 5, 6)]
        self.assertEqual(panel["judge_ids"], expected)
        self.assertEqual(panel["effective_pool_size"], 11)
        out, calls = self.run_at(boundary, doc(1, 100), judges=pool)
        self.assertEqual(out["J"], 11)
        self.assertFalse(
            {j for j, _ in calls} & {outsider, "unknown-judge", pool[4]["judge_id"],
                                    pool[5]["judge_id"], pool[6]["judge_id"]}
        )
        with self.assertRaises(pe.PrecisionEscalationError):
            pe.widen_judge_panel(
                [outsider] + [j["judge_id"] for j in pool[1:4]],
                boundary=boundary, max_judges="all",
            )

    def test_stepwise_failover_and_budget(self):
        boundary = "12|13"
        ids = [j["judge_id"] for j in pe.calibrated_judges(boundary)]

        def fail_fifth(judge, text):
            if judge == ids[4]:
                raise pe.JudgeReadError("unavailable")
            return 0.0

        out, calls = self.run_at(boundary, doc(1, 100), score=fail_fifth)
        self.assertEqual(out["J"], 13)
        self.assertEqual(out["judge_ids"], ids[:4] + [ids[6], ids[5]] + ids[7:])
        self.assertEqual(len(out["failover_events"]), 1)
        self.assertEqual(len(calls), 1 + 2 * 9)

        out, calls = self.run_at(boundary, doc(1, 100), max_extra_calls=9)
        self.assertEqual(out["J"], 8)
        self.assertEqual(len(calls), 8)
        self.assertEqual(out["stop_reason"], "budget_exhausted")

        def fail_last(judge, text):
            if judge == ids[-1]:
                raise pe.JudgeReadError("unavailable")
            return 0.0

        out, calls = self.run_at(boundary, doc(1, 100), score=fail_last)
        self.assertEqual(out["J"], 12)
        self.assertEqual(out["stop_reason"], "judges_exhausted_during_execution")
        self.assertEqual(len(calls), 19)

    def test_multisection_failover_replaces_judge_in_every_section(self):
        boundary = "12|13"
        ids = [j["judge_id"] for j in pe.calibrated_judges(boundary)]
        text = "\n\n".join(" ".join([name] * 350) for name in ("first", "second"))
        sections = pe.split_document(text)
        requests = []

        def score(judge, unit_text):
            if judge == ids[0] and unit_text == sections[1]["text"]:
                raise pe.JudgeReadError("unavailable")
            return 0.0

        def estimate(unit):
            requests.append(unit)
            return pe.passive_precision(boundary=boundary)["cut_logit"]

        out = pe.execute_precision_escalation(
            self.start(boundary), text, score_read=score, estimate=estimate,
            mode="auto", max_judges=10,
        )
        self.assertEqual(out["M"], 2)
        self.assertEqual(len(out["failover_events"]), 1)
        self.assertNotIn(ids[0], out["judge_ids"])
        self.assertIn(ids[10], out["judge_ids"])
        for unit in requests[-2:]:
            self.assertEqual({r["judge_id"] for r in unit["reads"]}, set(out["judge_ids"]))

    def test_fixed_k_full_pool_is_limited_by_reads(self):
        boundary = "12|13"
        out, calls = self.run_at(boundary, doc(1, 100), k=8, read_policy="fixed_k")
        self.assertEqual((out["J"], out["M"]), (8, 1))
        self.assertTrue(out["fixed_k_limited"])
        self.assertEqual([s["J"] for s in out["steps"]], [6, 8])
        self.assertEqual(len(calls), 16)
        out, calls = self.run_at(boundary, doc(1, 100), k=16, read_policy="fixed_k")
        self.assertEqual(out["J"], 14)
        self.assertFalse(out["fixed_k_limited"])
        self.assertEqual(len(calls), 16 * len(out["steps"]))

    def test_legacy_and_invalid_limits(self):
        self.assertEqual(pe.EscalationConfig().max_judges, 8)
        self.assertIs(pe.PrecisionEscalationConfig, pe.EscalationConfig)
        for size in (4, 6, 8):
            cfg = pe.EscalationConfig(max_judges=size)
            self.assertEqual(cfg.max_judges, size)
            panel = pe.widen_judge_panel(max_judges=size)
            self.assertEqual(panel["J"], size)
            self.assertNotIn("effective_pool_size", panel)
            out, calls = self.run_at("12|13", doc(1, 100), max_judges=size)
            self.assertEqual(out["J"], size)
            self.assertEqual(len(calls), 2 * (size - 4))
            self.assertNotIn("steps", out)
        for bad in (None, True, False, 0, -1, 3, 4.0, 6.5, float("nan"),
                    "", "8", "everything", " all ", [], {}, (8,)):
            with self.subTest(value=repr(bad)):
                with self.assertRaises(pe.PrecisionEscalationError):
                    pe.EscalationConfig(max_judges=bad)
                with self.assertRaises(pe.PrecisionEscalationError):
                    pe.widen_judge_panel(max_judges=bad)
        for bad in (0, -1, True, 1.5, "2", (), (6, 6), (8, 6), (4, 6)):
            with self.subTest(step=repr(bad)):
                with self.assertRaises(pe.PrecisionEscalationError):
                    pe.EscalationConfig(max_judges="all", judge_step=bad)

    def test_nontriggered_full_pool_makes_no_calls(self):
        def fail(*args):
            raise AssertionError("callback should not run")

        out = pe.execute_precision_escalation(
            self.start("12|13", offset=5.0), doc(1, 100),
            score_read=fail, estimate=fail, mode="auto", max_judges="all",
        )
        self.assertFalse(out["escalated"])
        self.assertEqual(out["extra_calls"], 0)
        self.assertEqual(out["calibrated_pool_size"], 14)

    def test_full_pool_benchmark_and_sealed_parity(self):
        report = pe.run_full_pool_benchmark()
        self.assertEqual(len(report["table"]), 5 * 3 * 4)
        self.assertEqual(
            {b["boundary"]: b["calibrated_pool_size"] for b in report["boundaries"]},
            self.EXPECTED,
        )
        self.assertEqual(report["parity"]["values_checked"], 120)
        self.assertLessEqual(report["parity"]["max_abs_difference"], 0.0001)
        data = json.loads((TREE / "data" / "mhc_passive_narrowband_v3.json").read_text())
        floors = {r["upper_cut"]: r["r5_se_cut"] for r in data["single_output_se1_99pct_summary"]}
        for b in report["boundaries"]:
            self.assertEqual(b["se_cut_logit"], floors[b["boundary"]])
            self.assertAlmostEqual(b["se_cut_floor_hw99"], 2.5758293 * floors[b["boundary"]])
        for row in report["table"]:
            for policy in ("fixed_k", "additive"):
                value = row[policy]
                self.assertGreater(value["hw99"], row["se_cut_floor_hw99"])
                self.assertEqual(value["total_calls"], row["K"] + value["extra_calls"])


if __name__ == "__main__":
    unittest.main()
