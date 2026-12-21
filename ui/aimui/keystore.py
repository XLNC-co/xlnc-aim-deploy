# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Key custody. The key comes from an environment variable, or is pasted for this
session. It lives only in memory. There is NO file path for a key.
The browser only ever learns "key present" and where it came from."""
import os
import re
import threading

_ENV_NAME_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,62}KEY$")
DEFAULT_ENV_NAME = "VENICE_API_KEY"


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


class KeyHolder:
    def __init__(self, environ=None, env_name=DEFAULT_ENV_NAME):
        self._environ = os.environ if environ is None else environ
        self._env_name = env_name
        self._session_key = None
        self._lock = threading.Lock()

    def set_session_key(self, value):
        if not looks_like_key(value):
            raise KeyError_("KEY_INVALID")
        with self._lock:
            self._session_key = value

    def set_env_name(self, name):
        if not isinstance(name, str) or not _ENV_NAME_RE.match(name):
            raise KeyError_("ENV_NAME_INVALID")
        if not looks_like_key(self._environ.get(name)):
            raise KeyError_("ENV_NOT_SET")
        with self._lock:
            self._env_name = name

    def forget(self):
        """Forget keys button: drops the session key and goes back to the default variable name."""
        with self._lock:
            self._session_key = None
            self._env_name = DEFAULT_ENV_NAME

    def _env_value(self):
        v = self._environ.get(self._env_name)
        return v if looks_like_key(v) else None

    def get(self):
        """For the provider adapter only. Never put this in a response, a log line or a file."""
        with self._lock:
            if self._session_key is not None:
                return self._session_key
        return self._env_value()

    def secrets(self):
        """Every value the redaction filter must hide."""
        out = []
        with self._lock:
            if self._session_key:
                out.append(self._session_key)
        v = self._environ.get(self._env_name)
        if v:
            out.append(v)
        return out

    def status(self):
        with self._lock:
            has_session = self._session_key is not None
            name = self._env_name
        if has_session:
            return {"key_present": True, "source": "session", "env_name": name}
        if self._env_value() is not None:
            return {"key_present": True, "source": "env", "env_name": name}
        return {"key_present": False, "source": None, "env_name": name}
