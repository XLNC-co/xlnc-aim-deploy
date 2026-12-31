# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""A comparison keeps its finished samples when one fails or the user stops (RT-G-10).

No browser and no server: the page source is read, and the comparison code runs in node against a stand-in for the app
that answers from a table. Every location here is made up.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_keyboard_dialogs as KD  # noqa: E402
import test_performer_measure_ui as PM  # noqa: E402

# app: what the stand-in answers for each text. A number is a finished run with that location.
APP = PM.DOM + r"""
const sessionToken = null, SESSION_HEADER = 'X-AIM-Session';
const BANNER = 'MADE-UP RATINGS. Demo only. Not a measurement.';
const S = { live: true, keyOk: true, picked: ['a'], level: 'L10', cmpStep: 1, measureMode: 'compare', activePackId: 'p1',
            packsApiAvailable: true, disabledJudges: {}, cfg: { labels: { mock_banner: BANNER } } };
['cmpRunBtn','cmpUseTarget','cmpTargetTheta','cmpTargetName','cmpCertainty','cmpReads','cmpProgressBox','cmpProgress','cmpStopRunBtn',
 'cmpStopRunLabel','cmpRunMsg','cmpProgressText','runStatus','pageMsg','cmpEndedRunRecords','cmpSaveRawReplies'].forEach(id => add(id, 'input'));
byId('cmpUseTarget').checked = false;
let press = null, stopPress = null, models = [], app = {}, down = false, drawn = [], limits = {};
byId('cmpRunBtn').addEventListener = (name, fn) => { press = fn; };
byId('cmpStopRunBtn').addEventListener = (name, fn) => { stopPress = fn; };
byId('cmpStopRunBtn').focus = () => {};
const started = [], canceled = [], jobs = {};
function fetch(path, opts) {
  if (down) { return Promise.reject(new Error('refused')); }
  const answer = (status, data) => Promise.resolve({ status: status, headers: { get: () => null }, text: () => Promise.resolve(JSON.stringify(data)) });
  const body = opts.body ? JSON.parse(opts.body) : null;
  if (path === '/api/run') {
    started.push(body.text);
    const run = app[body.text];
    if (run && run.refused) { return answer(run.refused, { error: { code: 'X', message: run.words } }); }
    jobs[body.text] = run;
    return answer(200, { job: body.text });
  }
  if (path === '/api/cancel') { canceled.push(body.job); return answer(200, {}); }
  const id = decodeURIComponent(path.split('job=')[1]);
  const run = jobs[id];
  if (typeof run === 'number') { return answer(200, done(run)); }
  if (run.onStatus) { run.onStatus(); }
  return answer(run.http || 200, run.snap);
}
function done(theta, more) {
  return { status: 'done', iterations: [], report: Object.assign({ ratings_source: S.live ? 'live' : 'mock',
    score: S.live ? { document: { location: theta, standard_error: 0.2 } } : { location: theta, standard_error: 0.2 } }, more) };
}
function failed(words, code) { return { snap: { status: 'failed', error: words, iterations: [{ ok: false, error_code: code }] } }; }
function message(res) { return res.data && res.data.error ? res.data.error.message : 'err'; }
function readLimits() { return limits; }
function getValidCompareModels() { return models; }
function moveFocus() {} function focusView() {} function stepHeading() {} function toggleKeyDrawer() {}
function applyCmpReadsCap() {} function updateCompareElapsed() {} function updateCompareProgress() {} function clearCompareLiveTrace() {}
const difState = { selection: 'auto' };
function syncPackSwitch() {} function drawCompareRunRecords() {}
let ready = true; const asked = [];
function packReady(name) { asked.push(name); return ready; } function reroutedJudges() { return []; }
function resetCompareProgress() {} function refresh() {} function panelDisableWarning() { return {}; } function cmpReadsDefault() { return 6; }
function getScaleDisplay() { return { shortName: 'MHC' }; } function currentCalibrationAudit() { return null; }
function drawCompareResults() { drawn.push(S.cmpResults); } function drawCompareReview() {}
function difConfigCompare() { return null; } function cmpDomainForText() { return null; } function severityNumber() { return S.severity || 0; } function ensureMockSeverityDefault() {}
function disabledJudgeList() { return Object.keys(S.disabledJudges); } function standardSeUsed() { return 0; } function targetRatingsSource() { return null; }
const window = { scrollTo() {} };
const tick = () => new Promise(r => setTimeout(r, 60));
function reset(texts, answers) {
  models = Object.keys(texts).map(name => ({ name: name, samples: texts[name] }));
  app = answers; drawn = []; started.length = 0; canceled.length = 0; S.cmpResults = null; down = false;
}
"""
HELPERS = ("call", "askAgain", "comparisonPacks", "say", "sayChanged", "holdButton", "isHeld", "fmtNum", "extractReportLocation", "startNews", "locationWords",
           "endNews", "comparisonNews", "ratingsSourceFields", "comparisonRatingsSource", "runSingleSamplePromise",
           "comparisonLimitStop", "comparisonPartialNote", "accountWideFailure", "rankComparisonModels", "comparisonSetup",
           "ciSpec", "comparisonCi", "comparisonWords", "compareAgainstTarget", "legacyVerdict", "runComparison",
           "rerunMissingSamples", "go")


class PartialPage(KD.Page):
    def run_page(self, script):
        names = [n for n in HELPERS if "function %s(" % n not in APP]
        self.node(APP + self.extract(*names) + self.handler("cmpRunBtn") + self.handler("cmpStopRunBtn")
                  + "\n(async () => {\n" + script + "\n  process.exit(0);\n})().catch(e => { console.error(e); process.exit(1); });\n")


for name in [n for n in dir(PartialPage) if n.startswith("test_")]:
    setattr(PartialPage, name, None)


class TestPartialComparison(PartialPage):
    def test_a_failed_sample_is_not_measured_and_the_comparison_continues(self):
        self.run_page(r"""
  reset({ A: ['a1', 'a2', 'a3'], B: ['b1'] }, { a1: 1, a2: failed('No judge returned a usable read.', 'TIMED_OUT'), a3: 3, b1: 0 });
  press(); await tick();
  assert.deepStrictEqual(started, ['a1', 'a2', 'a3', 'b1']);
  assert.strictEqual(drawn.length, 1);
  const res = drawn[0], a = res.models.find(m => m.name === 'A');
  assert.deepStrictEqual(a.samples.map(s => s.theta), [1, null, 3]);
  assert.strictEqual(a.samples[1].se, null);
  assert.strictEqual(a.samples[1].not_measured, 'No judge returned a usable read.');
  assert.ok(!('not_measured' in a.samples[0]));
  assert.strictEqual(a.meanTheta, 2, 'the missing sample is not in the mean');
  assert.strictEqual(a.minTheta, 1);
  assert.strictEqual(a.scoredCount, 2);
  assert.strictEqual(res.ratings_source, 'live', 'a sample that was never rated is not a made-up rating');
  assert.deepStrictEqual(res.partial.not_measured, [{ model: 'A', sample: 2, reason: 'No judge returned a usable read.' }]);
  assert.deepStrictEqual([res.partial.samples_scored, res.partial.samples_requested, res.partial.reason], [3, 4, null]);
  assert.strictEqual(res.partial.statement, 'Partial comparison. 3 scored of 4 requested. Not measured: A, sample 2.');
  assert.ok(byId('runStatus').textContent.startsWith(res.partial.statement));
  assert.strictEqual(byId('cmpRunBtn').disabled, false);
""")

    def test_an_account_wide_failure_stops_the_batch_and_keeps_what_was_scored(self):
        self.run_page(r"""
  for (const code of ['HTTP_401', 'HTTP_402', 'HTTP_403']) {
    reset({ A: ['a1', 'a2'], B: ['b1'] }, { a1: 1, a2: failed('The provider refused.', code), b1: 2 });
    press(); await tick();
    assert.deepStrictEqual(started, ['a1', 'a2'], code);
    assert.deepStrictEqual(drawn[0].models.map(m => m.name), ['A']);
    assert.strictEqual(drawn[0].partial.reason, 'The provider refused.');
    assert.deepStrictEqual(drawn[0].partial.not_measured, [
      { model: 'A', sample: 2, reason: 'The provider refused.' },
      { model: 'B', sample: 1, reason: 'Not started. The provider refused.' }]);
  }
  for (const code of ['HTTP_429', 'HTTP_500', 'TIMED_OUT', null]) {
    reset({ A: ['a1', 'a2'] }, { a1: failed('No read.', code), a2: 2 });
    press(); await tick();
    assert.deepStrictEqual(started, ['a1', 'a2'], String(code));
  }
  reset({ A: ['a1', 'a2'] }, { a1: { refused: 403, words: 'Refused.' }, a2: 2 });
  press(); await tick();
  assert.deepStrictEqual(started, ['a1']);
  reset({ A: ['a1', 'a2'] }, { a1: { refused: 400, words: 'The text is too long.' }, a2: 2 });
  press(); await tick();
  assert.deepStrictEqual(started, ['a1', 'a2']);
  assert.strictEqual(drawn[0].partial.not_measured[0].reason, 'The text is too long.');
""")

    def test_stop_keeps_the_scored_samples(self):
        self.run_page(r"""
  const running = { snap: { status: 'running', iterations: [] } };
  reset({ A: ['a1', 'a2'], B: ['b1'] }, { a1: 1, a2: running, b1: 2 });
  running.onStatus = () => { if (!S.cmpCanceled) { stopPress(); } };
  press(); await new Promise(r => setTimeout(r, 300));
  assert.deepStrictEqual(started, ['a1', 'a2']);
  assert.ok(canceled.includes('a2'));
  const res = drawn[0];
  assert.deepStrictEqual(res.models.map(m => [m.name, m.meanTheta]), [['A', 1]]);
  assert.strictEqual(res.partial.statement, 'Partial comparison. You stopped the comparison. 1 scored of 3 requested. Not measured: A, sample 2; B, sample 1.');
  assert.deepStrictEqual(res.partial.not_measured.map(n => n.reason),
    ['Stopped before it finished.', 'Not started. You stopped the comparison.']);
""")

    def test_a_sample_that_finished_as_stop_was_pressed_is_kept(self):
        self.run_page(r"""
  const last = { snap: { status: 'running', iterations: [] } };
  last.onStatus = () => { if (S.cmpCanceled) { last.snap = done(2); } else { stopPress(); } };
  reset({ A: ['a1', 'a2', 'a3'] }, { a1: 1, a2: last, a3: 3 });
  press(); await new Promise(r => setTimeout(r, 300));
  assert.deepStrictEqual(drawn[0].models[0].samples.map(s => s.theta), [1, 2, null]);
""")

    def test_an_app_that_cannot_be_reached_ends_the_comparison(self):
        self.run_page(r"""
  const later = setTimeout; setTimeout = (fn, ms) => later(fn, ms / 100);  // the page waits about 13 seconds
  const gone = { snap: { status: 'running', iterations: [] }, onStatus() { down = true; } };
  reset({ A: ['a1', 'a2', 'a3'] }, { a1: 1, a2: gone, a3: 3 });
  press(); await new Promise(r => later(r, 600));
  assert.strictEqual(drawn.length, 1);
  assert.strictEqual(drawn[0].partial.reason, 'This page cannot reach the app. It may have stopped.');
  assert.deepStrictEqual(drawn[0].models[0].samples.map(s => s.theta), [1, null, null]);
""")

    def test_a_short_loss_of_the_app_is_waited_out(self):
        self.run_page(r"""
  const later = setTimeout; setTimeout = (fn, ms) => later(fn, ms / 100);
  const blip = { snap: { status: 'running', iterations: [] }, onStatus() { down = true; blip.onStatus = null; later(() => { down = false; blip.snap = done(2); }, 15); } };
  reset({ A: ['a1', 'a2', 'a3'] }, { a1: 1, a2: blip, a3: 3 });
  press(); await new Promise(r => later(r, 600));
  assert.deepStrictEqual(drawn[0].models[0].samples.map(s => s.theta), [1, 2, 3]);
  assert.ok(!('partial' in drawn[0]));
""")

    def test_stop_ends_the_comparison_when_the_app_is_gone(self):
        self.run_page(r"""
  const later = setTimeout; setTimeout = (fn, ms) => later(fn, ms / 100);
  const gone = { snap: { status: 'running', iterations: [] }, onStatus() { down = true; stopPress(); } };
  reset({ A: ['a1', 'a2'] }, { a1: 1, a2: gone });
  press(); await new Promise(r => later(r, 600));
  assert.strictEqual(drawn[0].partial.not_measured[0].reason, 'Stopped before it finished.');
  assert.deepStrictEqual(drawn[0].models[0].samples.map(s => s.theta), [1, null]);
""")

    def test_a_failed_run_with_a_partial_location_is_kept_and_the_comparison_continues(self):
        self.run_page(r"""
  const cut = (code) => ({ snap: Object.assign(done(2, { partial: true, iterations: [{ ok: false, error_code: code }],
    adaptive_stop: { stop_reason: 'RUN_FAILED', error: 'The run failed.' } }), { status: 'failed' }) });
  reset({ A: ['a1', 'a2'] }, { a1: cut('TIMED_OUT'), a2: 3 });
  press(); await tick();
  assert.deepStrictEqual(drawn[0].models[0].samples.map(s => s.theta), [2, 3]);
  assert.strictEqual(drawn[0].partial.samples_stopped_early, 1);
  assert.strictEqual(drawn[0].partial.reason, null);
  reset({ A: ['a1', 'a2'] }, { a1: cut('HTTP_401'), a2: 3 });
  press(); await tick();
  assert.deepStrictEqual(started, ['a1'], 'a refused key ends the rest');
  assert.deepStrictEqual(drawn[0].models[0].samples.map(s => s.theta), [2, null]);
""")

    def test_nothing_scored_shows_words_and_no_result(self):
        self.run_page(r"""
  reset({ A: ['a1', 'a2'] }, { a1: failed('No read.', 'TIMED_OUT'), a2: { snap: { status: 'done', report: { ratings_source: 'live' } } } });
  press(); await tick();
  assert.strictEqual(drawn.length, 0);
  assert.strictEqual(byId('cmpRunMsg').textContent, 'No sample was measured. A, sample 1: No read. A, sample 2: No location was produced.');
  assert.strictEqual(byId('runStatus').textContent, 'Comparison stopped. No result is reported.');
""")

    def test_a_complete_comparison_is_not_called_partial(self):
        self.run_page(r"""
  reset({ A: ['a1'], B: ['b1'], C: ['c1'] }, { a1: -1, b1: 0, c1: 2 });
  press(); await tick();
  assert.ok(!('partial' in drawn[0]));
  assert.deepStrictEqual(drawn[0].models.map(m => m.name), ['C', 'B', 'A'], 'a location of 0 ranks as a location');
""")

    def test_only_the_missing_samples_are_run_again(self):
        self.run_page(r"""
  reset({ A: ['a1', 'a2'], B: ['b1'] }, { a1: 1, a2: failed('No read.', 'TIMED_OUT'), b1: failed('No read.', 'TIMED_OUT') });
  limits = { max_dollars: 5 };
  press(); await tick();
  const first = S.cmpResults; started.length = 0;
  models = [{ name: 'Edited', samples: ['e'] }];

  S.activePackId = 'p2'; add('cmpRerunMsg'); rerunMissingSamples(); await tick();
  assert.strictEqual(started.length, 0, 'samples measured with another pack are not mixed in');
  assert.ok(byId('cmpRerunMsg').textContent.includes('Start a new comparison'));
  S.activePackId = 'p1';

  ready = false; asked.length = 0; rerunMissingSamples(); await tick();
  assert.deepStrictEqual([asked, started], [['cmpRerun'], []], 'a judge sent to another model is asked about first');
  ready = true;

  rerunMissingSamples(); await tick();
  assert.deepStrictEqual(started, ['a2', 'b1']);
  assert.strictEqual(S.cmpResults.partial.samples_scored, 1, 'a second failure keeps the scored sample');
  assert.strictEqual(first.models[0].samples[0].report, S.cmpResults.models[0].samples[0].report);

  app.a2 = 3; app.b1 = 5; started.length = 0;
  rerunMissingSamples(); await tick();
  assert.deepStrictEqual(started, ['a2', 'b1']);
  assert.ok(!('partial' in S.cmpResults));
  assert.deepStrictEqual(S.cmpResults.models.map(m => [m.name, m.meanTheta]), [['B', 5], ['A', 2]]);
""")

    def test_a_partial_demo_comparison_keeps_the_made_up_banner(self):
        self.run_page(r"""
  S.live = false;
  reset({ A: ['a1', 'a2'] }, { a1: 1, a2: failed('No read.', 'TIMED_OUT') });
  press(); await tick();
  assert.strictEqual(drawn[0].ratings_source, 'mock');
  const out = Object.assign(ratingsSourceFields(drawn[0].ratings_source), drawn[0]);
  assert.strictEqual(Object.keys(out)[0], 'banner');
  const saved = JSON.parse(JSON.stringify(out));
  assert.strictEqual(saved.banner, BANNER);
  assert.strictEqual(saved.partial.not_measured[0].reason, 'No read.');
  assert.strictEqual(saved.models[0].samples[1].theta, null);
""")

    def test_a_missing_sample_is_shown_in_words(self):
        self.node(PM.DOM + r"""
const S = { cmpPlan: {} };
function rerunMissingSamples() { S.pressed = true; }
""" + self.extract("fmtNum", "sampleTabWords", "scoredCell", "renderPartialComparison") + r"""
const box = make('div');
renderPartialComparison(box, { samples_scored: 1, samples_requested: 3, statement: 'Partial comparison. 1 scored of 3 requested.',
  not_measured: [{ model: 'A', sample: 2, reason: 'No read.' }, { model: 'B', sample: 1, reason: 'Stopped before it finished.' }] });
const text = box.textContent;
assert.ok(text.includes('Partial comparison. 1 scored of 3 requested.'));
assert.ok(text.includes('A, sample 2: Not measured. No read.'));
assert.ok(text.includes('B, sample 1: Not measured. Stopped before it finished.'));
const again = box.children[0].children.find(c => c.tagName === 'button');
assert.strictEqual(again.textContent, 'Measure the 2 missing samples');
assert.strictEqual(sampleTabWords({ sampleIndex: 2, theta: null, not_measured: 'No read.' }), 'Sample 2 (not measured)');
assert.strictEqual(sampleTabWords({ sampleIndex: 1, theta: 0 }), 'Sample 1 (θ 0.00)');
assert.strictEqual(scoredCell({ scoredCount: 1, northCount: 1, samples: [{}, { not_measured: 'x' }] }, false), '1 (1 not measured)');
assert.strictEqual(scoredCell({ scoredCount: 1, northCount: 0, samples: [{}] }, true), '0 / 1');
""")

    def test_the_result_view_and_the_download_carry_the_partial_record(self):
        draw = PM.js_function(self.js, "drawCompareResults")
        self.assertIn("if (res.partial) { renderPartialComparison(root, res.partial); }", draw)
        self.assertLess(draw.index("renderMockBanner("), draw.index("renderPartialComparison("))
        self.assertIn("S.cmpResults, {", self.handler("cmpExportBtn"))

    def test_no_number_stands_in_for_a_missing_location(self):
        run = PM.js_function(self.js, "runComparison")
        self.assertNotRegex(run + PM.js_function(self.js, "rankComparisonModels"), r"(meanTheta|theta) \|\| -?\d|theta: 0")
        self.assertIn("theta: null", run)


if __name__ == "__main__":
    unittest.main()
