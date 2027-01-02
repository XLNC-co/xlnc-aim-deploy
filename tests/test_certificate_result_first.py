# SPDX-License-Identifier: Apache-2.0
# Copyright 2027 XLNC LLC
"""Result-first certificate layout, earlier-layout PDF checks, and the CI verification docs."""
from __future__ import annotations

import copy
import json
import re
import sys
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))

from aim.deploy import _cert_pdf as CERT_PDF  # noqa: E402
from aim.deploy import _cert_pdf_layout_v1 as LEGACY  # noqa: E402
from aim.deploy import certificate as CERT  # noqa: E402

SAMPLE = TREE / "docs" / "examples" / "verify_certificate_ci.py"


def _positions(pdf: bytes) -> list[tuple[float, float, str]]:
    out = []
    for m in re.finditer(rb"BT /F\d [0-9.]+ Tf ([0-9.\-]+) ([0-9.\-]+) Td \(((?:\\.|[^\\)])*)\) Tj", pdf):
        out.append((float(m.group(1)), float(m.group(2)), CERT_PDF._decode_pdf_literal(b"(" + m.group(3) + b")")))
    return out


class ResultFirstLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cert = json.loads((TREE / "tests" / "fixtures" / "cert_sample_layout.json").read_text(encoding="utf-8")) \
            if (TREE / "tests" / "fixtures" / "cert_sample_layout.json").exists() else None

    def sample(self) -> dict:
        return copy.deepcopy(self.cert)

    def test_result_panel_comes_before_the_notice_box(self):
        pdf = CERT_PDF.render_certificate_pdf(self.sample())
        printed = CERT_PDF.extract_printed_page_text(pdf)
        self.assertLess(printed.index("RESULT"), printed.index("NOTICE: SAMPLE"))
        self.assertLess(printed.index("Measured LLM:"), printed.index("NOTICE: SAMPLE"))
        self.assertIn("NOT ACCREDITED", printed)
        flat = " ".join(printed.split())
        self.assertIn("Location: -0.50", flat)
        self.assertIn("Standard error (SE): 0.42", flat)
        self.assertIn("Partial range: [-1.34, 0.34]", flat)
        self.assertIn("Uncertainty status: combined uncertainty not yet measured.", printed)
        self.assertIn(self.cert["uncertainty"]["recorded_range_label"], " ".join(printed.split()))
        self.assertIn("Standard error (SE), corrected for dependence between ratings and judges:", printed)

    def test_required_statements_stay_printed(self):
        printed = " ".join(CERT_PDF.extract_printed_page_text(CERT_PDF.render_certificate_pdf(self.sample())).split())
        # Law's dedupe prints the repeated non-accreditation notice once, in the notice box.
        _, _, printed_non_claims = CERT_PDF._printed_statements(self.cert)
        for nc in printed_non_claims:
            self.assertIn("".join(nc.split())[:60], "".join(printed.split()))
        self.assertEqual(printed.count(CERT.NON_ACCREDITATION_NOTICE), 1)
        self.assertIn("This certificate applies only to this LLM and version", printed)
        self.assertIn("u_c = not yet measured", printed)
        self.assertIn("U95 = not yet measured", printed)
        self.assertIn(self.cert["certificate_id"], printed)
        self.assertIn(self.cert["run_record_ref"]["compressed_record_sha256"], printed)

    def test_every_line_stays_on_the_page_for_long_model_names(self):
        for name, version in [
            ("synthetic-llm", "synthetic-version-1"),
            ("m" * 120, "v" * 120),
            ("W" * 120, "W" * 120),
            ("long model " * 10, "long version " * 9),
        ]:
            with self.subTest(name=name[:12]):
                cert = self.sample()
                cert["measured_model"] = {"name": name.strip(), "version": version.strip()}
                pdf = CERT_PDF.render_certificate_pdf(cert)
                pos = _positions(pdf)
                self.assertGreaterEqual(min(y for _, y, _ in pos), 10.0)
                joined = "".join(t for _, _, t in pos).replace(" ", "")
                self.assertIn(name.replace(" ", ""), joined)
                self.assertIn(version.replace(" ", ""), joined)

    def test_deterministic_and_one_page(self):
        cert = self.sample()
        self.assertEqual(CERT_PDF.render_certificate_pdf(cert), CERT_PDF.render_certificate_pdf(cert))
        self.assertEqual(CERT_PDF.extract_certificate_from_pdf(CERT_PDF.render_certificate_pdf(cert)), cert)

    def test_earlier_layout_pdf_still_matches(self):
        cert = self.sample()
        old = LEGACY.render_certificate_pdf(cert)
        new = CERT_PDF.render_certificate_pdf(cert)
        self.assertNotEqual(old, new)
        self.assertEqual(CERT_PDF.check_pdf_matches_rerender(old, cert), [])
        self.assertEqual(CERT_PDF.check_pdf_matches_rerender(new, cert), [])
        edited = bytearray(new)
        idx = edited.find(b"Location: ")
        self.assertGreater(idx, 0)
        edited[idx + len(b"Location: ") + 20] ^= 0x01
        self.assertTrue(CERT_PDF.check_pdf_matches_rerender(bytes(edited), cert))

    def test_ci_docs_and_example_are_present(self):
        doc = (TREE / "docs" / "VERIFY_IN_CI.md").read_text(encoding="utf-8")
        self.assertIn("aim.deploy.tools.certificate verify", doc)
        self.assertIn("docs/examples/verify_certificate_ci.py", doc)
        self.assertTrue(SAMPLE.exists())
        self.assertFalse((TREE / ".github" / "workflows" / "verify-certificate.yml").exists())


if __name__ == "__main__":
    unittest.main()
