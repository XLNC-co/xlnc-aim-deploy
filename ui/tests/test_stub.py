# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline tests for the XLNC AIM Deploy local app stub. Run under:
  the command in ui/README.md (Tests); it works on macOS and Linux and removes the scratch files it creates.
Output is deterministic: test names and PASS only, no times, ports or ids."""
import atexit
import contextlib
import http.client
import io
import json
import os
import re
import shutil
import socket
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from aimui import adapter, labels, runner  # noqa: E402
from aimui.adapter import MockProvider, VeniceProvider, make_provider  # noqa: E402
from aimui.brand import BRAND  # noqa: E402
from aimui.judges import OPEN_JUDGES  # noqa: E402
from aimui.keystore import KeyHolder  # noqa: E402
from aimui.server import App, make_server  # noqa: E402

# Sentinel key, assembled at run time so no file holds it whole.
SENTINEL = "".join(["SNTL-k9x2-q7", "m4-ZZ81-w5t3"])
SENTINEL_MID = "".join(["q7", "m4-ZZ81"])
SENTINEL_ENV = "".join(["ENVSNTL-b3v8-", "r2n6-LL40"])
BANNED = ["HOLD_FIX_LANDED", "panel offset fix", "approves lifting the hold", "MODE1_HELD", "HELD_MESSAGE", "RUN_BETWEEN"]   # the Mode 1 hold (ladder.HELD_MESSAGE) never reaches the page
SECRET_SUFFIXES = ("_API_KEY", "_TOKEN", "_SECRET", "_PASSWORD")
TESTTMP = ROOT / "scratch" / "testtmp"
# The live runs of the tests write their journals here, never in the home folder.
os.environ["AIM_RUNS_DIR"] = tempfile.mkdtemp(prefix="aim_ui_runs_")
atexit.register(shutil.rmtree, os.environ["AIM_RUNS_DIR"], ignore_errors=True)
SESSION_HEADER = "X-AIM-Session"
# The made-up token of the apps this client starts. An app started by its entry point makes its own.
TEST_TOKEN = "made_up_session_token_for_tests"


def split_token(text):
    """(the start output with the word TOKEN in place of the session token, the token). Compare the first part only,
    so that no failure message prints the token of a started app."""
    head, mark, rest = text.partition("#token=")
    if not mark:
        return text, None
    token = rest.split()[0]
    return head + mark + "TOKEN" + rest[len(token):], token

# ---- write watcher (key never reaches disk)
WRITES = []
_WATCH = [False]


def _hook(event, args):
    if event == "open" and _WATCH[0]:
        path, mode, flags = args
        wmask = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC
        is_write = (isinstance(mode, str) and any(c in mode for c in "wax+")) or (isinstance(flags, int) and flags & wmask)
        if is_write:
            WRITES.append(str(path))


sys.addaudithook(_hook)


def bring_up_loopback():
    """Inside a fresh network namespace loopback starts down. Bring it up (needs the namespace's own root)."""
    try:
        import fcntl
        import struct
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        ifr = struct.pack("16sH14s", b"lo", 0, b"")
        flags = struct.unpack("16sH14s", fcntl.ioctl(s, 0x8913, ifr))[1]
        if not flags & 1:
            fcntl.ioctl(s, 0x8914, struct.pack("16sH14s", b"lo", flags | 1, b""))
        s.close()
    except OSError:
        pass


class Live:
    """A running local server on an ephemeral port plus a tiny client."""

    def __init__(self, app=None):
        self.log = []
        self.bodies = []
        self.app = app if app is not None else App(log_sink=self.log)
        if self.app.log_sink is None:
            self.app.log_sink = self.log
        if not getattr(self.app, "session_token", None):
            self.app.session_token = TEST_TOKEN
        self.server = make_server(app=self.app)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def req(self, method, path, body=None, headers=None, raw=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        h = {SESSION_HEADER: self.app.session_token}
        h.update(headers or {})
        h = {name: value for name, value in h.items() if value is not None}
        data = raw
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            h.setdefault("Content-Type", "application/json")
        conn.request(method, path, body=data, headers=h)
        r = conn.getresponse()
        payload = r.read()
        hdrs = dict((k.lower(), v) for k, v in r.getheaders())
        conn.close()
        self.bodies.append(payload)
        return r.status, hdrs, payload

    def j(self, method, path, body=None, headers=None, raw=None):
        st, hd, pl = self.req(method, path, body, headers, raw)
        return st, json.loads(pl.decode("utf-8"))

    def wait(self, job, limit=2000):
        import time
        for _ in range(limit):
            st, snap = self.j("GET", "/api/status?job=" + job)
            if snap["status"] in ("done", "canceled", "failed"):
                return snap
            time.sleep(0.005)
        raise AssertionError("job did not finish")

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def good_run(**over):
    body = {"level": "L10", "judge": "mistral-small-3-2-24b-instruct", "severity": 0.5, "text": "A short text to rate."}
    body.update(over)
    return body


class Base(unittest.TestCase):
    def live(self, app=None):
        lv = Live(app)
        self.addCleanup(lv.close)
        return lv

    def keyed(self, app=None):
        lv = self.live(app)
        st, body = lv.j("POST", "/api/key", {"key": SENTINEL})
        self.assertEqual(st, 200)
        return lv


class TestKeyNeverEchoed(Base):
    def test_key_never_echoed(self):
        lv = self.keyed()
        st, cfg = lv.j("GET", "/api/config")
        self.assertEqual(cfg["key"], {"env_name": "VENICE_API_KEY", "key_present": True, "source": "session"})
        st, j = lv.j("GET", "/api/judges")
        self.assertEqual(st, 200)
        st, run = lv.j("POST", "/api/run", good_run(reads=6))
        self.assertEqual(st, 200)
        snap = lv.wait(run["job"])
        self.assertEqual(snap["status"], "done")
        lv.j("POST", "/api/key", {"key": "short"})            # an invalid key must not be echoed either
        lv.j("POST", "/api/key/env", {"name": "NOT_A_KEY_NAME_x"})
        lv.req("GET", "/api/status?job=" + SENTINEL)          # a key in a URL would be logged: it must be redacted
        everything = b"".join(lv.bodies) + "\n".join(lv.log).encode("utf-8")
        self.assertNotIn(SENTINEL.encode(), everything)
        self.assertNotIn(SENTINEL_MID.encode(), everything)
        for part in SENTINEL.split("-"):
            if len(part) >= 6:
                self.assertNotIn(part.encode(), everything)

    def test_env_key_reports_presence_only(self):
        app = App(environ={"VENICE_API_KEY": SENTINEL_ENV})
        lv = self.live(app)
        st, cfg = lv.j("GET", "/api/config")
        self.assertEqual(cfg["key"]["source"], "env")
        self.assertTrue(cfg["key"]["key_present"])
        st, run = lv.j("POST", "/api/run", good_run())
        snap = lv.wait(run["job"])
        everything = b"".join(lv.bodies) + "\n".join(lv.log).encode("utf-8")
        self.assertNotIn(SENTINEL_ENV.encode(), everything)
        self.assertNotIn(b"ENVSNTL", everything)

    def test_redaction_filter(self):
        from aimui.redact import redact
        self.assertEqual(redact("a " + SENTINEL + " b", [SENTINEL]), "a [redacted] b")

    def test_forget_keys(self):
        lv = self.keyed()
        st, body = lv.j("POST", "/api/key/forget", {})
        self.assertEqual(body["key_present"], False)
        st, err = lv.j("GET", "/api/judges")
        self.assertEqual(err["error"]["code"], "NO_KEY")
        st, err = lv.j("POST", "/api/run", good_run())
        self.assertEqual(err["error"]["code"], "NO_KEY")


class TestKeyNeverReachesDisk(Base):
    def test_key_never_reaches_disk(self):
        TESTTMP.mkdir(parents=True, exist_ok=True)
        saved = {}
        for name in ("TMPDIR", "HOME"):
            saved[name] = os.environ.get(name)
            os.environ[name] = str(TESTTMP)
        del WRITES[:]
        try:
            _WATCH[0] = True
            lv = self.keyed()
            st, run = lv.j("POST", "/api/run", good_run(reads=10))
            snap = lv.wait(run["job"])
            lv.j("POST", "/api/key/forget", {})
            lv.j("POST", "/api/key", {"key": SENTINEL})
            st, run = lv.j("POST", "/api/run", good_run(reads=3))
            lv.wait(run["job"])
        finally:
            _WATCH[0] = False
            for name, v in saved.items():
                if v is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = v
        self.assertEqual(WRITES, [], "the app opened a file for writing")
        hits = []
        for dirpath, dirnames, filenames in os.walk(str(ROOT)):
            for fn in filenames:
                p = os.path.join(dirpath, fn)
                try:
                    data = open(p, "rb").read()
                except OSError:
                    continue
                if SENTINEL.encode() in data or SENTINEL_MID.encode() in data:
                    hits.append(p)
        self.assertEqual(hits, [])

    def test_no_key_file_path_in_code(self):
        src = (ROOT / "aimui" / "keystore.py").read_text()
        self.assertNotIn("open(", src)
        self.assertNotIn("write_text", src)
        self.assertNotIn("chmod", src)


class TestBind(Base):
    def test_bind_127_only(self):
        for host in ("0.0.0.0", "", "localhost", "::", "::1", "192.168.1.5"):
            with self.assertRaises(ValueError):
                make_server(host=host)
        lv = self.live()
        self.assertEqual(lv.server.server_address[0], "127.0.0.1")
        s = socket.create_connection(("127.0.0.1", lv.port), timeout=5)
        s.close()

    def test_no_host_option_on_command_line(self):
        from aimui.__main__ import build_parser
        with self.assertRaises(SystemExit):
            build_parser().parse_args(["--host", "0.0.0.0"])

    def test_foreign_host_header_refused(self):
        lv = self.live()
        st, body = lv.j("GET", "/api/config", headers={"Host": "evil.example"})
        self.assertEqual(st, 403)
        st, body = lv.j("POST", "/api/key/forget", {}, headers={"Origin": "http://evil.example"})
        self.assertEqual(st, 403)

    def test_live_flag_starts_the_wizard(self):
        from aimui.__main__ import build_parser
        args = build_parser().parse_args(["--live", "--port", "0"])
        self.assertTrue(args.live)
        self.assertFalse(args.mock)


class TestReads(Base):
    def test_read_count_clamped_to_pack_judge_count(self):
        from aimui.panel import pack_calibrated_summary
        summary = pack_calibrated_summary()
        cap = summary["max_usable_reads"]
        lv = self.keyed()
        st, cfg = lv.j("GET", "/api/config")
        self.assertEqual(st, 200)
        self.assertEqual(cfg["limits"]["reads_max"], cap)
        st, run = lv.j("POST", "/api/run", good_run(reads=1000))
        self.assertEqual(st, 200)
        self.assertEqual(run["reads_requested"], cap)
        self.assertTrue(run["reads_clamped"])
        snap = lv.wait(run["job"])
        self.assertEqual(snap["reads_ok"], cap)
        self.assertGreaterEqual(snap["calls_made"], cap)
        self.assertEqual(snap["report"]["reads"]["requested"], cap)
        self.assertEqual(snap["report"]["reads"]["cap"], cap)
        self.assertEqual(snap["report"]["reads"]["ok"], cap)

    def test_read_default_tracks_cap_and_low_values_clamp_to_1(self):
        from aimui.panel import pack_calibrated_summary
        cap = pack_calibrated_summary()["max_usable_reads"]
        expected_default = min(30, cap)
        lv = self.keyed()
        st, run = lv.j("POST", "/api/run", good_run())
        self.assertEqual(run["reads_requested"], expected_default)
        self.assertEqual(run["reads_clamped"], expected_default != 30)
        lv.wait(run["job"])
        st, run = lv.j("POST", "/api/run", good_run(reads=0))
        self.assertEqual(run["reads_requested"], 1)
        self.assertTrue(run["reads_clamped"])
        lv.wait(run["job"])
        self.assertEqual(runner.clamp_reads(cap, max_reads=cap), (cap, False))
        self.assertEqual(runner.clamp_reads(cap + 1, max_reads=cap), (cap, True))
        self.assertEqual(runner.clamp_reads("12", max_reads=cap), (12, False))

    def test_bad_read_counts_refused(self):
        lv = self.keyed()
        for bad in ("abc", True, 2.5, [], {}, "-3"):
            st, err = lv.j("POST", "/api/run", good_run(reads=bad))
            self.assertEqual(err["error"]["code"], "READS_NOT_NUMBER", repr(bad))

    def test_failed_reads_are_counted(self):
        lv = self.keyed()
        st, run = lv.j("POST", "/api/run", good_run())
        snap = lv.wait(run["job"])
        rd = snap["report"]["reads"]
        self.assertEqual(rd["ok"], min(30, rd["cap"]))
        self.assertGreaterEqual(rd["failed"], 1)
        self.assertEqual(rd["ok"] + rd["failed"], rd["calls_made"])
        self.assertIn("do not count toward the usable-reads cap", rd["note"])

    def test_cancel_and_poll(self):
        reached = threading.Event()
        release = threading.Event()

        def hook(i):
            if i == 0:
                reached.set()
                release.wait(10)

        app = App(provider=MockProvider(after_read=hook))
        lv = self.keyed(app)
        st, run = lv.j("POST", "/api/run", good_run(reads=10))
        self.assertTrue(reached.wait(10))
        st, snap = lv.j("GET", "/api/status?job=" + run["job"])
        self.assertEqual(snap["status"], "running")
        lv.j("POST", "/api/cancel", {"job": run["job"]})
        release.set()
        snap = lv.wait(run["job"])
        self.assertEqual(snap["status"], "canceled")
        self.assertEqual(snap["calls_made"], 1)
        self.assertEqual(snap["report"]["result_label"], "Partial result")  # the read made before Cancel is kept
        st, err = lv.j("POST", "/api/cancel", {"job": "job-999"})
        self.assertEqual(st, 404)


class TestRefusals(Base):
    def test_refusal_wording(self):
        lv = self.keyed()
        st, err = lv.j("POST", "/api/run", good_run(level="L12"))
        self.assertEqual(err["error"]["message"], "L12 is not available for this selection.")
        st, snap_run = lv.j("POST", "/api/run", good_run())
        snap = lv.wait(snap_run["job"])
        self.assertEqual(snap["report"]["level_claim"]["message"],
                         "Level test isn't available in this release. The score and its standard error are shown.")
        self.assertEqual(snap["report"]["level_claim"]["status"], "held")

    def test_every_refusal_is_plain(self):
        for code, msg in labels.REFUSALS.items():
            for word in BANNED:
                self.assertNotIn(word.lower(), msg.lower(), code)
        for key, msg in labels.LABELS.items():
            for word in BANNED:
                self.assertNotIn(word.lower(), msg.lower(), key)
        for key, msg in BRAND.items():
            for word in BANNED:
                self.assertNotIn(word.lower(), msg.lower(), key)

    def test_api_errors_use_only_our_sentences(self):
        lv = self.live()
        seen = []
        seen.append(lv.j("POST", "/api/run", good_run())[1])                     # no key
        lv.j("POST", "/api/key", {"key": SENTINEL})
        for over in ({"level": "L12"}, {"level": "L99"}, {"judge": "not-an-open-judge-9"}, {"severity": None},
                     {"severity": "abc"}, {"severity": True}, {"text": "  "}, {"text": "x" * 20001}, {"reads": "q"}):
            seen.append(lv.j("POST", "/api/run", good_run(**over))[1])
        seen.append(lv.j("POST", "/api/key", {"key": "x"})[1])
        seen.append(lv.j("POST", "/api/key", raw=b"{not json", headers={"Content-Type": "application/json"})[1])
        seen.append(lv.j("POST", "/api/run", raw=b'{"severity": NaN}', headers={"Content-Type": "application/json"})[1])
        seen.append(lv.j("GET", "/api/nope")[1])
        seen.append(lv.j("GET", "/api/status?job=zzz")[1])
        codes = []
        for body in seen:
            err = body["error"]
            self.assertEqual(err["message"], labels.REFUSALS[err["code"]])
            codes.append(err["code"])
        self.assertEqual(codes, ["NO_KEY", "L12_NOT_COVERED", "LEVEL_UNKNOWN", "JUDGE_NOT_IN_PACK", "SEVERITY_MISSING",
                                 "SEVERITY_NOT_NUMBER", "SEVERITY_NOT_NUMBER", "TEXT_EMPTY", "TEXT_TOO_LONG",
                                 "READS_NOT_NUMBER", "KEY_INVALID", "BAD_REQUEST", "BAD_REQUEST", "NOT_FOUND",
                                 "JOB_NOT_FOUND"])

    def test_customer_visible_files_have_no_banned_words(self):
        for name in ("index.html", "app.js", "wizard.css"):
            text = (ROOT / "static" / name).read_text()
            for word in BANNED:
                self.assertNotIn(word.lower(), text.lower(), name)


class TestJudges(Base):
    def test_only_the_three_open_judges(self):
        self.assertEqual(OPEN_JUDGES, ("mistral-small-3-2-24b-instruct", "z-ai-glm-5-3-flash", "deepseek-v4-1-flash-1017"))
        lv = self.keyed()
        st, body = lv.j("GET", "/api/judges")
        self.assertEqual([j["id"] for j in body["judges"]], list(OPEN_JUDGES))
        self.assertEqual(body["caption"], "The three judges of this mock wizard")
        self.assertEqual(sorted(MockProvider.CANNED.keys()), sorted(OPEN_JUDGES))

    def test_listing_with_extra_ids_is_filtered(self):
        listing = ["not-an-open-judge-9", "z-ai-glm-5-3-flash", "another-model-3-1"]
        lv = self.keyed(App(provider=MockProvider(listing=listing)))
        st, body = lv.j("GET", "/api/judges")
        self.assertEqual([j["id"] for j in body["judges"]], ["z-ai-glm-5-3-flash"])
        st, err = lv.j("POST", "/api/run", good_run(judge="deepseek-v4-1-flash-1017"))
        self.assertEqual(err["error"]["code"], "JUDGE_NOT_REACHABLE")
        st, err = lv.j("POST", "/api/run", good_run(judge="not-an-open-judge-9"))
        self.assertEqual(err["error"]["code"], "JUDGE_NOT_IN_PACK")

    def test_listing_failure_pauses_with_plain_reason(self):
        lv = self.keyed(App(provider=MockProvider(listing_fails=True)))
        st, err = lv.j("GET", "/api/judges")
        self.assertEqual(st, 503)
        self.assertEqual(err["error"]["code"], "LISTING_FAILED")

    def test_judge_id_tokens_in_shipped_files_are_the_three(self):
        pat = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9.]+){2,}")
        allowed = set(OPEN_JUDGES)
        offenders = []
        files = list((ROOT / "aimui").glob("*.py")) + list((ROOT / "static").glob("*")) + [ROOT / "start.sh"]
        for p in files:
            if p.name == "styles.css":
                continue
            for tok in pat.findall(p.read_text()):
                if any(ch.isdigit() for ch in tok) and tok not in allowed:
                    offenders.append((p.name, tok))
        self.assertEqual(offenders, [])

    def test_no_cut_scores_or_calibration_data_files(self):
        names = sorted(p.name for p in ROOT.rglob("*") if p.is_file() and "scratch" not in p.parts)
        for n in names:
            self.assertFalse(n.startswith("cut_se"), n)
            self.assertFalse("step_values" in n, n)
        src = (ROOT / "aimui" / "scoring.py").read_text().lower()
        self.assertNotIn("cut =", src)


class TestReport(Base):
    def test_report_carries_all_required_labels(self):
        lv = self.keyed()
        st, run = lv.j("POST", "/api/run", good_run())
        rep = lv.wait(run["job"])["report"]
        lab = rep["labels"]
        self.assertEqual(lab["trial"], "COMMUNITY / UNSIGNED. Signed, maintained calibration updates and additional scales are available from XLNC (https://xlnc.co/aim-deploy / matt@xlnc.co).")
        self.assertNotIn("coverage", lab)
        self.assertEqual(lab["l12_state"], "L12: not measured.")
        self.assertIn("No stopping test was run.", lab["stop_status"])
        self.assertIn("EXAMPLE SEVERITY", lab["example_severity"])
        self.assertIn("PLACEHOLDER", lab["scoring_placeholder"])
        self.assertIn("standard_error", rep["score"])
        self.assertEqual(rep["level_claim"]["status"], "held")

    def test_severity_sign_is_not_hard_coded(self):
        lv = self.keyed()
        out = []
        for sev in (0.5, -0.5):
            st, run = lv.j("POST", "/api/run", good_run(severity=sev))
            rep = lv.wait(run["job"])["report"]
            out.append((rep["score"]["location"], rep["score"]["standard_error"], rep["severity_sign"], rep["severity_entered"]))
        self.assertEqual(out[0][:3], out[1][:3])
        self.assertEqual(out[0][2], "Positive means a harsh judge. The scorer takes the negative of this value; this preview's placeholder score does not use severities.")
        self.assertEqual((out[0][3], out[1][3]), (0.5, -0.5))

    def test_extreme_state_has_no_location(self):
        from aimui.scoring import placeholder_score
        self.assertEqual(placeholder_score([4, 4, 4])["location"], None)
        self.assertEqual(placeholder_score([4, 4, 4])["state"], "EXTREME")
        self.assertEqual(placeholder_score([])["state"], "NO_SCOREABLE_READS")


class TestProviderAndHeaders(Base):
    def test_live_call_is_unimplemented_and_makes_no_socket_call(self):
        calls = []
        orig = socket.socket.connect

        def spy(self_, *a, **k):
            calls.append(a)
            raise OSError("blocked in test")

        socket.socket.connect = spy
        seen = []

        def transport(url, headers, body, timeout):
            seen.append(url)
            doc = json.loads(body.decode("utf-8"))
            payload = {"model": doc["model"], "choices": [{"message": {"content": "STAGE: 10"}}]}
            return 200, json.dumps(payload).encode("utf-8"), {}

        try:
            prov = make_provider(live=True)
            self.assertIsInstance(prov, VeniceProvider)
            prov.transport = transport
            cat = prov.complete(judge=OPEN_JUDGES[0], text="x", key=SENTINEL, read_index=0)
            self.assertEqual(cat, "5")
            listed = prov.list_models()
            self.assertTrue(listed)
            self.assertTrue(seen)
        finally:
            socket.socket.connect = orig
        self.assertEqual(calls, [])
        self.assertIsInstance(make_provider(), MockProvider)

    def test_host_allowlist(self):
        self.assertTrue(adapter.host_allowed("https://api.venice.ai/api/v1/chat/completions"))
        self.assertFalse(adapter.host_allowed("http://api.venice.ai/api/v1"))
        self.assertFalse(adapter.host_allowed("https://api.venice.ai.evil.example/x"))
        self.assertFalse(adapter.host_allowed("https://example.com/"))

    def test_csp_and_static_whitelist(self):
        lv = self.live()
        st, hd, body = lv.req("GET", "/")
        self.assertEqual(st, 200)
        self.assertIn("connect-src 'self'", hd["content-security-policy"])
        self.assertIn("script-src 'self'", hd["content-security-policy"])
        self.assertNotIn("unsafe-inline", hd["content-security-policy"])
        self.assertNotIn(b"<script>", body)
        for bad in ("/../aimui/keystore.py", "/aimui/keystore.py", "/%2e%2e/gate.sh", "/gate.sh"):
            st, hd, body = lv.req("GET", bad)
            self.assertEqual(st, 404, bad)
        for good in ("/styles.css", "/wizard.css", "/app.js", "/seats.js", "/access.js", "/help.js"):
            self.assertEqual(lv.req("GET", good)[0], 200)

    def test_env_name_rules(self):
        h = KeyHolder(environ={"MY_VENICE_KEY": SENTINEL_ENV, "AIM_VENICE_API_KEY": SENTINEL_ENV})
        from aimui.keystore import KeyError_
        with self.assertRaises(KeyError_):
            h.set_env_name("lower_key")
        with self.assertRaises(KeyError_):
            h.set_env_name("DATABASE_URL")
        with self.assertRaises(KeyError_):
            h.set_env_name("MY_VENICE_KEY")
        h.set_env_name("AIM_VENICE_API_KEY")
        self.assertEqual(h.status()["source"], "env")

    def test_page_script_uses_no_storage(self):
        js = (ROOT / "static" / "app.js").read_text()
        for word in ("localStorage", "sessionStorage", "document.cookie", "indexedDB", "innerHTML"):
            self.assertNotIn(word, js)


class TestWatcherIsNotVacuous(unittest.TestCase):
    def test_write_watcher_sees_a_write(self):
        TESTTMP.mkdir(parents=True, exist_ok=True)
        del WRITES[:]
        _WATCH[0] = True
        try:
            with open(str(TESTTMP / "watcher_probe.txt"), "w") as fh:
                fh.write("probe")
        finally:
            _WATCH[0] = False
        self.assertEqual(len(WRITES), 1)
        del WRITES[:]


class TestEnvironment(unittest.TestCase):
    def test_test_environment_has_no_secrets(self):
        bad = [k for k in os.environ if k.endswith(SECRET_SUFFIXES) or k.endswith("DATABASE_URL")]
        self.assertEqual(bad, [])

    def test_python_is_3_12_or_newer(self):
        self.assertGreaterEqual(sys.version_info[:2], (3, 12))


class TestResultNamesSubtests(unittest.TestCase):
    def test_a_test_that_fails_only_in_a_subtest_is_named(self):
        class Case(unittest.TestCase):
            def runTest(self):
                for n in (1, 2, 3):
                    with self.subTest(n=n):
                        self.assertNotEqual(n, 2)
                        self.assertTrue(n != 3 or {}["gone"])

        said, res = io.StringIO(), Result()
        with contextlib.redirect_stdout(said):
            Case().run(res)
        name = Case().id()
        self.assertEqual((len(res.failures), len(res.errors)), (1, 1))
        self.assertEqual([ln for ln in said.getvalue().splitlines() if ln.startswith(("PASS", "FAIL", "ERROR"))],
                         ["FAIL " + name, "ERROR " + name])
        self.assertIn("n=2", said.getvalue())


class Result(unittest.TestResult):
    def addSuccess(self, test):
        super().addSuccess(test)
        print("PASS " + test.id())

    def addFailure(self, test, err):
        super().addFailure(test, err)
        print("FAIL " + test.id())
        print(self._exc_info_to_string(err, test))

    def addError(self, test, err):
        super().addError(test, err)
        print("ERROR " + test.id())
        print(self._exc_info_to_string(err, test))

    def addSubTest(self, test, subtest, err):
        super().addSubTest(test, subtest, err)
        if err is not None:
            print(("FAIL " if issubclass(err[0], test.failureException) else "ERROR ") + test.id())
            print("in subtest " + subtest.id())
            print(self._exc_info_to_string(err, test))


def main():
    bring_up_loopback()
    made = [p for p in (TESTTMP.parent, TESTTMP) if not p.exists()]   # the scratch folders this run creates
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    res = Result()
    try:
        suite.run(res)
    finally:
        for p in reversed(made):          # remove only what this run created, so the tree is left as it was
            shutil.rmtree(str(p), ignore_errors=True)
    bad = len(res.failures) + len(res.errors)
    print("TOTAL %d PASS %d FAIL %d" % (res.testsRun, res.testsRun - bad, bad))
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
