# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline checks of the opt-in anonymous first-score count. The sender is always replaced; no socket is opened."""
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))

from aim.deploy import telemetry as T  # noqa: E402
from aim.deploy._build import VERSION  # noqa: E402

ORDER = TREE / "data" / "seat_orders" / "order_l10.json"


class Recorder:
    def __init__(self, fail=False, delay=0.0):
        self.calls = []
        self.fail = fail
        self.delay = delay

    def __call__(self, url, body, timeout):
        self.calls.append((url, body, timeout))
        if self.delay:
            time.sleep(self.delay)
        if self.fail:
            raise OSError("no network")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.env = {"HOME": str(self.home), "AIM_DEPLOY_HOME": str(self.home / "cfg")}
        # Any real network attempt fails the test.
        self.patches = [
            mock.patch("socket.socket.connect", side_effect=AssertionError("a socket was opened")),
            mock.patch("socket.create_connection", side_effect=AssertionError("a socket was opened")),
            mock.patch.object(T, "_post", side_effect=AssertionError("the real sender was called")),
            mock.patch("urllib.request.urlopen", side_effect=AssertionError("a network request was made")),
            mock.patch.object(T, "PLACEHOLDER", False),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        self.tmp.cleanup()

    def state(self):
        return T.read_state(self.env)

    def cli(self, *args, env=None, stdin=None):
        e = {"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1"}
        e.update(self.env)
        e.update(env or {})
        return subprocess.run([sys.executable, "-B", "-m", "aim.deploy.tools.telemetry", *args], cwd=str(TREE),
                              env=e, input=stdin, capture_output=True, timeout=60)

    def score(self, env=None):
        e = {"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1"}
        e.update(self.env)
        e.update(env or {})
        return subprocess.run([sys.executable, "-B", "-m", "aim.deploy.tools.score_order", "--order", str(ORDER),
                               "--format", "json"], cwd=str(TREE), env=e, capture_output=True, timeout=120)


class TestDefaultOff(Base):
    def test_default_is_off_and_nothing_is_sent(self):
        self.assertIsNone(self.state()["consent"])
        rec = Recorder()
        T.note_score_completed(self.env, sender=rec)
        self.assertEqual(rec.calls, [])
        self.assertFalse(self.state()["sent"])

    def test_answer_no_sends_nothing(self):
        T.ui_answer("no", self.env)
        rec = Recorder()
        T.note_score_completed(self.env, sender=rec)
        self.assertEqual(rec.calls, [])

    def test_shipped_endpoint_is_enabled(self):
        import subprocess as sp
        code = "from aim.deploy import telemetry as T; print(repr(T.PLACEHOLDER)); print(T.ENDPOINT)"
        out = sp.run([sys.executable, "-B", "-c", code], cwd=str(TREE), capture_output=True, text=True,
                     env={"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1", "HOME": str(self.home)}, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.splitlines(), ["False", "https://ping.xlnc.co/v1/first-score"])
        status = self.cli("status")
        self.assertEqual(status.returncode, 0, status.stderr)
        self.assertIn(b"Address: https://ping.xlnc.co/v1/first-score" + bytes([10]), status.stdout)
        self.assertNotIn(b"placeholder", status.stdout)

    def test_shipped_setting_uses_the_default_sender_once_after_yes(self):
        with mock.patch.object(T, "_post") as sent:
            T.note_score_completed(self.env)
            sent.assert_not_called()
            T.ui_answer("yes", self.env)
            T.note_score_completed(self.env)
            T.note_score_completed(self.env)
            sent.assert_called_once_with("https://ping.xlnc.co/v1/first-score", T.payload_bytes(), T.TIMEOUT_SECONDS)

    def test_placeholder_endpoint_sends_nothing_even_after_yes(self):
        T.ui_answer("yes", self.env)
        with mock.patch.object(T, "PLACEHOLDER", True):
            self.assertIsNone(T.send_in_background(self.env))
        self.assertFalse(self.state()["sent"])


class TestNonInteractive(Base):
    def test_no_terminal_means_no_question_and_no_answer(self):
        T.ask_on_first_run(self.env, tty=None)
        with mock.patch.object(T, "_open_tty", return_value=None):
            T.ask_on_first_run(self.env)
        self.assertEqual(self.state(), {"consent": None, "asked": False, "sent": False})

    def test_score_order_without_a_terminal_does_not_ask_and_does_not_send(self):
        out = self.score()
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertNotIn(b"anonymous count", out.stderr.lower())
        self.assertNotIn(b"anonymous count", out.stdout.lower())
        self.assertFalse(T.state_path(self.env).exists())

    def test_enter_or_any_other_answer_means_no(self):
        for typed in ("\n", "\n\n", "no\n", "maybe\n", "YES PLEASE\n", ""):
            with self.subTest(typed=typed):
                p = T.state_path(self.env)
                if p.exists():
                    p.unlink()
                writer = io.StringIO()
                T.ask_on_first_run(self.env, tty=(io.StringIO(typed), writer))
                self.assertEqual(self.state()["consent"], "no", typed)
                self.assertIn("off unless you say yes", writer.getvalue())
                self.assertIn('{"event": "first_score_completed", "version": "%s"}' % VERSION, writer.getvalue())

    def test_only_yes_turns_it_on_and_it_is_asked_once(self):
        writer = io.StringIO()
        T.ask_on_first_run(self.env, tty=(io.StringIO("yes\n"), writer))
        self.assertEqual(self.state()["consent"], "yes")
        writer2 = io.StringIO()
        T.ask_on_first_run(self.env, tty=(io.StringIO("no\n"), writer2))
        self.assertEqual(writer2.getvalue(), "")
        self.assertEqual(self.state()["consent"], "yes")


class TestOptOutEnvironment(Base):
    def test_opt_out_variables_win_over_yes(self):
        T.ui_answer("yes", self.env)
        for extra in ({"AIM_DEPLOY_TELEMETRY": "0"}, {"AIM_DEPLOY_TELEMETRY": "off"}, {"DO_NOT_TRACK": "1"},
                      {"CI": "true"}, {"CI": "1"}, {"GITHUB_ACTIONS": "true"}):
            with self.subTest(extra=extra):
                env = dict(self.env, **extra)
                rec = Recorder()
                T.note_score_completed(env, sender=rec)
                self.assertEqual(rec.calls, [])
                writer = io.StringIO()
                T.ask_on_first_run(env, tty=(io.StringIO("yes\n"), writer))
                self.assertEqual(writer.getvalue(), "")
        self.assertFalse(self.state()["sent"])

    def test_do_not_track_zero_is_not_an_opt_out(self):
        self.assertIsNone(T.opt_out_reason(dict(self.env, DO_NOT_TRACK="0")))
        self.assertIsNone(T.opt_out_reason(dict(self.env, CI="")))


class TestCommand(Base):
    def test_on_off_status(self):
        out = self.cli("status")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn(b"Anonymous first-score count: off", out.stdout)
        self.assertEqual(self.cli("on").returncode, 0)
        self.assertEqual(self.state()["consent"], "yes")
        self.assertIn(b"Anonymous first-score count: on", self.cli("status").stdout)
        self.assertEqual(self.cli("off").returncode, 0)
        self.assertEqual(self.state()["consent"], "no")
        self.assertIn(b"Anonymous first-score count: off", self.cli("status").stdout)
        self.assertIn(b"Kept off by the environment: DO_NOT_TRACK=1", self.cli("status", env={"DO_NOT_TRACK": "1"}).stdout)
        self.cli("on")
        self.assertIn(b"Anonymous first-score count: off", self.cli("status", env={"AIM_DEPLOY_TELEMETRY": "0"}).stdout)

    def test_bad_arguments_are_refused(self):
        out = self.cli("maybe")
        self.assertEqual(out.returncode, 64)
        self.assertIn(b"Usage:", self.cli("--help").stdout)


class TestPayloadAndOnce(Base):
    def test_payload_is_exactly_two_fields(self):
        T.ui_answer("yes", self.env)
        rec = Recorder()
        T.note_score_completed(self.env, sender=rec)
        self.assertEqual(len(rec.calls), 1)
        url, body, timeout = rec.calls[0]
        self.assertEqual(url, T.ENDPOINT)
        self.assertEqual(json.loads(body), {"event": "first_score_completed", "version": VERSION})
        self.assertEqual(set(json.loads(body)), {"event", "version"})
        self.assertLessEqual(timeout, 2.0)

    def test_sent_at_most_once(self):
        T.ui_answer("yes", self.env)
        rec = Recorder()
        for _ in range(3):
            T.note_score_completed(self.env, sender=rec)
        self.assertEqual(len(rec.calls), 1)
        T.ui_answer("no", self.env)
        T.ui_answer("yes", self.env)
        T.note_score_completed(self.env, sender=rec)
        self.assertEqual(len(rec.calls), 1)

    def test_network_failure_is_silent_and_not_retried(self):
        T.ui_answer("yes", self.env)
        rec = Recorder(fail=True)
        T.note_score_completed(self.env, sender=rec)
        self.assertEqual(len(rec.calls), 1)
        T.note_score_completed(self.env, sender=rec)
        self.assertEqual(len(rec.calls), 1)

    def test_slow_sender_does_not_hold_the_run_past_the_timeout(self):
        T.ui_answer("yes", self.env)
        rec = Recorder(delay=10)
        start = time.monotonic()
        T.note_score_completed(self.env, sender=rec)
        self.assertLess(time.monotonic() - start, T.TIMEOUT_SECONDS + 1.5)

    def test_unwritable_state_never_raises(self):
        env = dict(self.env, AIM_DEPLOY_HOME="/proc/aim-deploy-cannot-write")
        T.note_score_completed(env, sender=Recorder())
        T.ask_on_first_run(env, tty=(io.StringIO("yes\n"), io.StringIO()))


class TestUiChild(Base):
    def test_the_apps_scoring_child_never_asks_or_sends(self):
        child_env = {"PATH": "/usr/bin:/bin", "HOME": str(self.home), "PYTHONDONTWRITEBYTECODE": "1", "LC_CTYPE": "C"}
        with mock.patch.object(sys, "argv", ["score_order", "--order", "-"]):
            self.assertTrue(T._ui_child(child_env))
            self.assertFalse(T._ui_child(dict(child_env, SHELL="/bin/bash")))


class TestDocs(Base):
    def test_readme_privacy_and_help_describe_the_count(self):
        for name in ("README.md", "docs/PRIVACY.md", "aim/deploy/tools/score_order.py"):
            text = (TREE / name).read_text(encoding="utf-8")
            self.assertIn("python3 -B -m aim.deploy.tools.telemetry", text, name)
            self.assertIn("first_score_completed", text, name)
        html = (TREE / "ui" / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="telemetryAsk"', html)
        self.assertIn('id="telemetryTurnOff"', html)
        self.assertLess(html.index('id="telemetryNo"'), html.index('id="telemetryYes"'))


if __name__ == "__main__":
    unittest.main()
