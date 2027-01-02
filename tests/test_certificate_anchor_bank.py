# SPDX-License-Identifier: Apache-2.0
# Copyright 2027 XLNC LLC
"""Tests for the anchor-bank manifest (reference data)."""
from __future__ import annotations

import copy
import json
import sys
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))

from aim.deploy import certificate as CERT  # noqa: E402
from aim.deploy import certificate_anchor_bank as AB  # noqa: E402


class AnchorBankManifestTests(unittest.TestCase):
    def setUp(self):
        self.m = AB.load_anchor_bank_manifest()

    def test_counts_and_statements(self):
        self.assertEqual(self.m["n_anchors_with_assigned_values"], 152)
        self.assertEqual(self.m["anchors_by_source"], {"onboarding": 128, "HO1": 24})
        self.assertEqual(self.m["homogeneity"]["statement"], "homogeneity across sources not established")
        self.assertEqual(self.m["stability"]["statement"], "stability monitoring in progress")
        self.assertIn("homogeneity not established", self.m["short_row_wording"])
        self.assertIn("stability monitoring in progress", self.m["short_row_wording"])
        self.assertFalse(self.m["anchor_text_published"])

    def test_reference_block_has_no_anchor_text(self):
        ref = AB.anchor_bank_reference(self.m)
        self.assertEqual(len(ref["manifest_sha256"]), 64)
        raw = json.dumps(ref).lower()
        for key in AB.FORBIDDEN_KEYS:
            self.assertNotIn(f'"{key}"', raw)

    def test_rejects_anchor_text_and_bad_counts(self):
        bad = copy.deepcopy(self.m)
        bad["homogeneity"]["anchor_text"] = "x"
        with self.assertRaises(CERT.CertificateError):
            AB.validate_anchor_bank_manifest(bad)
        bad2 = copy.deepcopy(self.m)
        bad2["n_anchors_with_assigned_values"] = 151
        with self.assertRaises(CERT.CertificateError):
            AB.validate_anchor_bank_manifest(bad2)
        bad3 = copy.deepcopy(self.m)
        bad3["stability"]["statement"] = "stable"
        with self.assertRaises(CERT.CertificateError):
            AB.validate_anchor_bank_manifest(bad3)


if __name__ == "__main__":
    unittest.main()
