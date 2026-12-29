# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""The seat scorer panel: a pipe around the repository's scoring command, run as a child process.

Standard library only. It imports nothing from the scorer's package, because the interpreter of this app may have no
numpy, and the app stays a separate program. It parses no order, checks no level of an order, builds no refusal
sentence and computes nothing: it hands the order text to the command and hands the command's one document back."""
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

from .labels import REFUSALS

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
LEVEL_TEXTS = ("8", "9", "10", "11", "12")
SCORER_VARIABLE = "AIM_UI_SCORER_PYTHON"
COMMAND_MODULE = "aim.deploy.tools.score_order"
TIMEOUT_SECONDS = 30
CHILD_ENV_NAMES = ("PATH", "LANG", "LC_ALL", "TMPDIR", "HOME", "SYSTEMROOT", "AIM_PACKS_DIR")
ORDERS_FOLDER = ("data", "seat_orders")
LIMITS_FILE = ("docs", "CERTAINTY.md")
LIMITS_HEADING = "## Limits"
ENVIRONMENT_KIND = "environment"
NOT_STARTED = "SCORER_NOT_STARTED"


def scorer_candidates(environ, executable, base_executable):
    """The programs that may score, in order (the interpreter rule). A set variable is the only candidate."""
    named = environ.get(SCORER_VARIABLE)
    if named:
        return [named]
    out = [executable]
    if base_executable and base_executable != executable:
        out.append(base_executable)
    return out


def child_environment(environ):
    """A short allowlist of names, each only when it is set; nothing that could hold a key."""
    env = {name: environ[name] for name in CHILD_ENV_NAMES if name in environ}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def _document(raw, keys_sets):
    """The parsed document when raw is one JSON object holding one of the key sets, else None."""
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(doc, dict):
        return None
    for keys in keys_sets:
        if all(k in doc for k in keys):
            return doc
    return None


RESULT_KEYS_OF_ONE_DOCUMENT = ("schema", "scored", "refusal")
LISTING_KEYS = ("schema", "seats")
CHECK_KEYS_OF_ONE_DOCUMENT = ("schema", "would_be_refused")


def not_started_body():
    """The app's own error when no document came back, in the app's error shape."""
    error = {"error": {"code": NOT_STARTED, "message": REFUSALS[NOT_STARTED]}}
    return json.dumps(error, sort_keys=True).encode("utf-8")


def limits_lines(root):
    """The lines of the section "Limits" of the certainty document of this copy, unchanged, or None."""
    path = Path(root).joinpath(*LIMITS_FILE)
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    lines = text.split("\n")
    if LIMITS_HEADING not in lines:
        return None
    out = []
    for line in lines[lines.index(LIMITS_HEADING) + 1:]:
        if line.startswith("## ") or line.startswith("# "):
            break
        out.append(line)
    return out


def example_order(root, level_text):
    """The bytes of the one shipped example order whose order names this level, unchanged, or None."""
    found = []
    for path in sorted(Path(root).joinpath(*ORDERS_FOLDER).glob("*.json")):
        raw = path.read_bytes()
        doc = _document(raw, (("level",),))
        if doc is not None and doc["level"] == int(level_text):
            found.append(raw)
    return found[0] if len(found) == 1 else None


class SeatPipe:
    """Runs the scoring command for the panel. The chosen scorer and the status are kept for the life of the app."""

    def __init__(self, environ=None):
        self.environ = os.environ if environ is None else environ
        self.executable = sys.executable
        self.base_executable = getattr(sys, "_base_executable", None)
        self.kept = None
        self.ready = None
        self._lock = threading.Lock()
        self._status_lock = threading.Lock()

    def root(self):
        return REPO_ROOT

    def run_child(self, program, args, stdin_bytes):
        """(exit status, standard output) of one run of the command, or None when it could not run to its end."""
        try:
            out = subprocess.run([program, "-B", "-m", COMMAND_MODULE] + list(args), input=stdin_bytes,
                                 capture_output=True, cwd=str(self.root()), env=child_environment(self.environ),
                                 timeout=TIMEOUT_SECONDS)
        except (OSError, ValueError, subprocess.SubprocessError):
            return None
        return out.returncode, out.stdout

    def _one(self, program, args, stdin_bytes, keys_sets):
        got = self.run_child(program, args, stdin_bytes)
        if got is None:
            return None, None
        raw = got[1]
        doc = _document(raw, keys_sets)
        return (raw, doc) if doc is not None else (None, None)

    def list_level(self, level_text):
        """The listing of one level: (HTTP status, body). The caller has checked level_text."""
        if level_text not in LEVEL_TEXTS:
            raise ValueError("level")
        raw, _doc = self._one(self.executable, ["--list-level", level_text], b"",
                              (LISTING_KEYS, RESULT_KEYS_OF_ONE_DOCUMENT))
        return (200, raw) if raw is not None else (503, not_started_body())

    def check(self, order_text):
        """The dry run of the command on this interpreter: (HTTP status, body)."""
        raw, _doc = self._one(self.executable, ["--dry-run", "--order", "-"], order_text,
                              (CHECK_KEYS_OF_ONE_DOCUMENT, RESULT_KEYS_OF_ONE_DOCUMENT))
        return (200, raw) if raw is not None else (503, not_started_body())

    def candidates(self):
        return scorer_candidates(self.environ, self.executable, self.base_executable)

    def score(self, order_text):
        """Score one order with the interpreter rule: (HTTP status, body)."""
        with self._lock:
            kept = self.kept
        programs = [kept] if kept is not None else self.candidates()
        last_environment = None
        for program in programs:
            raw, doc = self._one(program, ["--order", "-"], order_text, (RESULT_KEYS_OF_ONE_DOCUMENT,))
            if doc is None:
                continue
            refusal = doc.get("refusal")
            if doc.get("scored") is False and isinstance(refusal, dict) and refusal.get("kind") == ENVIRONMENT_KIND:
                last_environment = raw
                continue
            with self._lock:
                self.kept = program
            return 200, raw
        if last_environment is not None:
            return 200, last_environment
        return 503, not_started_body()

    def status(self):
        """{"scoring_ready": bool}, from one run of the interpreter rule on the first shipped example order."""
        with self._status_lock:
            if self.ready is None:
                paths = sorted(Path(self.root()).joinpath(*ORDERS_FOLDER).glob("*.json"))
                ready = False
                if paths:
                    status, raw = self.score(paths[0].read_bytes())
                    doc = _document(raw, (RESULT_KEYS_OF_ONE_DOCUMENT,)) if status == 200 else None
                    if doc is not None:
                        refusal = doc.get("refusal")
                        ready = not (isinstance(refusal, dict) and refusal.get("kind") == ENVIRONMENT_KIND)
                self.ready = ready
            return {"scoring_ready": self.ready}

    def example(self, level_text):
        if level_text not in LEVEL_TEXTS:
            raise ValueError("level")
        return example_order(self.root(), level_text)

    def limits(self):
        return limits_lines(self.root())


_PIPE = []
_PIPE_LOCK = threading.Lock()


def process_pipe():
    """The one pipe of this process, so the chosen scorer and the status are kept for the life of the app."""
    with _PIPE_LOCK:
        if not _PIPE:
            _PIPE.append(SeatPipe())
        return _PIPE[0]


def list_level(level_text):
    """The listing of one level, run on this interpreter: (HTTP status, body)."""
    return process_pipe().list_level(level_text)


def score(order_text):
    """One order scored with the interpreter rule: (HTTP status, body)."""
    return process_pipe().score(order_text)
