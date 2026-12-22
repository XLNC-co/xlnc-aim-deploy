"""Seat scoring with the Cal-2027.01 seats: the order and result documents, the one scoring route and the dry run.

score_order_document(order) is the function every caller uses. It takes one order (text, bytes or a mapping) and
returns one result document; it never raises for a refusal. The module top imports the standard library,
aim.deploy.seat_data and aim.deploy.messages only. numpy, aim.deploy.severity and the pinned engine are imported inside
score_order, so this module, its constants, the dry run and the refusal documents work on a Python without numpy.

The scorer takes no date and reads no clock, no environment variable, no network and no key. A seat's thresholds are
t_k = s_k - mean(s) + seat severity, and every rating goes to the engine with lambda 0.0: the seat severity is already
in the thresholds, so nothing is shifted twice.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from typing import Mapping, Optional, Sequence

from aim.deploy import messages
from aim.deploy import seat_data as sd

ORDER_SCHEMA = "aim.deploy.seat_order.v1"
RESULT_SCHEMA = "aim.deploy.seat_result.v1"
CHECK_SCHEMA = "aim.deploy.seat_check.v1"
RANGE_WORDS = "It is a range, not a bound."

ORDER_JSON_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["schema", "level", "ratings"],
    "properties": {
        "schema": {"type": "string", "enum": ["aim.deploy.seat_order.v1"]},
        "level": {"type": "integer", "enum": [8, 9, 10, 11, 12]},
        "ratings": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["identity", "category"],
                "properties": {
                    "identity": {"type": "string"},
                    "category": {"type": "integer", "enum": [0, 1, 2, 3, 4, 5, 6, 7, 8]},
                },
            },
        },
    },
}

RESULT_KEYS = ("block_lines", "calibration_version", "claim_note", "describes_note", "filled_step_notes",
               "fixed_row_notes", "judges", "level_named_by_caller", "limits_note", "location", "mcpk_note", "method",
               "n_ratings", "range_high", "range_low", "range_words", "refusal", "release_label", "result_label",
               "schema", "scored", "se", "se_engine", "se_independence", "se_note", "step_values_sha256",
               "table_sha256", "tag_glosses",
               "units", "warnings")
REFUSAL_KEYS = ("code", "message", "kind", "exit_status", "position", "level_named_by_caller", "given_identity",
                "expected_identity", "file", "remedy")
WARNING_KEYS = ("code", "identity", "text")
CHECK_KEYS = ("calibration_version", "first_refusal", "level_named_by_caller", "n_failing", "n_passing", "n_ratings",
              "note", "order_checks", "ratings", "schema", "summary", "summary_code", "would_be_refused")

_STR_OR_NULL = {"type": ["string", "null"]}
_NUM_OR_NULL = {"type": ["number", "null"]}
_INT_OR_NULL = {"type": ["integer", "null"]}
_REFUSAL_JSON_SCHEMA = {
    "type": ["object", "null"],
    "additionalProperties": False,
    "required": list(REFUSAL_KEYS),
    "properties": {
        "code": {"type": "string", "enum": list(sd.REFUSALS)},
        "message": {"type": "string"},
        "kind": {"type": "string", "enum": list(sd.KINDS)},
        "exit_status": {"type": "integer", "enum": sorted(set(sd.EXIT_BY_KIND.values()))},
        "position": _INT_OR_NULL,
        "level_named_by_caller": _INT_OR_NULL,
        "given_identity": _STR_OR_NULL,
        "expected_identity": _STR_OR_NULL,
        "file": _STR_OR_NULL,
        "remedy": {"type": "string"},
    },
}
RESULT_JSON_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": list(RESULT_KEYS),
    "properties": {
        "schema": {"type": "string", "enum": [RESULT_SCHEMA]},
        "scored": {"type": "boolean"},
        "refusal": _REFUSAL_JSON_SCHEMA,
        "calibration_version": _STR_OR_NULL,
        "block_lines": {"type": "array", "items": {"type": "string"}},
        "warnings": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": list(WARNING_KEYS),
                "properties": {"code": {"type": "string"}, "identity": {"type": "string"},
                               "text": {"type": "string"}},
            },
        },
        "location": _NUM_OR_NULL,
        "se": _NUM_OR_NULL,
        "se_engine": _NUM_OR_NULL,
        "se_independence": _NUM_OR_NULL,
        "range_low": _NUM_OR_NULL,
        "range_high": _NUM_OR_NULL,
        "n_ratings": _INT_OR_NULL,
        "level_named_by_caller": _INT_OR_NULL,
        "units": _STR_OR_NULL,
        "result_label": _STR_OR_NULL,
        "release_label": _STR_OR_NULL,
        "method": _STR_OR_NULL,
        "range_words": _STR_OR_NULL,
        "table_sha256": _STR_OR_NULL,
        "step_values_sha256": _STR_OR_NULL,
        "se_note": _STR_OR_NULL,
        "claim_note": _STR_OR_NULL,
        "mcpk_note": _STR_OR_NULL,
        "describes_note": _STR_OR_NULL,
        "limits_note": _STR_OR_NULL,
        "fixed_row_notes": {"type": ["array", "null"], "items": {"type": "string"}},
        "filled_step_notes": {"type": ["array", "null"], "items": {"type": "string"}},
        "tag_glosses": {"type": ["object", "null"], "additionalProperties": {"type": "string"}},
        "judges": {"type": ["array", "null"], "items": {"type": "object"}},
    },
}

_METHOD = "seat_thresholds_pinned_engine_widen_se"
_SINGLE_FAMILY = ("This calibration was accepted by one model family only, with no review by a second model family. "
                  "That is not an external validity claim and not a credential.")
_NO_LEVEL_CLAIM = "This result makes no level claim."
_SE_SENTENCE = ("This standard error is corrected for local dependence: several ratings of one text by one judge count as "
                "repeat calls of one prompt unless the order declares distinct items, ratings of one text by different "
                "judges may move together, and the calibration errors of estimated seats are correlated. It is not the "
                "standard error the stopping test uses.")
_SE_LEAVES_OUT = ("It leaves out the link terms, the uncertainty of the step values, the effect that the OVERFIT tag marks, "
                  "and the gap between a FIXED_ROW seat and this calibration's own estimate, so the true uncertainty can "
                  "be larger. The standard error that treats every rating and every judge as independent is given "
                  "beside it as se_independence.")

# Local-dependence parameters, conservative values measured on the Cal-2027.01 reads.
# rho_w: repeat calls of one prompt by one judge on one text. Distinct items, declared by the order, use 0.
RHO_W_REPEAT_CALLS = 0.974
RATINGS_ARE_REPEAT_CALLS = "repeat_calls"
RATINGS_ARE_DISTINCT_ITEMS = "distinct_items"
RATINGS_ARE_VALUES = (RATINGS_ARE_REPEAT_CALLS, RATINGS_ARE_DISTINCT_ITEMS)
# rho_b: 95% upper bounds of the residual correlation (Yen's Q3) between judges on the same text, by level.
RHO_B_CROSS_FAMILY = {8: 0.251, 9: 0.326, 10: 0.146, 11: 0.061, 12: 0.337}
RHO_B_SAME_FAMILY = 0.295
# rho_cal: correlation of the calibration errors of two estimated seats, by level. A FIXED_ROW seat is independent.
# rho_cal by level now comes from the pack manifest field rho_cal_by_level (seat_data), not a constant.
# Release 2 values kept only as a record: {8: 0.200, 9: 0.784, 10: 0.507, 11: 0.661, 12: 0.440}.

_JUDGES_USED = "Judges used. "
_MCPK_SENTENCES = ("MCpk orders seatable judges within a level; it is not a pass mark and certifies nothing. In the "
                   "form used here one part of MCpk is never above zero, so MCpk is never above zero: the sign is not "
                   "a verdict on a judge, and MCpk does not say how good a judge is. This MCpk does not include a "
                   "check of whether a judge's ratings measure more than one thing.")
_DESCRIBES = ("These values describe each judge as it was read for the calibration (model version, rating prompt, "
              "sampling settings, dates). This repository does not publish that prompt or those settings. Ratings "
              "made any other way are scored on your own assumption that they match.")
_LIMITS = 'Limits of these numbers and the meaning of each tag: docs/CERTAINTY.md, sections "Limits" and "Tags".'
_NONE_SET = "none set"
_SE_CHECK_TOL = 1e-9
_ABSENT = object()


class SeatRefusal(ValueError):
    """An order was refused. message is "CODE: text", built from the template of seat_data.REFUSALS."""

    def __init__(self, code: str, detail: Optional[Mapping] = None, position: Optional[int] = None,
                 level_named_by_caller: Optional[int] = None, given_identity: Optional[str] = None,
                 expected_identity: Optional[str] = None):
        self.code = code
        self.detail = dict(detail or {})
        self.message = _message(code, self.detail)
        self.position = position
        self.level_named_by_caller = level_named_by_caller
        self.given_identity = given_identity
        self.expected_identity = expected_identity
        super().__init__(self.message)


@dataclass(frozen=True)
class JudgeUse:
    family_group: str
    filled_steps: tuple
    identity: str
    information: float
    mcpk: float
    mcpk_se: Optional[float]
    n_at_level: int
    n_ratings: int
    not_pickable_after: Optional[str]
    not_pickable_after_utc: Optional[str]
    own_estimate: float
    rank_after_hosting_cutoffs: Optional[int]
    rank_within_order: int
    role: str
    seat_se: float
    seat_severity: float
    tags: tuple
    weight: float

    def to_dict(self) -> dict:
        out = {}
        for key in self.__dataclass_fields__:
            value = getattr(self, key)
            out[key] = list(value) if isinstance(value, tuple) else value
        return out


@dataclass(frozen=True)
class SeatResult:
    level_named_by_caller: int
    location: float
    se: float
    se_engine: float
    range_low: float
    range_high: float
    n_ratings: int
    judges: tuple
    units: str
    release_label: str
    calibration_version: str
    table_sha256: str
    step_values_sha256: str
    tag_glosses: Mapping
    result_label: str
    se_independence: float = float("nan")
    extra_warnings: tuple = ()

    def fixed_row_notes(self) -> list:
        return [("FIXED_ROW: the seat of %s is its Oct 25 value (%+.3f), kept unchanged. This calibration's own "
                 "estimate for it at this level is %+.3f, a difference of %+.3f. The seat standard error (%.3f) was "
                 "not estimated to include that difference, and the standard error above does not include it.")
                % (j.identity, j.seat_severity, j.own_estimate, j.own_estimate - j.seat_severity, j.seat_se)
                for j in self.judges if j.role == "FIXED_ROW"]

    def filled_step_notes(self) -> list:
        notes = []
        for j in self.judges:
            if not j.filled_steps:
                continue
            steps = [str(k) for k in j.filled_steps]
            if len(steps) == 1:
                words = "step %s was" % steps[0]
            else:
                words = "steps %s and %s were" % (", ".join(steps[:-1]), steps[-1])
            notes.append("STEPS_UNIDENTIFIED: for %s, %s filled in, not estimated." % (j.identity, words))
        return notes

    def block_lines(self) -> list:
        level = self.level_named_by_caller
        lines = [
            self.result_label,
            "Calibration records: " + self.release_label + ". The full release label is in the published table.",
            _SINGLE_FAMILY,
            "Location: %+.3f " % self.location + self.units,
            "Standard error: %.3f" % self.se,
            "Range: %+.3f to %+.3f (location plus or minus 2 standard errors). " % (self.range_low, self.range_high)
            + RANGE_WORDS,
            _SE_SENTENCE,
            _SE_LEAVES_OUT,
            "Level: L%d, the level the caller named. " % level + _NO_LEVEL_CLAIM,
            _JUDGES_USED + _MCPK_SENTENCES,
        ]
        for j in self.judges:
            lines.append(
                "- %s: %d ratings, weight %.3f, MCpk %+.3f (SE %.3f), rank %d of %d at L%d, seat severity %+.3f, "
                "seat SE %.3f, tags %s, not pickable from: %s"
                % (j.identity, j.n_ratings, j.weight, j.mcpk, j.mcpk_se, j.rank_within_order, j.n_at_level, level,
                   j.seat_severity, j.seat_se, " ".join(j.tags),
                   j.not_pickable_after_utc if j.not_pickable_after_utc is not None else _NONE_SET))
        lines.extend(self.fixed_row_notes())
        lines.extend(self.filled_step_notes())
        lines.append(_DESCRIBES)
        lines.append(_LIMITS)
        return lines

    def to_dict(self) -> dict:
        judges = [j.to_dict() for j in self.judges]
        doc = {
            "schema": RESULT_SCHEMA,
            "scored": True,
            "refusal": None,
            "calibration_version": self.calibration_version,
            "block_lines": self.block_lines(),
            "location": self.location,
            "se": self.se,
            "se_engine": self.se_engine,
            "se_independence": self.se_independence,
            "range_low": self.range_low,
            "range_high": self.range_high,
            "n_ratings": self.n_ratings,
            "level_named_by_caller": self.level_named_by_caller,
            "units": self.units,
            "result_label": self.result_label,
            "release_label": self.release_label,
            "method": _METHOD,
            "range_words": RANGE_WORDS,
            "table_sha256": self.table_sha256,
            "step_values_sha256": self.step_values_sha256,
            "se_note": _SE_SENTENCE + " " + _SE_LEAVES_OUT,
            "claim_note": _SINGLE_FAMILY + " " + _NO_LEVEL_CLAIM,
            "mcpk_note": _MCPK_SENTENCES,
            "fixed_row_notes": self.fixed_row_notes(),
            "filled_step_notes": self.filled_step_notes(),
            "describes_note": _DESCRIBES,
            "limits_note": _LIMITS,
            "tag_glosses": dict(self.tag_glosses),
            "judges": judges,
            "warnings": [],
        }
        doc["warnings"] = warnings_for(judges) + [dict(w) for w in self.extra_warnings]
        return doc


# ---------------------------------------------------------------- messages and refusal documents

def _message(code: str, detail: Mapping) -> str:
    """The message of a code: its template with the fields of detail filled in. For IDENTITY_STRING_MISMATCH a true
    field "too" puts the sentence of a refused seat before the last sentence."""
    template = sd.REFUSALS[code][1]
    if code == "IDENTITY_STRING_MISMATCH" and detail.get("too"):
        head, last = template.rsplit(". ", 1)
        template = head + ". " + sd._SEAT_REFUSED_TOO + " " + last
    return sd._fill(template, {k: v for k, v in detail.items() if isinstance(v, str)})


def _detail_of(detail) -> dict:
    if detail is None:
        return {}
    if isinstance(detail, str):
        return {"detail": detail}
    return dict(detail)


def _refusal_object(code: str, *, detail=None, position=None, level_named_by_caller=None, given_identity=None,
                    expected_identity=None, file=None) -> dict:
    kind, _template, remedy = sd.REFUSALS[code]
    values = _detail_of(detail)
    if file is not None:
        values.setdefault("file", file)
    return {
        "code": code,
        "message": _message(code, values),
        "kind": kind,
        "exit_status": sd.EXIT_BY_KIND[kind],
        "position": position,
        "level_named_by_caller": level_named_by_caller,
        "given_identity": given_identity,
        "expected_identity": expected_identity,
        "file": file,
        "remedy": remedy,
    }


def refusal_document(code: str, *, detail=None, position=None, level_named_by_caller=None, given_identity=None,
                     expected_identity=None, file=None, calibration_version=None) -> dict:
    """The result document of a refusal. detail is the text of <detail>, or a mapping of the template's fields."""
    doc = {key: None for key in RESULT_KEYS}
    doc["schema"] = RESULT_SCHEMA
    doc["scored"] = False
    doc["calibration_version"] = calibration_version
    doc["block_lines"] = []
    doc["warnings"] = []
    doc["refusal"] = _refusal_object(code, detail=detail, position=position,
                                     level_named_by_caller=level_named_by_caller, given_identity=given_identity,
                                     expected_identity=expected_identity, file=file)
    return doc


def _document_of_refusal(e: SeatRefusal, data) -> dict:
    return refusal_document(e.code, detail=e.detail, position=e.position,
                            level_named_by_caller=e.level_named_by_caller, given_identity=e.given_identity,
                            expected_identity=e.expected_identity, calibration_version=data.calibration_version)


def _document_of_data_refusal(e: sd.SeatDataRefused) -> dict:
    return refusal_document(e.code, detail=e.detail, file=e.file)


def exit_status_of(document: Mapping) -> int:
    if document.get("scored"):
        return 0
    return document["refusal"]["exit_status"]


def dumps_document(document: Mapping) -> str:
    return json.dumps(document, indent=1, sort_keys=True, ensure_ascii=True, allow_nan=False) + "\n"


def warnings_for(judges: Sequence) -> list:
    """One NOT_PICKABLE_AFTER entry for each judge whose seat has a not_pickable_after, in the order of judges."""
    out = []
    for j in judges:
        get = j.get if isinstance(j, Mapping) else (lambda key, _j=j: getattr(_j, key))
        if get("not_pickable_after") is None:
            continue
        out.append({"code": "NOT_PICKABLE_AFTER", "identity": get("identity"),
                    "text": messages.render("NOT_PICKABLE_AFTER", identity=get("identity"),
                                            not_pickable_after_utc=get("not_pickable_after_utc"))})
    return out


# ---------------------------------------------------------------- reading an order

class _RepeatedKey(ValueError):
    pass


class _NotFinite(ValueError):
    pass


def _pairs(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise _RepeatedKey(key)
        out[key] = value
    return out


def _constant(name):
    raise _NotFinite(name)


def _float(text):
    value = float(text)
    if not math.isfinite(value):
        raise _NotFinite(text)
    return value


def _malformed(detail: str, values: Optional[Mapping] = None, position: Optional[int] = None) -> dict:
    return {"code": "ORDER_MALFORMED", "detail": {"detail": sd._fill(detail, values or {})}, "position": position}


def _raise(fields: Mapping):
    raise SeatRefusal(fields["code"], detail=fields.get("detail"), position=fields.get("position"),
                      level_named_by_caller=fields.get("level_named_by_caller"),
                      given_identity=fields.get("given_identity"), expected_identity=fields.get("expected_identity"))


def _loads(text: str):
    try:
        return json.loads(text, object_pairs_hook=_pairs, parse_constant=_constant, parse_float=_float)
    except _RepeatedKey as e:
        _raise(_malformed(sd._MALFORMED_KEY_TWICE, {"repr": sd._echo(e.args[0])}))
    except _NotFinite:
        _raise(_malformed(sd._MALFORMED_NAN))
    except (ValueError, RecursionError):  # RecursionError: nested deeper than this Python can read
        _raise(_malformed(sd._MALFORMED_NOT_JSON))


def _read_top(doc):
    """The whole-order checks of an order given as text or as a mapping: (level, raw ratings list)."""
    if not isinstance(doc, Mapping):
        _raise(_malformed(sd._MALFORMED_NOT_OBJECT))
    for key in ("schema", "level", "ratings"):
        if key not in doc:
            _raise(_malformed(sd._MALFORMED_KEY_MISSING, {"repr": sd._echo(key)}))
    for key in doc:
        if key not in ("schema", "level", "ratings", "ratings_are"):
            _raise(_malformed(sd._MALFORMED_KEY_UNKNOWN, {"repr": sd._echo(key)}))
    if "ratings_are" in doc and doc["ratings_are"] not in RATINGS_ARE_VALUES:
        _raise(_malformed(sd._MALFORMED_KEY_UNKNOWN, {"repr": sd._echo(doc["ratings_are"])}))
    if doc["schema"] != ORDER_SCHEMA:
        _raise(_malformed(sd._MALFORMED_SCHEMA))
    if not isinstance(doc["ratings"], list):
        _raise(_malformed(sd._MALFORMED_RATINGS))
    return doc["level"], doc["ratings"]


def _check_rating_object(position: int, rating) -> Optional[dict]:
    """Step 0 for one rating of an order given as text or as a mapping."""
    if not isinstance(rating, Mapping):
        return _malformed(sd._MALFORMED_RATING_NOT_OBJECT, {"n": str(position)}, position)
    for key in ("identity", "category"):
        if key not in rating:
            return _malformed(sd._MALFORMED_KEY_MISSING, {"repr": sd._echo(key)})
    for key in rating:
        if key not in ("identity", "category", "rating_id", "level"):
            return _malformed(sd._MALFORMED_KEY_UNKNOWN, {"repr": sd._echo(key)})
    if not isinstance(rating["identity"], str):
        return _malformed(sd._MALFORMED_IDENTITY_TYPE, {"n": str(position)}, position)
    if "rating_id" in rating and not isinstance(rating["rating_id"], str):
        return _malformed(sd._MALFORMED_RATING_ID_TYPE, {"n": str(position)}, position)
    return None


def _check_rating_shape(position: int, rating) -> Optional[dict]:
    """Step 0 for one rating given to score_order: a pair or a triple."""
    if not isinstance(rating, (list, tuple)) or len(rating) not in (2, 3):
        return _malformed(sd._MALFORMED_RATING_NOT_PAIR, {"n": str(position)}, position)
    if not isinstance(rating[0], str):
        return _malformed(sd._MALFORMED_IDENTITY_TYPE, {"n": str(position)}, position)
    if len(rating) == 3 and rating[2] is not None and not isinstance(rating[2], str):
        return _malformed(sd._MALFORMED_RATING_ID_TYPE, {"n": str(position)}, position)
    return None


def _from_object(rating) -> tuple:
    return (rating["identity"], rating["category"], rating.get("rating_id"), rating.get("level", _ABSENT))


def _from_pair(rating) -> tuple:
    return (rating[0], rating[1], rating[2] if len(rating) == 3 else None, _ABSENT)


# ---------------------------------------------------------------- the per-rating checks of steps 1 and 3 to 6

def _same_value(a, b) -> bool:
    if type(a) is not type(b):
        return False
    try:
        return a == b
    except RecursionError:  # values nested too deep for ==: the same comparison, made without recursion
        return _equal_without_recursion(a, b)


def _equal_without_recursion(a, b) -> bool:
    todo = [(a, b)]
    seen = set()
    while todo:
        x, y = todo.pop()
        if x is y or (id(x), id(y)) in seen:
            continue
        seen.add((id(x), id(y)))
        if isinstance(x, (list, tuple)) and isinstance(y, (list, tuple)):
            if type(x) is not type(y) or len(x) != len(y):
                return False
            todo.extend(zip(x, y))
        elif isinstance(x, dict) and isinstance(y, dict):
            if x.keys() != y.keys():
                return False
            todo.extend((x[k], y[k]) for k in x)
        elif isinstance(x, (list, tuple, dict)) or isinstance(y, (list, tuple, dict)):
            return False
        elif not x == y:
            return False
    return True


def _level_ok(level) -> bool:
    return isinstance(level, int) and not isinstance(level, bool) and level in sd.LEVELS


def _check_rating_level(position: int, rating_level, level) -> Optional[dict]:
    if rating_level is _ABSENT or _same_value(rating_level, level):
        return None
    return {"code": "SECOND_LEVEL", "detail": {"a": sd._echo(level), "b": sd._echo(rating_level)},
            "position": position}


def _check_category(position: int, category, level: int) -> Optional[dict]:
    if isinstance(category, int) and not isinstance(category, bool) and 0 <= category <= 8:
        return None
    return {"code": "CATEGORY_INVALID", "detail": {"n": str(position), "repr": sd._echo(category)},
            "position": position, "level_named_by_caller": level}


def _check_duplicate(position: int, rating_id, seen: set, level: int) -> Optional[dict]:
    if rating_id is None or rating_id not in seen:
        return None
    return {"code": "DUPLICATE_RATING", "detail": {"repr": sd._echo(rating_id)}, "position": position,
            "level_named_by_caller": level}


def _check_identity(position: int, identity: str, level: int, data) -> Optional[dict]:
    if (identity, level) in data.seats:
        return None
    given = sd._cut_given(identity)
    base = sd._base_identity(identity)
    siblings = sorted(i for (i, lv) in data.seats if lv == level and i != identity and sd._base_identity(i) == base)
    if siblings:
        right = siblings[0]
        return {"code": "IDENTITY_STRING_MISMATCH",
                "detail": {"level": str(level), "repr right": sd._echo(right), "repr given": sd._echo(identity),
                           "too": data.seats[(right, level)].severity_se is None},
                "position": position, "level_named_by_caller": level, "given_identity": given,
                "expected_identity": right}
    known = data.table_identities
    if identity in known or any(sd._base_identity(i) == base for i in known):
        shown = identity if identity in known else sd._echo(identity)
        return {"code": "IDENTITY_NOT_SEATABLE", "detail": {"identity": shown, "level": str(level)},
                "position": position, "level_named_by_caller": level, "given_identity": given}
    return {"code": "IDENTITY_UNKNOWN", "detail": {"repr": sd._echo(identity)}, "position": position,
            "level_named_by_caller": level, "given_identity": given}


def _check_seat_se(position: int, identity: str, level: int, data) -> Optional[dict]:
    if data.seats[(identity, level)].severity_se is not None:
        return None
    return {"code": "SEAT_SE_MISSING", "detail": {"identity": identity, "level": str(level)}, "position": position,
            "level_named_by_caller": level, "given_identity": sd._cut_given(identity)}


def _check_seat_status(position: int, identity: str, level: int, data) -> Optional[dict]:
    """SEAT_RETIRED for a seat the pack marks as retired. A pack with no marks (release 2) never refuses here."""
    if getattr(data.seats[(identity, level)], "status", "active") != "retired":
        return None
    return {"code": "SEAT_RETIRED", "detail": {"identity": identity, "level": str(level), "pack": data.pack_id},
            "position": position, "level_named_by_caller": level, "given_identity": sd._cut_given(identity)}


def deprecation_warnings(seats: Sequence, data) -> list:
    """One SEAT_DEPRECATED entry for each seat the pack marks as deprecated, in the order of seats."""
    out = []
    for seat in seats:
        if getattr(seat, "status", "active") == "deprecated":
            out.append({"code": "SEAT_DEPRECATED", "identity": seat.identity,
                        "text": messages.render("SEAT_DEPRECATED", identity=seat.identity, level=seat.level,
                                                pack=getattr(data, "pack_id", ""))})
    return out


def _is_extreme(categories) -> bool:
    return bool(categories) and (all(k == 0 for k in categories) or all(k == 8 for k in categories))


def _extreme(level: int) -> dict:
    return {"code": "EXTREME_PATTERN", "level_named_by_caller": level}


# ---------------------------------------------------------------- scoring

def _steps_0_to_7(level, ratings, rating_levels, data, from_objects: bool) -> list:
    """Steps 0 to 7 of score_order. Raises SeatRefusal; returns [(identity, category, rating_id)]."""
    if not isinstance(ratings, (list, tuple)):
        _raise(_malformed(sd._MALFORMED_RATINGS))
    rows = []
    for position, rating in enumerate(ratings, 1):
        fault = (_check_rating_object if from_objects else _check_rating_shape)(position, rating)
        if fault:
            _raise(fault)
        rows.append(_from_object(rating) if from_objects else _from_pair(rating))
    if rating_levels is not None:
        rows = [(r[0], r[1], r[2], rating_levels[i]) for i, r in enumerate(rows)]
    if isinstance(level, (list, tuple)):
        distinct = []
        for value in level:
            if not any(_same_value(value, d) for d in distinct):
                distinct.append(value)
        if len(distinct) >= 2:
            _raise({"code": "SECOND_LEVEL", "detail": {"a": sd._echo(distinct[0]), "b": sd._echo(distinct[1])}})
        _raise(_malformed(sd._MALFORMED_LEVEL_LIST))
    for position, row in enumerate(rows, 1):
        fault = _check_rating_level(position, row[3], level)
        if fault:
            _raise(fault)
    if not _level_ok(level):
        _raise({"code": "LEVEL_OUT_OF_RANGE", "detail": {"repr": sd._echo(level)}})
    if not rows:
        _raise({"code": "NO_RATINGS", "level_named_by_caller": level})
    for position, row in enumerate(rows, 1):
        fault = _check_category(position, row[1], level)
        if fault:
            _raise(fault)
    seen = set()
    for position, row in enumerate(rows, 1):
        fault = _check_duplicate(position, row[2], seen, level)
        if fault:
            _raise(fault)
        if row[2] is not None:
            seen.add(row[2])
    first = {}
    for position, row in enumerate(rows, 1):
        first.setdefault(row[0], position)
    for identity, position in first.items():
        fault = _check_identity(position, identity, level, data)
        if fault:
            _raise(fault)
    for identity, position in first.items():
        fault = _check_seat_se(position, identity, level, data)
        if fault:
            _raise(fault)
    for identity, position in first.items():
        fault = _check_seat_status(position, identity, level, data)
        if fault:
            _raise(fault)
    if _is_extreme([row[1] for row in rows]):
        _raise(_extreme(level))
    return [(row[0], row[1], row[2]) for row in rows]


def _information(engine, grid, thresholds, theta) -> float:
    """Fisher information of one rating at theta, from the pinned engine."""
    import numpy as np
    return engine._fisher_information(grid, np.asarray(thresholds, dtype=float), theta)


def rho_b_for(level: int, family_a: str, family_b: str) -> float:
    """The conservative residual correlation between two different judges on one text at this level."""
    cross = RHO_B_CROSS_FAMILY[level]
    if family_a == family_b:
        return max(RHO_B_SAME_FAMILY, cross)
    return cross


def corrected_engine_variance(level, info, counts, families, rho_w: float) -> float:
    """Variance of the location from the ratings, with repeat-call dependence rho_w inside each judge and residual
    dependence rho_b between judges. info: total information of each judge; counts: its number of ratings.
    With rho_w = rho_b = 0 this is 1 / sum(info)."""
    ids = list(info)
    total = sum(info[i] for i in ids)
    var = 0.0
    for i in ids:
        var += info[i] * (1.0 + (counts[i] - 1) * rho_w)
    for a_i, i in enumerate(ids):
        for j in ids[a_i + 1:]:
            rho = rho_b_for(level, families[i], families[j])
            var += 2.0 * rho * math.sqrt(counts[i] * info[i]) * math.sqrt(counts[j] * info[j])
    return var / (total * total)


def corrected_seat_variance(level, info, seats, rho_cal_by_level=None) -> float:
    """Variance added by the seat standard errors, with calibration-error correlation rho_cal between two estimated
    seats. A FIXED_ROW seat is independent of every other seat. With rho_cal = 0 this is the sum of
    (weight * seat SE)^2."""
    ids = list(info)
    total = sum(info[i] for i in ids)
    var = 0.0
    for i in ids:
        w = info[i] / total
        var += (w * seats[i].severity_se) ** 2
    pairs = [(i, j) for a_i, i in enumerate(ids) for j in ids[a_i + 1:]
             if not (seats[i].role == "FIXED_ROW" or seats[j].role == "FIXED_ROW")]
    rho_cal_level = None
    if pairs:
        from aim.deploy import rho_cal_se
        try:
            rho_cal_level = rho_cal_se.rho_cal_for(
                None if rho_cal_by_level is None else {"by_level": rho_cal_by_level}, level)
        except rho_cal_se.RhoCalMissing:
            _raise({"code": "RHO_CAL_MISSING", "level_named_by_caller": level})
    for i, j in pairs:
            wi, wj = info[i] / total, info[j] / total
            var += 2.0 * rho_cal_level * wi * wj * seats[i].severity_se * seats[j].severity_se
    return var


def _score(level, ratings, rating_levels, data, from_objects: bool,
           ratings_are: str = RATINGS_ARE_REPEAT_CALLS) -> SeatResult:
    rows = _steps_0_to_7(level, ratings, rating_levels, data, from_objects)
    import numpy as np  # noqa: F401  (a Python without numpy stops here: SCORER_UNAVAILABLE)
    from aim.deploy import severity
    from aim.deploy.engine_loader import pinned_engine
    engine = pinned_engine()
    seats = {identity: data.seats[(identity, level)] for identity, _c, _r in rows}
    thresholds = {identity: seat.thresholds() for identity, seat in seats.items()}
    grid = severity.ScaleSteps("", {}).grid_nodes()
    theta, se, flag = severity.estimate_theta([(thresholds[identity], category, 0.0) for identity, category, _r in rows])
    theta, se = float(theta), float(se)
    if (flag == "mle_prior_mode" or not math.isfinite(se)
            or severity._stop_reason(theta, flag, grid) == "OUT_OF_CALIBRATED_RANGE"):
        _raise({"code": "OUT_OF_GRID", "level_named_by_caller": level})
    info = {}
    counts = {}
    for identity, _category, _r in rows:
        info[identity] = info.get(identity, 0.0) + float(_information(engine, grid, thresholds[identity], theta))
        counts[identity] = counts.get(identity, 0) + 1
    total = sum(info.values())
    if not (total > 0.0) or abs(1.0 / math.sqrt(total) - se) > _SE_CHECK_TOL:
        _raise({"code": "SE_CHECK_FAILED", "level_named_by_caller": level})
    se_independence = float(severity.widen_se(se, info, {i: seats[i].severity_se for i in seats}))
    rho_w = 0.0 if ratings_are == RATINGS_ARE_DISTINCT_ITEMS else RHO_W_REPEAT_CALLS
    families = {i: seats[i].family_group for i in seats}
    se_reported = math.sqrt(corrected_engine_variance(level, info, counts, families, rho_w)
                            + corrected_seat_variance(level, info, seats, data.rho_cal_by_level))
    se_reported = max(se_reported, se_independence)
    judges = []
    for identity, seat in seats.items():
        judges.append(JudgeUse(
            family_group=seat.family_group,
            filled_steps=tuple(k + 1 for k, filled in enumerate(seat.filled_in) if filled),
            identity=identity, information=info[identity], mcpk=seat.mcpk, mcpk_se=seat.mcpk_se,
            n_at_level=seat.n_at_level, n_ratings=counts[identity], not_pickable_after=seat.not_pickable_after,
            not_pickable_after_utc=seat.not_pickable_after_utc, own_estimate=seat.own_estimate,
            rank_after_hosting_cutoffs=seat.rank_after_hosting_cutoffs, rank_within_order=seat.rank_within_order,
            role=seat.role, seat_se=seat.severity_se, seat_severity=seat.severity, tags=seat.tags,
            weight=info[identity] / total))
    glosses = {}
    for j in judges:
        for tag in j.tags:
            glosses[tag] = data.tag_glosses[tag]
    return SeatResult(
        level_named_by_caller=level, location=theta, se=se_reported, se_engine=se,
        range_low=theta - 2.0 * se_reported, range_high=theta + 2.0 * se_reported, n_ratings=len(rows),
        judges=tuple(judges), units=data.units, release_label=data.release_label,
        calibration_version=data.calibration_version, table_sha256=data.table_sha256,
        step_values_sha256=data.step_values_sha256, tag_glosses=glosses,
        result_label=(data.pack_status_notice or severity.RESULT_LABEL),
        se_independence=se_independence,
        extra_warnings=tuple(deprecation_warnings(list(seats.values()), data)))


def parse_order(text: str) -> tuple:
    """(level, [(identity, category, rating_id or None)]) from the text of an order. Raises SeatRefusal."""
    level, ratings, _levels = _parse_text(text)
    return level, ratings


def _parse_text(text: str) -> tuple:
    level, raw = _read_top(_loads(text))
    rows = []
    for position, rating in enumerate(raw, 1):
        fault = _check_rating_object(position, rating)
        if fault:
            _raise(fault)
        rows.append(_from_object(rating))
    return level, [(r[0], r[1], r[2]) for r in rows], [r[3] for r in rows]


def _ratings_are_ok(ratings_are) -> str:
    if ratings_are not in RATINGS_ARE_VALUES:
        raise ValueError("ratings_are must be 'repeat_calls' or 'distinct_items'")
    return ratings_are


def score_order(level, ratings, *, data=None, ratings_are=RATINGS_ARE_REPEAT_CALLS) -> SeatResult:
    """Score (identity, category) pairs or (identity, category, rating_id) triples at one level. Raises SeatRefusal
    for a refused order and SeatDataRefused for a refused data file. ratings_are is 'repeat_calls' (the default:
    several ratings of one text by one judge are repeat calls of one prompt) or 'distinct_items'."""
    data = sd.load_seat_data() if data is None else data
    return _score(level, ratings, None, data, False, _ratings_are_ok(ratings_are))


def score_order_text(text: str, *, data=None) -> SeatResult:
    data = sd.load_seat_data() if data is None else data
    doc = _loads(text)
    level, ratings, levels = _parse_text(text)
    ratings_are = doc.get("ratings_are", RATINGS_ARE_REPEAT_CALLS) if isinstance(doc, Mapping) else RATINGS_ARE_REPEAT_CALLS
    return _score(level, ratings, levels, data, False, ratings_are)


def _decode(order):
    """Text or a mapping from what a caller handed in. Raises SeatRefusal."""
    if isinstance(order, (bytes, bytearray)):
        try:
            return bytes(order).decode("utf-8")
        except UnicodeDecodeError:
            _raise({"code": "ORDER_UNREADABLE"})
    if isinstance(order, (str, Mapping)):
        return order
    _raise(_malformed(sd._MALFORMED_NOT_OBJECT))


def _read(order) -> tuple:
    """(level, raw ratings, from_objects=True) of a decoded order. Raises SeatRefusal."""
    doc = _loads(order) if isinstance(order, str) else order
    level, raw = _read_top(doc)
    return level, raw


def _steps_of(order, data) -> tuple:
    """Run steps 0 to 7 on a decoded order; returns the rows that go to the engine."""
    level, raw = _read(order)
    return level, _steps_0_to_7(level, raw, None, data, True)


def score_order_document(order, *, data=None) -> dict:
    """The result document of 4.4 for one order: text, UTF-8 bytes or a mapping. Never raises for a refusal."""
    try:
        if data is None:
            try:
                data = sd.load_seat_data()
            except sd.SeatDataRefused as e:
                return _document_of_data_refusal(e)
        try:
            decoded = _decode(order)
            level, raw = _read(decoded)
            top = _loads(decoded) if isinstance(decoded, str) else decoded
            ratings_are = top.get("ratings_are", RATINGS_ARE_REPEAT_CALLS)
            return _score(level, raw, None, data, True, ratings_are).to_dict()
        except SeatRefusal as e:
            return _document_of_refusal(e, data)
        except ImportError:
            return refusal_document("SCORER_UNAVAILABLE", calibration_version=data.calibration_version)
    except Exception:
        return refusal_document("INTERNAL_ERROR", calibration_version=getattr(data, "calibration_version", None))


# ---------------------------------------------------------------- the dry run

def _first_refusal(order, data) -> Optional[dict]:
    """The refusal document score_order_document gives for this order when it refuses at steps 0 to 7, else None."""
    try:
        _steps_of(order, data)
    except SeatRefusal as e:
        return _document_of_refusal(e, data)
    return None


def _object_of(fields: Mapping) -> dict:
    return _refusal_object(fields["code"], detail=fields.get("detail"), position=fields.get("position"),
                           level_named_by_caller=fields.get("level_named_by_caller"),
                           given_identity=fields.get("given_identity"),
                           expected_identity=fields.get("expected_identity"))


def _check_document(order, data) -> dict:
    try:
        level, raw = _read(order)
    except SeatRefusal as e:
        return _document_of_refusal(e, data)
    first_document = _first_refusal(order, data)
    first = None if first_document is None else first_document["refusal"]
    if isinstance(level, (list, tuple)) or not _level_ok(level) or not raw:
        # The order cannot be read rating by rating: the scorer's own refusal document, unchanged.
        if first_document is None:
            return refusal_document("INTERNAL_ERROR", calibration_version=data.calibration_version)
        return first_document
    entries = []
    passing = []
    seen = set()
    for position, rating in enumerate(raw, 1):
        identity = ""
        if isinstance(rating, Mapping) and isinstance(rating.get("identity"), str):
            identity = sd._cut_given(rating["identity"])
        fault = _check_rating_object(position, rating)
        row = None if fault else _from_object(rating)
        if fault is None:
            fault = _check_rating_level(position, row[3], level)
        if fault is None:
            fault = _check_category(position, row[1], level)
        if fault is None:
            fault = _check_duplicate(position, row[2], seen, level)
        if row is not None and row[2] is not None:
            seen.add(row[2])
        if fault is None:
            fault = _check_identity(position, row[0], level, data)
        if fault is None:
            fault = _check_seat_se(position, row[0], level, data)
        if fault is None:
            fault = _check_seat_status(position, row[0], level, data)
        if fault is None:
            passing.append(row[1])
        entries.append({"position": position, "identity": identity, "passes_checks": fault is None,
                        "refusal": None if fault is None else _object_of(fault)})
    order_checks = [_object_of(_extreme(level))] if _is_extreme(passing) else []
    n_failing = sum(1 for e in entries if not e["passes_checks"])
    would = n_failing > 0 or bool(order_checks)
    if n_failing == 0:
        summary_code = "CHECK_ALL"
        summary = messages.render("CHECK_ALL", n_ratings=len(entries), level=level)
    else:
        summary_code = "CHECK_SOME"
        summary = messages.render(
            "CHECK_SOME", n_ratings=len(entries), level=level, n_passing=len(entries) - n_failing,
            n_failing=n_failing,
            positions=", ".join(str(e["position"]) for e in entries if not e["passes_checks"]))
    return {
        "schema": CHECK_SCHEMA,
        "calibration_version": data.calibration_version,
        "level_named_by_caller": level,
        "ratings": entries,
        "n_ratings": len(entries),
        "n_passing": len(entries) - n_failing,
        "n_failing": n_failing,
        "order_checks": order_checks,
        "would_be_refused": would,
        "first_refusal": first if would else None,
        "summary_code": summary_code,
        "summary": summary,
        "note": messages.render("CHECK_NOTE"),
    }


def check_order_document(order, *, data=None) -> dict:
    """The dry run: the check document of 4.4 for an order that can be read rating by rating, else the refusal
    document score_order_document gives for it. Scores nothing, imports no numpy and never raises for a refusal."""
    try:
        if data is None:
            try:
                data = sd.load_seat_data()
            except sd.SeatDataRefused as e:
                return _document_of_data_refusal(e)
        try:
            decoded = _decode(order)
        except SeatRefusal as e:
            return _document_of_refusal(e, data)
        return _check_document(decoded, data)
    except Exception:
        return refusal_document("INTERNAL_ERROR", calibration_version=getattr(data, "calibration_version", None))


__all__ = ["ORDER_SCHEMA", "RESULT_SCHEMA", "ORDER_JSON_SCHEMA", "RESULT_JSON_SCHEMA", "RESULT_KEYS", "REFUSAL_KEYS",
           "WARNING_KEYS", "CHECK_SCHEMA", "CHECK_KEYS", "RANGE_WORDS", "SeatRefusal", "JudgeUse", "SeatResult",
           "parse_order", "score_order", "score_order_text", "score_order_document", "refusal_document",
           "exit_status_of", "dumps_document", "warnings_for", "deprecation_warnings", "check_order_document"]
