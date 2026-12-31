# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Surface routing, request builders, reply parsers, category mapping, and seat-order documents.

When no prompt file is supplied, the built-in Model of Hierarchical Complexity (MHC) scale prompt is used.
A --prompt FILE still overrides that default. Two JSON schemas are accepted.

rate_one also returns the provenance of each read: which model was asked for and which one answered, where, with what
settings and prompt, and the sha256 of the reply. The reply text itself is returned only when the caller asks.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Mapping, Optional

from aim.deploy.calibration_age import utc_now
from aim.deploy.live.venice import LiveError, chat_complete, decide, redact_key
from aim.deploy.run_journal import prompt_sha256

ORDER_SCHEMA = "aim.deploy.seat_order.v1"
SURFACE_CHAT = "chat_completions"
SURFACE_DECISIONS = "venice_decisions"
DEFAULT_SURFACES = {"clef-api": SURFACE_DECISIONS}
# Markdown bold/italic/backticks and whitespace may sit around the label, colon, or value.
# _plain turns each run of them into one space, so the patterns below only meet single spaces.
_MARKS = re.compile(r"[\s*_`]+")
_VALUE_PREFIX = r"(?:(?:MHC )?ORDER ?)?(?:L ?)?"
_ORDER_NUM = r"([0-9]{1,3}(?:\.[05])?)"
# A line that begins with STAGE:. List and heading marks may come first; a quote mark (>) may not.
_ANSWER_START = re.compile(r"(?i)[-# ]*STAGE ?:")
# The same line holding one whole or half order, with at most a final period after it.
_ANSWER_LINE = re.compile(r"(?i)[-# ]*STAGE ?: ?" + _VALUE_PREFIX + _ORDER_NUM + r" ?\.?")
# Any STAGE: value, wherever it stands, and whether a range or a list follows it.
_STAGE_VALUE = re.compile(
    r"(?i)(?<![A-Z])STAGE ?: ?" + _VALUE_PREFIX + r"([0-9]+(?:\.[0-9]+)?)"
    r"( ?(?:[-\u2010-\u2015/,&~]|TO |OR |AND ) ?(?:L ?)?[0-9])?"
)
# A decisions choice: the label and its value, and nothing else.
_DECISION_CHOICE = re.compile(
    r"(?i)(?:(?:STAGE ?:? ?(?:MHC )?(?:ORDER ?)?|MHC (?:ORDER|STAGE) ?:? ?|ORDER ?:? ?)(?:L ?)?)?" + _ORDER_NUM
)
DATE_SUFFIX = re.compile(r"@\d{4}-\d{2}-\d{2}$")
LEVELS = (8, 9, 10, 11, 12)
BUILT_IN_PROMPT, CUSTOM_PROMPT = "built-in prompt", "custom prompt"
# What is known of one read, beside its category. None marks a fact that is not known or was not returned.
PROVENANCE_KEYS = ("model_requested", "model_returned", "host", "surface", "settings", "prompt_sha256", "prompt_kind",
                   "response_id", "system_fingerprint", "called_utc", "attempts", "reply_sha256", "warnings")
ORDER_MIN = 5.0
ORDER_MAX = 13.0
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
UNUSABLE_MESSAGES = {
    "EMPTY": "The live reply was empty.",
    "REFUSED": "The judge refused to rate the text.",
    "OFF_SCALE": "The labeled order is outside 5 to 13.",
    "UNPARSEABLE": "The live reply had no usable STAGE line.",
}


def round_half_up(value: float) -> int:
    """Nearest integer, with halves away from zero for the non-negative MHC mapping."""
    if value >= 0:
        return int(value + 0.5)
    return int(value - 0.5)


def order_to_category(order: float) -> int:
    """Map an MHC order in 5..13 (half-steps allowed) onto the 0..8 category scale."""
    return max(0, min(8, round_half_up(float(order) - 5.0)))


def _plain(text: str) -> str:
    return _MARKS.sub(" ", text).strip()


def extract_labeled_order(reply: str) -> Optional[float]:
    """The MHC order on the STAGE line that ends a chat reply, including values outside 5..13, or None.

    The prompt asks the judge to end with one line of the form STAGE: N. The reply is refused, not guessed at,
    when that line is missing, quoted, inline, holds a range, a list, another decimal or more words, is followed
    by more text, or disagrees with any other STAGE: value in the reply (the rated text may hold one).
    """
    if not isinstance(reply, str):
        return None
    lines = [_plain(line) for line in reply.splitlines()]
    last = next((i for i in range(len(lines) - 1, -1, -1) if _ANSWER_START.match(lines[i])), None)
    if last is None or any(line.strip("-#~ ") for line in lines[last + 1:]):
        return None
    answer = _ANSWER_LINE.fullmatch(lines[last])
    if answer is None:
        return None
    order = float(answer.group(1))
    for line in lines:
        for value, more in _STAGE_VALUE.findall(line):
            if more or float(value) != order:
                return None
    return order


def _decision_value(choice: str) -> Optional[float]:
    """The order of a decisions choice such as MHC order 10, including values outside 5..13, or None."""
    match = _DECISION_CHOICE.fullmatch(_plain(choice))
    return None if match is None else float(match.group(1))


def parse_stage_order(reply: str) -> Optional[float]:
    """The MHC order from the final STAGE line of a chat reply, or None when the reply has no usable stage."""
    order = extract_labeled_order(reply)
    if order is None:
        return None
    if order < ORDER_MIN or order > ORDER_MAX:
        return None
    return order


def parse_decision_order(choice: str) -> Optional[float]:
    """The MHC order from answers.q1.choice (or selected), or None."""
    if not isinstance(choice, str):
        return None
    order = _decision_value(choice)
    if order is None or order < ORDER_MIN or order > ORDER_MAX:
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
    """EMPTY, REFUSED, OFF_SCALE, or UNPARSEABLE for a reply with no valid 0-8 category.

    OFF_SCALE is reserved for a labeled order outside 5..13. A whole number in prose,
    including a bare integer, stays UNPARSEABLE when no labeled STAGE or order line is present.
    """
    if not isinstance(reply, str) or not reply.strip():
        return "EMPTY"
    lowered = reply.lower()
    if any(pattern in lowered for pattern in REFUSAL_PATTERNS):
        return "REFUSED"
    order = extract_labeled_order(reply)
    if order is None and not _plain(reply)[:1].isdigit():
        order = _decision_value(reply)
    if order is not None and (order < ORDER_MIN or order > ORDER_MAX):
        return "OFF_SCALE"
    return "UNPARSEABLE"


def unusable_reply_message(code: str) -> str:
    return UNUSABLE_MESSAGES.get(code, UNUSABLE_MESSAGES["UNPARSEABLE"])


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


def prompt_kind(sys_prompt: str, user_template: str) -> str:
    from aim.deploy.live.mhc_prompt import default_prompt
    return BUILT_IN_PROMPT if (sys_prompt, user_template) == default_prompt() else CUSTOM_PROMPT


def _add_reply(facts: dict, reply: str, key: str, keep_reply: bool) -> None:
    """The sha256 of the reply (UTF-8), and its text only when asked. A key in a reply is redacted before both."""
    said = redact_key(reply, key)
    facts["reply_sha256"] = hashlib.sha256(said.encode("utf-8", "surrogatepass")).hexdigest()
    if keep_reply:
        facts["reply_text"] = said


def rate_one(*, identity: str, model: str, text: str, sys_prompt: str, user_template: str, key: str,
             surfaces: Mapping, transport=None, max_wait: Optional[float] = None, sleep=None,
             keep_reply: bool = False, deadline: Optional[float] = None) -> dict:
    """One live read. Returns {"identity", "category", "order", "surface", "provenance"} or raises LiveError.

    provenance has PROVENANCE_KEYS; a LiveError carries it too. keep_reply adds the reply text as "reply_text".

    max_wait is the longest rate-limit wait, in seconds, that the caller's own time limit allows.
    sleep makes that wait. When it returns True the wait was interrupted and the request is not sent again.
    deadline is the time.monotonic() value after which no attempt starts. A later reply is the LiveError LATE; its
    provenance has the sha256 of that reply.
    """
    user_prompt = fill_user(user_template, text)
    surface = surface_for(identity, surfaces, model)
    facts = dict.fromkeys(PROVENANCE_KEYS)
    facts.update(model_requested=model, surface=surface, prompt_sha256=prompt_sha256(sys_prompt, user_template),
                 prompt_kind=prompt_kind(sys_prompt, user_template), warnings=[],
                 called_utc=utc_now().isoformat(timespec="milliseconds").replace("+00:00", "Z"))
    waits = {name: value for name, value in (("max_wait", max_wait), ("sleep", sleep), ("deadline", deadline))
             if value is not None}
    try:
        if surface == SURFACE_DECISIONS:
            got = decide(model, sys_prompt, user_prompt, key, transport=transport, **waits)
            reply = got["choice"]
            category, order = parse_decision_category(reply), parse_decision_order(reply)
        else:
            got = chat_complete(model, sys_prompt, user_prompt, key, transport=transport, **waits)
            reply = got["content"]
            category, order = parse_chat_category(reply), parse_stage_order(reply)
    except LiveError as exc:
        facts.update(exc.provenance or {})
        if exc.late_reply is not None:
            said = exc.late_reply["choice" if surface == SURFACE_DECISIONS else "content"]
            _add_reply(facts, said, key, keep_reply)
        failed = LiveError(exc.code, redact_key(exc.message, key))
        failed.provenance = facts
        raise failed from None
    facts.update(got.get("provenance") or {})
    _add_reply(facts, reply, key, keep_reply)
    if category is None:
        code = classify_unusable_reply(reply)
        failed = LiveError(code, unusable_reply_message(code))
        failed.provenance = facts
        raise failed
    return {"identity": identity, "category": category, "order": order, "surface": surface, "provenance": facts}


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


def rerouted_judges(judges, routes: Mapping, pack_id: str) -> list:
    """[(judge, model the pack calls, model the shipped packs call)] where the two differ. Unsigned local packs only."""
    from aim.deploy import local_packs as LP
    from aim.deploy import pack_index as pi
    repo = LP.shipped_repo_root()
    index = pi.read_index(repo)
    if pack_id in {entry["pack_id"] for entry in index["packs"]}:
        return []
    if LP.reverify_installed(pack_id)["trust"] != LP.TRUST_UNSIGNED:
        return []
    shipped = {}
    for entry in sorted(index["packs"], key=lambda e: e["pack_id"] == index["default"]):  # the default pack wins
        if entry["kind"] == "seat":
            manifest, _sha = pi.read_manifest(repo, entry)
            shipped.update(json.loads(pi.read_pack_file(repo, manifest, "routes").decode("utf-8"))["routes"])
    pairs = ((judge, model_id_for(judge, routes), model_id_for(judge, shipped)) for judge in dict.fromkeys(judges))
    return [row for row in pairs if row[1] != row[2]]


def rerouted_text(rows) -> str:
    """One plain sentence naming each judge an unsigned pack sends to another model."""
    return "This unsigned pack sends these judges to other models than the shipped packs do: %s." % "; ".join(
        "%s to %s (shipped: %s)" % tuple(json.dumps(name) for name in row) for row in rows)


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
