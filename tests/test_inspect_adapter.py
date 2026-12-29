"""Offline tests of the Inspect AI adapter: a refusal becomes Score.unscored(), a scored result carries the
location in logits and its standard error, and the COMMUNITY / UNSIGNED labels stay on the score. Standard
library unittest only. inspect_ai is optional: the mapping is checked with a stand-in, and with the real
inspect_ai Score when that package is installed. No network, no live judge calls, no key."""
import os as _os_packs
import tempfile as _tempfile_packs
_AIM_PACKS_EMPTY = _tempfile_packs.mkdtemp(prefix="aim-packs-empty-")
import atexit as _atexit_packs
import shutil as _shutil_packs
_atexit_packs.register(_shutil_packs.rmtree, _AIM_PACKS_EMPTY, True)
_os_packs.environ["AIM_PACKS_DIR"] = _AIM_PACKS_EMPTY
import json
import math
import sys
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))

from aim.deploy import seat_scoring as ss     # noqa: E402
from aim.deploy.severity import RESULT_LABEL  # noqa: E402
from aim_inspect.mapping import (             # noqa: E402
    NOT_A_CREDENTIAL,
    document_to_score,
    is_unscored_value,
)
from aim_inspect.scorer import score_seat_order  # noqa: E402
from aim_inspect.standin import StandInScore     # noqa: E402

ORDER_L10 = TREE / "data" / "seat_orders" / "order_l10.json"
PASS_FAIL_VALUES = (0, 0.0, 1, 1.0, True, False, "C", "I", "P", "N", "pass", "fail", "CORRECT", "INCORRECT")


def _order_text():
    return ORDER_L10.read_text(encoding="utf-8")


def _unknown_identity_order():
    return {
        "schema": ss.ORDER_SCHEMA,
        "level": 10,
        "ratings": [{"identity": "not-a-seat-identity", "category": 5}],
    }


def _inspect_score_cls():
    try:
        from inspect_ai.scorer import Score
        return Score
    except ImportError:
        return None


class InspectAdapterMappingTests(unittest.TestCase):
    def _score_classes(self):
        classes = [StandInScore]
        real = _inspect_score_cls()
        if real is not None:
            classes.append(real)
        return classes

    def test_refusal_becomes_unscored_never_zero_pass_or_fail(self):
        document = ss.score_order_document(_unknown_identity_order())
        self.assertFalse(document["scored"])
        code = document["refusal"]["code"]
        message = document["refusal"]["message"]
        self.assertEqual(code, "IDENTITY_UNKNOWN")
        for score_cls in self._score_classes():
            with self.subTest(score_cls=score_cls.__name__):
                score = document_to_score(document, score_cls=score_cls)
                self.assertTrue(is_unscored_value(score.value), score.value)
                self.assertNotIn(score.value, PASS_FAIL_VALUES)
                self.assertNotEqual(score.value, 0)
                self.assertIsNot(score.value, False)
                self.assertEqual(score.reason, code)
                self.assertIn(code, score.explanation)
                self.assertIn(message, score.explanation)
                self.assertEqual(score.metadata["refusal_code"], code)
                self.assertEqual(score.metadata["refusal_message"], message)
                self.assertFalse(score.metadata["scored"])
                self.assertIn("COMMUNITY / UNSIGNED", score.explanation)
                self.assertIn("not a credential", score.explanation)
                self.assertEqual(score.metadata["pack_notice"], RESULT_LABEL)
                self.assertEqual(score.metadata["not_a_credential"], NOT_A_CREDENTIAL)

    def test_score_seat_order_refusal_is_unscored(self):
        score = score_seat_order(_unknown_identity_order(), score_cls=StandInScore)
        self.assertTrue(math.isnan(score.value))
        self.assertEqual(score.reason, "IDENTITY_UNKNOWN")
        self.assertIn(score.metadata["refusal_message"], score.explanation)
        real = _inspect_score_cls()
        if real is not None:
            real_score = score_seat_order(_unknown_identity_order(), score_cls=real)
            self.assertTrue(math.isnan(real_score.value))
            self.assertEqual(real_score.reason, "IDENTITY_UNKNOWN")
            self.assertNotEqual(real_score.value, 0)

    def test_scored_result_carries_location_and_standard_error(self):
        document = ss.score_order_document(_order_text())
        self.assertTrue(document["scored"])
        for score_cls in self._score_classes():
            with self.subTest(score_cls=score_cls.__name__):
                score = document_to_score(document, score_cls=score_cls)
                self.assertIsInstance(score.value, dict)
                self.assertEqual(score.value["location"], document["location"])
                self.assertEqual(score.value["se"], document["se"])
                self.assertEqual(score.metadata["location"], document["location"])
                self.assertEqual(score.metadata["se"], document["se"])
                self.assertNotIn(score.value, PASS_FAIL_VALUES)
                self.assertNotIsInstance(score.value, bool)
                self.assertIn("COMMUNITY / UNSIGNED", score.explanation)
                self.assertIn("not a credential", score.explanation)
                self.assertTrue(score.metadata["scored"])
                self.assertIn("logits", document["units"])

    def test_score_seat_order_matches_the_cli_document(self):
        document = ss.score_order_document(_order_text())
        score = score_seat_order(_order_text(), score_cls=StandInScore)
        self.assertEqual(score.value["location"], document["location"])
        self.assertEqual(score.value["se"], document["se"])
        self.assertEqual(score.metadata["result_document"]["location"], document["location"])

    def test_example_order_json_text_scores(self):
        score = score_seat_order(json.loads(_order_text()), score_cls=StandInScore)
        self.assertTrue(score.metadata["scored"])
        self.assertIsInstance(score.value["location"], float)
        self.assertIsInstance(score.value["se"], float)

    def test_stand_in_unscored_uses_nan(self):
        score = StandInScore.unscored(reason="IDENTITY_UNKNOWN", explanation="not scored")
        self.assertTrue(math.isnan(score.value))
        self.assertEqual(score.reason, "IDENTITY_UNKNOWN")

    def test_adapter_sources_keep_the_pack_labels_and_make_no_network_import(self):
        forbidden = ("socket", "urllib", "http.client", "requests", "aiohttp")
        labeled = (
            "aim_inspect/__init__.py",
            "aim_inspect/mapping.py",
            "aim_inspect/README.md",
            "tests/test_inspect_adapter.py",
        )
        for rel in labeled:
            text = (TREE / rel).read_text(encoding="utf-8")
            self.assertIn("COMMUNITY / UNSIGNED", text, rel)
            self.assertIn("not a credential", text, rel)
        for rel in (
            "aim_inspect/__init__.py",
            "aim_inspect/mapping.py",
            "aim_inspect/scorer.py",
            "aim_inspect/standin.py",
        ):
            text = (TREE / rel).read_text(encoding="utf-8")
            for name in forbidden:
                self.assertNotIn("import " + name, text, rel)
                self.assertNotIn("from " + name, text, rel)


if __name__ == "__main__":
    unittest.main()
