# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline tests of the stop-rule and uncertainty wording (RT-E-01, RT-E-07).

The stopping rule is uncertified, so the page never says that a certainty was met or reached, and the stage
sentence of a report describes the displayed interval only. No text says that the standard error is complete."""
import ast
import json
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from aimui import runner  # noqa: E402
from test_live_wizard import _js_function  # noqa: E402

APP_JS = ROOT / "static" / "app.js"
INDEX_HTML = ROOT / "static" / "index.html"
BANNED = re.compile(
    r"all sources of uncertainty|certainty (?:is |was |has been )?(?:met|reached)|cleanly inside"
    r"|confidence inside that stage|toward tight 99%", re.I)
SE_LIMIT = ("The reported standard error leaves out some sources of uncertainty, so the true uncertainty can be "
            "larger. See docs/CERTAINTY.md, section Limits.")


def _python_strings():
    """Every string constant of ui/aimui, with adjacent literals joined as Python joins them."""
    for path in sorted((ROOT / "aimui").rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                yield "%s:%d" % (path.name, node.lineno), node.value


class TestStopWording(unittest.TestCase):
    def setUp(self):
        self.js = APP_JS.read_text(encoding="utf-8")
        self.html = INDEX_HTML.read_text(encoding="utf-8")

    def _node(self, names, expression):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        script = "function getScaleDisplay(){return {shortName:'MHC'};}\n"
        script += "\n".join(_js_function(self.js, name) for name in names)
        script += "\nconsole.log(JSON.stringify(%s));" % expression
        out = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=20)
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout)

    def _shown_stop(self, reason, certainty="full", calls=7):
        report = {"adaptive_stop": {"stop_reason": reason, "calls_made": calls},
                  "stopping_rules": {"certainty": certainty, "max_dollars": 1, "max_seconds": 30}}
        return self._node(("ciSpec", "fmtMoney", "fmtSeconds", "stopOutcome"),
                          "stopOutcome(%s, null)" % json.dumps(report))

    def test_banned_claims_are_gone_and_the_new_strings_are_there(self):
        texts = [("app.js", self.js), ("index.html", self.html)] + list(_python_strings())
        found = [(where, m.group(0)) for where, text in texts for m in BANNED.finditer(text)]
        self.assertEqual(found, [])
        self.assertIn("Stopped by: stopping rule crossed", self.js)
        self.assertIn("This is not a verified accuracy claim.", self.js)
        self.assertIn("Pooling 10 to 20 separate samples narrows the interval.", self.html)
        self.assertIn("stops when the selected stopping rule is met.", self.html)
        self.assertIn(SE_LIMIT, runner.SINGLE_SAMPLE_FLOOR_NOTE)

    def test_a_crossed_rule_reads_as_a_nominal_uncertified_boundary(self):
        for reason in ("STAGE_ISOLATED", "ONE_SIDED_BOUNDARY_CROSSED"):
            for certainty, level in (("fast", "80%"), ("full", "95%"), ("strict", "99%")):
                with self.subTest(reason=reason, certainty=certainty):
                    out = self._shown_stop(reason, certainty)
                    self.assertEqual(out["headline"], "Stopped by: stopping rule crossed")
                    self.assertEqual(out["detail"], "Nominal %s boundary crossed after 7 reads. "
                                                    "This is not a verified accuracy claim." % level)
                    self.assertEqual((out["pills"][0]["value"], out["pills"][0]["triggered"]), ("Crossed", True))
        self.assertEqual(self._shown_stop("STAGE_ISOLATED", calls=None)["detail"],
                         "Nominal 95% boundary crossed. This is not a verified accuracy claim.")
        self.assertIn("after 1 read.", self._shown_stop("STAGE_ISOLATED", calls=1)["detail"])

    def test_the_precision_backstop_is_a_precision_stop(self):
        out = self._shown_stop("SE_TEST_BACKSTOP")
        self.assertEqual(out["headline"], "Stopped by: precision stop")
        self.assertEqual(out["detail"], "The precision limit was met after 7 reads, before the nominal 95% boundary "
                                        "was crossed. This is not a verified accuracy claim.")
        self.assertEqual((out["pills"][0]["value"], out["pills"][0]["triggered"]), ("Not crossed", False))

    def test_other_stops_name_the_nominal_boundary(self):
        for reason in ("DOLLAR_LIMIT_REACHED", "ELAPSED_TIME_LIMIT_REACHED", "READ_CAP_REACHED"):
            with self.subTest(reason=reason):
                out = self._shown_stop(reason)
                self.assertIn("before the nominal 95% boundary was crossed.", out["detail"])
                self.assertEqual(out["pills"][0]["value"], "Not crossed")

    def test_the_stage_sentence_describes_the_displayed_interval_only(self):
        def sentence(ci, level):
            return self._node(("stageIntervalSentence",),
                              "stageIntervalSentence(%s, %s)" % (json.dumps(ci), json.dumps(level)))
        self.assertIn("var sentence1 = stageIntervalSentence(repStageCi, repCi.level);", self.js)
        self.assertEqual(sentence({"low_level": 10, "high_level": 10}, "95%"),
                         "The displayed 95% interval falls within the L10 band of the Oct 25 cuts "
                         "(display only, not a level claim).")
        self.assertEqual(sentence({"low_level": 9, "high_level": 10}, "95%"),
                         "The displayed 95% interval spans L9 to L10 (display only, not a level claim).")
        self.assertEqual(sentence({"low_level": 11, "high_level": 13}, "99%"),
                         "The displayed 99% interval spans L11 to L13 (display only, not a level claim).")
        self.assertEqual(sentence(None, "95%"),
                         "No 95% interval is available to place on the stage bands (display only, not a level claim).")


if __name__ == "__main__":
    unittest.main()
