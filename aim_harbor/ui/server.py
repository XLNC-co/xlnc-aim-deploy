"""Local demo UI server for AIM Deploy with or without Harbor. Standard library only; binds 127.0.0.1, nothing else.

    python -B -m aim_harbor.ui.server [--port 8765]      (or: bin/aim-deploy ui)

Key rules:
- A judge API key is POSTed once as JSON, held only in this process's memory (KeyHolder), handed to a backend call in
  memory (or to a judge subprocess through its environment by that backend), and never written to a file, log, TOML,
  YAML, cookie, URL or browser storage. It is never sent back: the page sees only "key_set": true. "Forget keys" clears it.
- One redaction filter (KeyHolder.redact) runs on every response body and every error message.
- Strict CSP (connect-src 'self'), no external network from the page, no telemetry, no request logging of bodies.
- POSTs must be application/json from this origin (a cross-site form cannot reach the key or start a run), and the Host
  header must be this server (no DNS-rebinding access).
- Wizard order is enforced here, not only in the page: provider, then key (unless fake judges), then a run.
- Long runs: POST starts a background job and returns its id; the page polls GET /api/jobs/<id>.
- At most one Harbor job at a time from this server (concurrency guardrail).
- Recorded example mode needs no setup, reads only aim_harbor/ui/recorded/recorded_examples.json and
  aim_harbor/ui/recorded/recorded_seat_examples.json, and every recorded result carries the RECORDED EXAMPLE label
  (render.py).
- A seat request (severity source "seats") hands its level on unchecked; no provider and no key take part.
"""
from __future__ import annotations

import argparse
import errno
import html as _html
import json
import re
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlsplit

from aim_harbor.ui import backend, brand, render

HOST = "127.0.0.1"
DEFAULT_PORT = 8765
UI_DIR = Path(__file__).resolve().parent
STATIC_DIR = UI_DIR / "static"
RECORDED_FILE = UI_DIR / "recorded" / "recorded_examples.json"
RECORDED_SEAT_FILE = UI_DIR / "recorded" / "recorded_seat_examples.json"
MAX_BODY = 4 * 1024 * 1024
MAX_TEXT = 2 * 1024 * 1024
VENICE_BASE_URL = "https://api.venice.ai/api/v1"
PROVIDERS = {
    "openai_compatible": {"label": "OpenAI-compatible endpoint", "needs_key": True, "base_url": None},
    "venice": {"label": "Venice (OpenAI-compatible preset)", "needs_key": True, "base_url": VENICE_BASE_URL},
    "fake": {"label": "Fake judges (offline test, $0)", "needs_key": False, "base_url": None},
}
PERFORMER_KINDS = ("person", "ai", "robot")
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; "
       "form-action 'none'; base-uri 'none'; frame-ancestors 'none'")
STATIC_FILES = {  # whitelist: name -> content type
    "index.html": "text/html; charset=utf-8",
    "app.js": "text/javascript; charset=utf-8",
    "styles.css": "text/css; charset=utf-8",
    brand.LOGO_FILE: "image/png",
    brand.MARK_FILE: "image/png",
}
# API-key alphabet only (letters, digits, . _ ~ + / = -). Characters that JSON or HTML would escape (" \ & < > ')
# are refused, so an escaped copy of the key can never slip past redaction.
KEY_RE = re.compile(r"^[A-Za-z0-9._~+/=-]{1,512}$")


class KeyHolder:
    """The session's judge settings. The key lives only here, in memory."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.kind: Optional[str] = None
        self.base_url: Optional[str] = None
        self._key: Optional[str] = None

    def set_provider(self, kind: str, base_url: Optional[str]) -> None:
        with self._lock:
            self.kind, self.base_url = kind, base_url

    def set_key(self, key: str) -> None:
        with self._lock:
            self._key = key

    def forget(self) -> None:
        with self._lock:
            self._key = None

    @property
    def key_set(self) -> bool:
        return self._key is not None

    def ready(self) -> bool:
        return self.kind is not None and (not PROVIDERS[self.kind]["needs_key"] or self.key_set)

    def judge(self) -> Optional[dict]:
        """Settings for one backend call (in memory). None before setup."""
        with self._lock:
            if self.kind is None:
                return None
            return {"kind": self.kind, "base_url": self.base_url, "api_key": self._key}

    def public(self) -> dict:
        return {"provider": self.kind, "provider_label": PROVIDERS[self.kind]["label"] if self.kind else None,
                "base_url": self.base_url, "needs_key": bool(self.kind and PROVIDERS[self.kind]["needs_key"]),
                "key_set": self.key_set, "ready": self.ready()}

    def redact(self, text: str) -> str:
        return redact_text(text, self._key)

    def redact_obj(self, obj: Any) -> Any:
        return redact_obj(obj, self._key)


REDACTED = "[key removed]"


def _key_forms(key: str) -> list:
    """The key as written, JSON-escaped and HTML-escaped (longest first), so every way it can appear is caught."""
    forms = {key, json.dumps(key)[1:-1], json.dumps(key, ensure_ascii=False)[1:-1], _html.escape(key, quote=True),
             _html.escape(key, quote=False)}
    return sorted((f for f in forms if f), key=len, reverse=True)


def redact_text(text: Any, key: Optional[str]) -> Any:
    if not key or not isinstance(text, str):
        return text
    for f in _key_forms(key):
        text = text.replace(f, REDACTED)
    return text


def redact_obj(obj: Any, key: Optional[str]) -> Any:
    """Every string (keys and values) in a JSON-like object, redacted BEFORE serializing."""
    if not key:
        return obj
    if isinstance(obj, str):
        return redact_text(obj, key)
    if isinstance(obj, dict):
        return {redact_text(k, key): redact_obj(v, key) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [redact_obj(v, key) for v in obj]
    return obj


class Jobs:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._jobs: dict[str, dict] = {}
        self.harbor_busy = threading.Lock()

    def start(self, kind: str, fn, harbor: bool = False,
              secret: Optional[str] = None) -> tuple[Optional[str], Optional[dict]]:
        """Run fn in the background. `secret` (the key held when the run started) is redacted from the result ONCE,
        when the run finishes, so a result stored after a later "Forget keys" never carries the key."""
        if harbor and not self.harbor_busy.acquire(blocking=False):
            return None, {"type": "Busy", "message": "A Harbor run is already in progress. Wait for it to finish."}
        jid = uuid.uuid4().hex[:12]
        with self._lock:
            self._jobs[jid] = {"id": jid, "kind": kind, "status": "running", "started": time.time(), "result": None}

        def work():
            try:
                res = fn()
            except Exception as e:  # backend wraps errors already; this is a last guard
                res = backend.error(type(e).__name__, str(e))
            finally:
                if harbor:
                    self.harbor_busy.release()
            res = redact_obj(res, secret)
            with self._lock:
                self._jobs[jid].update(status="done", result=res, finished=time.time())

        threading.Thread(target=work, name=f"aim-ui-job-{jid}", daemon=True).start()
        return jid, None

    def get(self, jid: str) -> Optional[dict]:
        with self._lock:
            j = self._jobs.get(jid)
            return dict(j) if j else None


def load_recorded() -> list[dict]:
    """Recorded examples; every one is forced to source 'recorded_example' so it can never render as live."""
    data = json.loads(RECORDED_FILE.read_text(encoding="utf-8"))
    out = []
    for ex in data.get("examples", []):
        s = dict(ex["summary"])
        s["source"] = "recorded_example"
        out.append({"id": ex["id"], "title": ex["title"], "performer": ex.get("performer"), "text": ex.get("text"),
                    "source_note": ex.get("source_note"), "summary": s})
    return out


def load_recorded_seat() -> list[dict]:
    """Recorded seat examples, from their own file; each is shown with the RECORDED EXAMPLE label (the seat summary
    has no recorded source, so the page is told)."""
    data = json.loads(RECORDED_SEAT_FILE.read_text(encoding="utf-8"))
    if data.get("label") != render.RECORDED_LABEL:
        raise ValueError(f"{RECORDED_SEAT_FILE.name} does not carry the {render.RECORDED_LABEL} label")
    return [{"title": ex["title"], "summary": ex["summary"]} for ex in data.get("seat_examples", [])]


def _no_nan(x: Any) -> Any:
    if isinstance(x, float) and (x != x or x in (float("inf"), float("-inf"))):
        return None
    if isinstance(x, dict):
        return {k: _no_nan(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_no_nan(v) for v in x]
    return x


def _valid_base_url(u: str) -> bool:
    try:
        p = urlsplit(u)
    except ValueError:
        return False
    if p.username or p.password or p.query or p.fragment or not p.hostname:
        return False
    if p.scheme == "https":
        return True
    return p.scheme == "http" and p.hostname in ("127.0.0.1", "localhost", "::1")  # local endpoints only over http


class App:
    def __init__(self) -> None:
        self.keys = KeyHolder()
        self.jobs = Jobs()
        self.backend = backend


def make_handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        server_version = "AIMDeployLocalUI"
        sys_version = ""

        def log_message(self, fmt: str, *args: Any) -> None:  # method and path only; bodies are never logged
            sys.stderr.write("aim-ui %s %s\n" % (self.command, urlsplit(self.path).path))

        # ---------------------------------------------------------------------------------------- helpers
        def _headers(self, code: int, ctype: str, length: int) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(length))
            self.send_header("Content-Security-Policy", CSP)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()

        def _json(self, code: int, obj: Any) -> None:
            # NaN/inf are not JSON: sent as null (the HTML was rendered from the original and already shows "error").
            # Redact every string first (before JSON or HTML escaping can hide the key), then the serialized text.
            safe = app.keys.redact_obj(_no_nan(obj))
            body = app.keys.redact(json.dumps(safe, ensure_ascii=False, allow_nan=False, default=str)).encode("utf-8")
            self._headers(code, "application/json; charset=utf-8", len(body))
            self.wfile.write(body)

        def _err(self, code: int, type_: str, message: str) -> None:
            self._json(code, {"error": {"type": type_, "message": message}})

        def _host_ok(self) -> bool:
            port = self.server.server_address[1]
            return self.headers.get("Host", "") in (f"127.0.0.1:{port}", f"localhost:{port}")

        def _body(self) -> Optional[dict]:
            if (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
                self._err(415, "UnsupportedMediaType", "Send JSON.")
                return None
            origin = self.headers.get("Origin")
            port = self.server.server_address[1]
            if origin and origin not in (f"http://127.0.0.1:{port}", f"http://localhost:{port}"):
                self._err(403, "Forbidden", "Requests must come from this page.")
                return None
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = -1
            if n < 0 or n > MAX_BODY:
                self._err(413, "TooLarge", "The request is too large.")
                return None
            try:
                obj = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
            except (ValueError, UnicodeDecodeError):
                self._err(400, "BadRequest", "The request is not valid JSON.")
                return None
            if not isinstance(obj, dict):
                self._err(400, "BadRequest", "Send a JSON object.")
                return None
            return obj

        def _need_setup(self, seat_request: bool = False) -> bool:
            k = app.keys
            if k.kind is None:
                self._err(409, "SetupIncomplete", "Step 1 first: choose a judge provider.")
                return True
            if not seat_request and not k.ready():
                self._err(409, "SetupIncomplete", "Step 2 first: enter an API key, or choose Fake judges.")
                return True
            return False

        def _with_html(self, res: dict) -> dict:
            return {"summary": res, "html": render.render_summary(res)}

        # ---------------------------------------------------------------------------------------- GET
        def do_GET(self) -> None:
            if not self._host_ok():
                return self._err(421, "MisdirectedRequest", "Open this page at http://127.0.0.1.")
            path = urlsplit(self.path).path
            if path in ("/", "/index.html"):
                return self._static("index.html")
            if path.startswith("/static/"):
                return self._static(path[len("/static/"):])
            if path == "/api/state":
                return self._json(200, {"setup": app.keys.public(), "providers": {
                    k: {"label": v["label"], "needs_key": v["needs_key"], "base_url": v["base_url"]} for k, v in PROVIDERS.items()},
                    "performer_kinds": list(PERFORMER_KINDS)})
            if path == "/api/recorded":
                try:
                    exs = load_recorded()
                    seat_exs = load_recorded_seat()
                except Exception as e:
                    return self._err(500, type(e).__name__, f"recorded examples could not be read: {e}")
                return self._json(200, {"label": render.RECORDED_LABEL, "examples": [
                    dict(ex, html=render.render_summary(ex["summary"])) for ex in exs], "seat_examples": [
                    dict(ex, html=render.render_seat_summary(ex["summary"], recorded=True)) for ex in seat_exs]})
            if path == "/api/severity_table":
                # Buyer-visible text from the published table only: units, rows (2 decimals), help line, note.
                from aim_harbor import release_score as _RS
                from aim_harbor import severity_table as _ST
                try:
                    from aim.deploy import seat_data as _SD  # the seat levels as the base holds them
                    return self._json(200, {"units": _ST.UNITS, "rows": _ST.display_rows(), "help": _RS.SEVERITY_HELP,
                                            "note": _ST.note_text(), "levels": [f"L{v}" for v in _ST.levels()],
                                            "seat_levels": list(_SD.LEVELS)})
                except Exception as e:
                    return self._err(500, type(e).__name__, str(e))
            if path == "/api/harbor/tasks":
                return self._json(200, {"tasks": app.backend.list_tasks()})
            if path == "/api/fixture_texts":
                return self._json(200, {"texts": app.backend.fixture_texts()})
            if path == "/api/harbor/jobs":
                return self._json(200, {"jobs": app.backend.list_jobs()})
            if path.startswith("/api/jobs/"):
                j = app.jobs.get(path.rsplit("/", 1)[-1])
                if not j:
                    return self._err(404, "NotFound", "No such run.")
                out = {"id": j["id"], "kind": j["kind"], "status": j["status"],
                       "elapsed_s": round((j.get("finished") or time.time()) - j["started"], 1)}
                if j["status"] == "done":
                    out.update(self._with_html(j["result"]))
                return self._json(200, out)
            return self._err(404, "NotFound", "Not found.")

        def _static(self, name: str) -> None:
            if name not in STATIC_FILES:
                return self._err(404, "NotFound", "Not found.")
            body = (STATIC_DIR / name).read_bytes()
            if name == "index.html":  # brand strings come from the one brand file (brand.py)
                body = brand.fill(body.decode("utf-8")).encode("utf-8")
            self._headers(200, STATIC_FILES[name], len(body))
            self.wfile.write(body)

        # ---------------------------------------------------------------------------------------- POST
        def do_POST(self) -> None:
            if not self._host_ok():
                return self._err(421, "MisdirectedRequest", "Open this page at http://127.0.0.1.")
            path = urlsplit(self.path).path
            body = self._body()
            if body is None:
                return
            k = app.keys
            if path == "/api/setup/provider":
                kind = body.get("kind")
                if kind not in PROVIDERS:
                    return self._err(400, "BadRequest", "Choose one of the listed judge providers.")
                base = PROVIDERS[kind]["base_url"]
                if kind == "openai_compatible":
                    base = str(body.get("base_url") or "").strip().rstrip("/")
                    if not _valid_base_url(base):
                        return self._err(400, "BadBaseUrl", "Enter a base URL that starts with https:// "
                                         "(http:// only for 127.0.0.1 or localhost), with no user name, query or fragment.")
                if kind != k.kind or base != k.base_url:
                    k.forget()  # a key belongs to one provider; changing provider drops it
                k.set_provider(kind, base)
                return self._json(200, {"setup": k.public()})
            if path == "/api/setup/key":
                if k.kind is None:
                    return self._err(409, "SetupIncomplete", "Step 1 first: choose a judge provider.")
                if not PROVIDERS[k.kind]["needs_key"]:
                    return self._err(400, "BadRequest", "Fake judges need no key.")
                key = body.get("key")
                if not isinstance(key, str) or not KEY_RE.match(key):
                    return self._err(400, "BadKey", "Paste the key as one line with no spaces.")
                k.set_key(key)
                return self._json(200, {"setup": k.public()})
            if path == "/api/setup/forget":
                k.forget()
                return self._json(200, {"setup": k.public()})
            if path == "/api/run/text":
                if self._need_setup(seat_request=body.get("severity_source") == "seats"):
                    return
                text = body.get("text")
                if not isinstance(text, str) or not text.strip():
                    return self._err(400, "EmptyWorkProduct", "Paste a text or choose a file first. An empty work "
                                     "product is an error, never a 0.")
                if len(text) > MAX_TEXT:
                    return self._err(413, "TooLarge", "The text is larger than 2 MB.")
                kind = body.get("performer_kind")
                if kind not in PERFORMER_KINDS:
                    return self._err(400, "BadRequest", "Choose who made the text: a person, an AI or a robot.")
                performer = str(body.get("performer") or "").strip()[:200] or f"unnamed {kind}"
                src = str(body.get("source_name") or "")[:200]
                # Judge severity the user entered (stored convention, positive = harsh): -3 to +3, refused otherwise
                # with the form's sentence. The form field starts at 0, but a missing, blank or unreadable
                # value (a cleared field, "1,5") is REFUSED, never scored as 0.0.
                if body.get("severity_source") == "seats":
                    # The Cal-2027.01 seats: the level is handed on unchecked; a level with no seat ends as an error.
                    # No provider and no key take part.
                    seat_level = body.get("seat_level")
                    jid, err = app.jobs.start("seat_text",
                                              lambda: app.backend.score_seat_text(text, performer, seat_level))
                    return self._json(202, {"job": jid})
                from aim_harbor import release_score as _RS
                from aim_harbor import severity_table as _ST
                sev_level = None
                if body.get("severity_source") == "published":
                    # The published table's scoring rows r3: L10 or L11 only.
                    try:
                        sev_level = _ST.parse_level(body.get("severity_level"))
                    except Exception:
                        sev_level = None
                    if sev_level not in _ST.levels():
                        return self._err(400, "BadSeverity", "Choose L10 or L11 for the published judge severities.")
                    sev = _ST.SOURCE_NAME
                else:
                    raw_sev = body.get("severity")
                    try:
                        if raw_sev is None or (isinstance(raw_sev, str) and not raw_sev.strip()):
                            raise ValueError("no severity entered")
                        sev = _RS.caller_severity(raw_sev)
                    except Exception:
                        return self._err(400, "BadSeverity", _RS.SEVERITY_REFUSAL)
                judge = k.judge()
                sev_kw = {"severity": sev} if sev_level is None else {"severity": sev, "severity_level": sev_level}
                jid, err = app.jobs.start("aim_text",
                                          lambda: app.backend.score_text(text, performer, kind, judge, src, **sev_kw),
                                          secret=(judge or {}).get("api_key"))
                return self._json(202, {"job": jid})
            if path == "/api/harbor/run":
                if self._need_setup():
                    return
                tp = app.backend.task_path(str(body.get("task") or ""))
                if tp is None:
                    return self._err(400, "BadRequest", "Choose a task or dataset from the list.")
                agent = body.get("agent") or "oracle"
                if agent != "oracle":
                    return self._err(400, "BadRequest", "This demo runs Harbor's oracle agent only ($0).")
                judge = k.judge()
                return self._start_harbor("harbor_run", lambda: app.backend.run_task(tp, agent, judge),
                                          (judge or {}).get("api_key"))
            if path == "/api/harbor/regrade":
                if self._need_setup():
                    return
                jp = app.backend.job_path(str(body.get("job") or ""))
                if jp is None:
                    return self._err(400, "BadRequest", "Choose a saved Harbor job from the list.")
                judge = k.judge()
                return self._start_harbor("regrade", lambda: app.backend.regrade(jp, judge),
                                          (judge or {}).get("api_key"))
            if path == "/api/harbor/import":
                if self._need_setup():
                    return
                job = body.get("job")
                p = app.backend.job_path(str(job)) if job else None
                if p is None:
                    raw = str(body.get("path") or "").strip()
                    if not raw:
                        return self._err(400, "BadRequest", "Choose a saved job or enter the folder of a Harbor run.")
                    p = Path(raw).expanduser()
                    if not p.is_dir():
                        return self._err(400, "NotFound", "That folder does not exist.")
                jid, _ = app.jobs.start("import", lambda: app.backend.import_run(p),
                                        secret=(k.judge() or {}).get("api_key"))
                return self._json(202, {"job": jid})
            return self._err(404, "NotFound", "Not found.")

        def _start_harbor(self, kind: str, fn, secret: Optional[str] = None) -> None:
            jid, err = app.jobs.start(kind, fn, harbor=True, secret=secret)
            if err:
                return self._json(409, {"error": err})
            return self._json(202, {"job": jid})

    return Handler


def make_server(port: int = DEFAULT_PORT, app: Optional[App] = None) -> ThreadingHTTPServer:
    """A server bound to 127.0.0.1 only. port=0 picks a free port (tests)."""
    app = app or App()
    srv = ThreadingHTTPServer((HOST, port), make_handler(app))
    srv.daemon_threads = True
    srv.app = app  # type: ignore[attr-defined]
    return srv


def bind_server(port: int = DEFAULT_PORT, app: Optional[App] = None) -> ThreadingHTTPServer:
    """make_server, but a busy (or refused) port does not end the one-command start: it takes a free port on
    127.0.0.1 and says so plainly."""
    try:
        return make_server(port) if app is None else make_server(port, app)
    except OSError as e:
        if e.errno not in (errno.EADDRINUSE, errno.EACCES):
            raise
        print(f"Port {port} on 127.0.0.1 is in use by another program, so a free port is used instead "
              f"(to choose one: bin/aim-deploy ui --port N).", flush=True)
        return make_server(0) if app is None else make_server(0, app)


def main(argv: Optional[list] = None) -> int:
    ap = argparse.ArgumentParser(prog="aim-deploy ui", description="Local demo UI for AIM Deploy (127.0.0.1 only).")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"port on 127.0.0.1 (default {DEFAULT_PORT})")
    a = ap.parse_args(argv)
    srv = bind_server(a.port)
    print(f"AIM Deploy local UI: http://127.0.0.1:{srv.server_address[1]}/  (Ctrl-C to stop; keys are forgotten on exit)",
          flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
        backend.stop_service()  # a no-op today: the UI starts no AIM service
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
