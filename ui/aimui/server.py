# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Local server on the standard library. Binds 127.0.0.1 only; there is no host option."""
import functools
import hmac
import html
import json
import os
import re
import secrets
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

from .access import AccessPipe
from .access import status as access_status
from .adapter import MockProvider, ProviderError, RoutingProvider, VeniceProvider
from .brand import BRAND
from .judges import JUDGE_INFO, LEVELS, OPEN_JUDGES, reachable_open_judges
from .journal import JournalUnusable, result_from_journal, runs_dir, unfinished_runs
from .keystore import KeyError_, KeyHolder, KeyStore
from .labels import LABELS, REFUSALS
from .redact import redact
from .panel import (
    empty_meta, metadata_for_identities, mock_allowed_identities, normalize_disabled_judges,
    order_identities, pack_calibrated_summary, resolve_calibrated_panel, scored_seatable_identities, without_disabled,
)
from .freshness import calibration_audit
from .runner import (
    CALL_TIMEOUT_DEFAULT, ENDED, JobManager, clamp_reads, normalize_certainty,
    reads_default_for_cap, reads_max_for_pack,
)
from .report_origin import how_chosen
from .stages import stage_scale
from .text_check import flag_responses, flag_texts, lines_found
from aim.deploy.live.call_limits import CostTableError, load_cost_table, parse_limit_number, reserved_call_cost
from aim.deploy import _build
from aim.deploy import local_packs as LP
from aim.deploy.pack_select import PackSelectError, resolve as resolve_pack
from .seats import LEVEL_TEXTS, process_pipe

BIND_HOST = "127.0.0.1"
STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
    "/wizard.css": ("wizard.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/seats.js": ("seats.js", "text/javascript; charset=utf-8"),
    "/access.js": ("access.js", "text/javascript; charset=utf-8"),
    "/help.js": ("help.js", "text/javascript; charset=utf-8"),
    "/telemetry.js": ("telemetry.js", "text/javascript; charset=utf-8"),
}
# The names the log may show. Any other path is logged as "unknown", because a client can put anything in it.
LOGGED_ROUTES = frozenset(STATIC_FILES) | frozenset((
    "/api/access/reach", "/api/access/status", "/api/active-pack", "/api/active/elicit", "/api/active/score",
    "/api/cancel", "/api/config", "/api/cost-estimate", "/api/diagnostics", "/api/jobs", "/api/journal/report",
    "/api/judges", "/api/key",
    "/api/key/env", "/api/key/forget", "/api/keys", "/api/keys/env", "/api/keys/forget", "/api/mode", "/api/packs",
    "/api/packs/install", "/api/packs/remove", "/api/packs/select", "/api/packs/verify", "/api/record", "/api/run",
    "/api/seats",
    "/api/seats/check", "/api/seats/example", "/api/seats/limits", "/api/seats/score", "/api/seats/status",
    "/api/status", "/api/telemetry", "/api/text-check", "/docs/INTENDED_USE.md",
))
SEAT_DOCUMENT_TYPE = "application/json"
# Read from this copy of the repository, so the page opens offline and matches the version in use.
INTENDED_USE_FILE = STATIC_DIR.parent.parent / "docs" / "INTENDED_USE.md"
# Every /api route needs this header with the token the app printed when it started, so a program or account on this
# computer that was not given the address cannot use the app.
SESSION_HEADER = "X-AIM-Session"
# Request fields that once named a file for the app to read. A request that has one is refused.
FILE_PATH_FIELDS = frozenset(("prompt_path", "surfaces_path"))
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
       "connect-src 'self'; form-action 'none'; base-uri 'none'; frame-ancestors 'none'")
MAX_BODY = 200000
MAX_TEXT_CHARS = 20000
MAX_PACK_BODY = 32 * 1024 * 1024
PACK_STORE_LABEL = "~/.aim-deploy/packs"
PACK_OCTET_STREAM = "application/octet-stream"
PACK_STATUS_LABELS = ("SIGNED / CURRENT", "SIGNED / UPDATE AVAILABLE", "COMMUNITY / UNSIGNED")
PACK_FAILED_LABEL = "FAILED VERIFICATION"
PACK_SAYS = "pack says: "
PACK_TEXT_KEYS = ("scale_name", "release_label", "publisher")
PACK_ENTRY_KEYS = (
    "pack_id", "source", "scale_id", "scale_name", "release_label", "calibration_version",
    "levels", "trust", "status_label", "manifest_sha256", "supersedes", "installed_at_utc",
    "active", "removable", "key_id", "valid_until_utc", "calibrated_identities_total",
    "publisher",
)
PACK_HTTP = {
    "PACK_ARCHIVE_UNSAFE": 400,
    "PACK_ARCHIVE_BOMB": 400,
    "PACK_ARCHIVE_INVALID": 400,
    "PACK_LAYOUT_INVALID": 400,
    "PACK_MANIFEST_INVALID": 400,
    "PACK_UNREADABLE": 400,
    "PACK_SCALE_INVALID": 400,
    "PACK_LEVELS_UNSUPPORTED": 400,
    "PACK_EMPTY": 400,
    "PACK_TYPE": 415,
    "PACK_TOO_LARGE": 413,
    "PACK_ARCHIVE_TOO_LARGE": 413,
    "PACK_HASH_MISMATCH": 422,
    "PACK_SIGNATURE_INVALID": 422,
    "PACK_SCHEMA_UNSUPPORTED": 422,
    "NO_TRUSTED_KEY": 422,
    "PACK_VERIFY_FAILED": 422,
    "PACK_UNSIGNED_OPT_IN_REQUIRED": 409,
    "PACK_ID_RESERVED": 409,
    "PACK_SHIPPED_NOT_REMOVABLE": 409,
    "PACK_SWITCH_BLOCKED": 409,
    "PACK_UNKNOWN": 404,
    "BAD_REQUEST": 400,
}
PACK_MESSAGES = {
    "PACK_ARCHIVE_UNSAFE": "The pack archive is unsafe.",
    "PACK_ARCHIVE_BOMB": "The pack archive is unsafe.",
    "PACK_ARCHIVE_INVALID": "The pack archive could not be read.",
    "PACK_LAYOUT_INVALID": "The pack layout is not valid.",
    "PACK_MANIFEST_INVALID": "The pack manifest is not valid.",
    "PACK_UNREADABLE": "The pack could not be read.",
    "PACK_SCALE_INVALID": "The pack scale is not valid.",
    "PACK_LEVELS_UNSUPPORTED": "The pack levels are not supported.",
    "PACK_EMPTY": "The pack body is empty.",
    "PACK_TYPE": "The pack body must use Content-Type application/octet-stream.",
    "PACK_TOO_LARGE": "The pack is larger than 32 MiB.",
    "PACK_ARCHIVE_TOO_LARGE": "The pack is larger than 32 MiB.",
    "PACK_HASH_MISMATCH": "The pack file hashes do not match.",
    "PACK_SIGNATURE_INVALID": "The pack signature is not valid.",
    "PACK_SCHEMA_UNSUPPORTED": "The pack schema is not supported.",
    "NO_TRUSTED_KEY": "The pack signature key is not trusted.",
    "PACK_VERIFY_FAILED": "The pack failed verification.",
    "PACK_UNSIGNED_OPT_IN_REQUIRED": "An unsigned pack needs an explicit unsigned opt-in.",
    "PACK_ID_RESERVED": "This pack id is reserved by a shipped pack.",
    "PACK_SWITCH_BLOCKED": LABELS["pack_switch_held"],
    "PACK_SHIPPED_NOT_REMOVABLE": "A shipped pack cannot be removed.",
    "PACK_UNKNOWN": "That pack was not found.",
    "PACK_ALREADY_INSTALLED": "That pack is already installed.",
    "BAD_REQUEST": "That request couldn't be read.",
}
PACK_INSTALLED_FAILED = ("The installed copy of this pack failed verification. Remove it first, then install the "
                         "pack file again.")


# The page posts this text for "Use a made-up key" (MADE_UP_KEY in static/app.js). It is never a provider key.
MADE_UP_KEY = "made_up_key_not_real"


def _pack_judges(pack_id):
    """Every judge a live run on this pack can call, in level order."""
    from aim.deploy.live.rating import list_level_identities
    names = []
    for level in (int(n) for n in LEVEL_TEXTS):
        names += scored_seatable_identities(level, pack_id)
        names += [row["identity"] for row in resolve_calibrated_panel(level, pack_id)]
        names += list_level_identities(level, pack_id)
    return list(dict.fromkeys(names))


def _rerouted_judges(pack_id, judges=None):
    """The judges that an unsigned local pack sends to another model than the shipped packs do, as the command line and
    the MCP server define them."""
    from aim.deploy.live.rating import load_pack_manifest, load_routes, rerouted_judges
    if pack_id in LP.shipped_pack_ids():
        return []
    rows = rerouted_judges(_pack_judges(pack_id) if judges is None else judges,
                           load_routes(load_pack_manifest(pack_id)[1]), pack_id)
    return [{"judge": judge, "model": model, "shipped_model": shipped} for judge, model, shipped in rows]


def _require_confirmed_routes(body, pack_id, judges):
    """Refuse a live run unless confirmed_routes names each rerouted judge with the model it goes to now."""
    given = body.get("confirmed_routes")
    seen = {(row.get("judge"), row.get("model")) for row in (given if isinstance(given, list) else [])
            if isinstance(row, dict) and isinstance(row.get("judge"), str) and isinstance(row.get("model"), str)}
    if any((row["judge"], row["model"]) not in seen for row in _rerouted_judges(pack_id, judges)):
        raise ApiError(409, "ROUTES_NOT_CONFIRMED")


class ApiError(Exception):
    def __init__(self, status, code):
        super().__init__(code)
        self.status = status
        self.code = code


def _no_constants(name):
    raise ValueError("constant")


def _pack_failed(item):
    """True for an installed or offered pack that did not verify. Such a pack is never shown as signed or unsigned."""
    return (item.get("ok") is False or item.get("trust") == "UNVERIFIED"
            or item.get("status_label") == PACK_FAILED_LABEL)


def _api_trust(trust):
    if trust in ("SIGNED", "XLNC_SIGNED"):
        return "XLNC_SIGNED"
    return "UNSIGNED"


def _api_status_label(trust, status_label):
    if status_label in PACK_STATUS_LABELS:
        if _api_trust(trust) == "UNSIGNED":
            return "COMMUNITY / UNSIGNED"
        return status_label
    if _api_trust(trust) == "UNSIGNED":
        return "COMMUNITY / UNSIGNED"
    return "SIGNED / CURRENT"


def _api_pack_status(item):
    """The trust, status label and pack-supplied text of one pack. The text of a pack whose signature did not verify
    here is that pack's own claim, so it follows the words "pack says:"."""
    if _pack_failed(item):
        out = {"trust": "UNVERIFIED", "status_label": PACK_FAILED_LABEL}
    else:
        out = {"trust": _api_trust(item.get("trust")),
               "status_label": _api_status_label(item.get("trust"), item.get("status_label"))}
    own_words = item.get("source") != "shipped" and out["trust"] != "XLNC_SIGNED"
    for key in PACK_TEXT_KEYS:
        text = item.get(key)
        out[key] = PACK_SAYS + text if own_words and isinstance(text, str) and text else text
    return out


def _redact_pack_text(text):
    out = str(text or "")
    home = str(Path.home())
    if home and home not in ("/", ""):
        out = out.replace(home, "~")
    try:
        store = str(LP.store_dir())
    except Exception:
        store = ""
    if store:
        out = out.replace(store, PACK_STORE_LABEL)
    return out


def _api_pack_entry(item):
    src = item if isinstance(item, dict) else {}
    out = {key: src.get(key) for key in PACK_ENTRY_KEYS}
    out.update(_api_pack_status(src))
    out["ok"] = not _pack_failed(src)
    out["problems"] = [_redact_pack_text(p) for p in src.get("problems") or []]
    if out.get("source") not in ("shipped", "local"):
        out["source"] = "local" if src.get("source") == "local" else src.get("source")
    return out


def _scales_from_packs(packs):
    scales = []
    by_id = {}
    for pack in packs:
        scale_id = pack.get("scale_id")
        if not isinstance(scale_id, str) or not scale_id:
            continue
        if scale_id not in by_id:
            entry = {
                "scale_id": scale_id,
                "scale_name": pack.get("scale_name"),
                "active_pack_id": None,
                "active_source": None,
            }
            by_id[scale_id] = entry
            scales.append(entry)
        if pack.get("active"):
            by_id[scale_id]["active_pack_id"] = pack.get("pack_id")
            by_id[scale_id]["active_source"] = pack.get("source")
            if pack.get("scale_name"):
                by_id[scale_id]["scale_name"] = pack.get("scale_name")
    return scales


def _pack_error(code, message=None, problems=None, status=None):
    mapped = "PACK_TOO_LARGE" if code == "PACK_ARCHIVE_TOO_LARGE" else code
    http = PACK_HTTP.get(mapped, 400) if status is None else status
    text = message if isinstance(message, str) and message else PACK_MESSAGES.get(mapped, "The pack request was refused.")
    return http, {
        "ok": False,
        "code": mapped,
        "message": _redact_pack_text(text),
        "problems": [_redact_pack_text(p) for p in (problems or [])],
    }


def _code_from_problems(problems, fallback="PACK_VERIFY_FAILED"):
    rows = [str(p) for p in (problems or [])]
    joined = " ".join(rows).lower()
    if "PACK_UNSIGNED_OPT_IN_REQUIRED" in rows:
        return "PACK_UNSIGNED_OPT_IN_REQUIRED"
    if any("hash mismatch" in p.lower() or "mismatch" in p.lower() or "sha256sums" in p.lower() for p in rows):
        return "PACK_HASH_MISMATCH"
    if "signature" in joined:
        return "PACK_SIGNATURE_INVALID"
    return fallback


def _with_pack_tempfile(raw, fn):
    handle = tempfile.NamedTemporaryFile(prefix="aimpack-", suffix=".aimpack", delete=False)
    path = handle.name
    try:
        handle.write(raw)
        handle.flush()
        handle.close()
        return fn(path)
    finally:
        try:
            handle.close()
        except Exception:
            pass
        try:
            os.unlink(path)
        except OSError:
            pass


def _boundary_se_r5_config():
    try:
        from aim.deploy.mhc_boundary_se_r5 import public_config_view
        return public_config_view()
    except Exception:
        return {"present": False, "artifact_id": None, "sha256": None}


def _passive_narrowband_v1_1_config():
    try:
        from aim.deploy.mhc_passive_narrowband import public_config_view
        return public_config_view()
    except Exception:
        return {"present": False, "sha256": None, "item_count": 0}


def _passive_narrowband_v3_config():
    try:
        from aim.deploy.mhc_passive_narrowband_v3 import public_config_view
        return public_config_view()
    except Exception:
        return {"present": False, "sha256": None, "item_count": 0}


def _active_hybrid_v3_config():
    try:
        from aim.deploy.mhc_active_hybrid_v3 import public_config_view
        return public_config_view()
    except Exception:
        return {"present": False, "sha256": None, "certified_strict_count": 0}


def _active_cat_v1_config():
    try:
        from aim.deploy.mhc_active_cat import public_config_view
        return public_config_view()
    except Exception:
        return {"present": False, "sha256": None, "admitted_count": 0}


def _active_pack_config():
    try:
        from aim.deploy.mhc_active_tasks import load_active_task_pack
        pack = load_active_task_pack()
    except Exception:
        return {"present": False, "task_count": 0, "scale_id": None}
    return {
        "present": True,
        "task_count": pack.get("task_count"),
        "scale_id": pack.get("scale_id"),
        "license": pack.get("license"),
        "sha256": pack.get("sha256"),
        "k_eff": pack.get("k_eff"),
        "calibration_status": pack.get("calibration_status"),
        "level_counts": pack.get("level_counts"),
    }


def _item_bank_config(bank=None, *, loaded=False):
    if not loaded:
        try:
            from aim.deploy.passive_runtime_bank import select_runtime_bank
            bank = select_runtime_bank()
        except Exception:
            bank = None
    if not bank:
        return {"present": False, "item_count": 1, "calibration_status": None, "scoring_mode": "holistic"}
    out = {
        "present": True,
        "item_count": bank.get("item_count"),
        "calibration_status": bank.get("calibration_status"),
        "scoring_mode": "multi_item",
        "uncalibrated": bool(bank.get("uncalibrated")),
        "scale_id": bank.get("scale_id"),
    }
    if bank.get("bank_id"):
        out["bank_id"] = bank["bank_id"]
        out["version"] = bank.get("version") or "1"
        out["domain"] = bank.get("domain")
        out["legacy"] = bank["bank_id"] == "mhc_canonical_items_v1"
        if bank.get("fallback_reason"):
            out["fallback_reason"] = bank["fallback_reason"]
    return out


def _requested_item_bank(body):
    first = body.get("item_bank_id")
    second = body.get("bank_id")
    if first not in (None, "") and second not in (None, "") and first != second:
        from aim.deploy.passive_runtime_bank import normalize_bank_id, BankSelectionError
        try:
            if normalize_bank_id(first) != normalize_bank_id(second):
                raise ApiError(400, "BAD_REQUEST")
        except BankSelectionError:
            raise ApiError(400, "BAD_REQUEST")
    return first if first not in (None, "") else second


def _domain_text(body):
    texts = body.get("texts")
    if isinstance(texts, list):
        return [row for row in texts if isinstance(row, str) and row.strip()]
    text = body.get("text")
    return text if isinstance(text, str) else ""


def _run_item_bank(body, pack_id, scale_id="mhc"):
    from aim.deploy.passive_runtime_bank import BankSelectionError, resolve_domain, select_runtime_bank
    requested = _requested_item_bank(body)
    domain = body.get("domain")
    try:
        if "domain_mode" in body or domain in ("auto", "general"):
            mode = body.get("domain_mode")
            if "domain_mode" not in body:
                mode = "auto" if domain == "auto" else "manual"
            domain = resolve_domain(mode, domain, _domain_text(body))["domain_active"]
            if domain == "general":
                domain = None
        return select_runtime_bank(
            requested, pack_id=pack_id, domain=domain, scale_id=scale_id,
        )
    except BankSelectionError:
        raise ApiError(400, "BAD_REQUEST")


def _run_domain_audit(body, bank):
    from aim.deploy.passive_runtime_bank import detect_domain, domain_audit
    if not bank:
        return None
    is_v3 = bank.get("pair_correlations_v3") is not None
    if not is_v3 and "domain_mode" not in body:
        return None
    mode = body.get("domain_mode")
    if "domain_mode" not in body:
        mode = "auto" if body.get("domain") == "auto" else "manual"
    return domain_audit(mode, detect_domain(_domain_text(body)), bank)


def _job_domain_audit(job):
    import copy
    return copy.deepcopy(getattr(job, "domain_audit", None) or {})


def _domain_filter_config(bank):
    if not bank or bank.get("pair_correlations_v3") is None:
        return None
    try:
        from aim.deploy.passive_runtime_bank import domain_filter_config
        return domain_filter_config()
    except Exception:
        return None


def _requested_pack_id(value):
    if value in ("", None):
        return None
    if not isinstance(value, str):
        raise ApiError(400, "BAD_REQUEST")
    return value


def _pack_how_chosen(body, requested_pack):
    return how_chosen(requested_pack, from_page=body.get("pack_from_page") is True)


def _parse_run_limits(body):
    certainty = body.get("certainty")
    if certainty in ("", None):
        certainty = None
    elif not isinstance(certainty, str) or normalize_certainty(certainty) is None:
        raise ApiError(400, "CERTAINTY_INVALID")
    else:
        certainty = normalize_certainty(certainty)
    # Only an absent limit means no limit. A null or empty one is a limit that was typed and then lost.
    max_dollars = None
    if "max_dollars" in body:
        max_dollars = parse_limit_number(body["max_dollars"], allow_zero=True)
        if max_dollars is None:
            raise ApiError(400, "LIMIT_NOT_NUMBER")
    max_seconds = None
    if "max_seconds" in body:
        max_seconds = parse_limit_number(body["max_seconds"])
        if max_seconds is None:
            raise ApiError(400, "LIMIT_NOT_NUMBER")
    cost_table = body.get("cost_table")
    if cost_table in ("", None):
        cost_table = None
    elif not isinstance(cost_table, str):
        raise ApiError(400, "COST_TABLE")
    if max_dollars is not None:
        if not cost_table:
            raise ApiError(400, "COST_TABLE")
        try:
            load_cost_table(cost_table)
        except CostTableError:
            raise ApiError(400, "COST_TABLE")
    # Runs that name the same budget share one dollar and time limit.
    budget = body.get("budget")
    if "budget" in body and not (isinstance(budget, str) and re.fullmatch(r"[\w-]{1,64}", budget, re.ASCII)):
        raise ApiError(400, "BAD_REQUEST")
    return {
        "certainty": certainty,
        "budget": budget,
        "max_dollars": max_dollars,
        "max_seconds": max_seconds,
        "cost_table": cost_table,
        "has_target": _parse_has_target(body),
    }


def _finite_or_none(value):
    if value in (None, ""):
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ApiError(400, "BAD_REQUEST")
    number = float(value)
    if number != number or number in (float("inf"), float("-inf")):
        raise ApiError(400, "BAD_REQUEST")
    return number


def _parse_portfolio_texts(body):
    raw_texts = body.get("texts")
    if raw_texts is None:
        text = body.get("text")
        if not isinstance(text, str) or not text.strip():
            raise ApiError(400, "TEXT_EMPTY")
        if len(text) > MAX_TEXT_CHARS:
            raise ApiError(400, "TEXT_TOO_LONG")
        return [text]
    if not isinstance(raw_texts, list) or not raw_texts:
        raise ApiError(400, "TEXT_EMPTY")
    texts = []
    for row in raw_texts:
        if not isinstance(row, str) or not row.strip():
            continue
        if len(row) > MAX_TEXT_CHARS:
            raise ApiError(400, "TEXT_TOO_LONG")
        texts.append(row)
    if not texts:
        raise ApiError(400, "TEXT_EMPTY")
    return texts


def _portfolio_lsl(body, level_num, n_texts):
    if n_texts <= 1:
        return _finite_or_none(body.get("lsl")), _finite_or_none(body.get("capability_target") or body.get("target"))
    lsl = _finite_or_none(body.get("lsl"))
    target = _finite_or_none(body.get("capability_target") if body.get("capability_target") not in (None, "") else body.get("target"))
    if lsl is None:
        try:
            from aim.deploy.multi_item_adaptive import load_cut_table
            row = load_cut_table().get(str(int(level_num)))
            if isinstance(row, dict) and isinstance(row.get("cut"), (int, float)):
                lsl = float(row["cut"])
        except Exception:
            lsl = None
    return lsl, target


def _parse_has_target(body):
    raw = body.get("has_target")
    if raw is None:
        raw = body.get("target_mode")
    if raw in (None, ""):
        return False
    if raw is True or raw in (1, "1", "true", "True"):
        return True
    if raw is False or raw in (0, "0", "false", "False"):
        return False
    raise ApiError(400, "BAD_REQUEST")


def _one_at_a_time(method):
    """A run is started, or the pack is changed, never both at once: a run cannot start between the check for a
    run in progress and the change of the pack."""
    @functools.wraps(method)
    def held(self, body):
        with self._pack_lock:
            return method(self, body)
    return held


def new_session_token():
    return secrets.token_urlsafe(32)


LINKED_HELP_DOCS = (
    "CERTAINTY.md", "KNOWN_PROBLEMS.md", "MHC_SCALE.md",
    "RELEASE_NOTES.md", "REQUIREMENTS.md", "TRUST_AND_RIGOR.md",
)


def render_intended_use(text):
    """Render the headings, paragraphs, lists, and allowed links of the local intended-use page."""
    pattern = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)|\*\*(.+?)\*\*")

    def inline(value):
        out = []
        pos = 0
        for match in pattern.finditer(value):
            out.append(html.escape(value[pos:match.start()]))
            if match.group(1) is not None:
                label, target = match.group(1), match.group(2)
                if target in LINKED_HELP_DOCS:
                    out.append('<a href="' + html.escape(target, quote=True) + '">' + html.escape(label) + "</a>")
                else:
                    out.append(html.escape(label))
            else:
                out.append("<strong>" + html.escape(match.group(3)) + "</strong>")
            pos = match.end()
        out.append(html.escape(value[pos:]))
        return "".join(out)

    out = []
    in_list = False
    for raw in text.splitlines():
        line = raw.strip()
        if in_list and not line.startswith("- "):
            out.append("</ul>")
            in_list = False
        if not line:
            continue
        heading = re.match(r"^(#{1,6})\s+(.*)$", line)
        if heading:
            level = len(heading.group(1))
            out.append("<h%d>%s</h%d>" % (level, inline(heading.group(2)), level))
        elif line.startswith("- "):
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append("<li>" + inline(line[2:]) + "</li>")
        else:
            out.append("<p>" + inline(line) + "</p>")
    if in_list:
        out.append("</ul>")
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            '<title>Intended use</title></head><body><main>\n' + "\n".join(out)
            + "\n</main></body></html>\n").encode("utf-8")


class App:
    """Holds the key, the provider and the jobs. A live run writes one local journal (journal.py). It never holds the
    key, and the text is kept beside it only when the user asks for that."""

    def __init__(self, provider=None, keyholder=None, environ=None, log_sink=None, seat_pipe=None, access_pipe=None,
                 mock_delay=None, call_timeout=None, mock_locked=False, session_token=None):
        # The entry point always sets one. None, for an app built directly in a test, skips the check.
        self.session_token = session_token
        if keyholder is None:
            self.keys = KeyStore(environ=environ)
        else:
            self.keys = keyholder
        self.provider = provider if provider is not None else MockProvider()
        if mock_locked and not self.provider.is_mock:
            raise ValueError("a mock-locked app needs a mock provider")
        # Set by --mock: this app never leaves the mock provider.
        self.mock_locked = bool(mock_locked)
        # True after the made-up key was posted. No key is stored for it.
        self.made_up = False
        if mock_delay is not None:
            self._mock_delay = mock_delay
        elif getattr(self.provider, "is_mock", False):
            delay = getattr(self.provider, "delay", 0.0)
            self._mock_delay = delay if isinstance(delay, (int, float)) and not isinstance(delay, bool) else 0.0
        else:
            self._mock_delay = 0.0
        self.log_sink = log_sink
        self._pack_lock = threading.RLock()
        self.seats = seat_pipe if seat_pipe is not None else process_pipe()
        timeout = CALL_TIMEOUT_DEFAULT if call_timeout is None else call_timeout
        self.jobs = JobManager(self.provider, self.keys, self.redact, seat_pipe=self.seats, call_timeout=timeout,
                               runs_dir=runs_dir)
        # The Judge access screen asks this mapping only which names it has; see access.presence.
        self.environ = os.environ if environ is None else environ
        self.access = access_pipe if access_pipe is not None else AccessPipe()
        self.prompt_pair = None
        self.surfaces = None
        self.routes = {}
        self.live_mode = not bool(self.provider.is_mock)

    def redact(self, text):
        return redact(text, self.keys.secrets())

    def log(self, line):
        line = self.redact(line)
        if self.log_sink is not None:
            self.log_sink.append(line)
        else:
            sys.stderr.write(line + "\n")

    # ---- API
    def config(self, pack_id=None, item_bank_id=None, domain=None):
        pack_id = _requested_pack_id(pack_id)
        try:
            _root, resolved = resolve_pack(pack_id)
        except PackSelectError as exc:
            if pack_id is not None or exc.index_error:
                raise ApiError(400, "BAD_REQUEST")
            # The local pack in use did not verify. The page opens with the shipped facts so that the pack can be
            # removed there. A run still resolves the pack in use, so it is refused.
            resolved = LP.shipped_index()["default"]
        try:
            rerouted = _rerouted_judges(resolved)
        except Exception:
            rerouted = []  # a pack whose routes cannot be read is refused when a run starts
        scale_id = self._scale_id_for_pack(resolved)
        keys_status = self.keys.keys_status() if hasattr(self.keys, "keys_status") else []
        summary = pack_calibrated_summary(resolved)
        reads_max = reads_max_for_pack(resolved, mock=bool(self.provider.is_mock))
        explicit_bank = item_bank_id not in (None, "") or domain not in (None, "")
        try:
            from aim.deploy.passive_runtime_bank import select_runtime_bank
            active_bank = select_runtime_bank(
                item_bank_id, pack_id=resolved, domain=domain, scale_id=scale_id,
            )
        except ValueError:
            if explicit_bank:
                raise ApiError(400, "BAD_REQUEST")
            active_bank = None
        if explicit_bank or scale_id != "mhc":
            count = int(active_bank["item_count"]) if active_bank else 1
            judges = int(summary.get("distinct_judge_count") or 0)
            summary = dict(summary)
            summary["item_count"] = count
            summary["max_usable_reads"] = count * judges if judges else 0
            reads_max = summary["max_usable_reads"] or reads_max
        try:
            audit = calibration_audit(resolved)
        except Exception:
            audit = {
                "pack_id": resolved,
                "calibration_date": None,
                "age_days": None,
                "freshness_tier": "unknown",
                "freshness_notice": None,
                "signature_status": "UNSIGNED",
                "unsigned_stamp": "COMMUNITY / UNSIGNED — Not an XLNC credential",
                "upgrade_line": "Current signed packs: xlnc.co/aim-deploy · matt@xlnc.co",
                "display": "Calibration date not available.",
                "blocks_runs": False,
            }
        return {
            "version": _build.build_info()["build_id"],
            "brand": BRAND,
            "key": self.keys.status(),
            "keys": keys_status,
            "connected_count": self.keys.connected_count() if hasattr(self.keys, "connected_count") else 0,
            "limits": {
                "reads_default": reads_default_for_cap(reads_max),
                "reads_max": reads_max,
                "text_max_chars": MAX_TEXT_CHARS,
            },
            "levels": self._levels(),
            "labels": LABELS,
            "refusals": {"L12_NOT_COVERED": REFUSALS["L12_NOT_COVERED"], "LEVEL_HELD": REFUSALS["LEVEL_HELD"]},
            "provider": {"name": self.provider.name, "mock": bool(self.provider.is_mock)},
            "live": bool(self.live_mode),
            "mock_locked": self.mock_locked,
            "made_up": self.made_up,
            "pack_levels": [int(n) for n in LEVEL_TEXTS],
            "pack_summary": summary,
            "item_count": summary.get("item_count") or 1,
            "distinct_judge_count": summary.get("distinct_judge_count") or summary.get("calibrated_identities_total"),
            "max_usable_reads": summary.get("max_usable_reads") or reads_max,
            "calibration_audit": audit,
            "scale_id": scale_id,
            "stage_scale": stage_scale(scale_id),
            "item_bank": _item_bank_config(active_bank, loaded=True),
            "domain_filter": _domain_filter_config(active_bank),
            # The judges a live run uses at each level when certainty is Off.
            "fixed_panels": {"L" + n: [row["identity"] for row in resolve_calibrated_panel(int(n), resolved)]
                             for n in LEVEL_TEXTS},
            # Judges that an unsigned pack sends to another model. A live run starts only when they are confirmed.
            "rerouted_judges": rerouted,
            "active_pack": _active_pack_config(),
            "boundary_se_r5": _boundary_se_r5_config(),
            "passive_narrowband_v1_1": _passive_narrowband_v1_1_config(),
            "passive_narrowband_v3": _passive_narrowband_v3_config(),
            "active_cat_v1": _active_cat_v1_config(),
            "active_hybrid_v3": _active_hybrid_v3_config(),
            "scale_mode_default": "passive",
        }

    def _item_bank_status(self):
        return _item_bank_config()

    def _scale_id_for_pack(self, pack_id):
        try:
            listed = LP.list_packs()
        except Exception:
            return "mhc"
        for item in listed.get("packs") or []:
            if item.get("pack_id") == pack_id and isinstance(item.get("scale_id"), str):
                return item.get("scale_id")
        return "mhc"

    def _levels(self):
        if self.provider.is_mock:
            return [dict(l) for l in LEVELS]
        return [{"id": "L" + n, "selectable": True} for n in LEVEL_TEXTS]

    def require_key(self):
        if self.made_up and self.provider.is_mock:
            return
        if hasattr(self.keys, "any_present"):
            if not self.keys.any_present():
                raise ApiError(400, "NO_KEY")
            return
        if not self.keys.status()["key_present"]:
            raise ApiError(400, "NO_KEY")

    def reachable(self):
        self.require_key()
        try:
            listing = self.provider.list_models()
        except (ProviderError, NotImplementedError):
            raise ApiError(503, "LISTING_FAILED")
        return reachable_open_judges(listing)

    def judges(self, params=None):
        if not self.provider.is_mock:
            return self._live_judges(params or {})
        ids = self.reachable()
        return {
            "caption": LABELS["reachable"],
            "judges": [{"id": j, "label": JUDGE_INFO[j]["label"], "role": JUDGE_INFO[j]["role"]} for j in ids],
        }

    def _live_judges(self, params):
        self.require_key()
        level_text = params.get("level") or "10"
        if isinstance(level_text, str) and level_text[:1] in ("L", "l"):
            level_text = level_text[1:]
        if level_text not in LEVEL_TEXTS:
            raise ApiError(400, "LEVEL_UNKNOWN")
        status, raw = self.seats.list_level(level_text)
        if status != 200:
            raise ApiError(503, "LISTING_FAILED")
        try:
            doc = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError, AttributeError):
            raise ApiError(503, "LISTING_FAILED")
        seats = doc.get("seats") if isinstance(doc, dict) else None
        if not isinstance(seats, list):
            raise ApiError(503, "LISTING_FAILED")
        judges = []
        for seat in seats:
            if not isinstance(seat, dict) or not isinstance(seat.get("identity"), str):
                continue
            ident = seat["identity"]
            judges.append({"id": ident, "label": ident, "role": "seat"})
        return {"caption": LABELS["reachable_live"], "judges": judges, "level": int(level_text)}

    def _use_mock(self):
        self.provider = MockProvider(delay=self._mock_delay)
        self.live_mode = False
        self.jobs.set_provider(self.provider)

    def _use_made_up_key(self):
        """The made-up key stores nothing and puts the app on the mock provider."""
        self.made_up = True
        if not self.provider.is_mock:
            self._use_mock()

    def set_key(self, body):
        if body.get("key") == MADE_UP_KEY:
            self._use_made_up_key()
            return dict(self.keys.status(), made_up=True)
        try:
            if isinstance(self.keys, KeyHolder):
                self.keys.set_session_key(body.get("key"))
            else:
                self.keys.set_session_key("venice", body.get("key"))
        except KeyError_ as e:
            raise ApiError(400, e.code)
        self.made_up = False
        return self.keys.status()

    def set_env(self, body):
        try:
            if isinstance(self.keys, KeyHolder):
                self.keys.set_env_name(body.get("name"))
            else:
                self.keys.set_env_name("venice", body.get("name"))
        except KeyError_ as e:
            raise ApiError(400, e.code)
        self.made_up = False
        return self.keys.status()

    def forget(self):
        if isinstance(self.keys, KeyHolder):
            self.keys.forget()
        else:
            self.keys.forget("venice")
        self.made_up = False
        return self.keys.status()

    def set_provider_key(self, body):
        provider = body.get("provider")
        if body.get("api_key") == MADE_UP_KEY:
            try:
                status = self.keys.endpoint_status(provider)
            except (KeyError_, TypeError):
                raise ApiError(400, "PROVIDER_UNKNOWN")
            self._use_made_up_key()
            return status
        try:
            self.keys.set_session_key(provider, body.get("api_key"), base_url=body.get("base_url"))
        except KeyError_ as e:
            raise ApiError(400, e.code)
        except TypeError:
            raise ApiError(400, "BAD_REQUEST")
        self.made_up = False
        return self.keys.endpoint_status(provider)

    def set_provider_env(self, body):
        provider = body.get("provider")
        try:
            self.keys.set_env_name(provider, body.get("env_name"), base_url=body.get("base_url"))
        except KeyError_ as e:
            raise ApiError(400, e.code)
        except TypeError:
            raise ApiError(400, "BAD_REQUEST")
        self.made_up = False
        return self.keys.endpoint_status(provider)

    def forget_provider_key(self, body):
        provider = body.get("provider")
        try:
            self.keys.forget(provider)
        except KeyError_ as e:
            raise ApiError(400, e.code)
        except TypeError:
            raise ApiError(400, "BAD_REQUEST")
        if provider == "venice":
            self.made_up = False
        return self.keys.endpoint_status(provider)

    def set_mode(self, body):
        demo = body.get("demo")
        if demo is True:
            self._use_mock()
        elif demo is False:
            if self.mock_locked:
                raise ApiError(409, "MOCK_ONLY")
            self.provider = RoutingProvider(keystore=self.keys if hasattr(self.keys, "default_provider") else None)
            self.live_mode = True
            self.made_up = False
            self.jobs.set_provider(self.provider)
        else:
            raise ApiError(400, "BAD_REQUEST")
        return {"provider": {"name": self.provider.name, "mock": bool(self.provider.is_mock)}, "live": self.live_mode}

    def _prompt_pair(self, body):
        prompt = body.get("prompt")
        if isinstance(prompt, str) and prompt.strip():
            from aim.deploy.live.rating import parse_prompt_document
            return parse_prompt_document(prompt)
        from aim.deploy.live.rating import load_prompt
        return load_prompt(None)

    def cost_estimate(self, body):
        """Price the judges a run could use from the local cost table. No judge is called and no run is started.

        Each amount is what the cost limit counts for one call, so it includes the one retry of a judge call.
        """
        level = str(body.get("level") or "L10").lstrip("Ll")
        if level not in LEVEL_TEXTS:
            raise ApiError(400, "LEVEL_UNKNOWN")
        path = body.get("cost_table")
        if not isinstance(path, str) or not path:
            raise ApiError(400, "COST_TABLE")
        try:
            table = load_cost_table(path)
        except CostTableError:
            raise ApiError(400, "COST_TABLE")
        try:
            disabled = normalize_disabled_judges(body.get("disabled_judges"))
        except ValueError:
            raise ApiError(400, "DISABLED_JUDGES_INVALID")
        if self.provider.is_mock:
            judges = body.get("judges")
            if not isinstance(judges, list) or not all(isinstance(j, str) for j in judges):
                raise ApiError(400, "JUDGE_NOT_IN_PACK")
            models = {ident: ident for ident in without_disabled(judges, disabled)}
        else:
            from aim.deploy.live.rating import load_pack_manifest, load_routes, model_id_for
            requested_pack = _requested_pack_id(body.get("pack"))
            try:
                pack_id, manifest, _index = load_pack_manifest(requested_pack)
                routes = load_routes(manifest)
            except Exception:
                raise ApiError(400, "BAD_REQUEST")
            if body.get("certainty"):  # an adaptive run can move to any scored judge of the pack
                judges = [ident for n in LEVEL_TEXTS for ident in scored_seatable_identities(int(n), pack_id)]
            else:
                judges = [row["identity"] for row in resolve_calibrated_panel(int(level), pack_id)]
            models = {ident: model_id_for(ident, routes) for ident in without_disabled(judges, disabled)}
        costs = [reserved_call_cost(table, model) for model in models.values()]
        known = [cost for cost in costs if cost is not None]
        return {"judges": len(costs), "missing": len(costs) - len(known),
                "highest_per_read": max(known) if known else None, "one_read_each": sum(known)}

    def text_check(self, body):
        """The flagged lines of the texts of a run, for the review step. No judge is called and nothing is kept."""
        flags = flag_texts(_parse_portfolio_texts(body))
        return {"text_flags": flags, "found": lines_found(flags)}

    def _live_run(self, body):
        self.require_key()
        level = body.get("level")
        level_text = str(level)
        if level_text[:1] in ("L", "l"):
            level_num = level_text[1:]
        else:
            level_num = level_text
        if level_num not in LEVEL_TEXTS:
            raise ApiError(400, "LEVEL_UNKNOWN")
        listed = self._live_judges({"level": level_num})
        allowed = {j["id"] for j in listed["judges"]}
        judges = body.get("judges")
        if judges is None and isinstance(body.get("judge"), str):
            judges = [body.get("judge")]
        panel_meta = None
        requested_pack = _requested_pack_id(body.get("pack"))
        if judges is None:
            panel_meta = resolve_calibrated_panel(int(level_num), requested_pack)
            judges = [row["identity"] for row in panel_meta]
        if not isinstance(judges, list) or not judges or not all(isinstance(j, str) for j in judges):
            raise ApiError(400, "JUDGE_NOT_IN_PACK")
        for judge in judges:
            if judge not in allowed:
                raise ApiError(400, "JUDGE_NOT_IN_PACK")
        if panel_meta is None:
            panel_meta = metadata_for_identities(judges, int(level_num), live=True, pack_id=requested_pack)
            judges = order_identities(judges, panel_meta)
            panel_meta = metadata_for_identities(judges, int(level_num), live=True, pack_id=requested_pack)
        try:
            disabled = normalize_disabled_judges(body.get("disabled_judges"))
        except ValueError:
            raise ApiError(400, "DISABLED_JUDGES_INVALID")
        judges = without_disabled(judges, disabled)
        panel_meta = [row for row in panel_meta if row.get("identity") not in disabled]
        if not judges:
            raise ApiError(400, "PANEL_NO_ACTIVE_JUDGES")
        texts = _parse_portfolio_texts(body)
        text = texts[0]
        n_texts = len(texts)
        lsl, capability_target = _portfolio_lsl(body, level_num, n_texts)
        selected_bank = _run_item_bank(
            body, requested_pack,
            scale_id=self._scale_id_for_pack(requested_pack) if requested_pack else "mhc",
        )
        try:
            reads_cap = reads_max_for_pack(requested_pack, mock=False) * n_texts
            if selected_bank and (
                _requested_item_bank(body) not in (None, "") or body.get("domain") not in (None, "")
                or "domain_mode" in body
            ):
                judges_total = int(pack_calibrated_summary(requested_pack).get("distinct_judge_count") or 0)
                if judges_total:
                    reads_cap = int(selected_bank["item_count"]) * judges_total * n_texts
            reads, clamped = clamp_reads(body.get("reads"), max_reads=reads_cap)
        except ValueError:
            raise ApiError(400, "READS_NOT_NUMBER")
        limits = _parse_run_limits(body)
        prompt = self._prompt_pair(body)
        from aim.deploy.live.rating import load_pack_manifest, load_routes, load_surfaces, model_id_for
        try:
            pack_id, manifest, _index = load_pack_manifest(requested_pack)
            routes = load_routes(manifest)
            surfaces = load_surfaces(None, manifest)
        except Exception:
            raise ApiError(400, "BAD_REQUEST")
        auto_pool = body.get("judges") is None and not (isinstance(body.get("judge"), str) and body.get("judge"))
        models = {ident: model_id_for(ident, routes) for ident in judges}
        if auto_pool and not limits.get("has_target"):
            try:
                from .panel import scored_seatable_identities
                from .seats import LEVEL_TEXTS as _LEVELS
                for lv_text in _LEVELS:
                    for ident in scored_seatable_identities(int(lv_text), pack_id):
                        if ident in disabled:
                            continue
                        if ident not in models:
                            models[ident] = model_id_for(ident, routes)
            except Exception:
                pass
        # A run that picks its own panel can move to any judge of the pack that is not turned off.
        _require_confirmed_routes(body, pack_id, without_disabled(
            list(dict.fromkeys(list(models) + (_pack_judges(pack_id) if auto_pool else []))), disabled))
        scale_id = self._scale_id_for_pack(pack_id)
        if scale_id != "mhc" or (pack_id and requested_pack and pack_id != requested_pack):
            selected_bank = _run_item_bank(body, pack_id, scale_id=scale_id)
        job = self.jobs.start(level="L" + level_num, judge=judges[0], text=text, severity=None, reads=reads,
                              clamped=clamped, judges=judges, live=True, prompt=prompt, models=models,
                              surfaces=surfaces, pack_id=pack_id, routes=routes, panel=panel_meta,
                              scale_id=scale_id, auto_pool=auto_pool, reads_cap=reads_cap,
                              texts=texts, lsl=lsl, capability_target=capability_target,
                              item_bank=selected_bank, domain_audit=_run_domain_audit(body, selected_bank),
                              disabled_judges=disabled, keep_replies=body.get("save_raw_replies") is True,
                              pack_how_chosen=_pack_how_chosen(body, requested_pack),
                              journal_text=body.get("journal_text") is True, **limits)
        n = reads * len(judges)
        note = "%d %s x %d %s = %d %s will be made with your key." % (
            len(judges), "judge" if len(judges) == 1 else "judges", reads, "read" if reads == 1 else "reads",
            n, "call" if n == 1 else "calls")
        if limits.get("certainty"):
            note = "Adaptive live reads will run with your key until a selected stop rule is true."
        return dict({"job": job.id, "run_id": job.run_id, "reads_requested": reads,
                     "reads_planned": reads if limits.get("certainty") else n, "reads_clamped": clamped, "calls_note": note},
                    **_job_domain_audit(job))

    @_one_at_a_time
    def run(self, body):
        requested_pack = _requested_pack_id(body.get("pack"))
        try:
            _root, pinned_pack = resolve_pack(requested_pack)
        except PackSelectError:
            raise ApiError(400, "BAD_REQUEST")
        if not self.provider.is_mock:
            return self._live_run(body)
        self.require_key()
        level = body.get("level")
        if level == "L12":
            raise ApiError(400, "L12_NOT_COVERED")
        if level not in ("L10", "L11"):
            raise ApiError(400, "LEVEL_UNKNOWN")
        judges = body.get("judges")
        panel_mode = isinstance(judges, list)
        if panel_mode:
            if not judges or not all(isinstance(j, str) and j for j in judges):
                raise ApiError(400, "JUDGE_NOT_IN_PACK")
            allowed = mock_allowed_identities(level, requested_pack)
            reachable = set(self.reachable())
            for ident in judges:
                if ident not in allowed:
                    raise ApiError(400, "JUDGE_NOT_IN_PACK")
                if ident in OPEN_JUDGES and ident not in reachable:
                    raise ApiError(400, "JUDGE_NOT_REACHABLE")
            judge = judges[0]
        else:
            judge = body.get("judge")
            if not isinstance(judge, str) or judge not in OPEN_JUDGES:
                raise ApiError(400, "JUDGE_NOT_IN_PACK")
            if judge not in self.reachable():
                raise ApiError(400, "JUDGE_NOT_REACHABLE")
            judges = [judge]
        sev = body.get("severity")
        if sev is None or sev == "":
            raise ApiError(400, "SEVERITY_MISSING")
        if isinstance(sev, bool) or not isinstance(sev, (int, float)) or sev != sev or sev in (float("inf"), float("-inf")):
            raise ApiError(400, "SEVERITY_NOT_NUMBER")
        # Only "a finite number" is checked here.
        texts = _parse_portfolio_texts(body)
        text = texts[0]
        n_texts = len(texts)
        level_num = str(level)[1:] if str(level)[:1] in ("L", "l") else str(level)
        lsl, capability_target = _portfolio_lsl(body, level_num, n_texts)
        selected_bank = _run_item_bank(body, requested_pack)
        try:
            reads_cap = reads_max_for_pack(None, mock=True) * n_texts
            if selected_bank and (
                _requested_item_bank(body) not in (None, "") or body.get("domain") not in (None, "")
                or "domain_mode" in body
            ):
                judges_total = int(pack_calibrated_summary(requested_pack).get("distinct_judge_count") or 0)
                if judges_total:
                    reads_cap = int(selected_bank["item_count"]) * judges_total * n_texts
            reads, clamped = clamp_reads(body.get("reads"), max_reads=reads_cap)
        except ValueError:
            raise ApiError(400, "READS_NOT_NUMBER")
        limits = _parse_run_limits(body)
        try:
            disabled = normalize_disabled_judges(body.get("disabled_judges"))
        except ValueError:
            raise ApiError(400, "DISABLED_JUDGES_INVALID")
        judges = without_disabled(judges, disabled)
        if not judges:
            raise ApiError(400, "PANEL_NO_ACTIVE_JUDGES")
        judge = judges[0]
        models = {ident: ident for ident in judges}
        panel_meta = [empty_meta(ident, live=False) for ident in judges]
        job = self.jobs.start(level=level, judge=judge, text=text, severity=float(sev), reads=reads, clamped=clamped,
                              judges=judges, models=models, panel=panel_meta, pack_id=pinned_pack,
                              auto_pool=not panel_mode, reads_cap=reads_cap,
                              texts=texts, lsl=lsl, capability_target=capability_target,
                              item_bank=selected_bank, domain_audit=_run_domain_audit(body, selected_bank),
                              disabled_judges=disabled, keep_replies=body.get("save_raw_replies") is True,
                              pack_how_chosen=_pack_how_chosen(body, requested_pack), **limits)
        n = reads * len(judges)
        note = "%d mock reads will be made. Nothing leaves this computer and nothing is billed." % n
        if limits.get("certainty"):
            note = "Adaptive mock reads will run until a selected stop rule is true. Nothing leaves this computer."
        return dict({"job": job.id, "run_id": job.run_id, "reads_requested": reads,
                     "reads_planned": reads if limits.get("certainty") else n, "reads_clamped": clamped, "calls_note": note},
                    **_job_domain_audit(job))

    @_one_at_a_time
    def active_score(self, body):
        """Score active responses. A request that needs live judge calls is answered with the number of calls, and it
        starts only when it comes back with that number in confirmed_calls. It then runs as a job."""
        from . import active
        try:
            request = active.prepare_request(body)
        except active.UnknownJudge:
            raise ApiError(400, "JUDGE_NOT_IN_PACK")
        tasks, judges = len(request["responses"]), len(request["judges"])
        calls = 0 if request["ratings"] else tasks * judges
        if self.provider.is_mock or not calls:
            return active.score_active_request(body, provider=self.provider, mock=bool(self.provider.is_mock),
                                               keep=self.jobs.keep_run)
        self.require_key()
        _require_confirmed_routes(body, request["data"].pack_id, request["judges"])
        limits = _parse_run_limits(body)
        confirmed = body.get("confirmed_calls")
        if isinstance(confirmed, bool) or confirmed != calls:
            flags = flag_responses(request["responses"])
            return {"confirm_calls": calls, "tasks": tasks, "judges": judges, "judge_ids": list(request["judges"]),
                    "calls_note": "%d %s x %d %s = %d %s will be made with your key." % (
                        tasks, "task" if tasks == 1 else "tasks", judges, "judge" if judges == 1 else "judges",
                        calls, "call" if calls == 1 else "calls"),
                    "text_flags": flags, "found": lines_found(flags)}
        from aim.deploy.live.rating import load_pack_manifest, load_routes, load_surfaces, model_id_for
        try:
            _pack_id, manifest, _index = load_pack_manifest(request["data"].pack_id)
            routes = load_routes(manifest)
            surfaces = load_surfaces(None, manifest)
        except Exception:
            raise ApiError(400, "BAD_REQUEST")
        job = self.jobs.start_active(active.ActiveJob(
            request, prompt=self._prompt_pair({}), surfaces=surfaces,
            models={ident: model_id_for(ident, routes) for ident in request["judges"]},
            max_dollars=limits["max_dollars"], max_seconds=limits["max_seconds"], cost_table=limits["cost_table"],
            keep_replies=body.get("save_raw_replies") is True))
        return {"job": job.id, "run_id": job.run_id, "calls_planned": calls}

    def run_record(self, run_id):
        """The run record of a run that has ended, as the bytes of the file."""
        job = self.jobs.by_run_id(run_id)
        if job is None:
            raise ApiError(404, "JOB_NOT_FOUND")
        if job.status not in ENDED:
            raise ApiError(409, "RECORD_NOT_READY")
        try:
            return job.run_record()
        except Exception as exc:
            self.log("run record error: " + type(exc).__name__)
            raise ApiError(500, "RECORD_FAILED")

    def status(self, job_id):
        job = self.jobs.get(job_id)
        if job is None:
            raise ApiError(404, "JOB_NOT_FOUND")
        return job.snapshot()

    def jobs_list(self):
        """The runs of this app, and the journals of live runs that did not finish. No text and no key."""
        jobs = self.jobs.listing()
        going = {row["journal"] for row in jobs if row["status"] in ("queued", "running")}
        return {"jobs": jobs, "unfinished": [] if self.mock_locked else unfinished_runs(runs_dir(), going)}

    def journal_report(self, body):
        """The partial result of an earlier run, from the ratings in its journal. No judge is called."""
        try:
            return result_from_journal(runs_dir(), body.get("journal"), seat_pipe=self.seats)
        except JournalUnusable as exc:
            raise ApiError(409 if exc.code == "JOURNAL_PACK_CHANGED" else 404, exc.code)

    def cancel(self, body):
        if not self.jobs.cancel(body.get("job")):
            raise ApiError(404, "JOB_NOT_FOUND")
        return self.status(body.get("job"))

    # ---- the seat scorer panel. None of these touches the key holder.
    @staticmethod
    def seat_level_text(params):
        level = params.get("level")
        if level not in LEVEL_TEXTS:
            raise ApiError(400, "BAD_REQUEST")
        return level

    def seat_listing(self, params):
        return self.seats.list_level(self.seat_level_text(params))

    def seat_example(self, params):
        raw = self.seats.example(self.seat_level_text(params))
        if raw is None:
            raise ApiError(404, "NOT_FOUND")
        return raw

    def seat_limits(self):
        lines = self.seats.limits()
        if lines is None:
            return 404, {"message": LABELS["seat_limits_missing"]}
        return 200, {"lines": lines}

    # ---- the Judge access screen. None of these touches the key holder, and none reads a key value.
    def access_status(self):
        return access_status(self.environ, self.seats.status()["scoring_ready"], LEVEL_TEXTS)

    def access_reach(self, body):
        """(HTTP status, body, headers) of one reach request."""
        return self.access.reach(body, self.environ, self.seats.candidates(), LEVEL_TEXTS, self.seats.root())

    def packs_list(self):
        listed = LP.list_packs()
        packs = [_api_pack_entry(item) for item in listed.get("packs") or []]
        return {
            "schema": "aimui.packs.v1",
            "store_dir": PACK_STORE_LABEL,
            "trusted_keys": [{"key_id": key_id} for key_id in sorted(LP.XLNC_TRUSTED_PUBLIC_KEYS)],
            "scales": _scales_from_packs(packs),
            "packs": packs,
        }

    def packs_verify(self, raw):
        try:
            result = _with_pack_tempfile(raw, lambda path: LP.verify_bundle(path, allow_unsigned=True))
        except LP.LocalPackError as exc:
            return _pack_error(exc.code, exc.message)
        problems = list(result.get("problems") or [])
        payload = {
            "ok": bool(result.get("ok")),
            "pack_id": result.get("pack_id"),
            "scale_id": result.get("scale_id"),
            "key_id": result.get("key_id"),
            "valid_until_utc": result.get("valid_until_utc"),
            "calibrated_identities_total": result.get("calibrated_identities_total"),
            "problems": [_redact_pack_text(p) for p in problems],
            "would_supersede": list(result.get("would_supersede") or result.get("supersedes") or []),
            "requires_unsigned_opt_in": bool(result.get("requires_unsigned_opt_in")),
            "calibration_version": result.get("calibration_version"),
            "levels": list(result.get("levels") or []),
            "manifest_sha256": result.get("manifest_sha256"),
        }
        payload.update(_api_pack_status(result))
        if not payload["ok"]:
            payload["code"] = _code_from_problems(problems, result.get("code") or "PACK_VERIFY_FAILED")
            payload["message"] = PACK_MESSAGES.get(payload["code"], PACK_MESSAGES["PACK_VERIFY_FAILED"])
        return 200, payload

    def packs_install(self, raw, allow_unsigned=False):
        try:
            preview = _with_pack_tempfile(raw, lambda path: LP.verify_bundle(path, allow_unsigned=True))
        except LP.LocalPackError as exc:
            return _pack_error(exc.code, exc.message)
        pack_id = preview.get("pack_id")
        listed = LP.list_packs()
        existing = next((item for item in listed.get("packs") or []
                         if item.get("pack_id") == pack_id and item.get("source") == "local"), None)
        if existing is not None and _pack_failed(existing):
            return _pack_error("PACK_VERIFY_FAILED", PACK_INSTALLED_FAILED, problems=existing.get("problems"))
        if existing is not None:
            entry = _api_pack_entry(existing)
            return 200, {
                "ok": True,
                "code": "PACK_ALREADY_INSTALLED",
                "pack_id": entry.get("pack_id"),
                "scale_id": entry.get("scale_id"),
                "scale_name": entry.get("scale_name"),
                "trust": entry.get("trust"),
                "status_label": entry.get("status_label"),
                "key_id": entry.get("key_id"),
                "valid_until_utc": entry.get("valid_until_utc"),
                "calibrated_identities_total": entry.get("calibrated_identities_total"),
                "installed": True,
                "active": bool(entry.get("active")),
            }
        if preview.get("requires_unsigned_opt_in") and not allow_unsigned:
            return _pack_error("PACK_UNSIGNED_OPT_IN_REQUIRED", problems=["PACK_UNSIGNED_OPT_IN_REQUIRED"])
        if not preview.get("ok"):
            code = _code_from_problems(preview.get("problems"), preview.get("code") or "PACK_VERIFY_FAILED")
            return _pack_error(code, problems=preview.get("problems") or [])
        try:
            installed = _with_pack_tempfile(
                raw, lambda path: LP.install_bundle(path, allow_unsigned=allow_unsigned, selection_source="ui"))
        except LP.LocalPackError as exc:
            problems = []
            if ": " in str(exc.message):
                problems = [part.strip() for part in str(exc.message).split(";") if part.strip()]
            return _pack_error(exc.code, exc.message, problems=problems)
        return 201, dict(_api_pack_status(installed), **{
            "ok": True,
            "pack_id": installed.get("pack_id"),
            "scale_id": installed.get("scale_id"),
            "key_id": installed.get("key_id"),
            "valid_until_utc": installed.get("valid_until_utc"),
            "calibrated_identities_total": installed.get("calibrated_identities_total"),
            "installed": True,
            "active": False,
        })

    @_one_at_a_time
    def packs_select(self, body):
        if self.jobs.running():
            return _pack_error("PACK_SWITCH_BLOCKED")
        scale_id = body.get("scale_id")
        pack_id = body.get("pack_id")
        if pack_id == "":
            pack_id = None
        if pack_id is not None and not isinstance(pack_id, str):
            return _pack_error("BAD_REQUEST")
        try:
            LP.select_pack(scale_id, pack_id, selection_source="ui")
        except LP.LocalPackError as exc:
            status = 404 if exc.code == "PACK_UNKNOWN" else None
            return _pack_error(exc.code, exc.message, status=status)
        listing = self.packs_list()
        scale = next((row for row in listing["scales"] if row.get("scale_id") == scale_id), None)
        if scale is None:
            scale = {
                "scale_id": scale_id,
                "scale_name": None,
                "active_pack_id": pack_id,
                "active_source": None,
            }
        return 200, {"ok": True, "scale": scale, "packs": listing["packs"]}

    @_one_at_a_time
    def packs_remove(self, body):
        if self.jobs.running():
            return _pack_error("PACK_SWITCH_BLOCKED")
        pack_id = body.get("pack_id")
        if not isinstance(pack_id, str) or not pack_id:
            return _pack_error("BAD_REQUEST")
        try:
            LP.remove_pack(pack_id, selection_source="ui")
        except LP.LocalPackError as exc:
            status = 404 if exc.code == "PACK_UNKNOWN" else None
            return _pack_error(exc.code, exc.message, status=status)
        try:
            _root, active_pack_id = resolve_pack(None)
        except PackSelectError:
            active_pack_id = None
        return 200, {"ok": True, "pack_id": pack_id, "removed": True, "active_pack_id": active_pack_id}



def _note_seat_score(answer):
    """Opt-in count after a seat order was scored in the local app. Never raises and never changes the answer."""
    try:
        status, body = answer
        if status != 200:
            return
        doc = json.loads(body.decode("utf-8"))
        if isinstance(doc, dict) and doc.get("scored") is True:
            from aim.deploy import telemetry
            telemetry.note_ui_score_completed()
    except Exception:
        pass


def _telemetry_answer(body):
    """Record yes or no from the local app. Only the field choice, with the value yes or no, is accepted."""
    from aim.deploy import telemetry
    choice = body.get("choice") if isinstance(body, dict) else None
    if choice not in ("yes", "no") or set(body) != {"choice"}:
        raise ApiError(400, "BAD_REQUEST")
    try:
        return telemetry.ui_answer(choice)
    except OSError:
        raise ApiError(500, "INTERNAL")

class Handler(BaseHTTPRequestHandler):
    server_version = "XLNCStub"
    sys_version = ""

    def log_message(self, fmt, *args):
        pass  # replaced by our own redacted line in _finish

    def _finish(self, status):
        path = self.path.split("?")[0]
        route = path if path in LOGGED_ROUTES else "unknown"
        self.server.app.log("%s %s -> %s" % (self.command, route, status))

    def _send(self, status, payload, ctype, extra=None):
        self.send_response(status)
        for name, value in sorted((extra or {}).items()):
            self.send_header(name, value)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)
        self._finish(status)

    def _json(self, status, obj):
        self._send(status, json.dumps(obj, sort_keys=True).encode("utf-8"), "application/json; charset=utf-8")

    def _error(self, status, code):
        self._json(status, {"error": {"code": code, "message": REFUSALS[code]}})

    def _host_ok(self):
        port = self.server.server_address[1]
        return self.headers.get("Host", "") in ("127.0.0.1:%d" % port, "localhost:%d" % port)

    def _origin_ok(self):
        origin = self.headers.get("Origin")
        if origin is None:
            return True
        port = self.server.server_address[1]
        return origin in ("http://127.0.0.1:%d" % port, "http://localhost:%d" % port)

    def _token_ok(self):
        token = self.server.app.session_token
        if token is None or not self.path.startswith("/api/"):
            return True
        return hmac.compare_digest(self.headers.get(SESSION_HEADER, "").encode("utf-8"), token.encode("utf-8"))

    def _body(self):
        ctype = self.headers.get("Content-Type", "").split(";")[0].strip().lower()
        if ctype != "application/json":
            raise ApiError(400, "BAD_REQUEST")
        try:
            n = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            raise ApiError(400, "BAD_REQUEST")
        if n < 0 or n > MAX_BODY:
            raise ApiError(400, "BAD_REQUEST")
        raw = self.rfile.read(n)
        try:
            obj = json.loads(raw.decode("utf-8"), parse_constant=_no_constants)
        except (ValueError, UnicodeDecodeError):
            raise ApiError(400, "BAD_REQUEST")
        if not isinstance(obj, dict) or FILE_PATH_FIELDS & set(obj):
            raise ApiError(400, "BAD_REQUEST")
        return obj

    def _raw_body(self):
        """The bytes of a seat order, unchanged. Only the size limit is checked; the order is not parsed here."""
        try:
            n = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            raise ApiError(400, "BAD_REQUEST")
        if n < 0 or n > MAX_BODY:
            raise ApiError(400, "BAD_REQUEST")
        return self.rfile.read(n)

    def _pack_bytes(self):
        """Raw .aimpack bytes. Size limit is 32 MiB, separate from MAX_BODY."""
        ctype = self.headers.get("Content-Type", "").split(";")[0].strip().lower()
        if ctype != PACK_OCTET_STREAM:
            return None, _pack_error("PACK_TYPE")
        try:
            n = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return None, _pack_error("BAD_REQUEST")
        if n > MAX_PACK_BODY:
            return None, _pack_error("PACK_TOO_LARGE")
        if n <= 0:
            return None, _pack_error("PACK_EMPTY")
        raw = self.rfile.read(n)
        if not raw:
            return None, _pack_error("PACK_EMPTY")
        if len(raw) > MAX_PACK_BODY:
            return None, _pack_error("PACK_TOO_LARGE")
        return raw, None

    def _seat_answer(self, answer):
        status, body = answer
        try:
            doc = json.loads(body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError, AttributeError):
            return self._send(status, body, SEAT_DOCUMENT_TYPE)
        if isinstance(doc, dict) and "error" not in doc:
            from aim.deploy.calibration_age import calibration_age, emit_notice
            pack_id = None
            try:
                _root, pack_id = resolve_pack(None)
            except Exception:
                pack_id = None
            # The order names no pack, so the seat scorer used the selected or the default one.
            age = dict(calibration_age(pack_id), pack_how_chosen=how_chosen(None))
            doc = dict(doc)
            doc["calibration_age"] = age
            notice = age.get("notice")
            if notice:
                sys.stderr.write(str(notice) + "\n")
            body = json.dumps(doc, ensure_ascii=True).encode("utf-8")
        return self._send(status, body, SEAT_DOCUMENT_TYPE)

    def do_GET(self):
        try:
            if not self._host_ok():
                return self._error(403, "FORBIDDEN")
            if not self._token_ok():
                return self._error(401, "SESSION_TOKEN_REQUIRED")
            path, _, query = self.path.partition("?")
            app = self.server.app
            if path in STATIC_FILES:
                name, ctype = STATIC_FILES[path]
                return self._send(200, (STATIC_DIR / name).read_bytes(), ctype)
            if path == "/docs/INTENDED_USE.md":
                if not INTENDED_USE_FILE.is_file():
                    return self._error(404, "NOT_FOUND")
                return self._send(200, render_intended_use(INTENDED_USE_FILE.read_text(encoding="utf-8")),
                                  "text/html; charset=utf-8")
            if path.startswith("/docs/") and path[len("/docs/"):] in LINKED_HELP_DOCS:
                linked = INTENDED_USE_FILE.parent / path[len("/docs/"):]
                if not linked.is_file():
                    return self._error(404, "NOT_FOUND")
                return self._send(200, linked.read_bytes(), "text/plain; charset=utf-8")
            if path == "/api/active-pack":
                from .active import active_pack_payload, elicitation_config
                payload = active_pack_payload(include_prompts=True)
                payload["elicitation"] = elicitation_config(app.environ, mock=bool(app.provider.is_mock))
                return self._json(200, payload)
            if path == "/api/config":
                params = parse_qs(query, keep_blank_values=True)
                pack = None
                if "pack" in params and params["pack"]:
                    pack = params["pack"][0]
                item_bank_id = params.get("item_bank_id", params.get("bank_id", [None]))[0]
                domain = params.get("domain", [None])[0]
                if item_bank_id not in (None, "") or domain not in (None, ""):
                    return self._json(200, app.config(pack, item_bank_id=item_bank_id, domain=domain))
                return self._json(200, app.config(pack))
            if path == "/api/packs":
                if not self._origin_ok():
                    return self._error(403, "FORBIDDEN")
                return self._json(200, app.packs_list())
            if path == "/api/judges":
                params = dict(p.split("=", 1) for p in query.split("&") if "=" in p)
                return self._json(200, app.judges(params))
            if path == "/api/status":
                params = dict(p.split("=", 1) for p in query.split("&") if "=" in p)
                return self._json(200, app.status(params.get("job", "")))
            if path == "/api/jobs":
                return self._json(200, app.jobs_list())
            if path == "/api/record":
                if not self._origin_ok():
                    return self._error(403, "FORBIDDEN")
                run_id = parse_qs(query).get("run", [""])[0]
                payload = app.run_record(run_id)
                return self._send(200, payload, "application/json; charset=utf-8", {
                    "Content-Disposition": 'attachment; filename="aim-deploy-run-record-%s.json"' % run_id[:8]})
            if path == "/api/seats":
                params = dict(p.split("=", 1) for p in query.split("&") if "=" in p)
                return self._seat_answer(app.seat_listing(params))
            if path == "/api/seats/status":
                return self._json(200, app.seats.status())
            if path == "/api/seats/example":
                params = dict(p.split("=", 1) for p in query.split("&") if "=" in p)
                return self._send(200, app.seat_example(params), SEAT_DOCUMENT_TYPE)
            if path == "/api/seats/limits":
                status, obj = app.seat_limits()
                return self._json(status, obj)
            if path == "/api/access/status":
                return self._json(200, app.access_status())
            if path == "/api/telemetry":
                from aim.deploy import telemetry
                return self._json(200, telemetry.ui_status())
            if path == "/api/diagnostics":
                from aim.deploy.tools.doctor import collect, format_text
                report = collect(environ=app.environ)
                return self._json(200, {"text": format_text(report), "report": report})
            return self._error(404, "NOT_FOUND")
        except ApiError as e:
            return self._error(e.status, e.code)
        except Exception as exc:
            self.server.app.log("internal error: " + type(exc).__name__)
            return self._error(500, "INTERNAL")

    def do_POST(self):
        try:
            if not self._host_ok() or not self._origin_ok():
                return self._error(403, "FORBIDDEN")
            if not self._token_ok():
                return self._error(401, "SESSION_TOKEN_REQUIRED")
            app = self.server.app
            path = self.path.split("?")[0]
            routes = {
                "/api/key": app.set_key,
                "/api/key/env": app.set_env,
                "/api/keys": app.set_provider_key,
                "/api/keys/env": app.set_provider_env,
                "/api/keys/forget": app.forget_provider_key,
                "/api/run": app.run,
                "/api/cancel": app.cancel,
                "/api/journal/report": app.journal_report,
                "/api/active/score": app.active_score,
                "/api/cost-estimate": app.cost_estimate,
                "/api/text-check": app.text_check,
                "/api/mode": app.set_mode,
            }
            if path == "/api/key/forget":
                self._body()
                return self._json(200, app.forget())
            if path == "/api/seats/score":
                answer = app.seats.score(self._raw_body())
                _note_seat_score(answer)
                return self._seat_answer(answer)
            if path == "/api/telemetry":
                return self._json(200, _telemetry_answer(self._body()))
            if path == "/api/seats/check":
                return self._seat_answer(app.seats.check(self._raw_body()))
            if path == "/api/access/reach":
                status, payload, extra = app.access_reach(self._body())
                return self._send(status, payload, SEAT_DOCUMENT_TYPE, extra)
            if path == "/api/packs/verify":
                raw, err = self._pack_bytes()
                if err is not None:
                    return self._json(err[0], err[1])
                status, payload = app.packs_verify(raw)
                return self._json(status, payload)
            if path == "/api/packs/install":
                raw, err = self._pack_bytes()
                if err is not None:
                    return self._json(err[0], err[1])
                allow_unsigned = self.headers.get("X-AIM-Allow-Unsigned", "") == "1"
                status, payload = app.packs_install(raw, allow_unsigned=allow_unsigned)
                return self._json(status, payload)
            if path == "/api/packs/select":
                status, payload = app.packs_select(self._body())
                return self._json(status, payload)
            if path == "/api/packs/remove":
                status, payload = app.packs_remove(self._body())
                return self._json(status, payload)
            if path == "/api/active/elicit":
                from .active import elicit_active_responses
                return self._json(200, elicit_active_responses(
                    self._body(), environ=app.environ, mock=bool(app.provider.is_mock),
                ))
            if path in routes:
                return self._json(200, routes[path](self._body()))
            return self._error(404, "NOT_FOUND")
        except ApiError as e:
            return self._error(e.status, e.code)
        except Exception as exc:
            self.server.app.log("internal error: " + type(exc).__name__)
            return self._error(500, "INTERNAL")


class StubServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port, app):
        super().__init__((BIND_HOST, port), Handler)
        self.app = app


def make_server(host=BIND_HOST, port=0, app=None):
    if host != BIND_HOST:
        raise ValueError("This app binds to 127.0.0.1 only.")
    return StubServer(port, app if app is not None else App())
