# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""One redaction filter for every log line and error text: every secret value is replaced by [redacted]."""

REDACTED = "[redacted]"


def redact(text, secrets):
    out = str(text)
    for s in secrets:
        if s:
            out = out.replace(s, REDACTED)
    return out
