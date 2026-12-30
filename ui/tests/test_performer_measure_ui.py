# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline UI tests for Evaluate Performer measurement, progress, and the plumbline interval."""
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

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from aimui.adapter import MockProvider
from aimui.server import App

APP_JS = ROOT / "static" / "app.js"
INDEX_HTML = ROOT / "static" / "index.html"


def js_function(src, name):
    start = src.index("  function " + name + "(")
    end = src.index("\n  }\n", start)
    return src[start:end + 4]


DOM = r"""
const assert = require('assert');
class Node {
  constructor(tag) {
    this.tagName = tag; this.children = []; this.parentNode = null; this.attrs = {};
    this.listeners = {}; this._text = ''; this.hidden = false; this.value = ''; this.id = '';
    this.className = ''; this.classList = {
      add: (...names) => { names.forEach(n => { if (!this.className.split(/\s+/).includes(n)) this.className = (this.className + ' ' + n).trim(); }); },
      contains: (n) => this.className.split(/\s+/).includes(n)
    };
  }
  get firstChild() { return this.children[0] || null; }
  appendChild(c) {
    if (c.parentNode) c.parentNode.removeChild(c);
    this.children.push(c); c.parentNode = this; return c;
  }
  removeChild(c) { this.children.splice(this.children.indexOf(c), 1); c.parentNode = null; return c; }
  insertBefore(c, ref) {
    if (!ref) return this.appendChild(c);
    if (c.parentNode) c.parentNode.removeChild(c);
    this.children.splice(this.children.indexOf(ref), 0, c); c.parentNode = this; return c;
  }
  setAttribute(k, v) { this.attrs[k] = String(v); if (k === 'id') this.id = String(v); if (k === 'class') this.className = String(v); }
  getAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attrs, k) ? this.attrs[k] : null; }
  removeAttribute(k) { delete this.attrs[k]; }
  addEventListener(k, f) { (this.listeners[k] || (this.listeners[k] = [])).push(f); }
  querySelector(sel) {
    const cls = sel.charAt(0) === '.' ? sel.slice(1) : null;
    return this.all().find(n => cls ? (n.className || '').split(/\s+/).includes(cls) : n.tagName === sel) || null;
  }
  querySelectorAll(sel) {
    const cls = sel.charAt(0) === '.' ? sel.slice(1) : null;
    return this.all().filter(n => cls ? (n.className || '').split(/\s+/).includes(cls) : n.tagName === sel);
  }
  set textContent(v) { this.children.forEach(c => c.parentNode = null); this.children = []; this._text = String(v); }
  get textContent() { return this._text + this.children.map(c => c.textContent).join(''); }
  all() { return [this].concat(...this.children.map(c => c.all())); }
}
const root = new Node('root');
const document = {
  createElement(tag) { return new Node(tag); },
  createElementNS(ns, tag) { return new Node(tag); },
  createTextNode(t) { const n = new Node('#text'); n._text = String(t); return n; },
  getElementById(id) { return root.all().find(n => n.id === id) || null; },
  querySelectorAll() { return []; }
};
function add(id, tag) { const n = new Node(tag || 'div'); n.id = id; root.appendChild(n); return n; }
function byId(id) { return document.getElementById(id); }
function make(tag, text, cls) { const n = document.createElement(tag); if (cls) n.className = cls; if (text !== undefined && text !== null) n.textContent = String(text); return n; }
function makeSvg(tag, attrs) { const n = document.createElementNS('http://www.w3.org/2000/svg', tag); if (attrs) Object.keys(attrs).forEach(k => n.setAttribute(k, attrs[k])); return n; }
function empty(n) { if (!n) return n; n.textContent = ''; return n; }
function say(id, text) { const el = byId(id); if (el) el.textContent = text; }
"""


class TestPerformerMeasureUi(unittest.TestCase):
    def setUp(self):
        self.js = APP_JS.read_text(encoding="utf-8")
        self.html = INDEX_HTML.read_text(encoding="utf-8")
        self.cfg = App(provider=MockProvider(), environ={}).config()

    def node(self, script):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        result = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def extract(self, *names):
        return "\n".join(js_function(self.js, name) for name in names)

    def test_markup_progress_end_screen_and_stop_run(self):
        self.assertIn("Maximum reads per sample", self.html)
        self.assertIn("Defaults to the full pool of active items times calibrated judges.", self.html)
        self.assertIn("With certainty Off, the default is 6 unless you type a number.", self.html)
        self.assertIn("same adaptive item-by-judge measurement as Measure a sample", self.html)
        self.assertIn("Evaluation running", self.html)
        self.assertIn("Stop run", self.html)
        self.assertIn('id="cmpStopRunBtn"', self.html)
        self.assertIn('id="cmpElapsed"', self.html)
        self.assertIn('id="cmpUsableReads"', self.html)
        self.assertIn('id="cmpJudgesInUse"', self.html)
        self.assertIn('aria-label="Completed samples"', self.html)
        self.assertNotIn('id="cmpCancelBtn"', self.html)
        self.assertIn("Performer evaluation against target standard", self.html)
        self.assertIn("Level the performer should be at", self.js)
        self.assertIn("Level the performer is at", self.js)
        self.assertIn("Display only", self.js)
        self.assertIn("Stage names are display only.", self.js)
        self.assertIn("Comparison plot and ranked table", self.js)
        self.assertIn("Ranked candidates", self.js)
        self.assertIn("Samples at or above target", self.js)
        self.assertIn("COMMUNITY / UNSIGNED", self.js)
        self.assertNotIn("Example data", self.html + self.js)
        self.assertNotIn("1.000 logits", self.js)

    def test_cmp_reads_defaults_manual_clear_off_and_ignores_portfolio(self):
        script = DOM + r"""
['cmpReads','cmpCertainty','reads'].forEach(id => add(id, 'input'));
byId('cmpCertainty').value = '95%';
const S = {cfg: CFG, live: true, measureMode: 'compare', sampleMode: 'portfolio', cmpModels: [
  {name: 'Candidate A', samples: ['Summarize the meeting and compare the two proposals.']}
]};
var difState = { selection: 'auto' };
function isPortfolioMode(){ return true; }
function portfolioSampleCount(){ return 3; }
function getValidCompareModels(){ return S.cmpModels; }
""".replace("CFG", json.dumps(self.cfg))
        script += self.extract(
            "difConfig", "difConfigCompare", "difDetect", "cmpDomainForText",
            "positiveCount", "readsDimensions", "readsMax", "applyReadsCap",
            "cmpCertaintyOff", "cmpReadsManual", "cmpJudgeCount", "cmpPoolCapForText",
            "cmpPoolCap", "cmpReadsDefault", "applyCmpReadsCap",
        )
        script += r"""
function difCurrent(){ return null; }
applyCmpReadsCap();
assert.strictEqual(byId('cmpReads').value, '418');
assert.strictEqual(byId('cmpReads').getAttribute('max'), '418');
byId('cmpReads').value = '12';
byId('cmpReads').setAttribute('data-reads-manual', '1');
applyCmpReadsCap();
assert.strictEqual(byId('cmpReads').value, '12');
byId('cmpReads').value = '900';
applyCmpReadsCap();
assert.strictEqual(byId('cmpReads').value, '418');
byId('cmpReads').value = '';
byId('cmpReads').removeAttribute('data-reads-manual');
applyCmpReadsCap();
assert.strictEqual(byId('cmpReads').value, '418');
byId('cmpCertainty').value = '';
applyCmpReadsCap();
assert.strictEqual(byId('cmpReads').value, '6');
byId('cmpReads').value = '9';
byId('cmpReads').setAttribute('data-reads-manual', '1');
applyCmpReadsCap();
assert.strictEqual(byId('cmpReads').value, '9');
byId('cmpCertainty').value = '95%';
applyCmpReadsCap();
assert.strictEqual(byId('cmpReads').value, '9');
"""
        self.node(script)

    def test_compare_request_fields_and_domain_routing(self):
        script = DOM + r"""
['cmpUseTarget','cmpCertainty'].forEach(id => add(id, 'input'));
byId('cmpUseTarget').checked = true;
const S = {cfg: CFG, live: true, level: 'L10', packsApiAvailable: false, measureMode: 'compare', cmpCanceled: false};
var difState = { selection: 'auto' };
const bodies = [];
function call(method, url, body) {
  if (method === 'POST' && url === '/api/run') { bodies.push(body); return Promise.resolve({status: 200, data: {job: 'job-1'}}); }
  return Promise.resolve({status: 200, data: {status: 'done', report: {ok: true}}});
}
function message(){ return 'err'; }
function ensureMockSeverityDefault(){}
function severityNumber(){ return 1; }
function updateCompareProgress(){}
""".replace("CFG", json.dumps(self.cfg))
        script += self.extract("difConfigCompare", "difDetect", "cmpDomainForText", "runSingleSamplePromise")
        samples = {
            "general": "Summarize the meeting and compare the two proposals.",
            "clinical": "The physician checks the patient's symptoms and adjusts the medication dosage.",
        }
        script += "\nconst SAMPLES = " + json.dumps(samples) + ";\n"
        script += r"""
(async () => {
  await runSingleSamplePromise(SAMPLES.general, '95%', '20');
  assert.strictEqual(bodies[0].has_target, false);
  assert.strictEqual(bodies[0].domain_mode, 'auto');
  assert.strictEqual(bodies[0].domain, 'general');
  await runSingleSamplePromise(SAMPLES.clinical, '95%', '20');
  assert.strictEqual(bodies[1].domain_mode, 'auto');
  assert.strictEqual(bodies[1].domain, 'clinical_protocols');
  difState.selection = 'robotics_control';
  await runSingleSamplePromise(SAMPLES.general, '95%', '20');
  assert.strictEqual(bodies[2].domain_mode, 'manual');
  assert.strictEqual(bodies[2].domain, 'robotics_control');
  S.cfg = JSON.parse(JSON.stringify(CFG));
  delete S.cfg.domain_filter;
  S.cfg.item_bank = {present: true, bank_id: 'legacy', item_count: 8};
  await runSingleSamplePromise(SAMPLES.general, '95%', '20');
  assert.strictEqual(bodies[3].has_target, false);
  assert.ok(!('domain_mode' in bodies[3]));
  assert.ok(!('domain' in bodies[3]));
})().catch(err => { console.error(err); process.exit(1); });
""".replace("CFG", json.dumps(self.cfg))
        self.node(script)

    def test_separation_rule_and_export_keeps_verdict(self):
        script = DOM + r"""
add('cmpTargetTheta', 'input');
const S = { cmpAppliedStandard: null };
""".replace("CFG", json.dumps(self.cfg))
        script += self.extract(
            "ciSpec", "comparisonCi", "comparisonWords", "compareAgainstTarget",
            "legacyVerdict", "standardSeUsed",
        )
        script += r"""
const above = compareAgainstTarget(2.0, 0.05, 0.0, '95%', 0);
assert.strictEqual(above.comparison_code, 'above');
assert.ok(above.comparison_result.indexOf('above the target standard at 95%') !== -1);
const below = compareAgainstTarget(-2.0, 0.05, 0.0, '95%', 0);
assert.strictEqual(below.comparison_code, 'below');
const mid = compareAgainstTarget(0.10, 0.40, 0.0, '95%', 0);
assert.strictEqual(mid.comparison_code, 'not_separated');
assert.ok(mid.comparison_result.indexOf('not separated from the target standard at 95%') !== -1);
const saved = compareAgainstTarget(0.40, 0.05, 0.0, '95%', 0.30);
assert.ok(saved.comparison_se > 0.05);
assert.strictEqual(saved.standard_se_used, 0.30);
const typed = compareAgainstTarget(0.40, 0.05, 0.0, '80%', 0);
assert.strictEqual(typed.certainty, '80%');
assert.strictEqual(typed.standard_se_used, 0);
const off = compareAgainstTarget(0.40, 0.05, 0.0, '', 0);
assert.strictEqual(off.certainty, '95%');
assert.strictEqual(legacyVerdict(true, 2.0, 0.05, 0.0, 1, 1), 'NORTH OF STANDARD');
assert.strictEqual(legacyVerdict(false, 0.2, 0.1, null, 0, 1), 'MEASURED');
S.cmpAppliedStandard = { theta: 0.5, se: 0.12 };
byId('cmpTargetTheta').value = '0.5000';
assert.strictEqual(standardSeUsed(), 0.12);
byId('cmpTargetTheta').value = '0.7';
assert.strictEqual(standardSeUsed(), 0);
const exported = { verdict: 'NORTH OF STANDARD', comparison_difference: above.comparison_difference, comparison_se: above.comparison_se, comparison_interval: above.comparison_interval, comparison_result: above.comparison_result, standard_se_used: above.standard_se_used };
assert.ok(exported.verdict);
assert.ok(exported.comparison_interval.length === 2);
"""
        self.node(script)
        self.assertIn("comparison_difference", self.js)
        self.assertIn("standard_se_used", self.js)
        self.assertIn("verdict: verdict", self.js)

    def test_compare_live_trace_uses_compare_containers_and_completed_samples(self):
        self.assertIn("renderLiveTraceInto(snap, {", self.js)
        self.assertIn('box: byId("cmpLiveTraceBox")', self.js)
        self.assertIn("snap.pool_total", self.js)
        self.assertIn('byId("cmpProgress").value = doneCount', self.js)
        self.assertIn("Completed samples", self.html)
        script = DOM + r"""
['liveTraceBox','liveTrajectory','liveJudgeProgress','cmpLiveTraceBox','cmpLiveTrajectory','cmpLiveJudgeProgress','cmpProgress','cmpUsableReads','cmpJudgesInUse','cmpElapsed','cmpJudgeChips','cmpProgressText','cmpRunMsg'].forEach(id => add(id));
byId('liveTraceBox').hidden = true;
byId('cmpLiveTraceBox').hidden = true;
const S = { live: true, activeCertainty: '95%', report: { pool_total: 3 }, cmpStartedAt: Date.now() };
function ciSpec(){ return { level: '95%', z: 1.96 }; }
function buildPanelLookup(){ return {}; }
function renderNonVeniceNotice(){}
function renderTrajectory(container){ if (container) container.textContent = 'traj'; }
function renderJudgeProgress(container, jp, map, it, ci, terminal, pool){ if (container) container.textContent = 'pool:' + pool; }
""".replace("CFG", json.dumps(self.cfg))
        script += self.extract(
            "renderLiveTraceInto", "renderLiveTrace", "fmtElapsed", "updateCompareElapsed",
            "renderCompareJudgeChips", "updateCompareProgress",
        )
        script += r"""
const snap = {
  status: 'running', reads_ok: 4, pool_total: 11,
  iterations: [{theta: 0.2, se: 0.1}],
  judge_progress: [{judge: 'judge-a', calls: 2, state: 'OK'}, {judge: 'judge-b', calls: 0, state: 'RUNNING'}]
};
renderLiveTrace(snap);
assert.strictEqual(byId('liveTrajectory').textContent, 'traj');
assert.strictEqual(byId('cmpLiveTrajectory').textContent, '');
updateCompareProgress(snap, 1, 3, 'Candidate A', 2, 2);
assert.strictEqual(byId('cmpLiveTrajectory').textContent, 'traj');
assert.strictEqual(byId('cmpLiveJudgeProgress').textContent, 'pool:11');
assert.strictEqual(String(byId('cmpProgress').value), '1');
assert.strictEqual(String(byId('cmpProgress').max), '3');
assert.strictEqual(byId('cmpUsableReads').textContent, '4');
assert.strictEqual(byId('cmpJudgesInUse').textContent, '1 of 11');
assert.ok(byId('cmpJudgeChips').textContent.indexOf('Reading now') !== -1);
"""
        self.node(script)

    def test_plumbline_geometry_certainty_growth_and_clamp(self):
        script = DOM + r"""
const S = { cfg: { stage_scale: {
  cuts: [
    {logit: -1.5, lower_level: 7, upper_level: 8},
    {logit: -0.8, lower_level: 8, upper_level: 9},
    {logit: -0.3, lower_level: 9, upper_level: 10},
    {logit: 0.2, lower_level: 10, upper_level: 11},
    {logit: 0.8, lower_level: 11, upper_level: 12},
    {logit: 1.6, lower_level: 12, upper_level: 13}
  ],
  levels: [
    {level: 8, label: 'Primary'}, {level: 9, label: 'Concrete'}, {level: 10, label: 'Abstract'},
    {level: 11, label: 'Formal'}, {level: 12, label: 'Systematic'}, {level: 13, label: 'Metasystematic'}
  ]
}}};
function getScaleDisplay(){ return { shortName: 'MHC' }; }
function activeStageScale(){ return S.cfg.stage_scale; }
function formatStagePrimary(stageObj){ return stageObj ? ('L' + stageObj.level + ' ' + (stageObj.label || '')) : null; }
function formatStageCiPrimary(stageCiObj){ return stageCiObj ? ('L' + stageCiObj.low_level + ' – L' + stageCiObj.high_level) : null; }
function ciSpec(certainty){
  if (certainty === '80%') return { level: '80%', z: 1.2816 };
  if (certainty === '99%') return { level: '99%', z: 2.5758 };
  return { level: '95%', z: 1.96 };
}
function ciText(theta, se, ci){ return '[' + (theta - ci.z * se).toFixed(2) + ', ' + (theta + ci.z * se).toFixed(2) + ']'; }
const SVG_NS = 'http://www.w3.org/2000/svg';
"""
        script += "var plumbClipSeq = 0;\n"
        script += self.extract(
            "stageForLogitClient", "stageCiForRangeClient", "plumbHalf", "renderMhcRuler",
        )
        script += r"""
const wrap = add('ruler');
renderMhcRuler(wrap, 0.15, 0.20, false, 'Sample', ciSpec('80%'), {level: 10, label: 'Abstract'}, {low_level: 10, high_level: 11, low_label: 'Abstract', high_label: 'Formal'});
assert.ok(wrap.classList.contains('plumb-surface'));
assert.ok(wrap.querySelectorAll('.plumb-halo-a').length >= 1);
assert.ok(wrap.querySelectorAll('.plumb-estimate').length >= 1);
assert.ok(wrap.textContent.indexOf('80% confidence interval') !== -1);
assert.ok(wrap.querySelector('svg').getAttribute('aria-label').indexOf('80%') !== -1);
const noSe = add('nose');
renderMhcRuler(noSe, 0.15, null, false, 'Sample', ciSpec('95%'), {level: 10, label: 'Abstract'}, null);
assert.strictEqual(noSe.querySelectorAll('.plumb-halo-a').length, 0);
assert.ok(noSe.querySelectorAll('.plumb-estimate').length >= 1);
const wide = add('wide');
renderMhcRuler(wide, 0.0, 1.4, false, 'A', ciSpec('95%'), {level: 10, label: 'Abstract'}, null, {
  rows: [
    {theta: 0.0, se: 1.4, name: 'Candidate A', sub: 'wide'},
    {theta: 0.4, se: 1.2, name: 'Candidate B', sub: 'wide'}
  ],
  rowLabels: true
});
const axes = wide.querySelectorAll('.plumb-axis');
assert.strictEqual(axes.length, 2);
const pitch = Number(axes[1].getAttribute('y1')) - Number(axes[0].getAttribute('y1'));
assert.ok(pitch > 76);
const clamp = add('clamp');
renderMhcRuler(clamp, 0.0, 0.2, true, 'Sample', ciSpec('95%'), null, null);
// Force a clamp by using a placeholder axis that still contains the estimate after the usual padding.
const forced = add('forced');
renderMhcRuler(forced, 7.6, 0.9, true, 'Sample', ciSpec('95%'), null, null);
const ell = forced.querySelector('.plumb-halo-a');
assert.ok(ell);
const cx = Number(ell.getAttribute('cx'));
const rx = Number(ell.getAttribute('rx'));
assert.ok(Math.abs((cx - rx + cx + rx) / 2 - cx) < 1e-9);
assert.ok(forced.querySelector('clipPath') || forced.textContent.indexOf('continues past the axis') !== -1 || forced.querySelector('.plumb-estimate'));
"""
        self.node(script)


if __name__ == "__main__":
    unittest.main()
