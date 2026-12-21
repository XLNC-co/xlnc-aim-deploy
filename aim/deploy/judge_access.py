"""Rows, lists and reach beside the picker.

One question for one level at one instant: which judges would the keys a user has reach, from the lists or saved
listings the user gives? Nothing is called, nothing is scored and no key value is read. A key counts as present when
a variable of its name is set; nothing else about it is looked at. Reach comes only from the rows a user writes: no
list ships, and no default says that a key reaches a judge.

The seating is the unchanged code of aim/deploy/pool_picker.py, pool_pack.py and pool_wiring.py, after the pack check
of aim/deploy/seat_pack_check.py. Those modules need numpy, so they are imported inside the functions that call them;
the rest of this module runs on any Python.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, Mapping, Optional, Sequence

from aim.deploy import messages

ROWS_SCHEMA = "aim.deploy.judge_access_rows.v1"
REACH_SCHEMA = "aim.deploy.judge_access.v1"
MAX_ROWS = 6
MAX_JUDGES = 200
REACH_KEYS = ("as_of_utc", "calibration_version", "judges", "level", "lines", "mcpk_note", "n_reached", "rows",
              "schema", "used_first")
ROW_KEYS = ("row", "name", "key_variable", "key_set", "list_form", "n_listed", "n_unknown", "n_reached", "warning",
            "code", "text")
JUDGE_KEYS = ("identity", "rank_within_order", "reached", "row", "reason", "not_pickable_after_utc", "code", "text")
LINE_KEYS = ("code", "text", "warning")
RELEASE_1_KEY_NAME = "VENICE_API_KEY"

# The fixed details of a refused rows file. A row is named by its number only; no value of the file is repeated.
ROWS_UNREADABLE = "the rows file could not be read"
ROWS_NOT_JSON = "the rows file is not JSON"
ROWS_NOT_OBJECT = "the rows file is not a JSON object"
ROWS_SCHEMA_WRONG = "schema is not " + ROWS_SCHEMA
ROWS_NOT_LIST = "rows is not a list"
ROWS_TOO_MANY = "there are more than %d rows" % MAX_ROWS
ROW_NOT_OBJECT = "row {row} is not an object"
ROW_NO_NAME = "row {row} has no name"
ROW_NAME_NOT_ALLOWED = "the name of row {row} is not allowed"
ROW_NAME_TWICE = "the name of row {row} is used twice"
ROW_VARIABLE_NOT_ALLOWED = "the key_variable of row {row} is not an allowed variable name"
ROW_BOTH_LISTS = "row {row} has both judges and listing"
ROW_JUDGES_NOT_STRINGS = "the judges of row {row} is not a list of strings"
ROW_LISTING_UNREADABLE = "the listing of row {row} could not be read"
ROW_OTHER_KEY = "row {row} has a key it may not have"
ROWS_DETAILS = (ROWS_UNREADABLE, ROWS_NOT_JSON, ROWS_NOT_OBJECT, ROWS_SCHEMA_WRONG, ROWS_NOT_LIST, ROWS_TOO_MANY,
                ROW_NOT_OBJECT, ROW_NO_NAME, ROW_NAME_NOT_ALLOWED, ROW_NAME_TWICE, ROW_VARIABLE_NOT_ALLOWED,
                ROW_BOTH_LISTS, ROW_JUDGES_NOT_STRINGS, ROW_LISTING_UNREADABLE, ROW_OTHER_KEY)

# What the picker's listed input says for a model id that no row with a key set lists once. It is never printed.
NOT_LISTED_REASON = "no row whose key is set lists this model id exactly once"

_ROW_FIELDS = frozenset(("name", "key_variable", "judges", "listing"))
_NAME = re.compile(r"[A-Za-z0-9 ._-]{1,40}")
_AIM_KEY_NAME = re.compile(r"AIM_[A-Z0-9]+(?:_[A-Z0-9]+)*_API_KEY")
_BLOCKED_ENDINGS = ("_KEY", "_TOKEN", "_SECRET", "_PASSWORD")
_DATE_SUFFIX = re.compile(r"@\d{4}-\d{2}-\d{2}$")


class RowsRefused(ValueError):
    """A rows file that cannot be used. detail is one of the fixed details, with a row named by its number only."""

    def __init__(self, template: str, row: Optional[int] = None) -> None:
        self.detail = template.format(row=row)
        super().__init__(self.detail)


@dataclass(frozen=True)
class Row:
    """One row of a rows file as parse_rows reads it. list_form is "judges", "listing" or "none"."""
    number: int
    name: str
    key_variable: str
    list_form: str
    judges: tuple = ()
    listing: Optional[str] = None
    listing_ids: tuple = ()


def is_key_name(name: str) -> bool:
    """True for the variable name release 1 uses and for a name of the form AIM_<NAME>_API_KEY."""
    return isinstance(name, str) and (name == RELEASE_1_KEY_NAME or _AIM_KEY_NAME.fullmatch(name) is not None)


def _listing_ids(path: Path) -> Optional[tuple]:
    """The ids of a saved listing, or None when the file is not one: UTF-8 text that is one JSON object whose "data"
    is a list of objects, each with a string "id". Other keys are allowed and the list may be empty."""
    try:
        doc = json.loads(Path(path).read_bytes().decode("utf-8"))
    except (OSError, ValueError, RecursionError):
        return None
    if not isinstance(doc, dict) or not isinstance(doc.get("data"), list):
        return None
    if not all(isinstance(entry, dict) and isinstance(entry.get("id"), str) for entry in doc["data"]):
        return None
    return tuple(entry["id"] for entry in doc["data"])


def _parse_row(number: int, row, names: set, folder: Path) -> Row:
    if not isinstance(row, dict):
        raise RowsRefused(ROW_NOT_OBJECT, number)
    if set(row) - _ROW_FIELDS:
        raise RowsRefused(ROW_OTHER_KEY, number)
    if "name" not in row:
        raise RowsRefused(ROW_NO_NAME, number)
    name = row["name"]
    if not isinstance(name, str) or _NAME.fullmatch(name) is None:
        raise RowsRefused(ROW_NAME_NOT_ALLOWED, number)
    if name in names:
        raise RowsRefused(ROW_NAME_TWICE, number)
    names.add(name)
    variable = row.get("key_variable")
    if not is_key_name(variable):
        raise RowsRefused(ROW_VARIABLE_NOT_ALLOWED, number)
    if "judges" in row and "listing" in row:
        raise RowsRefused(ROW_BOTH_LISTS, number)
    if "judges" in row:
        judges = row["judges"]
        if not isinstance(judges, list) or len(judges) > MAX_JUDGES or not all(isinstance(j, str) for j in judges):
            raise RowsRefused(ROW_JUDGES_NOT_STRINGS, number)
        return Row(number, name, variable, "judges", judges=tuple(judges))
    if "listing" in row:
        given = row["listing"]
        path = folder / given if isinstance(given, str) and given else None
        ids = _listing_ids(path) if path is not None else None
        if ids is None:
            raise RowsRefused(ROW_LISTING_UNREADABLE, number)
        return Row(number, name, variable, "listing", listing=str(path), listing_ids=ids)
    return Row(number, name, variable, "none")


def parse_rows(text: str, *, folder: Path) -> tuple:
    """The rows of a rows file, in order. A relative listing path is taken from folder. Raises RowsRefused."""
    try:
        doc = json.loads(text)
    except (ValueError, RecursionError):
        raise RowsRefused(ROWS_NOT_JSON) from None
    if not isinstance(doc, dict):
        raise RowsRefused(ROWS_NOT_OBJECT)
    if set(doc) - {"schema", "rows"} or doc.get("schema") != ROWS_SCHEMA:
        raise RowsRefused(ROWS_SCHEMA_WRONG)
    if not isinstance(doc.get("rows"), list):
        raise RowsRefused(ROWS_NOT_LIST)
    if len(doc["rows"]) > MAX_ROWS:
        raise RowsRefused(ROWS_TOO_MANY)
    names: set = set()
    return tuple(_parse_row(number, row, names, Path(folder)) for number, row in enumerate(doc["rows"], start=1))


def key_presence(rows: Sequence, environ: Mapping) -> tuple:
    """One bool for each row: whether a variable of the row's name is set. Only the names of environ are looked at;
    no value is looked up, so none is held."""
    names = frozenset(name for name in environ)
    return tuple(row.key_variable in names for row in rows)


def _blocked(name) -> bool:
    return not isinstance(name, str) or is_key_name(name) or name.upper().endswith(_BLOCKED_ENDINGS)


def child_environment(environ: Mapping) -> dict:
    """A copy of environ for a child process that holds no key variable: a name that is_key_name accepts, or that
    ends in _KEY, _TOKEN, _SECRET or _PASSWORD in any case, is left out, and its value is never looked up."""
    return {name: environ[name] for name in environ if not _blocked(name)}


def _model_id(identity: str) -> str:
    return _DATE_SUFFIX.sub("", identity)


def _row_lists(rows: Sequence, data) -> list:
    """For each row, a function of a model id that is true when the row lists that model id exactly once, and the
    number of entries of the row that name no identity and no model id of the table."""
    identities = frozenset(data.table_identities)
    model_ids = frozenset(_model_id(i) for i in identities)
    out = []
    for row in rows:
        if row.list_form == "judges":
            given = [_model_id(e) if e in identities else (e if e in model_ids else None) for e in row.judges]
            counts = Counter(m for m in given if m is not None)
            out.append((lambda m, c=counts: c.get(m, 0) == 1, sum(1 for m in given if m is None)))
        elif row.list_form == "listing":
            from aim.deploy import pool_wiring as PF
            listed = PF.listing_from_file(row.listing)
            out.append((lambda m, f=listed: f(m) is None, sum(1 for i in row.listing_ids if i not in model_ids)))
        else:
            out.append((lambda m: False, 0))
    return out


def build_listed(rows: Sequence, key_set: Sequence[bool], data) -> Callable:
    """The picker's listed(model_id): None when a row whose key is set lists the model id exactly once, else a fixed
    reason. For a row with a saved listing the unchanged pool_wiring.listing_from_file decides."""
    rows, key_set = tuple(rows), tuple(bool(k) for k in key_set)
    if len(rows) != len(key_set):
        raise ValueError("one key state is needed for each row")
    on = [lists for (lists, _unknown), present in zip(_row_lists(rows, data), key_set) if present]

    def listed(model_id: str) -> Optional[str]:
        return None if any(lists(str(model_id)) for lists in on) else NOT_LISTED_REASON
    return listed


def skip_word_ids() -> dict:
    """Message id for each skip word of the unchanged picker code, read from its constants."""
    from aim.deploy import pool_picker as JP
    from aim.deploy import pool_wiring as PF
    return {JP.SKIP_NOT_LISTED: "JUDGE_NO_ROW", JP.SKIP_UNREACHABLE_PROVIDER: "JUDGE_UNREACHABLE_PROVIDER",
            JP.SKIP_NO_PERFORMER: "JUDGE_NO_PERFORMER", JP.SKIP_RETIRED: "JUDGE_RETIRED",
            PF.SKIP_NO_PCM_ROW: "JUDGE_NO_SEAT_SE", PF.SKIP_REMOVES_BEFORE_RUN_END: "JUDGE_NOT_PICKABLE"}


def message_id_for_word(word: str) -> str:
    return skip_word_ids().get(word, "JUDGE_SKIPPED_OTHER")


def _instant(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def _utc_text(text: str) -> str:
    """The instant in UTC with Z. The sum is done 400 years away from the edge of the datetime range (the calendar
    repeats every 400 years), so an instant near year 1 or year 9999 whose UTC time lies past that edge is still
    written, with its own year, and nothing overflows."""
    when = _instant(text)
    shift = 400 if when.year <= 5000 else -400
    moved = when.replace(year=when.year + shift, tzinfo=None) - when.utcoffset()
    fraction = ".%06d" % moved.microsecond if moved.microsecond else ""
    return "%04d-%02d-%02dT%02d:%02d:%02d%sZ" % (moved.year - shift, moved.month, moved.day, moved.hour,
                                                 moved.minute, moved.second, fraction)


def _line(code: str, warning: bool, **fields) -> dict:
    return {"code": code, "text": messages.render(code, **fields), "warning": warning}


def reach(pack: Mapping, routes: Mapping, rows: Sequence, key_set: Sequence[bool], data, *, level: int,
          as_of: str) -> dict:
    """The reach document for one level at the instant as_of (ISO, with a zone). Raises pool_picker.PoolError when the
    pack check pauses, as the picker does."""
    from aim.deploy import pool_pack as PP
    from aim.deploy import pool_picker as JP
    from aim.deploy import pool_wiring as PF
    from aim.deploy import seat_pack_check as SPC
    rows, key_set = tuple(rows), tuple(bool(k) for k in key_set)
    SPC.check_pack(pack, routes, data)
    rules = PP.rules_from_pack(pack)
    design = PF.build_design(pack, [level], routes, seats=1, rules=rules)
    listed = build_listed(rows, key_set, data)
    available = PF.deploy_availability(design, routes, listed, rules, run_end=as_of)
    try:
        seating = PF.launch(design, routes, listed, rules=rules, run_end=as_of)
        seated = list(seating["seated"].get(str(level), []))
    except JP.PoolExhausted:
        seated = []
    seats = sorted((s for s in data.seats.values() if s.level == level), key=lambda s: s.rank_within_order)
    lists = _row_lists(rows, data)
    words = skip_word_ids()
    end = _instant(as_of)
    judges = []
    for seat in seats:
        model = routes[seat.identity]["model_id"]
        naming = [row.number for row, (lists_it, _unknown) in zip(rows, lists) if lists_it(model)]
        why = available(seat.identity)
        fields = {"not_pickable_after_utc": seat.not_pickable_after_utc}
        if why is None:
            reason = None
            row = next((row.number for row, present, (lists_it, _unknown) in zip(rows, key_set, lists)
                        if present and lists_it(model)), None)
            until = seat.not_pickable_after_utc is not None and _instant(seat.not_pickable_after_utc) > end
            code = "JUDGE_REACHED_UNTIL" if until else "JUDGE_REACHED"
        else:
            reason = str(why).split(":", 1)[0]
            row = naming[0] if naming else None
            code = words.get(reason, "JUDGE_SKIPPED_OTHER")
            if reason == JP.SKIP_NOT_LISTED and row is not None:
                code = "JUDGE_KEY_NOT_SET"
            fields["word"] = reason
        fields["row"] = row
        judges.append({"identity": seat.identity, "rank_within_order": seat.rank_within_order,
                       "reached": why is None, "row": row, "reason": reason,
                       "not_pickable_after_utc": seat.not_pickable_after_utc, "code": code,
                       "text": messages.render(code, **fields)})
    row_entries = []
    for row, present, (lists_it, unknown) in zip(rows, key_set, lists):
        n_listed = sum(1 for seat in seats if lists_it(routes[seat.identity]["model_id"]))
        n_reached = sum(1 for judge in judges if judge["reached"] and judge["row"] == row.number)
        if row.list_form == "none":
            code = "ROW_NO_LIST"
        elif n_listed == 0:
            code = "ROW_NO_JUDGE_OF_LEVEL"
        elif not present:
            code = "ROW_KEY_NOT_SET"
        elif n_reached == 0:
            code = "ROW_NOT_NEEDED"
        else:
            code = "ROW_REACH"
        row_entries.append({"row": row.number, "name": row.name, "key_variable": row.key_variable,
                            "key_set": present, "list_form": row.list_form, "n_listed": n_listed,
                            "n_unknown": unknown, "n_reached": n_reached, "warning": code != "ROW_REACH",
                            "code": code, "text": messages.render(code, row=row.number, level=level,
                                                                   n_listed=n_listed, n_reached=n_reached)})
    lines = [_line("CALLS_OFF", False)]
    if not rows:
        lines.append(_line("NO_ROWS", True))
    used_first = None
    if not seated:
        lines.append(_line("NO_JUDGE_REACHABLE", True, level=level))
    else:
        used = data.seats[(seated[0], level)]
        used_first = {"identity": used.identity, "rank_within_order": used.rank_within_order}
        if used.identity == seats[0].identity:
            lines.append(_line("USED_FIRST", False, identity=used.identity, level=level,
                               rank=used.rank_within_order, n_judges=len(seats)))
        else:
            lines.append(_line("FIRST_IN_ORDER_NOT_REACHED", True, first_identity=seats[0].identity,
                               identity=used.identity, level=level, rank=used.rank_within_order,
                               n_judges=len(seats)))
    if rows:
        lines.append(_line("KEY_FOOTER", False))
    return {"schema": REACH_SCHEMA, "calibration_version": data.calibration_version, "level": level,
            "as_of_utc": _utc_text(as_of), "rows": row_entries, "judges": judges,
            "n_reached": sum(1 for judge in judges if judge["reached"]), "used_first": used_first, "lines": lines,
            "mcpk_note": data.mcpk_note}


__all__ = ["ROWS_SCHEMA", "REACH_SCHEMA", "MAX_ROWS", "REACH_KEYS", "RELEASE_1_KEY_NAME", "RowsRefused", "Row",
           "is_key_name", "parse_rows", "key_presence", "child_environment", "build_listed", "skip_word_ids",
           "message_id_for_word", "reach"]
