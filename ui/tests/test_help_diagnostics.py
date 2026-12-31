# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline tests for the Help drawer, inline tooltips, and Copy diagnostics."""
import os as _os_packs
import tempfile as _tempfile_packs
_AIM_PACKS_EMPTY = _tempfile_packs.mkdtemp(prefix="aim-packs-empty-")
import atexit as _atexit_packs
import shutil as _shutil_packs
_atexit_packs.register(_shutil_packs.rmtree, _AIM_PACKS_EMPTY, True)
_os_packs.environ["AIM_PACKS_DIR"] = _AIM_PACKS_EMPTY
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TREE = ROOT.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(TREE))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_stub  # noqa: E402
from aim.deploy.tools import doctor  # noqa: E402
from aimui.server import App  # noqa: E402

INDEX_HTML = ROOT / "static" / "index.html"
HELP_JS = ROOT / "static" / "help.js"
APP_JS = ROOT / "static" / "app.js"
STYLES = ROOT / "static" / "styles.css"
DUMMY_KEY = "".join(["HELP", "DIAG-", "SECRET-", "VALUE-", "7c21"])
DUMMY_PREFIX = DUMMY_KEY[:8]
STORAGE_WORDS = (
    "localStorage", "sessionStorage", "document.cookie", "indexedDB",
    "innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(",
)


class TestHelpMarkup(unittest.TestCase):
    def test_header_help_button_and_drawer(self):
        html = INDEX_HTML.read_text(encoding="utf-8")
        self.assertIn('id="helpDrawerBtn"', html)
        self.assertIn("? Help", html)
        self.assertIn('id="helpDrawer"', html)
        self.assertIn('aria-controls="helpDrawer"', html)
        self.assertIn("Workflow", html)
        self.assertIn("Reading a result", html)
        self.assertIn("Judges", html)
        self.assertIn("Packs", html)
        self.assertIn("Privacy", html)
        self.assertIn("Further reading", html)
        self.assertIn("Diagnostics", html)
        self.assertIn("opens online", html)
        self.assertIn('target="_blank"', html)
        self.assertIn("https://xlnc.co/faq", html)
        self.assertNotIn("https://xlnc.co/hexagon", html)
        self.assertNotIn("scale_library.json", html)
        self.assertIn('id="copyDiagnosticsBtn"', html)
        self.assertIn("Copy diagnostics", html)
        self.assertIn('<script src="help.js"></script>', html)

    def test_inline_tooltips_cover_the_four_topics(self):
        html = INDEX_HTML.read_text(encoding="utf-8")
        for tip_id in (
            "tipCertainty", "tipJudgePanel", "tipPackTrust", "tipScaleLocation",
            "tipMeasureSample", "tipPassiveActive", "tipEvaluatePerformer", "tipSaveStandard",
            "tipSeRange", "tipCostTime", "tipDomainDif", "tipMcpk", "tipFailover",
            "tipCalAge", "tipLikelyStage", "tipSessionKeys",
        ):
            self.assertIn('id="%s"' % tip_id, html)
            self.assertIn('aria-controls="%sPanel"' % tip_id, html)
        self.assertIn("stopping and display settings", html)
        self.assertIn("failover", html)
        self.assertIn("COMMUNITY / UNSIGNED", html)
        self.assertIn("location and a range", html)
        self.assertIn("Likely MHC Stage", html)
        self.assertIn("session memory only", html)
        self.assertNotIn("pass/fail grade of the performer", html)

    def test_privacy_help_names_the_mcp_launcher(self):
        """The module command would import code from the folder that the MCP client starts in."""
        html = INDEX_HTML.read_text(encoding="utf-8")
        self.assertNotIn("-m aim.deploy.mcp", html)
        panel = html.split('id="helpPanelPrivacy"', 1)[1].split("</div>", 1)[0]
        self.assertIn("the absolute path of <code>bin/aim-deploy-mcp</code>", panel)
        self.assertTrue((ROOT.parent / "bin" / "aim-deploy-mcp").is_file())

    def test_help_script_and_styles_stay_offline(self):
        js = HELP_JS.read_text(encoding="utf-8")
        css = STYLES.read_text(encoding="utf-8")
        html = INDEX_HTML.read_text(encoding="utf-8")
        for word in STORAGE_WORDS:
            self.assertNotIn(word, js)
        self.assertNotIn("http://", js)
        self.assertNotIn("https://", js)
        self.assertIn("/api/diagnostics", js)
        self.assertIn("window.aimCall", js)
        self.assertNotIn("fetch(", js)
        self.assertIn(".help-drawer", css)
        self.assertIn(".help-tip", css)
        self.assertIn("script-src 'self'", html)
        self.assertNotIn("unsafe-inline", html)


class TestDiagnosticsApi(test_stub.Base):
    def test_diagnostics_matches_doctor_text_and_hides_secrets(self):
        environ = {
            "PATH": "/usr/bin:/bin",
            "AIM_PACKS_DIR": _AIM_PACKS_EMPTY,
            "VENICE_API_KEY": DUMMY_KEY,
        }
        app = App(environ=environ)
        lv = self.live(app)
        st, hd, body = lv.req("GET", "/api/diagnostics")
        self.assertEqual(st, 200)
        self.assertTrue(hd["content-type"].startswith("application/json"))
        payload = json.loads(body.decode("utf-8"))
        expected = doctor.format_text(doctor.collect(environ=environ, repo_root=TREE))
        self.assertEqual(payload["text"], expected)
        blob = body.decode("utf-8")
        self.assertNotIn(DUMMY_KEY, blob)
        self.assertNotIn(DUMMY_PREFIX, blob)
        self.assertIn("VENICE_API_KEY: set", payload["text"])
        self.assertIn("COMMUNITY / UNSIGNED", payload["text"])

    def test_help_js_is_served(self):
        lv = self.live()
        st, hd, body = lv.req("GET", "/help.js")
        self.assertEqual(st, 200)
        self.assertTrue(hd["content-type"].startswith("text/javascript"))
        self.assertEqual(body, HELP_JS.read_bytes())
        self.assertEqual(lv.req("GET", "/help.py")[0], 404)


if __name__ == "__main__":
    unittest.main()
