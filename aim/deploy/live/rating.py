# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Surface routing, request builders, reply parsers, category mapping, and seat-order documents.

When no prompt file is supplied, the built-in Model of Hierarchical Complexity (MHC) scale prompt is used.
A --prompt FILE still overrides that default. Two JSON schemas are accepted.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Mapping, Optional

from aim.deploy.live.venice import LiveError, chat_complete, decide, redact_key

ORDER_SCHEMA = "aim.deploy.seat_order.v1"
SURFACE_CHAT = "chat_completions"
SURFACE_DECISIONS = "venice_decisions"
DEFAULT_SURFACES = {"clef-api": SURFACE_DECISIONS}
STAGE_LINE = re.compile(r"(?im)^\s*STAGE:\s*([0-9]+(?:\.[05])?)\s*$")
STAGE_ANY = re.compile(r"(?i)STAGE:\s*([0-9]+(?:\.[05])?)")
ORDER_LABEL = re.compile(r"(?i)MHC order\s+([0-9]+(?:\.[05])?)")
DATE_SUFFIX = re.compile(r"@\d{4}-\d{2}-\d{2}$")
LEVELS = (8, 9, 10, 11, 12)
REFUSAL_PATTERNS = (
    "i cannot",
    "i can't",
    "i am unable to",
    "i'm unable to",
    "as an ai",
    "cannot fulfill",
    "cannot rate",
    "cannot assist",
    "refuse to",
    "against my",
    "violates my",
)
OFF_SCALE_NUMBER = re.compile(r"(?<![0-9.])-?[0-9]+(?![0-9.])")


def round_half_up(value: float) -> int:
    """Nearest integer, with halves away from zero for the non-negative MHC mapping."""
    if value >= 0:
        return int(value + 0.5)
    return int(value - 0.5)


def order_to_category(order: float) -> int:
    """Map an MHC order in 5..13 (half-steps allowed) onto the 0..8 category scale."""
    return max(0, min(8, round_half_up(float(order) - 5.0)))


def parse_stage_order(reply: str) -> Optional[float]:
    """The MHC order from a STAGE: N line, or None when the reply has no usable stage."""
    if not isinstance(reply, str):
        return None
    match = STAGE_LINE.search(reply)
    if match is None:
        match = STAGE_ANY.search(reply)
    if match is None:
        return None
    try:
        order = float(match.group(1))
    except ValueError:
        return None
    if order < 5 or order > 13:
        return None
    return order


def parse_decision_order(choice: str) -> Optional[float]:
    """The MHC order from answers.q1.choice (or selected), or None."""
    if not isinstance(choice, str):
        return None
    match = ORDER_LABEL.search(choice)
    if match is None:
        stripped = choice.strip()
        if re.fullmatch(r"[0-9]+(?:\.[05])?", stripped):
            match_order = stripped
        else:
            return None
    else:
        match_order = match.group(1)
    try:
        order = float(match_order)
    except ValueError:
        return None
    if order < 5 or order > 13:
        return None
    return order


def parse_chat_category(reply: str) -> Optional[int]:
    order = parse_stage_order(reply)
    if order is None:
        return None
    return order_to_category(order)


def parse_decision_category(choice: str) -> Optional[int]:
    order = parse_decision_order(choice)
    if order is None:
        return None
    # Spec: category = clamp(order - 5, 0, 8). Half-steps round onto the integer 0..8 scale.
    return order_to_category(order)


def classify_unusable_reply(reply) -> str:
    """EMPTY, REFUSED, OFF_SCALE, or UNPARSEABLE for a reply with no valid 0-8 category."""
    if not isinstance(reply, str) or not reply.strip():
        return "EMPTY"
    lowered = reply.lower()
    if any(pattern in lowered for pattern in REFUSAL_PATTERNS):
        return "REFUSED"
    for match in OFF_SCALE_NUMBER.finditer(reply):
        try:
            number = int(match.group(0))
        except ValueError:
            continue
        if number < 0 or number > 8:
            return "OFF_SCALE"
    return "UNPARSEABLE"


def base_identity(identity: str) -> str:
    return DATE_SUFFIX.sub("", identity)


def load_surfaces(path: Optional[str] = None, manifest: Optional[Mapping] = None) -> dict:
    """Built-in default, then optional pack MANIFEST judge_surface, then --surfaces FILE."""
    surfaces = dict(DEFAULT_SURFACES)
    if isinstance(manifest, Mapping):
        extra = manifest.get("judge_surface")
        if isinstance(extra, dict):
            for key, value in extra.items():
                if isinstance(key, str) and isinstance(value, str):
                    surfaces[key] = value
    if path:
        raw = Path(path).read_bytes()
        doc = json.loads(raw.decode("utf-8"))
        if not isinstance(doc, dict):
            raise LiveError("SURFACES_INVALID", "The surfaces file is not a JSON object.")
        for key, value in doc.items():
            if not isinstance(key, str) or not isinstance(value, str):
                raise LiveError("SURFACES_INVALID", "The surfaces file is not a map of names to surfaces.")
            surfaces[key] = value
    return surfaces


def surface_for(identity: str, surfaces: Mapping, model_id: Optional[str] = None) -> str:
    for name in (identity, model_id, base_identity(identity) if identity else None):
        if name and name in surfaces:
            value = surfaces[name]
            if value in (SURFACE_CHAT, SURFACE_DECISIONS):
                return value
    return SURFACE_CHAT


def parse_prompt_document(raw: str) -> tuple:
    """(system prompt, user template) from JSON text or plain prompt text.

    JSON schemas:
      {"system": ..., "user": "...{text}..."}
      {"system_prompt": ..., "user_template": "...{sample}..."}
    Placeholders {text} and {sample} are both accepted.
    """
    try:
        doc = json.loads(raw)
    except ValueError:
        doc = None
    if isinstance(doc, dict) and isinstance(doc.get("system"), str):
        user = doc.get("user")
        if not isinstance(user, str) or not user:
            user = "{text}"
        return doc["system"], user
    if isinstance(doc, dict) and isinstance(doc.get("system_prompt"), str):
        user = doc.get("user_template")
        if not isinstance(user, str) or not user:
            user = "{sample}"
        return doc["system_prompt"], user
    if isinstance(doc, dict) and isinstance(doc.get("prompt"), str):
        return doc["prompt"], "{text}"
    return raw, "{text}"


def load_prompt(path: Optional[str] = None) -> tuple:
    """(system prompt, user template). None or empty path uses the built-in MHC prompt."""
    if path is None or str(path).strip() == "":
        from aim.deploy.live.mhc_prompt import default_prompt
        return default_prompt()
    raw = Path(path).read_text(encoding="utf-8")
    return parse_prompt_document(raw)


def fill_user(template: str, text: str) -> str:
    if "{text}" in template:
        return template.replace("{text}", text)
    if "{sample}" in template:
        return template.replace("{sample}", text)
    if template in ("{text}", "{sample}"):
        return text
    return template.rstrip() + "\n\n" + text


def build_order(level: int, ratings: list) -> dict:
    """aim.deploy.seat_order.v1 with identity and category only."""
    out = []
    for item in ratings:
        out.append({"identity": item["identity"], "category": int(item["category"])})
    return {"schema": ORDER_SCHEMA, "level": int(level), "ratings": out}


def dumps_order(order: dict) -> str:
    return json.dumps(order, indent=1, ensure_ascii=True) + "\n"


def rate_one(*, identity: str, model: str, text: str, sys_prompt: str, user_template: str, key: str,
             surfaces: Mapping, transport=None) -> dict:
    """One live read. Returns {"identity", "category", "order", "surface"} or raises LiveError."""
    user_prompt = fill_user(user_template, text)
    surface = surface_for(identity, surfaces, model)
    try:
        if surface == SURFACE_DECISIONS:
            got = decide(model, sys_prompt, user_prompt, key, transport=transport)
            category = parse_decision_category(got["choice"])
            order = parse_decision_order(got["choice"])
        else:
            got = chat_complete(model, sys_prompt, user_prompt, key, transport=transport)
            category = parse_chat_category(got["content"])
            order = parse_stage_order(got["content"])
    except LiveError as exc:
        raise LiveError(exc.code, redact_key(exc.message, key)) from None
    if category is None:
        text = got["choice"] if surface == SURFACE_DECISIONS else got["content"]
        code = classify_unusable_reply(text)
        messages = {
            "EMPTY": "The live reply was empty.",
            "REFUSED": "The judge refused to rate the text.",
            "OFF_SCALE": "The live reply was outside the 0 to 8 category scale.",
            "UNPARSEABLE": "The live reply could not be parsed.",
        }
        raise LiveError(code, messages.get(code, messages["UNPARSEABLE"]))
    return {"identity": identity, "category": category, "order": order, "surface": surface}


def repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def load_pack_manifest(pack_id: Optional[str] = None) -> tuple:
    """(pack_id, manifest dict) of the named or default pack. Standard library pack_index only."""
    from aim.deploy import pack_index as pi
    from aim.deploy.pack_select import resolve
    root, resolved = resolve(pack_id)
    index, entry, manifest, _sha = pi.load_chain(root, resolved)
    return entry["pack_id"], manifest, index


def load_routes(manifest: Mapping) -> dict:
    from aim.deploy import pack_index as pi
    from aim.deploy.pack_select import resolve
    pack_id = manifest.get("pack_id") if isinstance(manifest, Mapping) else None
    root, _resolved = resolve(pack_id if isinstance(pack_id, str) else None)
    raw = pi.read_pack_file(root, manifest, "routes")
    doc = json.loads(raw.decode("utf-8"))
    routes = doc.get("routes") if isinstance(doc, dict) else None
    if not isinstance(routes, dict):
        raise LiveError("PACK_INVALID", "The pack routes could not be read.")
    return routes


def model_id_for(identity: str, routes: Mapping) -> str:
    row = routes.get(identity)
    if isinstance(row, dict) and isinstance(row.get("model_id"), str) and row["model_id"]:
        return row["model_id"]
    return base_identity(identity)


def list_level_identities(level: int, pack_id: Optional[str] = None) -> list:
    """Seatable identities of one level from the pack table, without importing numpy."""
    from aim.deploy import pack_index as pi
    from aim.deploy.pack_select import resolve
    root, resolved = resolve(pack_id)
    _index, _entry, manifest, _sha = pi.load_chain(root, resolved)
    raw = pi.read_pack_file(root, manifest, "table")
    doc = json.loads(raw.decode("utf-8"))
    seats = []
    try:
        release_no = manifest["files"]["table"]["release_no"]
        releases = doc["calibrations"]["releases"]
        release = next(r for r in releases if r.get("release_no") == release_no)
        rows = release["rows"]
    except (KeyError, TypeError, StopIteration):
        rows = []
    ranked = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        ident = row.get("identity")
        lv = row.get("order", row.get("level"))
        if isinstance(ident, str) and lv == level and row.get("seatable") is True:
            rank = row.get("rank_within_order")
            ranked.append((rank if isinstance(rank, int) else 10 ** 9, ident))
    ranked.sort()
    seats = [ident for _rank, ident in ranked]
    return seats
