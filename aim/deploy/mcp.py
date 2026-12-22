# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Thin Model Context Protocol server over stdio.

JSON-RPC 2.0 with Content-Length framing. Implements initialize,
notifications/initialized, tools/list, and tools/call.

  python3 -B -m aim.deploy.mcp

Tools:
  aim_list_seats   list calibrated seats for a level (L8-L12)
  aim_score_order  score a seat order and return score, standard error, pack status
  aim_live_judge   BYOK live judge scoring with VENICE_API_KEY
"""
from __future__ import annotations

import json
import os
import sys
from typing import Any, Callable, Optional

PROTOCOL_VERSION = "2024-11-05"
SERVER_NAME = "aim-deploy"
SERVER_VERSION = "2.0.0"

TOOLS = (
    {
        "name": "aim_list_seats",
        "description": "List calibrated seats for one level (L8 to L12) from the active pack.",
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["level"],
            "properties": {
                "level": {"type": ["integer", "string"], "description": "Level 8 to 12, or L8 to L12."},
                "pack": {"type": "string", "description": "Optional pack id. Default pack when omitted."},
            },
        },
    },
    {
        "name": "aim_score_order",
        "description": "Score a set of ratings (aim.deploy.seat_order.v1) and return score, standard error, and pack status.",
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "order": {"description": "A seat order object or its JSON text."},
                "level": {"type": ["integer", "string"]},
                "ratings": {"type": "array"},
                "pack": {"type": "string"},
            },
        },
    },
    {
        "name": "aim_live_judge",
        "description": (
            "Run BYOK live judge scoring on a text using VENICE_API_KEY from the environment. "
            "Defaults to the built-in Model of Hierarchical Complexity (MHC) scale prompt. "
            "Optional mode fast|full and se_target stop early once uncertainty reaches the chosen target."
        ),
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["text", "level", "judges"],
            "properties": {
                "text": {"type": "string"},
                "level": {"type": ["integer", "string"]},
                "judges": {"type": "array", "items": {"type": "string"}},
                "prompt": {"description": "Optional prompt override: a file path, JSON object, or prompt text."},
                "reads": {"type": "integer", "minimum": 1},
                "pack": {"type": "string"},
                "score": {"type": "boolean"},
                "mode": {
                    "type": "string",
                    "enum": ["fast", "full"],
                    "description": "Optional adaptive stop. fast is 80% one-sided; full is 95% one-sided.",
                },
                "se_target": {
                    "type": "number",
                    "exclusiveMinimum": 0,
                    "description": "Optional adaptive stop once canonical SE_test is at or below this many logits.",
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
    status = pack_status(repo_root() / "packs" / pid)
    return _text_result({
        "pack_id": pid,
        "level": level,
        "seats": seats,
        "pack_status": status["status"],
        "pack_notice": status["notice"],
    })


def tool_score_order(args: dict) -> dict:
    from aim.deploy import seat_data as sd
    from aim.deploy import seat_scoring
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
    if pack_id:
        try:
            data = sd.load_seat_data(pack_id=pack_id)
        except sd.SeatDataRefused as exc:
            doc = seat_scoring.refusal_document(exc.code, detail=exc.detail, file=exc.file)
            return _text_result(doc, True)
    else:
        data = sd.load_seat_data()
    doc = seat_scoring.score_order_document(text, data=data)
    out = {
        "scored": doc.get("scored"),
        "location": doc.get("location"),
        "se": doc.get("se"),
        "pack_status": data.pack_commercial_status,
        "pack_notice": data.pack_status_notice,
        "result": doc,
    }
    return _text_result(out, not bool(doc.get("scored")))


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
        load_surfaces, model_id_for, rate_one,
    )
    from aim.deploy.live.venice import LiveError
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
    ratings = []
    stop = None
    try:
        if adaptive:
            from aim.deploy.tools.live_judge import collect_adaptive_ratings
            ratings, stop, _calls = collect_adaptive_ratings(
                texts=[text], judges=judges, level=level, routes=routes, sys_prompt=sys_prompt,
                user_template=user_template, key=key, surfaces=surfaces, pack_id=pack_id,
                mode=mode, se_target=se_target, max_calls=None, transport=transport,
            )
        else:
            for identity in judges:
                model = model_id_for(identity, routes)
                for _ in range(reads):
                    got = rate_one(
                        identity=identity, model=model, text=text, sys_prompt=sys_prompt,
                        user_template=user_template, key=key, surfaces=surfaces, transport=transport,
                    )
                    ratings.append({"identity": identity, "category": got["category"]})
    except LiveError as exc:
        return _text_result({"error": exc.message, "code": exc.code}, True)
    order = build_order(level, ratings)
    out = {"order": order, "pack_id": pack_id}
    if stop is not None:
        out["adaptive_stop"] = stop
    if args.get("score", True):
        from aim.deploy import seat_data as sd
        from aim.deploy import seat_scoring
        data = sd.load_seat_data(pack_id=pack_id)
        doc = seat_scoring.score_order_document(dumps_order(order), data=data)
        out["score"] = doc.get("location")
        out["se"] = doc.get("se")
        out["pack_status"] = data.pack_commercial_status
        out["result"] = doc
    return _text_result(out, False)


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
        handler = HANDLERS.get(name)
        if handler is None:
            return err(-32601, "Unknown tool")
        if name == "aim_live_judge":
            result = tool_live_judge(arguments, transport=live_transport)
        else:
            result = handler(arguments)
        return ok(result)
    if method == "ping":
        return ok({})
    if is_notification:
        return None
    return err(-32601, "Method not found")


def _read_message(stdin) -> Optional[dict]:
    header = b""
    while True:
        line = stdin.readline()
        if not line:
            return None
        if line in (b"\r\n", b"\n"):
            break
        header += line
        if header.lower().startswith(b"{") or (b"content-length:" not in header.lower() and b"{" in header):
            # newline-delimited JSON fallback
            try:
                return json.loads(header.decode("utf-8"))
            except ValueError:
                continue
    length = None
    for raw in header.splitlines():
        if raw.lower().startswith(b"content-length:"):
            try:
                length = int(raw.split(b":", 1)[1].strip())
            except ValueError:
                return None
    if length is None:
        return None
    body = stdin.read(length)
    if not body:
        return None
    try:
        return json.loads(body.decode("utf-8"))
    except ValueError:
        return None


def _write_message(stdout, message: dict) -> None:
    raw = json.dumps(message, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    stdout.write(b"Content-Length: %d\r\n\r\n" % len(raw))
    stdout.write(raw)
    stdout.flush()


def serve(stdin=None, stdout=None, live_transport=None) -> int:
    stdin = sys.stdin.buffer if stdin is None else stdin
    stdout = sys.stdout.buffer if stdout is None else stdout
    while True:
        message = _read_message(stdin)
        if message is None:
            return 0
        reply = handle_rpc(message, live_transport=live_transport)
        if reply is not None:
            _write_message(stdout, reply)


def main() -> int:
    return serve()


if __name__ == "__main__":
    sys.exit(main())
