# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Venice adapter: a MOCK provider with canned replies, and a live BYOK provider.

The live provider uses aim.deploy.live.venice and aim.deploy.live.rating. The default rating prompt is the built-in MHC scale; a custom prompt may still be supplied
at runtime. parse_category remains the mock placeholder: a reply counts only if it is a whole number 0 to 8.

A live call may carry a deadline, a time.monotonic() value. Nothing is sent after it, each attempt gets no more than the
time left, and a call that runs out of time is TIMED_OUT.

A call may also carry a dict, facts. The provider writes in it what is known of the call: the keys of
aim.deploy.live.rating.PROVENANCE_KEYS, and "reply_text" only when keep_reply is true.
"""
import inspect
import re
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

ALLOWED_HOST = "api.venice.ai"  # the key is sent only over HTTPS, and only to this host
BASE_URL = "https://api.venice.ai/api/v1"

_REPO = Path(__file__).resolve().parents[2]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))


class ProviderError(Exception):
    """A read that failed at the provider. The message is plain and holds no key."""

    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


def host_allowed(url):
    parts = urlsplit(url)
    return parts.scheme == "https" and parts.hostname == ALLOWED_HOST


def parse_category(reply):
    """PLACEHOLDER parse for the mock. Returns an int 0..8 or None for a failed read."""
    if not isinstance(reply, str):
        return None
    s = reply.strip()
    if s.isascii() and s.isdigit():
        n = int(s)
        if 0 <= n <= 8:
            return n
    return None


def classify_unusable_reply(reply):
    """EMPTY, REFUSED, OFF_SCALE, or UNPARSEABLE for a mock reply with no valid 0-8 category."""
    from aim.deploy.live.rating import classify_unusable_reply as classify
    return classify(reply)


class Provider:
    """Adapter interface. A provider never stores the key it is handed."""
    name = "abstract"
    is_mock = False

    def list_models(self):
        raise NotImplementedError

    def complete(self, *, judge, text, key, read_index):
        raise NotImplementedError


class MockProvider(Provider):
    """Canned replies. No network, no key use beyond checking one was supplied."""
    name = "mock"
    is_mock = True

    # Canned, made-up replies for the stub. They are not calibration data.
    CANNED = {
        "mistral-small-3-2-24b-instruct": ["4", "5", "4", "NS", "5", "4", "6", "4"],
        "z-ai-glm-5-3-flash": ["5", "5", "4", "5", "6", "5", "4", "5"],
        "deepseek-v4-1-flash-1017": ["4", "4", "5", "unclear", "4", "5", "4", "4"],
    }

    def __init__(self, delay=0.0, after_read=None, listing=None, listing_fails=False):
        self.delay = delay
        self.after_read = after_read
        self._listing = listing
        self._listing_fails = listing_fails

    def list_models(self):
        if self._listing_fails:
            raise ProviderError("The listing could not be read.")
        if self._listing is not None:
            return list(self._listing)
        return list(self.CANNED.keys())

    def complete(self, *, judge, text, key, read_index, facts=None, keep_reply=False):
        if not key:
            raise ProviderError("No key was supplied.", code="NO_KEY")
        if judge in self.CANNED:
            replies = self.CANNED[judge]
        else:
            replies = _panel_mock_replies(judge)
        if self.delay:
            time.sleep(self.delay)
        reply = replies[read_index % len(replies)]
        if facts is not None:
            from aim.deploy.live.rating import _add_reply
            facts.update(model_requested=judge, surface="canned replies", attempts=1, warnings=[])
            _add_reply(facts, reply, key, keep_reply)
        if self.after_read is not None:
            self.after_read(read_index)
        return reply


def _panel_mock_replies(judge):
    """Deterministic made-up replies for a panel identity that is not one of the three stub judges."""
    seed = sum(ord(ch) for ch in str(judge))
    return [str(((seed + i) % 5) + 3) for i in range(8)]


TIMED_OUT_MESSAGE = "The live call timed out."


def _deadline_options(rate_one, transport, sleep, deadline):
    """The keywords that hold one Venice call to its deadline. rate_one keeps it itself where it takes one; otherwise
    the transport and the rate-limit wait are held to it here."""
    if deadline is None:
        return {"transport": transport, "sleep": sleep}
    if "deadline" in inspect.signature(rate_one).parameters:
        return {"transport": transport, "sleep": sleep, "deadline": deadline}
    from aim.deploy.live.venice import LiveError, urllib_transport

    def send(url, headers, body, timeout):
        left = deadline - time.monotonic()
        if left <= 0:
            raise LiveError("TIMEOUT", TIMED_OUT_MESSAGE)
        got = (transport or urllib_transport)(url, headers, body, min(timeout, left))
        if got[0] == 200 and time.monotonic() > deadline:
            raise LiveError("TIMEOUT", TIMED_OUT_MESSAGE)
        return got

    def wait(seconds):
        # True means that the wait was cut short, so the request is not sent again.
        return True if time.monotonic() + seconds >= deadline else (sleep or time.sleep)(seconds)

    return {"transport": send, "sleep": wait}


class VeniceProvider(Provider):
    """Live BYOK calls. clef-api uses /api/v1/decisions; every other judge uses /api/v1/chat/completions."""
    name = "venice"
    is_mock = False

    def __init__(self, transport=None, surfaces=None, prompt=None, routes=None):
        self.transport = transport
        self.surfaces = surfaces
        self.prompt = prompt
        self.routes = routes or {}

    def list_models(self):
        from aim.deploy.live.rating import list_level_identities
        seen = []
        from .seats import LEVEL_TEXTS
        for level_text in LEVEL_TEXTS:
            level = int(level_text)
            for ident in list_level_identities(level):
                if ident not in seen:
                    seen.append(ident)
        return seen

    def complete(self, *, judge, text, key, read_index, prompt=None, model=None, surfaces=None, sleep=None,
                 deadline=None, facts=None, keep_reply=False):
        from aim.deploy.live.rating import load_surfaces, rate_one
        from aim.deploy.live.venice import LiveError, redact_key
        if not key:
            raise ProviderError("No key was supplied.", code="NO_KEY")
        pair = prompt if prompt is not None else self.prompt
        if not pair:
            from aim.deploy.live.rating import load_prompt
            pair = load_prompt(None)
        sys_prompt, user_template = pair
        use_surfaces = surfaces if surfaces is not None else (self.surfaces or load_surfaces())
        use_model = model_for_provider(judge, "venice", _routes_with(judge, model, self.routes))
        facts = {} if facts is None else facts
        facts.update(model_requested=use_model, host=ALLOWED_HOST)  # known also when the call never comes back
        try:
            got = rate_one(
                identity=judge, model=use_model, text=text, sys_prompt=sys_prompt,
                user_template=user_template, key=key, surfaces=use_surfaces, keep_reply=keep_reply,
                **_deadline_options(rate_one, self.transport, sleep, deadline),
            )
        except LiveError as exc:
            facts.update(exc.provenance or {})
            if exc.code in ("TIMEOUT", "LATE"):  # LATE: the reply came after the deadline and is not used
                raise ProviderError(TIMED_OUT_MESSAGE, code="TIMED_OUT") from None
            raise ProviderError(redact_key(exc.message, key), code=exc.code) from None
        facts.update(got.get("provenance") or {})
        return str(got["category"])


NON_VENICE_HOST_NOTE = (
    "This judge was calibrated on Venice.ai and routed through another host. "
    "The location is not a Venice-hosted reading."
)


def _route_model_id(identity, routes):
    if not isinstance(routes, dict):
        return None
    row = routes.get(identity)
    if isinstance(row, dict) and isinstance(row.get("model_id"), str) and row["model_id"]:
        return row["model_id"]
    if isinstance(row, str) and row:
        return row
    return None


def _routes_with(judge, model, routes):
    """The routes for one call. A model the caller names wins; the judge identity itself is not a model id."""
    return {judge: model} if model and model != judge else routes


def model_for_provider(identity, provider, routes=None):
    """Return the model id for a calibrated identity on one provider, or None.

    It is the routed id, or else the identity without its @date, as in aim.deploy.live.rating.model_id_for."""
    if not isinstance(identity, str) or not identity:
        return None
    from aim.deploy.live.rating import base_identity
    slug = _route_model_id(identity, routes) or base_identity(identity)
    if provider == "openai" and not str(slug).startswith("gpt"):
        return None
    if provider == "xai" and not str(slug).startswith("grok"):
        return None
    return slug


def openai_host_allowed(url, allowed_host):
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.hostname != allowed_host:
        return False
    if parts.username is not None or parts.password is not None:
        return False
    if parts.port not in (None, 443):
        return False
    return True


def make_refuse_cross_host_redirect(allowed_host):
    import urllib.request

    class RefuseCrossHostRedirect(urllib.request.HTTPRedirectHandler):
        """Refuse a 30x that would leave the allowed HTTPS host before following it."""

        def redirect_request(self, req, fp, code, msg, headers, newurl):
            if not openai_host_allowed(newurl, allowed_host):
                raise ProviderError("The live host is not allowed.", code="HOST_REFUSED")
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    return RefuseCrossHostRedirect()


def _openai_chat_body(model, sys_prompt, user_prompt):
    return {
        "model": model,
        "messages": [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 1.0,
        "top_p": 0.9,
        "max_tokens": 4500,
    }


def _read_until(resp, deadline):
    """The body of a reply. The deadline is checked before each part, so a reply sent in small parts cannot outlast it."""
    parts = []
    while True:
        if time.monotonic() >= deadline:
            raise TimeoutError()
        part = resp.read1(65536)
        if not part:
            break
        parts.append(part)
    if getattr(resp, "length", None):
        raise ConnectionError()  # the connection ended before the whole reply was read
    return b"".join(parts)


# What a host adds to the name it was asked for when it names the dated version that answered: -2024-08-06, -20240806,
# -0806 (month and day) or -2408 (year and month).
_DATED_TAIL = re.compile(r"[-@](20[0-9]{2}-[0-9]{2}-[0-9]{2}|20[0-9]{6}|(0[1-9]|1[0-2])([0-2][0-9]|3[01])"
                         r"|2[0-9](0[1-9]|1[0-2]))")


def _check_returned_model(doc, requested, facts, key):
    """The check of aim.deploy.live.venice, for hosts that can answer with a longer dated name of the same model. That
    name is accepted with a warning. A reply without a name has its own warning. Any other name is refused."""
    from aim.deploy.live.venice import _check_model
    got = doc.get("model")
    if isinstance(got, str) and got.startswith(requested) and _DATED_TAIL.fullmatch(got[len(requested):]):
        facts["warnings"].append("the host answered with a dated model name")
        return
    _check_model(doc, requested, key)


class OpenAICompatibleProvider(Provider):
    """HTTPS OpenAI-compatible chat completions for a non-Venice host. A 429 or 503 is retried once after the wait that
    the Venice transport uses. Any other status fails the read with its own code."""
    is_mock = False
    CALL_SECONDS = 60.0  # the time for one call when the caller sets no deadline

    def __init__(self, provider, *, chat_url, allowed_host=None, transport=None, prompt=None,
                 routes=None, keystore=None):
        self.name = provider
        self.provider = provider
        self.chat_url = chat_url
        self.allowed_host = allowed_host
        self.transport = transport
        self.prompt = prompt
        self.routes = routes or {}
        self.keystore = keystore

    def list_models(self):
        return VeniceProvider().list_models()

    def _send_once(self, url, headers, body, deadline):
        """One attempt. Returns (status, response_bytes, response_headers)."""
        import ssl
        import urllib.error
        import urllib.request
        left = deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError()
        if self.transport is not None:
            return self.transport(url, headers, body, left)
        request = urllib.request.Request(url, data=body, method="POST")
        for name, value in headers.items():
            request.add_header(name, value)
        context = ssl.create_default_context()
        host = self.allowed_host or urlsplit(url).hostname
        opener = urllib.request.build_opener(
            urllib.request.HTTPSHandler(context=context),
            make_refuse_cross_host_redirect(host),
        )
        try:
            with opener.open(request, timeout=left) as resp:
                if not openai_host_allowed(resp.geturl(), host):
                    raise ProviderError("The live host is not allowed.", code="HOST_REFUSED")
                return getattr(resp, "status", None) or resp.getcode(), _read_until(resp, deadline), {}
        except urllib.error.HTTPError as exc:
            exc.close()
            return exc.code, b"", dict(exc.headers or {})
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, TimeoutError):
                raise TimeoutError() from None
            raise

    def _send(self, url, headers, body, deadline, sleep, facts):
        """The attempts of one call. Returns (status, response_bytes)."""
        from aim.deploy.live.venice import MAX_ATTEMPTS, WAIT_STATUSES, _wait_before_retry
        for attempt in range(MAX_ATTEMPTS):
            facts["attempts"] = attempt + 1
            try:
                status, raw, got = self._send_once(url, headers, body, deadline)
            except ProviderError:
                raise
            except TimeoutError:
                raise ProviderError(TIMED_OUT_MESSAGE, code="TIMED_OUT") from None
            except Exception:
                raise ProviderError("The live call could not be completed.", code="NETWORK") from None
            if int(status) not in WAIT_STATUSES or attempt + 1 == MAX_ATTEMPTS:
                break
            # None: the time left does not cover the wait. A sleep that returns True was interrupted by the caller.
            delay = _wait_before_retry(got, attempt, 0.0, deadline - time.monotonic())
            if delay is None or (delay and (sleep or time.sleep)(delay)):
                break
        return int(status), raw

    def complete(self, *, judge, text, key, read_index, prompt=None, model=None, surfaces=None, sleep=None,
                 deadline=None, facts=None, keep_reply=False):
        import json
        from aim.deploy.calibration_age import utc_now
        from aim.deploy.live.rating import (
            SURFACE_CHAT, _add_reply, fill_user, load_prompt, parse_chat_category, prompt_kind, prompt_sha256,
        )
        from aim.deploy.live.venice import (
            TERMINAL_STATUSES, LiveError, _chat_content, _reply_facts, _settings_sent, dumps_body,
        )

        if not key:
            raise ProviderError("No key was supplied.", code="NO_KEY")
        pair = prompt if prompt is not None else self.prompt
        if not pair:
            pair = load_prompt(None)
        sys_prompt, user_template = pair
        use_model = model_for_provider(judge, self.provider, _routes_with(judge, model, self.routes))
        if not use_model:
            raise ProviderError("This judge has no route on the configured provider.", code="NO_ROUTE")
        url = self.chat_url
        if self.transport is None:
            host = self.allowed_host
            if host is None:
                host = urlsplit(url).hostname
            if not openai_host_allowed(url, host):
                raise ProviderError("The live host is not allowed.", code="HOST_REFUSED")
        request = _openai_chat_body(use_model, sys_prompt, fill_user(user_template, text))
        body = dumps_body(request)
        facts = {} if facts is None else facts
        facts.update(model_requested=use_model, host=urlsplit(url).hostname, surface=SURFACE_CHAT,
                     settings=_settings_sent(request), prompt_sha256=prompt_sha256(sys_prompt, user_template),
                     prompt_kind=prompt_kind(sys_prompt, user_template), attempts=0, warnings=[],
                     called_utc=utc_now().isoformat(timespec="milliseconds").replace("+00:00", "Z"))
        headers = {"Authorization": "Bearer " + key, "Content-Type": "application/json"}
        if deadline is None:
            deadline = time.monotonic() + self.CALL_SECONDS
        status, raw = self._send(url, headers, body, deadline, sleep, facts)
        if status != 200:
            verb = "was refused" if status in TERMINAL_STATUSES else "failed"
            raise ProviderError("The live call %s with status %d." % (verb, status), code="HTTP_%d" % status)
        if time.monotonic() > deadline:  # the reply came after the deadline and is not used
            raise ProviderError(TIMED_OUT_MESSAGE, code="TIMED_OUT")
        try:
            doc = json.loads(raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else str(raw))
            facts.update(_reply_facts(doc, key))
            _check_returned_model(doc, use_model, facts, key)
            content = _chat_content(doc)
        except LiveError as exc:
            raise ProviderError(exc.message, code=exc.code) from None
        except Exception:
            raise ProviderError("The live reply could not be parsed.", code="UNPARSEABLE") from None
        _add_reply(facts, content, key, keep_reply)
        category = parse_chat_category(content)
        if category is None:
            from aim.deploy.live.rating import classify_unusable_reply, unusable_reply_message
            code = classify_unusable_reply(content)
            raise ProviderError(unusable_reply_message(code), code=code)
        return str(category)


class RoutingProvider(Provider):
    """Venice when that key is present; otherwise a configured OpenAI-compatible host."""
    name = "venice"
    is_mock = False

    def __init__(self, keystore=None, transport=None, surfaces=None, prompt=None, routes=None):
        self.keystore = keystore
        self.transport = transport
        self.surfaces = surfaces
        self.prompt = prompt
        self.routes = routes or {}
        self.venice = VeniceProvider(transport=transport, surfaces=surfaces, prompt=prompt, routes=routes)
        self.last_route = None

    def list_models(self):
        return self.venice.list_models()

    def _custom_url(self):
        from .keystore import chat_url_for
        base = None if self.keystore is None else self.keystore.base_url("custom")
        return chat_url_for("custom", base)

    def route_for(self, judge, model=None):
        from .keystore import PROVIDERS, host_of_url
        routes = _routes_with(judge, model, self.routes)
        store = self.keystore
        if store is None:
            return {"provider": "venice", "model": model_for_provider(judge, "venice", routes),
                    "host": ALLOWED_HOST, "non_venice": False}
        chosen = store.default_provider()
        if chosen is None:
            return None
        if chosen == "venice":
            return {"provider": "venice", "model": model_for_provider(judge, "venice", routes),
                    "host": ALLOWED_HOST, "non_venice": False, "key": store.get("venice")}
        model = model_for_provider(judge, chosen, routes)
        if not model:
            return {"provider": chosen, "model": None, "host": None, "non_venice": True, "skip": True,
                    "key": store.get(chosen)}
        if chosen == "custom":
            url = self._custom_url()
            host = host_of_url(url)
        else:
            url = PROVIDERS[chosen]["chat_url"]
            host = host_of_url(url)
        return {"provider": chosen, "model": model, "host": host, "non_venice": True,
                "url": url, "key": store.get(chosen)}

    def complete(self, *, judge, text, key, read_index, prompt=None, model=None, surfaces=None, sleep=None,
                 deadline=None, facts=None, keep_reply=False):
        route = self.route_for(judge, model)
        self.last_route = route
        if route is None:
            raise ProviderError("No key was supplied.", code="NO_KEY")
        if route.get("skip") or not route.get("model"):
            raise ProviderError("This judge has no route on the configured provider.", code="NO_ROUTE")
        use_key = route.get("key") or key
        if route["provider"] == "venice":
            return self.venice.complete(judge=judge, text=text, key=use_key, read_index=read_index,
                                        prompt=prompt, model=route["model"], surfaces=surfaces,
                                        sleep=sleep, deadline=deadline, facts=facts, keep_reply=keep_reply)
        host = route.get("host")
        other = OpenAICompatibleProvider(
            route["provider"], chat_url=route.get("url") or "", allowed_host=host,
            transport=self.transport, prompt=prompt or self.prompt, routes=self.routes,
            keystore=self.keystore,
        )
        return other.complete(judge=judge, text=text, key=use_key, read_index=read_index,
                              prompt=prompt, model=route["model"], surfaces=surfaces, sleep=sleep, deadline=deadline,
                              facts=facts, keep_reply=keep_reply)


def make_provider(live=False, **mock_kwargs):
    return VeniceProvider() if live else MockProvider(**mock_kwargs)
