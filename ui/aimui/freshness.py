# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Local calibration freshness and unsigned-pack stamps. Clock checks stay on this computer."""
from __future__ import annotations

import json
import os
import re
from datetime import date, datetime, timezone
from pathlib import Path

UNSIGNED_STAMP = "COMMUNITY / UNSIGNED — Not an XLNC credential"
UPGRADE_LINE = "Current signed packs: xlnc.co/aim-deploy · matt@xlnc.co"
AGING_DAYS = 90
STALE_DAYS = 180

_NOW_OVERRIDE = None
_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})")


def set_now_override(value):
    """Test hook. Pass a datetime, date, ISO string, or None to restore the local clock."""
    global _NOW_OVERRIDE
    if value is None:
        _NOW_OVERRIDE = None
        return
    _NOW_OVERRIDE = _coerce_datetime(value)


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
            parsed = parse_calibration_date(value)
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
    env = os.environ.get("AIM_UI_NOW_UTC")
    if isinstance(env, str) and env.strip():
        parsed = _coerce_datetime(env.strip())
        if parsed is not None:
            return parsed
    return datetime.now(timezone.utc)


def parse_calibration_date(value):
    """Return a date or None. Never raises on missing or unparseable input."""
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
    if not text:
        return None
    match = _DATE_RE.match(text)
    if not match:
        return None
    try:
        return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return None


def _read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return None


def _pack_root_and_id(pack_id=None):
    from aim.deploy.pack_select import resolve
    root, resolved = resolve(pack_id)
    return Path(root), resolved


def _pack_dir(root, pack_id):
    shipped = Path(root) / "packs" / pack_id
    if shipped.is_dir():
        return shipped
    nested = Path(root) / pack_id
    if nested.is_dir():
        return nested
    return Path(root)


def _first_date(*values):
    for value in values:
        parsed = parse_calibration_date(value)
        if parsed is not None:
            return parsed
    return None


def _signature_fields(pack_dir):
    doc = _read_json(Path(pack_dir) / "SIGNATURE.json")
    if not isinstance(doc, dict):
        return None, None
    return doc.get("issued_at_utc"), doc


def _trust_for_pack(pack_id):
    try:
        from aim.deploy import local_packs as LP
        listed = LP.list_packs()
        for item in listed.get("packs") or []:
            if item.get("pack_id") == pack_id:
                trust = str(item.get("trust") or "").upper()
                if trust in ("SIGNED", "XLNC_SIGNED"):
                    return "XLNC_SIGNED"
                return "UNSIGNED"
    except Exception:
        pass
    return "UNSIGNED"


def _manifest_for_pack(pack_id):
    try:
        from aim.deploy.live.rating import load_pack_manifest
        _pid, manifest, _index = load_pack_manifest(pack_id)
        return manifest if isinstance(manifest, dict) else {}
    except Exception:
        return {}


def calibration_date_for_pack(pack_id=None):
    try:
        root, resolved = _pack_root_and_id(pack_id)
    except Exception:
        return None, pack_id if isinstance(pack_id, str) else ""
    pack_dir = _pack_dir(root, resolved)
    issued, _sig = _signature_fields(pack_dir)
    manifest = _manifest_for_pack(resolved)
    pack_doc = _read_json(pack_dir / "PACK.json") or {}
    scale_doc = _read_json(pack_dir / "SCALE.json") or {}
    parsed = _first_date(
        issued,
        manifest.get("created") if isinstance(manifest, dict) else None,
        manifest.get("calibration_date") if isinstance(manifest, dict) else None,
        manifest.get("calibrated_on") if isinstance(manifest, dict) else None,
        scale_doc.get("calibration_date") if isinstance(scale_doc, dict) else None,
        pack_doc.get("created") if isinstance(pack_doc, dict) else None,
        pack_doc.get("calibration_date") if isinstance(pack_doc, dict) else None,
    )
    return parsed, resolved


def _age_days(cal_date, today):
    if cal_date is None or today is None:
        return None
    delta = (today - cal_date).days
    return delta if delta >= 0 else 0


def _tier(age):
    if age is None:
        return "unknown"
    if age >= STALE_DAYS:
        return "stale"
    if age >= AGING_DAYS:
        return "aging"
    return "current"


def _notice(tier, cal_date, age):
    if tier == "aging" and cal_date is not None and age is not None:
        return (
            "Calibrated %s (%d days ago). Judge endpoints may have drifted since this calibration."
            % (cal_date.isoformat(), age)
        )
    if tier == "stale" and age is not None:
        return "Calibration is %d days old and likely out of date for release decisions." % age
    return None


def calibration_audit(pack_id=None):
    """Freshness stamp for the active pack. Never blocks a run."""
    try:
        cal_date, resolved = calibration_date_for_pack(pack_id)
    except Exception:
        cal_date, resolved = None, pack_id if isinstance(pack_id, str) else ""
    today = utc_now().date()
    age = _age_days(cal_date, today)
    tier = _tier(age)
    trust = _trust_for_pack(resolved) if resolved else "UNSIGNED"
    unsigned = trust != "XLNC_SIGNED"
    notice = _notice(tier, cal_date, age)
    show_upgrade = unsigned or tier in ("aging", "stale")
    date_text = cal_date.isoformat() if cal_date is not None else None
    display = None
    if date_text is not None and age is not None:
        display = "Calibrated %s (%d days ago)." % (date_text, age)
    elif date_text is not None:
        display = "Calibrated %s." % date_text
    else:
        display = "Calibration date not available."
    return {
        "pack_id": resolved,
        "calibration_date": date_text,
        "age_days": age,
        "freshness_tier": tier,
        "freshness_notice": notice,
        "signature_status": "UNSIGNED" if unsigned else "XLNC_SIGNED",
        "unsigned_stamp": UNSIGNED_STAMP if unsigned else None,
        "upgrade_line": UPGRADE_LINE if show_upgrade else None,
        "display": display,
        "blocks_runs": False,
        "checked_at_utc": utc_now().strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def stamp_lines(audit):
    audit = audit if isinstance(audit, dict) else {}
    lines = []
    if audit.get("unsigned_stamp"):
        lines.append(audit["unsigned_stamp"])
    if audit.get("display"):
        lines.append(audit["display"])
    if audit.get("freshness_notice"):
        lines.append(audit["freshness_notice"])
    if audit.get("upgrade_line"):
        lines.append(audit["upgrade_line"])
    lines.append("Calibration date: %s" % (audit.get("calibration_date") or "not available"))
    lines.append("Calibration age (days): %s" % (
        "not available" if audit.get("age_days") is None else str(audit.get("age_days"))
    ))
    lines.append("Freshness tier: %s" % (audit.get("freshness_tier") or "unknown"))
    lines.append("Signature status: %s" % (audit.get("signature_status") or "UNSIGNED"))
    return lines


def build_exports(report, audit=None):
    audit = audit if isinstance(audit, dict) else (report or {}).get("calibration_audit") or {}
    lines = stamp_lines(audit)
    lines = list(lines) + domain_audit_lines(report or {})
    text = "\n".join(lines)
    markdown = "\n".join("- " + line for line in lines)
    html = "<section class=\"calibration-audit\">" + "".join(
        "<p>%s</p>" % _escape(line) for line in lines
    ) + "</section>"
    payload = dict(report or {})
    payload["calibration_audit"] = audit
    return {
        "json": json.dumps(payload, indent=2, ensure_ascii=False, default=str),
        "html": html,
        "markdown": markdown,
        "text": text,
    }


def domain_audit_lines(report):
    if not isinstance(report, dict) or "domain_active" not in report:
        return []
    lines = []
    for key in ("domain_mode", "domain_detected", "domain_active", "items_active", "items_routed_around"):
        value = report.get(key)
        if key in ("items_active", "items_routed_around"):
            value = json.dumps(value or [], ensure_ascii=False, separators=(",", ":"))
        lines.append("%s: %s" % (key, value))
    return lines


def _escape(text):
    return (str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def attach_audit(report, pack_id=None):
    if not isinstance(report, dict):
        return report
    audit = calibration_audit(pack_id)
    report["calibration_audit"] = audit
    report["exports"] = build_exports(report, audit)
    return report
