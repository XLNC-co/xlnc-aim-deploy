# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Active MHC pack helpers for the local Measure UI.

Elicitation against an OpenAI-compatible target is off unless a URL is
configured. Mock, offline, and test runs make zero network calls.
"""
from __future__ import annotations

import json
from typing import Mapping, Optional
from urllib.parse import urlsplit

from aim.deploy.mhc_active_tasks import (
    export_prompts,
    load_active_task_pack,
    public_pack_view,
)
from aim.deploy.multi_item_adaptive import load_cut_table
from aim.deploy.portfolio_pooling import parse_active_import, ratings_from_responses, score_active_portfolio
from aim.deploy.pack_select import load_seat_data

from .adapter import MockProvider, parse_category
from .freshness import UNSIGNED_STAMP, _escape, ratings_source_fields, ratings_source_lines, with_mock_banner
from .labels import LABELS


TARGET_URL_KEYS = ("AIM_ACTIVE_TARGET_URL", "AIM_ACTIVE_TARGET_BASE_URL")
TARGET_MODEL_KEYS = ("AIM_ACTIVE_TARGET_MODEL",)
TARGET_KEY_KEYS = ("AIM_ACTIVE_TARGET_KEY",)


def _env_first(environ, keys):
    env = environ or {}
    for key in keys:
        value = env.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def elicitation_config(environ=None, *, mock=True) -> dict:
    url = _env_first(environ, TARGET_URL_KEYS)
    model = _env_first(environ, TARGET_MODEL_KEYS)
    enabled = bool(url) and not mock
    return {
        "enabled": enabled,
        "configured": bool(url),
        "mock": bool(mock),
        "base_url": url if enabled else None,
        "model": model,
        "network": False if (mock or not url) else True,
        "note": (
            "Target elicitation is off by default. Offline, mock, and test runs make zero network calls."
        ),
    }


def active_pack_payload(*, include_prompts=True) -> dict:
    pack = load_active_task_pack()
    view = public_pack_view(pack, include_prompts=include_prompts)
    view["exports"] = {
        "json": export_prompts(pack, "json"),
        "markdown": export_prompts(pack, "markdown"),
        "text": export_prompts(pack, "text"),
    }
    view["elicitation"] = {"enabled": False, "default": "off"}
    try:
        from aim.deploy.calibration_age import calibration_age
        view["calibration_age"] = calibration_age()
    except Exception:
        view["calibration_age"] = None
    return view


def _finite(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return number


def default_lsl(level):
    try:
        row = load_cut_table().get(str(int(level)))
        if isinstance(row, dict) and isinstance(row.get("cut"), (int, float)):
            return float(row["cut"])
    except Exception:
        return None
    return None


def _default_judges(level, pack_id=None, requested=None):
    data = load_seat_data(pack_id=pack_id)
    if isinstance(requested, list) and requested and all(isinstance(j, str) and j for j in requested):
        return list(requested), data
    seats = [
        seat for (ident, lv), seat in data.seats.items()
        if lv == int(level) and seat.seat_scoring == "SCORED" and seat.severity_se is not None
    ]
    seats.sort(key=lambda s: (s.rank_within_order, s.identity))
    judges = [seat.identity for seat in seats[:3]]
    return judges, data


def _normalize_ratings(rows, pack):
    known = {task["task_id"] for task in pack.get("tasks") or []}
    out = []
    for raw in rows or []:
        if not isinstance(raw, Mapping):
            continue
        task_id = raw.get("task_id") or raw.get("item_id")
        judge = raw.get("judge")
        category = raw.get("category")
        if task_id not in known or not isinstance(judge, str) or not judge:
            continue
        if isinstance(category, bool) or not isinstance(category, int) or category < 0 or category > 8:
            continue
        out.append({"task_id": task_id, "judge": judge, "category": int(category)})
    return out


def _responses_from_body(body, pack):
    responses = {}
    raw = body.get("responses")
    if isinstance(raw, Mapping):
        for task in pack.get("tasks") or []:
            value = raw.get(task["task_id"])
            if isinstance(value, str) and value.strip():
                responses[task["task_id"]] = value
    imported = body.get("import_json")
    if imported not in (None, ""):
        parsed = parse_active_import(imported, pack)
        responses.update(parsed.get("responses") or {})
        return responses, parsed.get("ratings") or []
    return responses, []


def _brings_mock_ratings(body):
    """True when the given ratings come from an export labeled made up. Bringing it back in keeps the label."""
    imported = body.get("import_json")
    if isinstance(imported, str):
        try:
            imported = json.loads(imported)
        except ValueError:
            imported = None
    return any(
        isinstance(doc, Mapping)
        and (doc.get("ratings_source") == "mock" or doc.get("banner") == LABELS["mock_banner"])
        for doc in (body, imported)
    )


def _calibration_age(pack_id):
    try:
        from aim.deploy.calibration_age import calibration_age
        return calibration_age(pack_id)
    except Exception:
        return None


def _mock_rate(responses, judges, provider=None):
    provider = provider if provider is not None else MockProvider()
    ratings = []
    read_index = 0
    pack = load_active_task_pack()
    for task in pack.get("tasks") or []:
        text = responses.get(task["task_id"])
        if not isinstance(text, str) or not text.strip():
            continue
        for judge in judges:
            reply = provider.complete(judge=judge, text=text, key="mock", read_index=read_index)
            read_index += 1
            category = parse_category(reply)
            if category is None:
                continue
            ratings.append({"task_id": task["task_id"], "judge": judge, "category": category})
    return ratings


def score_active_request(body, *, provider=None, mock=True, pack_id=None) -> dict:
    pack = load_active_task_pack()
    level = body.get("level", 10)
    if isinstance(level, str) and level[:1] in ("L", "l"):
        level = level[1:]
    try:
        level_num = int(level)
    except (TypeError, ValueError):
        level_num = 10
    lsl = _finite(body.get("lsl"))
    if lsl is None:
        lsl = default_lsl(level_num)
    target = _finite(body.get("capability_target") if body.get("capability_target") not in (None, "") else body.get("target"))
    responses, imported_ratings = _responses_from_body(body, pack)
    ratings = _normalize_ratings(body.get("ratings"), pack)
    ratings.extend(_normalize_ratings(imported_ratings, pack))
    judges, data = _default_judges(level_num, pack_id=pack_id, requested=body.get("judges"))
    if ratings:
        source = "mock" if _brings_mock_ratings(body) else "supplied"
    else:
        source = "live"
        if mock or (provider is not None and getattr(provider, "is_mock", False)):
            source = "mock"
            ratings = _mock_rate(responses, judges, provider=provider if getattr(provider, "is_mock", False) else MockProvider())
        elif provider is not None and responses:
            ratings = ratings_from_responses(pack, responses, judges, provider, key=body.get("key") or "live")
    cuts = load_cut_table()
    doc = score_active_portfolio(
        pack, ratings, data=data, judges=judges,
        rho_cal_by_level=data.rho_cal_by_level, cuts=cuts,
        lsl=lsl, target=target, fallback_level=level_num,
    )
    report = {
        **ratings_source_fields(source),
        "ok": True,
        "scale_mode": "active",
        "scale_id": pack["scale_id"],
        "pack_sha256": pack.get("sha256"),
        "task_pack_sha256": pack.get("sha256"),
        "calibration_pack_id": data.pack_id,
        "calibration_manifest_sha256": data.manifest_sha256,
        "calibration_age": _calibration_age(data.pack_id),
        "license": pack.get("license"),
        "level": level_num,
        "lsl": lsl,
        "n_responses": len(responses),
        "n_ratings": len(ratings),
        "responses": responses,
        "ratings": ratings,
        "active": doc,
        "theta_hat": doc.get("theta_hat"),
        "se": doc.get("se"),
        "ci_80": doc.get("ci_80"),
        "ci_95": doc.get("ci_95"),
        "ci_99": doc.get("ci_99"),
        "ci_99_combined_oct25": doc.get("ci_99_combined_oct25"),
        "ci_99_combined_r5": doc.get("ci_99_combined_r5"),
        "se_combined_oct25": doc.get("se_combined_oct25"),
        "se_combined_r5": doc.get("se_combined_r5"),
        "boundary_se_r5": doc.get("boundary_se_r5"),
        "upper_tail_disclosure_12_13": doc.get("upper_tail_disclosure_12_13"),
        "capability": doc.get("capability"),
        "per_task": doc.get("per_task"),
        "unsigned_stamp": UNSIGNED_STAMP,
        "note": doc.get("note"),
    }
    report["exports"] = active_exports(report)
    return report


def active_exports(report) -> dict:
    cap = report.get("capability") if isinstance(report.get("capability"), dict) else {}
    age = report.get("calibration_age") if isinstance(report.get("calibration_age"), dict) else {}
    lines = [
        "Active MHC task pack",
        *ratings_source_lines(report),
        "Scale: %s" % report.get("scale_id"),
        "Task pack SHA256: %s" % report.get("task_pack_sha256"),
        "Calibration pack: %s" % report.get("calibration_pack_id"),
        "Calibration pack manifest SHA256: %s" % report.get("calibration_manifest_sha256"),
        "Calibration age (days): %s" % ("not available" if age.get("age_days") is None else age.get("age_days")),
        UNSIGNED_STAMP,
        "Pooled location theta_hat: %s" % report.get("theta_hat"),
        "SE: %s" % report.get("se"),
    ]
    for key, label in (("ci_80", "80% CI"), ("ci_95", "95% CI"), ("ci_99", "99% CI")):
        pair = report.get(key)
        if isinstance(pair, (list, tuple)) and len(pair) == 2:
            lines.append("%s: %s to %s" % (label, pair[0], pair[1]))
    r5 = report.get("boundary_se_r5") if isinstance(report.get("boundary_se_r5"), dict) else {}
    if r5.get("se_combined_oct25") is not None:
        lines.append("Oct 25 frozen ruler combined boundary SE: %s" % r5.get("se_combined_oct25"))
    if r5.get("se_combined_r5") is not None:
        lines.append("Cal-2027.01 r5 matched-panel combined boundary SE: %s" % r5.get("se_combined_r5"))
    if r5.get("ci99_half_width_r5") is not None:
        lines.append("Cal-2027.01 r5 99%% CI half-width: %s" % r5.get("ci99_half_width_r5"))
    disclosure = report.get("upper_tail_disclosure_12_13") or r5.get("upper_tail_disclosure")
    if isinstance(disclosure, dict) and disclosure.get("note"):
        lines.append(disclosure.get("note"))
    lines.append("Scored tasks: %s" % ((report.get("active") or {}).get("n_scored_tasks")))
    for row in report.get("per_task") or []:
        if not row.get("n_reads"):
            continue
        lines.append(
            "Task %s: theta %s, SE_engine %s, reads %s"
            % (row.get("task_id"), row.get("theta_t"), row.get("se_engine_t"), row.get("n_reads"))
        )
    lines.append("Process Capability (Taguchi Cpk)")
    if cap.get("available"):
        lines.append("LSL (business goal lower limit): %s" % cap.get("lsl"))
        lines.append("theta_bar: %s" % cap.get("theta_bar"))
        lines.append("Cpl: %s" % cap.get("cpl"))
        ci = cap.get("cpl_ci_95")
        if isinstance(ci, (list, tuple)) and len(ci) == 2:
            lines.append("Cpl 95%% CI: %s to %s" % (ci[0], ci[1]))
        lines.append("Cpl_adj: %s" % cap.get("cpl_measurement_adjusted"))
        lines.append("Taguchi Cpm: %s" % cap.get("cpm"))
        lines.append("Lower-tail Taguchi loss: %s" % cap.get("taguchi_shortfall_loss"))
        if cap.get("note"):
            lines.append(cap.get("note"))
    elif cap.get("reason"):
        lines.append(cap.get("reason"))
    text = "\n".join(lines) + "\n"
    markdown = "\n".join("- " + line for line in lines) + "\n"
    html = "<section class=\"active-export\">" + "".join("<p>%s</p>" % _escape(line) for line in lines) + "</section>"
    payload = dict(report)
    payload.pop("exports", None)
    return with_mock_banner(report, {
        "text": text,
        "markdown": markdown,
        "html": html,
        "json": json.dumps(payload, indent=2, ensure_ascii=False, default=str),
    })


def elicit_active_responses(body, *, environ=None, mock=True, opener=None) -> dict:
    """Optional OpenAI-compatible elicitation. Off by default. Mock/offline make zero network calls."""
    cfg = elicitation_config(environ, mock=mock)
    pack = load_active_task_pack()
    if mock or not cfg["configured"]:
        return {
            "ok": False,
            "enabled": False,
            "network": False,
            "reason": "Target elicitation is off. Paste or import performer responses instead.",
            "responses": {},
        }
    url = cfg["base_url"]
    parts = urlsplit(url)
    if parts.scheme not in ("https", "http") or not parts.hostname:
        return {
            "ok": False,
            "enabled": False,
            "network": False,
            "reason": "The target endpoint URL is not usable.",
            "responses": {},
        }
    if opener is None:
        return {
            "ok": False,
            "enabled": True,
            "network": False,
            "reason": "Target elicitation is configured but this run does not open a network connection.",
            "responses": {},
        }
    model = cfg.get("model") or body.get("model") or "local-target"
    key = _env_first(environ, TARGET_KEY_KEYS)
    responses = {}
    wanted = body.get("task_ids")
    tasks = pack.get("tasks") or []
    if isinstance(wanted, list) and wanted:
        tasks = [task for task in tasks if task["task_id"] in set(wanted)]
    for task in tasks:
        payload = {
            "model": model,
            "messages": [{"role": "user", "content": task["prompt_text"]}],
        }
        raw = opener(url, payload, key)
        text = _extract_completion(raw)
        if text:
            responses[task["task_id"]] = text
    return {
        "ok": True,
        "enabled": True,
        "network": True,
        "responses": responses,
    }


def _extract_completion(raw) -> Optional[str]:
    if isinstance(raw, str):
        return raw
    if not isinstance(raw, Mapping):
        return None
    choices = raw.get("choices")
    if isinstance(choices, list) and choices:
        message = choices[0].get("message") if isinstance(choices[0], Mapping) else None
        if isinstance(message, Mapping) and isinstance(message.get("content"), str):
            return message.get("content")
        if isinstance(choices[0], Mapping) and isinstance(choices[0].get("text"), str):
            return choices[0].get("text")
    if isinstance(raw.get("content"), str):
        return raw.get("content")
    return None
