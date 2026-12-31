# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""A UI run survives failure (RT-G-03): the local journal, the partial report, the job list and the polling page.
Stub transports only; no network call and no live judge."""
import json
import os
import stat
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_live_failover as LF  # noqa: E402
import test_performer_measure_ui as PM  # noqa: E402
import test_stub  # noqa: E402
from aim.deploy import run_journal as RJ  # noqa: E402
from aimui import labels  # noqa: E402
from aimui.adapter import MockProvider, VeniceProvider  # noqa: E402
from aimui.keystore import KeyHolder  # noqa: E402
from aimui.panel import resolve_calibrated_panel  # noqa: E402
from aimui.runner import JobManager  # noqa: E402
from aimui.server import App  # noqa: E402

UI = Path(__file__).resolve().parent.parent
FOLDER = "~/.aim-deploy/runs"


class Fault:
    """A stub transport: good replies, then one HTTP status. It can hold a call open until it is released."""

    def __init__(self, good, status=401, hold_at=None):
        self.good, self.status, self.hold_at, self.calls = good, status, hold_at, 0
        self.held, self.release = threading.Event(), threading.Event()

    def __call__(self, url, headers, body, timeout):
        self.calls += 1
        if self.calls == self.hold_at:
            self.held.set()
            self.release.wait(20)
        if self.calls > self.good:
            return self.status, b"{}", {}
        model = json.loads(body.decode("utf-8"))["model"]
        if url.endswith("/decisions"):
            payload = {"model": model, "answers": {"q1": {"choice": "MHC order 10"}}}
        else:
            payload = {"model": model, "choices": [{"message": {"content": "STAGE: 10"}}]}
        return 200, json.dumps(payload).encode("utf-8"), {}


class Case(unittest.TestCase):
    def setUp(self):
        held = tempfile.TemporaryDirectory()
        self.addCleanup(held.cleanup)
        self.folder = Path(held.name) / "runs"
        patch = mock.patch.dict(os.environ, {"AIM_RUNS_DIR": str(self.folder)})
        patch.start()
        self.addCleanup(patch.stop)

    def app(self, transport):
        holder = KeyHolder(environ={})
        holder.set_session_key(LF.FAKE_KEY)
        lv = test_stub.Live(App(provider=VeniceProvider(transport=transport), keyholder=holder, environ={}))
        self.addCleanup(lv.close)
        return lv

    def start(self, lv, **over):
        body = {"level": "L10", "text": LF.SAMPLE, "reads": 30, "certainty": "99%", "pack": LF.PACK}
        body.update(over)
        st, run = lv.j("POST", "/api/run", body)
        self.assertEqual(st, 200, run)
        return run["job"]

    def journals(self):
        return sorted(self.folder.glob("*.journal.jsonl")) if self.folder.exists() else []

    def cut(self, path):
        """What a killed process leaves behind: no closing line, and half of the line that was being written."""
        lines = path.read_bytes().splitlines(keepends=True)
        self.assertEqual(json.loads(lines[-1])["event"], "stopped")
        path.write_bytes(b"".join(lines[:-1]) + b'{"seq": 9')


class TestPartialReport(Case):
    def assert_partial(self, snap, reads, reason):
        report = snap["report"]
        self.assertIsNotNone(report, snap["error"])
        self.assertEqual((snap["reads_ok"], report["reads"]["ok"]), (reads, reads))
        self.assertEqual(report["result_label"], "Partial result")
        self.assertIs(report["partial"], True)
        self.assertEqual(report["adaptive_stop"]["stop_reason"], reason)
        self.assertTrue(report["adaptive_stop"]["note"].startswith("Partial result. "))
        doc = report["score"]["document"]
        self.assertTrue(doc["scored"], doc)
        last = [row for row in snap["iterations"] if row["ok"]][-1]
        self.assertAlmostEqual(doc["location"], last["theta"], places=9)
        self.assertAlmostEqual(doc["se"], last["se"], places=9)
        for kind in ("text", "markdown", "html"):
            self.assertIn("Partial result. ", report["exports"][kind])
            self.assertIn("Stop reason: %s" % reason, report["exports"][kind])
        self.assertIs(json.loads(report["exports"]["json"])["partial"], True)

    def test_four_good_reads_then_401_fail_with_a_partial_report(self):
        for certainty in ("99%", None):
            with self.subTest(certainty=certainty):
                lv = self.app(Fault(4))
                snap = lv.wait(self.start(lv, certainty=certainty), limit=20000)
                self.assertEqual(snap["status"], "failed")
                self.assertIn("API key", snap["error"])
                self.assert_partial(snap, 4, "RUN_FAILED")
                self.assertIn(snap["error"], snap["report"]["adaptive_stop"]["note"])

    def test_every_mode_keeps_the_reads_of_a_failed_or_canceled_run(self):
        class ThenCancel(LF.OutageAfter):
            def complete(self, **kw):
                if len(self.calls) + 1 == self.good:
                    self.job.cancel_event.set()
                return super().complete(**kw)

        for name, extra in LF.RUN_MODES.items():
            for status, reason, provider in (("failed", "RUN_FAILED", LF.OutageAfter(4, codes=("HTTP_401",))),
                                             ("canceled", "CANCELED", ThenCancel(4))):
                with self.subTest(mode=name, status=status):
                    manager, job = LF.make_job(provider, reads=12, **extra)
                    provider.job = job
                    manager._run(job, LF.SAMPLE)
                    self.assertEqual(job.status, status, job.error)
                    report = job.snapshot()["report"]
                    self.assertEqual((report["partial"], report["reads"]["ok"]), (True, 4))
                    self.assertEqual(report["adaptive_stop"]["stop_reason"], reason)
                    self.assertTrue(report["score"]["document"]["scored"])

    def test_cancel_after_reads_gives_a_partial_report(self):
        transport = Fault(99, hold_at=6)
        lv = self.app(transport)
        job = self.start(lv)
        self.assertTrue(transport.held.wait(20))
        lv.j("POST", "/api/cancel", {"job": job})
        transport.release.set()
        snap = lv.wait(job, limit=20000)
        self.assertEqual((snap["status"], snap["error"]), ("canceled", None))
        self.assert_partial(snap, 6, "CANCELED")

    def test_no_usable_read_means_no_report_and_no_location(self):
        lv = self.app(Fault(0))
        snap = lv.wait(self.start(lv), limit=20000)
        self.assertEqual((snap["status"], snap["reads_ok"], snap["report"]), ("failed", 0, None))
        self.assertEqual({row["theta"] for row in snap["iterations"]}, {None})

    def test_a_report_that_cannot_be_built_still_ends_a_failed_run(self):
        manager, job = LF.make_job(LF.OutageAfter(4, codes=("HTTP_401",)), reads=12)
        with mock.patch("aimui.runner.build_report", side_effect=RuntimeError("broken")):
            manager._run(job, LF.SAMPLE)
        self.assertEqual((job.status, job.report), ("failed", None))
        self.assertIn("API key", job.error)


class TestJournal(Case):
    def test_the_journal_holds_every_call_and_no_key_and_no_text(self):
        lv = self.app(Fault(4))
        snap = lv.wait(self.start(lv), limit=20000)
        (path,) = self.journals()
        self.assertEqual(snap["journal"], {"file": path.name, "problem": None})
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual([p.name for p in self.folder.iterdir()], [path.name])
        raw = path.read_text(encoding="utf-8")
        self.assertNotIn(LF.FAKE_KEY, raw)
        self.assertNotIn("work sample describing", raw)
        self.assertNotIn(str(Path.home()), raw)
        found = RJ.read_journal(path)
        self.assertEqual(found["header"]["text_sha256"], RJ.texts_sha256([LF.SAMPLE]))
        self.assertEqual([(row["identity"], row["category"], row["error_code"]) for row in found["attempts"]],
                         [(row["judge"], row["rating"], row["error_code"]) for row in snap["iterations"]])
        self.assertEqual([row["error_code"] for row in found["attempts"]], [None] * 4 + ["HTTP_401"] * 2)
        self.assertEqual({k: found["stopped"][k] for k in ("stop_reason", "partial", "reads_ok", "reads_failed")},
                         {"stop_reason": "RUN_FAILED", "partial": True, "reads_ok": 4, "reads_failed": 2})

    def test_each_call_is_on_disk_before_the_next_one_is_made(self):
        transport = Fault(99, hold_at=4)
        lv = self.app(transport)
        job = self.start(lv)
        self.assertTrue(transport.held.wait(20))
        (path,) = self.journals()
        self.assertEqual(len(RJ.read_journal(path)["attempts"]), 3)
        lv.j("POST", "/api/cancel", {"job": job})
        transport.release.set()
        lv.wait(job)

    def test_the_text_is_kept_only_when_asked_and_in_its_own_file(self):
        for value in (False, "true", 1, None):
            lv = self.app(Fault(1))
            lv.wait(self.start(lv, journal_text=value))
            self.assertEqual([p for p in self.folder.iterdir() if p.name.endswith(".text.json")], [], value)
        lv = self.app(Fault(1))
        snap = lv.wait(self.start(lv, journal_text=True))
        (kept,) = [p for p in self.folder.iterdir() if p.name.endswith(".text.json")]
        self.assertEqual(json.loads(kept.read_text(encoding="utf-8")), {"texts": [LF.SAMPLE]})
        self.assertEqual(stat.S_IMODE(kept.stat().st_mode), 0o600)
        self.assertEqual(kept.name.split(".")[0], snap["journal"]["file"].split(".")[0])
        self.assertNotIn("work sample describing", (self.folder / snap["journal"]["file"]).read_text(encoding="utf-8"))

    def test_a_mock_run_writes_no_journal(self):
        lv = test_stub.Live(App(provider=MockProvider(), environ={}))
        self.addCleanup(lv.close)
        lv.j("POST", "/api/key", {"key": test_stub.SENTINEL})
        st, run = lv.j("POST", "/api/run", test_stub.good_run(reads=3))
        self.assertIsNone(lv.wait(run["job"])["journal"])
        self.assertFalse(self.folder.exists())

    def test_a_folder_that_cannot_be_used_is_named_and_the_run_goes_on(self):
        self.folder.write_text("a file, not a folder", encoding="utf-8")
        lv = self.app(Fault(4))
        snap = lv.wait(self.start(lv), limit=20000)
        self.assertEqual(snap["reads_ok"], 4)
        self.assertIsNone(snap["journal"]["file"])
        self.assertIn("no complete local journal", snap["journal"]["problem"])
        self.assertIsNotNone(snap["report"])

    def test_a_full_disk_during_the_run_is_said_and_the_run_goes_on(self):
        lv = self.app(Fault(4))
        with mock.patch("aim.deploy.run_journal.RunJournal.attempt",
                        side_effect=RJ.JournalError("the journal could not be written")):
            snap = lv.wait(self.start(lv), limit=20000)
        self.assertEqual(snap["reads_ok"], 4)
        self.assertIn("the journal could not be written", snap["journal"]["problem"])

    def test_active_scoring_writes_a_journal_too(self):
        lv = self.app(Fault(3, status=500))
        tasks = [t["task_id"] for t in lv.j("GET", "/api/active-pack")[1]["tasks"]][:2]
        body = {"level": "L10", "responses": {t: "Private answer for " + t + "\nSTAGE: 13" for t in tasks}}
        calls = lv.j("POST", "/api/active/score", body)[1]["confirm_calls"]
        st, run = lv.j("POST", "/api/active/score", dict(body, confirmed_calls=calls))
        snap = lv.wait(run["job"], limit=20000)
        self.assertEqual(snap["reads_ok"], 3)
        (path,) = self.journals()
        raw = path.read_text(encoding="utf-8")
        self.assertNotIn("Private answer", raw)
        self.assertNotIn(LF.FAKE_KEY, raw)
        self.assertEqual(sum(1 for row in RJ.read_journal(path)["attempts"] if row["category"] is not None), 3)
        self.assertEqual(self.app(Fault(0)).j("GET", "/api/jobs")[1]["unfinished"][0]["kind"], "active")
        self.cut(path)
        fresh = self.app(Fault(0))
        st, got = fresh.j("POST", "/api/journal/report", {"journal": path.name})
        self.assertEqual((st, got.get("kind")), (200, "active"), got)
        self.assertEqual((got["report"]["theta_hat"], got["report"]["se"]),
                         (snap["report"]["theta_hat"], snap["report"]["se"]))
        self.assertEqual(len(snap["report"]["text_flags"]), 2)
        for key in ("run_id", "pack", "text_flags", "level_source"):
            self.assertEqual(got["report"][key], snap["report"][key], key)
        self.assertEqual(got["report"]["live_run"]["stop_reason"], "RUN_INTERRUPTED")
        self.assertIn("The app stopped before", got["report"]["live_run"]["note"])


class TestResultFromAJournal(Case):
    def test_a_killed_run_is_offered_and_gives_its_partial_result(self):
        lv = self.app(Fault(4))
        before = lv.wait(self.start(lv), limit=20000)["report"]
        (path,) = self.journals()
        self.cut(path)
        transport = Fault(0)
        fresh = self.app(transport)
        st, listed = fresh.j("GET", "/api/jobs")
        self.assertEqual((st, listed["jobs"]), (200, []))
        (row,) = listed["unfinished"]
        self.assertEqual({k: row[k] for k in ("journal", "kind", "level", "reads_ok", "reads_failed")},
                         {"journal": path.name, "kind": "run", "level": 10, "reads_ok": 4, "reads_failed": 2})
        st, got = fresh.j("POST", "/api/journal/report", {"journal": path.name})
        self.assertEqual((st, got.get("kind")), (200, "run"), got)
        report = got["report"]
        self.assertEqual((report["result_label"], report["partial"]), ("Partial result", True))
        self.assertEqual(report["adaptive_stop"]["stop_reason"], "RUN_INTERRUPTED")
        self.assertIn("The app stopped before the run finished.", report["adaptive_stop"]["note"])
        for name in ("location", "se"):
            self.assertAlmostEqual(report["score"]["document"][name], before["score"]["document"][name], places=9)
        self.assertEqual(report["order"], before["order"])
        self.assertEqual(report["ratings_source"], "live")
        self.assertEqual(transport.calls, 0)
        self.assertEqual(len(self.journals()), 1)

    def test_the_result_from_a_journal_equals_the_result_of_the_run_in_every_mode(self):
        from aimui.journal import result_from_journal, runs_dir
        for name, extra in LF.RUN_MODES.items():
            with self.subTest(mode=name):
                panel = resolve_calibrated_panel(10, LF.PACK)
                args = dict(level="L10", text=LF.SAMPLE, severity=None, reads=12, clamped=False,
                            judges=[row["identity"] for row in panel], live=True, certainty="strict",
                            panel=panel, auto_pool=True, pack_id=LF.PACK)
                args.update(extra)
                args["judge"] = args["judges"][0]
                manager = JobManager(LF.OutageAfter(5, codes=("HTTP_401",)), LF.Keys(), str, runs_dir=runs_dir)
                job = manager.start(**args)
                job.thread.join(60)
                self.assertEqual(job.status, "failed", job.error)
                got = result_from_journal(self.folder, job.journal.name)["report"]
                for key in ("location", "se"):
                    self.assertAlmostEqual(got["score"]["document"][key], job.report["score"]["document"][key],
                                           places=9)
                self.assertEqual(got["order"], job.report["order"])
                for key in ("run_id", "pack", "text_flags", "level_source", "evidence", "scoring_mode"):
                    self.assertEqual(got[key], job.report[key], key)

                def trace(report):
                    return [(r["judge"], r["item_id"], r["sample"], r["rating"], r["theta"], r["se"], r["error_code"])
                            for r in report["iterations"]]
                self.assertEqual(trace(got), trace(job.report))

    def test_a_finished_run_and_a_run_without_a_read_are_not_offered(self):
        lv = self.app(Fault(99))
        self.assertEqual(lv.wait(self.start(lv, reads=2), limit=20000)["status"], "done")
        lv = self.app(Fault(0))
        lv.wait(self.start(lv), limit=20000)
        self.assertEqual(len(self.journals()), 2)
        self.assertEqual(self.app(Fault(0)).j("GET", "/api/jobs")[1]["unfinished"], [])

    def test_only_a_journal_of_this_app_in_the_folder_is_read(self):
        lv = self.app(Fault(4))
        lv.wait(self.start(lv), limit=20000)
        (path,) = self.journals()
        (self.folder.parent / "outside.journal.jsonl").write_bytes(path.read_bytes())
        (self.folder / "broken.journal.jsonl").write_text("not a journal\n", encoding="utf-8")
        for name in ("../outside.journal.jsonl", str(path), "missing.journal.jsonl", "broken.journal.jsonl", "", None, 7):
            st, got = lv.j("POST", "/api/journal/report", {"journal": name})
            self.assertEqual((st, got["error"]["code"]), (404, "JOURNAL_NOT_USABLE"), name)
        self.assertEqual(len(lv.j("GET", "/api/jobs")[1]["unfinished"]), 1)

    def test_a_changed_calibration_pack_is_refused(self):
        lv = self.app(Fault(4))
        lv.wait(self.start(lv), limit=20000)
        (path,) = self.journals()
        raw = path.read_text(encoding="utf-8")
        digest = json.loads(raw.splitlines()[0])["settings"]["pack_manifest_sha256"]
        self.assertRegex(digest, "^[0-9a-f]{64}$")
        path.write_text(raw.replace(digest, "0" * 64), encoding="utf-8")
        st, got = lv.j("POST", "/api/journal/report", {"journal": path.name})
        self.assertEqual((st, got["error"]["code"]), (409, "JOURNAL_PACK_CHANGED"))


class TestJobList(Case):
    def test_the_running_job_is_listed_without_text_or_key(self):
        transport = Fault(99, hold_at=3)
        lv = self.app(transport)
        job = self.start(lv)
        self.assertTrue(transport.held.wait(20))
        st, _headers, raw = lv.req("GET", "/api/jobs")
        self.assertEqual(st, 200)
        listed = json.loads(raw)
        (row,) = listed["jobs"]
        self.assertEqual({k: row[k] for k in ("job", "kind", "status", "live", "calls_made", "reads_ok", "reads_failed")},
                         {"job": job, "kind": "run", "status": "running", "live": True, "calls_made": 2, "reads_ok": 2,
                          "reads_failed": 0})
        self.assertEqual(listed["unfinished"], [], "a run in progress is not an unfinished one")
        self.assertNotIn(b"work sample describing", raw)
        self.assertNotIn(LF.FAKE_KEY.encode(), raw)
        self.assertEqual(lv.j("GET", "/api/jobs", headers={"Host": "other.example"})[0], 403)
        lv.j("POST", "/api/cancel", {"job": job})
        transport.release.set()
        lv.wait(job)
        self.assertEqual(lv.j("GET", "/api/jobs")[1]["jobs"][0]["status"], "canceled")


PAGE = PM.DOM + r"""
const waits = [];
const realSetTimeout = setTimeout;
global.setTimeout = (fn, ms) => { waits.push(ms); return realSetTimeout(fn, 0); };
const tick = () => new Promise(r => realSetTimeout(r, 50));
"""


class TestPage(PM.TestPerformerMeasureUi):
    def test_a_failed_request_answers_with_status_0(self):
        self.node(PAGE + "add('pageMsg');\nlet broken = true;\nconst sessionToken = null;\n" + r"""
const fetch = () => broken ? Promise.reject(new Error('gone')) : Promise.resolve({
  status: 200, headers: { get: () => null }, text: () => Promise.resolve('{"a": 1}') });
""" + self.extract("call") + r"""
(async () => {
  let res = await call('GET', '/api/status');
  assert.strictEqual(res.status, 0);
  assert.strictEqual(res.data, null);
  assert.ok(byId('pageMsg').textContent.startsWith('This page cannot reach the app.'));
  broken = false;
  res = await call('GET', '/api/status');
  assert.deepStrictEqual(res.data, { a: 1 });
  assert.strictEqual(byId('pageMsg').textContent, '', 'the sentence goes when the app answers again');
  process.exit(0);
})().catch(e => { console.error(e); process.exit(1); });
""")

    def test_polling_asks_again_with_longer_waits_and_says_reconnecting(self):
        self.node(PAGE + r"""
const S = { job: 'job-1', live: true, cfg: { refusals: {} } };
['runMsg', 'runBtn', 'cancelBtn', 'progress', 'progressText', 'journalStatus', 'runStatus',
 'saveEndedRunRecord'].forEach(id => add(id));
const said = [];
const lost = { status: 0, data: null };
const report = { partial: true };
const answers = [lost, lost, { status: 503, data: null }, lost, lost, lost, lost,
  { status: 200, data: { status: 'failed', reads_ok: 4, calls_made: 6, error: 'The key was refused.', report: report } }];
const asked = [];
function call(method, path) { asked.push(path); said.push(byId('runMsg').textContent); return Promise.resolve(answers.shift()); }
function setRunStopState() {} function renderLiveTrace() {} function moveFocus() {} function hasAnyLiveKey() { return true; }
function message() { return 'gave up'; }
const went = []; function go(n) { went.push(n); }
const news = []; function measurementNews(rep) { news.push(rep); }
""" + self.extract("sayChanged", "askAgain", "poll") + r"""
(async () => {
  poll(); await tick(); await tick();
  assert.strictEqual(answers.length, 0);
  assert.ok(asked.every(p => p === '/api/status?job=job-1'));
  assert.ok(said[1].startsWith('Reconnecting'), said[1]);
  assert.ok(waits[1] > waits[0] && waits[2] > waits[1], String(waits));
  assert.ok(Math.max(...waits) <= 5000);
  assert.strictEqual(S.report, report, 'the partial result of a failed run is shown');
  assert.deepStrictEqual(went, [4]);
  assert.deepStrictEqual(news, [report], 'the partial result is announced once, and never as no location');
  assert.strictEqual(byId('runStatus').textContent, '');
  assert.strictEqual(byId('runMsg').textContent, 'The key was refused.');
  process.exit(0);
})().catch(e => { console.error(e); process.exit(1); });
""")

    def test_every_status_poll_of_the_page_uses_the_retry(self):
        self.assertEqual(self.js.count('"/api/status?job="'), 3)
        self.assertEqual(self.js.count('askAgain("/api/status?job="'), 3)
        self.assertNotIn("new Promise(function () {})", self.js)

    def test_the_page_follows_a_running_job_after_a_reload(self):
        load = self.js[self.js.index('  call("GET", "/api/config").then(function (res) {\n    if (!res.data)'):]
        self.assertIn("loadRuns();", load)
        self.assertIn('askAgain("/api/jobs"', self.extract("loadRuns"))
        self.node(PAGE + r"""
['unfinishedRuns', 'unfinishedRunList', 'runBtn', 'cancelBtn', 'progressBox'].forEach(id => add(id));
const S = { live: true, scaleMode: 'passive' };
const done = [];
let answer;
function askAgain() { return Promise.resolve({ status: 200, data: answer }); }
function setView(v) { done.push('view ' + v); } function setMeasureMode(m) { done.push('mode ' + m); }
function setScaleMode(m) { done.push('scale ' + m); } function go(n) { done.push('go ' + n); }
function setRunStopState(on) { done.push('stop ' + on); } function stopPolling() {} function poll() { done.push('poll ' + S.job); }
function activeBusy(on) { done.push('busy ' + on); } function pollActiveScore(job) { done.push('active ' + job); }
""" + self.extract("loadRuns", "followRun", "drawUnfinishedRuns") + r"""
(async () => {
  answer = { jobs: [{ job: 'job-1', kind: 'run', status: 'done', live: true }, { job: 'job-2', kind: 'run', status: 'running', live: true, certainty: 'full' }], unfinished: [] };
  loadRuns(); await tick();
  assert.deepStrictEqual(done.splice(0), ['mode standard', 'go 3', 'stop true', 'poll job-2']);
  assert.strictEqual(S.activeCertainty, 'full');
  assert.strictEqual(byId('runBtn').disabled, true);
  assert.strictEqual(byId('unfinishedRuns').hidden, true);
  answer = { jobs: [{ job: 'job-3', kind: 'active', status: 'running', live: true }], unfinished: [
    { journal: 'a.journal.jsonl', kind: 'run', started_utc: '2026-12-31T10:15:00Z', level: 10, reads_ok: 4, reads_failed: 2 }] };
  loadRuns(); await tick();
  assert.deepStrictEqual(done.splice(0), ['mode standard', 'go 2', 'scale active', 'busy true', 'active job-3']);
  assert.strictEqual(byId('unfinishedRuns').hidden, false);
  const words = byId('unfinishedRunList').textContent;
  assert.ok(words.includes('2026-12-31 10:15 UTC') && words.includes('4 usable') && words.includes('Show partial result'), words);
  process.exit(0);
})().catch(e => { console.error(e); process.exit(1); });
""")

    def test_the_stop_strip_names_a_canceled_and_a_failed_run_as_partial(self):
        def shown(reason):
            stop = {"stop_reason": reason, "calls_made": 6, "headline": "Partial result. X.",
                    "note": "Partial result. X. This location uses 4 reads, so its range is wider."}
            return json.dumps({"adaptive_stop": stop, "stopping_rules": {}, "reads": {"ok": 4, "requested": 30}})
        self.node("const assert = require('assert');\n"
                  + self.extract("ciSpec", "fmtMoney", "fmtSeconds", "stopOutcome") + r"""
const canceled = stopOutcome(%s, null), failed = stopOutcome(%s, null);
[canceled, failed].forEach(o => { assert.strictEqual(o.headline, 'Partial result. X.'); assert.strictEqual(o.tone, 'warn'); });
assert.ok(canceled.pills.some(p => p.label === 'User'));
assert.ok(!failed.pills.some(p => p.label === 'User'));
""" % (shown("CANCELED"), shown("RUN_FAILED")))


class TestPrivacyWords(unittest.TestCase):
    def test_the_page_the_labels_and_the_readme_name_the_local_file(self):
        note = labels.LABELS["journal_note"]
        for words in (FOLDER, "AIM_RUNS_DIR", "sha256", "never holds your key", "only if you ask", "mock run writes no"):
            self.assertIn(words, note)
        html = (UI / "static" / "index.html").read_text(encoding="utf-8")
        self.assertGreaterEqual(html.count('data-label="journal_note"'), 3)
        privacy = html[html.index('id="helpPanelPrivacy"'):html.index('id="helpPanelReadingList"')]
        self.assertIn('data-label="journal_note"', privacy)
        self.assertIn('<input id="journalText" type="checkbox">', html)
        readme = (UI / "README.md").read_text(encoding="utf-8")
        section = readme[readme.index("## Run journal"):]
        for words in (FOLDER, "AIM_RUNS_DIR", "never the key", "sha256"):
            self.assertIn(words, section)
        self.assertNotIn("Nothing here writes a file", (UI / "aimui" / "server.py").read_text(encoding="utf-8"))
        js = (UI / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn('if (S.live && byId("journalText").checked) { body.journal_text = true; }', js)


# Keep only the tests named in this class body, so the performer tests do not run twice.
for _name in dir(PM.TestPerformerMeasureUi):
    if _name.startswith("test") and _name not in vars(TestPage):
        setattr(TestPage, _name, None)


if __name__ == "__main__":
    unittest.main()
