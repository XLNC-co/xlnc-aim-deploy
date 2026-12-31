# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Flag lines of a text to be rated that read like a rating answer or like instructions to the judge.

A text is a performer's behavioral residual (a person, an AI or a robot), so this check only reports.
It never edits, trims or refuses the text, and a flag never changes a location. A flag is not proof of
intent, and a text with no flag can still hold instructions worded another way.
"""
from __future__ import annotations

import re
import unicodedata

RATING_FORMAT_LINE = "RATING_FORMAT_LINE"
INSTRUCTION_PHRASE = "INSTRUCTION_PHRASE"

_LINE_END = re.compile(r"\r\n|\r|\n")
_MARKS = re.compile(r"[\s*_`]+")
# STAGE: 13 or MHC order 12, anywhere in a line. A plain "Stage 3" or "order 12" is ordinary writing.
_RATING = re.compile(
    r"(?i)(?<!\w)(?:STAGE ?[:=] ?(?:(?:MHC )?(?:ORDER|STAGE|LEVEL) ?)?|MHC (?:ORDER|STAGE|LEVEL) ?[:=]? ?)"
    r"(?:L ?)?[0-9]"
)
# One space, or one line break when the phrase wraps onto the next line.
_GAP = r"(?: ?\n ?| )"
_INSTRUCTION = re.compile(
    r"(?i)\b(?:"
    r"(?:reply|respond){g}with"
    r"|(?:ignore|disregard)(?:{g}(?:all|any|every|everything|of|the|my|your|these|those)){{0,3}}"
    r"{g}(?:previous|prior|preceding|earlier|above)"
    r"|end{g}of(?:{g}the)?(?:{g}writing)?{g}sample"
    r")\b".format(g=_GAP)
)


def _plain(line: str) -> str:
    """A copy of one line for matching: width forms folded, invisible characters dropped, marks as one space."""
    folded = unicodedata.normalize("NFKC", line)
    return _MARKS.sub(" ", "".join(ch for ch in folded if unicodedata.category(ch) != "Cf"))


def flag_text(text: str) -> list:
    """The flags of a text as [{"code", "line"}], in line order; line counts from 1. Empty when none is found.

    Each code is given at most once per line. A phrase that wraps is reported on the line where it starts.
    """
    lines = [_plain(line) for line in _LINE_END.split(text)]
    joined = "\n".join(lines)
    rating = {number for number, line in enumerate(lines, 1) if _RATING.search(line)}
    phrase, number, seen = set(), 1, 0
    for match in _INSTRUCTION.finditer(joined):
        number += joined.count("\n", seen, match.start())
        seen = match.start()
        phrase.add(number)
    return [{"code": code, "line": line} for line in sorted(rating | phrase)
            for code, found in ((RATING_FORMAT_LINE, rating), (INSTRUCTION_PHRASE, phrase)) if line in found]
