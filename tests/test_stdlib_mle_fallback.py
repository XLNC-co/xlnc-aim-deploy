# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""The multi-item scorer keeps the same MLE when NumPy is not installed."""
import builtins
import random
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from aim.deploy import multi_item_adaptive as mia  # noqa: E402


def without_numpy():
    real_import = builtins.__import__

    def guarded(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "aim.deploy" and "severity" in (fromlist or ()):
            raise ModuleNotFoundError("No module named 'numpy'", name="numpy")
        return real_import(name, globals, locals, fromlist, level)

    return mock.patch("builtins.__import__", side_effect=guarded)


class TestStdlibMleFallback(unittest.TestCase):
    def test_fallback_matches_pinned_estimator(self):
        rng = random.Random(210)
        cases = [[0], [8], [4], [1, 7], [0, 0, 8]]
        cases += [[rng.randrange(9) for _ in range(rng.randint(1, 6))] for _ in range(60)]
        for categories in cases:
            reads = []
            for category in categories:
                base = rng.uniform(-2.5, 2.5)
                reads.append({
                    "item_id": "item",
                    "judge": "judge",
                    "category": category,
                    "thresholds": [base + (k - 3.5) * 0.35 for k in range(8)],
                })
            expected = mia.mle_theta(reads)
            with without_numpy():
                actual = mia.mle_theta(reads)
            self.assertEqual(actual["flag"], expected["flag"])
            self.assertEqual(actual["estimator"], expected["estimator"])
            self.assertAlmostEqual(actual["theta"], expected["theta"], places=8)
            self.assertAlmostEqual(actual["se"], expected["se"], places=8)

    def test_other_import_errors_are_not_hidden(self):
        real_import = builtins.__import__

        def guarded(name, globals=None, locals=None, fromlist=(), level=0):
            if name == "aim.deploy" and "severity" in (fromlist or ()):
                raise ModuleNotFoundError("No module named 'other_module'", name="other_module")
            return real_import(name, globals, locals, fromlist, level)

        with mock.patch("builtins.__import__", side_effect=guarded):
            with self.assertRaises(ModuleNotFoundError):
                mia.mle_theta([{"thresholds": [0.0] * 8, "category": 4}])

    def test_fallback_still_verifies_pinned_engine(self):
        from aim.deploy import engine_loader
        with without_numpy(), mock.patch.object(
            engine_loader, "verify_file", side_effect=engine_loader.PinnedEngineMismatch("mismatch")
        ):
            with self.assertRaises(engine_loader.PinnedEngineMismatch):
                mia.mle_theta([{"thresholds": [0.0] * 8, "category": 4}])


if __name__ == "__main__":
    unittest.main()
