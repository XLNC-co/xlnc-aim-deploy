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
            {"mode": "always"}, {"certainty": 0.90}, {"max_judges": 5},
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


if __name__ == "__main__":
    unittest.main()
