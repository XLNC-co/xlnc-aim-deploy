# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Local server on the standard library. Binds 127.0.0.1 only; there is no host option."""
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import STUB_VERSION
from .access import AccessPipe
from .access import status as access_status
from .adapter import MockProvider, ProviderError, VeniceProvider
from .brand import BRAND
from .judges import JUDGE_INFO, LEVELS, OPEN_JUDGES, reachable_open_judges
from .keystore import KeyError_, KeyHolder
from .labels import LABELS, REFUSALS
from .redact import redact
from .panel import (
    empty_meta, metadata_for_identities, mock_allowed_identities, order_identities,
    pack_calibrated_summary, resolve_calibrated_panel,
)
from .runner import READS_DEFAULT, READS_MAX, JobManager, clamp_reads
from aim.deploy.live.call_limits import CostTableError, load_cost_table, parse_limit_number
from aim.deploy.tools.live_judge import parse_mode
from .seats import LEVEL_TEXTS, process_pipe

BIND_HOST = "127.0.0.1"
STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
    "/wizard.css": ("wizard.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/seats.js": ("seats.js", "text/javascript; charset=utf-8"),
    "/access.js": ("access.js", "text/javascript; charset=utf-8"),
}
SEAT_DOCUMENT_TYPE = "application/json"
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
       "connect-src 'self'; form-action 'none'; base-uri 'none'; frame-ancestors 'none'")
MAX_BODY = 200000
MAX_TEXT_CHARS = 20000


class ApiError(Exception):
    def __init__(self, status, code):
        super().__init__(code)
        self.status = status
        self.code = code


def _no_constants(name):
    raise ValueError("constant")


def _parse_run_limits(body):
    certainty = body.get("certainty")
    if certainty in ("", None):
        certainty = None
    elif not isinstance(certainty, str) or parse_mode(certainty) is None:
        raise ApiError(400, "CERTAINTY_INVALID")
    max_dollars = body.get("max_dollars")
    if max_dollars in ("", None):
        max_dollars = None
    else:
        max_dollars = parse_limit_number(max_dollars, allow_zero=True)
        if max_dollars is None:
            raise ApiError(400, "LIMIT_NOT_NUMBER")
    max_seconds = body.get("max_seconds")
    if max_seconds in ("", None):
        max_seconds = None
    else:
        max_seconds = parse_limit_number(max_seconds)
        if max_seconds is None:
            raise ApiError(400, "LIMIT_NOT_NUMBER")
    cost_table = body.get("cost_table")
    if cost_table in ("", None):
        cost_table = None
    elif not isinstance(cost_table, str):
        raise ApiError(400, "COST_TABLE")
    if max_dollars is not None:
        if not cost_table:
            raise ApiError(400, "COST_TABLE")
        try:
            load_cost_table(cost_table)
        except CostTableError:
            raise ApiError(400, "COST_TABLE")
    return {
        "certainty": certainty,
        "max_dollars": max_dollars,
        "max_seconds": max_seconds,
        "cost_table": cost_table,
    }


class App:
    """Holds the key, the provider and the jobs. Nothing here writes a file."""

    def __init__(self, provider=None, keyholder=None, environ=None, log_sink=None, seat_pipe=None, access_pipe=None,
                 mock_delay=None):
        self.keys = keyholder if keyholder is not None else KeyHolder(environ=environ)
        self.provider = provider if provider is not None else MockProvider()
        if mock_delay is not None:
            self._mock_delay = mock_delay
        elif getattr(self.provider, "is_mock", False):
            delay = getattr(self.provider, "delay", 0.0)
            self._mock_delay = delay if isinstance(delay, (int, float)) and not isinstance(delay, bool) else 0.0
        else:
            self._mock_delay = 0.0
        self.log_sink = log_sink
        self.seats = seat_pipe if seat_pipe is not None else process_pipe()
        self.jobs = JobManager(self.provider, self.keys, self.redact, seat_pipe=self.seats)
        # The Judge access screen asks this mapping only which names it has; see access.presence.
        self.environ = os.environ if environ is None else environ
        self.access = access_pipe if access_pipe is not None else AccessPipe()
        self.prompt_pair = None
        self.surfaces = None
        self.routes = {}
        self.live_mode = not bool(self.provider.is_mock)

    def redact(self, text):
        return redact(text, self.keys.secrets())

    def log(self, line):
        line = self.redact(line)
        if self.log_sink is not None:
            self.log_sink.append(line)
        else:
            sys.stderr.write(line + "\n")

    # ---- API
    def config(self):
        return {
            "version": STUB_VERSION,
            "brand": BRAND,
            "key": self.keys.status(),
            "limits": {"reads_default": READS_DEFAULT, "reads_max": READS_MAX, "text_max_chars": MAX_TEXT_CHARS},
            "levels": self._levels(),
            "labels": LABELS,
            "refusals": {"L12_NOT_COVERED": REFUSALS["L12_NOT_COVERED"], "LEVEL_HELD": REFUSALS["LEVEL_HELD"]},
            "provider": {"name": self.provider.name, "mock": bool(self.provider.is_mock)},
            "live": bool(self.live_mode),
            "pack_levels": [int(n) for n in LEVEL_TEXTS],
            "pack_summary": pack_calibrated_summary(),
        }

    def _levels(self):
        if self.provider.is_mock:
            return [dict(l) for l in LEVELS]
        return [{"id": "L" + n, "selectable": True} for n in LEVEL_TEXTS]

    def require_key(self):
        if not self.keys.status()["key_present"]:
            raise ApiError(400, "NO_KEY")

    def reachable(self):
        self.require_key()
        try:
            listing = self.provider.list_models()
        except (ProviderError, NotImplementedError):
            raise ApiError(503, "LISTING_FAILED")
        return reachable_open_judges(listing)

    def judges(self, params=None):
        if not self.provider.is_mock:
            return self._live_judges(params or {})
        ids = self.reachable()
        return {
            "caption": LABELS["reachable"],
            "judges": [{"id": j, "label": JUDGE_INFO[j]["label"], "role": JUDGE_INFO[j]["role"]} for j in ids],
        }

    def _live_judges(self, params):
        self.require_key()
        level_text = params.get("level") or "10"
        if isinstance(level_text, str) and level_text[:1] in ("L", "l"):
            level_text = level_text[1:]
        if level_text not in LEVEL_TEXTS:
            raise ApiError(400, "LEVEL_UNKNOWN")
        status, raw = self.seats.list_level(level_text)
        if status != 200:
            raise ApiError(503, "LISTING_FAILED")
        try:
            doc = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError, AttributeError):
            raise ApiError(503, "LISTING_FAILED")
        seats = doc.get("seats") if isinstance(doc, dict) else None
        if not isinstance(seats, list):
            raise ApiError(503, "LISTING_FAILED")
        judges = []
        for seat in seats:
            if not isinstance(seat, dict) or not isinstance(seat.get("identity"), str):
                continue
            ident = seat["identity"]
            judges.append({"id": ident, "label": ident, "role": "seat"})
        return {"caption": LABELS["reachable_live"], "judges": judges, "level": int(level_text)}

    def set_key(self, body):
        try:
            self.keys.set_session_key(body.get("key"))
        except KeyError_ as e:
            raise ApiError(400, e.code)
        return self.keys.status()

    def set_env(self, body):
        try:
            self.keys.set_env_name(body.get("name"))
        except KeyError_ as e:
            raise ApiError(400, e.code)
        return self.keys.status()

    def forget(self):
        self.keys.forget()
        return self.keys.status()

    def set_mode(self, body):
        demo = body.get("demo")
        if demo is True:
            self.provider = MockProvider(delay=self._mock_delay)
            self.live_mode = False
        elif demo is False:
            self.provider = VeniceProvider()
            self.live_mode = True
        else:
            raise ApiError(400, "BAD_REQUEST")
        self.jobs.set_provider(self.provider)
        return {"provider": {"name": self.provider.name, "mock": bool(self.provider.is_mock)}, "live": self.live_mode}

    def _prompt_pair(self, body):
        prompt = body.get("prompt")
        path = body.get("prompt_path")
        if isinstance(prompt, str) and prompt.strip():
            from aim.deploy.live.rating import parse_prompt_document
            return parse_prompt_document(prompt)
        if isinstance(path, str) and path.strip():
            from aim.deploy.live.rating import load_prompt
            try:
                return load_prompt(path)
            except (OSError, UnicodeDecodeError, ValueError):
                raise ApiError(400, "PROMPT_MISSING")
        from aim.deploy.live.rating import load_prompt
        return load_prompt(None)

    def _live_run(self, body):
        self.require_key()
        level = body.get("level")
        level_text = str(level)
        if level_text[:1] in ("L", "l"):
            level_num = level_text[1:]
        else:
            level_num = level_text
        if level_num not in LEVEL_TEXTS:
            raise ApiError(400, "LEVEL_UNKNOWN")
        listed = self._live_judges({"level": level_num})
        allowed = {j["id"] for j in listed["judges"]}
        judges = body.get("judges")
        if judges is None and isinstance(body.get("judge"), str):
            judges = [body.get("judge")]
        panel_meta = None
        if judges is None:
            panel_meta = resolve_calibrated_panel(int(level_num), body.get("pack"))
            judges = [row["identity"] for row in panel_meta]
        if not isinstance(judges, list) or not judges or not all(isinstance(j, str) for j in judges):
            raise ApiError(400, "JUDGE_NOT_IN_PACK")
        for judge in judges:
            if judge not in allowed:
                raise ApiError(400, "JUDGE_NOT_IN_PACK")
        if panel_meta is None:
            panel_meta = metadata_for_identities(judges, int(level_num), live=True, pack_id=body.get("pack"))
            judges = order_identities(judges, panel_meta)
            panel_meta = metadata_for_identities(judges, int(level_num), live=True, pack_id=body.get("pack"))
        text = body.get("text")
        if not isinstance(text, str) or not text.strip():
            raise ApiError(400, "TEXT_EMPTY")
        if len(text) > MAX_TEXT_CHARS:
            raise ApiError(400, "TEXT_TOO_LONG")
        try:
            reads, clamped = clamp_reads(body.get("reads"))
        except ValueError:
            raise ApiError(400, "READS_NOT_NUMBER")
        limits = _parse_run_limits(body)
        prompt = self._prompt_pair(body)
        from aim.deploy.live.rating import load_pack_manifest, load_routes, load_surfaces, model_id_for
        try:
            pack_id, manifest, _index = load_pack_manifest(body.get("pack"))
            routes = load_routes(manifest)
            surfaces = load_surfaces(body.get("surfaces_path"), manifest)
        except Exception:
            raise ApiError(400, "BAD_REQUEST")
        models = {ident: model_id_for(ident, routes) for ident in judges}
        job = self.jobs.start(level="L" + level_num, judge=judges[0], text=text, severity=None, reads=reads,
                              clamped=clamped, judges=judges, live=True, prompt=prompt, models=models,
                              surfaces=surfaces, pack_id=pack_id, routes=routes, panel=panel_meta, **limits)
        n = reads * len(judges)
        note = "%d live reads will be made with your key." % n
        if limits.get("certainty"):
            note = "Adaptive live reads will run with your key until a selected stop rule is true."
        return {"job": job.id, "reads_requested": reads, "reads_clamped": clamped, "calls_note": note}

    def run(self, body):
        if not self.provider.is_mock:
            return self._live_run(body)
        self.require_key()
        level = body.get("level")
        if level == "L12":
            raise ApiError(400, "L12_NOT_COVERED")
        if level not in ("L10", "L11"):
            raise ApiError(400, "LEVEL_UNKNOWN")
        judges = body.get("judges")
        panel_mode = isinstance(judges, list)
        if panel_mode:
            if not judges or not all(isinstance(j, str) and j for j in judges):
                raise ApiError(400, "JUDGE_NOT_IN_PACK")
            allowed = mock_allowed_identities(level)
            reachable = set(self.reachable())
            for ident in judges:
                if ident not in allowed:
                    raise ApiError(400, "JUDGE_NOT_IN_PACK")
                if ident in OPEN_JUDGES and ident not in reachable:
                    raise ApiError(400, "JUDGE_NOT_REACHABLE")
            judge = judges[0]
        else:
            judge = body.get("judge")
            if not isinstance(judge, str) or judge not in OPEN_JUDGES:
                raise ApiError(400, "JUDGE_NOT_IN_PACK")
            if judge not in self.reachable():
                raise ApiError(400, "JUDGE_NOT_REACHABLE")
            judges = [judge]
        sev = body.get("severity")
        if sev is None or sev == "":
            raise ApiError(400, "SEVERITY_MISSING")
        if isinstance(sev, bool) or not isinstance(sev, (int, float)) or sev != sev or sev in (float("inf"), float("-inf")):
            raise ApiError(400, "SEVERITY_NOT_NUMBER")
        # Only "a finite number" is checked here.
        text = body.get("text")
        if not isinstance(text, str) or not text.strip():
            raise ApiError(400, "TEXT_EMPTY")
        if len(text) > MAX_TEXT_CHARS:
            raise ApiError(400, "TEXT_TOO_LONG")
        try:
            reads, clamped = clamp_reads(body.get("reads"))
        except ValueError:
            raise ApiError(400, "READS_NOT_NUMBER")
        limits = _parse_run_limits(body)
        models = {ident: ident for ident in judges}
        panel_meta = [empty_meta(ident, live=False) for ident in judges]
        job = self.jobs.start(level=level, judge=judge, text=text, severity=float(sev), reads=reads, clamped=clamped,
                              judges=judges, models=models, panel=panel_meta, **limits)
        n = reads * len(judges)
        note = "%d mock reads will be made. Nothing leaves this computer and nothing is billed." % n
        if limits.get("certainty"):
            note = "Adaptive mock reads will run until a selected stop rule is true. Nothing leaves this computer."
        return {"job": job.id, "reads_requested": reads, "reads_clamped": clamped, "calls_note": note}

    def status(self, job_id):
        job = self.jobs.get(job_id)
        if job is None:
            raise ApiError(404, "JOB_NOT_FOUND")
        return job.snapshot()

    def cancel(self, body):
        if not self.jobs.cancel(body.get("job")):
            raise ApiError(404, "JOB_NOT_FOUND")
        return self.status(body.get("job"))

    # ---- the seat scorer panel. None of these touches the key holder.
    @staticmethod
    def seat_level_text(params):
        level = params.get("level")
        if level not in LEVEL_TEXTS:
            raise ApiError(400, "BAD_REQUEST")
        return level

    def seat_listing(self, params):
        return self.seats.list_level(self.seat_level_text(params))

    def seat_example(self, params):
        raw = self.seats.example(self.seat_level_text(params))
        if raw is None:
            raise ApiError(404, "NOT_FOUND")
        return raw

    def seat_limits(self):
        lines = self.seats.limits()
        if lines is None:
            return 404, {"message": LABELS["seat_limits_missing"]}
        return 200, {"lines": lines}

    # ---- the Judge access screen. None of these touches the key holder, and none reads a key value.
    def access_status(self):
        return access_status(self.environ, self.seats.status()["scoring_ready"], LEVEL_TEXTS)

    def access_reach(self, body):
        """(HTTP status, body, headers) of one reach request."""
        return self.access.reach(body, self.environ, self.seats.candidates(), LEVEL_TEXTS, self.seats.root())


class Handler(BaseHTTPRequestHandler):
    server_version = "XLNCStub"
    sys_version = ""

    def log_message(self, fmt, *args):
        pass  # replaced by our own redacted line in _finish

    def _finish(self, status):
        self.server.app.log("%s %s -> %s" % (self.command, self.path.split("?")[0], status))

    def _send(self, status, payload, ctype, extra=None):
        self.send_response(status)
        for name, value in sorted((extra or {}).items()):
            self.send_header(name, value)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)
        self._finish(status)

    def _json(self, status, obj):
        self._send(status, json.dumps(obj, sort_keys=True).encode("utf-8"), "application/json; charset=utf-8")

    def _error(self, status, code):
        self._json(status, {"error": {"code": code, "message": REFUSALS[code]}})

    def _host_ok(self):
        port = self.server.server_address[1]
        return self.headers.get("Host", "") in ("127.0.0.1:%d" % port, "localhost:%d" % port)

    def _origin_ok(self):
        origin = self.headers.get("Origin")
        if origin is None:
            return True
        port = self.server.server_address[1]
        return origin in ("http://127.0.0.1:%d" % port, "http://localhost:%d" % port)

    def _body(self):
        ctype = self.headers.get("Content-Type", "").split(";")[0].strip().lower()
        if ctype != "application/json":
            raise ApiError(400, "BAD_REQUEST")
        try:
            n = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            raise ApiError(400, "BAD_REQUEST")
        if n < 0 or n > MAX_BODY:
            raise ApiError(400, "BAD_REQUEST")
        raw = self.rfile.read(n)
        try:
            obj = json.loads(raw.decode("utf-8"), parse_constant=_no_constants)
        except (ValueError, UnicodeDecodeError):
            raise ApiError(400, "BAD_REQUEST")
        if not isinstance(obj, dict):
            raise ApiError(400, "BAD_REQUEST")
        return obj

    def _raw_body(self):
        """The bytes of a seat order, unchanged. Only the size limit is checked; the order is not parsed here."""
        try:
            n = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            raise ApiError(400, "BAD_REQUEST")
        if n < 0 or n > MAX_BODY:
            raise ApiError(400, "BAD_REQUEST")
        return self.rfile.read(n)

    def _seat_answer(self, answer):
        status, body = answer
        return self._send(status, body, SEAT_DOCUMENT_TYPE)

    def do_GET(self):
        try:
            if not self._host_ok():
                return self._error(403, "FORBIDDEN")
            path, _, query = self.path.partition("?")
            app = self.server.app
            if path in STATIC_FILES:
                name, ctype = STATIC_FILES[path]
                return self._send(200, (STATIC_DIR / name).read_bytes(), ctype)
            if path == "/api/config":
                return self._json(200, app.config())
            if path == "/api/judges":
                params = dict(p.split("=", 1) for p in query.split("&") if "=" in p)
                return self._json(200, app.judges(params))
            if path == "/api/status":
                params = dict(p.split("=", 1) for p in query.split("&") if "=" in p)
                return self._json(200, app.status(params.get("job", "")))
            if path == "/api/seats":
                params = dict(p.split("=", 1) for p in query.split("&") if "=" in p)
                return self._seat_answer(app.seat_listing(params))
            if path == "/api/seats/status":
                return self._json(200, app.seats.status())
            if path == "/api/seats/example":
                params = dict(p.split("=", 1) for p in query.split("&") if "=" in p)
                return self._send(200, app.seat_example(params), SEAT_DOCUMENT_TYPE)
            if path == "/api/seats/limits":
                status, obj = app.seat_limits()
                return self._json(status, obj)
            if path == "/api/access/status":
                return self._json(200, app.access_status())
            return self._error(404, "NOT_FOUND")
        except ApiError as e:
            return self._error(e.status, e.code)
        except Exception as exc:
            self.server.app.log("internal error: " + type(exc).__name__)
            return self._error(500, "INTERNAL")

    def do_POST(self):
        try:
            if not self._host_ok() or not self._origin_ok():
                return self._error(403, "FORBIDDEN")
            app = self.server.app
            path = self.path.split("?")[0]
            routes = {
                "/api/key": app.set_key,
                "/api/key/env": app.set_env,
                "/api/run": app.run,
                "/api/cancel": app.cancel,
                "/api/mode": app.set_mode,
            }
            if path == "/api/key/forget":
                self._body()
                return self._json(200, app.forget())
            if path == "/api/seats/score":
                return self._seat_answer(app.seats.score(self._raw_body()))
            if path == "/api/seats/check":
                return self._seat_answer(app.seats.check(self._raw_body()))
            if path == "/api/access/reach":
                status, payload, extra = app.access_reach(self._body())
                return self._send(status, payload, SEAT_DOCUMENT_TYPE, extra)
            if path in routes:
                return self._json(200, routes[path](self._body()))
            return self._error(404, "NOT_FOUND")
        except ApiError as e:
            return self._error(e.status, e.code)
        except Exception as exc:
            self.server.app.log("internal error: " + type(exc).__name__)
            return self._error(500, "INTERNAL")


class StubServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port, app):
        super().__init__((BIND_HOST, port), Handler)
        self.app = app


def make_server(host=BIND_HOST, port=0, app=None):
    if host != BIND_HOST:
        raise ValueError("This app binds to 127.0.0.1 only.")
    return StubServer(port, app if app is not None else App())
