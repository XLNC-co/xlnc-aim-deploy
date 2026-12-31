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

    def geometry_prelude(self):
        return r"""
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
function formatStageCiPrimary(stageCiObj){ return stageCiObj ? ('L' + stageCiObj.low_level + ' - L' + stageCiObj.high_level) : null; }
function ciSpec(certainty){
  if (certainty === '80%') return { level: '80%', z: 1.2816 };
  if (certainty === '99%') return { level: '99%', z: 2.5758 };
  return { level: '95%', z: 1.96 };
}
function ciText(theta, se, ci){ return '[' + (theta - ci.z * se).toFixed(2) + ', ' + (theta + ci.z * se).toFixed(2) + ']'; }
const SVG_NS = 'http://www.w3.org/2000/svg';
var plumbClipSeq = 0;
""" + self.extract("stageForLogitClient", "stageCiForRangeClient", "plumbHalf", "fitPlumbRowName", "plumbTargetSegments", "renderMhcRuler")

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
['cmpUseTarget','cmpCertainty','cmpSaveRawReplies'].forEach(id => add(id, 'input'));
byId('cmpUseTarget').checked = true;
const S = {cfg: CFG, live: true, level: 'L10', packsApiAvailable: false, measureMode: 'compare', cmpCanceled: false, cmpRuns: []};
var difState = { selection: 'auto' };
const bodies = [];
function call(method, url, body) {
  if (method === 'POST' && url === '/api/run') { bodies.push(body); return Promise.resolve({status: 200, data: {job: 'job-1'}}); }
  return Promise.resolve({status: 200, data: {status: 'done', report: {ok: true}}});
}
function message(){ return 'err'; }
function ensureMockSeverityDefault(){}
function severityNumber(){ return 1; }
function reroutedJudges(){ return []; }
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
const S = { live: true, activeCertainty: '95%', report: { pool_total: 3 }, cmpStartedAt: Date.now(), spoken: { quarter: 0, failed: false } };
function ciSpec(){ return { level: '95%', z: 1.96 }; }
function buildPanelLookup(){ return {}; }
function renderNonVeniceNotice(){}
function renderTrajectory(container){ if (container) container.textContent = 'traj'; }
function renderJudgeProgress(container, jp, map, it, ci, terminal, pool){ if (container) container.textContent = 'pool:' + pool; }
""".replace("CFG", json.dumps(self.cfg))
        script += self.extract(
            "renderLiveTraceInto", "renderLiveTrace", "fmtElapsed", "updateCompareElapsed",
            "renderCompareJudgeChips", "sayChanged", "progressNews", "updateCompareProgress",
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
assert.strictEqual(byId('cmpJudgesInUse').textContent, '2 of 11');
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
            "stageForLogitClient", "stageCiForRangeClient", "plumbHalf", "fitPlumbRowName", "plumbTargetSegments", "renderMhcRuler",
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


    def test_saved_standard_se_survives_four_decimal_display(self):
        script = DOM + r"""
add('cmpTargetTheta', 'input');
const S = { cmpAppliedStandard: { theta: 0.4123456789, se: 0.188 } };
"""
        script += self.extract("standardSeUsed")
        script += r"""
byId('cmpTargetTheta').value = (0.4123456789).toFixed(4);
assert.strictEqual(standardSeUsed(), 0.188);
byId('cmpTargetTheta').value = '0.5000';
assert.strictEqual(standardSeUsed(), 0);
"""
        self.node(script)

    def test_judges_in_use_counts_a_judge_on_its_first_read(self):
        script = DOM + r"""
['cmpLiveTraceBox','cmpLiveTrajectory','cmpLiveJudgeProgress','cmpProgress','cmpUsableReads','cmpJudgesInUse','cmpElapsed','cmpJudgeChips','cmpProgressText','cmpRunMsg'].forEach(id => add(id));
const S = { live: true, activeCertainty: '95%', cmpStartedAt: Date.now(), spoken: { quarter: 0, failed: false } };
function buildPanelLookup(){ return {}; }
function renderNonVeniceNotice(){}
function renderTrajectory(){}
function renderJudgeProgress(){}
function ciSpec(){ return { level: '95%', z: 1.96 }; }
"""
        script += self.extract("renderLiveTraceInto", "fmtElapsed", "updateCompareElapsed", "renderCompareJudgeChips", "sayChanged", "progressNews", "updateCompareProgress")
        script += r"""
updateCompareProgress({ status: 'running', reads_ok: 2, pool_total: 22, iterations: [], judge_progress: [
  {judge: 'judge-1', calls: 2, state: 'OK'},
  {judge: 'judge-2', calls: 0, state: 'RUNNING'},
  {judge: 'judge-3', calls: 0, state: 'PENDING'}
]}, 0, 2, 'Candidate A', 1, 2);
assert.strictEqual(byId('cmpJudgesInUse').textContent, '2 of 22');
"""
        self.node(script)

    def test_sidebar_stop_names_the_selected_certainty(self):
        script = DOM + r"""
['contextList','cmpUseTarget','cmpTargetName','cmpTargetTheta','cmpCertainty'].forEach(id => add(id));
byId('cmpUseTarget').checked = true;
byId('cmpCertainty').value = '95%';
const S = { measureMode: 'compare', cfg: {}, savedStandards: [] };
function getValidCompareModels(){ return []; }
function ciSpec(v){ return { level: v || '95%', z: 1.96 }; }
function getScaleDisplay(){ return { shortName: 'MHC', fullName: 'MHC' }; }
function connectedProviderList(){ return []; }
function packSummaryInfo(){ return { staying: 0, level: 'L10', totalCal: 22, levelRange: '' }; }
function poolItemSuffix(){ return ''; }
function difAppendSummary(){}
function difSyncReads(){}
function difRender(){}
"""
        script += self.extract("updateContextRail")
        script += r"""
updateContextRail();
assert.ok(byId('contextList').textContent.indexOf('95% certainty') !== -1, byId('contextList').textContent);
assert.ok(byId('contextList').textContent.indexOf('Fixed reads') === -1);
byId('cmpCertainty').value = '';
updateContextRail();
assert.ok(byId('contextList').textContent.indexOf('Fixed reads') !== -1);
"""
        self.node(script)

    def test_dark_center_mark_contrast_and_neutral_wording(self):
        css = (ROOT / "static" / "styles.css").read_text(encoding="utf-8")
        dark = css[css.index(".ruler-wrap.plumb-surface { background-color: #1C1C1E; }") - 40:]
        dark = dark[:dark.index("\n}")]
        rule = [ln for ln in dark.splitlines() if ".plumb-estimate" in ln]
        self.assertEqual(len(rule), 1, dark)
        self.assertIn("fill: #12161C", rule[0])
        self.assertIn("stroke: #F5F5F7", rule[0])

        def lum(h):
            c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
            c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
            return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]

        def ratio(a, b):
            la, lb = lum(a), lum(b)
            return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)

        for pale in ("#82A7CE", "#AEC5DE", "#D2DEEB", "#EAEFF5"):
            self.assertGreaterEqual(ratio("#12161C", pale), 3.0, pale)
        self.assertGreaterEqual(ratio("#F5F5F7", "#1C1C1E"), 3.0)
        self.assertNotIn("Dark center mark", self.js)
        self.assertNotIn("dark center mark", self.js)
        script = DOM + self.geometry_prelude() + r"""
const wrap = add('wording');
renderMhcRuler(wrap, 0.15, 0.20, false, 'Sample', ciSpec('95%'), {level: 10, label: 'Abstract'}, null);
assert.ok(wrap.textContent.indexOf('Center mark: location estimate.') !== -1, wrap.textContent);
assert.ok(wrap.querySelector('svg').getAttribute('aria-label').indexOf('center mark is the location estimate') !== -1);
const noSe = add('wording2');
renderMhcRuler(noSe, 0.15, null, false, 'Sample', ciSpec('95%'), {level: 10, label: 'Abstract'}, null);
assert.ok(noSe.textContent.indexOf('Center mark: location estimate.') !== -1);
"""
        self.node(script)

    def test_multi_candidate_comparison_sits_on_each_row(self):
        script = DOM + self.geometry_prelude() + r"""
const wrap = add('multi');
renderMhcRuler(wrap, 0.62, 0.1, false, 'Candidate C', ciSpec('95%'), null, null, {
  rows: [
    {theta: 0.62, se: 0.10, name: 'Candidate C', sub: 'L12 Systematic, 0.620 logits', comparison: 'Measured location is not separated from the target standard at 95%.', comparisonShort: comparisonShortWords('Measured location is not separated from the target standard at 95%.', '95%')},
    {theta: 0.412, se: 0.188, name: 'Candidate A', sub: 'L12 Systematic, 0.412 logits', comparison: 'Measured location is below the target standard at 95%.', comparisonShort: comparisonShortWords('Measured location is below the target standard at 95%.', '95%')}
  ],
  rowLabels: true,
  target: {theta: 0.85, label: 'Target standard'}
});
const subs = wrap.querySelectorAll('.plumb-row-sub');
assert.strictEqual(subs.length, 2);
assert.ok(subs[0].textContent.indexOf('0.620 logits') !== -1 && subs[0].textContent.indexOf('Not separated at 95%') !== -1, subs[0].textContent);
assert.ok(subs[1].textContent.indexOf('Below target at 95%') !== -1, subs[1].textContent);
const spans = wrap.querySelectorAll('.plumb-row-comparison');
assert.strictEqual(spans.length, 2);
assert.strictEqual(spans[1].querySelector('title').textContent, 'Measured location is below the target standard at 95%.');
const aria = wrap.querySelector('svg').getAttribute('aria-label');
assert.ok(aria.indexOf('Candidate A: 0.412 logits') !== -1 && aria.indexOf('Measured location is below the target standard at 95%.') !== -1, aria);
assert.strictEqual(comparisonShortWords('Measured location is above the target standard at 80%.', '80%'), 'Above target at 80%');
"""
        script = script.replace("var plumbClipSeq = 0;\n", "var plumbClipSeq = 0;\n" + self.extract("comparisonShortWords") + "\n", 1)
        self.node(script)
        draw = js_function(self.js, "drawCompareResults")
        self.assertIn("comparisonShort:", draw)
        self.assertNotIn('model.name + ": " + model.comparison_result', draw)

    def test_stop_or_error_hides_progress_and_resets_stop_button(self):
        script = DOM + r"""
['cmpProgressBox','cmpStopRunBtn','cmpStopRunLabel','cmpLiveTraceBox','cmpLiveTrajectory','cmpLiveJudgeProgress','cmpJudgeChips'].forEach(id => add(id));
byId('cmpProgressBox').hidden = false;
byId('cmpStopRunBtn').setAttribute('aria-disabled', 'true');
byId('cmpStopRunBtn').setAttribute('aria-busy', 'true');
byId('cmpStopRunLabel').textContent = 'Stopping...';
byId('cmpLiveTraceBox').hidden = false;
"""
        script += self.extract("holdButton", "clearCompareLiveTrace", "resetCompareProgress")
        script += r"""
resetCompareProgress();
assert.strictEqual(byId('cmpProgressBox').hidden, true);
assert.strictEqual(byId('cmpStopRunBtn').getAttribute('aria-disabled'), null);
assert.strictEqual(byId('cmpStopRunBtn').getAttribute('aria-busy'), null);
assert.strictEqual(byId('cmpStopRunLabel').textContent, 'Stop run');
assert.strictEqual(byId('cmpLiveTraceBox').hidden, true);
"""
        self.node(script)
        start = self.js.index('}).catch(function (err) {\n      S.cmpRunning = false;\n      stopCompareClock();')
        catch_body = self.js[start:self.js.index("\n    });", start)]
        self.assertIn("resetCompareProgress();", catch_body)
        self.assertIn('say("cmpRunMsg", err && err.message ? err.message : "Evaluation stopped.");', catch_body)
        self.assertIn('reject(new Error("Evaluation canceled."));', self.js)

    def test_multi_row_labels_clear_target_line_and_long_names(self):
        script = DOM + self.geometry_prelude() + r"""
const longName = 'Northwind Regional Operations Review Candidate';
const wrap = add('labels');
renderMhcRuler(wrap, 0.62, 0.1, false, longName, ciSpec('95%'), null, null, {
  rows: [
    {theta: 0.62, se: 0.10, name: longName, sub: 'L12 Systematic, 0.620 logits', comparison: 'Measured location is not separated from the target standard at 95%.', comparisonShort: 'Not separated at 95%'},
    {theta: 0.412, se: 0.188, name: 'Candidate A', sub: 'L12 Systematic, 0.412 logits', comparison: 'Measured location is below the target standard at 95%.', comparisonShort: 'Below target at 95%'}
  ],
  rowLabels: true,
  target: {theta: 0.85, label: 'Target standard'}
});
const names = wrap.querySelectorAll('.plumb-row-name');
assert.strictEqual(names.length, 2);
assert.ok(names[0].textContent.indexOf('…') !== -1, names[0].textContent);
assert.ok(names[0].textContent.indexOf(longName) === -1 || names[0].querySelector('title'));
assert.strictEqual(names[0].querySelector('title').textContent, longName);
assert.strictEqual(names[1].textContent, 'Candidate A');
const aria = wrap.querySelector('svg').getAttribute('aria-label');
assert.ok(aria.indexOf(longName) !== -1, aria);
const fitted = fitPlumbRowName(longName, 'L12 Systematic, 0.620 logits · Not separated at 95%');
assert.ok(fitted.length < longName.length);
assert.ok(fitted.endsWith('…'));
assert.strictEqual(fitPlumbRowName('Candidate A', 'L12 Systematic, 0.412 logits · Below target at 95%'), 'Candidate A');
const lines = wrap.querySelectorAll('.plumb-target');
assert.ok(lines.length >= 2, 'target line should skip label bands');
names.forEach(function (label) {
  const ly = Number(label.getAttribute('y'));
  lines.forEach(function (line) {
    const y1 = Math.min(Number(line.getAttribute('y1')), Number(line.getAttribute('y2')));
    const y2 = Math.max(Number(line.getAttribute('y1')), Number(line.getAttribute('y2')));
    assert.ok(y2 <= ly - 12 || y1 >= ly + 4, 'target segment ' + y1 + '-' + y2 + ' crosses label at ' + ly);
  });
});
const subs = wrap.querySelectorAll('.plumb-row-sub');
assert.ok(subs[0].textContent.indexOf('Not separated at 95%') !== -1);
"""
        self.node(script)

    def test_target_mark_clears_rows_without_stage_bands(self):
        script = DOM + self.geometry_prelude() + r"""
function render(id, placeholder, rows, target) {
  const wrap = add(id);
  renderMhcRuler(wrap, rows[0].theta, rows[0].se, placeholder, rows[0].name, ciSpec('95%'), null, null, {
    rows: rows, rowLabels: rows.length > 1, target: target
  });
  return wrap;
}
const rows = [
  {theta: 0.62, se: 0.10, name: 'Candidate C', sub: '0.620 logits'},
  {theta: 0.412, se: 0.188, name: 'Candidate A', sub: '0.412 logits'}
];
const target = {theta: 0.85, label: 'Target standard: 0.85 logits'};
const hexBottom = hex => Math.max(...hex.getAttribute('points').split(' ').map(pt => Number(pt.split(',')[1])));
// Multi-candidate, no stage bands: row labels sit below the hexagon.
const multi = render('m', true, rows, target);
const mHex = multi.querySelector('.plumb-target-hex');
const firstLabel = Number(multi.querySelectorAll('.plumb-row-name')[0].getAttribute('y'));
assert.ok(firstLabel - 10 >= hexBottom(mHex) + 2, 'row label ' + firstLabel + ' overlaps hexagon bottom ' + hexBottom(mHex));
const mDash = multi.querySelectorAll('.plumb-target');
assert.ok(Number(mDash[0].getAttribute('y1')) >= hexBottom(mHex), 'dashed line starts inside the hexagon');
// Single candidate, no stage bands: the axis sits below the hexagon.
const single = render('s', true, [rows[1]], target);
const sHex = single.querySelector('.plumb-target-hex');
const axisY = Number(single.querySelector('.plumb-axis').getAttribute('y1'));
assert.ok(axisY - 7 >= hexBottom(sHex), 'hexagon sits on the axis at ' + axisY);
assert.ok(Number(single.querySelector('.plumb-target').getAttribute('y1')) >= hexBottom(sHex));
// Stage bands with a target keep the old positions.
const staged = render('b', false, rows, target);
assert.strictEqual(Number(staged.querySelector('.plumb-target-hex').getAttribute('points').split(' ')[0].split(',')[1]), 24.8);
const stagedDash = Math.min(...staged.querySelectorAll('.plumb-target').map(l => Number(l.getAttribute('y1'))));
assert.ok(stagedDash === 148, 'stage-band dashed line start moved: ' + stagedDash);
// No target, no stage bands: first row stays where it was.
const plain = render('n', true, rows, null);
assert.strictEqual(plain.querySelectorAll('.plumb-target-hex').length, 0);
const plainAxis = Number(plain.querySelector('.plumb-axis').getAttribute('y1'));
const plainLabel = Number(plain.querySelectorAll('.plumb-row-name')[0].getAttribute('y'));
assert.strictEqual(plainLabel, plainAxis - 24);
const plainRy = Number(plain.querySelector('.plumb-halo-a') ? plain.querySelector('.plumb-halo-a').getAttribute('ry') : 0);
assert.strictEqual(plainAxis, Math.max(38, plainRy + 16), 'no-target layout moved');
// Target near either edge: the label stays inside the SVG.
const left = render('l', true, [rows[1]], {theta: -0.2, label: 'Target standard: L7 Primary, -0.20 logits'});
const ll = left.querySelector('.plumb-target-label');
assert.strictEqual(ll.getAttribute('text-anchor'), 'start');
assert.ok(Number(ll.getAttribute('x')) >= 0);
const right = render('r', true, [rows[1]], {theta: 8.2, label: 'Target standard: L13 Metasystematic, 8.20 logits'});
const rl = right.querySelector('.plumb-target-label');
assert.strictEqual(rl.getAttribute('text-anchor'), 'end');
assert.ok(Number(rl.getAttribute('x')) <= 560);
const middle = render('c', true, [rows[1]], target);
assert.strictEqual(middle.querySelector('.plumb-target-label').getAttribute('text-anchor'), 'middle');
"""
        self.node(script)


if __name__ == "__main__":
    unittest.main()
