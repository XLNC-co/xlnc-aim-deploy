# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline regression tests for live judge failover and measurement controls."""
import os as _os_packs
import tempfile as _tempfile_packs
_AIM_PACKS_EMPTY = _tempfile_packs.mkdtemp(prefix="aim-packs-empty-")
import atexit as _atexit_packs
import shutil as _shutil_packs
_atexit_packs.register(_shutil_packs.rmtree, _AIM_PACKS_EMPTY, True)
_os_packs.environ["AIM_PACKS_DIR"] = _AIM_PACKS_EMPTY
import email.message
import http.client
import io
import json
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
from html.parser import HTMLParser
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
TREE = ROOT.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(TREE))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_stub  # noqa: E402
from aimui.adapter import ProviderError, VeniceProvider  # noqa: E402
from aimui.keystore import KeyHolder  # noqa: E402
from aimui.panel import pack_calibrated_summary, resolve_calibrated_panel  # noqa: E402
from aimui.runner import Job, JobManager, attempts_cap_for  # noqa: E402
from aimui.seats import SeatPipe  # noqa: E402
from aimui.server import App  # noqa: E402

FIRST = resolve_calibrated_panel(10, "cal_2027_01_b9offset_only_r5")[0]["identity"]
PACK = "cal_2027_01_b9offset_only_r5"
OTHER_PACK = "cal_2027_01_b9offset_only_r4"
NO_RHO_PACK = "cal_2027_01_l8l12"
FAKE_KEY = "".join(["ui-", "fake-", "key-", "2100"])
SAMPLE = ("A work sample describing the decision and the reasons for it. " * 130)[:7584]


class Keys:
    def get(self):
        return FAKE_KEY


class Scripted:
    def __init__(self, fail=None, always=False):
        self.fail = fail
        self.always = always
        self.calls = []

    def complete(self, **kw):
        judge = kw["judge"]
        self.calls.append(judge)
        if self.always or (self.fail is not None and judge == FIRST):
            if isinstance(self.fail, BaseException):
                raise self.fail
            return self.fail
        return "4"


def make_job(provider, reads=3, timeout=5.0, **extra):
    panel = resolve_calibrated_panel(10, PACK)
    judges = [row["identity"] for row in panel]
    manager = JobManager(provider, Keys(), lambda value: str(value).replace(FAKE_KEY, "[redacted]"),
                         call_timeout=timeout)
    args = dict(judges=judges, live=True, certainty="strict", panel=panel, auto_pool=True,
                pack_id=PACK, texts=[SAMPLE])
    args.update(extra)
    job = Job("test-job", "L10", args["judges"][0], len(SAMPLE), None, reads, False, **args)
    return manager, job


def ranked_level_ten(manager, job):
    rows = manager._queryable_at(job, 10)
    return sorted(rows, key=lambda row: -row["mcpk"] if isinstance(row.get("mcpk"), (int, float)) else float("inf"))


class TestLiveFailover(unittest.TestCase):
    def assert_failed_over(self, manager, job, provider):
        snap = job.snapshot()
        self.assertEqual(snap["status"], "done", snap)
        self.assertIsNotNone(snap["report"])
        self.assertEqual(provider.calls[0], FIRST)
        expected = [row["identity"] for row in ranked_level_ten(manager, job) if row["identity"] != FIRST][0]
        self.assertEqual(provider.calls[1], expected)
        self.assertEqual(provider.calls.count(FIRST), 1)
        first = snap["iterations"][0]
        self.assertFalse(first["ok"])
        self.assertIsNone(first["rating"])
        self.assertEqual(first["step"], 1)
        self.assertEqual(snap["calls_failed"], 1)
        self.assertEqual(snap["reads_ok"], snap["calls_made"] - 1)
        self.assertGreaterEqual(snap["reads_ok"], 1)
        self.assertEqual(len(snap["iterations"]), snap["calls_made"])
        self.assertNotIn(FIRST, [row["judge"] for row in job.item_reads])
        self.assertNotIn(FAKE_KEY, json.dumps(snap))

    def test_first_judge_errors_fail_over_by_mcpk(self):
        failures = [
            RuntimeError("unexpected " + FAKE_KEY),
            TimeoutError("timed out"),
            ConnectionResetError("reset"),
            ProviderError("server error", code="HTTP_500"),
            ProviderError("bad request", code="HTTP_400"),
            ProviderError("model error", code="MODEL_REMAP"),
            json.JSONDecodeError("bad", "{", 0),
            "{not json",
            None,
            {"unexpected": "object"},
            TypeError("bad payload"),
            NotImplementedError(),
        ]
        for failure in failures:
            with self.subTest(failure=repr(failure)):
                provider = Scripted(fail=failure)
                if failure is None:
                    original = provider.complete

                    def complete(original=original, **kw):
                        result = original(**kw)
                        return None if kw["judge"] == FIRST else result
                    provider.complete = complete
                manager, job = make_job(provider)
                manager._run(job, SAMPLE)
                self.assert_failed_over(manager, job, provider)

    def test_single_access_refusal_fails_over(self):
        for code in ("HTTP_401", "HTTP_403"):
            with self.subTest(code=code):
                provider = Scripted(fail=ProviderError("refused", code=code))
                manager, job = make_job(provider)
                manager._run(job, SAMPLE)
                self.assert_failed_over(manager, job, provider)

    def test_repeated_access_refusal_stops_with_diagnostic(self):
        for code in ("HTTP_401", "HTTP_403"):
            with self.subTest(code=code):
                provider = Scripted(fail=ProviderError("refused", code=code), always=True)
                manager, job = make_job(provider)
                manager._run(job, SAMPLE)
                self.assertEqual(job.status, "failed")
                self.assertEqual(job.calls_made, 2)
                self.assertEqual(job.reads_ok, 0)
                self.assertEqual(len(job.iterations), 2)
                self.assertIn("API key", job.error)

    def test_all_judges_failing_stops_within_attempt_cap(self):
        provider = Scripted(fail=ProviderError("down", code="HTTP_500"), always=True)
        manager, job = make_job(provider, reads=20)
        manager._run(job, SAMPLE)
        self.assertEqual(job.status, "failed")
        self.assertEqual(job.reads_ok, 0)
        self.assertLessEqual(job.calls_made, attempts_cap_for(20))
        self.assertEqual(len(provider.calls), len(set(provider.calls)))
        self.assertTrue(job.error)
        self.assertIn("No available calibrated judge", job.error)

        provider = Scripted(fail=ProviderError("down", code="HTTP_500"), always=True)
        manager, job = make_job(provider, reads=1)
        manager._run(job, SAMPLE)
        self.assertEqual(job.calls_made, attempts_cap_for(1))
        self.assertIn("attempt limit", job.error)

    def test_cancel_stops_before_failover(self):
        provider = Scripted(fail=RuntimeError("down"))
        manager, job = make_job(provider)
        original = provider.complete

        def complete(**kw):
            job.cancel_event.set()
            return original(**kw)

        provider.complete = complete
        manager._run(job, SAMPLE)
        self.assertEqual(job.status, "canceled")
        self.assertEqual(provider.calls, [FIRST])

    def test_scoring_error_on_one_read_is_recorded_and_fails_over(self):
        provider = Scripted()
        manager, job = make_job(provider)
        original = manager._score_bits
        state = {"raised": False}

        def score(j):
            if j.item_reads and not state["raised"] and j.item_reads[-1]["judge"] == FIRST:
                state["raised"] = True
                raise ValueError("cannot score this read")
            return original(j)

        with mock.patch.object(manager, "_score_bits", side_effect=score):
            manager._run(job, SAMPLE)
        self.assert_failed_over(manager, job, provider)
        self.assertEqual(job.iterations[0]["error_code"], "SCORING_ERROR")

    def test_unexpected_local_error_has_diagnostic(self):
        manager, job = make_job(Scripted())
        with mock.patch("aimui.runner.build_report", side_effect=RuntimeError("broken")):
            manager._run(job, SAMPLE)
        self.assertEqual(job.status, "failed")
        self.assertIn("RuntimeError", job.error)
        self.assertIn("usable read", job.error)

    def test_targeted_and_fixed_runs_fail_over(self):
        for extra in ({"has_target": True}, {"certainty": None}):
            with self.subTest(extra=extra):
                provider = Scripted(fail=RuntimeError("down"))
                manager, job = make_job(provider, reads=6, **extra)
                manager._run(job, SAMPLE)
                self.assertEqual(job.status, "done", job.snapshot())
                self.assertEqual(provider.calls[0], FIRST)
                self.assertEqual(provider.calls.count(FIRST), 1)
                self.assertEqual(job.calls_failed, 1)
                self.assertGreater(job.reads_ok, 0)

    def test_single_selected_live_judge_fails_over(self):
        provider = Scripted(fail=RuntimeError("down"))
        manager, job = make_job(provider, reads=2, judges=[FIRST], auto_pool=False)
        manager._run(job, SAMPLE)
        self.assertEqual(job.status, "done", job.snapshot())
        self.assertEqual(provider.calls[0], FIRST)
        self.assertNotEqual(provider.calls[1], FIRST)
        self.assertGreater(job.reads_ok, 0)


class TestLiveFailoverHttp(unittest.TestCase):
    def run_transport(self, failure):
        from aim.deploy.live.rating import load_pack_manifest, load_routes, model_id_for
        _pid, manifest, _index = load_pack_manifest(PACK)
        routes = load_routes(manifest)
        first_model = model_id_for(FIRST, routes)
        calls = []

        def transport(url, headers, body, timeout):
            model = json.loads(body.decode("utf-8"))["model"]
            calls.append(model)
            if model == first_model:
                if isinstance(failure, int):
                    return failure, b"{}", {}
                if isinstance(failure, BaseException):
                    raise failure
                return 200, failure, {}
            if url.endswith("/decisions"):
                payload = {"model": model, "answers": {"q1": {"choice": "MHC order 10"}}}
            else:
                payload = {"model": model, "choices": [{"message": {"content": "STAGE: 10"}}]}
            return 200, json.dumps(payload).encode("utf-8"), {}

        holder = KeyHolder(environ={})
        holder.set_session_key(FAKE_KEY)
        app = App(provider=VeniceProvider(transport=transport), keyholder=holder, environ={})
        lv = test_stub.Live(app)
        self.addCleanup(lv.close)
        st, run = lv.j("POST", "/api/run", {
            "level": "L10", "text": SAMPLE, "reads": 3, "certainty": "99%", "pack": PACK,
        })
        self.assertEqual(st, 200, run)
        return lv.wait(run["job"]), calls, first_model

    def test_http_and_malformed_replies_complete_through_api(self):
        malformed_model = json.dumps({"model": "another-model", "choices": []}).encode("utf-8")
        for failure in (500, 400, b"{bad json", b"[]", malformed_model,
                        ConnectionResetError("reset"), TimeoutError("timed out")):
            with self.subTest(failure=repr(failure)):
                snap, calls, first_model = self.run_transport(failure)
                self.assertEqual(snap["status"], "done", snap)
                self.assertEqual(calls[0], first_model)
                self.assertEqual(snap["iterations"][0]["judge"], FIRST)
                self.assertFalse(snap["iterations"][0]["ok"])
                self.assertEqual(snap["iterations"][1]["judge"], resolve_calibrated_panel(10, PACK)[1]["identity"])
                self.assertEqual(snap["calls_failed"], 1)
                self.assertEqual(snap["reads_ok"], snap["calls_made"] - 1)
                self.assertIsNotNone(snap["report"])
                self.assertNotIn(FAKE_KEY, json.dumps(snap))


NO_CREDIT = ("Your provider account is out of credit or over its spending limit. "
             "Add credit with the provider, then run again.")


class CreditRunsOut:
    """Good reads, then HTTP 402 on every later call."""

    def __init__(self, good):
        self.good = good
        self.calls = []
        self.refused = 0

    def complete(self, **kw):
        self.calls.append(kw["judge"])
        if len(self.calls) <= self.good:
            return "4"
        self.refused += 1
        raise ProviderError("The live call was refused with status 402.", code="HTTP_402")


class TestOutOfCredit(unittest.TestCase):
    """The first HTTP 402 is about the account, so no other judge is called (RT-G-11)."""

    def run_http(self, good, **body):
        statuses = []

        def transport(url, headers, body, timeout):
            if len(statuses) >= good:
                statuses.append(402)
                return 402, b"{}", {}
            statuses.append(200)
            model = json.loads(body.decode("utf-8"))["model"]
            if url.endswith("/decisions"):
                payload = {"model": model, "answers": {"q1": {"choice": "MHC order 10"}}}
            else:
                payload = {"model": model, "choices": [{"message": {"content": "STAGE: 10"}}]}
            return 200, json.dumps(payload).encode("utf-8"), {}

        holder = KeyHolder(environ={})
        holder.set_session_key(FAKE_KEY)
        lv = test_stub.Live(App(provider=VeniceProvider(transport=transport), keyholder=holder, environ={}))
        self.addCleanup(lv.close)
        request = {"level": "L10", "text": SAMPLE, "reads": 30, "certainty": "99%", "pack": PACK}
        request.update(body)
        st, run = lv.j("POST", "/api/run", request)
        self.assertEqual(st, 200, run)
        return lv.wait(run["job"], limit=20000), statuses

    def assert_partial(self, snap, good):
        self.assertEqual(snap["status"], "done", snap["error"])
        self.assertEqual((snap["reads_ok"], snap["calls_failed"], snap["calls_made"]), (good, 1, good + 1))
        stop = snap["report"]["adaptive_stop"]
        self.assertEqual(stop["stop_reason"], "PROVIDER_CREDIT_EXHAUSTED")
        self.assertEqual(stop["decision_status"], "NOT_DECIDED_YET")
        self.assertEqual(stop["calls_made"], good + 1)
        self.assertEqual(stop["note"], NO_CREDIT)
        self.assertEqual(snap["report"]["reads"]["ok"], good)

    def test_402_after_four_reads_makes_one_refused_call_and_keeps_the_reads(self):
        for certainty in ("99%", None):
            with self.subTest(certainty=certainty):
                snap, statuses = self.run_http(4, certainty=certainty)
                self.assertEqual(statuses, [200] * 4 + [402])
                self.assert_partial(snap, 4)
                doc = snap["report"]["score"]["document"]
                self.assertTrue(doc["scored"], doc)
                self.assertAlmostEqual(doc["location"], snap["iterations"][3]["theta"], places=9)
                self.assertNotIn(FAKE_KEY, json.dumps(snap))

    def test_402_on_the_first_call_ends_the_run_with_the_message(self):
        for certainty in ("99%", None):
            with self.subTest(certainty=certainty):
                snap, statuses = self.run_http(0, certainty=certainty)
                self.assertEqual(statuses, [402])
                self.assertEqual(snap["status"], "failed")
                self.assertEqual(snap["error"], NO_CREDIT)
                self.assertIsNone(snap["report"])

    def test_every_run_mode_stops_on_the_first_402(self):
        modes = {
            "adaptive": {}, "adaptive panel with a target": {"has_target": True},
            "adaptive single judge with a target": {"has_target": True, "judges": [FIRST], "auto_pool": False},
            "fixed panel": {"certainty": None},
            "fixed single judge": {"certainty": None, "judges": [FIRST], "auto_pool": False},
            "several samples": {"texts": [SAMPLE, SAMPLE + " Second."]},
        }
        for name, extra in modes.items():
            for good in (0, 1):
                with self.subTest(mode=name, good=good):
                    provider = CreditRunsOut(good)
                    manager, job = make_job(provider, reads=12, **extra)
                    manager._run(job, SAMPLE)
                    self.assertEqual((provider.refused, len(provider.calls)), (1, good + 1))
                    if good:
                        self.assert_partial(job.snapshot(), good)
                    else:
                        self.assertEqual((job.status, job.error), ("failed", NO_CREDIT))

    def test_page_shows_the_message_on_the_report(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        from test_live_wizard import _js_function
        js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
        report = {"adaptive_stop": {"stop_reason": "PROVIDER_CREDIT_EXHAUSTED", "calls_made": 5, "note": NO_CREDIT},
                  "stopping_rules": {"certainty": "full"}}
        script = "\n".join(_js_function(js, name) for name in ("ciSpec", "fmtMoney", "fmtSeconds", "stopOutcome"))
        script += "\nconsole.log(JSON.stringify(stopOutcome(%s, null)));" % json.dumps(report)
        done = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=20)
        self.assertEqual(done.returncode, 0, done.stderr)
        out = json.loads(done.stdout)
        self.assertEqual(out["headline"], "Stopped by: Provider account out of credit")
        self.assertEqual(out["detail"], NO_CREDIT)
        self.assertEqual(out["tone"], "warn")


class OutageAfter:
    """Good reads, then a provider error on every later call."""

    def __init__(self, good, codes=("HTTP_503",), reply="4"):
        self.good, self.codes, self.reply, self.calls = good, codes, reply, []

    def complete(self, **kw):
        self.calls.append(kw["judge"])
        late = len(self.calls) - self.good
        if late <= 0:
            return self.reply
        code = self.codes[(late - 1) % len(self.codes)]
        if code == "TIMED_OUT":
            raise TimeoutError("timed out")
        raise ProviderError("The live call failed with status 503.", code=code)


RUN_MODES = {
    "adaptive": {}, "adaptive panel with a target": {"has_target": True},
    "adaptive single judge with a target": {"has_target": True, "judges": [FIRST], "auto_pool": False},
    "fixed panel": {"certainty": None},
    "fixed single judge": {"certainty": None, "judges": [FIRST], "auto_pool": False},
    "several samples": {"texts": [SAMPLE, SAMPLE + " Second."]},
    "fixed several samples": {"certainty": None, "texts": [SAMPLE, SAMPLE + " Second."]},
}


class TestOneTerminalStatus(unittest.TestCase):
    """The final status, note and report appear together and never change afterwards (RT-G-07)."""

    def watch(self, manager, job):
        """Run the job while a second thread polls it. Returns its one terminal snapshot."""
        seen, over, runner = [], threading.Event(), threading.get_ident()

        class YieldingLock:
            """The runner waits a little after each release, so a poll always gets in between two of its steps."""
            lock = threading.Lock()

            def __enter__(self):
                self.lock.acquire()

            def __exit__(self, *_error):
                self.lock.release()
                if threading.get_ident() == runner:
                    time.sleep(0.006)

        job.lock = YieldingLock()

        def poll():
            while True:
                last = over.is_set()
                snap = job.snapshot()
                if snap["status"] in ("done", "failed", "canceled"):
                    text = json.dumps(snap, sort_keys=True, default=str)
                    if not seen or seen[-1] != text:
                        seen.append(text)
                if last:
                    return
                time.sleep(0.001)

        thread = threading.Thread(target=poll)
        thread.start()
        try:
            manager._run(job, SAMPLE)
        finally:
            over.set()
            thread.join(20)
        self.assertEqual(len(seen), 1, [(json.loads(s)["status"], json.loads(s)["error"]) for s in seen])
        return json.loads(seen[0])

    def test_a_run_without_a_usable_read_is_never_published_as_done(self):
        for name, extra in RUN_MODES.items():
            for reply in (None, "I cannot help with that."):
                with self.subTest(mode=name, reply=reply):
                    provider = OutageAfter(0) if reply is None else OutageAfter(999, reply=reply)
                    manager, job = make_job(provider, reads=4, **extra)
                    snap = self.watch(manager, job)
                    self.assertEqual((snap["status"], snap["reads_ok"]), ("failed", 0))
                    self.assertRegex(snap["error"], "No available calibrated judge|no judge returned a usable read")

    def test_every_other_ending_is_published_once(self):
        def no_key(manager, job):
            manager._keys = mock.Mock(get=lambda: None)

        def cancel(manager, job):
            real = manager._provider.complete

            def complete(**kw):
                job.cancel_event.set()
                return real(**kw)
            manager._provider.complete = complete

        def refused(manager, job):
            manager._provider = Scripted(fail=ProviderError("refused", code="HTTP_401"), always=True)

        def outage(manager, job):
            manager._provider = OutageAfter(4)

        endings = {"no key": (no_key, "failed"), "canceled": (cancel, "canceled"), "refused": (refused, "failed"),
                   "partial": (outage, "done")}
        for mode in ("adaptive", "adaptive panel with a target", "fixed panel"):
            for name, (prepare, status) in endings.items():
                with self.subTest(mode=mode, ending=name):
                    manager, job = make_job(Scripted(), reads=12, **RUN_MODES[mode])
                    prepare(manager, job)
                    self.assertEqual(self.watch(manager, job)["status"], status)

    def test_a_report_that_cannot_be_built_is_never_published_as_done(self):
        manager, job = make_job(Scripted())
        with mock.patch("aimui.runner._attach_trace", side_effect=RuntimeError("broken")):
            snap = self.watch(manager, job)
        self.assertEqual((snap["status"], snap["report"]), ("failed", None))
        self.assertIn("RuntimeError", snap["error"])


class TestPartialResult(unittest.TestCase):
    """After a provider outage the report says so on the page and in every export (RT-G-04)."""

    def stop_shown(self, report):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        from test_live_wizard import _js_function
        js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
        script = "\n".join(_js_function(js, name) for name in ("ciSpec", "fmtMoney", "fmtSeconds", "stopOutcome"))
        script += "\nconsole.log(JSON.stringify(stopOutcome(JSON.parse(require('fs').readFileSync(0, 'utf8')), null)));"
        done = subprocess.run([node, "-e", script], input=json.dumps(report), capture_output=True, text=True, timeout=20)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def run_job(self, provider, reads=30, **extra):
        manager, job = make_job(provider, reads=reads, **extra)
        manager._run(job, SAMPLE)
        self.assertEqual(job.status, "done", job.error)
        return job.snapshot()

    def test_an_outage_after_four_reads_is_a_partial_result_in_every_mode(self):
        for name, extra in RUN_MODES.items():
            with self.subTest(mode=name):
                snap = self.run_job(OutageAfter(4), **extra)
                report, failed = snap["report"], snap["calls_failed"]
                self.assertEqual((snap["reads_ok"], snap["calls_made"]), (4, failed + 4))
                self.assertGreater(failed, 1)
                note = ("Partial result. %d of %d judge calls failed (HTTP 503). This location uses 4 reads, so its "
                        "range is wider. Try again when the provider is back." % (failed, failed + 4))
                stop = report["adaptive_stop"]
                self.assertEqual(stop["stop_reason"], "JUDGES_UNAVAILABLE")
                self.assertEqual(stop["decision_status"], "NOT_DECIDED_YET")
                self.assertEqual(stop["calls_made"], failed + 4)
                self.assertEqual(stop["note"], note)
                self.assertEqual(report["result_label"], "Partial result")
                doc = report["score"]["document"]
                self.assertTrue(doc["scored"], doc)
                if name != "fixed several samples":  # there the scoring level is refreshed once more before the report
                    last = [it for it in snap["iterations"] if it["ok"]][-1]
                    self.assertAlmostEqual(doc["location"], last["theta"], places=9)
                    self.assertAlmostEqual(doc["se"], last["se"], places=9)
                saved = json.loads(report["exports"]["json"])
                self.assertEqual(saved["adaptive_stop"]["note"], note)
                self.assertEqual((saved["result_label"], saved["reads"]["ok"], saved["reads"]["calls_failed"]),
                                 ("Partial result", 4, failed))
                for kind in ("text", "markdown", "html"):
                    for words in (note, "Stop reason: JUDGES_UNAVAILABLE", "Usable reads: 4",
                                  "Failed judge calls: %d" % failed):
                        self.assertIn(words, report["exports"][kind])
                shown = self.stop_shown(report)
                self.assertEqual(shown["headline"] + " " + shown["detail"], note)
                self.assertEqual((shown["sentence"], shown["tone"]), (note, "warn"))
                self.assertNotIn("Every distinct calibrated judge", json.dumps(report) + json.dumps(shown))

    def test_failures_are_grouped_by_code(self):
        snap = self.run_job(OutageAfter(4, codes=("HTTP_503", "HTTP_503", "TIMED_OUT")))
        stop = snap["report"]["adaptive_stop"]
        counts = stop["failures_by_code"]
        self.assertEqual(sum(counts.values()), snap["calls_failed"])
        self.assertGreater(counts["HTTP_503"], counts["TIMED_OUT"])
        self.assertIn("failed (HTTP 503: %d, timed out: %d)." % (counts["HTTP_503"], counts["TIMED_OUT"]), stop["note"])

    def test_the_attempt_limit_during_an_outage_is_a_partial_result(self):
        for name in ("adaptive", "fixed single judge"):
            with self.subTest(mode=name):
                snap = self.run_job(OutageAfter(1), reads=2, **RUN_MODES[name])
                self.assertEqual((snap["calls_made"], snap["reads_ok"]), (attempts_cap_for(2), 1))
                stop = snap["report"]["adaptive_stop"]
                self.assertEqual(stop["stop_reason"], "READ_CAP_REACHED")
                self.assertEqual(stop["note"], "Partial result. 7 of 8 judge calls failed (HTTP 503). This location uses "
                                               "1 read, so its range is wider. The run reached its limit of 8 attempts.")
                shown = self.stop_shown(snap["report"])
                self.assertEqual(shown["headline"] + " " + shown["detail"], stop["note"])
                self.assertIn(stop["note"], snap["report"]["exports"]["text"])

    def test_a_demo_run_without_a_location_says_so_in_words(self):
        panel = [row["identity"] for row in resolve_calibrated_panel(10, PACK)][:4]
        for good, words in ((0, "No result. "), (2, "The 2 usable reads gave no location.")):
            with self.subTest(good=good):
                snap = self.run_job(OutageAfter(good), live=False, certainty=None, judges=panel)
                self.assertIsNone(snap["report"]["score"]["location"])
                note = snap["report"]["adaptive_stop"]["note"]
                self.assertIn(words, note)
                self.assertNotIn("This location", note)
                self.assertIn(note, snap["report"]["exports"]["text"])

    def test_an_out_of_credit_run_is_labeled_partial_in_the_exports(self):
        report = self.run_job(CreditRunsOut(4))["report"]
        self.assertEqual(report["adaptive_stop"]["note"], NO_CREDIT)
        for blob in report["exports"].values():
            self.assertIn("Partial result", blob)
            self.assertIn(NO_CREDIT, blob)

    def test_a_clean_run_that_used_every_judge_keeps_its_wording(self):
        panel = [row["identity"] for row in resolve_calibrated_panel(10, PACK)][:2]
        with mock.patch.object(JobManager, "_mode_a_isolated", return_value=False), \
                mock.patch("aim.deploy.multi_item_adaptive.floor_reached", return_value=False):
            snap = self.run_job(Scripted(), reads=60, judges=panel, auto_pool=False)
        report = snap["report"]
        self.assertEqual((snap["calls_failed"], report["adaptive_stop"]["stop_reason"]), (0, "POOL_EXHAUSTED"))
        shown = self.stop_shown(report)
        self.assertEqual(shown["headline"], "Stopped by: Calibrated judges used")
        self.assertIn("Every distinct calibrated judge was queried.", shown["detail"])
        self.assertNotIn("result_label", report)
        self.assertNotIn("Partial", report["exports"]["text"])
        self.assertIn("Stop reason: POOL_EXHAUSTED", report["exports"]["text"])

    def test_a_clean_fixed_run_is_not_partial(self):
        report = self.run_job(Scripted(), reads=2, certainty=None, judges=[FIRST], auto_pool=False)["report"]
        self.assertNotIn("adaptive_stop", report)
        self.assertNotIn("Partial", report["exports"]["text"])
        self.assertIn("Usable reads: 2", report["exports"]["text"])
        self.assertEqual(self.stop_shown(report)["headline"], "Stopped after: All requested reads completed")

    def test_the_report_view_uses_the_whole_sentence(self):
        js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn("var sentence2 = stop.sentence || stop.detail", js)


class TestStopDuringARateLimitWait(unittest.TestCase):
    """Stop ends the wait at once, and the rate-limited request is not sent again (RT-G-05)."""

    def test_stop_interrupts_the_wait_through_each_live_provider(self):
        from aimui.adapter import RoutingProvider

        for make in (lambda send, keys: VeniceProvider(transport=send),
                     lambda send, keys: RoutingProvider(keystore=keys, transport=send)):
            for certainty in ("99%", None):
                sent, asked = [], threading.Event()

                def send(url, headers, body, timeout):
                    sent.append(url)
                    asked.set()
                    return 429, b"{}", {"retry-after": "20"}

                app = App(environ={"VENICE_API_KEY": FAKE_KEY})
                app.set_mode({"demo": False})
                app.provider = make(send, app.keys)
                app.jobs.set_provider(app.provider)
                lv = test_stub.Live(app)
                self.addCleanup(lv.close)
                with self.subTest(provider=type(app.provider).__name__, certainty=certainty):
                    st, run = lv.j("POST", "/api/run", {"level": "L10", "text": SAMPLE, "reads": 6, "pack": PACK,
                                                        "certainty": certainty})
                    self.assertEqual(st, 200, run)
                    self.assertTrue(asked.wait(20))
                    began = time.monotonic()
                    self.assertEqual(lv.j("POST", "/api/cancel", {"job": run["job"]})[0], 200)
                    snap = lv.wait(run["job"], limit=20000)
                    self.assertLess(time.monotonic() - began, 10.0)
                    self.assertEqual((snap["status"], len(sent), snap["calls_made"]), ("canceled", 1, 1))
                    self.assertEqual(snap["iterations"][-1]["error_code"], "HTTP_429")


class StubOpener:
    """Stands in for the urllib opener: each reply is a status with headers, an exception, or a model reply."""

    def __init__(self, *script):
        self.script = list(script)
        self.timeouts = []
        self.reply = StubReply
        self.handlers = ()

    def build(self, *handlers):
        self.handlers = handlers
        return self

    def connect(self, sock):
        """What a real connection does: the handler that keeps the deadline gets the socket."""
        for handler in self.handlers:
            if hasattr(handler, "sock"):
                handler.sock = sock

    def open(self, request, timeout=None):
        self.timeouts.append(timeout)
        step = self.script.pop(0) if len(self.script) > 1 else self.script[0]
        if isinstance(step, BaseException):
            raise step
        if isinstance(step, tuple):
            headers = email.message.Message()
            for name, value in step[1].items():
                headers[name] = value
            raise urllib.error.HTTPError(request.full_url, step[0], "no", headers, io.BytesIO(b"{}"))
        self.connect(mock.Mock())
        return self.reply(request.full_url, step)


class StubReply(io.BytesIO):
    status = 200
    headers = {}
    length = None

    def __init__(self, url, doc):
        super().__init__(json.dumps(doc).encode("utf-8"))
        self.url = url

    def geturl(self):
        return self.url

    def isclosed(self):
        return False


def chat_doc(content="STAGE: 10", **choice):
    return {"choices": [dict({"message": {"content": content}}, **choice)]}


def openrouter():
    from aimui.adapter import RoutingProvider
    from aimui.keystore import KeyStore
    store = KeyStore(environ={})
    store.set_session_key("openrouter", FAKE_KEY)
    return RoutingProvider(keystore=store)


class TestCompatibleHostErrors(unittest.TestCase):
    """The HTTP errors of a host other than the calibrated one, through the real opener branch (RT-G-08)."""

    def opener(self, *script):
        stub = StubOpener(*script)
        patch = mock.patch("urllib.request.build_opener", side_effect=stub.build)
        patch.start()
        self.addCleanup(patch.stop)
        return stub

    def read(self, waits=None, interrupted=False, **more):
        def sleep(seconds):
            waits.append(seconds)
            return interrupted
        try:
            return openrouter().complete(judge=FIRST, text=SAMPLE, key=FAKE_KEY, read_index=0,
                                         prompt=("system", "{text}"), sleep=sleep if waits is not None else None, **more)
        except ProviderError as exc:
            self.assertNotIn(FAKE_KEY, str(exc))
            return exc.code

    def test_each_status_is_reported_with_its_own_code(self):
        for status in (400, 401, 402, 403, 404, 500, 502):
            with self.subTest(status=status):
                stub = self.opener((status, {"Retry-After": "3"}))
                waits = []
                self.assertEqual(self.read(waits), "HTTP_%d" % status)
                self.assertEqual((len(stub.timeouts), waits), (1, []))

    def test_a_rate_limit_waits_for_retry_after_and_then_reads(self):
        for status in (429, 503):
            with self.subTest(status=status):
                stub, waits = self.opener((status, {"Retry-After": "7"}), chat_doc()), []
                self.assertEqual(self.read(waits), "5")
                self.assertEqual((len(stub.timeouts), waits), (2, [7.0]))

    def test_a_second_rate_limit_is_reported_with_its_code(self):
        stub, waits = self.opener((429, {})), []
        self.assertEqual(self.read(waits), "HTTP_429")
        self.assertEqual((len(stub.timeouts), len(waits)), (2, 1))
        self.assertTrue(1.0 <= waits[0] <= 2.0, waits)

    def test_an_interrupted_or_too_long_wait_sends_nothing_again(self):
        stub, waits = self.opener((429, {"Retry-After": "7"})), []
        self.assertEqual(self.read(waits, interrupted=True), "HTTP_429")
        self.assertEqual((len(stub.timeouts), waits), (1, [7.0]))
        stub, waits = self.opener((429, {"Retry-After": "7"})), []
        self.assertEqual(self.read(waits, deadline=time.monotonic() + 5), "HTTP_429")
        self.assertEqual((len(stub.timeouts), waits), (1, []))

    def test_a_reply_cut_off_at_the_token_limit_is_not_a_rating(self):
        self.opener(chat_doc("STAGE: 10", finish_reason="length"))
        self.assertEqual(self.read(), "TRUNCATED")

    def test_a_timeout_and_a_lost_connection_are_told_apart(self):
        for failure, code in ((TimeoutError(), "TIMED_OUT"), (urllib.error.URLError(TimeoutError()), "TIMED_OUT"),
                              (urllib.error.URLError("refused"), "NETWORK"), (ConnectionResetError(), "NETWORK")):
            with self.subTest(failure=repr(failure)):
                stub = self.opener(failure)
                self.assertEqual(self.read(), code)
                self.assertEqual(len(stub.timeouts), 1)

    def test_a_reply_sent_in_small_parts_ends_at_the_deadline(self):
        sent = []

        class Dribble(StubReply):
            def read1(self, size=-1):
                time.sleep(0.02)
                sent.append(1)
                return b" " if len(sent) < 200 else b""  # it ends, so that a missing deadline check fails here

            read = None  # one read call could not be ended at the deadline

        stub = self.opener(chat_doc())
        stub.reply = Dribble
        self.assertEqual(self.read(deadline=time.monotonic() + 0.2), "TIMED_OUT")
        self.assertLess(len(sent), 100)

    def test_a_reply_that_stalls_late_in_its_body_ends_at_the_deadline(self):
        """The host sends a part late and then nothing. The last read may wait only for the time that is left."""
        near, far = socket.socketpair()
        self.addCleanup(near.close)
        self.addCleanup(far.close)
        stub = self.opener(chat_doc())

        def answer(request, timeout=None):
            near.settimeout(timeout)
            stub.connect(near)
            far.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\n{")
            late = threading.Timer(0.8, far.sendall, (b" ",))
            late.start()
            self.addCleanup(late.join)
            resp = http.client.HTTPResponse(near)
            resp.begin()
            resp.url = request.full_url
            return resp

        stub.open = answer
        began = time.monotonic()
        self.assertEqual(self.read(deadline=began + 1.0), "TIMED_OUT")
        self.assertLess(time.monotonic() - began, 1.6)  # 1.8 with the time that was left when the call began

    def test_the_body_of_a_real_reply_is_read_whole(self):
        from aim.deploy.live.venice import _TimedHTTPS

        def body_of(head, sent):
            wire = ("HTTP/1.1 200 OK\r\n%s\r\n\r\n%s" % (head, sent)).encode("ascii")
            sock = mock.Mock()
            sock.makefile.return_value = io.BytesIO(wire)
            resp = http.client.HTTPResponse(sock)
            resp.begin()
            timed = _TimedHTTPS(30, None)
            timed.sock = sock
            return timed.read(resp).decode("ascii")

        text = "0123456789" * 20000
        self.assertEqual(body_of("Content-Length: 200000", text), text)
        self.assertEqual(body_of("Connection: close", text), text)
        chunks = "".join("4e20\r\n%s\r\n" % text[i:i + 20000] for i in range(0, 200000, 20000)) + "0\r\n\r\n"
        self.assertEqual(body_of("Transfer-Encoding: chunked", chunks), text)
        with self.assertRaises(http.client.IncompleteRead):
            body_of("Content-Length: 200000", text[:500])

    def test_a_refused_key_stops_the_run_after_two_judges(self):
        stub = self.opener((401, {}))
        manager, job = make_job(openrouter())
        manager._run(job, SAMPLE)
        self.assertEqual((job.status, job.calls_made, len(stub.timeouts)), ("failed", 2, 2))
        self.assertIn("The provider refused access (HTTP 401)", job.error)

    def test_an_account_out_of_credit_stops_the_run_at_once(self):
        stub = self.opener((402, {}))
        manager, job = make_job(openrouter())
        manager._run(job, SAMPLE)
        self.assertEqual((job.status, job.calls_made, len(stub.timeouts)), ("failed", 1, 1))
        self.assertIn("out of credit", job.error)


class TestOneDeadlinePerCall(unittest.TestCase):
    """A judge is TIMED_OUT only after its transport has given up, and nothing is sent after that (RT-G-09)."""

    class Slow:
        """The first judge's call runs past the deadline and then ends as end says. Other judges answer."""

        def __init__(self, end):
            self.end = end
            self.first = None
            self.sent, self.timeouts, self.finished = [], [], []

        def __call__(self, url, headers, body, timeout):
            model = json.loads(body.decode("utf-8"))["model"]
            self.first = self.first or model
            self.sent.append(model)
            self.timeouts.append(timeout)
            if model == self.first:
                time.sleep(timeout + 0.15)
                self.finished.append(time.monotonic())
                if isinstance(self.end, BaseException):
                    raise self.end
            if url.endswith("/decisions"):
                doc = {"model": model, "answers": {"q1": {"choice": "MHC order 10"}}}
            else:
                doc = dict(chat_doc(), model=model)
            return 200, json.dumps(doc).encode("utf-8"), {}

    def providers(self, send):
        other = openrouter()
        other.transport = send
        return VeniceProvider(transport=send), other

    def test_nothing_arrives_or_is_sent_after_a_judge_is_marked_timed_out(self):
        for which in (0, 1):
            for end in (TimeoutError(), None):
                with self.subTest(provider=which, end=repr(end)):
                    send = self.Slow(end)
                    manager, job = make_job(self.providers(send)[which], timeout=0.3)
                    marked, record = [], manager._record_failure

                    def note(*args, record=record, marked=marked, **kw):
                        marked.append(time.monotonic())
                        return record(*args, **kw)

                    manager._record_failure = note
                    manager._run(job, SAMPLE)
                    snap = job.snapshot()
                    self.assertEqual(snap["status"], "done", snap)
                    first = snap["iterations"][0]
                    self.assertEqual((first["ok"], first["error_code"]), (False, "TIMED_OUT"))
                    self.assertEqual(manager._progress(job, first["judge"])["state"], "TIMED_OUT")
                    time.sleep(0.6)  # long enough for an abandoned worker to post again
                    self.assertEqual((send.sent.count(send.first), len(send.finished)), (1, 1))
                    self.assertLess(send.finished[0], marked[0])
                    self.assertLessEqual(send.timeouts[0], 0.3)

    def test_the_transport_gets_no_more_than_the_time_the_run_has_left(self):
        for which in (0, 1):
            with self.subTest(provider=which):
                send = self.Slow(None)
                send.first = "nobody"
                manager, job = make_job(self.providers(send)[which], timeout=60.0, max_seconds=20)
                manager._run(job, SAMPLE)
                self.assertGreaterEqual(len(send.timeouts), 2)
                self.assertLessEqual(max(send.timeouts), 20.0)
                self.assertEqual(send.timeouts, sorted(send.timeouts, reverse=True))

    def test_a_rate_limit_wait_past_the_deadline_is_not_followed_by_a_second_request(self):
        for which in (0, 1):
            with self.subTest(provider=which):
                sent = []

                def send(url, headers, body, timeout, sent=sent):
                    sent.append(url)
                    return 429, b"{}", {"retry-after": "9"}

                with self.assertRaises(ProviderError) as caught:
                    self.providers(send)[which].complete(
                        judge=FIRST, text=SAMPLE, key=FAKE_KEY, read_index=0, prompt=("system", "{text}"),
                        deadline=time.monotonic() + 5, sleep=lambda seconds: self.fail("waited"))
                self.assertEqual((caught.exception.code, len(sent)), ("HTTP_429", 1))


class SelectedPackPipe(SeatPipe):
    """A scorer that ignores the pack it was asked for and scores with the selected one."""

    def run_child(self, program, args, stdin_bytes):
        args = list(args)
        if "--pack" in args:
            at = args.index("--pack")
            del args[at:at + 2]
        return super().run_child(program, args, stdin_bytes)


class TestFixedReadsPack(unittest.TestCase):
    """A fixed-reads report is scored with the pack of its own run, whatever pack is selected."""

    def setUp(self):
        folder = tempfile.mkdtemp(prefix="aim-packs-pack-")
        self.addCleanup(shutil.rmtree, folder, True)
        patch = mock.patch.dict(_os_packs.environ, {"AIM_PACKS_DIR": folder})
        patch.start()
        self.addCleanup(patch.stop)

    def select(self, pack_id):
        from aim.deploy import local_packs
        local_packs.select_pack("mhc", pack_id)

    def version(self, pack_id):
        from aim.deploy.pack_select import load_seat_data
        return load_seat_data(pack_id=pack_id).calibration_version

    def run_http(self, pack, on_call=None):
        calls = []

        def transport(url, headers, body, timeout):
            model = json.loads(body.decode("utf-8"))["model"]
            calls.append(model)
            if on_call is not None:
                on_call(len(calls))
            if url.endswith("/decisions"):
                payload = {"model": model, "answers": {"q1": {"choice": "MHC order 10"}}}
            else:
                payload = {"model": model, "choices": [{"message": {"content": "STAGE: 10"}}]}
            return 200, json.dumps(payload).encode("utf-8"), {}

        holder = KeyHolder(environ={})
        holder.set_session_key(FAKE_KEY)
        lv = test_stub.Live(App(provider=VeniceProvider(transport=transport), keyholder=holder, environ={}))
        self.addCleanup(lv.close)
        st, run = lv.j("POST", "/api/run", {"level": "L10", "text": SAMPLE, "reads": 3, "pack": pack})
        self.assertEqual(st, 200, run)
        snap = lv.wait(run["job"], limit=20000)
        self.assertEqual(snap["status"], "done", snap)
        return snap, calls

    def run_job(self, pack, judges=4, seat_pipe=None):
        replies = iter(["4", "6", "5", "4", "5"] * 20)
        provider = Scripted()
        provider.complete = lambda **kw: next(replies)
        panel = resolve_calibrated_panel(10, pack)[:judges]
        names = [row["identity"] for row in panel]
        manager = JobManager(provider, Keys(), str, seat_pipe=seat_pipe, call_timeout=20)
        job = Job("test-job", "L10", names[0], len(SAMPLE), None, 3, False, judges=names, live=True, panel=panel,
                  pack_id=pack, texts=[SAMPLE])
        manager._run(job, SAMPLE)
        self.assertEqual(job.status, "done", job.snapshot())
        return job.snapshot()

    def test_requested_pack_scores_while_another_is_selected(self):
        self.select(PACK)
        snap, _calls = self.run_http(OTHER_PACK)
        report = snap["report"]
        self.assertEqual(report["calibration_audit"]["pack_id"], OTHER_PACK)
        doc = report["score"]["document"]
        self.assertTrue(doc["scored"], doc)
        self.assertEqual(doc["calibration_version"], self.version(OTHER_PACK))
        self.assertNotEqual(self.version(OTHER_PACK), self.version(PACK))
        self.assertAlmostEqual(snap["iterations"][-1]["theta"], doc["location"], places=9)

    def test_selection_switched_during_a_run_keeps_the_job_pack(self):
        self.select(PACK)
        snap, calls = self.run_http(PACK, on_call=lambda n: self.select(OTHER_PACK) if n == 2 else None)
        self.assertGreaterEqual(len(calls), 2)
        report = snap["report"]
        self.assertEqual(report["calibration_audit"]["pack_id"], PACK)
        doc = report["score"]["document"]
        self.assertTrue(doc["scored"], doc)
        self.assertEqual(doc["calibration_version"], self.version(PACK))

    def test_pack_without_rho_cal_refuses_instead_of_scoring_with_another_pack(self):
        self.select(PACK)
        snap = self.run_job(NO_RHO_PACK)
        report = snap["report"]
        doc = report["score"]["document"]
        self.assertFalse(doc["scored"], doc)
        self.assertEqual(doc["refusal"]["code"], "RHO_CAL_MISSING")
        self.assertIsNone(doc.get("location"))
        self.assertIsNone(doc.get("se"))
        self.assertIsNone(report["stage"])

    def test_scorer_that_used_another_pack_gives_pack_mismatch_and_no_number(self):
        self.select(OTHER_PACK)
        snap = self.run_job(PACK, seat_pipe=SelectedPackPipe())
        report = snap["report"]
        score = report["score"]
        self.assertEqual(score["state"], "PACK_MISMATCH")
        self.assertEqual(score["error"]["code"], "PACK_MISMATCH")
        self.assertTrue(score["error"]["message"])
        self.assertEqual(score["error"]["pack_id"], PACK)
        self.assertEqual(score["error"]["scorer_calibration_version"], self.version(OTHER_PACK))
        self.assertIsNone(score["document"])
        for name in ("location", "standard_error", "se", "range_low", "range_high"):
            self.assertIsNone(score.get(name), name)
        self.assertIsNone(report["stage"])
        self.assertIsNone(report["stage_ci"])
        self.assertTrue(report["order"]["ratings"])
        for row in snap["iterations"]:
            for name in ("theta", "se", "range_low", "range_high"):
                self.assertIsNone(row.get(name), name)

    def test_named_pack_keeps_the_interpreter_rule(self):
        from aimui.scoring import score_with_pack
        from aimui.seats import NOT_STARTED
        environment = {"schema": "s", "scored": False, "refusal": {"kind": "environment", "code": "X"}}
        result = {"schema": "s", "scored": True, "refusal": None}
        replies = {"first": environment, "second": result}
        runs = []

        class Pipe(SeatPipe):
            def candidates(self):
                return ["first", "second"]

            def run_child(self, program, args, stdin_bytes):
                runs.append((program, list(args), stdin_bytes))
                doc = replies.get(program)
                return None if doc is None else (0, json.dumps(doc).encode("utf-8"))

        pipe = Pipe(environ={})
        for _ in range(2):
            status, body = score_with_pack(b"order", PACK, pipe)
            self.assertEqual((status, json.loads(body.decode("utf-8"))), (200, result))
        args = ["--order", "-", "--pack", PACK]
        self.assertEqual(runs, [(name, args, b"order") for name in ("first", "second", "second")])
        replies.pop("second")
        status, body = score_with_pack(b"order", PACK, Pipe(environ={}))
        self.assertEqual((status, json.loads(body.decode("utf-8"))), (200, environment))
        replies.clear()
        status, body = score_with_pack(b"order", PACK, Pipe(environ={}))
        self.assertEqual(status, 503)
        self.assertEqual(json.loads(body.decode("utf-8"))["error"]["code"], NOT_STARTED)

    def test_page_shows_the_error_of_a_withheld_score(self):
        js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn('if (sc.error && sc.error.message) { line(box, sc.error.message); }', js)


class RailParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.elements = {}
        self.options = {}
        self.select = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if attrs.get("id"):
            self.elements[attrs["id"]] = (tag, attrs)
        if tag == "select":
            self.select = attrs.get("id")
            self.options[self.select] = []
        if tag == "option" and self.select:
            self.options[self.select].append(attrs)

    def handle_endtag(self, tag):
        if tag == "select":
            self.select = None


class TestMeasurementControls(unittest.TestCase):
    def setUp(self):
        self.html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
        self.js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
        self.parser = RailParser()
        self.parser.feed(self.html)

    def test_certainty_order_and_default(self):
        found = 0
        for select_id, options in self.parser.options.items():
            values = [o.get("value") for o in options]
            if "99%" in values and "95%" in values:
                found += 1
                self.assertEqual(values[:3], ["99%", "95%", "80%"], select_id)
                self.assertEqual([o.get("value") for o in options if "selected" in o], ["95%"])
        self.assertEqual(found, 2)

    def test_maximum_reads_follows_selected_pack_and_preserves_override(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        summary = pack_calibrated_summary(PACK)
        cfg = {
            "item_count": summary["item_count"],
            "distinct_judge_count": summary["distinct_judge_count"],
            "max_usable_reads": summary["max_usable_reads"],
            "limits": {"reads_default": 30},
        }
        start = self.js.index("  function positiveCount(")
        end = self.js.index("  function fillText() {")
        listener_start = self.js.index('  byId("reads").addEventListener("input", function () {')
        listener_end = self.js.index("  /* ------------------------------------------------------------------", listener_start)
        script = r"""
const assert = require('assert');
const nodes = {};
function byId(id) {
  if (!nodes[id]) nodes[id] = {
    value: '', attrs: {}, listeners: {}, textContent: '',
    setAttribute(k,v){this.attrs[k]=String(v);},
    getAttribute(k){return k in this.attrs ? this.attrs[k] : null;},
    removeAttribute(k){delete this.attrs[k];},
    addEventListener(k,f){this.listeners[k]=f;}
  };
  return nodes[id];
}
nodes.cmpReads = null;
const S = {cfg: CFG, live: true};
let portfolio = false, samples = 1;
function isPortfolioMode(){return portfolio;}
function portfolioSampleCount(){return samples;}
function drawReview(){}
""".replace("CFG", json.dumps(cfg))
        script = script.replace("nodes.cmpReads = null;", "")
        script += self.js[start:end] + self.js[listener_start:listener_end]
        script += r"""
const input = byId('reads');
applyReadsCap();
assert.strictEqual(input.value, String(S.cfg.item_count * S.cfg.distinct_judge_count));
assert.strictEqual(input.value, '418');
S.cfg = {pack_summary: {item_count: 5, distinct_judge_count: 7}, limits: {reads_default: 30}};
applyReadsCap(); updateReadsNote();
assert.strictEqual(input.value, '35');
assert.ok(byId('readsNote').textContent.includes('5 items x 7 judges = 35'));
portfolio = true; samples = 2;
applyReadsCap();
assert.strictEqual(input.value, '70');
portfolio = false;
input.value = '12'; input.listeners.input();
S.cfg = {item_count: 3, distinct_judge_count: 6, max_usable_reads: 18};
applyReadsCap();
assert.strictEqual(input.value, '12');
input.value = '40'; input.listeners.input();
applyReadsCap();
assert.strictEqual(input.value, '18');
input.value = ''; input.listeners.input(); input.listeners.change();
assert.strictEqual(input.value, '18');
S.cfg = {item_count: 4, distinct_judge_count: 9};
applyReadsCap();
assert.strictEqual(input.value, '36');
"""
        result = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_left_rail_progressive_disclosure_and_unsigned_status(self):
        rail = self.html[self.html.index('<aside id="scalePanel"'):]
        rail = rail[:rail.index("</aside>")]
        self.assertIn('<h2 class="context-title">SCALE</h2>', rail)
        self.assertNotIn("scaleActiveFootnote", self.html)
        self.assertNotIn("—", rail)
        for prefix in ("passiveScales", "activeScales", "scaleFooter"):
            panel_tag, panel = self.parser.elements[prefix + "Details"]
            self.assertIn("hidden", panel)
            if prefix != "scaleFooter":
                tag, button = self.parser.elements[prefix + "DetailsBtn"]
                self.assertEqual(tag, "button")
                self.assertEqual(button.get("aria-expanded"), "false")
                self.assertEqual(button.get("aria-controls"), prefix + "Details")
        for text in (
            "Score existing outputs to set standards or monitor production.",
            "Prompt a model, human, or robot with calibrated tasks to test peak capability.",
            "COMMUNITY / UNSIGNED · Not an XLNC credential.",
            "Add scale or calibration pack",
            "Unsigned · Cal-2027.01 r5",
        ):
            self.assertIn(text, rail)
        links = re.findall(r"<a[ >][^>]*>", rail)
        self.assertEqual(len(links), 2)
        for link in links:
            self.assertIn('href="https://xlnc.co/aim-deploy"', link)
            self.assertIn('target="_blank"', link)
            self.assertIn('rel="noopener noreferrer"', link)
        css = (ROOT / "static" / "styles.css").read_text(encoding="utf-8")
        block = css[css.index("/* Quiet instrument selector in the left rail */"):]
        self.assertIn("min-height: 44px", block)
        self.assertIn("var(--warning)", block)
        shadows = re.findall(r"box-shadow:([^;]+);", block)
        self.assertTrue(shadows)
        self.assertEqual({value.strip() for value in shadows}, {"none"})
