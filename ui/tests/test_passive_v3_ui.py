# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC. Patent pending.
"""Offline UI tests for the default Passive MHC v3.0 bank."""
import os as _os_packs
import tempfile as _tempfile_packs
_AIM_PACKS_EMPTY = _tempfile_packs.mkdtemp(prefix="aim-packs-empty-")
import atexit as _atexit_packs
import shutil as _shutil_packs
_atexit_packs.register(_shutil_packs.rmtree, _AIM_PACKS_EMPTY, True)
_os_packs.environ["AIM_PACKS_DIR"] = _AIM_PACKS_EMPTY
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_stub
from aim.deploy import mhc_items
from aim.deploy import multi_item_adaptive as mia
from aim.deploy import passive_runtime_bank as runtime
from aim.deploy.seat_data import load_seat_data
from aimui import runner, scoring, stages
from aimui.adapter import MockProvider
from aimui.panel import resolve_calibrated_panel
from aimui.server import App
from test_live_failover import Keys, PACK, SAMPLE, make_job
from test_se_floor_runner import Varied


def js_function(src, name):
    start = src.index("  function " + name + "(")
    end = src.index("\n  }\n", start)
    return src[start:end + 4]


class Simulated(object):
    def __init__(self, theta):
        self.theta = theta
        self.job = None
        self.calls = []
        self.data = load_seat_data(pack_id=PACK)

    def complete(self, **kw):
        self.calls.append(kw)
        job = self.job
        item = next(i for i in job.item_bank["items"] if i["item_id"] == job.pending_item_id)
        seat = runtime.nearest_seat(self.data, kw["judge"], int(job.scoring_level))
        probs = mia.pcm_category_probs(
            self.theta, mia.item_judge_thresholds(seat.steps, seat.severity, item["delta_i"])
        )
        u = (len(self.calls) * 0.61803398875) % 1.0
        acc = 0.0
        for category, probability in enumerate(probs):
            acc += probability
            if u <= acc:
                return str(category)
        return str(len(probs) - 1)


def simulated_run(level):
    cuts = stages._cuts()
    provider = Simulated((cuts.lower(level) + cuts.upper(level)) / 2.0)
    panel = resolve_calibrated_panel(level, PACK)
    judges = [row["identity"] for row in panel]
    manager = runner.JobManager(provider, Keys(), lambda value: value, call_timeout=5)
    job = runner.Job(
        "test-job", "L%d" % level, judges[0], len(SAMPLE), None, 418, False,
        judges=judges, live=True, certainty=runner.normalize_certainty("95"),
        panel=panel, auto_pool=True, pack_id=PACK, texts=[SAMPLE],
    )
    provider.job = job
    manager._run(job, SAMPLE)
    return provider, job


class TestPassiveV3Ui(unittest.TestCase):
    def setUp(self):
        self.js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")

    def app(self):
        app = App(provider=MockProvider(), environ={})
        lv = test_stub.Live(app)
        self.addCleanup(lv.close)
        st, _ = lv.j("POST", "/api/key", {"key": test_stub.SENTINEL})
        self.assertEqual(st, 200)
        return app, lv

    def node(self, script):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        result = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_api_pins_default_legacy_and_domain_banks(self):
        app, lv = self.app()
        cases = [
            ({}, runtime.V3_ID, 19),
            ({"item_bank_id": runtime.V1_ID}, runtime.V1_ID, 8),
            ({"domain": "clinical_protocols"}, runtime.V3_ID, 21),
        ]
        for extra, bank_id, count in cases:
            with self.subTest(extra=extra):
                st, run = lv.j("POST", "/api/run", test_stub.good_run(reads=2, **extra))
                self.assertEqual(st, 200, run)
                snap = lv.wait(run["job"])
                self.assertEqual(snap["status"], "done", snap)
                job = app.jobs.get(run["job"])
                self.assertEqual(job.item_bank["bank_id"], bank_id)
                self.assertEqual(job.item_bank["item_count"], count)
                self.assertEqual(job.reads_cap, count * 22)
        for extra in ({"item_bank_id": "unknown"}, {"domain": "unknown"}):
            st, _ = lv.j("POST", "/api/run", test_stub.good_run(reads=2, **extra))
            self.assertEqual(st, 400)
        st, cfg = lv.j("GET", "/api/config?domain=multi_agent_rfcs")
        self.assertEqual(st, 200)
        self.assertEqual(cfg["item_count"], 20)
        self.assertEqual(cfg["max_usable_reads"], 440)

    def test_live_runs_use_one_bank_and_its_prompts(self):
        for level in (10, 11, 12):
            with self.subTest(level=level):
                provider, job = simulated_run(level)
                self.assertEqual(job.status, "done", job.error)
                bank = job.item_bank
                self.assertEqual(bank["bank_id"], runtime.V3_ID)
                self.assertEqual(job.report["item_bank_id"], runtime.V3_ID)
                items = {i["item_id"]: i for i in bank["items"]}
                for index, read in enumerate(job.item_reads):
                    self.assertEqual(read["bank_id"], runtime.V3_ID)
                    self.assertIn(read["item_id"], items)
                    self.assertFalse(mia.dependent_pair_conflict(
                        bank, read["item_id"], read["judge"], job.item_reads[:index]
                    ))
                for call, read in zip(provider.calls, job.item_reads):
                    self.assertEqual(call["prompt"][0], items[read["item_id"]]["public_rubric_prompt"])
                doc = job.report["score"]["document"]
                if level == 12:
                    self.assertEqual(job.adaptive_stop["stop_reason"], runner.STAGE_ISOLATED)
                    self.assertTrue(stages.interval_within_single_stage(doc["location"], doc["se"], 1.96))
                else:
                    self.assertEqual(job.adaptive_stop["stop_reason"], runner.SINGLE_SAMPLE_FLOOR)
                    self.assertAlmostEqual(job.adaptive_stop["se_total"], doc["se"])

    def test_legacy_live_run_scores_with_legacy_bank(self):
        provider = Varied()
        manager, job = make_job(provider, reads=4, certainty=runner.normalize_certainty("95"))
        job.item_bank = runtime.select_runtime_bank(runtime.V1_ID)
        manager._run(job, SAMPLE)
        self.assertEqual(job.status, "done", job.error)
        legacy = {i["item_id"] for i in mhc_items.load_item_bank()["items"]}
        self.assertTrue(job.item_reads)
        self.assertTrue(all(r["item_id"] in legacy for r in job.item_reads))
        self.assertEqual(job.report["item_bank_id"], runtime.V1_ID)
        expected = scoring.multi_item_score(
            int(job.report["score"]["order"]["level"]), job.item_reads, job.pack_id, bank=job.item_bank
        )
        self.assertAlmostEqual(
            job.report["score"]["document"]["se"], expected["document"]["se"]
        )

    def test_pool_and_maximum_reads_follow_active_bank(self):
        app = App(provider=MockProvider(), environ={})
        cfg = app.config()
        legacy = app.config(item_bank_id=runtime.V1_ID)
        start = self.js.index("  function positiveCount(")
        end = self.js.index("  function fillText() {")
        script = r"""
const assert = require('assert');
const nodes = {};
function byId(id) {
 if (!nodes[id]) nodes[id] = {value:'', attrs:{}, textContent:'',
   setAttribute(k,v){this.attrs[k]=String(v);}, getAttribute(k){return this.attrs[k] || null;}};
 return nodes[id];
}
const S = {cfg: CFG, live:true, level:'L10', picked:[], panelSeats:[], packsApiAvailable:false};
function isPortfolioMode(){return false;}
function portfolioSampleCount(){return 1;}
function formatPackLabel(x){return x || 'Cal-2027.01 r5';}
""".replace("CFG", json.dumps(cfg))
        script += "\n".join(js_function(self.js, n) for n in (
            "packSummaryInfo", "poolItemSuffix", "judgeCountText", "packSummaryLine", "updatePackSummaryDisplays"
        ))
        script += self.js[start:end]
        script += "\nconst legacy = " + json.dumps(legacy) + ";\n"
        script += r"""
applyReadsCap(); updateReadsNote(); updatePackSummaryDisplays();
assert.strictEqual(byId('reads').value, '418');
assert.ok(packSummaryLine('L10').includes('19 items (Passive v3.0)'));
assert.ok(byId('readsNote').textContent.includes('19 items x 22 judges = 418'));
assert.ok(byId('passiveBankMeta').textContent.includes('19 of the 24 admitted items (L8 to L12), active by default.'));
S.cfg = legacy;
applyReadsCap(); updatePackSummaryDisplays();
assert.strictEqual(byId('reads').value, '176');
assert.ok(packSummaryLine('L10').includes('8 items (legacy v1)'));
S.cfg = JSON.parse(JSON.stringify(legacy));
S.cfg.item_bank = {present:true, item_count:5};
applyReadsCap();
assert.strictEqual(byId('reads').value, '110');
assert.ok(packSummaryLine('L10').includes('5 items'));
"""
        self.node(script)

    def test_single_sample_floor_message_is_honest(self):
        provider = Varied()
        manager, job = make_job(provider, reads=60, certainty=runner.normalize_certainty("95"))
        with mock.patch.object(manager, "_mode_a_isolated", return_value=False):
            manager._run(job, SAMPLE)
        self.assertEqual(job.status, "done", job.error)
        self.assertEqual(job.adaptive_stop["stop_reason"], runner.SINGLE_SAMPLE_FLOOR)
        self.assertEqual(job.adaptive_stop["decision_status"], "NOT_DECIDED_YET")
        note = job.adaptive_stop["note"]
        for phrase in ("single-sample floor", "2–4 samples", "Active MHC evaluation", "80% certainty"):
            self.assertIn(phrase, note)
        report = {
            "adaptive_stop": {
                "stop_reason": "SINGLE_SAMPLE_FLOOR",
                "decision_status": "NOT_DECIDED_YET",
                "note": "old note",
                "se_total": 0.3102,
            },
            "stopping_rules": {"certainty": "95"},
            "score": {"document": {"se": 0.3124}},
        }
        script = r"""
const assert = require('assert');
function fmtMoney(v){return '$' + Number(v).toFixed(2);}
function fmtSeconds(v){return String(v);}
function getScaleDisplay(){return {shortName:'MHC'};}
"""
        script += js_function(self.js, "ciSpec") + js_function(self.js, "stopOutcome")
        script += "\nconst report = " + json.dumps(report) + ";\n"
        script += r"""
const out = stopOutcome(report);
assert.strictEqual(out.tone, 'warn');
assert.ok(out.detail.includes('95% certainty'));
assert.ok(out.detail.includes('single-sample precision floor'));
assert.ok(out.detail.includes('Total standard error: 0.313 logits.'));
assert.ok(out.detail.includes('2–4 samples'));
assert.ok(out.detail.includes('Active MHC evaluation'));
assert.ok(out.detail.includes('80% certainty'));
assert.ok(!out.detail.includes('old note'));
"""
        self.node(script)


if __name__ == "__main__":
    unittest.main()
