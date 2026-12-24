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

    def complete(self, *, judge, text, key, read_index, prompt=None, model=None, surfaces=None):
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
        use_model = model or self.routes.get(judge) or judge
        try:
            got = rate_one(
                identity=judge, model=use_model, text=text, sys_prompt=sys_prompt,
                user_template=user_template, key=key, surfaces=use_surfaces, transport=self.transport,
            )
        except LiveError as exc:
            raise ProviderError(redact_key(exc.message, key), code=exc.code) from None
        return str(got["category"])


def make_provider(live=False, **mock_kwargs):
    return VeniceProvider() if live else MockProvider(**mock_kwargs)
