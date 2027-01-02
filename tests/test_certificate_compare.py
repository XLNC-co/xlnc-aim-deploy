# SPDX-License-Identifier: Apache-2.0
# Copyright 2027 XLNC LLC
"""Tests for before-and-after (as-found / as-left) AIM certificate comparison."""
from __future__ import annotations

import copy
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))

from aim.deploy import certificate as CERT  # noqa: E402
from aim.deploy import certificate_compare as CMP  # noqa: E402
from aim.deploy import run_record as RR  # noqa: E402
from aim.deploy.tools import certificate_compare as CMP_CLI  # noqa: E402
from aim.deploy.tools import score_order  # noqa: E402

ORDER_L10 = TREE / "data" / "seat_orders" / "order_l10.json"


def _signed_pack_fixture(rec: dict) -> dict:
    from aim.deploy import run_record as _RR
    rec["pack"]["signature_status"] = "SIGNED / CURRENT"
    rec.pop("record_sha256", None)
    rec["record_sha256"] = _RR.record_digest(rec)
    return rec


def _make_record(tmp: Path, name: str, shift: float = 0.0) -> dict:
    rec_path = tmp / f"{name}.json"
    env = {
        "AIM_CALIBRATION_NOW_UTC": "2026-12-28T12:00:00Z",
        "AIM_PACKS_DIR": str(tmp / "empty_store"),
    }
    (tmp / "empty_store").mkdir(exist_ok=True)
    with mock.patch.dict(os.environ, env, clear=False):
        rc = score_order.main(["--order", str(ORDER_L10), "--record", str(rec_path)])
    assert rc == 0
    rec = json.loads(rec_path.read_text(encoding="utf-8"))
    if shift != 0.0:
        rec["run_id"] = f"{rec['run_id']}-{name}"
        rec["result"]["location"] = float(rec["result"]["location"]) + shift
        rec.pop("record_sha256", None)
        rec["record_sha256"] = RR.record_digest(rec)
    return _signed_pack_fixture(rec)


def _synthetic_paired_reads(shift: float, seed: int = 42, n_items: int = 40, n_judges: int = 4):
    rng = np.random.default_rng(seed)
    before = []
    after = []
    for i in range(n_items):
        src = "source_a" if i < n_items // 2 else "source_b"
        item_effect = float(rng.normal(0.0, 0.35))
        item_shift_noise = float(rng.normal(shift, 0.15))
        for j in range(n_judges):
            b = item_effect + float(rng.normal(0.0, 0.10))
            a = b + item_shift_noise + float(rng.normal(0.0, 0.08))
            before.append({"source": src, "item_id": f"item-{i:03d}", "judge_id": f"judge-{j}", "score": b})
            after.append({"source": src, "item_id": f"item-{i:03d}", "judge_id": f"judge-{j}", "score": a})
    return before, after


TERMS_DEMO = {
    "accepted_utc": "2027-01-02T01:00:00Z",
    "terms_sha256": "a" * 64,
    "acceptance_record_id": "acc-rec-0001",
}

class CertificateCompareTests(unittest.TestCase):
    def setUp(self):
        self._issue_certificate_orig = CERT.issue_certificate

        def _issue(record, **kwargs):
            if not kwargs.get("sample"):
                kwargs.setdefault("measured_model", "test-llm")
                kwargs.setdefault("measured_model_version", "test-version")
                kwargs.setdefault("terms_acceptance", TERMS_DEMO)
            return self._issue_certificate_orig(record, **kwargs)

        self._issue_patch = mock.patch.object(CERT, "issue_certificate", side_effect=_issue)
        self._issue_patch.start()
        self.addCleanup(self._issue_patch.stop)
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.tmp = Path(self._td.name)
        self.rec_before = _make_record(self.tmp, "before", 0.0)
        self.rec_after = _make_record(self.tmp, "after", 0.35)
        self.cert_before = CERT.issue_certificate(self.rec_before)
        self.cert_after = CERT.issue_certificate(self.rec_after)

    def test_paired_bootstrap_no_change_and_determinism(self):
        b, a = _synthetic_paired_reads(shift=0.0, seed=101)
        r1 = CMP.compare_paired_reads(b, a, n_bootstrap=1000, seed=7)
        r2 = CMP.compare_paired_reads(b, a, n_bootstrap=1000, seed=7)
        self.assertEqual(r1, r2)
        self.assertEqual(r1["pooled"]["classification"], "NO_CHANGE_DETECTED")
        self.assertFalse(r1["pooled"]["excludes_zero"])
        self.assertGreater(r1["pooled"]["icc_within_item"], 0.3)
        self.assertEqual(r1["caveat"], CMP.NO_CHANGE_CAVEAT)
        self.assertIn("source_a", r1["per_source"])
        self.assertIn("source_b", r1["per_source"])

    def test_paired_bootstrap_detects_real_shift(self):
        b, a = _synthetic_paired_reads(shift=0.40, seed=202)
        r = CMP.compare_paired_reads(b, a, n_bootstrap=1000, seed=7)
        self.assertEqual(r["pooled"]["classification"], "CHANGE_DETECTED")
        self.assertTrue(r["pooled"]["excludes_zero"])
        self.assertGreater(r["pooled"]["ci95"][0], 0.0)

    def test_as_found_as_left_linkage_and_mismatch_rejection(self):
        b, a = _synthetic_paired_reads(shift=0.35, seed=303)
        boot = CMP.compare_paired_reads(b, a, n_bootstrap=500, seed=3)
        doc = CMP.build_as_found_as_left_record(
            self.cert_before,
            self.cert_after,
            paired_bootstrap_result=boot,
            change_description="Model checkpoint update",
            compared_at_utc="2027-01-02T03:00:00Z",
        )
        self.assertEqual(doc["schema"], CMP.SCHEMA)
        self.assertAlmostEqual(doc["delta_location"], 0.35, places=6)
        self.assertEqual(doc["classification"], "CHANGE_DETECTED")
        self.assertEqual(doc["linkage"]["previous_certificate_id"], self.cert_before["certificate_id"])
        self.assertEqual(doc["linkage"]["new_certificate_id"], self.cert_after["certificate_id"])

        bad_after = copy.deepcopy(self.cert_after)
        bad_after["measurement"]["level_named_by_caller"] = 11
        with self.assertRaises(CERT.CertificateError):
            CMP.build_as_found_as_left_record(self.cert_before, bad_after)

    def test_cli_round_trip(self):
        p_before = self.tmp / "before.json"
        p_after = self.tmp / "after.json"
        p_paired = self.tmp / "paired.json"
        p_out = self.tmp / "cmp.json"
        CERT.write_certificate(p_before, self.cert_before)
        CERT.write_certificate(p_after, self.cert_after)
        b, a = _synthetic_paired_reads(shift=0.35, seed=404)
        p_paired.write_text(json.dumps({"before_reads": b, "after_reads": a}), encoding="utf-8")
        rc = CMP_CLI.main([
            "--as-found", str(p_before),
            "--as-left", str(p_after),
            "--paired-reads", str(p_paired),
            "--n-bootstrap", "500",
            "--seed", "5",
            "--out", str(p_out),
        ])
        self.assertEqual(rc, 0)
        out_doc = json.loads(p_out.read_text(encoding="utf-8"))
        self.assertEqual(out_doc["classification"], "CHANGE_DETECTED")


if __name__ == "__main__":
    unittest.main()
