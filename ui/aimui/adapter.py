# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Venice adapter: a MOCK provider with canned replies, and a live BYOK provider.

The live provider uses aim.deploy.live.venice and aim.deploy.live.rating. The default rating prompt is the built-in MHC scale; a custom prompt may still be supplied
at runtime. parse_category remains the mock placeholder: a reply counts only if it is a whole number 0 to 8.
"""
import sys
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

    def complete(self, *, judge, text, key, read_index):
        if not key:
            raise ProviderError("No key was supplied.", code="NO_KEY")
        if judge in self.CANNED:
            replies = self.CANNED[judge]
        else:
            replies = _panel_mock_replies(judge)
        if self.delay:
            import time
            time.sleep(self.delay)
        reply = replies[read_index % len(replies)]
        if self.after_read is not None:
            self.after_read(read_index)
        return reply


def _panel_mock_replies(judge):
    """Deterministic made-up replies for a panel identity that is not one of the three stub judges."""
    seed = sum(ord(ch) for ch in str(judge))
    return [str(((seed + i) % 5) + 3) for i in range(8)]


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

    def complete(self, *, judge, text, key, read_index, prompt=None, model=None, surfaces=None, sleep=None):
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
        try:
            got = rate_one(
                identity=judge, model=use_model, text=text, sys_prompt=sys_prompt,
                user_template=user_template, key=key, surfaces=use_surfaces, transport=self.transport,
                sleep=sleep,
            )
        except LiveError as exc:
            raise ProviderError(redact_key(exc.message, key), code=exc.code) from None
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


class OpenAICompatibleProvider(Provider):
    """HTTPS OpenAI-compatible chat completions for a non-Venice host."""
    is_mock = False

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

    def complete(self, *, judge, text, key, read_index, prompt=None, model=None, surfaces=None):
        import json
        import ssl
        import urllib.error
        import urllib.request
        from aim.deploy.live.rating import fill_user, load_prompt, parse_chat_category
        from aim.deploy.live.venice import LiveError, dumps_body, redact_key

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
        body = dumps_body(_openai_chat_body(use_model, sys_prompt, fill_user(user_template, text)))
        headers = {"Authorization": "Bearer " + key, "Content-Type": "application/json"}
        try:
            if self.transport is not None:
                status, raw, _hdrs = self.transport(url, headers, body, 60)
            else:
                request = urllib.request.Request(url, data=body, method="POST")
                for name, value in headers.items():
                    request.add_header(name, value)
                context = ssl.create_default_context()
                host = self.allowed_host or urlsplit(url).hostname
                opener = urllib.request.build_opener(
                    urllib.request.HTTPSHandler(context=context),
                    make_refuse_cross_host_redirect(host),
                )
                with opener.open(request, timeout=60) as resp:
                    status = getattr(resp, "status", None) or resp.getcode()
                    raw = resp.read()
                    final = resp.geturl()
                    if not openai_host_allowed(final, host):
                        raise ProviderError("The live host is not allowed.", code="HOST_REFUSED")
        except ProviderError:
            raise
        except Exception:
            raise ProviderError("The live call could not be completed.", code="NETWORK") from None
        if int(status) != 200:
            raise ProviderError("The live call failed with status %d." % int(status), code="HTTP_%d" % int(status))
        try:
            doc = json.loads(raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else str(raw))
            content = doc["choices"][0]["message"]["content"]
        except Exception:
            raise ProviderError("The live reply could not be parsed.", code="UNPARSEABLE") from None
        if not isinstance(content, str) or not content.strip():
            raise ProviderError("The live reply was empty.", code="EMPTY")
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

    def complete(self, *, judge, text, key, read_index, prompt=None, model=None, surfaces=None, sleep=None):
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
                                        sleep=sleep)
        host = route.get("host")
        other = OpenAICompatibleProvider(
            route["provider"], chat_url=route.get("url") or "", allowed_host=host,
            transport=self.transport, prompt=prompt or self.prompt, routes=self.routes,
            keystore=self.keystore,
        )
        return other.complete(judge=judge, text=text, key=use_key, read_index=read_index,
                              prompt=prompt, model=route["model"], surfaces=surfaces)


def make_provider(live=False, **mock_kwargs):
    return VeniceProvider() if live else MockProvider(**mock_kwargs)
