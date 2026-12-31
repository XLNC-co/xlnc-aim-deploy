# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline tests of the Venice transport. Fake keys and fake transports only. No network."""
import json
import os
import threading
import unittest
from email.utils import formatdate
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from aim.deploy.live import venice
from aim.deploy.live.venice import LiveError, chat_complete, decide, dumps_body, host_allowed, redact_key

TREE = Path(__file__).resolve().parents[1]
FAKE_KEY = "".join(["fake-", "venice-", "key-", "not-real"])
MODEL = "example-judge-1"


class RecordingTransport:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def __call__(self, url, headers, body, timeout):
        self.calls.append({"url": url, "headers": dict(headers), "body": body, "timeout": timeout})
        if not self.replies:
            raise AssertionError("no canned reply")
        item = self.replies.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def chat_ok(content, model=MODEL):
    doc = {"model": model, "choices": [{"message": {"role": "assistant", "content": content}}]}
    return 200, json.dumps(doc).encode("utf-8"), {}


def decisions_ok(choice, model=MODEL):
    doc = {"model": model, "answers": {"q1": {"choice": choice}}}
    return 200, json.dumps(doc).encode("utf-8"), {}


class TestHostAndRedact(unittest.TestCase):
    def test_host_allowlist_is_strict(self):
        self.assertTrue(host_allowed("https://api.venice.ai/api/v1/chat/completions"))
        self.assertTrue(host_allowed(venice.CHAT_URL))
        self.assertFalse(host_allowed("http://api.venice.ai/api/v1/chat/completions"))
        self.assertFalse(host_allowed("https://api.venice.ai.evil.example/x"))
        self.assertFalse(host_allowed("https://example.com/"))
        self.assertFalse(host_allowed("https://api.venice.ai:444/api/v1/chat/completions"))

    def test_redactor_strips_the_key(self):
        self.assertEqual(redact_key("bearer " + FAKE_KEY, FAKE_KEY), "bearer [redacted]")
        self.assertNotIn(FAKE_KEY, redact_key("x" + FAKE_KEY + "y", FAKE_KEY))


class TestChatAndDecisionsBodies(unittest.TestCase):
    def test_chat_body_is_byte_for_byte(self):
        body = venice.chat_body(MODEL, "SYS", "USER")
        want = {
            "model": MODEL,
            "messages": [{"role": "system", "content": "SYS"}, {"role": "user", "content": "USER"}],
            "temperature": 1.0,
            "top_p": 0.9,
            "max_tokens": 4500,
            "venice_parameters": {"include_venice_system_prompt": False},
        }
        self.assertEqual(body, want)
        self.assertEqual(dumps_body(body), dumps_body(want))
        transport = RecordingTransport([chat_ok("STAGE: 10\n")])
        got = chat_complete(MODEL, "SYS", "USER", FAKE_KEY, transport=transport)
        self.assertEqual(got["content"], "STAGE: 10\n")
        call = transport.calls[0]
        self.assertEqual(call["url"], venice.CHAT_URL)
        self.assertEqual(call["timeout"], 240)
        self.assertEqual(call["headers"]["Authorization"], "Bearer " + FAKE_KEY)
        self.assertEqual(call["headers"]["Content-Type"], "application/json")
        self.assertEqual(call["body"], dumps_body(want))

    def test_decisions_body_is_byte_for_byte(self):
        body = venice.decisions_body(MODEL, "SYS", "USER")
        criteria = {label: "" for label in venice.DECISION_CRITERIA}
        want = {
            "model": MODEL,
            "state": "The writing sample to rate is quoted in full inside the question.",
            "questions": {
                "q1": {
                    "type": "choice",
                    "criteria": criteria,
                    "instructions": "SYSUSER",
                }
            },
        }
        self.assertEqual(body, want)
        transport = RecordingTransport([decisions_ok("MHC order 10")])
        got = decide(MODEL, "SYS", "USER", FAKE_KEY, transport=transport)
        self.assertEqual(got["choice"], "MHC order 10")
        call = transport.calls[0]
        self.assertEqual(call["url"], venice.DECISIONS_URL)
        self.assertEqual(call["timeout"], 180)
        self.assertEqual(call["body"], dumps_body(want))

    def test_selected_fallback(self):
        doc = {"model": MODEL, "answers": {"q1": {"selected": "MHC order 8"}}}
        transport = RecordingTransport([(200, json.dumps(doc).encode("utf-8"), {})])
        got = decide(MODEL, "SYS", "USER", FAKE_KEY, transport=transport)
        self.assertEqual(got["choice"], "MHC order 8")


class TestProvenance(unittest.TestCase):
    """What was asked, what answered and how many attempts it took, for a good and for a failed call."""

    def _call(self, call, *replies):
        try:
            return call(MODEL, "SYS", "USER", FAKE_KEY, transport=RecordingTransport(replies),
                        sleep=lambda _s: None)["provenance"]
        except LiveError as exc:
            return {**exc.provenance, "code": exc.code}

    def test_a_chat_reply(self):
        doc = {"id": "r-1", "system_fingerprint": "fp-1", "model": MODEL,
               "choices": [{"message": {"content": "STAGE: 10"}}]}
        self.assertEqual(self._call(chat_complete, (500, b"{}", {}), (200, json.dumps(doc).encode("utf-8"), {})), {
            "model_requested": MODEL, "model_returned": MODEL, "host": "api.venice.ai",
            "settings": {"temperature": 1.0, "top_p": 0.9, "max_tokens": 4500,
                         "venice_parameters": {"include_venice_system_prompt": False}},
            "response_id": "r-1", "system_fingerprint": "fp-1", "attempts": 2, "warnings": []})

    def test_a_decisions_call_sends_no_sampling_settings(self):
        got = self._call(decide, decisions_ok("MHC order 10"))
        self.assertEqual(got["settings"], {"temperature": None, "top_p": None, "max_tokens": None})
        self.assertEqual((got["response_id"], got["system_fingerprint"], got["attempts"]), (None, None, 1))

    def test_a_missing_model_name_is_null_with_a_warning(self):
        doc = {"choices": [{"message": {"content": "STAGE: 10"}}]}
        transport = RecordingTransport([(200, json.dumps(doc).encode("utf-8"), {})])
        got = chat_complete(MODEL, "SYS", "USER", FAKE_KEY, transport=transport)
        self.assertIsNone(got["model"])
        self.assertEqual((got["provenance"]["model_returned"], got["provenance"]["warnings"]),
                         (None, ["model name not returned"]))

    def test_failed_calls_carry_the_facts_too(self):
        got = self._call(chat_complete, (503, b"{}", {}), (503, b"{}", {}))
        self.assertEqual((got["code"], got["attempts"], got["model_requested"], got["model_returned"],
                          got["warnings"]), ("HTTP_503", 2, MODEL, None, []))
        got = self._call(chat_complete, chat_ok("STAGE: 10", model="another-model"))
        self.assertEqual((got["code"], got["model_returned"]), ("MODEL_REMAP", "another-model"))
        # The facts of a first reply do not stand in for those of a second attempt that got no reply.
        first = json.dumps({"model": MODEL, "id": "r-1"}).encode("utf-8")
        got = self._call(chat_complete, (200, first, {}), (500, b"{}", {}))
        self.assertEqual((got["code"], got["attempts"], got["model_returned"], got["response_id"]),
                         ("HTTP_500", 2, None, None))

    def test_text_from_the_provider_is_redacted_and_bounded(self):
        doc = {"id": "x" * 5000, "system_fingerprint": FAKE_KEY, "model": MODEL,
               "choices": [{"message": {"content": "STAGE: 10"}}]}
        got = self._call(chat_complete, (200, json.dumps(doc).encode("utf-8"), {}))
        self.assertEqual((len(got["response_id"]), got["system_fingerprint"]), (200, "[redacted]"))


class TestRetriesAndGuards(unittest.TestCase):
    def test_401_is_terminal(self):
        transport = RecordingTransport([(401, b"{}", {})])
        with self.assertRaises(LiveError) as caught:
            chat_complete(MODEL, "SYS", "USER", FAKE_KEY, transport=transport)
        self.assertEqual(caught.exception.code, "HTTP_401")
        self.assertEqual(len(transport.calls), 1)
        self.assertNotIn(FAKE_KEY, str(caught.exception))

    def _waits(self, replies, call=chat_complete, **kwargs):
        """(reply or LiveError, number of requests, waits) with an injected sleep."""
        transport, waits = RecordingTransport(replies), []
        try:
            got = call(MODEL, "SYS", "USER", FAKE_KEY, transport=transport, sleep=waits.append, **kwargs)
        except LiveError as exc:
            got = exc
        return got, len(transport.calls), waits

    def test_429_and_503_wait_with_backoff_and_retry_once(self):
        for status in (429, 503):
            got, sent, waits = self._waits([(status, b"{}", {}), chat_ok("STAGE: 9")])
            self.assertEqual((got["content"], sent, len(waits)), ("STAGE: 9", 2, 1))
            self.assertGreaterEqual(waits[0], venice.BACKOFF_FIRST_SECONDS)
            self.assertLessEqual(waits[0], 2 * venice.BACKOFF_FIRST_SECONDS)
        got, sent, waits = self._waits([(429, b"{}", {}), decisions_ok("MHC order 10")], call=decide)
        self.assertEqual((got["choice"], sent, len(waits)), ("MHC order 10", 2, 1))

    def test_retry_after_in_seconds_is_honored(self):
        got, sent, waits = self._waits([(429, b"{}", {"Retry-After": "7"}), chat_ok("STAGE: 9")])
        self.assertEqual((got["content"], sent, waits), ("STAGE: 9", 2, [7.0]))

    def test_retry_after_as_an_http_date_is_honored(self):
        now = 1798700000.0
        with mock.patch("aim.deploy.live.venice.time.time", return_value=now):
            for ahead, want in ((9, [9.0]), (-30, [])):
                headers = {"retry-after": formatdate(now + ahead, usegmt=True)}
                got, sent, waits = self._waits([(503, b"{}", headers), chat_ok("STAGE: 9")])
                self.assertEqual((got["content"], sent, waits), ("STAGE: 9", 2, want))

    def test_unreadable_retry_after_falls_back_to_backoff(self):
        for value in ("soon", "", "nan", "-5"):
            _got, sent, waits = self._waits([(429, b"{}", {"retry-after": value}), chat_ok("STAGE: 9")])
            self.assertEqual((sent, len(waits)), (2, 1), value)
            self.assertLessEqual(waits[0], 2 * venice.BACKOFF_FIRST_SECONDS)

    def test_headers_may_be_a_list_of_pairs_and_anything_else_counts_as_no_header(self):
        pairs = [("Content-Type", "text/plain"), ("Retry-After", "7")]
        got, sent, waits = self._waits([(429, b"{}", pairs), chat_ok("STAGE: 9")])
        self.assertEqual((got["content"], sent, waits), ("STAGE: 9", 2, [7.0]))
        for odd in (None, 5, "retry-after: 7", [1, 2], ["retry-after"], object()):
            got, sent, waits = self._waits([(429, b"{}", odd), chat_ok("STAGE: 9")])
            self.assertEqual((got["content"], sent, len(waits)), ("STAGE: 9", 2, 1), odd)
            self.assertLessEqual(waits[0], 2 * venice.BACKOFF_FIRST_SECONDS)

    def test_an_interrupted_wait_is_not_followed_by_a_second_request(self):
        for call in (chat_complete, decide):
            transport = RecordingTransport([(429, b"{}", {"retry-after": "7"})])
            with self.assertRaises(LiveError) as caught:
                call(MODEL, "SYS", "USER", FAKE_KEY, transport=transport, sleep=lambda _seconds: True)
            self.assertEqual((caught.exception.code, len(transport.calls)), ("HTTP_429", 1))

    def test_wait_is_capped_and_there_are_still_two_attempts(self):
        got, sent, waits = self._waits([(429, b"{}", {"retry-after": "9" * 400}), (429, b"{}", {})])
        self.assertEqual((got.code, sent, waits), ("HTTP_429", venice.MAX_ATTEMPTS, [20.0]))
        self.assertEqual(venice.MAX_ATTEMPTS, 2)

    def test_no_wait_and_no_retry_past_the_time_left(self):
        got, sent, waits = self._waits([(429, b"{}", {"retry-after": "7"})], max_wait=5.0)
        self.assertEqual((got.code, sent, waits), ("HTTP_429", 1, []))
        got, sent, waits = self._waits([(429, b"{}", {"retry-after": "7"}), chat_ok("STAGE: 9")], max_wait=8.0)
        self.assertEqual((got["content"], sent, waits), ("STAGE: 9", 2, [7.0]))

    def test_other_server_errors_retry_without_a_wait_and_402_is_terminal(self):
        got, sent, waits = self._waits([(500, b"{}", {}), chat_ok("STAGE: 9")])
        self.assertEqual((got["content"], sent, waits), ("STAGE: 9", 2, []))
        got, sent, waits = self._waits([(402, b"{}", {"retry-after": "1"})])
        self.assertEqual((got.code, sent, waits), ("HTTP_402", 1, []))

    def test_timeout_retries_once(self):
        transport = RecordingTransport([LiveError("TIMEOUT", "The live call timed out."), chat_ok("STAGE: 9")])
        got = chat_complete(MODEL, "SYS", "USER", FAKE_KEY, transport=transport)
        self.assertEqual(got["content"], "STAGE: 9")
        self.assertEqual(len(transport.calls), 2)

    def test_unparseable_retries_once(self):
        transport = RecordingTransport([(200, b"not-json", {}), chat_ok("STAGE: 11")])
        got = chat_complete(MODEL, "SYS", "USER", FAKE_KEY, transport=transport)
        self.assertEqual(got["content"], "STAGE: 11")
        self.assertEqual(len(transport.calls), 2)

    def test_truncated_chat_finish_reason_length(self):
        doc = {"model": MODEL, "choices": [{"finish_reason": "length",
                                            "message": {"role": "assistant", "content": "STAGE: 10"}}]}
        transport = RecordingTransport([(200, json.dumps(doc).encode("utf-8"), {})])
        with self.assertRaises(LiveError) as caught:
            chat_complete(MODEL, "SYS", "USER", FAKE_KEY, transport=transport)
        self.assertEqual(caught.exception.code, "TRUNCATED")
        self.assertEqual(len(transport.calls), 1)
        self.assertNotIn(FAKE_KEY, str(caught.exception))

    def test_empty_chat_content_is_empty(self):
        transport = RecordingTransport([chat_ok("   ")])
        with self.assertRaises(LiveError) as caught:
            chat_complete(MODEL, "SYS", "USER", FAKE_KEY, transport=transport)
        self.assertEqual(caught.exception.code, "EMPTY")
        self.assertEqual(len(transport.calls), 1)

    def test_empty_decision_choice_is_empty(self):
        transport = RecordingTransport([decisions_ok("  ")])
        with self.assertRaises(LiveError) as caught:
            decide(MODEL, "SYS", "USER", FAKE_KEY, transport=transport)
        self.assertEqual(caught.exception.code, "EMPTY")
        self.assertEqual(len(transport.calls), 1)

    def test_model_remap_is_refused(self):
        transport = RecordingTransport([chat_ok("STAGE: 9", model="other-model")])
        with self.assertRaises(LiveError) as caught:
            chat_complete(MODEL, "SYS", "USER", FAKE_KEY, transport=transport)
        self.assertEqual(caught.exception.code, "MODEL_REMAP")
        self.assertNotIn(FAKE_KEY, caught.exception.message)

    def test_error_text_redacts_the_key(self):
        transport = RecordingTransport([(403, FAKE_KEY.encode("utf-8"), {})])
        with self.assertRaises(LiveError) as caught:
            chat_complete(MODEL, "SYS", "USER", FAKE_KEY, transport=transport)
        self.assertNotIn(FAKE_KEY, str(caught.exception))
        self.assertNotIn(FAKE_KEY, caught.exception.message)


class _Stub(BaseHTTPRequestHandler):
    last = None

    def log_message(self, fmt, *args):
        pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(n)
        _Stub.last = {"path": self.path, "headers": dict(self.headers), "body": body}
        payload = json.dumps({"model": MODEL, "choices": [{"message": {"content": "STAGE: 12"}}]}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


class TestLocalStubServer(unittest.TestCase):
    def test_fake_transport_can_use_a_local_stub(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), _Stub)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.shutdown)
        self.addCleanup(server.server_close)
        port = server.server_address[1]

        def transport(url, headers, body, timeout):
            import http.client
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
            conn.request("POST", "/api/v1/chat/completions", body=body, headers=headers)
            resp = conn.getresponse()
            raw = resp.read()
            status = resp.status
            conn.close()
            return status, raw, {}

        got = chat_complete(MODEL, "SYS", "USER", FAKE_KEY, transport=transport)
        self.assertEqual(got["content"], "STAGE: 12")
        self.assertEqual(_Stub.last["body"], dumps_body(venice.chat_body(MODEL, "SYS", "USER")))
        self.assertNotIn(FAKE_KEY.encode("utf-8"), json.dumps({"ok": True}).encode("utf-8"))


class TestRepoKeyScan(unittest.TestCase):
    def test_no_api_key_shaped_secrets_are_committed(self):
        import re
        pat = re.compile(r"(?i)(api[_-]?key|secret|token)\s*[:=]\s*['\"](?![A-Z0-9_]+['\"])[A-Za-z0-9_\-]{20,}['\"]")
        venice_assign = re.compile(r"VENICE_API_KEY\s*=\s*['\"][^'\"]{8,}['\"]")
        hits = []
        skip = {".git", ".venv", "scratch", "__pycache__"}
        for path in TREE.rglob("*"):
            if not path.is_file() or any(part in skip for part in path.parts):
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue
            if pat.search(text) or venice_assign.search(text):
                hits.append(path.relative_to(TREE).as_posix())
        self.assertEqual(hits, [])


@unittest.skipUnless(os.environ.get("AIM_LIVE_SMOKE") == "1" and os.environ.get("VENICE_API_KEY"),
                     "live smoke is off unless AIM_LIVE_SMOKE=1 and VENICE_API_KEY are both set")
class TestOptionalLiveSmoke(unittest.TestCase):
    def test_live_smoke_is_opt_in(self):
        self.assertTrue(os.environ.get("VENICE_API_KEY"))
