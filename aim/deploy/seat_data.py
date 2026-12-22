"""Seat data of a calibration pack: the manifest-checked loader, the refusal table and the calibration version.

A seat is one judge identity at one level: eight step values from the pack's step file and the seat severity with its
standard error from the pack's release of the published table. The default pack is Cal-2027.01 band-9 offset only
candidate r5, with the step file data/step_values_cal_2027_01_r5_posterior_fill.json. Which packs exist, and which
one is the default, is data: packs/INDEX.json lists
each pack with the sha256 of its MANIFEST.json, and the manifest lists the sha256 of every file of the pack, the
release of the table to read, the levels, the expected counts and the status of any retired or deprecated seat
(aim/deploy/pack_index.py). This module reads those files, checks every byte against that chain and builds the seats.
It imports the standard library only, so a caller with no numpy can read the refusal table, the kinds and the exit
statuses here. Signature verification may read XLNC_PACK_PUBLIC_KEY. It reads no working directory.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import threading
import types

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping, Optional, Sequence

try:
    from aim.deploy import pack_index as _pi
    from aim.deploy import rho_cal_se as _rho_cal_se
except ImportError:  # loaded by its path, with no package on sys.path: load the sibling modules the same way
    import importlib.util as _ilu
    import sys as _sys

    _pi = _sys.modules.get("aim_deploy_pack_index_by_path")
    if _pi is None:
        _spec = _ilu.spec_from_file_location("aim_deploy_pack_index_by_path", str(Path(__file__).with_name("pack_index.py")))
        _pi = _ilu.module_from_spec(_spec)
        _sys.modules[_spec.name] = _pi
        _spec.loader.exec_module(_pi)
    _rho_cal_se = _sys.modules.get("aim_deploy_rho_cal_se_by_path")
    if _rho_cal_se is None:
        _spec = _ilu.spec_from_file_location("aim_deploy_rho_cal_se_by_path",
                                             str(Path(__file__).with_name("rho_cal_se.py")))
        _rho_cal_se = _ilu.module_from_spec(_spec)
        _sys.modules[_spec.name] = _rho_cal_se
        _spec.loader.exec_module(_rho_cal_se)

# The paths of the default pack's two seat files. Their sha256 values are not held in code: they are read from the
# default pack's manifest through packs/INDEX.json (the module attributes STEP_FILE_SHA256 and TABLE_SHA256 below).
STEP_FILE = "data/step_values_cal_2027_01_r5_posterior_fill.json"
STEP_SCHEMA = "aim.deploy.step_values.v2"
TABLE_FILE = "packs/cal_2027_01_b9offset_only_r5/PUBLISHED_SEVERITY_TABLE.json"
TABLE_SCHEMA = "xlnc.aim_deploy.published_severity_table.v3"
LEVELS = (8, 9, 10, 11, 12)
CALIBRATION_PREFIX = "aim-deploy-seats-1:"
CALIBRATION_PREFIX_2 = "aim-deploy-seats-2:"
SEAT_STATUSES = ("active", "deprecated", "retired")
FIXED_ROW_STEPS_FROM = "oct25"
KINDS = ("order", "no_estimate", "data", "environment", "internal")
EXIT_BY_KIND = {"order": 3, "no_estimate": 3, "data": 4, "environment": 5, "internal": 70}

# The one refusal table: code -> (kind, message template, remedy). Values in angle brackets are filled in.
REFUSALS = types.MappingProxyType({
    "NO_RATINGS": (
        "order",
        "NO_RATINGS: the order has no ratings to score.",
        "Add at least one rating to the order and send it again."),
    "ORDER_MALFORMED": (
        "order",
        "ORDER_MALFORMED: the order does not have the shape of a seat order (a JSON object with the keys schema, "
        "level and ratings): <detail>.",
        "Send a JSON object with the keys schema, level and ratings. The files in data/seat_orders show the form."),
    "ORDER_UNREADABLE": (
        "order",
        "ORDER_UNREADABLE: the order file could not be read as UTF-8 text. Nothing was scored.",
        "Check the path of the order file, and save the order as UTF-8 text."),
    "DUPLICATE_RATING": (
        "order",
        "DUPLICATE_RATING: rating_id <repr> appears more than once.",
        "Give each rating its own rating_id, or leave rating_id out."),
    "CATEGORY_INVALID": (
        "order",
        "CATEGORY_INVALID: rating <n> has category <repr>; a category is a whole number from 0 to 8.",
        "Use a whole number from 0 to 8 for every category."),
    "LEVEL_OUT_OF_RANGE": (
        "order",
        "LEVEL_OUT_OF_RANGE: level <repr> is not one of 8, 9, 10, 11, 12.",
        "Name one of the levels 8, 9, 10, 11 or 12, as a whole number."),
    "SECOND_LEVEL": (
        "order",
        "SECOND_LEVEL: one order is scored at one level; this order names levels <a> and <b>.",
        "Send one order for each level."),
    "IDENTITY_UNKNOWN": (
        "order",
        "IDENTITY_UNKNOWN: <repr> is not an identity of the Cal-2027.01 records.",
        "Use the identity string of a judge that this calibration lists for the level, or leave the ratings from "
        "that judge out. The option --list-level prints the list."),
    "IDENTITY_NOT_SEATABLE": (
        "order",
        "IDENTITY_NOT_SEATABLE: <identity> has no seat at L<level>.",
        "Leave the ratings from that judge out of this order. The option --list-level prints the judges that have a "
        "seat at a level."),
    "IDENTITY_STRING_MISMATCH": (
        "order",
        "IDENTITY_STRING_MISMATCH: at L<level> the seat for this model is <repr right>, not <repr given>. Ratings "
        "read under one string are not scored under the other.",
        "Check which identity string your ratings were read under. If it is the string that has the seat, send them "
        "under that string. If it is not, leave them out."),
    "SEAT_SE_MISSING": (
        "order",
        "SEAT_SE_MISSING: <identity> at L<level> has no seat standard error in the Cal-2027.01 records, so no "
        "standard error can be stated for this order. Nothing is scored.",
        "Leave the ratings from that judge out of this order and send it again."),
    "RHO_CAL_MISSING": (
        "order",
        "RHO_CAL_MISSING: no rho_cal is recorded for this level in this calibration pack, and the order has two "
        "or more estimated seats. Nothing is scored.",
        "Score the order with a pack whose manifest publishes rho_cal_by_level for this level, or score one "
        "estimated seat, or one estimated seat with FIXED_ROW seats."),
    "SEAT_RETIRED": (
        "order",
        "SEAT_RETIRED: <identity> at L<level> is retired in calibration pack <pack>, so its ratings are not scored "
        "with this pack. Nothing is scored.",
        "Score the order with --pack and an earlier pack in which this seat was active (the command "
        "python3 -B -m aim.deploy.tools.packs list prints the packs), or leave the ratings from that judge out."),
    "EXTREME_PATTERN": (
        "no_estimate",
        "EXTREME_PATTERN: every rating is in the lowest category, or every rating is in the highest. Such ratings "
        "give no finite location estimate. Nothing is reported.",
        "Report this order as not scored. No change to the form of the order gives a location for these ratings."),
    "OUT_OF_GRID": (
        "no_estimate",
        "OUT_OF_GRID: the location estimate lies outside the scoring grid (-6 to 6 logits). Nothing is reported.",
        "Report this order as not scored. No change to the form of the order gives a location for these ratings."),
    "SE_CHECK_FAILED": (
        "internal",
        "SE_CHECK_FAILED: the per-judge information does not reproduce the engine's standard error. Nothing is "
        "reported.",
        "This is a fault in the scorer or its data, not in your order. Make a fresh clone of the repository and "
        "score the order again."),
    "INTERNAL_ERROR": (
        "internal",
        "INTERNAL_ERROR: the scorer stopped on an unexpected error. Nothing is reported.",
        "This is a fault in the scorer or its data, not in your order. Make a fresh clone of the repository and "
        "score the order again."),
    "SEAT_DATA_PIN_MISMATCH": (
        "data",
        "SEAT_DATA_PIN_MISMATCH: <file> does not have the sha256 this code expects. Nothing is scored.",
        "A data file in this copy has changed. Make a fresh clone of the repository and score the order again."),
    "SEAT_DATA_MIXED": (
        "data",
        "SEAT_DATA_MIXED: <detail>",
        "Use the step file and the published table that ship with this repository for the Cal-2027.01 seats, "
        "unchanged."),
    "SEAT_DATA_INVALID": (
        "data",
        "SEAT_DATA_INVALID: the step file and the published table do not describe the same seats.",
        "A data file in this copy is missing or has changed. Make a fresh clone of the repository and score the "
        "order again."),
    "PACK_UNKNOWN": (
        "data",
        "PACK_UNKNOWN: <file> is not a seat pack listed in packs/INDEX.json. Nothing is scored.",
        "Name a pack that the command python3 -B -m aim.deploy.tools.packs list prints as a seat pack, or leave --pack "
        "out to use the default pack."),
    "SCORER_UNAVAILABLE": (
        "environment",
        "SCORER_UNAVAILABLE: the seat scorer needs a Python that has numpy. Nothing was scored.",
        "Run the command with a Python that has numpy."),
})

# Fixed details of two codes. The ORDER_MALFORMED details fill <detail> of that template; values in angle brackets
# are filled in. The SEAT_DATA_MIXED details are the two sentences of that code.
_MALFORMED_NOT_JSON = "the text is not JSON"
_MALFORMED_NOT_OBJECT = "the order is not a JSON object"
_MALFORMED_KEY_MISSING = "key <repr> is missing"
_MALFORMED_KEY_UNKNOWN = "key <repr> is not known"
_MALFORMED_KEY_TWICE = "key <repr> is given twice"
_MALFORMED_NAN = "a number is NaN or Infinity"
_MALFORMED_SCHEMA = "schema is not aim.deploy.seat_order.v1"
_MALFORMED_RATINGS = "ratings is not a list"
_MALFORMED_RATING_NOT_OBJECT = "rating <n> is not an object"
_MALFORMED_RATING_NOT_PAIR = "rating <n> is not a pair or a triple"
_MALFORMED_IDENTITY_TYPE = "the identity of rating <n> is not a string"
_MALFORMED_RATING_ID_TYPE = "the rating_id of rating <n> is not a string"
_MALFORMED_LEVEL_LIST = "level is a list that does not name two levels"
_MIXED_STEP_FILE = ("this is a release 1 step file (it has steps_scoring or reference_location). Cal-2027.01 seats "
                    "are absolute locations and are never scored with it.")
_MIXED_ROWS = "these are the six release 1 rows. Cal-2027.01 seats are read from the calibration records only."
_SEAT_REFUSED_TOO = "That seat has no seat standard error, so ratings under it are refused too."

_FIELD = re.compile(r"<([a-z ]+)>")
_ECHO_CAP = 60
_GIVEN_CAP = 200
_DATE_SUFFIX = re.compile(r"@\d{4}-\d{2}-\d{2}$")
_ROW_KEYS_RELEASE_1 = frozenset(("judge", "level", "severity", "standard_error"))
_STEP_KEYS_RELEASE_1 = ("steps_scoring", "reference_location", "common_steps_1_to_8")
_WEAK_FLAGS = ("n_reads_below_30", "ptmea_below_0_2", "near_deterministic")
_PLACEMENT_TAGS = ("STEPS_UNIDENTIFIED", "LINK_UNSTABLE")
_TIE_EPS = 1e-9


def _fill(template: str, values: Mapping) -> str:
    """The template with each <field> that values names replaced, in one pass; other fields stay as written."""
    return _FIELD.sub(lambda m: str(values[m.group(1)]) if m.group(1) in values else m.group(0), template)


def _echo(value) -> str:
    """repr of a caller's value, cut to 60 characters with "..." added when it was cut. One line always."""
    try:
        text = repr(value)
    except RecursionError:  # a value nested too deep for repr: the same characters, built without recursion
        text = _repr_head(value, _ECHO_CAP + 1)
    return text if len(text) <= _ECHO_CAP else text[:_ECHO_CAP] + "..."


def _repr_head(value, size: int) -> str:
    """The first characters of repr(value), at least size of them when the repr is that long, for lists, tuples and
    dicts nested to any depth. Leaves are written with repr. Uses no recursion."""
    out = []
    length = 0
    todo = [(False, value)]
    while todo and length < size:
        is_text, item = todo.pop()
        if is_text:
            piece = item
        elif isinstance(item, (list, tuple, dict)):
            if isinstance(item, dict):
                parts = [(True, "{")]
                for i, (key, inner) in enumerate(item.items()):
                    parts += [(True, ", ")] if i else []
                    parts += [(True, repr(key) + ": "), (False, inner)]
                parts.append((True, "}"))
            else:
                opening, closing = ("[", "]") if isinstance(item, list) else ("(", ",)" if len(item) == 1 else ")")
                parts = [(True, opening)]
                for i, inner in enumerate(item):
                    parts += [(True, ", ")] if i else []
                    parts.append((False, inner))
                parts.append((True, closing))
            todo.extend(reversed(parts))
            continue
        else:
            piece = repr(item)
        out.append(piece)
        length += len(piece)
    return "".join(out)


def _cut_given(value: str) -> str:
    """An identity string the caller gave, cut to 200 characters for the refusal object."""
    return value[:_GIVEN_CAP]


def _base_identity(identity: str) -> str:
    """The identity without a trailing @YYYY-MM-DD."""
    return _DATE_SUFFIX.sub("", identity)


class SeatDataRefused(ValueError):
    """A data file was refused. message starts with code + ": "; file is the path relative to the repository root, or
    None when the two files are each intact and disagree; detail is the fixed sentence of SEAT_DATA_MIXED, else None."""

    def __init__(self, code: str, file: Optional[str] = None, detail: Optional[str] = None):
        values = {"file": file} if file is not None else {}
        if detail is not None:
            values["detail"] = detail
        self.code = code
        self.file = file
        self.detail = detail
        self.message = _fill(REFUSALS[code][1], values)
        super().__init__(self.message)


@dataclass(frozen=True)
class Seat:
    identity: str
    level: int
    role: str
    steps: tuple
    filled_in: tuple
    severity: float
    severity_se: Optional[float]
    own_estimate: float
    mcpk: float
    mcpk_se: Optional[float]
    rank_within_order: int
    n_at_level: int
    rank_after_hosting_cutoffs: Optional[int]
    family_group: str
    tags: tuple
    not_pickable_after: Optional[str]
    not_pickable_after_utc: Optional[str]
    seat_scoring: str
    seat_refusal: Optional[str]
    status: str = "active"

    def thresholds(self) -> tuple:
        """t_k = s_k - mean(s) + seat severity: the only conversion of a seat in this repository."""
        mean = math.fsum(self.steps) / 8.0
        return tuple(s - mean + self.severity for s in self.steps)


@dataclass(frozen=True)
class SeatData:
    seats: Mapping
    table_identities: frozenset
    release_label: str
    units: str
    mcpk_note: str
    table_sha256: str
    step_values_sha256: str
    calibration_version: str
    tag_glosses: Mapping
    pack_id: str = ""
    manifest_sha256: str = ""
    step_file: str = STEP_FILE
    table_file: str = TABLE_FILE
    levels: tuple = LEVELS
    parent_pack_id: Optional[str] = None
    rho_cal_by_level: Optional[dict] = None
    seat_status: tuple = ()
    pack_commercial_status: str = "COMMUNITY / UNSIGNED"
    pack_status_notice: str = ""


def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def calibration_version(step_sha256: str, table_sha256: str, *, step_file: str = STEP_FILE,
                        table_file: str = TABLE_FILE) -> str:
    """The legacy-1 form: the names and sha256 prefixes of the two seat files. Release 2 keeps this form."""
    return (CALIBRATION_PREFIX + Path(step_file).name + "@" + step_sha256[:16]
            + "+" + Path(table_file).name + "@" + table_sha256[:16])


def calibration_version_2(pack_id: str, manifest_sha256: str) -> str:
    """The form of packs after release 2: the pack id and the sha256 prefix of its manifest."""
    return CALIBRATION_PREFIX_2 + pack_id + "@" + manifest_sha256[:16]


def _version_of(manifest: Mapping, manifest_sha: str, step_sha: str, table_sha: str) -> str:
    if manifest["calibration_version_format"] == "legacy-1":
        return calibration_version(step_sha, table_sha, step_file=manifest["files"]["step_values"]["path"],
                                   table_file=manifest["files"]["table"]["path"])
    return calibration_version_2(manifest["pack_id"], manifest_sha)


def refuse_release_1_step_document(doc: Mapping, file: str = STEP_FILE) -> None:
    """SEAT_DATA_MIXED for a release 1 step document: schema aim.deploy.step_values.v1, a reference_location key, or
    any steps_scoring key."""
    mixed = False
    if isinstance(doc, Mapping):
        if doc.get("schema") == "aim.deploy.step_values.v1" or "reference_location" in doc:
            mixed = True
        for value in doc.values():
            if isinstance(value, Mapping):
                for row in value.values():
                    if isinstance(row, Mapping) and "steps_scoring" in row:
                        mixed = True
        if "steps_scoring" in doc:
            mixed = True
    if mixed:
        raise SeatDataRefused("SEAT_DATA_MIXED", file, _MIXED_STEP_FILE)


def refuse_release_1_rows(rows: Sequence, file: str = TABLE_FILE) -> None:
    """SEAT_DATA_MIXED for the four-key release 1 rows (judge, level, severity, standard_error) offered as seats."""
    for row in rows:
        if isinstance(row, Mapping) and set(row) == _ROW_KEYS_RELEASE_1:
            raise SeatDataRefused("SEAT_DATA_MIXED", file, _MIXED_ROWS)


def _read(path: Path, rel: str) -> bytes:
    try:
        return Path(path).read_bytes()
    except OSError:
        raise SeatDataRefused("SEAT_DATA_INVALID", rel) from None


def _parse(raw: bytes, rel: str):
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise SeatDataRefused("SEAT_DATA_INVALID", rel) from None


def _utc(instant: Optional[str]) -> Optional[str]:
    if instant is None:
        return None
    return datetime.fromisoformat(instant).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _finite(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _tags(rec: Mapping) -> tuple:
    tags = []
    if rec["role"] == "FIXED_ROW":
        tags.append("FIXED_ROW")
    if rec["overfit_tag"] == "OVERFIT":
        tags.append("OVERFIT")
    if rec["exploratory_tag"] == "EXPLORATORY":
        tags.append("EXPLORATORY")
    tags.extend(t for t in _PLACEMENT_TAGS if t in rec["placement_tags"])
    if rec["drift_flag"]:
        tags.append(rec["drift_flag"])
    tags.extend(w for w in _WEAK_FLAGS if rec["weak"][w])
    return tuple(tags)


def _default_manifest() -> tuple:
    """(manifest, sha256) of the default pack of this tree, checked against packs/INDEX.json."""
    try:
        _index, _entry, manifest, msha = _pi.load_chain(repo_root())
    except _pi.PackChainError as e:
        raise SeatDataRefused(e.code, e.file) from None
    return manifest, msha


def _rho_cal_of(manifest: Mapping):
    """The checked rho_cal_by_level table of a manifest, or None when the field is absent."""
    try:
        return _rho_cal_se.validate_manifest_rho_cal(manifest)
    except _rho_cal_se.RhoCalManifestInvalid:
        raise SeatDataRefused("SEAT_DATA_INVALID", None) from None


def _release_of(cal: Mapping, release_no: int) -> Mapping:
    found = [r for r in cal["releases"] if r.get("release_no") == release_no]
    if len(found) != 1:
        raise SeatDataRefused("SEAT_DATA_INVALID", None)
    return found[0]


def _seat_status(manifest: Mapping, seat_keys) -> dict:
    """{(identity, level): status} for every seat the manifest marks; a mark on a seat the pack has not is invalid."""
    out = {}
    for entry in manifest["seat_status"]:
        for level in entry["levels"]:
            key = (entry["identity"], level)
            if key not in seat_keys or key in out:
                raise SeatDataRefused("SEAT_DATA_INVALID", None)
            out[key] = entry["status"]
    return out


def _build(step_doc: Mapping, table: Mapping, step_sha: str, table_sha: str, manifest: Optional[Mapping] = None,
           manifest_sha: Optional[str] = None) -> SeatData:
    """The seats of one pack from its parsed step document and table. Every rule that differs between packs is read
    from the manifest (the default pack's when manifest is None): the release of the table, the levels, the expected
    counts, the allowed step provenance and the status of each marked seat."""
    if manifest is None:
        manifest, manifest_sha = _default_manifest()
    step_file = manifest["files"]["step_values"]["path"]
    table_file = manifest["files"]["table"]["path"]
    levels = tuple(manifest["levels"])
    expected = manifest["expected"]
    allowed = manifest["steps_from_allowed"]
    if not set(levels) <= set(LEVELS):
        raise SeatDataRefused("SEAT_DATA_INVALID", None)
    if step_doc.get("schema") != STEP_SCHEMA or table.get("schema") != TABLE_SCHEMA:
        raise SeatDataRefused("SEAT_DATA_INVALID", None)
    cal = table["calibrations"]
    release = _release_of(cal, manifest["files"]["table"]["release_no"])
    records = release["rows"]
    refuse_release_1_rows(records, table_file)
    glosses = cal["tag_glosses"]
    for key, value in glosses.items():
        if not value.startswith(key + ":"):
            raise SeatDataRefused("SEAT_DATA_INVALID", table_file)
    rows = step_doc["identities"]
    if any(k in step_doc for k in _STEP_KEYS_RELEASE_1) or any(
            k in row for row in rows.values() for k in _STEP_KEYS_RELEASE_1):
        raise SeatDataRefused("SEAT_DATA_INVALID", step_file)
    seatable = [r for r in records if r["seatable"]]
    by_level = {level: sorted((r for r in seatable if r["order"] == level), key=lambda r: r["rank_within_order"])
                for level in levels}
    counts = {"n_entries": len(records), "n_seatable": len(seatable),
              "n_scored": sum(1 for r in records if r["seat_scoring"] == "SCORED"),
              "n_refused": sum(1 for r in records if r["seat_scoring"] == "REFUSED"),
              "n_identities": len(rows)}
    bad = (counts != dict(expected) or any(r["order"] not in levels for r in seatable)
           or set(rows) != {r["identity"] for r in seatable} or list(rows) != sorted(rows))
    for r in records:
        se = r["severity_se_logit"]
        want = ("SCORED" if se is not None else "REFUSED") if r["seatable"] else "NOT_SEATABLE"
        refusal = "SEAT_SE_MISSING" if want == "REFUSED" else None
        bad = bad or r["seat_scoring"] != want or r["seat_refusal"] != refusal
    for level, recs in by_level.items():
        if [r["rank_within_order"] for r in recs] != list(range(1, len(recs) + 1)):
            bad = True
        for a, b in zip(recs, recs[1:]):
            if not (a["mcpk"] > b["mcpk"] or abs(a["mcpk"] - b["mcpk"]) <= _TIE_EPS):
                bad = True
    for identity, row in rows.items():
        recs = [r for r in seatable if r["identity"] == identity]
        steps, filled = row["steps"], row["filled_in"]
        if (len(steps) != 8 or len(filled) != 8 or not all(_finite(s) for s in steps)
                or not all(isinstance(f, bool) for f in filled)):
            bad = True
            continue
        fixed = all(r["role"] == "FIXED_ROW" for r in recs)
        if fixed:
            if row["steps_from"] != FIXED_ROW_STEPS_FROM or FIXED_ROW_STEPS_FROM not in allowed:
                bad = True
        elif row["steps_from"] not in allowed or row["steps_from"] == FIXED_ROW_STEPS_FROM:
            bad = True
        if fixed and any(filled):
            bad = True
        for r in recs:
            if ("STEPS_UNIDENTIFIED" in r["placement_tags"]) != any(filled):
                bad = True
            if r["role"] == "FIXED_ROW" and abs(math.fsum(steps) / 8.0 - r["severity_logit"]) > 1e-12:
                bad = True
    if bad:
        raise SeatDataRefused("SEAT_DATA_INVALID", None)
    status = _seat_status(manifest, {(r["identity"], r["order"]) for r in seatable})
    seats = {}
    used_tags = set()
    for level, recs in by_level.items():
        for r in recs:
            row = rows[r["identity"]]
            tags = _tags(r)
            used_tags.update(tags)
            seats[(r["identity"], level)] = Seat(
                identity=r["identity"], level=level, role=r["role"], steps=tuple(float(s) for s in row["steps"]),
                filled_in=tuple(row["filled_in"]), severity=r["severity_logit"], severity_se=r["severity_se_logit"],
                own_estimate=r["cal_2027_01_estimate_logit"], mcpk=r["mcpk"], mcpk_se=r["mcpk_se"],
                rank_within_order=r["rank_within_order"], n_at_level=len(recs),
                rank_after_hosting_cutoffs=r["rank_after_hosting_cutoffs"], family_group=r["family_group"],
                tags=tags, not_pickable_after=r["not_pickable_after"],
                not_pickable_after_utc=_utc(r["not_pickable_after"]), seat_scoring=r["seat_scoring"],
                seat_refusal=r["seat_refusal"], status=status.get((r["identity"], level), "active"))
    if used_tags != set(glosses):
        raise SeatDataRefused("SEAT_DATA_INVALID", table_file)
    return SeatData(
        seats=types.MappingProxyType(seats),
        table_identities=frozenset(r["identity"] for r in records),
        release_label=release["release_label"], units=table["units"], mcpk_note=cal["mcpk_note"],
        table_sha256=table_sha, step_values_sha256=step_sha,
        calibration_version=_version_of(manifest, manifest_sha, step_sha, table_sha),
        tag_glosses=types.MappingProxyType(dict(glosses)), pack_id=manifest["pack_id"],
        manifest_sha256=manifest_sha, step_file=step_file, table_file=table_file, levels=levels,
        parent_pack_id=manifest["parent_pack_id"],
        rho_cal_by_level=_rho_cal_of(manifest),
        seat_status=tuple(types.MappingProxyType(dict(e)) for e in manifest["seat_status"]))


def _load(root: Optional[Path], step_path: Optional[Path], table_path: Optional[Path],
          pack_id: Optional[str] = None) -> SeatData:
    root = repo_root() if root is None else Path(root)
    try:
        _index, _entry, manifest, msha = _pi.load_chain(root, pack_id)
    except _pi.PackChainError as e:
        raise SeatDataRefused(e.code, e.file) from None
    step_file = manifest["files"]["step_values"]["path"]
    table_file = manifest["files"]["table"]["path"]
    step_path = root / step_file if step_path is None else Path(step_path)
    table_path = root / table_file if table_path is None else Path(table_path)
    step_raw = _read(step_path, step_file)
    step_doc = _parse(step_raw, step_file)
    refuse_release_1_step_document(step_doc, step_file)
    step_sha = hashlib.sha256(step_raw).hexdigest()
    if step_sha != manifest["files"]["step_values"]["sha256"]:
        raise SeatDataRefused("SEAT_DATA_PIN_MISMATCH", step_file)
    table_raw = _read(table_path, table_file)
    table_sha = hashlib.sha256(table_raw).hexdigest()
    if table_sha != manifest["files"]["table"]["sha256"]:
        raise SeatDataRefused("SEAT_DATA_PIN_MISMATCH", table_file)
    table = _parse(table_raw, table_file)
    try:
        data = _build(step_doc, table, step_sha, table_sha, manifest, msha)
    except SeatDataRefused:
        raise
    except (KeyError, TypeError, IndexError, AttributeError, ValueError):
        raise SeatDataRefused("SEAT_DATA_INVALID", None) from None
    return _with_pack_status(root, manifest, data)


def _with_pack_status(root: Path, manifest: Mapping, data: SeatData) -> SeatData:
    """Attach commercial/freshness status. An invalid signature refuses the pack."""
    from dataclasses import replace
    from aim.deploy.pack_signature import PackSignatureError, pack_status
    pack_dir = Path(root) / "packs" / manifest["pack_id"]
    try:
        status = pack_status(pack_dir, manifest)
    except PackSignatureError as exc:
        raise SeatDataRefused("SEAT_DATA_INVALID", str(pack_dir / "SIGNATURE.json")) from exc
    return replace(data, pack_commercial_status=status["status"], pack_status_notice=status["notice"])


_STORE = {}
_STORE_LOCK = threading.Lock()


def load_seat_data(root: Optional[Path] = None, *, step_path: Optional[Path] = None,
                   table_path: Optional[Path] = None, pack_id: Optional[str] = None) -> SeatData:
    """The seats of one pack: the default pack of packs/INDEX.json, or the pack named by pack_id. A call with no
    path argument is loaded once per process and pack; a call with a path argument neither uses nor fills that store.
    Raises SeatDataRefused."""
    if root is not None or step_path is not None or table_path is not None:
        return _load(root, step_path, table_path, pack_id)
    key = ("default",) if pack_id is None else ("pack", pack_id)
    with _STORE_LOCK:
        if key not in _STORE:
            _STORE[key] = _load(None, None, None, pack_id)
        return _STORE[key]


def list_seat_packs(root: Optional[Path] = None) -> list:
    """[(pack_id, status, is_default)] of the seat packs packs/INDEX.json lists, in its order. Raises SeatDataRefused."""
    try:
        index = _pi.read_index(repo_root() if root is None else Path(root))
    except _pi.PackChainError as e:
        raise SeatDataRefused(e.code, e.file) from None
    return [(e["pack_id"], e["status"], e["pack_id"] == index["default"]) for e in index["packs"]
            if e["kind"] == "seat"]


def __getattr__(name: str):
    """STEP_FILE_SHA256 and TABLE_SHA256: the sha256 of the default pack's two seat files, as its manifest gives
    them through packs/INDEX.json. They are read from data, not held in code."""
    if name in ("STEP_FILE_SHA256", "TABLE_SHA256"):
        manifest, _sha = _default_manifest()
        return manifest["files"]["step_values" if name == "STEP_FILE_SHA256" else "table"]["sha256"]
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = ["STEP_FILE", "STEP_SCHEMA", "TABLE_FILE", "TABLE_SCHEMA", "STEP_FILE_SHA256", "TABLE_SHA256", "LEVELS",
           "CALIBRATION_PREFIX", "CALIBRATION_PREFIX_2", "SEAT_STATUSES", "FIXED_ROW_STEPS_FROM", "KINDS",
           "EXIT_BY_KIND", "REFUSALS", "SeatDataRefused", "Seat", "SeatData", "repo_root", "calibration_version",
           "calibration_version_2", "load_seat_data", "list_seat_packs", "refuse_release_1_step_document",
           "refuse_release_1_rows"]
