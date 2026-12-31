# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""One deadline per judge call: the transport, the rater and --max-seconds. Fake clock and stubs; no provider call."""
import os as _os_packs
import tempfile as _tempfile_packs
_AIM_PACKS_EMPTY = _tempfile_packs.mkdtemp(prefix="aim-packs-empty-")
import atexit as _atexit_packs
import shutil as _shutil_packs
_atexit_packs.register(_shutil_packs.rmtree, _AIM_PACKS_EMPTY, True)
_os_packs.environ["AIM_PACKS_DIR"] = _AIM_PACKS_EMPTY
import hashlib
import http.client
import io
import json
import os
import socket
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from aim.deploy.live import venice
from aim.deploy.live.rating import list_level_identities, rate_one
from aim.deploy.live.venice import LiveError, chat_complete, decide
from aim.deploy.tools import live_judge

FAKE_KEY = "".join(["fake-", "deadline-", "key"])
MODEL = "example-judge-1"
START = 1000.0
TIMED_OUT = LiveError("TIMEOUT", "The live call timed out.")


def chat_reply(body, content="STAGE: 10"):
    model = json.loads(body.decode("utf-8"))["model"]
    return 200, json.dumps({"id": "r-1", "model": model, "choices": [{"message": {"content": content}}]}).encode(), {}


class FakeClock:
    def __init__(self):
        self.now = START

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


class Stub:
    """A transport on a fake clock. Each step is (seconds the attempt takes, reply, exception or None for a good one).

    An attempt that takes longer than its timeout uses the timeout and ends as a timeout, as a socket does.
    """

    def __init__(self, clock, *steps, enforce=True):
        self.clock, self.steps, self.enforce, self.timeouts = clock, list(steps), enforce, []

    def __call__(self, url, headers, body, timeout, **_kw):
        self.timeouts.append(timeout)
        seconds, item = self.steps.pop(0) if len(self.steps) > 1 else self.steps[0]
        if self.enforce and seconds > timeout:
            self.clock.advance(timeout)
            raise TIMED_OUT
        self.clock.advance(seconds)
        if isinstance(item, Exception):
            raise item
        return chat_reply(body) if item is None else item


class TestTransportDeadline(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        patch = mock.patch("aim.deploy.live.venice.time.monotonic", self.clock)
        patch.start()
        self.addCleanup(patch.stop)

    def _call(self, stub, call=chat_complete, **kwargs):
        try:
            return call(MODEL, "SYS", "USER", FAKE_KEY, transport=stub, **kwargs)
        except LiveError as exc:
            return exc

    def test_the_socket_timeout_is_the_time_left_when_that_is_shorter(self):
        for call, usual in ((chat_complete, venice.CHAT_TIMEOUT), (decide, venice.DECISIONS_TIMEOUT)):
            for left, want in ((30.0, 30.0), (5000.0, usual)):
                stub = Stub(self.clock, (0.0, (401, b"{}", {})))
                self._call(stub, call, deadline=self.clock.now + left)
                self.assertEqual(stub.timeouts, [want])

    def test_a_retry_gets_only_the_time_still_left(self):
        stub = Stub(self.clock, (12.0, (500, b"{}", {})), (1.0, None))
        self.assertEqual(self._call(stub, deadline=START + 30.0)["content"], "STAGE: 10")
        self.assertEqual(stub.timeouts, [30.0, 18.0])

    def test_no_second_attempt_starts_after_the_deadline(self):
        for item, code in ((TIMED_OUT, "TIMEOUT"), ((500, b"{}", {}), "HTTP_500"), ((200, b"not json", {}), "UNPARSEABLE")):
            stub = Stub(self.clock, (30.0, item))
            got = self._call(stub, deadline=self.clock.now + 30.0)
            self.assertEqual((got.code, len(stub.timeouts), got.provenance["attempts"]), (code, 1, 1))

    def test_no_first_attempt_after_the_deadline(self):
        stub = Stub(self.clock, (0.0, None))
        got = self._call(stub, deadline=START)
        self.assertEqual((got.code, stub.timeouts, got.provenance["attempts"]), ("TIMEOUT", [], 0))

    def test_no_rate_limit_wait_that_would_reach_the_deadline(self):
        for left, want in ((8.0, ("HTTP_429", 1, [])), (12.0, (None, 2, [7.0]))):
            waits = []

            def sleep(seconds):
                waits.append(seconds)
                self.clock.advance(seconds)

            stub = Stub(self.clock, (2.0, (429, b"{}", {"retry-after": "7"})), (1.0, None))
            got = self._call(stub, deadline=self.clock.now + left, sleep=sleep)
            self.assertEqual((getattr(got, "code", None), len(stub.timeouts), waits), want)

    def test_a_wait_that_overslept_is_not_followed_by_a_request(self):
        stub = Stub(self.clock, (0.0, (429, b"{}", {"retry-after": "7"})), (1.0, None))
        got = self._call(stub, deadline=START + 10.0, sleep=lambda _s: self.clock.advance(60.0))
        self.assertEqual((got.code, len(stub.timeouts)), ("HTTP_429", 1))

    def test_a_reply_after_the_deadline_is_late_and_keeps_its_facts(self):
        stub = Stub(self.clock, (31.0, None), enforce=False)
        got = self._call(stub, deadline=START + 30.0)
        self.assertEqual((got.code, len(stub.timeouts), got.provenance["response_id"]), ("LATE", 1, "r-1"))

    def test_the_rater_passes_the_deadline_on_and_hashes_a_late_reply(self):
        for surface in ("chat_completions", "venice_decisions"):
            item = None if surface == "chat_completions" else (
                200, json.dumps({"model": MODEL, "answers": {"q1": {"choice": "STAGE: 10"}}}).encode(), {})
            stub = Stub(self.clock, (31.0, item), enforce=False)
            with self.assertRaises(LiveError) as caught:
                rate_one(identity=MODEL, model=MODEL, text="sample", sys_prompt="SYS", user_template="T {text}",
                         key=FAKE_KEY, surfaces={MODEL: surface}, transport=stub, deadline=self.clock.now + 30.0)
            self.assertEqual((caught.exception.code, stub.timeouts), ("LATE", [30.0]))
            facts = caught.exception.provenance
            self.assertEqual(facts["reply_sha256"], hashlib.sha256(b"STAGE: 10").hexdigest())
            self.assertNotIn("reply_text", facts)

    def test_without_a_deadline_nothing_changes(self):
        stub = Stub(self.clock, (900.0, None), enforce=False)
        self.assertEqual(self._call(stub)["content"], "STAGE: 10")
        stub = Stub(self.clock, (900.0, TIMED_OUT), enforce=False)
        self.assertEqual(self._call(stub).code, "TIMEOUT")
        self.assertEqual(stub.timeouts, [240, 240])
        stub = Stub(self.clock, (1.0, None))
        self._call(stub, timeout=17)
        self.assertEqual(stub.timeouts, [17])


class TestDefaultTransportTotalTime(unittest.TestCase):
    """A socket timeout bounds one read. With a deadline the whole reply is bounded. Loopback only."""

    BODY = json.dumps({"model": MODEL, "choices": [{"message": {"content": "STAGE: 10"}}]}).encode()

    def _serve(self, pause, status=b"200 OK", length=None):
        server = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(server.close)

        def answer():
            try:
                conn, _peer = server.accept()
                with conn, conn.makefile("rb") as asked:  # an unread request would reset the connection on close
                    asked.readline()
                    asked.read(int(http.client.parse_headers(asked)["Content-Length"]))
                    conn.sendall(b"HTTP/1.1 %s\r\nContent-Length: %d\r\n\r\n" % (status, length or len(self.BODY)))
                    for n in range(0, len(self.BODY), 8):
                        conn.sendall(self.BODY[n:n + 8])
                        time.sleep(pause)
            except OSError:
                pass

        threading.Thread(target=answer, daemon=True).start()

        def connect(conn):
            conn.sock = socket.create_connection(server.getsockname(), timeout=conn.timeout)

        patch = mock.patch.object(http.client.HTTPSConnection, "connect", connect)
        patch.start()
        self.addCleanup(patch.stop)

    def test_a_reply_that_trickles_in_ends_at_the_deadline(self):
        self._serve(pause=0.15)  # about 1.5 s in all, and never 0.5 s without a byte
        began = time.monotonic()
        with mock.patch.dict(os.environ, {"no_proxy": "*"}), self.assertRaises(LiveError) as caught:
            chat_complete(MODEL, "SYS", "USER", FAKE_KEY, deadline=began + 0.5)
        self.assertEqual((caught.exception.code, caught.exception.provenance["attempts"]), ("TIMEOUT", 1))
        self.assertLess(time.monotonic() - began, 1.1)

    def test_a_reply_in_time_is_read_whole(self):
        self._serve(pause=0.0)
        with mock.patch.dict(os.environ, {"no_proxy": "*"}):
            got = chat_complete(MODEL, "SYS", "USER", FAKE_KEY, deadline=time.monotonic() + 20.0)
        self.assertEqual(got["content"], "STAGE: 10")

    def test_a_reply_cut_short_is_a_network_error_and_a_refusal_keeps_its_status(self):
        for how, code in (({"length": 5000}, "NETWORK"), ({"status": b"401 Unauthorized"}, "HTTP_401")):
            self._serve(pause=0.0, **how)
            with mock.patch.dict(os.environ, {"no_proxy": "*"}), self.assertRaises(LiveError) as caught:
                chat_complete(MODEL, "SYS", "USER", FAKE_KEY, deadline=time.monotonic() + 20.0)
            self.assertEqual(caught.exception.code, code)


class TestMaxSeconds(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        (self.folder / "prompt.txt").write_text("SYS\n", encoding="utf-8")
        (self.folder / "sample.txt").write_text("A short writing sample.\n", encoding="utf-8")
        self.journal = self.folder / "run.jsonl"
        self.judges = list_level_identities(10)[:2]
        self.clock = FakeClock()

    def _live(self, stub, *extra, judges=1):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"VENICE_API_KEY": FAKE_KEY}), \
                mock.patch("aim.deploy.live.venice.urllib_transport", side_effect=stub), \
                mock.patch("aim.deploy.live.venice.time.monotonic", self.clock), \
                mock.patch("aim.deploy.tools.live_judge.monotonic", self.clock), \
                redirect_stdout(out), redirect_stderr(err):
            status = live_judge.main([
                "--live", "--level", "10", "--judges", ",".join(self.judges[:judges]), "--text",
                str(self.folder / "sample.txt"), "--prompt", str(self.folder / "prompt.txt"),
                "--journal", str(self.journal), *extra])
        return status, json.loads(out.getvalue()), err.getvalue()

    def _attempts(self):
        rows = [json.loads(line) for line in self.journal.read_text(encoding="utf-8").splitlines()]
        return [row for row in rows if "seq" in row]

    def test_a_run_ends_at_the_cap_and_no_judge_is_blamed_for_it(self):
        for extra in (("--reads", "2"), ("--reads", "1"), ("--mode", "full")):
            for judges in (1, 2):
                self.clock.now = START
                stub = Stub(self.clock, (500.0, None))
                status, doc, err = self._live(stub, "--max-seconds", "30", *extra, judges=judges)
                self.assertEqual((status, stub.timeouts, self.clock.now), (0, [30.0], START + 30.0), err)
                self.assertEqual(doc["adaptive_stop"]["stop_reason"], live_judge.REASON_TIME_LIMIT)
                self.assertEqual((doc["order"]["ratings"], err.count("Set aside")), ([], 0))
                self.assertEqual([row["error_code"] for row in self._attempts()], ["TIMEOUT"])

    def test_the_ratings_before_the_cap_are_kept(self):
        stub = Stub(self.clock, (20.0, None), (500.0, None))
        status, doc, err = self._live(stub, "--max-seconds", "30", "--reads", "3")
        self.assertEqual((status, stub.timeouts), (0, [30.0, 10.0]), err)
        self.assertEqual(len(doc["order"]["ratings"]), 1)
        self.assertEqual(doc["adaptive_stop"]["stop_reason"], live_judge.REASON_TIME_LIMIT)

    def test_a_late_reply_is_in_the_journal_and_not_in_the_order(self):
        stub = Stub(self.clock, (31.0, None), enforce=False)
        status, doc, err = self._live(stub, "--max-seconds", "30", "--reads", "2")
        self.assertEqual((status, len(stub.timeouts), doc["order"]["ratings"]), (0, 1, []), err)
        row, = self._attempts()
        self.assertEqual((row["error_code"], row["category"]), ("LATE", None))
        self.assertEqual(row["provenance"]["reply_sha256"], hashlib.sha256(b"STAGE: 10").hexdigest())

    def test_a_judge_that_fails_before_the_cap_is_still_set_aside(self):
        stub = Stub(self.clock, (1.0, TIMED_OUT), (1.0, TIMED_OUT), (1.0, None))
        _status, doc, err = self._live(stub, "--max-seconds", "30", "--reads", "1", judges=2)
        self.assertIn("Set aside for this run after a failed read: %s (TIMEOUT)" % self.judges[0], err)
        self.assertEqual([row["identity"] for row in doc["order"]["ratings"]], self.judges[1:2])


if __name__ == "__main__":
    unittest.main()
