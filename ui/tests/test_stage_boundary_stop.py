# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline tests for stopping only when the selected interval is inside one MHC stage."""
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from aimui import runner, scoring, stages
from test_live_failover import SAMPLE, make_job
from test_se_floor_runner import Varied


class TestStageBoundaryStop(unittest.TestCase):
    def setUp(self):
        self.cuts = stages._cuts()
        self.lower = self.cuts.lower(11)
        self.upper = self.cuts.upper(11)
        self.mid = (self.lower + self.upper) / 2.0

    def test_selected_certainty_requires_both_stage_boundaries(self):
        half = (self.upper - self.lower) / 2.0
        for mode, z in runner.CERTAINTY_Z.items():
            with self.subTest(mode=mode):
                inside = half / z * 0.99
                outside = half / z * 1.01
                self.assertTrue(stages.interval_within_single_stage(self.mid, inside, z))
                self.assertFalse(stages.interval_within_single_stage(self.mid, outside, z))
                near_lower = self.lower + half * 0.2
                near_upper = self.upper - half * 0.2
                self.assertFalse(stages.interval_within_single_stage(near_lower, half * 0.3 / z, z))
                self.assertFalse(stages.interval_within_single_stage(near_upper, half * 0.3 / z, z))

    def test_open_ended_and_invalid_intervals_do_not_stop(self):
        self.assertFalse(stages.interval_within_single_stage(-4.0, 0.01, 1.96))
        self.assertFalse(stages.interval_within_single_stage(4.0, 0.01, 1.96))
        self.assertFalse(stages.interval_within_single_stage(self.mid, float("nan"), 1.96))
        self.assertFalse(stages.interval_within_single_stage(self.mid, -0.1, 1.96))
        self.assertFalse(stages.interval_within_single_stage(None, 0.1, 1.96))
        self.assertFalse(stages.interval_within_single_stage(0.249, 0.494, 1.96))

    def run_with_scores(self, mode, values):
        provider = Varied()
        manager, job = make_job(provider, reads=6, certainty=mode)
        real = scoring.multi_item_score

        def fake(level, item_reads, pack_id=None, bank=None):
            result = real(level, item_reads, pack_id, bank=bank)
            theta, se = values[min(len(item_reads), len(values)) - 1]
            doc = dict(result.get("document") or {})
            doc.update({"scored": True, "location": theta, "se": se, "ci_clears_boundary": True})
            return dict(result, document=doc)

        with mock.patch.object(scoring, "multi_item_score", side_effect=fake):
            manager._run(job, SAMPLE)
        self.assertEqual(job.status, "done", job.error)
        return job

    def test_clearing_only_nearest_boundary_does_not_stop(self):
        half = (self.upper - self.lower) / 2.0
        for mode, z in runner.CERTAINTY_Z.items():
            with self.subTest(mode=mode):
                wide = half * 1.2 / z
                narrow = half * 0.5 / z
                job = self.run_with_scores(mode, [(self.mid, wide), (self.mid, wide), (self.mid, narrow)])
                self.assertEqual(job.reads_ok, 3)
                self.assertEqual(job.adaptive_stop["stop_reason"], runner.STAGE_ISOLATED)
                self.assertEqual(job.adaptive_stop["certainty_z"], z)

    def test_same_interval_depends_on_selected_certainty(self):
        half = (self.upper - self.lower) / 2.0
        se80 = half * 0.9 / runner.certainty_z(runner.normalize_certainty("80"))
        se95 = half * 0.9 / runner.certainty_z(runner.normalize_certainty("95"))
        se99 = half * 0.9 / runner.certainty_z(runner.normalize_certainty("99"))
        expected = {
            runner.normalize_certainty("80"): (se80, True),
            runner.normalize_certainty("95"): (se80, False),
            runner.normalize_certainty("99"): (se95, False),
        }
        for mode, (se, stops) in expected.items():
            with self.subTest(mode=mode):
                job = self.run_with_scores(mode, [(self.mid, se)])
                if stops:
                    self.assertEqual(job.adaptive_stop["stop_reason"], runner.STAGE_ISOLATED)
                else:
                    self.assertEqual(job.adaptive_stop["stop_reason"], "READ_CAP_REACHED")
                    self.assertEqual(job.reads_ok, 6)
        job = self.run_with_scores(runner.normalize_certainty("99"), [(self.mid, se99)])
        self.assertEqual(job.adaptive_stop["stop_reason"], runner.STAGE_ISOLATED)

    def test_performer_mode_wording_and_removed_notice(self):
        html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
        js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn("Evaluate Performer (LLM, Robot, Human)", html)
        self.assertIn("Evaluate Performer (LLM, Robot, Human)", js)
        self.assertNotIn("Evaluate LLMs", html + js)
        self.assertIn("Measure candidate performers (LLMs, robots, or humans) on the selected scale", html)
        from aimui.labels import LABELS
        self.assertNotIn("coverage", LABELS)


if __name__ == "__main__":
    unittest.main()
