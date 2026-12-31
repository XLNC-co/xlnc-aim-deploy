# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Status messages (WCAG 2.2, 4.1.3): one quiet live region speaks for a run and for a comparison.

No browser: the page source is read, and the helpers run in node against the shared stand-in page.
"""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_keyboard_dialogs as KD  # noqa: E402
import test_performer_measure_ui as PM  # noqa: E402

HARNESS = PM.DOM + r"""
const S = { live: true, spoken: null, cfg: { labels: { mock_banner: 'MADE-UP RATINGS. Demo only. Not a measurement.' } } };
let writes = 0;
const region = add('runStatus');
Object.defineProperty(region, 'textContent', {
  get() { return this._text; }, set(v) { writes += 1; this._text = String(v); }
});
function stopOutcome(rep) { return { headline: rep.stop || 'Stopped by: Read cap reached' }; }
function currentCalibrationAudit() { return null; }
function live(document, more) { return Object.assign({ score: { document: document } }, more); }
"""


class StatusPage(KD.Page):
    """The source and the node helpers, without the tests of the class they come from."""

    def tag(self, element):
        found = re.findall(r'<[a-z]+ id="%s"[^>]*>' % element, self.html)
        self.assertEqual(len(found), 1, element)
        return found[0]

    def helpers(self, *more):
        return HARNESS + self.extract("fmtNum", "extractReportLocation", "sayChanged", "startNews", "progressNews",
                                      "locationWords", "endNews", *more)


for name in [n for n in dir(StatusPage) if n.startswith("test_")]:
    setattr(StatusPage, name, None)


class TestStatusMessages(StatusPage):
    def test_the_page_loads_with_one_empty_hidden_status_region(self):
        self.assertEqual(self.tag("runStatus"), '<p id="runStatus" class="sr-only" role="status" aria-live="polite">')
        self.assertIn('id="runStatus" class="sr-only" role="status" aria-live="polite"></p>', self.html)
        self.assertEqual(KD.Tree(self.html).parents["runStatus"], [], "an open dialog must not silence it")

    def test_the_visible_counters_are_not_live_regions(self):
        for element in ("progressText", "cmpProgressText"):
            self.assertNotRegex(self.tag(element), r"aria-live|role=")

    def test_both_progress_bars_have_a_name(self):
        for element in ("progress", "cmpProgress"):
            self.assertRegex(self.tag(element), r' aria-label="[^"]+"')

    def test_polls_write_only_when_the_words_changed(self):
        self.assertIn("if (el && el.textContent !== text) { el.textContent = text; }",
                      PM.js_function(self.js, "sayChanged"))
        poll = PM.js_function(self.js, "poll")
        self.assertIn('sayChanged("progressText", progMsg);', poll)
        self.assertNotIn('byId("progressText").textContent', self.js)
        self.assertIn('sayChanged("cmpProgressText", ', PM.js_function(self.js, "updateCompareProgress"))
        self.assertNotIn('say("cmpProgressText"', self.js)
        for body in (poll, PM.js_function(self.js, "updateCompareProgress")):
            self.assertRegex(body, r'sayChanged\("(cmpR|r)unMsg", "The progress table could not be refreshed\.')
        self.assertIn('sayChanged("activeScoreStatus", d.calls_made', PM.js_function(self.js, "pollActiveScore"))

    def test_progress_is_spoken_about_each_quarter_and_the_first_failure_once(self):
        self.node(self.helpers() + r"""
startNews('Measurement started.');
const heard = [region.textContent];
for (let ok = 0; ok <= 12; ok++) {
  for (let again = 0; again < 5; again++) {
    const before = region.textContent;
    progressNews(ok, 12, ok >= 4 ? ok - 3 : 0, ok + ' of at most 12 usable reads.');
    if (region.textContent !== before) heard.push(region.textContent);
  }
}
assert.deepStrictEqual(heard, [
  'Measurement started.',
  '3 of at most 12 usable reads.',
  'A judge call failed and is not counted. The run continues.',
  '6 of at most 12 usable reads.',
  '9 of at most 12 usable reads.'
]);
assert.strictEqual(writes, heard.length);
startNews('Measurement started.');
progressNews(3, 12, 0, '3 of at most 12 usable reads.');
assert.strictEqual(region.textContent, heard[1], 'the next run starts over');
startNews('Measurement started.');
writes = 0;
for (let ok = 0; ok <= 25; ok++) progressNews(ok, 418, 0, ok + ' of at most 418 usable reads.');
assert.deepStrictEqual([writes, region.textContent], [2, '20 of at most 418 usable reads.'], 'a high maximum does not silence a run');
""")

    def test_the_end_of_a_run_is_spoken_with_its_location(self):
        self.node(self.helpers("measurementNews") + r"""
measurementNews(live({ location: 1.234, standard_error: 0.351 }));
assert.strictEqual(region.textContent, 'Measurement complete. Location 1.23 logits, standard error 0.35. Stopped by: Read cap reached.');
measurementNews(live({ location: 0, standard_error: null }));
assert.ok(region.textContent.includes('Location 0.00 logits, standard error not available.'), 'a measured location of 0 is a location');
measurementNews(live({ location: 1.2, standard_error: 0.3 }, { stop: 'Partial result. Judge calls failed.', adaptive_stop: { headline: 'Partial result. Judge calls failed.' } }));
assert.strictEqual(region.textContent, 'Partial result. Judge calls failed. Location 1.20 logits, standard error 0.30.');
measurementNews(live({ location: 1.2, standard_error: 0.3 }, { calibration_audit: { freshness_notice: 'Notice: the pack is 101 days old.' } }));
assert.ok(region.textContent.endsWith(' Notice: the pack is 101 days old.'));
S.live = false;
measurementNews({ ratings_source: 'mock', score: { location: 1.2, standard_error: 0.3 } });
assert.ok(region.textContent.startsWith('Demo run complete. MADE-UP RATINGS. Demo only. Not a measurement. Location 1.20 (placeholder), standard error 0.30.'));
""")

    def test_a_run_without_a_location_says_so_and_speaks_no_number(self):
        self.node(self.helpers("measurementNews", "comparisonNews") + r"""
[live({ location: null, standard_error: null }), live({}), live({ location: NaN, standard_error: 0.2 }), {}].forEach(rep => {
  measurementNews(rep);
  assert.strictEqual(region.textContent, 'Measurement ended. No location was produced. Stopped by: Read cap reached.');
  assert.ok(!/[0-9]/.test(region.textContent));
});
comparisonNews({ models: [{ name: 'A', meanTheta: 1.234, pooledSe: 0.351 }, { name: 'B', meanTheta: null, pooledSe: null }] });
assert.strictEqual(region.textContent, 'Comparison complete. A: Location 1.23 logits, standard error 0.35. B: No location was produced.');
comparisonNews({ models: [{ name: 'A', meanTheta: 1, pooledSe: 0.5 }], partial: { statement: 'Partial comparison. The cost limit was reached. 1 scored of 2 requested. Not measured: B, sample 1.' } });
assert.strictEqual(region.textContent, 'Partial comparison. The cost limit was reached. 1 scored of 2 requested. Not measured: B, sample 1. A: Location 1.00 logits, standard error 0.50.');
comparisonNews({ ratings_source: 'mock', isPlaceholder: true, models: [{ name: 'A', meanTheta: 1, pooledSe: 0 }] });
assert.strictEqual(region.textContent, 'Comparison complete. MADE-UP RATINGS. Demo only. Not a measurement. A: Location 1.00 (placeholder), standard error not available.');
""")

    def test_every_start_and_every_end_is_spoken(self):
        poll, run, compare = PM.js_function(self.js, "poll"), self.handler("runBtn"), PM.js_function(self.js, "runComparison")
        self.assertIn('startNews("Measurement started.', run)
        self.assertIn("progressNews(okCount, reqCap, failCount, ", poll)
        self.assertRegex(poll, r"go\(4\);\s*measurementNews\(d\.report\);")
        self.assertIn('"Measurement stopped. No location is reported."', poll)
        self.assertIn('"Measurement failed. No location is reported."', poll)
        self.assertIn('startNews("Comparison started. ', compare)
        self.assertIn("progressNews(", PM.js_function(self.js, "updateCompareProgress"))
        done, failed = compare[compare.index("S.cmpStep = 2;"):].split("}).catch(", 1)
        self.assertLess(done.index("focusView(stepHeading());"), done.index("comparisonNews(S.cmpResults);"))
        self.assertIn('sayChanged("runStatus", "Comparison stopped. No result is reported.");', failed)

    def test_no_notice_is_built_as_its_own_live_region(self):
        self.assertNotRegex(self.js, r'setAttribute\("(role", "(status|alert)|aria-live)"')
        self.assertIn('<div id="packFreshnessBox" class="pack-freshness" aria-live="polite">', self.html)


if __name__ == "__main__":
    unittest.main()
