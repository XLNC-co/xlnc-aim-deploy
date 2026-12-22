"""Shared word, instant and JSON checks for the seat files. Standard library only; not a test file itself.

barred_word_hits holds the seven barred words only as sha256 digests of the lower-case words, so this file holds none
of them in clear. Other test files import it as a sibling module or load it by path.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone

_BARRED_DIGESTS = frozenset((
    "35738b92776361c82c893331c99498c94f07a96b66a86504d3c0f1e419cb83a3",
    "6881efc899e97d9e1e5f13239cf82d441e669b4f78b79d3fe25b86e82874e015",
    "e3e4aec3737242616e0b3dd3a6c7eaaf3fe42746de7209e880dae8db335799cd",
    "1c34f88707b55e6104c4eb20e71ffa3d33e414b71ef689a15fad0640d0ac58cb",
    "2687f86ed6784b8a5fca36e6c468e12aa44dc3c7e8137e3160d1a95079bdcd02",
    "20475dfea3a2deb72bb4bfaa4f1bf1b77ed26925db5a7e8568f54433063ed3e8",
    "db5344cc58ca48817a3419331e212b30fc77d25358dcf6b65d8be54c60328491",
))
_WORD = re.compile(r"[A-Za-z]+")
_UTC = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")
_FULL_NAME = "the Model of Hierarchical Complexity (MHC) scale"


def barred_word_hits(text: str) -> list:
    """Start offsets of the words of text that are one of the seven barred words (any case)."""
    return [m.start() for m in _WORD.finditer(text)
            if hashlib.sha256(m.group(0).lower().encode("ascii")).hexdigest() in _BARRED_DIGESTS]


def utc_literals(text: str) -> list:
    """Every string of the form YYYY-MM-DDTHH:MM:SSZ in text, in order."""
    return _UTC.findall(text)


def _records(data):
    if hasattr(data, "seats"):
        return [{"not_pickable_after": s.not_pickable_after} for s in data.seats.values()]
    releases = [r for r in data["calibrations"]["releases"]
                if isinstance(r, dict) and r.get("rows") and "release_no" in r]
    if not releases:
        rows = next(r["rows"] for r in data["calibrations"]["releases"] if isinstance(r, dict) and r.get("rows"))
        return rows
    return max(releases, key=lambda r: r["release_no"])["rows"]


def table_instants_utc(data) -> list:
    """The not_pickable_after instants of the Cal-2027.01 records, converted to UTC here and written with a Z, sorted.
    data is a loaded SeatData or the parsed published table."""
    out = set()
    for rec in _records(data):
        if rec["not_pickable_after"] is not None:
            out.add(datetime.fromisoformat(rec["not_pickable_after"]).astimezone(timezone.utc)
                    .strftime("%Y-%m-%dT%H:%M:%SZ"))
    return sorted(out)


def first_scale_mention_is_full(text: str) -> bool:
    """True when the first "MHC" of text stands inside the full name of the scale, or text has none."""
    first = text.find("MHC")
    if first < 0:
        return True
    full = text.find(_FULL_NAME)
    return full >= 0 and full + _FULL_NAME.index("MHC") == first


def is_canonical_json(text: str) -> bool:
    try:
        return text == json.dumps(json.loads(text), indent=1, ensure_ascii=True, allow_nan=False) + "\n"
    except ValueError:
        return False


def mcpk_sentences(data) -> tuple:
    """The MCpk sentence, the sign sentence and the more-than-one-thing sentence, read from the table's mcpk_note.
    data is a loaded SeatData or the parsed published table."""
    note = data.mcpk_note if hasattr(data, "mcpk_note") else data["calibrations"]["mcpk_note"]
    sentences = [s if s.endswith(".") else s + "." for s in note.split(". ")]
    starts = ("MCpk orders seatable judges", "In the form used here", "This MCpk does not include")
    found = []
    for start in starts:
        hits = [s for s in sentences if s.startswith(start)]
        if len(hits) != 1:
            raise ValueError("the table's mcpk_note does not hold the sentence that starts " + repr(start))
        found.append(hits[0])
    return tuple(found)
