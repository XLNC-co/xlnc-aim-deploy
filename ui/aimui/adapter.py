# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Venice adapter interface, a MOCK provider with canned replies, and the live adapter left unbuilt.

The rating prompt, the reply-to-category parse rule, per-judge max_tokens and
temperature, and the failure threshold are not set in this preview. parse_category below is a PLACEHOLDER: a reply
counts only if it is a whole number 0 to 8; anything else is a failed read. Nobody invents a recode.
"""
from urllib.parse import urlsplit

ALLOWED_HOST = "api.venice.ai"  # the key is sent only over HTTPS, and only to this host
BASE_URL = "https://api.venice.ai/api/v1"


class ProviderError(Exception):
    """A read that failed at the provider. The message is plain and holds no key."""


def host_allowed(url):
    parts = urlsplit(url)
    return parts.scheme == "https" and parts.hostname == ALLOWED_HOST


def parse_category(reply):
    """PLACEHOLDER parse. Returns an int 0..8 or None for a failed read."""
    if not isinstance(reply, str):
        return None
    s = reply.strip()
    if s.isascii() and s.isdigit():
        n = int(s)
        if 0 <= n <= 8:
            return n
    return None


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
            raise ProviderError("No key was supplied.")
        if judge not in self.CANNED:
            raise ProviderError("The mock has no canned replies for that judge.")
        if self.delay:
            import time
            time.sleep(self.delay)
        replies = self.CANNED[judge]
        reply = replies[read_index % len(replies)]
        if self.after_read is not None:
            self.after_read(read_index)
        return reply


class VeniceProvider(Provider):
    """The real HTTP call. UNIMPLEMENTED in this stub, behind the --live flag (make_provider(live=True)).
    Not built yet: Bearer header, POST BASE_URL + "/chat/completions", 120 s timeout,
    host allowlist check, redacted errors. The keyless model listing GET BASE_URL + "/models?type=text"."""
    name = "venice"

    def list_models(self):
        raise NotImplementedError("The live listing is not built in this stub.")

    def complete(self, *, judge, text, key, read_index):
        raise NotImplementedError("The live provider call is not built in this stub.")


def make_provider(live=False, **mock_kwargs):
    return VeniceProvider() if live else MockProvider(**mock_kwargs)
