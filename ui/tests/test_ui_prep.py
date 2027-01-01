# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline tests for the unified progress table, local calibration freshness,
unsigned-pack stamps, and the items-by-judges usable-reads cap."""
import os as _os_packs
import tempfile as _tempfile_packs
_AIM_PACKS_EMPTY = _tempfile_packs.mkdtemp(prefix="aim-packs-empty-")
import atexit as _atexit_packs
import shutil as _shutil_packs
_atexit_packs.register(_shutil_packs.rmtree, _AIM_PACKS_EMPTY, True)
_os_packs.environ["AIM_PACKS_DIR"] = _AIM_PACKS_EMPTY
import json
import re
import sys
import unittest
from pathlib import Path
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from aimui.adapter import MockProvider  # noqa: E402
from aimui.freshness import (  # noqa: E402
    UNSIGNED_STAMP, UPGRADE_LINE, calibration_audit, parse_calibration_date,
    set_now_override,
)
from aimui.labels import REFUSALS  # noqa: E402
from aimui.panel import pack_calibrated_summary  # noqa: E402
from aimui.runner import max_usable_reads, reads_max_for_pack  # noqa: E402
from aimui.server import App  # noqa: E402
import test_stub  # noqa: E402

APP_JS = ROOT / "static" / "app.js"
INDEX_HTML = ROOT / "static" / "index.html"
PACK_CREATED = date(2026, 12, 22)
HELPER_MULTI = (
    "Multi-item scale (recommended over a single item): scores outputs across several items, "
    "which narrows the range. Use the result as one input to a release decision, with its "
    "standard error. The bundled pack is COMMUNITY / UNSIGNED."
)
HELPER_HOLISTIC = (
    "Single-read holistic (fallback without a scale pack): Takes one overall read "
    "per output for early prompt prototyping and rough checks before a "
    "dimension gates releases."
)
ANNUAL_NOTICE = "Open-source AIM Deploy receives a free baseline calibration snapshot once a year (with an out-of-cycle swap only if a provider shuts down an included judge endpoint). A free annual snapshot normally shows this notice after 100 days until you switch to the next annual free snapshot or a newer signed paid update."
STALE = ("Notice: calibration pack cal_2027_01_b9offset_only_r5 was created {date}, {n} days ago "
         "(older than 100 days). Scores still use this pack; newer calibration may be available. "
         + ANNUAL_NOTICE)


def _utc(day):
    return datetime(day.year, day.month, day.day, 12, 0, 0, tzinfo=timezone.utc)


class ClockMixin:
    def tearDown(self):
        set_now_override(None)


class TestUnifiedProgressTable(unittest.TestCase):
    def test_single_unified_table_replaces_duplicate_live_trace(self):
        src = APP_JS.read_text(encoding="utf-8")
        html = INDEX_HTML.read_text(encoding="utf-8")
        self.assertNotIn("Measurement Iterations — Live Trace", src)
        self.assertNotIn("Measurement Iterations — Live Trace", html)
        self.assertNotIn("function renderIterations(", src)
        self.assertIn("function renderJudgeProgress(", src)
        self.assertIn('"Judge Progress"', src)
        for col in ("Step", "Judge", "Rating", "θ", "Latency"):
            self.assertIn('"' + col + '"', src)
        self.assertIn("SE", src)
        self.assertIn("ΔSE", src)
        self.assertIn("range (", src)
        self.assertIn("usable reads", src)
        self.assertIn("Stopping rules:", src)
        self.assertIn("Stop reason:", src)
        self.assertIn('freshW = make("div", null, "pack-freshness")', src)
        self.assertNotIn("renderPackFreshness(drawer,", src)

    def test_item_column_shown_for_multi_item_and_hidden_for_holistic(self):
        src = APP_JS.read_text(encoding="utf-8")
        self.assertIn("function showItemColumn(", src)
        self.assertIn("item_count", src)
        self.assertIn('"Item"', src)
        block = src[src.index("function showItemColumn("):src.index("function showItemColumn(") + 700]
        self.assertIn("item_count", block)
        self.assertRegex(block, r"item_count\s*>\s*1")
        self.assertTrue("item_id" in block or "item" in block)


class TestCalibrationFreshness(ClockMixin, unittest.TestCase):
    def test_parse_missing_and_unparseable_dates_do_not_raise(self):
        self.assertIsNone(parse_calibration_date(None))
        self.assertIsNone(parse_calibration_date(""))
        self.assertIsNone(parse_calibration_date("not-a-date"))
        self.assertIsNone(parse_calibration_date("2026-13-40"))
        self.assertEqual(parse_calibration_date("2026-12-22"), PACK_CREATED)
        self.assertEqual(parse_calibration_date("2026-12-22T00:00:00Z"), PACK_CREATED)

    def test_under_90_days_is_neutral(self):
        set_now_override(_utc(PACK_CREATED + timedelta(days=12)))
        audit = calibration_audit()
        self.assertEqual(audit["calibration_date"], "2026-12-22")
        self.assertEqual(audit["age_days"], 12)
        self.assertEqual(audit["freshness_tier"], "current")
        self.assertIsNone(audit["freshness_notice"])
        self.assertEqual(audit["unsigned_stamp"], UNSIGNED_STAMP)
        self.assertEqual(audit["upgrade_line"], UPGRADE_LINE)
        self.assertFalse(audit["blocks_runs"])

    def test_90_to_179_days_shows_amber_notice(self):
        set_now_override(_utc(PACK_CREATED + timedelta(days=100)))
        audit = calibration_audit()
        self.assertEqual(audit["age_days"], 100)
        self.assertEqual(audit["freshness_tier"], "current")
        self.assertIsNone(audit["freshness_notice"])
        set_now_override(_utc(PACK_CREATED + timedelta(days=101)))
        audit = calibration_audit()
        self.assertEqual(audit["age_days"], 101)
        self.assertEqual(audit["freshness_tier"], "stale")
        self.assertEqual(audit["freshness_notice"], STALE.format(date="2026-12-22", n=101))

    def test_180_days_shows_stale_warning(self):
        set_now_override(_utc(PACK_CREATED + timedelta(days=180)))
        audit = calibration_audit()
        self.assertEqual(audit["age_days"], 180)
        self.assertEqual(audit["freshness_tier"], "stale")
        self.assertEqual(audit["freshness_notice"], STALE.format(date="2026-12-22", n=180))
        self.assertEqual(audit["unsigned_stamp"], UNSIGNED_STAMP)
        self.assertFalse(audit["blocks_runs"])

    def test_unsigned_stamp_and_exports_include_audit_fields(self):
        set_now_override(_utc(PACK_CREATED + timedelta(days=12)))
        app = App(provider=MockProvider(), environ={})
        lv = test_stub.Live(app)
        self.addCleanup(lv.close)
        st, _ = lv.j("POST", "/api/key", {"key": test_stub.SENTINEL})
        self.assertEqual(st, 200)
        st, cfg = lv.j("GET", "/api/config")
        self.assertEqual(st, 200)
        audit = cfg["calibration_audit"]
        self.assertEqual(audit["unsigned_stamp"], "COMMUNITY / UNSIGNED — Not an XLNC credential")
        self.assertEqual(audit["upgrade_line"], "Current signed packs: xlnc.co/aim-deploy · matt@xlnc.co")
        self.assertEqual(audit["signature_status"], "UNSIGNED")
        st, run = lv.j("POST", "/api/run", test_stub.good_run(reads=2))
        self.assertEqual(st, 200, run)
        snap = lv.wait(run["job"])
        self.assertEqual(snap["status"], "done")
        report = snap["report"]
        stamped = report["calibration_audit"]
        self.assertEqual(stamped["calibration_date"], "2026-12-22")
        self.assertEqual(stamped["age_days"], 12)
        self.assertEqual(stamped["freshness_tier"], "current")
        self.assertEqual(stamped["signature_status"], "UNSIGNED")
        exports = report["exports"]
        for kind in ("json", "html", "markdown", "text"):
            blob = exports[kind] if isinstance(exports[kind], str) else json.dumps(exports[kind])
            self.assertIn("COMMUNITY / UNSIGNED — Not an XLNC credential", blob)
            self.assertIn("Current signed packs: xlnc.co/aim-deploy · matt@xlnc.co", blob)
            self.assertIn("2026-12-22", blob)
            self.assertIn("12", blob)
            self.assertIn("UNSIGNED", blob)

    def test_stale_clock_does_not_block_runs(self):
        set_now_override(_utc(PACK_CREATED + timedelta(days=200)))
        app = App(provider=MockProvider(), environ={})
        lv = test_stub.Live(app)
        self.addCleanup(lv.close)
        st, _ = lv.j("POST", "/api/key", {"key": test_stub.SENTINEL})
        self.assertEqual(st, 200)
        st, run = lv.j("POST", "/api/run", test_stub.good_run(reads=2))
        self.assertEqual(st, 200, run)
        snap = lv.wait(run["job"])
        self.assertEqual(snap["status"], "done")
        self.assertEqual(snap["report"]["calibration_audit"]["freshness_tier"], "stale")
        self.assertFalse(snap["report"]["calibration_audit"]["blocks_runs"])

    def test_ui_source_carries_unsigned_stamp_and_quiet_upgrade_line(self):
        src = APP_JS.read_text(encoding="utf-8")
        html = INDEX_HTML.read_text(encoding="utf-8")
        blob = src + html
        self.assertIn("COMMUNITY / UNSIGNED — Not an XLNC credential", blob)
        self.assertIn("Current signed packs: xlnc.co/aim-deploy · matt@xlnc.co", blob)
        self.assertIn("calibration_audit", src)
        self.assertNotIn("popup", src.lower())


class TestItemsJudgesCap(unittest.TestCase):
    def test_holistic_cap_stays_22_and_multi_item_multiplies(self):
        summary = pack_calibrated_summary()
        self.assertEqual(summary["item_count"], 19)
        self.assertEqual(summary["distinct_judge_count"], 22)
        self.assertEqual(summary["max_usable_reads"], 418)
        self.assertEqual(summary["calibrated_identities_total"], 22)
        self.assertEqual(max_usable_reads(1, 22), 22)
        self.assertEqual(max_usable_reads(8, 22), 176)
        self.assertEqual(reads_max_for_pack(), 418)

    def test_default_startup_loads_shipped_v3_bank(self):
        import hashlib
        from aim.deploy import mhc_items
        bank_path = Path(__file__).resolve().parents[2] / "data" / "mhc_canonical_items_v1.json"
        digest = hashlib.sha256(bank_path.read_bytes()).hexdigest()
        self.assertEqual(digest, "9239116f65b6b752cecb7d8b0c2a044beb9f31d0d894eb0696400aa752d0c62c")
        bank = mhc_items.load_item_bank()
        self.assertEqual(bank["item_count"], 8)
        app = App(provider=MockProvider(), environ={})
        lv = test_stub.Live(app)
        self.addCleanup(lv.close)
        st, cfg = lv.j("GET", "/api/config")
        self.assertEqual(st, 200)
        self.assertEqual(cfg["item_count"], 19)
        self.assertEqual(cfg["distinct_judge_count"], 22)
        self.assertEqual(cfg["max_usable_reads"], 418)
        self.assertEqual(cfg["limits"]["reads_max"], 418)
        self.assertTrue(cfg["item_bank"]["present"])
        self.assertEqual(cfg["item_bank"]["item_count"], 19)
        self.assertEqual(cfg["item_bank"]["bank_id"], "mhc_passive_narrowband_v3")
        st, legacy = lv.j("GET", "/api/config?item_bank_id=mhc_canonical_items_v1")
        self.assertEqual(st, 200)
        self.assertEqual(legacy["item_count"], 8)
        self.assertEqual(legacy["max_usable_reads"], 176)
        self.assertEqual(legacy["item_bank"]["bank_id"], "mhc_canonical_items_v1")
        src = APP_JS.read_text(encoding="utf-8")
        self.assertIn("item_count > 1", src)

    def test_missing_item_bank_stays_holistic_and_fixture_raises_cap(self):
        from aim.deploy import mhc_items
        missing = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "does-not-exist-mhc-items.json"
        fixture = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "mhc_canonical_items_v1.json"
        app = App(provider=MockProvider(), environ={})
        lv = test_stub.Live(app)
        self.addCleanup(lv.close)
        mhc_items.set_items_path_override(missing)
        self.addCleanup(lambda: mhc_items.set_items_path_override(None))
        st, cfg = lv.j("GET", "/api/config")
        self.assertEqual(st, 200)
        self.assertEqual(cfg["item_count"], 1)
        self.assertEqual(cfg["max_usable_reads"], 22)
        self.assertFalse(cfg["item_bank"]["present"])
        mhc_items.set_items_path_override(fixture)
        st, cfg = lv.j("GET", "/api/config")
        self.assertEqual(st, 200)
        self.assertEqual(cfg["item_count"], 3)
        self.assertEqual(cfg["max_usable_reads"], 66)
        self.assertTrue(cfg["item_bank"]["present"])
        self.assertTrue(cfg["item_bank"]["uncalibrated"])

    def test_config_exposes_item_judge_and_cap_fields(self):
        app = App(provider=MockProvider(), environ={})
        lv = test_stub.Live(app)
        self.addCleanup(lv.close)
        st, cfg = lv.j("GET", "/api/config")
        self.assertEqual(st, 200)
        self.assertEqual(cfg["item_count"], 19)
        self.assertEqual(cfg["distinct_judge_count"], 22)
        self.assertEqual(cfg["max_usable_reads"], 418)
        self.assertEqual(cfg["limits"]["reads_max"], 418)
        self.assertEqual(cfg["pack_summary"]["item_count"], 19)
        self.assertEqual(cfg["pack_summary"]["distinct_judge_count"], 22)
        self.assertEqual(cfg["pack_summary"]["max_usable_reads"], 418)

    def test_passive_and_active_scale_sections(self):
        html = INDEX_HTML.read_text(encoding="utf-8")
        passive = "Passive Scales"
        active = "Active Scales"
        self.assertIn(passive, html)
        self.assertIn(active, html)
        self.assertLess(html.index(passive), html.index(active))
        self.assertIn(
            "Score existing outputs to set standards or monitor production.",
            html,
        )
        self.assertIn(
            "Prompt a model, human, or robot with calibrated tasks to test peak capability.",
            html,
        )
        self.assertIn("19 of the 24 admitted items (L8 to L12)", html)
        self.assertIn("active by default", html)
        self.assertIn("canonical active pack", html)
        self.assertIn("20 calibrated L8–L12 tasks", html)
        self.assertIn("Apache-2.0 · 20 tasks", html)
        self.assertIn("id=\"scaleActiveMhcBtn\"", html)
        self.assertIn("id=\"activeScoreBtn\"", html)
        self.assertIn(HELPER_MULTI, html)
        self.assertIn(HELPER_HOLISTIC, html)

    def test_frontend_uses_computed_cap_and_helper_copy(self):
        src = APP_JS.read_text(encoding="utf-8")
        html = INDEX_HTML.read_text(encoding="utf-8")
        self.assertIn("max_usable_reads", src)
        self.assertIn("item_count", src)
        self.assertIn(HELPER_MULTI, html)
        self.assertIn(HELPER_HOLISTIC, html)
        self.assertIn("function readsMax()", src)
        reads_fn = src[src.index("function readsMax()"):src.index("function readsMax()") + 500]
        self.assertIn("max_usable_reads", reads_fn)
        self.assertIn("Max reads:", src)
        self.assertIn("P(theta >", src)


class TestPortfolioPoolingUi(unittest.TestCase):
    def test_measure_view_offers_single_and_portfolio_modes(self):
        html = INDEX_HTML.read_text(encoding="utf-8")
        src = APP_JS.read_text(encoding="utf-8")
        self.assertIn("Single work sample", html)
        self.assertIn("Multi-sample portfolio", html)
        self.assertIn("Pooling 10 to 20 separate samples narrows the interval.", html)
        self.assertIn("id=\"portfolioPaste\"", html)
        self.assertIn("function collectPortfolioTexts(", src)
        self.assertIn("function renderPortfolioSummary(", src)
        self.assertIn("Process Capability (Taguchi Cpk)", src)
        self.assertIn("LSL (business goal lower limit on MHC)", src)

    def test_sample_column_only_when_multiple_texts(self):
        src = APP_JS.read_text(encoding="utf-8")
        self.assertIn("function showSampleColumn(", src)
        self.assertIn('"Sample"', src)
        block = src[src.index("function showSampleColumn("):src.index("function showSampleColumn(") + 700]
        self.assertRegex(block, r"nTexts\s*>\s*1")
        self.assertIn("withSample", src)

    def test_portfolio_cap_scales_with_sample_count(self):
        self.assertEqual(max_usable_reads(8, 22, 1), 176)
        self.assertEqual(max_usable_reads(8, 22, 2), 352)
        self.assertEqual(max_usable_reads(8, 22, 10), 1760)
        src = APP_JS.read_text(encoding="utf-8")
        self.assertIn("samples x", src)

    def test_single_sample_run_keeps_default_workflow(self):
        app = App(provider=MockProvider(), environ={})
        lv = test_stub.Live(app)
        self.addCleanup(lv.close)
        st, _ = lv.j("POST", "/api/key", {"key": test_stub.SENTINEL})
        self.assertEqual(st, 200)
        st, run = lv.j("POST", "/api/run", test_stub.good_run(reads=2))
        self.assertEqual(st, 200, run)
        snap = lv.wait(run["job"])
        self.assertEqual(snap["status"], "done")
        report = snap["report"]
        self.assertEqual(report.get("n_texts"), 1)
        self.assertEqual(report.get("sample_mode"), "single")
        self.assertEqual(report.get("max_usable_reads"), 418)
        self.assertFalse((report.get("capability") or {}).get("available"))

    def test_multi_sample_portfolio_api_run_exports_and_cap(self):
        app = App(provider=MockProvider(), environ={})
        lv = test_stub.Live(app)
        self.addCleanup(lv.close)
        st, _ = lv.j("POST", "/api/key", {"key": test_stub.SENTINEL})
        self.assertEqual(st, 200)
        body = test_stub.good_run(
            reads=6,
            texts=[
                "First separate work sample for the portfolio pool.",
                "Second separate work sample for the portfolio pool.",
            ],
            lsl=-1.33885829110746,
        )
        st, run = lv.j("POST", "/api/run", body)
        self.assertEqual(st, 200, run)
        self.assertEqual(run["reads_requested"], 6)
        snap = lv.wait(run["job"])
        self.assertEqual(snap["status"], "done")
        self.assertEqual(snap.get("n_texts"), 2)
        report = snap["report"]
        self.assertEqual(report.get("n_texts"), 2)
        self.assertEqual(report.get("sample_mode"), "portfolio")
        self.assertEqual(report.get("max_usable_reads"), 836)
        self.assertEqual(report["reads"]["cap"], 836)
        portfolio = report.get("portfolio") or {}
        self.assertEqual(portfolio.get("n_texts"), 2)
        self.assertTrue(portfolio.get("per_text"))
        self.assertIn("capability", report)
        samples = {row.get("sample") for row in report.get("iterations") or []}
        self.assertTrue(samples.issubset({1, 2}))
        self.assertTrue(any(row.get("sample") in (1, 2) for row in report.get("iterations") or []))
        exports = report["exports"]
        for kind in ("json", "html", "markdown", "text"):
            blob = exports[kind] if isinstance(exports[kind], str) else json.dumps(exports[kind])
            self.assertIn("COMMUNITY / UNSIGNED — Not an XLNC credential", blob)
            self.assertIn("Portfolio texts: 2", blob)
            self.assertIn("Process Capability (Taguchi Cpk)", blob)
        json_blob = exports["json"]
        self.assertIn("capability", json_blob)
        self.assertIn("per_text", json_blob)

    def test_portfolio_reads_clamp_to_scaled_cap(self):
        app = App(provider=MockProvider(), environ={})
        lv = test_stub.Live(app)
        self.addCleanup(lv.close)
        st, _ = lv.j("POST", "/api/key", {"key": test_stub.SENTINEL})
        self.assertEqual(st, 200)
        body = test_stub.good_run(
            reads=9999,
            texts=["Sample A for clamp.", "Sample B for clamp."],
        )
        st, run = lv.j("POST", "/api/run", body)
        self.assertEqual(st, 200, run)
        self.assertEqual(run["reads_requested"], 836)
        self.assertTrue(run["reads_clamped"])
        lv.j("POST", "/api/cancel", {"job": run["job"]})


class TestScopeAndRankWording(unittest.TestCase):
    """RT-E-05, RT-E-19, RT-E-23: performer scope, live-call refusal, item count, MCpk phrase, signature meaning."""

    GUIDANCE = "Prompt a model, human, or robot with calibrated tasks to test peak capability."
    SCOPE = ("Designed for behavioral residuals (texts) from people, AI systems, or robots; the shipped calibration "
             "and validation evidence covers AI-generated texts only.")

    def setUp(self):
        self.html = INDEX_HTML.read_text(encoding="utf-8")
        self.js = APP_JS.read_text(encoding="utf-8")

    def _panel(self, element_id):
        start = self.html.index('<div id="%s"' % element_id)
        return self.html[start:self.html.index("</div>", start)]

    def test_performer_scope_is_under_the_guidance_and_in_the_help(self):
        self.assertRegex(self.html, re.escape(self.GUIDANCE) + r"</p>\s*<p [^>]*>" + re.escape(self.SCOPE) + "</p>")
        self.assertIn(self.SCOPE, self._panel("tipEvaluatePerformerPanel"))

    def test_live_refusal_names_the_provider_limit(self):
        self.assertEqual(REFUSALS["LIVE_NOT_BUILT"], "This provider cannot make live calls in this version.")

    def test_item_count_matches_the_configuration(self):
        cfg = App(provider=MockProvider(), environ={}).config()
        phrase = "%d of the %d admitted items (L8 to L12)" % (
            cfg["item_bank"]["item_count"], cfg["passive_narrowband_v3"]["item_count"])
        self.assertEqual(phrase, "19 of the 24 admitted items (L8 to L12)")
        self.assertIn(phrase, self.html)

    def test_judge_choice_is_a_rank_not_an_optimum(self):
        for text in (self.html, self.js):
            self.assertIn("the highest-ranked available judge by MCpk", text)
            self.assertNotRegex(text, r"(?i)optimal judge|optimal by MCpk")

    def test_signature_meaning_is_stated(self):
        self.assertIn("A signature shows who issued a pack and that it has not changed; "
                      "it is not proof that its values are accurate.", self._panel("tipPackTrustPanel"))


class TestActiveMhcUi(unittest.TestCase):
    def test_active_scales_frontend_hooks(self):
        html = INDEX_HTML.read_text(encoding="utf-8")
        src = APP_JS.read_text(encoding="utf-8")
        self.assertIn("Passive Scales", html)
        self.assertLess(html.index("Passive Scales"), html.index("Active Scales"))
        self.assertIn("canonical active pack", html)
        self.assertIn("Copy JSON prompts", html)
        self.assertIn("Copy Markdown prompts", html)
        self.assertIn("Copy text prompts", html)
        self.assertIn("Import responses JSON keyed by task_id", html)
        self.assertIn("Elicitation is off", html)
        self.assertIn("function setScaleMode(", src)
        self.assertIn("function collectActiveResponses(", src)
        self.assertIn("/api/active-pack", src)
        self.assertIn("/api/active/score", src)
        self.assertIn("active_pack", src)
        self.assertIn("task_count", src)
        self.assertIn("activePackTaskPill", html)
        self.assertIn("setScaleMode(\"passive\")", src)
        self.assertIn("COMMUNITY / UNSIGNED", src)

    def test_active_pack_api_and_offline_score_exports(self):
        app = App(provider=MockProvider(), environ={})
        lv = test_stub.Live(app)
        self.addCleanup(lv.close)
        st, pack = lv.j("GET", "/api/active-pack")
        self.assertEqual(st, 200)
        self.assertEqual(pack.get("scale_id"), "mhc-l8l12-active-canonical")
        self.assertEqual(pack.get("task_count"), 20)
        self.assertEqual(len(pack.get("tasks") or []), 20)
        self.assertTrue(pack["tasks"][0].get("prompt_text"))
        self.assertEqual(pack.get("sha256"), "028187ee2ac702f78beb5187c23cdfeca774350c53de406da3177c0c60fbe3d8")
        self.assertFalse((pack.get("elicitation") or {}).get("enabled"))
        self.assertIn("json", pack.get("exports") or {})
        self.assertIn("markdown", pack.get("exports") or {})
        self.assertIn("text", pack.get("exports") or {})
        responses = {task["task_id"]: "Performer response for " + task["task_id"] for task in pack["tasks"][:4]}
        st, scored = lv.j("POST", "/api/active/score", {
            "level": "L10",
            "responses": responses,
            "lsl": -1.33885829110746,
        })
        self.assertEqual(st, 200, scored)
        self.assertEqual(scored.get("scale_mode"), "active")
        self.assertIsInstance(scored.get("theta_hat"), float)
        self.assertIsInstance(scored.get("se"), float)
        cap = scored.get("capability") or {}
        self.assertTrue(cap.get("available"), cap)
        self.assertIsInstance(cap.get("cpl"), float)
        self.assertIsInstance(cap.get("cpm"), float)
        self.assertNotIn("pass", cap)
        self.assertNotIn("fail", cap)
        exports = scored.get("exports") or {}
        for kind in ("json", "html", "markdown", "text"):
            blob = exports[kind]
            self.assertIn("COMMUNITY / UNSIGNED", blob)
            self.assertIn("mhc-l8l12-active-canonical", blob)
            self.assertIn("Taguchi", blob)
        json_blob = exports["json"]
        self.assertIn("capability", json_blob)
        self.assertIn("per_task", json_blob)

    def test_active_elicit_makes_zero_network_calls_in_mock(self):
        app = App(provider=MockProvider(), environ={
            "AIM_ACTIVE_TARGET_URL": "https://example.invalid/v1/chat/completions",
            "AIM_ACTIVE_TARGET_MODEL": "local-target",
        })
        lv = test_stub.Live(app)
        self.addCleanup(lv.close)
        st, payload = lv.j("POST", "/api/active/elicit", {"task_ids": ["MHC-ACT-L08-01"]})
        self.assertEqual(st, 200)
        self.assertFalse(payload.get("ok"))
        self.assertFalse(payload.get("network"))
        self.assertFalse(payload.get("enabled"))
        self.assertEqual(payload.get("responses"), {})

    def test_config_keeps_passive_default_and_exposes_active_pack(self):
        app = App(provider=MockProvider(), environ={})
        lv = test_stub.Live(app)
        self.addCleanup(lv.close)
        st, cfg = lv.j("GET", "/api/config")
        self.assertEqual(st, 200)
        self.assertEqual(cfg.get("scale_mode_default"), "passive")
        active = cfg.get("active_pack") or {}
        self.assertTrue(active.get("present"))
        self.assertEqual(active.get("task_count"), 20)
        self.assertEqual(active.get("scale_id"), "mhc-l8l12-active-canonical")
        self.assertEqual(cfg["item_count"], 19)


class TestBoundarySeR5Ui(unittest.TestCase):
    def test_config_exposes_boundary_se_r5_sha_and_upper_tail_disclosure(self):
        app = App(provider=MockProvider(), environ={})
        lv = test_stub.Live(app)
        self.addCleanup(lv.close)
        st, cfg = lv.j("GET", "/api/config")
        self.assertEqual(st, 200)
        r5 = cfg.get("boundary_se_r5") or {}
        self.assertTrue(r5.get("present"))
        self.assertEqual(r5.get("artifact_id"), "mhc-boundary-se-r5-v1")
        self.assertEqual(r5.get("sha256"), "20c7317f8de7ab1343f275f60ce2447a1b9b1d7b846cd07f0f3c734a1b07cd9e")
        self.assertEqual((r5.get("se_cut") or {}).get("12|13", {}).get("se_cut_r5"), 0.2147)
        disclosure = r5.get("upper_tail_disclosure_12_13") or {}
        self.assertEqual(disclosure.get("se_cut"), 0.2147)
        self.assertEqual(disclosure.get("boot_se"), 0.1893)
        self.assertEqual(disclosure.get("panel_jackknife_se"), 0.1013)
        self.assertIn("0.2147", disclosure.get("note") or "")
        self.assertIn("COMMUNITY / UNSIGNED", r5.get("unsigned_note") or "")
        self.assertIn("not a credential", r5.get("unsigned_note") or "")

    def test_ui_renders_r5_matched_panel_and_12_13_disclosure(self):
        html = INDEX_HTML.read_text(encoding="utf-8")
        src = APP_JS.read_text(encoding="utf-8")
        self.assertIn("Cal-2027.01 r5 matched-panel boundary SE", html)
        self.assertIn("12|13 upper-tail standard error = 0.2147", html)
        self.assertIn("Oct 25 frozen ruler", html)
        self.assertIn("COMMUNITY / UNSIGNED", html)
        self.assertIn("Not a credential", html)
        self.assertIn("function renderBoundarySeR5(", src)
        self.assertIn("Cal-2027.01 r5 matched-panel combined SE", src)
        self.assertIn("Oct 25 frozen ruler combined SE", src)
        self.assertIn("upper_tail_disclosure_12_13", src)
        self.assertIn("boundary_se_r5", src)
        self.assertIn("renderBoundarySeR5(box, portfolio)", src)
        self.assertIn("renderBoundarySeR5(box, report)", src)

    def test_active_score_and_portfolio_run_include_r5_fields(self):
        app = App(provider=MockProvider(), environ={})
        lv = test_stub.Live(app)
        self.addCleanup(lv.close)
        st, pack = lv.j("GET", "/api/active-pack")
        self.assertEqual(st, 200)
        responses = {task["task_id"]: "Performer response for " + task["task_id"] for task in pack["tasks"][:4]}
        st, scored = lv.j("POST", "/api/active/score", {
            "level": "L10",
            "responses": responses,
            "lsl": -1.33885829110746,
        })
        self.assertEqual(st, 200, scored)
        r5 = scored.get("boundary_se_r5") or {}
        self.assertEqual(r5.get("sha256"), "20c7317f8de7ab1343f275f60ce2447a1b9b1d7b846cd07f0f3c734a1b07cd9e")
        self.assertEqual(r5.get("label_r5"), "Cal-2027.01 r5")
        self.assertIsInstance(scored.get("se_combined_r5"), float)
        self.assertEqual((scored.get("upper_tail_disclosure_12_13") or {}).get("se_cut"), 0.2147)
        blob = (scored.get("exports") or {}).get("text") or ""
        self.assertIn("Cal-2027.01 r5 matched-panel combined boundary SE", blob)
        self.assertIn("0.2147", blob)
        self.assertIn("COMMUNITY / UNSIGNED", blob)
        st, _ = lv.j("POST", "/api/key", {"key": test_stub.SENTINEL})
        self.assertEqual(st, 200)
        body = test_stub.good_run(
            reads=6,
            texts=[
                "First separate work sample for the portfolio pool.",
                "Second separate work sample for the portfolio pool.",
            ],
            lsl=-1.33885829110746,
        )
        st, run = lv.j("POST", "/api/run", body)
        self.assertEqual(st, 200, run)
        snap = lv.wait(run["job"])
        self.assertEqual(snap["status"], "done")
        portfolio = (snap.get("report") or {}).get("portfolio") or {}
        self.assertIsInstance((portfolio.get("boundary_se_r5") or {}).get("se_combined_r5"), float)
        self.assertEqual((portfolio.get("upper_tail_disclosure_12_13") or {}).get("se_cut"), 0.2147)
        exports = (snap.get("report") or {}).get("exports") or {}
        text = exports.get("text") or ""
        self.assertIn("Cal-2027.01 r5 matched-panel combined boundary SE", text)
        self.assertIn("0.2147", text)
        self.assertIn("COMMUNITY / UNSIGNED — Not an XLNC credential", text)


class TestNewMhcPackUi(unittest.TestCase):
    def test_config_exposes_new_packs_beside_untouched_banks(self):
        app = App(provider=MockProvider(), environ={})
        lv = test_stub.Live(app)
        self.addCleanup(lv.close)
        st, cfg = lv.j("GET", "/api/config")
        self.assertEqual(st, 200)
        self.assertEqual(cfg["item_count"], 19)
        bank = cfg.get("item_bank") or {}
        self.assertTrue(bank.get("present"))
        self.assertEqual(bank.get("item_count"), 19)
        active = cfg.get("active_pack") or {}
        self.assertTrue(active.get("present"))
        self.assertEqual(active.get("task_count"), 20)
        r5 = cfg.get("boundary_se_r5") or {}
        self.assertTrue(r5.get("present"))
        self.assertEqual(r5.get("sha256"), "20c7317f8de7ab1343f275f60ce2447a1b9b1d7b846cd07f0f3c734a1b07cd9e")
        passive = cfg.get("passive_narrowband_v1_1") or {}
        self.assertTrue(passive.get("present"))
        self.assertEqual(passive.get("sha256"), "1d4afbdf9ab90b16a3934f73df73f46b457a437162b8e7cb1ab268068bc2b675")
        self.assertEqual(passive.get("version"), "1.1")
        self.assertEqual(passive.get("item_count"), 11)
        self.assertEqual((passive.get("admitted_counts") or {}).get("total"), 11)
        self.assertEqual(passive.get("k_eff_admitted_bank"), 6.883)
        self.assertIn("Guttman-like overfit", passive.get("qa_disclosure") or "")
        self.assertIn("COMMUNITY / UNSIGNED", passive.get("unsigned_note") or "")
        self.assertIn("not a credential", passive.get("unsigned_note") or "")
        cat = cfg.get("active_cat_v1") or {}
        self.assertTrue(cat.get("present"))
        self.assertEqual(cat.get("sha256"), "04a18b78cbbe1ce9c5b7f5328ad572d6bb7e257a8ad0358dac649d47ebe5a3fb")
        self.assertEqual(
            cat.get("scope_boundary"),
            "Active CAT probes candidate LLMs only. It was calibrated on AI outputs, not on people, and has not been checked for scoring individual people.",
        )
        self.assertEqual(cat.get("candidate_count"), 30)
        self.assertEqual(cat.get("admitted_count"), 13)
        self.assertEqual(cat.get("k_eff"), 12.0)
        self.assertIn("MHC-ACT-L12-07", cat.get("qa_disclosure") or "")
        self.assertIn("ANCHOR_UNDERFIT_DISCLOSED", cat.get("qa_disclosure") or "")
        self.assertIn("COMMUNITY / UNSIGNED", cat.get("unsigned_note") or "")
        self.assertIn("not a credential", cat.get("unsigned_note") or "")

    def test_ui_surfaces_instrument_level_status_without_changing_existing_copy(self):
        html = INDEX_HTML.read_text(encoding="utf-8")
        src = APP_JS.read_text(encoding="utf-8")
        self.assertIn("19 of the 24 admitted items (L8 to L12)", html)
        self.assertIn("20 calibrated L8–L12 tasks", html)
        self.assertIn("passiveNarrowbandNote", html)
        self.assertIn("activeCatNote", html)
        self.assertIn("Phase 1 Passive Narrow-Band MHC pack v1.1", html)
        self.assertIn("Phase 2 Active MHC CAT pack v1", html)
        self.assertIn("Active CAT probes candidate LLMs only. It was calibrated on AI outputs, not on people, and has not been checked for scoring individual people. If you use results in decisions about a person, you are responsible for the validity evidence and legal duties of that use.", html)
        self.assertIn("COMMUNITY / UNSIGNED", html)
        self.assertIn("Not a credential", html)
        self.assertIn("passive_narrowband_v1_1", src)
        self.assertIn("active_cat_v1", src)
        self.assertIn("function renderNewMhcPackNotes(", src)
        self.assertIn("COMMUNITY / UNSIGNED", src)

    @unittest.skipUnless(_shutil_packs.which("node"), "node is not installed")
    def test_rendered_active_cat_note_keeps_scope_and_adds_responsibility(self):
        app = App(provider=MockProvider(), environ={})
        lv = test_stub.Live(app)
        self.addCleanup(lv.close)
        st, cfg = lv.j("GET", "/api/config")
        self.assertEqual(st, 200)
        frozen = json.loads((ROOT.parent / "data" / "mhc_active_cat_v1.json").read_text(encoding="utf-8"))
        scope = frozen["scope_boundary"]
        self.assertEqual(scope, "Active CAT probes candidate LLMs only. It was calibrated on AI outputs, not on people, and has not been checked for scoring individual people.")
        responsibility = "If you use results in decisions about a person, you are responsible for the validity evidence and legal duties of that use."
        src = APP_JS.read_text(encoding="utf-8")
        code = src[src.index("  var DISCLOSURE_WORDS = ["):src.index("  function applyActivePackTaskCount(")]
        import subprocess
        harness = """
var S = {cfg: CFG};
var notes = {
  passiveNarrowbandNote: {hidden: false},
  activeCatNote: {textContent: "", setAttribute: function () {}, removeAttribute: function () {}}
};
function byId(id) { return notes[id] || null; }
CODE
renderNewMhcPackNotes();
var first = notes.activeCatNote.textContent;
renderNewMhcPackNotes();
console.log(JSON.stringify([first, notes.activeCatNote.textContent]));
"""
        harness = harness.replace("CFG", json.dumps({"active_cat_v1": cfg["active_cat_v1"]}))
        harness = harness.replace("\nCODE\n", "\n" + code + "\n")
        out = subprocess.run(["node", "-e", harness], capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        rendered, again = json.loads(out.stdout)
        self.assertEqual(rendered.count(scope), 1)
        self.assertIn(responsibility, rendered)
        self.assertIn(scope + " " + responsibility, rendered)
        self.assertEqual(rendered.count(responsibility), 1)
        self.assertNotIn("The MHC probe was calibrated on AI outputs", rendered)
        self.assertEqual(again, rendered)
        html = INDEX_HTML.read_text(encoding="utf-8")
        static = re.search(r'<p id="activeCatNote"[^>]*>(.*?)</p>', html)
        self.assertIsNotNone(static)
        self.assertEqual(static.group(1), rendered)


class TestPassiveNarrowbandV3Ui(unittest.TestCase):
    def test_config_exposes_passive_narrowband_v3_additively(self):
        app = App(provider=MockProvider(), environ={})
        lv = test_stub.Live(app)
        self.addCleanup(lv.close)
        st, cfg = lv.j("GET", "/api/config")
        self.assertEqual(st, 200)
        for key in ("active_pack", "item_bank", "boundary_se_r5", "passive_narrowband_v1_1", "active_cat_v1"):
            self.assertIn(key, cfg)
        self.assertEqual((cfg.get("item_bank") or {}).get("item_count"), 19)
        self.assertEqual((cfg.get("active_pack") or {}).get("task_count"), 20)
        self.assertEqual(
            (cfg.get("passive_narrowband_v1_1") or {}).get("sha256"),
            "1d4afbdf9ab90b16a3934f73df73f46b457a437162b8e7cb1ab268068bc2b675",
        )
        self.assertEqual(
            (cfg.get("active_cat_v1") or {}).get("sha256"),
            "04a18b78cbbe1ce9c5b7f5328ad572d6bb7e257a8ad0358dac649d47ebe5a3fb",
        )
        v3 = cfg.get("passive_narrowband_v3") or {}
        self.assertTrue(v3.get("present"))
        self.assertEqual(v3.get("sha256"), "8d4bfdfd74e3bd9b4a8ed016f7ebba50d71d5554d8174cef80b6d3c94e546aab")
        self.assertEqual(v3.get("version"), "3.0")
        self.assertEqual(v3.get("item_count"), 24)
        self.assertEqual(v3.get("n_admissible"), 19)
        self.assertEqual(v3.get("n_disclosed_non_zero_margin"), 5)
        self.assertIn("not a credential", v3.get("qa_disclosure") or "")
        self.assertIn("COMMUNITY / UNSIGNED", v3.get("unsigned_note") or "")


class TestActiveHybridV3Ui(unittest.TestCase):
    def test_config_exposes_active_hybrid_v3_additively(self):
        app = App(provider=MockProvider(), environ={})
        lv = test_stub.Live(app)
        self.addCleanup(lv.close)
        st, cfg = lv.j("GET", "/api/config")
        self.assertEqual(st, 200)
        for key in (
            "active_pack",
            "item_bank",
            "boundary_se_r5",
            "passive_narrowband_v1_1",
            "active_cat_v1",
            "passive_narrowband_v3",
        ):
            self.assertIn(key, cfg)
        hv = cfg.get("active_hybrid_v3") or {}
        self.assertTrue(hv.get("present"))
        self.assertEqual(
            hv.get("sha256"),
            "cf843e776686c89482925b39d06ea6b8962b6715b3192c87b015a5920ff83300",
        )
        self.assertEqual(
            hv.get("schema_sha256"),
            "125d853aea36ef4da35fca5bf72cbf8b615893b15a0ba7fc5785f60909f83545",
        )
        self.assertEqual(hv.get("tier1_count"), 5)
        self.assertEqual(hv.get("tier2_count"), 60)
        self.assertEqual(hv.get("certified_strict_count"), 15)
        self.assertIn("not a credential", hv.get("qa_disclosure") or "")
        self.assertIn("COMMUNITY / UNSIGNED", hv.get("unsigned_note") or "")



class TestAnnualSnapshotHelp(ClockMixin, unittest.TestCase):
    def assert_policy(self, text):
        for phrase in (
            "Open-source AIM Deploy receives a free baseline calibration snapshot once a year.",
            "XLNC makes an out-of-cycle swap only if a provider shuts down an included judge endpoint",
            "Annual Public LLM Judge Calibration Updates",
            "US$3,600 per organization per year",
            "signed public judge calibration packs for the MHC scale",
            "checks monthly for quiet provider drift and weekly for new models that are better, faster, or cheaper",
            "renews automatically every year until canceled",
            "renewal reminder email 30 days before renewal",
            "from day 101",
            "does not mean that another free snapshot is due",
        ):
            self.assertIn(phrase, text)

    def test_sidebar_and_import_help(self):
        from html.parser import HTMLParser

        class Sections(HTMLParser):
            def __init__(self):
                super().__init__()
                self.stack = []
                self.parts = {"scaleFooterDetails": [], "packSheetCalibrationUpdates": [], "calibrationUpdateSummary": []}

            def handle_starttag(self, tag, attrs):
                if tag in ("area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"):
                    return
                self.stack.append((tag, dict(attrs).get("id")))

            def handle_endtag(self, tag):
                for i in range(len(self.stack) - 1, -1, -1):
                    if self.stack[i][0] == tag:
                        del self.stack[i:]
                        break

            def handle_data(self, data):
                ids = {ident for _, ident in self.stack}
                for key in self.parts:
                    if key in ids:
                        self.parts[key].append(data)

        parser = Sections()
        parser.feed(INDEX_HTML.read_text(encoding="utf-8"))
        for key in ("scaleFooterDetails", "packSheetCalibrationUpdates"):
            self.assert_policy(" ".join(parser.parts[key]))
        self.assertIn("one baseline calibration snapshot a year", " ".join(parser.parts["calibrationUpdateSummary"]))

    def test_stale_freshness_view_renders_help(self):
        import shutil
        import subprocess

        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        src = APP_JS.read_text(encoding="utf-8")
        start = src.index("  function appendCalibrationUpdateHelp(")
        end = src.index("  function showSampleColumn(", start)
        set_now_override(_utc(PACK_CREATED + timedelta(days=100)))
        current = calibration_audit()
        set_now_override(_utc(PACK_CREATED + timedelta(days=101)))
        stale = calibration_audit()
        script = """
const assert = require('assert');
function make(tag, text, cls) {
  return {tag: tag, text: text || '', cls: cls || '', children: [],
    appendChild(child) { this.children.push(child); return child; },
    setAttribute() {}};
}
function empty(node) {node.children = []; return node;}
function text(node) {return [node.text || ''].concat((node.children || []).map(text)).join(' ');}
var UNSIGNED_STAMP = 'COMMUNITY / UNSIGNED';
var UPGRADE_LINE = '';
""" + src[start:end] + "\nvar current = " + json.dumps(current) + ";\nvar stale = " + json.dumps(stale) + ";" + """
var box = make('div');
renderPackFreshness(box, current);
assert.strictEqual(box.children.filter(function(n){return n.tag === 'details';}).length, 0);
renderPackFreshness(box, stale);
var help = box.children.filter(function(n){return n.tag === 'details';});
assert.strictEqual(help.length, 1);
console.log(text(help[0]));
"""
        result = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assert_policy(result.stdout)
