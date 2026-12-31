# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Key custody. Keys come from environment variables, or are pasted for this
session. They live only in memory. There is NO file path for a key.
The browser only ever learns whether a key is present and where it came from."""
import base64
import json
import os
import re
import threading
import ipaddress
from urllib.parse import quote, quote_plus, urlsplit

DEFAULT_ENV_NAME = "VENICE_API_KEY"
TARGET_KEY_KEYS = ("AIM_ACTIVE_TARGET_KEY",)  # the key of an active target; aimui/active.py reads it
PROVIDER_ORDER = ("venice", "openrouter", "openai", "xai", "custom")
NON_VENICE_ORDER = ("openrouter", "openai", "xai", "custom")

PROVIDERS = {
    "venice": {
        "label": "Venice.ai",
        "is_default": True,
        "env_name": "VENICE_API_KEY",
        "supports_base_url": False,
        "chat_url": None,
    },
    "openrouter": {
        "label": "OpenRouter",
        "is_default": False,
        "env_name": "OPENROUTER_API_KEY",
        "supports_base_url": False,
        "chat_url": "https://openrouter.ai/api/v1/chat/completions",
    },
    "openai": {
        "label": "OpenAI",
        "is_default": False,
        "env_name": "OPENAI_API_KEY",
        "supports_base_url": False,
        "chat_url": "https://api.openai.com/v1/chat/completions",
    },
    "xai": {
        "label": "xAI",
        "is_default": False,
        "env_name": "XAI_API_KEY",
        "supports_base_url": False,
        "chat_url": "https://api.x.ai/v1/chat/completions",
    },
    "custom": {
        "label": "Custom OpenAI-compatible",
        "is_default": False,
        "env_name": "AIM_CUSTOM_API_KEY",
        "supports_base_url": True,
        "chat_url": None,
    },
}


class KeyError_(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def looks_like_key(value):
    if not isinstance(value, str):
        return False
    if not (8 <= len(value) <= 512):
        return False
    return value.isprintable() and not any(c.isspace() for c in value)


def validate_base_url(value):
    """Return a cleaned HTTPS base URL, or raise KeyError_('BASE_URL_INVALID')."""
    if not isinstance(value, str) or not value:
        raise KeyError_("BASE_URL_INVALID")
    if any(ord(c) < 32 or c.isspace() for c in value):
        raise KeyError_("BASE_URL_INVALID")
    try:
        parts = urlsplit(value)
    except ValueError:
        raise KeyError_("BASE_URL_INVALID") from None
    if parts.scheme != "https":
        raise KeyError_("BASE_URL_INVALID")
    if parts.username is not None or parts.password is not None:
        raise KeyError_("BASE_URL_INVALID")
    if "@" in (parts.netloc or ""):
        raise KeyError_("BASE_URL_INVALID")
    if not parts.hostname:
        raise KeyError_("BASE_URL_INVALID")
    if parts.port not in (None, 443):
        raise KeyError_("BASE_URL_INVALID")
    if _is_cloud_metadata_host(parts.hostname):
        raise KeyError_("BASE_URL_INVALID")
    return value.rstrip("/")


_METADATA_HOSTS = frozenset((
    "169.254.169.254",
    "fd00:ec2::254",
))


def _is_cloud_metadata_host(hostname):
    host = str(hostname or "").strip().lower().rstrip(".")
    if host in _METADATA_HOSTS:
        return True
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        return False
    if addr == ipaddress.ip_address("169.254.169.254"):
        return True
    if isinstance(addr, ipaddress.IPv6Address):
        mapped = addr.ipv4_mapped
        if mapped is not None and mapped == ipaddress.ip_address("169.254.169.254"):
            return True
        if addr == ipaddress.ip_address("fd00:ec2::254"):
            return True
    return False


def chat_url_for(provider, base_url=None):
    spec = PROVIDERS.get(provider)
    if spec is None:
        raise KeyError_("PROVIDER_UNKNOWN")
    if provider == "custom":
        root = validate_base_url(base_url)
        if root.endswith("/chat/completions"):
            return root
        return root + "/chat/completions"
    return spec["chat_url"]


def host_of_url(url):
    try:
        return urlsplit(url).hostname
    except ValueError:
        return None


def _secret_forms(value):
    """One secret as it is and as it looks percent-encoded, JSON-escaped and in base64."""
    raw = value.encode("utf-8", "surrogateescape")
    percent = {quote(raw, safe=""), quote(raw), quote_plus(raw)}
    encoded = {base64.b64encode(raw).decode("ascii"), base64.urlsafe_b64encode(raw).decode("ascii")}
    return ({value}
            | percent | {re.sub(r"%[0-9A-F]{2}", lambda m: m.group(0).lower(), p) for p in percent}
            | {json.dumps(value)[1:-1], json.dumps(value, ensure_ascii=False)[1:-1]}
            | encoded | {e.rstrip("=") for e in encoded})


class KeyStore:
    """Memory-only per-provider keys. Never writes a key to disk."""

    def __init__(self, environ=None):
        self._environ = os.environ if environ is None else environ
        self._lock = threading.Lock()
        self._slots = {}
        for name, spec in PROVIDERS.items():
            self._slots[name] = {
                "session_key": None,
                "env_name": spec["env_name"],
                "base_url": None,
                "explicit_env": False,
            }

    def _require_provider(self, provider):
        if provider not in PROVIDERS:
            raise KeyError_("PROVIDER_UNKNOWN")
        return provider

    def set_session_key(self, provider, value, base_url=None):
        provider = self._require_provider(provider)
        if not looks_like_key(value):
            raise KeyError_("KEY_INVALID")
        cleaned = None
        if PROVIDERS[provider]["supports_base_url"]:
            cleaned = validate_base_url(base_url)
        elif base_url not in (None, ""):
            raise KeyError_("BASE_URL_INVALID")
        with self._lock:
            self._slots[provider]["session_key"] = value
            if cleaned is not None:
                self._slots[provider]["base_url"] = cleaned

    def set_env_name(self, provider, name=None, base_url=None):
        provider = self._require_provider(provider)
        env_name = PROVIDERS[provider]["env_name"] if name in (None, "") else name
        # Only the provider's own variable or a name of the AIM form, so no unrelated secret can be bound.
        from .access import KEY_NAME_PATTERN  # imported here because access.py imports this module
        if not isinstance(env_name, str) or not (
                env_name == PROVIDERS[provider]["env_name"] or KEY_NAME_PATTERN.fullmatch(env_name)):
            raise KeyError_("ENV_NAME_INVALID")
        if not looks_like_key(self._environ.get(env_name)):
            raise KeyError_("ENV_NOT_SET")
        cleaned = None
        if PROVIDERS[provider]["supports_base_url"]:
            current = None
            with self._lock:
                current = self._slots[provider]["base_url"]
            cleaned = validate_base_url(base_url if base_url not in (None, "") else current)
        elif base_url not in (None, ""):
            raise KeyError_("BASE_URL_INVALID")
        with self._lock:
            self._slots[provider]["env_name"] = env_name
            self._slots[provider]["explicit_env"] = True
            if cleaned is not None:
                self._slots[provider]["base_url"] = cleaned

    def forget(self, provider=None):
        with self._lock:
            names = PROVIDER_ORDER if provider is None else (self._require_provider(provider),)
            for name in names:
                self._slots[name]["session_key"] = None
                self._slots[name]["env_name"] = PROVIDERS[name]["env_name"]
                self._slots[name]["explicit_env"] = False
                if provider is not None or name == "custom":
                    if name == "custom":
                        self._slots[name]["base_url"] = None

    def _openai_ambient_blocked(self):
        """Ignore ambient OPENAI_API_KEY when OPENAI_BASE_URL points away from api.openai.com."""
        raw = self._environ.get("OPENAI_BASE_URL")
        if not isinstance(raw, str) or not raw.strip():
            return False
        parts = urlsplit(raw.strip())
        host = parts.hostname
        if parts.scheme.lower() != "https" or not host:
            return True
        return host.lower().rstrip(".") != "api.openai.com"

    def _env_value(self, provider):
        if provider == "openai" and self._openai_ambient_blocked() and not self._slots[provider].get("explicit_env"):
            return None
        name = self._slots[provider]["env_name"]
        value = self._environ.get(name)
        return value if looks_like_key(value) else None

    def get(self, provider=None):
        """For the provider adapter only. Never put this in a response, a log line or a file."""
        if provider is None:
            chosen = self.default_provider()
            if chosen is None:
                return None
            provider = chosen
        provider = self._require_provider(provider)
        with self._lock:
            session = self._slots[provider]["session_key"]
        if session is not None:
            return session
        return self._env_value(provider)

    def default_provider(self):
        if self.get_present("venice"):
            return "venice"
        for name in NON_VENICE_ORDER:
            if self.get_present(name):
                if name == "custom" and not self.base_url("custom"):
                    continue
                return name
        return None

    def get_present(self, provider):
        return self.get(provider) is not None if provider != "custom" else (
            (self._session_or_env_present("custom") and bool(self.base_url("custom")))
        )

    def _session_or_env_present(self, provider):
        with self._lock:
            if self._slots[provider]["session_key"] is not None:
                return True
        return self._env_value(provider) is not None

    def any_present(self):
        return self.default_provider() is not None

    def base_url(self, provider):
        provider = self._require_provider(provider)
        with self._lock:
            return self._slots[provider]["base_url"]

    def secrets(self):
        """Every value the redaction filter must hide, in each encoded form. Longest first, so a key that
        starts another key never leaves the tail of the longer one in view."""
        out = []
        with self._lock:
            slots = {name: dict(slot) for name, slot in self._slots.items()}
        for name, slot in slots.items():
            if slot["session_key"]:
                out.append(slot["session_key"])
            value = self._environ.get(slot["env_name"])
            if value:
                out.append(value)
            default_name = PROVIDERS[name]["env_name"]
            if default_name != slot["env_name"]:
                extra = self._environ.get(default_name)
                if extra:
                    out.append(extra)
        for name in TARGET_KEY_KEYS:
            value = (self._environ.get(name) or "").strip()
            if value:
                out.append(value)
        forms = set().union(*(_secret_forms(value) for value in out))
        return sorted(forms, key=lambda form: (-len(form), form))

    def provider_status(self, provider):
        provider = self._require_provider(provider)
        spec = PROVIDERS[provider]
        with self._lock:
            has_session = self._slots[provider]["session_key"] is not None
            env_name = self._slots[provider]["env_name"]
            base_url = self._slots[provider]["base_url"]
            explicit_env = bool(self._slots[provider].get("explicit_env"))
        usable_env = self._env_value(provider) is not None
        env_present = looks_like_key(self._environ.get(env_name))
        if provider == "openai" and self._openai_ambient_blocked() and not explicit_env:
            env_present = False
            usable_env = False
        if has_session:
            source = "session"
            key_present = True
        elif usable_env:
            source = "env"
            key_present = True
        else:
            source = None
            key_present = False
        explicit_connected = bool(has_session or (explicit_env and usable_env))
        if provider == "custom" and key_present and not base_url:
            # A custom key without a validated base URL cannot be used yet.
            pass
        return {
            "provider": provider,
            "label": spec["label"],
            "key_present": key_present,
            "env_present": bool(env_present),
            "source": source,
            "env_name": env_name,
            "base_url": base_url,
            "supports_base_url": spec["supports_base_url"],
            "is_default": spec["is_default"],
            "explicit_connected": explicit_connected,
        }

    def keys_status(self):
        return [self.provider_status(name) for name in PROVIDER_ORDER]

    def connected_count(self):
        """Session keys and explicitly bound env vars. Ambient shell keys are not counted
        once any session key is saved, and a blocked OpenAI ambient key is never counted."""
        rows = self.keys_status()
        explicit = [row for row in rows if row.get("explicit_connected")]
        if explicit:
            return len(explicit)
        return sum(1 for row in rows if row.get("key_present") and (row.get("provider") != "custom" or row.get("base_url")))

    def status(self):
        """Legacy Venice status: presence and source only, never the secret."""
        row = self.provider_status("venice")
        return {"key_present": row["key_present"], "source": row["source"], "env_name": row["env_name"]}

    def endpoint_status(self, provider):
        row = self.provider_status(provider)
        return {
            "ok": True,
            "provider": provider,
            "status": {
                "key_present": row["key_present"],
                "source": row["source"],
                "env_name": row["env_name"],
                "base_url": row["base_url"],
            },
        }


class KeyHolder(KeyStore):
    """Legacy Venice holder. Existing tests keep constructing this type."""

    def __init__(self, environ=None, env_name=DEFAULT_ENV_NAME):
        super().__init__(environ=environ)
        if env_name != DEFAULT_ENV_NAME:
            with self._lock:
                self._slots["venice"]["env_name"] = env_name

    def set_session_key(self, value, base_url=None):
        KeyStore.set_session_key(self, "venice", value, base_url=base_url)

    def set_env_name(self, name, base_url=None):
        KeyStore.set_env_name(self, "venice", name, base_url=base_url)

    def forget(self):
        """Forget keys button: drops the Venice session key and restores the default variable name."""
        KeyStore.forget(self, "venice")

    def get(self, provider=None):
        if provider is None:
            return KeyStore.get(self)
        return KeyStore.get(self, provider)
