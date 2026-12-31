# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Venice.ai HTTPS transport. Standard library only.

The host allowlist is pinned to https://api.venice.ai. The key is an argument: it is never stored on disk,
logged, or written to output. Every error message strips the key string.

A 429 or 503 reply is retried once after a wait: Retry-After when the provider sends it, else a short random
backoff. The wait is at most MAX_WAIT_SECONDS per call. When max_wait does not cover it, there is no retry.

A call may carry a deadline, a time.monotonic() value. No attempt, wait or retry starts after it, and an attempt gets
no more than the time left. A reply that still arrives after it is the LiveError LATE: recorded, but not used.

Each result has "provenance": the model asked for, the model the reply names (None when it names none), the host, the
settings as sent, the provider's reply id and fingerprint, and the number of attempts. A LiveError has it too.
"""
from __future__ import annotations

import http.client
import json
import random
import re
import socket
import ssl
import time
import urllib.error
import urllib.request
from datetime import timezone
from email.utils import parsedate_to_datetime
from functools import partial
from typing import Callable, Optional
from urllib.parse import urlsplit

ALLOWED_HOST = "api.venice.ai"
ALLOWED_ORIGIN = "https://api.venice.ai"
CHAT_URL = ALLOWED_ORIGIN + "/api/v1/chat/completions"
DECISIONS_URL = ALLOWED_ORIGIN + "/api/v1/decisions"
CHAT_TIMEOUT = 240
DECISIONS_TIMEOUT = 180
MAX_ATTEMPTS = 2
TERMINAL_STATUSES = frozenset((401, 402, 403))
RETRY_STATUSES = frozenset((429,))
WAIT_STATUSES = frozenset((429, 503))
BACKOFF_FIRST_SECONDS = 1.0
MAX_WAIT_SECONDS = 20.0
LATE = "LATE"  # the error code of a reply that arrived after the deadline of its call
REDACTED = "[redacted]"
SAMPLING_SETTINGS = ("temperature", "top_p", "max_tokens")
MODEL_NOT_RETURNED = "model name not returned"
MAX_PROVIDER_FIELD = 200  # characters kept of a name or id that the provider chose

Transport = Callable[..., tuple]


class LiveError(Exception):
    """A live call that failed. code is a short token; message holds no key; provenance is that of the call, if any.

    late_reply is what a call that failed as LATE would have returned.
    """

    provenance = None
    late_reply = None

    def __init__(self, code: str, message: str):
        self.code = code
        self.message = message
        super().__init__(code + ": " + message)


def redact_key(text, key) -> str:
    """Replace every occurrence of the key string. Empty keys are left alone."""
    out = "" if text is None else str(text)
    if key:
        out = out.replace(str(key), REDACTED)
    return out


def host_allowed(url: str) -> bool:
    """True only for HTTPS on api.venice.ai, with no userinfo and the default HTTPS port."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    if parts.scheme != "https" or parts.hostname != ALLOWED_HOST:
        return False
    if parts.username is not None or parts.password is not None:
        return False
    if parts.port not in (None, 443):
        return False
    return True


def dumps_body(body: dict) -> bytes:
    """JSON bytes of a request body. Key order is the insertion order of body."""
    return json.dumps(body, ensure_ascii=True, separators=(",", ":")).encode("utf-8")


def _headers(key: str) -> dict:
    return {
        "Authorization": "Bearer " + key,
        "Content-Type": "application/json",
    }


def _raise(code: str, message: str, key: str) -> None:
    raise LiveError(code, redact_key(message, key))


class _TimedHTTPS(urllib.request.HTTPSHandler):
    """HTTPS whose socket timeout shrinks to the time left, so that a reply sent in small parts cannot outlast it."""

    def __init__(self, seconds: float, context):
        super().__init__(context=context)
        self.tls = context
        self.end = time.monotonic() + seconds
        self.sock = None

    def limit(self) -> None:
        left = self.end - time.monotonic()
        if left <= 0:
            raise TimeoutError()
        self.sock.settimeout(left)

    def https_open(self, req):
        handler = self

        class Connection(http.client.HTTPSConnection):
            def connect(self):
                super().connect()
                handler.sock = self.sock
                handler.limit()

        return self.do_open(Connection, req, context=self.tls)

    def read(self, resp) -> bytes:
        parts = []
        while not resp.isclosed():  # it closes itself at the end of the body
            self.limit()
            parts.append(resp.read1(65536))
            if not parts[-1]:
                break
        if resp.length:
            raise http.client.IncompleteRead(b"".join(parts), resp.length)
        return b"".join(parts)


def urllib_transport(url: str, headers: dict, body: bytes, timeout: float, total: bool = False) -> tuple:
    """POST with urllib. Returns (status, response_bytes, response_headers_dict).

    timeout bounds each socket operation. With total it bounds the reply as a whole.
    """
    if not host_allowed(url):
        raise LiveError("HOST_REFUSED", "The live host is not allowed.")
    request = urllib.request.Request(url, data=body, method="POST")
    for name, value in headers.items():
        request.add_header(name, value)
    context = ssl.create_default_context()
    timed = _TimedHTTPS(timeout, context) if total else None
    try:
        if timed is None:
            opened = urllib.request.urlopen(request, timeout=timeout, context=context)
        else:
            opened = urllib.request.build_opener(timed).open(request, timeout=timeout)
        with opened as resp:
            final = resp.geturl()
            if not host_allowed(final):
                raise LiveError("HOST_REFUSED", "The live host is not allowed.")
            raw = resp.read() if timed is None else timed.read(resp)
            status = getattr(resp, "status", None) or resp.getcode()
            hdrs = {k.lower(): v for k, v in resp.headers.items()}
            return int(status), raw, hdrs
    except LiveError:
        raise
    except urllib.error.HTTPError as exc:
        raw = b""
        try:
            raw = (exc.read() if timed is None else timed.read(exc.fp)) or b""
        except Exception:
            raw = b""
        hdrs = {}
        if exc.headers is not None:
            hdrs = {k.lower(): v for k, v in exc.headers.items()}
        return int(exc.code), raw, hdrs
    except (TimeoutError, socket.timeout) as exc:
        raise LiveError("TIMEOUT", "The live call timed out.") from exc
    except urllib.error.URLError as exc:
        reason = exc.reason
        if isinstance(reason, (TimeoutError, socket.timeout)):
            raise LiveError("TIMEOUT", "The live call timed out.") from exc
        raise LiveError("NETWORK", "The live call could not be completed.") from exc


def _parse_json(raw: bytes, key: str) -> dict:
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        _raise("UNPARSEABLE", "The live reply could not be parsed.", key)
    if not isinstance(doc, dict):
        _raise("UNPARSEABLE", "The live reply could not be parsed.", key)
    return doc


def _check_model(doc: dict, requested: str, key: str) -> None:
    got = doc.get("model")
    if got is None:
        return
    if got != requested:
        _raise("MODEL_REMAP", "The reply named a different model than the one requested.", key)


def _settings_sent(body: dict) -> dict:
    """The rating settings in a request body. None marks a setting that was not sent."""
    out = {name: body.get(name) for name in SAMPLING_SETTINGS}
    if "venice_parameters" in body:
        out["venice_parameters"] = body["venice_parameters"]
    return out


def _reply_facts(doc: dict, key: str) -> dict:
    """What a reply says about itself. A missing model name is None with a warning: never guessed, never refused."""
    def stated(name):
        value = doc.get(name)
        return redact_key(value, key)[:MAX_PROVIDER_FIELD] if isinstance(value, str) and value else None

    return {"model_returned": stated("model"), "response_id": stated("id"),
            "system_fingerprint": stated("system_fingerprint"),
            "warnings": [MODEL_NOT_RETURNED] if doc.get("model") is None else []}


def _retryable_status(status: int) -> bool:
    return status in RETRY_STATUSES or status >= 500


def retry_after_seconds(headers, now: float) -> Optional[float]:
    """Seconds asked for by a Retry-After header, a number or an HTTP date. None when absent or unreadable."""
    value = ""
    try:
        for name, content in dict(headers or {}).items():
            if str(name).lower() == "retry-after":
                value = str(content).strip()
    except (TypeError, ValueError):  # neither a mapping nor a list of pairs: the same as no header
        return None
    if re.fullmatch(r"[0-9]+(\.[0-9]+)?", value):
        return float(value)
    try:
        when = parsedate_to_datetime(value)
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        return max(0.0, when.timestamp() - now)
    except (TypeError, ValueError, OverflowError):
        return None


def _wait_before_retry(headers, attempt: int, waited: float, max_wait: Optional[float]) -> Optional[float]:
    """Seconds to wait before the next attempt, or None when the caller's time left does not cover the wait."""
    delay = retry_after_seconds(headers, time.time())
    if delay is None:
        delay = BACKOFF_FIRST_SECONDS * 2 ** attempt
        delay += random.uniform(0.0, delay)
    delay = min(delay, MAX_WAIT_SECONDS - waited)
    if max_wait is not None and waited + delay >= max_wait:
        return None
    return delay


_NO_REPLY = {"model_returned": None, "response_id": None, "system_fingerprint": None, "warnings": []}


def _post(url: str, body: dict, key: str, timeout: float, requested_model: str,
          transport: Optional[Transport], parse_reply: Callable, sleep: Optional[Callable] = None,
          max_wait: Optional[float] = None, deadline: Optional[float] = None) -> dict:
    facts = {"model_requested": requested_model, "host": urlsplit(url).hostname, "settings": _settings_sent(body),
             "attempts": 0, **_NO_REPLY}
    try:
        got = _send(url, body, key, timeout, requested_model, transport, parse_reply, sleep, max_wait, facts, deadline)
    except LiveError as exc:
        exc.provenance = facts
        raise
    return {**got, "provenance": facts}


def _send(url: str, body: dict, key: str, timeout: float, requested_model: str, transport: Optional[Transport],
          parse_reply: Callable, sleep: Optional[Callable], max_wait: Optional[float], facts: dict,
          deadline: Optional[float]) -> dict:
    """The attempts of one call. facts is brought up to date before anything can fail."""
    if not key:
        _raise("NO_KEY", "No key was supplied.", key)
    if transport is None and not host_allowed(url):
        _raise("HOST_REFUSED", "The live host is not allowed.", key)
    payload = dumps_body(body)
    headers = _headers(key)
    send = urllib_transport if transport is None else transport
    if transport is None and deadline is not None:
        send = partial(urllib_transport, total=True)
    last_error = None
    waited = 0.0
    for attempt in range(MAX_ATTEMPTS):
        left = timeout if deadline is None else min(timeout, deadline - time.monotonic())
        if deadline is not None and left <= 0:
            if last_error is None:
                last_error = LiveError("TIMEOUT", "No time was left for the live call.")
            break
        facts.update(_NO_REPLY, attempts=attempt + 1)
        try:
            status, raw, hdrs = send(url, headers, payload, left)
        except LiveError as exc:
            message = redact_key(exc.message, key)
            if exc.code == "TIMEOUT" and attempt + 1 < MAX_ATTEMPTS:
                last_error = LiveError("TIMEOUT", message)
                continue
            raise LiveError(exc.code, message) from None
        except (TimeoutError, socket.timeout):
            if attempt + 1 < MAX_ATTEMPTS:
                last_error = LiveError("TIMEOUT", "The live call timed out.")
                continue
            _raise("TIMEOUT", "The live call timed out.", key)
        except Exception:
            _raise("NETWORK", "The live call could not be completed.", key)
        if status in TERMINAL_STATUSES:
            _raise("HTTP_%d" % status, "The live call was refused with status %d." % status, key)
        if _retryable_status(status):
            retry = attempt + 1 < MAX_ATTEMPTS
            if retry and status in WAIT_STATUSES:
                room = max_wait
                if deadline is not None:
                    until = waited + deadline - time.monotonic()
                    room = until if room is None else min(room, until)
                delay = _wait_before_retry(hdrs, attempt, waited, room)
                retry = delay is not None
                if delay:
                    # A sleep that returns True was interrupted by the caller: do not send the request again.
                    retry = not (time.sleep if sleep is None else sleep)(delay)
                    waited += delay
            if retry:
                last_error = LiveError("HTTP_%d" % status, "The live call failed with status %d." % status)
                continue
            _raise("HTTP_%d" % status, "The live call failed with status %d." % status, key)
        if status != 200:
            _raise("HTTP_%d" % status, "The live call failed with status %d." % status, key)
        try:
            doc = _parse_json(raw if isinstance(raw, (bytes, bytearray)) else str(raw).encode("utf-8"), key)
            facts.update(_reply_facts(doc, key))
            _check_model(doc, requested_model, key)
            parsed = parse_reply(doc)
        except LiveError as exc:
            if exc.code == "UNPARSEABLE" and attempt + 1 < MAX_ATTEMPTS:
                last_error = LiveError(exc.code, redact_key(exc.message, key))
                continue
            raise LiveError(exc.code, redact_key(exc.message, key)) from None
        if deadline is not None and time.monotonic() > deadline:
            late = LiveError(LATE, "The live reply arrived after the time limit and was not used.")
            late.late_reply = parsed
            raise late
        return parsed
    if last_error is not None:
        raise LiveError(last_error.code, redact_key(last_error.message, key))
    _raise("NETWORK", "The live call could not be completed.", key)
    return {}


def chat_body(model: str, sys_prompt: str, user_prompt: str) -> dict:
    """The chat completions body, with the verified field values."""
    return {
        "model": model,
        "messages": [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 1.0,
        "top_p": 0.9,
        "max_tokens": 4500,
        "venice_parameters": {"include_venice_system_prompt": False},
    }


def _chat_content(doc: dict) -> str:
    choices = doc.get("choices")
    if not isinstance(choices, list) or not choices:
        raise LiveError("UNPARSEABLE", "The live reply could not be parsed.")
    first = choices[0]
    if not isinstance(first, dict):
        raise LiveError("UNPARSEABLE", "The live reply could not be parsed.")
    if first.get("finish_reason") == "length":
        raise LiveError("TRUNCATED", "The live reply was cut off at the token limit.")
    message = first.get("message")
    if not isinstance(message, dict):
        raise LiveError("UNPARSEABLE", "The live reply could not be parsed.")
    content = message.get("content")
    if content is None or (isinstance(content, str) and not content.strip()):
        raise LiveError("EMPTY", "The live reply was empty.")
    if not isinstance(content, str):
        raise LiveError("UNPARSEABLE", "The live reply could not be parsed.")
    return content


def chat_complete(model: str, sys_prompt: str, user_prompt: str, key: str, *,
                  transport: Optional[Transport] = None, timeout: float = CHAT_TIMEOUT,
                  sleep: Optional[Callable] = None, max_wait: Optional[float] = None,
                  deadline: Optional[float] = None) -> dict:
    """POST /api/v1/chat/completions. Returns "content", "model" (as returned, or None) and "provenance"."""

    def parse_reply(doc):
        return {"content": _chat_content(doc), "model": doc.get("model"), "raw": doc}

    return _post(CHAT_URL, chat_body(model, sys_prompt, user_prompt), key, timeout, model, transport, parse_reply,
                 sleep=sleep, max_wait=max_wait, deadline=deadline)


# Empty criteria strings: the operator supplies the rubric in the prompt file, not in this repository.
DECISION_CRITERIA = tuple("MHC order %s" % n for n in (
    "5", "5.5", "6", "6.5", "7", "7.5", "8", "8.5", "9", "9.5",
    "10", "10.5", "11", "11.5", "12", "12.5", "13",
))
DECISION_STATE = "The writing sample to rate is quoted in full inside the question."


def decisions_body(model: str, sys_prompt: str, user_prompt: str) -> dict:
    """The decisions body, with the verified field values."""
    criteria = {label: "" for label in DECISION_CRITERIA}
    instructions = sys_prompt + user_prompt
    return {
        "model": model,
        "state": DECISION_STATE,
        "questions": {
            "q1": {
                "type": "choice",
                "criteria": criteria,
                "instructions": instructions,
            }
        },
    }


def _decision_choice(doc: dict) -> str:
    answers = doc.get("answers")
    if not isinstance(answers, dict):
        raise LiveError("UNPARSEABLE", "The live reply could not be parsed.")
    q1 = answers.get("q1")
    if not isinstance(q1, dict):
        raise LiveError("UNPARSEABLE", "The live reply could not be parsed.")
    choice = q1.get("choice")
    if not isinstance(choice, str) or not choice.strip():
        choice = q1.get("selected")
    if choice is None or (isinstance(choice, str) and not choice.strip()):
        raise LiveError("EMPTY", "The live reply was empty.")
    if not isinstance(choice, str):
        raise LiveError("UNPARSEABLE", "The live reply could not be parsed.")
    return choice


def decide(model: str, sys_prompt: str, user_prompt: str, key: str, *,
           transport: Optional[Transport] = None, timeout: float = DECISIONS_TIMEOUT,
           sleep: Optional[Callable] = None, max_wait: Optional[float] = None,
           deadline: Optional[float] = None) -> dict:
    """POST /api/v1/decisions. Returns "choice", "model" (as returned, or None) and "provenance"."""

    def parse_reply(doc):
        return {"choice": _decision_choice(doc), "model": doc.get("model"), "raw": doc}

    return _post(DECISIONS_URL, decisions_body(model, sys_prompt, user_prompt), key, timeout, model,
                 transport, parse_reply, sleep=sleep, max_wait=max_wait, deadline=deadline)
