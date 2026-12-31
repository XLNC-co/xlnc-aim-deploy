# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Spend limits, confirmation and Stop on live active scoring and on Compare. Every transport here is a local counter:
no test opens a connection, and every price is made up."""
import os as _os_packs
import tempfile as _tempfile_packs
_AIM_PACKS_EMPTY = _tempfile_packs.mkdtemp(prefix="aim-packs-empty-")
import atexit as _atexit_packs
import shutil as _shutil_packs
_atexit_packs.register(_shutil_packs.rmtree, _AIM_PACKS_EMPTY, True)
_os_packs.environ["AIM_PACKS_DIR"] = _AIM_PACKS_EMPTY
import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_performer_measure_ui as PM
import test_stub

from aim.deploy.mhc_active_tasks import load_active_task_pack
from aimui.adapter import MockProvider, VeniceProvider
from aimui.keystore import KeyStore
from aimui.labels import REFUSALS
from aimui.server import App

FAKE_KEY = "".join(["ui-", "fake-", "key-", "0016"])
BODY_KEY = "".join(["ui-", "body-", "key-", "0016"])
TEXT = "A performer's text, long enough to be rated."
MADE_UP_USD_PER_CALL = 0.10  # not a price of any provider
RESERVED = MADE_UP_USD_PER_CALL * 2  # each call is counted with its one retry
INTERNAL = "Something went wrong. In live mode some calls may already have been made."


class Transport:
    """Counts the calls. fail maps a call number (from 1) to an HTTP status."""

    def __init__(self, fail=None, gate=None, delay=0.0):
        self.models, self.keys = [], []
        self.fail, self.gate, self.delay = fail or {}, gate, delay

    def __call__(self, url, headers, body, timeout):
        model = json.loads(body.decode("utf-8"))["model"]
        self.models.append(model)
        self.keys.append(headers["Authorization"])
        status = self.fail.get(len(self.models))
        if self.gate is not None:
            self.gate.wait(5)
        time.sleep(self.delay)
        if status:
            return status, b"{}", {}
        if url.endswith("/decisions"):
            doc = {"model": model, "answers": {"q1": {"choice": "MHC order 10"}}}
        else:
            doc = {"model": model, "choices": [{"message": {"content": "STAGE: 10"}}]}
        return 200, json.dumps(doc).encode("utf-8"), {}


class LiveCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.task_ids = [t["task_id"] for t in load_active_task_pack()["tasks"]]

    def live(self, transport):
        app = App(provider=VeniceProvider(transport=transport), keyholder=KeyStore(environ={}), environ={})
        lv = test_stub.Live(app)
        self.addCleanup(lv.close)
        self.assertEqual(lv.j("POST", "/api/keys", {"provider": "venice", "api_key": FAKE_KEY})[0], 200)
        return lv

    def table(self, models):
        path = self.folder / "made_up_cost_table.json"
        path.write_text(json.dumps({"schema": "aim.deploy.venice_call_cost.v1",
                                    "usd_per_call": {m: MADE_UP_USD_PER_CALL for m in models}}), encoding="utf-8")
        return str(path)

    def score(self, lv, tasks=2, **over):
        """Post, read the call count, confirm it, and wait for the end."""
        body = dict({"level": "L10", "responses": {i: TEXT for i in self.task_ids[:tasks]}}, **over)
        st, ask = lv.j("POST", "/api/active/score", body)
        self.assertEqual(st, 200, ask)
        self.assertIn("confirm_calls", ask)
        st, run = lv.j("POST", "/api/active/score", dict(body, confirmed_calls=ask["confirm_calls"]))
        self.assertEqual(st, 200, run)
        return lv.wait(run["job"])


class TestActiveScoring(LiveCase):
    def test_the_first_answer_is_the_call_count_and_no_call(self):
        sent = Transport()
        lv = self.live(sent)
        body = {"level": "L10", "responses": {i: TEXT for i in self.task_ids[:4]}}
        for wrong in ({}, {"confirmed_calls": True}, {"confirmed_calls": 11}, {"confirmed_calls": "12"}):
            st, ask = lv.j("POST", "/api/active/score", dict(body, **wrong))
            self.assertEqual(st, 200, ask)
            self.assertEqual((ask.get("tasks"), ask.get("judges"), ask.get("confirm_calls")), (4, 3, 12))
            self.assertEqual(ask["calls_note"], "4 tasks x 3 judges = 12 calls will be made with your key.")
        self.assertEqual(sent.models, [])

    def test_a_confirmed_run_scores_like_the_same_ratings_given_by_hand(self):
        sent = Transport()
        lv = self.live(sent)
        snap = self.score(lv)
        self.assertEqual(snap["status"], "done", snap["error"])
        self.assertEqual((snap["calls_planned"], snap["calls_made"], snap["reads_ok"]), (6, 6, 6))
        self.assertEqual(len(sent.models), 6)
        report = snap["report"]
        self.assertEqual(report["ratings_source"], "live")
        self.assertIsNone(report["live_run"]["stop_reason"])
        self.assertEqual(report["live_run"]["tasks_without_reads"], [])
        st, given = lv.j("POST", "/api/active/score", {"level": "L10", "responses": {}, "ratings": report["ratings"]})
        self.assertEqual(st, 200)
        for key in ("theta_hat", "se", "ci_80", "ci_95", "ci_99"):
            self.assertIsNotNone(report[key], key)
            self.assertEqual(report[key], given[key], key)

    def test_a_dollar_limit_of_zero_makes_no_call(self):
        sent = Transport()
        lv = self.live(sent)
        self.score(lv, tasks=1)
        table = self.table(sent.models)
        del sent.models[:]
        snap = self.score(lv, tasks=20, max_dollars=0, cost_table=table)
        self.assertEqual(sent.models, [])
        run = snap["report"]["live_run"]
        self.assertEqual(run["stop_reason"], "DOLLAR_LIMIT_REACHED")
        self.assertEqual(snap["report"]["n_ratings"], 0)
        self.assertIsNone(snap["report"]["theta_hat"])
        self.assertEqual(len(run["tasks_without_reads"]), 20)

    def test_dollar_and_time_limits_stop_before_the_next_call(self):
        sent = Transport(delay=0.02)
        lv = self.live(sent)
        self.score(lv, tasks=1)
        table = self.table(sent.models)
        del sent.models[:]
        report = self.score(lv, tasks=4, max_dollars=RESERVED * 4 + 0.001, cost_table=table)["report"]
        self.assertEqual(len(sent.models), 4)
        self.assertAlmostEqual(report["live_run"]["dollars_counted"], RESERVED * 4)
        self.assertEqual(report["live_run"]["tasks_without_reads"], self.task_ids[2:4])
        self.assertIsNotNone(report["theta_hat"])
        self.assertIn("The cost limit was reached", report["exports"]["text"])
        del sent.models[:]
        report = self.score(lv, tasks=20, max_seconds=0.05)["report"]
        self.assertLess(len(sent.models), 10)
        self.assertEqual(report["live_run"]["stop_reason"], "ELAPSED_TIME_LIMIT_REACHED")
        other = self.table(["not-a-judge"])
        del sent.models[:]
        report = self.score(lv, tasks=2, max_dollars=5, cost_table=other)["report"]
        self.assertEqual((sent.models, report["live_run"]["stop_reason"]), ([], "COST_UNKNOWN"))

    def test_an_unusable_limit_is_refused(self):
        sent = Transport()
        lv = self.live(sent)
        body = {"level": "L10", "responses": {self.task_ids[0]: TEXT}, "confirmed_calls": 3}
        for over, code in (({"max_seconds": "5 min"}, "LIMIT_NOT_NUMBER"), ({"max_dollars": None}, "LIMIT_NOT_NUMBER"),
                           ({"max_dollars": 5}, "COST_TABLE")):
            st, err = lv.j("POST", "/api/active/score", dict(body, **over))
            self.assertEqual((st, err.get("error", {}).get("code")), (400, code))
        self.assertEqual(sent.models, [])

    def test_a_judge_failure_keeps_the_other_reads(self):
        sent = Transport(fail={2: 400, 4: 400, 5: 400, 6: 400})
        snap = self.score(self.live(sent), tasks=3)
        self.assertEqual(snap["status"], "done", snap["error"])
        self.assertEqual(len(sent.models), 9)
        report = snap["report"]
        self.assertEqual((report["n_ratings"], snap["reads_failed"]), (5, 4))
        self.assertIsNotNone(report["theta_hat"])
        run = report["live_run"]
        self.assertEqual(run["tasks_without_reads"], [self.task_ids[1]])
        self.assertEqual(run["failures_by_code"], {"HTTP_400": 4})
        self.assertEqual(run["failures"][0]["task_id"], self.task_ids[0])
        text = report["exports"]["text"]
        self.assertIn("Judge calls: 9 of 9 made, 5 usable, 4 failed (HTTP 400).", text)
        self.assertIn("Tasks with no reads: " + self.task_ids[1], text)
        self.assertNotIn(FAKE_KEY, json.dumps(snap))

    def test_every_call_failing_gives_no_location_and_says_calls_were_made(self):
        snap = self.score(self.live(Transport(fail={n: 400 for n in range(1, 99)})), tasks=20)
        self.assertEqual((snap["status"], snap["report"]), ("failed", None))
        self.assertEqual(snap["calls_made"], 9)  # a judge is left out after three failures in a row
        self.assertEqual(snap["error"], "No judge returned a usable read after 9 calls. Failed calls: HTTP 400.")

    def test_out_of_credit_stops_the_run_and_keeps_the_reads(self):
        sent = Transport(fail={4: 402})
        report = self.score(self.live(sent), tasks=5)["report"]
        self.assertEqual(len(sent.models), 4)
        self.assertEqual(report["n_ratings"], 3)
        self.assertEqual(report["live_run"]["stop_reason"], "PROVIDER_CREDIT_EXHAUSTED")

    def test_stop_ends_the_run_and_keeps_the_reads(self):
        gate = threading.Event()
        self.addCleanup(gate.set)
        sent = Transport(gate=gate)
        lv = self.live(sent)
        body = {"level": "L10", "responses": {i: TEXT for i in self.task_ids}, "confirmed_calls": 60}
        st, run = lv.j("POST", "/api/active/score", body)
        self.assertEqual(st, 200, run)
        while not sent.models:
            time.sleep(0.002)
        self.assertEqual(lv.j("POST", "/api/cancel", {"job": run["job"]})[0], 200)
        gate.set()
        snap = lv.wait(run["job"])
        self.assertEqual(snap["status"], "canceled")
        self.assertEqual(len(sent.models), 1)
        self.assertEqual(snap["report"]["n_ratings"], 1)
        self.assertEqual(snap["report"]["live_run"]["stop_reason"], "CANCELED")

    def test_unknown_and_repeated_judges_are_refused(self):
        sent = Transport()
        lv = self.live(sent)
        one = {"level": "L10", "responses": {self.task_ids[0]: TEXT}}
        good = lv.j("POST", "/api/active/score", one)[1]["judge_ids"]
        for judges in (["made-up-judge"], good + ["made-up-judge"], good * 40, [good[0], good[0]], [], "x", [3]):
            st, err = lv.j("POST", "/api/active/score", dict(one, judges=judges, confirmed_calls=len(judges)))
            self.assertEqual((st, err.get("error", {}).get("code")), (400, "JUDGE_NOT_IN_PACK"), judges)
        self.assertEqual(sent.models, [])
        self.assertEqual(self.score(lv, tasks=1, judges=good[:1])["calls_made"], 1)

    def test_a_key_in_the_body_is_not_used(self):
        sent = Transport()
        lv = self.live(sent)
        self.score(lv, tasks=1, key=BODY_KEY)
        self.assertEqual(set(sent.keys), {"Bearer " + FAKE_KEY})
        lv.j("POST", "/api/keys/forget", {"provider": "venice"})
        st, err = lv.j("POST", "/api/active/score", {
            "level": "L10", "responses": {self.task_ids[0]: TEXT}, "key": BODY_KEY, "confirmed_calls": 3})
        self.assertEqual((st, err["error"]["code"]), (400, "NO_KEY"))

    def test_demo_mode_needs_no_confirmation(self):
        lv = test_stub.Live(App(provider=MockProvider(), environ={}))
        self.addCleanup(lv.close)
        st, report = lv.j("POST", "/api/active/score", {"level": "L10", "responses": {self.task_ids[0]: TEXT}})
        self.assertEqual((st, report["ratings_source"]), (200, "mock"))
        self.assertNotIn("live_run", report)

    def test_the_internal_error_never_says_that_nothing_was_sent(self):
        self.assertEqual(REFUSALS["INTERNAL"], INTERNAL)
        page = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn('"%s"' % INTERNAL, page)
        self.assertNotIn("Nothing was sent.", page)


class TestSharedBudget(LiveCase):
    BODY = {"level": "L10", "text": TEXT, "reads": 1}  # certainty Off: nine calls, one for each judge of the panel

    def run_one(self, lv, **over):
        st, run = lv.j("POST", "/api/run", dict(self.BODY, **over))
        self.assertEqual(st, 200, run)
        return lv.wait(run["job"])

    def test_the_runs_of_a_comparison_share_one_dollar_limit(self):
        sent = Transport()
        lv = self.live(sent)
        self.assertEqual(self.run_one(lv)["calls_made"], 9)
        limits = {"max_dollars": RESERVED * 12 + 0.001, "cost_table": self.table(sent.models), "budget": "cmp-1"}
        del sent.models[:]
        first = self.run_one(lv, **limits)
        self.assertEqual(first["calls_made"], 9)
        second = self.run_one(lv, **limits)
        self.assertEqual(second["calls_made"], 3)
        stop = second["report"]["adaptive_stop"]
        self.assertEqual(stop["stop_reason"], "DOLLAR_LIMIT_REACHED")
        self.assertAlmostEqual(stop["dollars_counted"], RESERVED * 3)
        self.assertAlmostEqual(stop["shared_dollars_counted"], RESERVED * 12)
        self.assertTrue(second["report"]["stopping_rules"]["limits_shared"])
        # A later run of the same comparison cannot raise the limit.
        self.assertEqual(self.run_one(lv, **dict(limits, max_dollars=99))["calls_made"], 0)
        self.assertEqual(len(sent.models), 12)
        self.assertEqual(self.run_one(lv, **dict(limits, budget="cmp-2"))["calls_made"], 9)

    def test_runs_started_at_once_cannot_overspend_together(self):
        sent = Transport(delay=0.003)
        lv = self.live(sent)
        self.run_one(lv)
        limits = {"max_dollars": RESERVED * 10 + 0.001, "cost_table": self.table(sent.models), "budget": "cmp-3"}
        del sent.models[:]
        jobs = [lv.j("POST", "/api/run", dict(self.BODY, **limits))[1]["job"] for _ in range(4)]
        for job in jobs:
            self.assertEqual(lv.wait(job)["status"], "done")
        self.assertLessEqual(len(sent.models), 10)
        self.assertGreaterEqual(len(sent.models), 7)

    def test_the_runs_of_a_comparison_share_one_time_limit(self):
        lv = self.live(Transport())
        limits = {"max_seconds": 0.4, "budget": "cmp-4"}
        self.run_one(lv, **limits)
        time.sleep(0.45)
        snap = self.run_one(lv, **limits)
        self.assertEqual(snap["calls_made"], 0)
        self.assertEqual(snap["report"]["adaptive_stop"]["stop_reason"], "ELAPSED_TIME_LIMIT_REACHED")

    def test_the_app_keeps_a_bounded_number_of_budgets_and_drops_the_one_unused_for_longest(self):
        from unittest import mock
        from aimui import runner
        sent = Transport()
        lv = self.live(sent)
        self.run_one(lv)
        limits = {"max_dollars": RESERVED * 9 + 0.001, "cost_table": self.table(sent.models)}
        with mock.patch.object(runner, "MAX_BUDGETS", 2):
            self.assertEqual(self.run_one(lv, budget="cmp-a", **limits)["calls_made"], 9)
            self.assertEqual(self.run_one(lv, budget="cmp-b", **limits)["calls_made"], 9)
            self.assertEqual(self.run_one(lv, budget="cmp-a", **limits)["calls_made"], 0)
            self.run_one(lv, budget="cmp-c", **limits)
            self.assertEqual(self.run_one(lv, budget="cmp-a", **limits)["calls_made"], 0)  # used after cmp-b: kept
        self.assertEqual(sorted(lv.app.jobs._budgets), ["cmp-a", "cmp-c"])

    def test_an_unusable_budget_name_is_refused(self):
        lv = self.live(Transport())
        for name in ("", 3, None, "a b", "x" * 65):
            st, err = lv.j("POST", "/api/run", dict(self.BODY, budget=name))
            self.assertEqual((st, err.get("error", {}).get("code")), (400, "BAD_REQUEST"), name)


PAGE = PM.DOM + r"""
const S = { live: true, keyOk: true, picked: ['a'], level: 'L10', cmpStep: 1 };
const posts = [];
let answers = [];
function call(method, url, body) {
  posts.push([url, body]);
  return Promise.resolve(answers.length ? answers.shift() : { status: 200, data: {} });
}
function message(res) { return res.data && res.data.error ? res.data.error.message : 'err'; }
function moveFocus() {} function focusView() {}
"""


class TestPage(PM.TestPerformerMeasureUi):
    """Only the tests below run here; the helpers come from the performer tests."""

    def handler(self, element):
        start = self.js.index('  byId("%s").addEventListener("click"' % element)
        return self.js[start:self.js.index("\n  });", start) + 6]

    def test_limits_are_on_for_a_new_session(self):
        for prefix in ("cmp", "active"):
            for box in ("CostCheck", "TimeCheck"):
                self.assertIn('<input id="%s%s" type="checkbox" checked>' % (prefix, box), self.html)
            for name in ("MaxDollars", "CostTable", "MaxMinutes", "LimitError"):
                self.assertEqual(self.html.count('id="%s%s"' % (prefix, name)), 1, prefix + name)
        self.assertIn('<input id="stopTimeCheck" type="checkbox" checked>', self.html)

    def test_live_limits_are_read_or_refused_and_never_dropped(self):
        ids = ["cmp" + n for n in ("CostCheck", "MaxDollars", "CostTable", "TimeCheck", "MaxMinutes", "LimitError")]
        self.node(PAGE + "%s.forEach(id => add(id, 'input'));\n" % json.dumps(ids)
                  + self.extract("timeLimitUsable", "readLimits", "limitsText") + r"""
const set = (cost, dollars, table, time, minutes) => {
  byId('cmpCostCheck').checked = cost; byId('cmpMaxDollars').value = dollars; byId('cmpCostTable').value = table;
  byId('cmpTimeCheck').checked = time; byId('cmpMaxMinutes').value = minutes;
  return readLimits('cmp');
};
assert.deepStrictEqual(set(true, '5', '/t.json', true, '60'), {max_dollars: 5, cost_table: '/t.json', max_seconds: 3600});
assert.strictEqual(byId('cmpLimitError').textContent, '');
assert.strictEqual(limitsText('cmp'), '$5 and 60 min');
assert.strictEqual(set(true, '5', '', true, '60'), null);
assert.strictEqual(byId('cmpLimitError').textContent, 'Enter the path of a local cost table, or turn the cost limit off.');
for (const bad of ['', 'x', '-1', '1e3']) { assert.strictEqual(set(true, bad, '/t.json', true, '60'), null, bad); }
for (const bad of ['', '0', '5 min']) { assert.strictEqual(set(false, '', '', true, bad), null, bad); }
assert.deepStrictEqual(set(false, '5', '/t.json', false, '60'), {});
assert.strictEqual(limitsText('cmp'), 'None');
S.live = false;
assert.deepStrictEqual(set(true, '5', '', true, '60'), {max_seconds: 3600});
assert.strictEqual(limitsText('cmp'), '60 min');  // no dollar limit is sent, so none is shown
set(true, '5', '/t.json', true, '60');
assert.strictEqual(limitsText('cmp'), '$5 and 60 min');
""")

    def test_a_limit_of_measure_a_sample_carries_over_to_compare_until_it_is_edited_there(self):
        self.node(PAGE + r"""
['costTable','stopCostCheck','maxDollars','cmpCostTable','cmpMaxDollars'].forEach(id => add(id, 'input'));
function validateCostInput() { return true; }
""" + self.extract("carryLimitsToCompare") + r"""
byId('cmpMaxDollars').value = '5.00';
byId('costTable').value = '/t.json'; byId('stopCostCheck').checked = true; byId('maxDollars').value = '1';
carryLimitsToCompare();
assert.deepStrictEqual([byId('cmpMaxDollars').value, byId('cmpCostTable').value], ['1', '/t.json']);
S.cmpLimitsEdited = true; byId('maxDollars').value = '50';
carryLimitsToCompare();
assert.strictEqual(byId('cmpMaxDollars').value, '1');
""")
        self.assertIn("carryLimitsToCompare();", PM.js_function(self.js, "setMeasureMode"))

    def test_compare_sends_one_budget_and_stops_when_it_is_used(self):
        self.node(PAGE + r"""
['cmpRunBtn','cmpUseTarget','cmpTargetTheta','cmpCertainty','cmpReads','cmpProgressBox','cmpProgress','cmpStopRunBtn',
 'cmpStopRunLabel','cmpRunMsg','cmpProgressText','cmpEndedRunRecords','runStatus'].forEach(id => add(id, 'input'));
byId('cmpUseTarget').checked = false;
let click = null; const drawn = [];
byId('cmpRunBtn').addEventListener = (name, fn) => { click = fn; };
let limits = { max_dollars: 5, cost_table: '/t.json', max_seconds: 60 };
function readLimits() { return limits; }
function syncPackSwitch() {} function comparisonPacks() { return []; }
function toggleKeyDrawer() {} function applyCmpReadsCap() {} function updateCompareElapsed() {}
function packReady() { return true; } function updateCompareProgress() {} function clearCompareLiveTrace() {} function resetCompareProgress() {}
function refresh() {} function panelDisableWarning() { return {}; } function cmpReadsDefault() { return 6; }
function getScaleDisplay() { return { shortName: 'MHC' }; } function comparisonRatingsSource() { return 'live'; }
function drawCompareResults() { drawn.push(S.cmpResults); }
function comparisonSetup() { return ''; } function ensureMockSeverityDefault() {}
function legacyVerdict() { return 'MEASURED'; } function currentCalibrationAudit() { return null; }
const records = []; function drawCompareRunRecords(box) { records.push(box); }
function extractReportLocation(rep) { return { theta: rep.theta, se: 0.1 }; }
function getValidCompareModels() { return [{ name: 'A', samples: ['1', '2'] }, { name: 'B', samples: ['3'] }, { name: 'C', samples: ['4'] }]; }
const runs = [];
let reports = [];
function runSingleSamplePromise(text, cert, reads, sent) { runs.push([text, sent]); return Promise.resolve(reports.shift()); }
""" + self.extract("holdButton", "comparisonLimitStop", "comparisonPartialNote", "rankComparisonModels", "fmtNum", "sayChanged", "startNews",
                       "locationWords", "endNews", "comparisonNews", "runComparison") + self.handler("cmpRunBtn") + r"""
const tick = () => new Promise(r => setTimeout(r, 5));
const stopped = theta => ({ theta: theta, adaptive_stop: { stop_reason: 'DOLLAR_LIMIT_REACHED' } });
(async () => {
  reports = [{ theta: 1 }, { theta: 2 }, stopped(null)];
  click(); await tick();
  assert.deepStrictEqual(runs.map(r => r[0]), ['1', '2', '3']);
  runs.forEach(r => { assert.strictEqual(r[1].max_dollars, 5); assert.strictEqual(r[1].max_seconds, 60); });
  assert.ok(/^cmp-[0-9a-z-]+$/.test(runs[0][1].budget), runs[0][1].budget);
  assert.strictEqual(new Set(runs.map(r => r[1].budget)).size, 1);
  const res = drawn[0];
  assert.deepStrictEqual(res.models.map(m => m.name), ['A']);
  assert.deepStrictEqual(res.partial.not_measured.map(n => n.model), ['B', 'C']);
  assert.strictEqual(res.partial.statement, 'Partial comparison. The cost limit was reached. 2 scored of 4 requested. Not measured: B, sample 1; C, sample 1.');

  assert.ok(byId('runStatus').textContent.startsWith('Partial comparison. The cost limit was reached.'));

  const first = runs[0][1].budget; runs.length = 0;
  reports = [stopped(null)];
  click(); await tick();
  assert.strictEqual(runs.length, 1);
  assert.notStrictEqual(runs[0][1].budget, first);
  assert.strictEqual(drawn.length, 1);
  assert.strictEqual(byId('cmpRunMsg').textContent, 'The cost limit was reached. No sample was measured.');
  assert.deepStrictEqual(records, ['cmpRunRecords', 'cmpEndedRunRecords']);
  assert.strictEqual(byId('runStatus').textContent, 'Comparison stopped. No result is reported.');
  assert.strictEqual(byId('cmpRunBtn').disabled, false);

  runs.length = 0; reports = [{ theta: 1 }, { theta: 2 }, { theta: 3 }, { theta: 4 }];
  click(); await tick();
  assert.strictEqual(runs.length, 4);
  assert.ok(!('partial' in drawn[1]));
  assert.ok(byId('runStatus').textContent.startsWith('Comparison complete. C: Location 4.00 logits, standard error 0.10.'));

  runs.length = 0; limits = null;
  click(); await tick();
  assert.strictEqual(runs.length, 0);
  process.exit(0);
})().catch(e => { console.error(e); process.exit(1); });
""")
        self.assertIn("Object.assign(body, limits)", PM.js_function(self.js, "runSingleSamplePromise"))
        self.assertIn("renderPartialComparison(root, res.partial)", PM.js_function(self.js, "drawCompareResults"))

    def test_active_scoring_asks_before_the_first_call(self):
        self.node(PAGE + r"""
['activeLsl','activeImportJson','activeScoreBtn','activeScoreStatus','activeConfirm','activeConfirmText','activeStopBtn',
 'activeSaveRawReplies','activeSaveRecordBtn','activeRecordMsg']
  .forEach(id => add(id, 'input'));
const drawn = [];
function readLimits() { return { max_seconds: 60 }; }
function collectActiveResponses() { return { t: 'x' }; }
function packReady() { return true; } function reroutedJudges() { return []; }
function syncPackSwitch() {}
function renderActiveScore(r) { drawn.push(r); }
""" + self.extract(*self.ACTIVE) + r"""
const tick = () => new Promise(r => setTimeout(r, 20));
(async () => {
  byId('activeConfirm').hidden = true;
  answers = [{ status: 200, data: { confirm_calls: 60, calls_note: '20 tasks x 3 judges = 60 calls will be made with your key.' } }];
  startActiveScore(); await tick();
  assert.strictEqual(posts.length, 1);
  assert.strictEqual(posts[0][1].max_seconds, 60);
  assert.ok(!('confirmed_calls' in posts[0][1]));
  assert.strictEqual(byId('activeConfirm').hidden, false);
  assert.ok(byId('activeConfirmText').textContent.startsWith('20 tasks x 3 judges = 60 calls'));
  const report = { live_run: { note: 'You stopped the scoring.' } };
  answers = [{ status: 200, data: { job: 'job-1' } }, { status: 200, data: { status: 'canceled', report: report, run_id: 'a-run' } }];
  confirmActiveScore(); await tick();
  assert.strictEqual(posts[1][1].confirmed_calls, 60);
  assert.strictEqual(byId('activeConfirm').hidden, true);
  assert.deepStrictEqual(drawn, [report]);
  assert.strictEqual(byId('activeStopBtn').hidden, true);
  assert.strictEqual(byId('activeSaveRecordBtn').hidden, false);
  assert.strictEqual(S.activeRunId, 'a-run');
  assert.ok(byId('activeScoreStatus').textContent.includes('You stopped the scoring.'));
  process.exit(0);
})().catch(e => { console.error(e); process.exit(1); });
""")
        self.assertIn('byId("activeConfirmBtn").addEventListener("click", confirmActiveScore);', self.js)
        # A handler given as a bare function would get the click event as its first argument.
        self.assertIn('byId("activeScoreBtn").addEventListener("click", function () { startActiveScore(); });', self.js)

    ACTIVE = ("holdButton", "activeBusy", "offerActiveRecord", "activeRequest", "activeRequestKey", "startActiveScore", "confirmActiveScore",
              "postActiveScore", "pollActiveScore", "askAgain", "sayChanged")
    ACTIVE_PAGE = r"""
['activeLsl','activeImportJson','activeScoreBtn','activeScoreStatus','activeConfirm','activeConfirmText','activeStopBtn',
 'activeSaveRawReplies','activeSaveRecordBtn','activeRecordMsg']
  .forEach(id => add(id, 'input'));
let responses = { t: 'OLD TEXT' }, limits = { max_seconds: 3600 }, routes = [];
const drawn = [];
function readLimits() { return limits; }
function collectActiveResponses() { return Object.assign({}, responses); }
function packReady() { return true; } function reroutedJudges() { return routes; }
let looked = 0;
function loadRuns() { looked += 1; }
function syncPackSwitch() {}
function renderActiveScore(r) { drawn.push(r); }
const tick = ms => new Promise(r => setTimeout(r, ms || 20));
const scorePosts = () => posts.filter(p => p[0] === '/api/active/score').map(p => p[1]);
const ask = calls => ({ status: 200, data: { confirm_calls: calls, calls_note: calls + ' calls will be made.' } });
"""

    def test_a_change_after_the_call_count_is_counted_and_asked_about_again(self):
        self.node(PAGE + self.ACTIVE_PAGE + self.extract(*self.ACTIVE) + r"""
const changes = {
  text: () => { responses = { t: 'NEW TEXT' }; },
  limit: () => { limits = { max_seconds: 1 }; },
  'limit off': () => { limits = {}; },
  import: () => { byId('activeImportJson').value = '{"t": "z"}'; },
  lsl: () => { byId('activeLsl').value = '1.5'; },
  level: () => { S.level = 'L11'; },
  'raw replies': () => { byId('activeSaveRawReplies').checked = true; },
  pack: () => { S.activePackId = 'another-pack'; },
  routes: () => { routes = [{ judge: 'a', model: 'm' }]; }
};
(async () => {
  for (const name of Object.keys(changes)) {
    posts.length = 0;
    answers = [ask(3)];
    startActiveScore(); await tick();
    changes[name]();
    answers = [ask(4)];
    confirmActiveScore(); await tick();
    let sent = scorePosts();
    assert.strictEqual(sent.length, 2, name);
    assert.ok(!('confirmed_calls' in sent[1]), name);
    assert.strictEqual(byId('activeConfirm').hidden, false, name);
    assert.ok(byId('activeConfirmText').textContent.startsWith('The page changed after the calls were counted'), name);
    assert.ok(byId('activeConfirmText').textContent.includes('4 calls will be made.'), name);
    // With nothing changed since the second count, the calls are made, and for the page as it stands.
    answers = [{ status: 200, data: { job: 'j' } }, { status: 200, data: { status: 'done', report: { live_run: {} } } }];
    confirmActiveScore(); await tick();
    sent = scorePosts();
    assert.strictEqual(sent.length, 3, name);
    assert.deepStrictEqual(sent[2], Object.assign({}, sent[1], { confirmed_calls: 4 }), name);
  }
  assert.strictEqual(scorePosts()[2].responses.t, 'NEW TEXT');

  // A limit that cannot be used stops the start; no request goes out.
  answers = [ask(3)];
  startActiveScore(); await tick();
  posts.length = 0; limits = null;
  confirmActiveScore(); await tick();
  assert.strictEqual(posts.length, 0);
  assert.strictEqual(byId('activeConfirm').hidden, true);
  assert.strictEqual(byId('activeScoreStatus').textContent, 'Correct the limits for live scoring first.');
  process.exit(0);
})().catch(e => { console.error(e); process.exit(1); });
""")

    def test_a_failed_status_reply_keeps_the_run_and_its_stop_button(self):
        self.node(PAGE + self.ACTIVE_PAGE + self.extract(*self.ACTIVE) + r"""
const realTimeout = setTimeout;
setTimeout = (fn, ms) => realTimeout(fn, ms === 20 ? 20 : 1);
const polls = () => posts.filter(p => p[0].startsWith('/api/status')).length;
// Waits for the polls, up to 5 seconds on a busy computer, and then once more so that a poll too many is seen.
const untilPolls = async n => {
  const end = Date.now() + 5000;
  while (polls() < n && Date.now() < end) { await tick(); }
  await tick();
};
const running = { status: 200, data: { status: 'running', calls_made: 1, calls_planned: 3, reads_ok: 1 } };
const failed = { status: 500, data: {} }, unread = { status: 200, data: null };
(async () => {
  // One 500, then an unreadable reply, then a running status: the run goes on.
  let open = null;
  const plain = call;
  call = (method, url, body) => {
    if (url.startsWith('/api/status') && !answers.length) { posts.push([url, body]); return new Promise(r => { open = r; }); }
    return plain(method, url, body);
  };
  answers = [failed, unread, running];
  S.activeJob = 'job-1'; activeBusy(true);
  pollActiveScore('job-1'); await untilPolls(4);
  assert.strictEqual(polls(), 4);
  assert.strictEqual(S.activeJob, 'job-1');
  assert.strictEqual(byId('activeStopBtn').hidden, false);
  assert.strictEqual(byId('activeScoreBtn').disabled, true);
  const report = { live_run: { note: 'n' } };
  open({ status: 200, data: { status: 'done', report: report } }); await tick();
  assert.deepStrictEqual(drawn, [report]);
  assert.strictEqual(byId('activeStopBtn').hidden, true);

  // More failed replies do not end the wait: the page keeps the job and Stop, and says how to end the run.
  posts.length = 0;
  answers = [failed, failed, failed, failed, failed, failed, failed];
  S.activeJob = 'job-2'; activeBusy(true);
  pollActiveScore('job-2'); await untilPolls(8);
  assert.strictEqual(polls(), 8);
  assert.strictEqual(S.activeJob, 'job-2');
  assert.strictEqual(byId('activeStopBtn').hidden, false);
  assert.strictEqual(byId('activeScoreBtn').disabled, true);
  assert.ok(byId('activeScoreStatus').textContent.includes('its calls are still made'));
  assert.ok(byId('activeScoreStatus').textContent.includes('stop the app to end the run now'));
  open({ status: 200, data: { status: 'failed', error: 'The scoring failed.' } }); await tick();
  assert.strictEqual(S.activeJob, null);
  assert.strictEqual(byId('activeScoreBtn').disabled, false);
  assert.strictEqual(byId('activeScoreStatus').textContent, 'The scoring failed.');

  // A refusal is an answer, so it is not asked again.
  posts.length = 0;
  answers = [{ status: 404, data: { error: { message: 'unknown job' } } }];
  S.activeJob = 'job-3'; activeBusy(true);
  pollActiveScore('job-3'); await tick();
  assert.strictEqual(polls(), 1);
  assert.strictEqual(looked, 1, 'the journals of unfinished runs are offered');
  assert.strictEqual(byId('activeScoreStatus').textContent, 'unknown job');
  process.exit(0);
})().catch(e => { console.error(e); process.exit(1); });
""")


# Keep only the tests named in this class body, so the performer tests do not run twice.
for _name in dir(PM.TestPerformerMeasureUi):
    if _name.startswith("test") and _name not in vars(TestPage):
        setattr(TestPage, _name, None)


if __name__ == "__main__":
    unittest.main()
