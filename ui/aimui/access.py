# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""The Judge access screen, with live judge calls off: a pipe around the repository's reach command, run as a child.

Standard library only. It imports nothing from the scorer's package, because the interpreter of this app may have no
numpy, and the app stays a separate program. It makes no call. It builds a rows file from the form, runs the reach
command with the rows on standard input and hands the command's one document back as it came. It composes no
sentence about a judge, a row or a skip.

Keys: whether a key is present is one membership test on a variable name. No value of the environment that could hold
a key is read, kept, logged, printed, hashed or measured, and the child is told by row number which keys count as
set, so it needs no key variable. The screen has no field that takes a key value."""
import json
import re
import subprocess
import threading
from datetime import datetime

from .keystore import DEFAULT_ENV_NAME
from .labels import LABELS, REFUSALS

REACH_MODULE = "aim.deploy.tools.judge_access"
# The schema id of a rows file, held once here because this app cannot import the reach command's module.
ROWS_SCHEMA = "aim.deploy.judge_access_rows.v1"
# The variable-name rule of the reach command, held once here for the same reason: the release 1 name, or the letters
# AIM, an underscore, groups of capital letters and digits joined by single underscores, and the ending _API_KEY.
KEY_NAME_PATTERN = re.compile(r"AIM_[A-Z0-9]+(?:_[A-Z0-9]+)*_API_KEY")
TIMEOUT_SECONDS = 30
CHILD_ENV_NAMES = ("PATH", "PYTHONDONTWRITEBYTECODE", "LANG", "LC_ALL", "TMPDIR", "HOME", "SYSTEMROOT", "AIM_PACKS_DIR")
NO_NUMPY_EXIT = 5
ARGS_EXIT = 64
REFUSED = "ACCESS_REFUSED"
NOT_STARTED = "ACCESS_NOT_STARTED"
BODY_KEYS = ("as_of", "level", "rows")
ROW_KEYS = ("count_as_set", "key_variable")
LIST_KEYS = ("judges", "listing")
PRESENCE_HEADER = "X-AIM-Presence"
SET, NOT_SET, ON_YOUR_WORD = "s", "n", "w"
# The keys that make one document of the command, by its exit status: a reach document, a pause, a refusal document.
DOCUMENT_KEYS = {0: ("schema", "rows", "judges", "lines"), 3: ("pause",), 4: ("schema", "scored", "refusal")}


class Refused(Exception):
    """A request this screen refuses itself, before any child is started. The body echoes nothing that was sent."""

    def __init__(self, status, code, message, row=None):
        super().__init__(code)
        self.status = status
        self.code = code
        self.message = message
        self.row = row

    def body(self):
        error = {"code": self.code, "message": self.message}
        if self.row is not None:
            error["row"] = self.row
        return json.dumps({"error": error}, sort_keys=True).encode("utf-8")


def is_variable_name(text):
    """The reach command's rule for a variable name: the release 1 name, or a name of the AIM form."""
    return isinstance(text, str) and (text == DEFAULT_ENV_NAME or KEY_NAME_PATTERN.fullmatch(text) is not None)


def instant_ok(text):
    """True for a text that the standard library reads as an instant with a zone, a "Z" read as "+00:00", the two
    steps of the reach command's own check. It parses the text and reads no clock."""
    if not isinstance(text, str):
        return False
    try:
        when = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return False
    return when.tzinfo is not None


def presence(names, environ):
    """One bool for each variable name: whether a variable of that name is set. Only the names of environ are looked
    at; no value is looked up, so none is held."""
    present = frozenset(name for name in environ)
    return tuple(name in present for name in names)


def child_environment(environ):
    """A short allowlist of names, each only when it is set; no name that could hold a key."""
    present = frozenset(name for name in environ)
    return {name: environ[name] for name in CHILD_ENV_NAMES if name in present}


def letters(set_flags, counted_flags):
    """The presence letters of the rows, in row order: s for a set variable, w for one counted on the user's word,
    n for one that is neither."""
    return "".join(SET if is_set else (ON_YOUR_WORD if counted else NOT_SET)
                   for is_set, counted in zip(set_flags, counted_flags))


def keys_flag(set_flags, counted_flags):
    """The value of --keys: the numbers of the rows that count as set, or none."""
    numbers = [str(i) for i, (is_set, counted) in enumerate(zip(set_flags, counted_flags), start=1)
               if is_set or counted]
    return ",".join(numbers) if numbers else "none"


def read_request(body, level_texts):
    """The level, the instant and the rows of a reach request, checked in this order: the keys at both depths, the
    variable names, the level, the instant. Raises Refused; nothing of the request is echoed."""
    if not isinstance(body, dict) or sorted(body) != list(BODY_KEYS) or not isinstance(body["rows"], list):
        raise Refused(400, REFUSED, REFUSALS["BAD_REQUEST"])
    for row in body["rows"]:
        if not isinstance(row, dict) or not set(ROW_KEYS) <= set(row) or set(row) - set(ROW_KEYS + LIST_KEYS):
            raise Refused(400, REFUSED, REFUSALS["BAD_REQUEST"])
        if all(key in row for key in LIST_KEYS) or not isinstance(row["count_as_set"], bool):
            raise Refused(400, REFUSED, REFUSALS["BAD_REQUEST"])
    for number, row in enumerate(body["rows"], start=1):
        if not is_variable_name(row["key_variable"]):
            raise Refused(400, REFUSED, LABELS["access_bad_name"].replace("{row}", str(number)), row=number)
    level = body["level"]
    if not isinstance(level, str) or level not in level_texts:
        raise Refused(400, "BAD_REQUEST", REFUSALS["BAD_REQUEST"])
    if not instant_ok(body["as_of"]):
        raise Refused(400, REFUSED, LABELS["access_bad_time"])
    return level, body["as_of"], body["rows"]


def rows_document(rows):
    """The rows file of the reach command. A row's name is built from its number; nothing the user typed is a name.
    A list of judges or the path of a saved listing goes to the command under the key it came with."""
    out = []
    for number, row in enumerate(rows, start=1):
        entry = {"name": "row-%d" % number, "key_variable": row["key_variable"]}
        for key in LIST_KEYS:
            if key in row:
                entry[key] = row[key]
        out.append(entry)
    return json.dumps({"schema": ROWS_SCHEMA, "rows": out}, sort_keys=True).encode("utf-8")


def one_document(exit_status, raw):
    """True when raw is the one document that fits the exit status: one JSON object with the keys of DOCUMENT_KEYS."""
    keys = DOCUMENT_KEYS.get(exit_status)
    if keys is None:
        return False
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return False
    return isinstance(doc, dict) and all(key in doc for key in keys)


def not_started():
    return Refused(503, NOT_STARTED, REFUSALS[NOT_STARTED])


class AccessPipe:
    """Runs the reach command for the screen. The program that answered is kept for the life of the app. It holds no
    mapping of the environment: the app hands one in with each request."""

    def __init__(self):
        self.kept = None
        self._lock = threading.Lock()

    def run_child(self, program, args, stdin_bytes, env, cwd):
        """(exit status, standard output, standard error) of one run of the command; None when it could not be
        started; an exit status of None when it did not end before the timeout."""
        try:
            out = subprocess.run([program, "-B", "-m", REACH_MODULE] + list(args), input=stdin_bytes,
                                 capture_output=True, cwd=str(cwd), env=env, timeout=TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            return None, b"", b""
        except (OSError, ValueError, subprocess.SubprocessError):
            return None
        return out.returncode, out.stdout, out.stderr

    def reach(self, body, environ, candidates, level_texts, cwd):
        """(HTTP status, body, headers) for one reach request. candidates are the programs of the shared interpreter
        rule, in order; a program that cannot be started or that ends with exit status 5 passes to the next one."""
        try:
            level, as_of, rows = read_request(body, level_texts)
        except Refused as refused:
            return refused.status, refused.body(), {}
        set_flags = presence([row["key_variable"] for row in rows], environ)
        counted_flags = [row["count_as_set"] and not is_set for row, is_set in zip(rows, set_flags)]
        args = ["--level", level, "--as-of", as_of, "--rows", "-", "--keys", keys_flag(set_flags, counted_flags),
                "--format", "json"]
        stdin_bytes = rows_document(rows)
        env = child_environment(environ)
        with self._lock:
            kept = self.kept
        for program in ([kept] if kept is not None else list(candidates)):
            got = self.run_child(program, args, stdin_bytes, env, cwd)
            if got is None or got[0] == NO_NUMPY_EXIT:
                continue
            exit_status, raw, err = got
            if exit_status is None:
                break
            if exit_status == ARGS_EXIT:
                line = err.decode("utf-8", "replace").strip("\n").split("\n")[0]
                error = {"code": REFUSED, "message": REFUSALS[REFUSED], "detail": line}
                return 400, json.dumps({"error": error}, sort_keys=True).encode("utf-8"), {}
            if not one_document(exit_status, raw):
                break
            with self._lock:
                self.kept = program
            return 200, raw, {PRESENCE_HEADER: letters(set_flags, counted_flags)}
        refused = not_started()
        return refused.status, refused.body(), {}


def status(environ, reach_ready, level_texts):
    """The answer of the status route: whether reach can be shown, the first row's variable and whether it is set,
    and the level texts the reach route checks a level against."""
    return {"reach_ready": bool(reach_ready), "first_variable": DEFAULT_ENV_NAME,
            "first_set": presence([DEFAULT_ENV_NAME], environ)[0], "levels": list(level_texts)}
