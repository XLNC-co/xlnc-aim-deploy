# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Thin Model Context Protocol server over stdio.

JSON-RPC 2.0 over stdio. Default framing is newline-delimited JSON;
Content-Length framing is accepted and mirrored. Implements initialize,
notifications/initialized, tools/list, and tools/call.

  python3 -B -m aim.deploy.mcp

Tools:
  aim_list_seats   list calibrated seats for a level (L8-L12)
  aim_score_order  score a seat order and return score, standard error, pack status
  aim_live_judge   BYOK live judge scoring with VENICE_API_KEY

Both scoring tools also return run_record (aim.deploy.run_record.v1) beside the unchanged result. It holds the sha256 of
the text and of each judge reply, not their words. Only the operator can add the reply texts, by starting the server
with AIM_MCP_SAVE_RAW_REPLIES=1; no tool argument does.
"""
from __future__ import annotations

import json
import os
import sys
from typing import Any, Callable, Optional

from aim.deploy._build import VERSION as SERVER_VERSION

PROTOCOL_VERSION = "2024-11-05"
SERVER_NAME = "aim-deploy"
RAW_REPLIES_ENV = "AIM_MCP_SAVE_RAW_REPLIES"

_LEVEL_DESCRIPTION = (
    "MHC level as an integer 8 to 12, or as the strings 8 to 12 or L8 to L12."
)
_PACK_DESCRIPTION = (
    "Optional calibration pack id. When omitted, the default pack is used."
)
_RATING_ITEM_SCHEMA = {
    "type": "object",
    "description": "One judge rating: the seat identity and the integer category that seat assigned.",
    "properties": {
        "identity": {
            "type": "string",
            "description": "Seat identity string for the judge that produced this rating.",
        },
        "category": {
            "type": "integer",
            "description": (
                "Integer category assigned by that seat: a whole number from 0 to 8, "
                "the MHC order the judge read in the text."
            ),
        },
    },
}
_REFUSAL_RESULT = (
    "A refusal is a valid result and is never a 0 or a pass/fail flag."
)

TOOLS = (
    {
        "name": "aim_list_seats",
        "description": (
            "List the calibrated seat identities for one MHC level (L8 to L12) from a calibration pack. "
            "Use this when you need the exact seat identity strings for a level before scoring ratings or calling live judges. "
            "Input level is 8 to 12 or L8 to L12; optional pack selects a pack id and otherwise uses the default pack. "
            "Returns pack_id, level, the seat identity list, pack_status, and pack_notice. "
            "Bundled packs are COMMUNITY / UNSIGNED and are not a credential. "
            + _REFUSAL_RESULT
        ),
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["level"],
            "properties": {
                "level": {"type": ["integer", "string"], "description": _LEVEL_DESCRIPTION},
                "pack": {"type": "string", "description": _PACK_DESCRIPTION},
            },
        },
    },
    {
        "name": "aim_score_order",
        "description": (
            "Score a seat order of judge ratings (aim.deploy.seat_order.v1) with the calibrated seats "
            "and return the location in logits on the Oct 25, 2026 linked calibration scale, its standard error, "
            "and the pack status. The location is a measurement, not a pass or fail. "
            "Use this when you already hold ratings and want an offline score with no live calls and no key. "
            "Give either order (a seat order object or its JSON text) or both level and ratings; "
            "each rating names a seat identity and a whole-number category from 0 to 8; "
            "optional pack selects a pack id and otherwise uses the default pack. "
            "Returns scored, location, se, pack_status, pack_notice, the full result document, and run_record, "
            "which says what produced the result. "
            "Bundled packs are COMMUNITY / UNSIGNED and are not a credential. "
            + _REFUSAL_RESULT
        ),
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "order": {
                    "type": ["object", "string"],
                    "description": (
                        "A seat order object with schema aim.deploy.seat_order.v1, or that object's JSON text. "
                        "When order is given, level and ratings are not required."
                    ),
                    "properties": {
                        "schema": {
                            "type": "string",
                            "description": "Order schema name. Use aim.deploy.seat_order.v1.",
                        },
                        "level": {
                            "type": ["integer", "string"],
                            "description": _LEVEL_DESCRIPTION,
                        },
                        "ratings": {
                            "type": "array",
                            "description": "Judge ratings to score. Each item names a seat identity and an integer category.",
                            "items": _RATING_ITEM_SCHEMA,
                        },
                        "ratings_are": {
                            "type": "string",
                            "enum": ["repeat_calls", "distinct_items"],
                            "description": (
                                "Optional. Use distinct_items only when the ratings are of different items. "
                                "If omitted, several ratings of one text by one judge count as repeat calls of one prompt."
                            ),
                        },
                    },
                },
                "level": {
                    "type": ["integer", "string"],
                    "description": (
                        _LEVEL_DESCRIPTION
                        + " Required with ratings when order is omitted."
                    ),
                },
                "ratings": {
                    "type": "array",
                    "description": (
                        "Judge ratings to score when order is omitted. "
                        "Each item names a seat identity and an integer category."
                    ),
                    "items": _RATING_ITEM_SCHEMA,
                },
                "pack": {"type": "string", "description": _PACK_DESCRIPTION},
            },
        },
    },
    {
        "name": "aim_live_judge",
        "description": (
            "Run opt-in BYOK live judge scoring on one text using VENICE_API_KEY from the environment. "
            "This tool makes live calls to Venice.ai with that key, which can cost money. "
            "Use this only when you intend to call live judges; for ratings you already hold, use aim_score_order. "
            "Required inputs are text, level, and judges. Optional prompt overrides the built-in "
            "Model of Hierarchical Complexity (MHC) scale prompt. Optional reads is the fixed read count when "
            "mode and se_target are omitted. Optional pack selects a pack id. Optional score defaults to true "
            "and, when true, also scores the collected order. Optional mode (fast or full) and se_target turn on "
            "adaptive early stopping; the stop rule is marked UNCERTIFIED. "
            "Optional max_dollars, cost_table, and max_seconds add dollar and elapsed-time stops. "
            "A dollar or time stop stays not decided yet. Omit those fields to keep fixed or adaptive behavior unchanged. "
            "Returns the seat order and, when scoring is on, the location, standard error, pack status, and result document. "
            "Also returns run_record: the model, host, settings, prompt sha256 and reply sha256 of each judge call. "
            "A failed read is recorded as missing and that judge is set aside for the run. When the run cannot "
            "finish, the error result has partial true, a stop_reason, and order with the ratings already collected: "
            "score that order with aim_score_order instead of calling the judges again. "
            "Bundled packs are COMMUNITY / UNSIGNED and are not a credential. "
            + _REFUSAL_RESULT
        ),
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["text", "level", "judges"],
            "properties": {
                "text": {
                    "type": "string",
                    "description": "The writing sample or other text the named judges will rate.",
                },
                "level": {"type": ["integer", "string"], "description": _LEVEL_DESCRIPTION},
                "judges": {
                    "type": "array",
                    "description": "Non-empty list of seat identity strings for this level.",
                    "items": {
                        "type": "string",
                        "description": "One seat identity string from the chosen level.",
                    },
                },
                "prompt": {
                    "type": ["string", "object"],
                    "description": (
                        "Optional prompt override: a file path, a JSON object, or prompt text. "
                        "When omitted, the built-in MHC scale prompt is used."
                    ),
                    "properties": {
                        "system_prompt": {
                            "type": "string",
                            "description": "System prompt text when using the system_prompt/user_template JSON shape.",
                        },
                        "user_template": {
                            "type": "string",
                            "description": "User template text. Placeholders {sample} and {text} are accepted.",
                        },
                        "system": {
                            "type": "string",
                            "description": "System prompt text when using the system/user JSON shape.",
                        },
                        "user": {
                            "type": "string",
                            "description": "User template text when using the system/user JSON shape.",
                        },
                        "prompt": {
                            "type": "string",
                            "description": "Prompt text when the JSON object uses a single prompt field.",
                        },
                    },
                },
                "reads": {
                    "type": "integer",
                    "minimum": 1,
                    "description": (
                        "Fixed number of reads per judge when mode and se_target are omitted. "
                        "Default is 1. Must be a whole number of at least 1."
                    ),
                },
                "pack": {"type": "string", "description": _PACK_DESCRIPTION},
                "score": {
                    "type": "boolean",
                    "description": (
                        "When true or omitted, score the collected seat order and include the score fields. "
                        "When false, return the seat order without scoring it."
                    ),
                },
                "mode": {
                    "type": "string",
                    "enum": ["fast", "full"],
                    "description": (
                        "Optional adaptive stop setting: fast or full. These are the names of the two stopping settings. "
                        "The stop rule is marked UNCERTIFIED, so do not read a stopped result as a verified percentage claim."
                    ),
                },
                "se_target": {
                    "type": "number",
                    "exclusiveMinimum": 0,
                    "description": "Optional adaptive stop once canonical SE_test is at or below this many logits.",
                },
                "max_dollars": {
                    "type": "number",
                    "minimum": 0,
                    "description": (
                        "Optional dollar limit. Before each next judge call, stop if counted dollars plus "
                        "the next call's reserved local table cost would exceed this amount. "
                        "Retries are reserved at the Venice transport worst case. Requires cost_table."
                    ),
                },
                "cost_table": {
                    "type": "string",
                    "description": (
                        "Local path of the operator cost table: one fixed dollar amount per judge call "
                        "for each Venice model. Not priced from Venice cost.usd or token counts."
                    ),
                },
                "max_seconds": {
                    "type": "number",
                    "exclusiveMinimum": 0,
                    "description": (
                        "Optional elapsed-time limit in seconds from the start of the run, using a monotonic clock. "
                        "Checked before each next judge call."
                    ),
                },
            },
        },
    },
)


def _level(value) -> Optional[int]:
    if isinstance(value, int) and value in (8, 9, 10, 11, 12):
        return value
    if isinstance(value, str):
        raw = value[1:] if value[:1] in ("L", "l") else value
        if raw in ("8", "9", "10", "11", "12"):
            return int(raw)
    return None


def _text_result(payload: Any, is_error: bool = False) -> dict:
    text = payload if isinstance(payload, str) else json.dumps(payload, indent=1, ensure_ascii=True)
    return {"content": [{"type": "text", "text": text}], "isError": is_error}


def _with_calibration_age(payload: dict, pack_id=None) -> dict:
    """Decorate an outer MCP payload. The core scoring document is left unchanged."""
    from aim.deploy.calibration_age import calibration_age
    out = dict(payload)
    age = calibration_age(pack_id)
    out["calibration_age"] = age
    return out


def _age_text_result(payload: dict, is_error: bool = False, pack_id=None) -> dict:
    decorated = _with_calibration_age(payload, pack_id)
    text = json.dumps(decorated, indent=1, ensure_ascii=True)
    content = [{"type": "text", "text": text}]
    notice = (decorated.get("calibration_age") or {}).get("notice")
    if notice:
        content.append({"type": "text", "text": str(notice)})
    return {"content": content, "isError": is_error}


def _run_record(build: Callable, **fields) -> dict:
    """The run_record of a payload. A record that cannot be built is named and never costs the caller its ratings."""
    try:
        return {"run_record": build(**fields)}
    except Exception as exc:
        # The type name only: an exception message could carry request text or a key.
        return {"run_record": None, "run_record_problem": "The run record could not be built (%s)." % type(exc).__name__}


def tool_list_seats(args: dict) -> dict:
    from aim.deploy.live.rating import list_level_identities, load_pack_manifest
    level = _level(args.get("level"))
    if level is None:
        return _text_result({"error": "level must be one of 8, 9, 10, 11, 12"}, True)
    pack_id = args.get("pack")
    try:
        pid, _manifest, _index = load_pack_manifest(pack_id)
        seats = list_level_identities(level, pid)
    except Exception as exc:
        return _text_result({"error": str(exc)}, True)
    from aim.deploy.pack_signature import pack_status
    from aim.deploy.live.rating import repo_root
    from aim.deploy.pack_select import is_shipped_root, resolve
    root, _resolved = resolve(pid)
    if is_shipped_root(root):
        status = pack_status(repo_root() / "packs" / pid)
    else:
        from aim.deploy.local_packs import reverify_installed
        verified = reverify_installed(pid)
        status = {"status": verified["status_label"], "notice": verified["status_label"]}
    return _age_text_result({
        "pack_id": pid,
        "level": level,
        "seats": seats,
        "pack_status": status["status"],
        "pack_notice": status["notice"],
    }, pack_id=pid)


def tool_score_order(args: dict) -> dict:
    from aim.deploy import run_record as RR
    from aim.deploy import seat_data as sd
    from aim.deploy import seat_scoring
    from aim.deploy.calibration_age import utc_now
    started = utc_now()
    pack_id = args.get("pack")
    order = args.get("order")
    if order is None:
        level = _level(args.get("level"))
        ratings = args.get("ratings")
        if level is None or not isinstance(ratings, list):
            return _text_result({"error": "give order, or level and ratings"}, True)
        order = {"schema": "aim.deploy.seat_order.v1", "level": level, "ratings": ratings}
    if isinstance(order, dict):
        text = json.dumps(order)
    elif isinstance(order, str):
        text = order
    else:
        return _text_result({"error": "order must be an object or JSON text"}, True)
    data = None
    from aim.deploy.pack_select import PackSelectError, load_seat_data as load_resolved_seat_data
    if pack_id:
        try:
            data = load_resolved_seat_data(pack_id=pack_id, map_select_errors=False)
        except sd.SeatDataRefused as exc:
            doc = seat_scoring.refusal_document(exc.code, detail=exc.detail, file=exc.file)
            return _age_text_result(doc, True, pack_id=pack_id)
        except PackSelectError as exc:
            return _text_result({"error": str(exc)}, True)
    else:
        try:
            data = load_resolved_seat_data(map_select_errors=False)
        except sd.SeatDataRefused as exc:
            doc = seat_scoring.refusal_document(exc.code, detail=exc.detail, file=exc.file)
            return _age_text_result(doc, True, pack_id=pack_id)
        except PackSelectError as exc:
            return _text_result({"error": str(exc)}, True)
    doc = seat_scoring.score_order_document(text, data=data)
    out = {
        "scored": doc.get("scored"),
        "location": doc.get("location"),
        "se": doc.get("se"),
        "pack_status": data.pack_commercial_status,
        "pack_notice": data.pack_status_notice,
        "result": doc,
        **_run_record(RR.build_record, order=text, result=doc, data=data, pack_id=pack_id or None,
                      ratings_source=RR.SOURCE_SUPPLIED, started=started,
                      inputs=[RR.input_entry(text, RR.KIND_ORDER)]),
    }
    return _age_text_result(out, not bool(doc.get("scored")), pack_id=pack_id)


def _prompt_pair(prompt) -> tuple:
    from aim.deploy.live.rating import load_prompt, parse_prompt_document
    if prompt is None or prompt == "":
        return load_prompt(None)
    if isinstance(prompt, dict):
        return parse_prompt_document(json.dumps(prompt))
    if isinstance(prompt, str):
        path_like = ("/" in prompt or prompt.endswith(".json") or prompt.endswith(".txt"))
        if path_like:
            try:
                return load_prompt(prompt)
            except OSError:
                return parse_prompt_document(prompt)
        return parse_prompt_document(prompt)
    return load_prompt(None)


def tool_live_judge(args: dict, transport=None) -> dict:
    from aim.deploy.live.rating import (
        build_order, dumps_order, list_level_identities, load_pack_manifest, load_routes,
        load_surfaces,
    )
    from aim.deploy.calibration_age import utc_now
    from aim.deploy.live.venice import redact_key
    started = utc_now()
    text = args.get("text")
    level = _level(args.get("level"))
    judges = args.get("judges")
    if not isinstance(text, str) or not text.strip():
        return _text_result({"error": "text is required"}, True)
    if level is None:
        return _text_result({"error": "level must be one of 8, 9, 10, 11, 12"}, True)
    if not isinstance(judges, list) or not judges or not all(isinstance(j, str) for j in judges):
        return _text_result({"error": "judges must be a non-empty list of identity strings"}, True)
    reads = args.get("reads", 1)
    if not isinstance(reads, int) or reads < 1:
        return _text_result({"error": "reads must be a whole number of at least 1"}, True)
    mode = args.get("mode")
    se_target = args.get("se_target")
    if mode is not None:
        from aim.deploy.tools.live_judge import parse_mode
        if not isinstance(mode, str) or parse_mode(mode) is None:
            return _text_result({"error": "mode must be fast or full"}, True)
    if se_target is not None:
        from aim.deploy.tools.live_judge import parse_se_target
        parsed_target = parse_se_target(se_target)
        if parsed_target is None:
            return _text_result({"error": "se_target must be a positive finite float"}, True)
        se_target = parsed_target
    from aim.deploy.live.call_limits import CostTableError, load_cost_table, parse_limit_number
    max_dollars = args.get("max_dollars")
    max_seconds = args.get("max_seconds")
    cost_table_path = args.get("cost_table")
    cost_table = None
    if max_dollars is not None:
        max_dollars = parse_limit_number(max_dollars, allow_zero=True)
        if max_dollars is None:
            return _text_result({"error": "max_dollars must be a finite number of at least 0"}, True)
        if not isinstance(cost_table_path, str) or not cost_table_path:
            return _text_result({"error": "max_dollars needs cost_table"}, True)
        try:
            cost_table = load_cost_table(cost_table_path)
        except CostTableError as exc:
            return _text_result({"error": str(exc)}, True)
    elif cost_table_path is not None:
        if not isinstance(cost_table_path, str) or not cost_table_path:
            return _text_result({"error": "cost_table must be a local path"}, True)
        try:
            cost_table = load_cost_table(cost_table_path)
        except CostTableError as exc:
            return _text_result({"error": str(exc)}, True)
    if max_seconds is not None:
        max_seconds = parse_limit_number(max_seconds)
        if max_seconds is None:
            return _text_result({"error": "max_seconds must be a positive finite float"}, True)
    adaptive = mode is not None or se_target is not None
    key = os.environ.get("VENICE_API_KEY") or ""
    if not key:
        return _text_result({"error": "no key is set in VENICE_API_KEY"}, True)
    try:
        sys_prompt, user_template = _prompt_pair(args.get("prompt"))
        pack_id, manifest, _index = load_pack_manifest(args.get("pack"))
        routes = load_routes(manifest)
        surfaces = load_surfaces(None, manifest)
        known = set(list_level_identities(level, pack_id))
    except Exception as exc:
        return _text_result({"error": str(exc)}, True)
    missing = [j for j in judges if known and j not in known]
    if missing:
        return _text_result({"error": "a named judge is not a seat of this level"}, True)
    # Everything that could refuse the ratings is checked here, before the first paid call.
    from aim.deploy import seat_data as sd
    from aim.deploy import seat_scoring
    from aim.deploy.pack_select import load_seat_data as load_resolved_seat_data
    from aim.deploy import run_record as RR
    from aim.deploy.tools.live_judge import (
        COMPLETED, NO_JUDGE_CALLED, JudgeRun, ScoringStopped, collect_adaptive_ratings, collect_fixed_ratings,
        scoring_refusal,
    )
    wants_score = bool(args.get("score", True))
    data = refused = None
    try:
        if adaptive or wants_score:  # a fixed-reads run without a score needs neither the scorer nor its data
            data = load_resolved_seat_data(pack_id=pack_id)
            refused = scoring_refusal(level, judges, pack_id)
    except sd.SeatDataRefused as exc:
        refused = seat_scoring.refusal_document(exc.code, detail=exc.detail, file=exc.file)
    if refused is not None:
        return _age_text_result({
            "error": refused["refusal"]["message"] + " " + NO_JUDGE_CALLED,
            "code": refused["refusal"]["code"], "pack_id": pack_id, "scored": False, "result": refused,
        }, True, pack_id=pack_id)
    run = JudgeRun(judges, keep_replies=os.environ.get(RAW_REPLIES_ENV) == "1")

    def record(ratings, stop_reason, partial, result=None) -> dict:
        def build():
            seats = data
            if seats is None:  # collected without the scorer: the pack is read here only to name it
                try:
                    seats = load_resolved_seat_data(pack_id=pack_id)
                except sd.SeatDataRefused:
                    pass
            return RR.live_record(
                order=build_order(level, ratings), ratings=ratings, result=result, data=seats,
                pack_id=args.get("pack") or None, calls=run.calls, earlier_calls=0, inputs=[RR.input_entry(text)],
                started=started, stop_reason=stop_reason, partial=partial, keep_replies=run.keep_replies,
                run_settings={"mode": mode, "se_target": se_target, "reads": None if adaptive else reads},
                ratings_source=RR.SOURCE_LIVE if transport is None else RR.SOURCE_MOCK)
        return _run_record(build)

    call = dict(texts=[text], judges=judges, routes=routes, sys_prompt=sys_prompt, user_template=user_template,
                key=key, surfaces=surfaces, max_dollars=max_dollars, max_seconds=max_seconds,
                cost_table=cost_table, transport=transport, run=run)
    try:
        if adaptive:
            ratings, stop, _calls = collect_adaptive_ratings(
                level=level, pack_id=pack_id, mode=mode, se_target=se_target, max_calls=None, **call)
        else:
            ratings, stop, _calls = collect_fixed_ratings(reads=reads, **call)
    except ScoringStopped as exc:
        return _age_text_result({
            "error": "Stopped after %d calls. %s" % (exc.calls_made, exc.document["refusal"]["message"]),
            "code": exc.document["refusal"]["code"], "partial": True,
            "stop_reason": exc.document["refusal"]["code"], "order": build_order(level, exc.ratings),
            "pack_id": pack_id, "scored": False, "result": exc.document,
            **record(exc.ratings, exc.document["refusal"]["code"], True),
        }, True, pack_id=pack_id)
    order = build_order(level, ratings)
    aside = [{"identity": who, "code": code} for who, code in run.retired.items()]
    if run.stop_reason is not None:
        return _age_text_result({
            "error": redact_key(run.message, key), "code": run.code, "partial": True,
            "stop_reason": run.stop_reason, "order": order, "judges_set_aside": aside, "pack_id": pack_id,
            **record(ratings, run.stop_reason, True),
        }, True, pack_id=pack_id)
    out = {"order": order, "pack_id": pack_id}
    if aside:
        out["judges_set_aside"] = aside
    if stop is not None:
        out["adaptive_stop"] = stop
    doc = None
    if wants_score:
        doc = seat_scoring.score_order_document(dumps_order(order), data=data)
        out["score"] = doc.get("location")
        out["se"] = doc.get("se")
        out["pack_status"] = data.pack_commercial_status
        out["result"] = doc
    out.update(record(ratings, stop["stop_reason"] if stop is not None else COMPLETED, False, doc))
    return _age_text_result(out, False, pack_id=pack_id)


HANDLERS: dict[str, Callable] = {
    "aim_list_seats": tool_list_seats,
    "aim_score_order": tool_score_order,
    "aim_live_judge": tool_live_judge,
}


def handle_rpc(message: dict, live_transport=None) -> Optional[dict]:
    """One JSON-RPC request or notification. Notifications return None."""
    if not isinstance(message, dict):
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}}
    method = message.get("method")
    msg_id = message.get("id", None)
    is_notification = "id" not in message
    params = message.get("params") if isinstance(message.get("params"), dict) else {}

    def ok(result):
        if is_notification:
            return None
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    def err(code, text):
        if is_notification:
            return None
        return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": text}}

    if method == "initialize":
        return ok({
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
        })
    if method == "notifications/initialized":
        return None
    if method == "tools/list":
        return ok({"tools": list(TOOLS)})
    if method == "tools/call":
        name = params.get("name")
        arguments = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
        handler = HANDLERS.get(name) if isinstance(name, str) else None
        if handler is None:
            return err(-32601, "Unknown tool")
        try:
            if name == "aim_live_judge":
                result = tool_live_judge(arguments, transport=live_transport)
            else:
                result = handler(arguments)
        except Exception as exc:
            # The type name only: an exception message could carry request text or a key.
            return err(-32603, "The tool %s stopped on an unexpected error (%s)." % (name, type(exc).__name__))
        return ok(result)
    if method == "ping":
        return ok({})
    if is_notification:
        return None
    return err(-32601, "Method not found")


def _read_message(stdin):
    header = b""
    while True:
        line = stdin.readline()
        if not line:
            return None, None
        if line in (b"\r\n", b"\n"):
            break
        header += line
        if header.lower().startswith(b"{") or (b"content-length:" not in header.lower() and b"{" in header):
            # newline-delimited JSON fallback
            try:
                return json.loads(header.decode("utf-8")), "ndjson"
            except ValueError:
                continue
    length = None
    for raw in header.splitlines():
        if raw.lower().startswith(b"content-length:"):
            try:
                length = int(raw.split(b":", 1)[1].strip())
            except ValueError:
                return None, None
    if length is None:
        return None, None
    body = stdin.read(length)
    if not body:
        return None, None
    try:
        return json.loads(body.decode("utf-8")), "content-length"
    except ValueError:
        return None, None


def _write_message(stdout, message: dict, framing: str = "ndjson") -> None:
    raw = json.dumps(message, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    if framing == "content-length":
        stdout.write(b"Content-Length: %d\r\n\r\n" % len(raw))
        stdout.write(raw)
    else:
        stdout.write(raw)
        stdout.write(b"\n")
    stdout.flush()


def serve(stdin=None, stdout=None, live_transport=None) -> int:
    stdin = sys.stdin.buffer if stdin is None else stdin
    stdout = sys.stdout.buffer if stdout is None else stdout
    while True:
        message, framing = _read_message(stdin)
        if message is None:
            return 0
        reply = handle_rpc(message, live_transport=live_transport)
        if reply is not None:
            _write_message(stdout, reply, framing or "ndjson")


def main() -> int:
    return serve()


if __name__ == "__main__":
    sys.exit(main())
