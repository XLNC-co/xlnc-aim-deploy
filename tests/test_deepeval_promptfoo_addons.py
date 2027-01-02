"""Offline tests of the DeepEval metric and the promptfoo assertion.

No threshold raises; at or above versus below your threshold; a refusal is an error and never 0; the
reason carries the standard error and the COMMUNITY / UNSIGNED label; a_measure matches measure.
DeepEval is optional: the metric is checked on its stand-in base, and on the real deepeval BaseMetric
when deepeval is installed. A fake scorer covers the comparison without the calibration data, and the
real seat scorer is used on the recorded example orders. No network, no live judge calls, no key.
"""
import asyncio
import json
import math
import os
import sys
import unittest
from pathlib import Path

os.environ["DEEPEVAL_TELEMETRY_OPT_OUT"] = "YES"
os.environ["PROMPTFOO_DISABLE_TELEMETRY"] = "1"

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))

from aim_deepeval import AimMhcMetric, AimNotScored  # noqa: E402
from aim_deepeval import metric as metric_module  # noqa: E402
import aim_promptfoo.assert_aim as promptfoo_assertion  # noqa: E402

ORDER = (TREE / "data" / "seat_orders" / "order_l10.json").read_text(encoding="utf-8")
REFUSED = json.dumps({
    "schema": "aim.deploy.seat_order.v1",
    "level": 10,
    "ratings": [{"identity": "not-a-seat-identity", "category": 5}],
})
LABEL = "COMMUNITY / UNSIGNED: not from a signed XLNC calibration pack. Not a credential."


class Case:
    def __init__(self, actual_output=None, metadata=None):
        self.input = "recorded example ratings"
        self.actual_output = actual_output
        self.metadata = metadata


def fake_scorer(location, se=0.25):
    def scorer(order, pack):
        return {"scored": True, "location": location, "se": se, "refusal": None}
    return scorer


def refusing_scorer(order, pack):
    return {"scored": False, "location": None, "refusal": {"code": "IDENTITY_UNKNOWN", "message": "unknown"}}


class ThresholdTests(unittest.TestCase):
    def test_deepeval_missing_or_none_threshold_raises(self):
        with self.assertRaises(ValueError):
            AimMhcMetric()
        with self.assertRaises(ValueError) as ctx:
            AimMhcMetric(threshold=None)
        self.assertIn("no default", str(ctx.exception))
        for bad in (True, "0.5", math.nan, math.inf):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                AimMhcMetric(threshold=bad)

    def test_promptfoo_missing_or_none_threshold_raises(self):
        for context in ({}, {"config": {}}, {"config": {"threshold": None}}, None):
            with self.subTest(context=context), self.assertRaises(ValueError):
                promptfoo_assertion.get_assert(ORDER, context)


class ComparisonTests(unittest.TestCase):
    def test_deepeval_at_or_above_versus_below(self):
        above = AimMhcMetric(threshold=0.5, scorer=fake_scorer(0.5))
        above.measure(Case(ORDER))
        self.assertEqual(above.score, 0.5)
        self.assertIs(above.is_successful(), True)
        below = AimMhcMetric(threshold=0.5, scorer=fake_scorer(0.49))
        below.measure(Case(ORDER))
        self.assertIs(below.is_successful(), False)
        self.assertIn("At or above your threshold: no", below.reason)

    def test_promptfoo_at_or_above_versus_below(self):
        real = promptfoo_assertion.get_assert(ORDER, {"config": {"threshold": -1.0}})
        self.assertIs(real["pass"], True)
        lower = promptfoo_assertion.get_assert(ORDER, {"config": {"threshold": 0.0}})
        self.assertIs(lower["pass"], False)
        self.assertAlmostEqual(real["score"], lower["score"])

    def test_real_scorer_location_and_document(self):
        metric = AimMhcMetric(threshold=-1.0)
        score = metric.measure(Case(metadata={"seat_order": ORDER}))
        self.assertAlmostEqual(score, metric.result_document["location"])
        self.assertAlmostEqual(metric.standard_error, metric.result_document["se"])
        self.assertTrue(metric.result_document["scored"])
        result = promptfoo_assertion.get_assert(ORDER, {"config": {"threshold": -1.0}})
        self.assertAlmostEqual(result["score"], score)
        self.assertAlmostEqual(result["namedScores"]["aim_standard_error"], metric.standard_error)
        self.assertTrue(result["metadata"]["result_document"]["scored"])


class ReasonTests(unittest.TestCase):
    def _check(self, reason, se):
        self.assertIn("Standard error: %.3f" % se, reason)
        self.assertIn(LABEL, reason)
        self.assertIn("based on the estimate alone, not its standard error", reason)
        self.assertTrue(reason.startswith("Estimate: "))

    def test_reason_has_standard_error_and_label(self):
        metric = AimMhcMetric(threshold=-1.0)
        metric.measure(Case(ORDER))
        self._check(metric.reason, metric.standard_error)
        self._check(promptfoo_assertion.get_assert(ORDER, {"config": {"threshold": -1.0}})["reason"],
                    metric.standard_error)


class RefusalTests(unittest.TestCase):
    def test_deepeval_refusal_is_error_never_zero(self):
        metric = AimMhcMetric(threshold=-1.0)
        metric.measure(Case(ORDER))
        with self.assertRaises(AimNotScored):
            metric.measure(Case(REFUSED))
        self.assertIsNone(metric.score)
        self.assertIsNotNone(metric.error)
        self.assertIn("IDENTITY_UNKNOWN", metric.error)
        self.assertIsNone(metric.is_successful())
        self.assertFalse(metric.result_document["scored"])

    def test_deepeval_fake_refusal_and_missing_order(self):
        metric = AimMhcMetric(threshold=0.0, scorer=refusing_scorer)
        with self.assertRaises(AimNotScored):
            metric.measure(Case(ORDER))
        self.assertIsNone(metric.score)
        plain = AimMhcMetric(threshold=0.0)
        with self.assertRaises(AimNotScored):
            plain.measure(Case("not an order"))
        self.assertIsNone(plain.score)
        self.assertIsNotNone(plain.error)

    def test_promptfoo_refusal_raises_never_returns_zero(self):
        with self.assertRaises(AimNotScored):
            promptfoo_assertion.get_assert(REFUSED, {"config": {"threshold": -1.0}})
        with self.assertRaises(AimNotScored):
            promptfoo_assertion.get_assert("plain text", {"config": {"threshold": -1.0}})


class AsyncTests(unittest.TestCase):
    def test_a_measure_matches_measure(self):
        sync = AimMhcMetric(threshold=-1.0)
        sync.measure(Case(ORDER))
        other = AimMhcMetric(threshold=-1.0)
        score = asyncio.run(other.a_measure(Case(ORDER)))
        self.assertEqual(score, sync.score)
        self.assertEqual(other.reason, sync.reason)
        self.assertEqual(other.is_successful(), sync.is_successful())
        refused = AimMhcMetric(threshold=-1.0)
        with self.assertRaises(AimNotScored):
            asyncio.run(refused.a_measure(Case(REFUSED)))
        self.assertIsNone(refused.score)


class RealDeepEvalTests(unittest.TestCase):
    def test_real_base_metric_class(self):
        try:
            from deepeval.metrics import BaseMetric
        except ImportError:
            self.skipTest("deepeval not installed")
        self.assertTrue(metric_module.DEEPEVAL_AVAILABLE)
        metric = AimMhcMetric(threshold=-1.0)
        self.assertIsInstance(metric, BaseMetric)
        metric.measure(Case(ORDER))
        self.assertIs(metric.is_successful(), True)
        with self.assertRaises(AimNotScored):
            metric.measure(Case(REFUSED))
        self.assertIsNone(metric.score)


class OfflineSourceTests(unittest.TestCase):
    def test_sources_add_no_network_imports(self):
        for rel in ("aim_deepeval/scoring.py", "aim_deepeval/metric.py", "aim_promptfoo/assert_aim.py"):
            text = (TREE / rel).read_text(encoding="utf-8")
            for name in ("import requests", "import urllib", "import http", "import socket", "posthog"):
                self.assertNotIn(name, text, rel)

    def test_live_path_is_off_by_default_and_uses_existing_command(self):
        calls = []

        def runner(cmd, **kwargs):
            calls.append(cmd)
            raise AssertionError("live runner must not be called")

        metric = AimMhcMetric(threshold=-1.0, live_runner=runner)
        metric.measure(Case(ORDER))
        self.assertEqual(calls, [])
        self.assertFalse(metric.live)


class ExampleOutputTests(unittest.TestCase):
    def test_live_outputs_are_labeled_and_match_saved_ratings(self):
        for tool in ("deepeval", "promptfoo"):
            with self.subTest(tool=tool):
                folder = TREE / "examples" / tool
                text = (folder / "example_output.txt").read_text(encoding="utf-8")
                saved = (folder / (tool + "_live_example_output.txt")).read_text(encoding="utf-8")
                self.assertEqual(text.splitlines()[0], 'example output from a live run on January 2, 2027')
                self.assertTrue(text.startswith(saved))
                self.assertIn("Not a calibration. COMMUNITY / UNSIGNED. Not a credential.", saved)
                order = (folder / (tool + "_live_order.json")).read_text(encoding="utf-8")
                metric = AimMhcMetric(threshold=-1.0)
                metric.measure(Case(order))
                self.assertIn(metric.reason, saved)

    def test_offline_generator_matches_saved_offline_output(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("regenerate_example_outputs", TREE / "examples" / "regenerate_example_outputs.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        text = (TREE / "examples" / "deepeval" / "example_output.txt").read_text(encoding="utf-8")
        self.assertTrue(text.endswith(module.deepeval_output()))

    def test_optional_extras_do_not_change_base_dependencies(self):
        import tomllib
        project = tomllib.loads((TREE / "pyproject.toml").read_text(encoding="utf-8"))["project"]
        self.assertEqual(project["dependencies"], ["numpy>=2.5,<3"])
        self.assertEqual(project["optional-dependencies"]["deepeval"], ["deepeval>=4.3.7"])
        self.assertEqual(project["optional-dependencies"]["promptfoo"], [])


if __name__ == "__main__":
    unittest.main()
