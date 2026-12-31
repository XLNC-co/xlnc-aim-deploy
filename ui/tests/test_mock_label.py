# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Every report states where its ratings came from, and every report on made-up ratings says so first."""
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
import unittest.mock
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_performer_measure_ui as PM
import test_seats
import test_stub

from aim.deploy.pack_select import load_seat_data
from aimui.active import score_active_request
from aimui.adapter import MockProvider
from aimui.labels import LABELS
from aimui.runner import Job, build_report
from aimui.server import App

BANNER = "MADE-UP RATINGS. Demo only. Not a measurement."
JUDGES = ("a-judge", "b-judge")
SAMPLE = "A performer's text, long enough to be rated."


class LiveFake(MockProvider):
    """A stand-in for a live provider. It opens no connection."""
    name = "live-fake"
    is_mock = False

    def complete(self, *, model=None, **kwargs):
        return super().complete(**kwargs)


def first_key(text):
    return next(iter(json.loads(text)))


class TestActiveLabel(unittest.TestCase):
    def score(self, *, provider=None, mock=True, **body):
        body = dict({"level": "L10", "responses": {"MHC-ACT-L08-01": SAMPLE, "MHC-ACT-L09-01": SAMPLE}}, **body)
        return score_active_request(body, provider=provider or MockProvider(), mock=mock)

    def task_ids(self):
        from aim.deploy.mhc_active_tasks import load_active_task_pack
        return [t["task_id"] for t in load_active_task_pack()["tasks"]]

    def supplied(self):
        judges = [i for (i, lv), s in load_seat_data().seats.items()
                  if lv == 10 and s.seat_scoring == "SCORED" and s.severity_se is not None][:3]
        return [{"task_id": t, "judge": j, "category": 5} for t in self.task_ids()[:2] for j in judges]

    def assert_banner_first(self, exports):
        self.assertEqual(exports["text"].splitlines()[0], BANNER)
        self.assertEqual(exports["markdown"].splitlines()[0], BANNER)
        self.assertTrue(exports["html"].startswith('<p class="mock-banner"><strong>%s</strong></p>' % BANNER))
        self.assertEqual(first_key(exports["json"]), "banner")
        self.assertEqual(json.loads(exports["json"])["banner"], BANNER)

    def test_mock_ratings_carry_the_banner_in_every_format(self):
        ids = self.task_ids()[:2]
        report = self.score(responses={i: SAMPLE for i in ids})
        self.assertGreater(report["n_ratings"], 0)
        self.assertEqual(report["ratings_source"], "mock")
        self.assertEqual(report["banner"], BANNER)
        self.assertEqual(json.loads(report["exports"]["json"])["ratings_source"], "mock")
        self.assert_banner_first(report["exports"])

    def test_mock_result_over_http_is_labeled(self):
        lv = test_stub.Live(App(provider=MockProvider(), environ={}))
        self.addCleanup(lv.close)
        st, report = lv.j("POST", "/api/active/score", {"level": "L10", "responses": {self.task_ids()[0]: SAMPLE}})
        self.assertEqual(st, 200)
        self.assertEqual(report["ratings_source"], "mock")
        self.assert_banner_first(report["exports"])

    def test_live_ratings_carry_no_banner(self):
        report = self.score(provider=LiveFake(), mock=False, responses={self.task_ids()[0]: SAMPLE})
        self.assertGreater(report["n_ratings"], 0)
        self.assertEqual(report["ratings_source"], "live")
        self.assertNotIn("banner", report)
        for blob in report["exports"].values():
            self.assertNotIn("MADE-UP", blob)

    def test_supplied_ratings_are_named_even_in_mock_mode(self):
        for body in ({"ratings": self.supplied()}, {"import_json": json.dumps({"ratings": self.supplied()})}):
            report = self.score(responses={}, **body)
            self.assertGreater(report["n_ratings"], 0)
            self.assertEqual(report["ratings_source"], "supplied")
            self.assertNotIn("banner", report)
            self.assertIn("Ratings source: supplied", report["exports"]["text"])

    def test_a_mock_export_brought_back_in_stays_mock(self):
        made = self.score(responses={self.task_ids()[0]: SAMPLE})
        for mock, provider in ((True, MockProvider()), (False, LiveFake())):
            again = self.score(provider=provider, mock=mock, responses={}, import_json=made["exports"]["json"])
            self.assertEqual(again["ratings"], made["ratings"])
            self.assertEqual(again["ratings_source"], "mock")
            self.assert_banner_first(again["exports"])

    def test_report_names_the_calibration_pack_apart_from_the_task_pack(self):
        report = self.score(responses={self.task_ids()[0]: SAMPLE})
        data = load_seat_data()
        self.assertEqual(report["calibration_pack_id"], data.pack_id)
        self.assertEqual(report["calibration_manifest_sha256"], data.manifest_sha256)
        self.assertEqual(report["calibration_age"]["pack_id"], data.pack_id)
        self.assertEqual(report["task_pack_sha256"], report["pack_sha256"])
        self.assertNotEqual(report["task_pack_sha256"], report["calibration_manifest_sha256"])
        for kind in ("text", "markdown", "html"):
            blob = report["exports"][kind]
            self.assertIn("Task pack SHA256: " + report["task_pack_sha256"], blob)
            self.assertIn("Calibration pack: " + data.pack_id, blob)
            self.assertIn("Calibration pack manifest SHA256: " + data.manifest_sha256, blob)
            self.assertIn("Calibration age (days): %d" % report["calibration_age"]["age_days"], blob)

    def test_the_label_changes_no_number(self):
        ids = self.task_ids()[:2]
        mock = self.score(responses={i: SAMPLE for i in ids})
        given = self.score(responses={}, ratings=mock["ratings"])
        for key in ("theta_hat", "se", "ci_80", "ci_95", "ci_99"):
            self.assertIsNotNone(mock[key])
            self.assertEqual(mock[key], given[key], key)
        self.assertNotIn("ratings_source", mock["active"])
        self.assertNotIn("banner", mock["active"])


class TestPassiveLabel(unittest.TestCase):
    def run_report(self, **over):
        lv = test_stub.Live(App(provider=MockProvider(), environ={}))
        self.addCleanup(lv.close)
        lv.j("POST", "/api/key", {"key": test_stub.SENTINEL})
        st, run = lv.j("POST", "/api/run", test_stub.good_run(reads=2, **over))
        self.assertEqual(st, 200, run)
        return lv.wait(run["job"])["report"]

    def test_mock_reports_carry_the_banner(self):
        for over in ({}, {"texts": [SAMPLE + " One.", SAMPLE + " Two."]}):
            report = self.run_report(**over)
            self.assertEqual(report["ratings_source"], "mock")
            self.assertEqual(report["banner"], BANNER)
            self.assertIn("PLACEHOLDER", report["labels"]["scoring_placeholder"])
            self.assertNotIn("ratings_source", report["score"])
            TestActiveLabel.assert_banner_first(self, report["exports"])

    def report_of(self, *, live, provider):
        job = Job("job-x", "L10", JUDGES[0], len(SAMPLE), None, 1, False, judges=list(JUDGES), live=live)
        job.provider = provider
        scorer = {"state": "OUT_OF_GRID", "document": None, "order": None}
        with unittest.mock.patch("aimui.runner.calibrated_score", return_value=scorer):
            return build_report(job)

    def test_live_report_is_live_and_has_no_banner(self):
        report = self.report_of(live=True, provider=LiveFake())
        self.assertEqual(report["ratings_source"], "live")
        self.assertNotIn("banner", report)
        for blob in report["exports"].values():
            self.assertNotIn("MADE-UP", blob)
        self.assertIn("Ratings source: live", report["exports"]["text"])
        self.assertNotIn("ratings_source", report["score"])

    def test_canned_replies_are_mock_whatever_the_run_mode_says(self):
        self.assertEqual(self.report_of(live=True, provider=MockProvider())["ratings_source"], "mock")


class TestPageLabel(PM.TestPerformerMeasureUi):
    """Only the tests below run here; the helpers come from the performer tests."""

    def test_label_text(self):
        self.assertEqual(LABELS["mock_banner"], BANNER)
        self.assertEqual(self.cfg["labels"]["mock_banner"], BANNER)

    def test_every_result_view_draws_the_banner_first(self):
        draw = PM.js_function(self.js, "drawReport")
        self.assertIn("renderMockBanner(warn, r.ratings_source);", draw)
        self.assertLess(draw.index("renderMockBanner("), draw.index("line("))
        compare = PM.js_function(self.js, "drawCompareResults")
        self.assertIn("renderMockBanner(root, res.ratings_source);", compare)
        self.assertLess(compare.index("renderMockBanner("), compare.index("root.appendChild("))
        active = PM.js_function(self.js, "renderActiveScore")
        self.assertIn("renderMockBanner(box, report.ratings_source);", active)
        self.assertLess(active.index("renderMockBanner("), active.index("box.appendChild("))
        css = (ROOT / "static" / "styles.css").read_text(encoding="utf-8")
        self.assertIn(".mock-banner {", css)

    def test_banner_element_and_download_fields(self):
        self.node(PM.DOM + "const S = { cfg: " + json.dumps(self.cfg) + " };\nconst BANNER = " + json.dumps(BANNER) + ";\n"
                  + self.extract("renderMockBanner", "ratingsSourceFields", "comparisonRatingsSource") + r"""
const box = make('div');
renderMockBanner(box, 'live'); renderMockBanner(box, 'supplied');
assert.strictEqual(box.children.length, 0);
renderMockBanner(box, 'mock');
assert.strictEqual(box.children[0].textContent, BANNER);
assert.ok(box.children[0].className.includes('mock-banner'));
const mock = Object.assign(ratingsSourceFields('mock'), { adaptive_stop: 1, banner: BANNER });
assert.strictEqual(Object.keys(mock)[0], 'banner');
assert.strictEqual(mock.banner, BANNER);
assert.strictEqual(mock.ratings_source, 'mock');
assert.deepStrictEqual(ratingsSourceFields('live'), { ratings_source: 'live' });
const of = (...s) => [{ samples: s.map(x => ({ report: { ratings_source: x } })) }];
assert.strictEqual(comparisonRatingsSource(of('live', 'live'), null), 'live');
assert.strictEqual(comparisonRatingsSource(of('live', 'mock'), null), 'mock');
assert.strictEqual(comparisonRatingsSource(of('live'), 'mock'), 'mock');
assert.strictEqual(comparisonRatingsSource([], null), 'mock');
""")

    def test_a_target_standard_from_a_mock_run_is_known_as_mock(self):
        self.node(PM.DOM + r"""
add('cmpTargetTheta', 'input');
const S = { cmpAppliedStandard: { theta: 0.5, se: 0.1, ratings_source: 'mock' } };
""" + self.extract("targetRatingsSource") + r"""
byId('cmpTargetTheta').value = '0.5000';
assert.strictEqual(targetRatingsSource(), 'mock');
byId('cmpTargetTheta').value = '0.7';
assert.strictEqual(targetRatingsSource(), null);
S.cmpAppliedStandard = null;
assert.strictEqual(targetRatingsSource(), null);
""")

    def test_downloads_start_with_the_source_fields(self):
        for button, source in (("saveReport", "S.report.ratings_source"), ("cmpExportBtn", "S.cmpResults.ratings_source")):
            start = self.js.index('byId("%s").addEventListener' % button)
            handler = self.js[start:self.js.index("\n  });\n", start)]
            self.assertIn("Object.assign(ratingsSourceFields(%s)," % source, handler)


# Keep only the tests named in this class body, so the performer tests do not run twice.
for _name in dir(PM.TestPerformerMeasureUi):
    if _name.startswith("test") and _name not in vars(TestPageLabel):
        setattr(TestPageLabel, _name, None)


class TestSeatPanelLabel(unittest.TestCase):
    def test_saved_seat_result_is_wrapped_and_the_scorer_document_is_untouched(self):
        lv = test_stub.Live(App(environ={}))
        self.addCleanup(lv.close)
        order = (test_seats.TREE / "data" / "seat_orders" / "order_l10.json").read_bytes()
        st, _hd, body = lv.req("POST", "/api/seats/score", raw=order)
        self.assertEqual(st, 200)
        served = json.loads(body)
        self.assertEqual(sorted(k for k in served if k != "calibration_age"), sorted(test_seats.RESULT_KEYS))
        src = test_seats.SEATS_JS.read_text(encoding="utf-8")
        text = body.decode("utf-8") if isinstance(body, bytes) else body
        PM.TestPerformerMeasureUi.node(self, "const assert = require('assert');\n" + PM.js_function(src, "suppliedResult")
                                       + "\nconst text = " + json.dumps(text) + r""";
const got = suppliedResult(text);
assert.ok(got.includes(text));
const doc = JSON.parse(got);
assert.deepStrictEqual(Object.keys(doc), ['ratings_source', 'seat_result']);
assert.strictEqual(doc.ratings_source, 'supplied');
assert.deepStrictEqual(doc.seat_result, JSON.parse(text));
""")
        # The same-panel comparison reads what the page saves.
        from aim.deploy.same_panel_compare import ORDER_SCHEMA, compare_document
        saved = {"ratings_source": "supplied", "seat_result": served}
        got = compare_document({"schema": ORDER_SCHEMA, "a": saved, "b": saved})
        self.assertTrue(got["compared"], got)
        self.assertEqual((got["delta"], got["ratings_source"]), (0.0, "supplied"))


if __name__ == "__main__":
    unittest.main()
