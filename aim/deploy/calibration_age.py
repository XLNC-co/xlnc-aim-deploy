# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Age of a calibration pack from its manifest created date.

The date is the pack MANIFEST.json `created` field, never a signature issued_at.
Re-signing a pack does not make it look fresher. Age is counted in UTC calendar
days. A pack is stale when that age is greater than 100 days. Exactly 100 days is
not stale. A missing or invalid created date is age unknown.

This module reads local files only. It makes no network call.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Optional

THRESHOLD_DAYS = 100
EXIT_STRICT = 6
CLOCK_ENV = "AIM_CALIBRATION_NOW_UTC"
AGE_UNKNOWN = "age unknown"

_NOW_OVERRIDE = None


def set_now_override(value) -> None:
    """Test hook. Pass a datetime, date, ISO string, or None to restore the clock."""
    global _NOW_OVERRIDE
    _NOW_OVERRIDE = None if value is None else _coerce_datetime(value)


def _coerce_datetime(value):
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=timezone.utc)
    if isinstance(value, str) and value.strip():
        text = value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            got = datetime.fromisoformat(text)
        except ValueError:
            parsed = parse_created(value)
            if parsed is None:
                return None
            return datetime(parsed.year, parsed.month, parsed.day, tzinfo=timezone.utc)
        if got.tzinfo is None:
            got = got.replace(tzinfo=timezone.utc)
        return got.astimezone(timezone.utc)
    return None


def utc_now():
    if _NOW_OVERRIDE is not None:
        return _NOW_OVERRIDE
    env = os.environ.get(CLOCK_ENV)
    if isinstance(env, str) and env.strip():
        parsed = _coerce_datetime(env.strip())
        if parsed is not None:
            return parsed
    return datetime.now(timezone.utc)


def parse_created(value) -> Optional[date]:
    """Return a calendar date or None. Never raises."""
    if value is None:
        return None
    if isinstance(value, datetime):
        stamp = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        return stamp.astimezone(timezone.utc).date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str):
        return None
    text = value.strip()
    if len(text) < 10:
        return None
    try:
        return date(int(text[0:4]), int(text[5:7]), int(text[8:10]))
    except ValueError:
        return None


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return None


def _pack_dir(root: Path, pack_id: str) -> Path:
    shipped = Path(root) / "packs" / pack_id
    if shipped.is_dir():
        return shipped
    nested = Path(root) / pack_id
    if nested.is_dir():
        return nested
    if (Path(root) / "MANIFEST.json").is_file():
        return Path(root)
    return shipped


def resolve_pack_dir(pack_id: Optional[str] = None, repo_root: Optional[Path] = None):
    """(pack_id, pack directory) for a shipped or locally installed pack."""
    from aim.deploy.pack_select import resolve
    root, resolved = resolve(pack_id, repo_root=repo_root)
    return resolved, _pack_dir(Path(root), resolved)


def manifest_created(pack_dir: Path):
    """The manifest created value, or None. Signature issued_at is ignored."""
    manifest = _read_json(Path(pack_dir) / "MANIFEST.json")
    if not isinstance(manifest, dict):
        return None
    return manifest.get("created")


def _age_days(created: Optional[date], today: date) -> Optional[int]:
    if created is None:
        return None
    delta = (today - created).days
    return delta if delta >= 0 else 0


def notice_for(pack_id: str, created: Optional[str], age_days: Optional[int], stale: bool) -> Optional[str]:
    if created is None or age_days is None:
        return (
            "Notice: calibration pack %s age unknown. Scores still use this pack; "
            "newer calibration may be available." % pack_id
        )
    if stale:
        return (
            "Notice: calibration pack %s was created %s, %d days ago (older than 100 days). "
            "Scores still use this pack; newer calibration may be available."
            " Open-source AIM Deploy receives a free baseline calibration snapshot once a year (with"
            " an out-of-cycle swap only if a provider shuts down an included judge endpoint). A free"
            " annual snapshot normally shows this notice after 100 days until you switch to the next"
            " annual free snapshot or a newer signed paid update."
            % (pack_id, created, age_days)
        )
    return None


def calibration_age(pack_id: Optional[str] = None, *, now=None, repo_root: Optional[Path] = None,
                    pack_dir: Optional[Path] = None) -> dict:
    """Return the calibration_age object for one pack."""
    resolved = pack_id if isinstance(pack_id, str) and pack_id else ""
    directory = Path(pack_dir) if pack_dir is not None else None
    if directory is None:
        try:
            resolved, directory = resolve_pack_dir(pack_id, repo_root=repo_root)
        except Exception:
            resolved = pack_id if isinstance(pack_id, str) and pack_id else ""
            directory = None
    created_raw = manifest_created(directory) if directory is not None else None
    created_date = parse_created(created_raw)
    clock = _coerce_datetime(now) if now is not None else utc_now()
    today = clock.date() if clock is not None else utc_now().date()
    age = _age_days(created_date, today)
    created_text = created_date.isoformat() if created_date is not None else None
    unknown = created_date is None or age is None
    stale = (not unknown) and age > THRESHOLD_DAYS
    notice = notice_for(resolved or "", created_text, age, stale)
    return {
        "pack_id": resolved,
        "created": created_text,
        "age_days": age,
        "threshold_days": THRESHOLD_DAYS,
        "stale": stale,
        "notice": notice,
    }


def needs_attention(age: Mapping[str, Any]) -> bool:
    if not isinstance(age, Mapping):
        return True
    return bool(age.get("stale")) or age.get("created") is None or age.get("age_days") is None


def emit_notice(age: Optional[Mapping[str, Any]] = None, pack_id: Optional[str] = None, stream=None) -> Optional[str]:
    """Write the plain-English notice to stderr when the pack is stale or age unknown."""
    info = dict(age) if isinstance(age, Mapping) else calibration_age(pack_id)
    line = info.get("notice")
    if not line:
        return None
    out = sys.stderr if stream is None else stream
    out.write(str(line) + "\n")
    return str(line)


def attach(document, pack_id: Optional[str] = None, *, now=None) -> dict:
    """Copy an outer document and add calibration_age. Does not change scoring keys in place."""
    out = dict(document) if isinstance(document, Mapping) else {"result": document}
    out["calibration_age"] = calibration_age(pack_id, now=now)
    return out


def strict_status(current_status: int, age: Optional[Mapping[str, Any]] = None, pack_id: Optional[str] = None) -> int:
    """Keep refusal statuses. After a successful result, --strict exits 6 when stale or unknown."""
    if current_status != 0:
        return current_status
    info = age if isinstance(age, Mapping) else calibration_age(pack_id)
    return EXIT_STRICT if needs_attention(info) else 0
