# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline runner tests for stopping at the single-sample precision floor."""
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from aim.deploy import multi_item_adaptive as mia
from aimui import runner
from test_live_failover import SAMPLE, Scripted, make_job


class Varied(Scripted):
    def complete(self, **kw):
        self.calls.append(kw["judge"])
        return str((5, 6, 6, 5, 7, 6)[(len(self.calls) - 1) % 6])


class TestFloorRunner(unittest.TestCase):
    def test_run_stops_at_floor_after_minimum_reads(self):
        provider = Varied()
        manager, job = make_job(provider, reads=60, certainty="full")
        with mock.patch.object(manager, "_mode_a_isolated", return_value=False):
            manager._run(job, SAMPLE)
        self.assertEqual(job.status, "done", job.error)
        self.assertEqual(job.adaptive_stop["stop_reason"], runner.SINGLE_SAMPLE_FLOOR, job.adaptive_stop)
        self.assertGreaterEqual(job.reads_ok, 8)
        self.assertLess(job.reads_ok, 60)
        self.assertEqual(len(provider.calls), job.reads_ok)
        self.assertLessEqual(job.adaptive_stop["expected_se_drop"], 0.003)
        self.assertEqual(job.adaptive_stop["decision_status"], "NOT_DECIDED_YET")
        self.assertIn("single-sample floor", job.adaptive_stop["note"])

    def test_floor_does_not_stop_before_eight_reads(self):
        provider = Varied()
        manager, job = make_job(provider, reads=7, certainty="full")
        with mock.patch.object(manager, "_mode_a_isolated", return_value=False):
            manager._run(job, SAMPLE)
        self.assertEqual(job.reads_ok, 7)
        self.assertNotEqual((job.adaptive_stop or {}).get("stop_reason"), runner.SINGLE_SAMPLE_FLOOR)

    def test_runner_passes_calibration_correlation_to_selector(self):
        provider = Varied()
        manager, job = make_job(provider, reads=3, certainty="full")
        with mock.patch.object(mia, "select_next_pair", wraps=mia.select_next_pair) as select:
            manager._run(job, SAMPLE)
        self.assertTrue(select.called)
        for call in select.call_args_list:
            self.assertTrue(call.kwargs.get("rho_cal_by_level"))


if __name__ == "__main__":
    unittest.main()
