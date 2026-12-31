# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""The run record: a separate document, written beside an unchanged result, that says what produced it.

Schema aim.deploy.run_record.v1. The result inside it is the scorer's own document with no key added or removed.
The record holds the run id, the times and the clock they come from, the build, the environment, the pinned engine
blob ids, the pack and its calibration age at run time, the sha256 and length of each input, the seat order and its
sha256, and record_sha256 over the whole record.

For a pack of the packs/ tree, index_sha256 is the sha256 of packs/INDEX.json and anchor_match says whether that is the
index this release shipped (aim/deploy/pack_anchor.py). Both are null for a pack of the local store, whose files are
checked against their own SHA256SUMS, and when no pack was loaded.

The scored text is never stored: only its sha256 and its length in bytes (UTF-8, no normalization). Recompute the
hash of a text file with `shasum -a 256 FILE`. A seat order is stored only when it is a readable seat order, so a
refused file that is something else is identified by its hash alone. The scorer's refusal message, kept unchanged in
the result, can quote the start of a refused value.

In a run that called judges, each text has text_flags: its lines that read like a rating answer or like instructions
to the judge, as [{"code", "line"}] (aim/deploy/live/text_precheck.py), empty when none was found. A flag is a note
for the reader: the text was sent unchanged, and no rating or location depends on it.

"level_source" is "named by caller": nothing here finds the level of a text. "how_chosen" says how the pack was chosen:
"named by caller" (--pack), "selected pack" (the selection of the local pack store) or "shipped default". The order of a
multi-item result (aim.deploy.multi_item_order.v1) is stored too; its ratings_are is null.

A live run has one entry in "judges" per judge call, in call order, failed calls included: the judge, text_index (which
input), read_index, rating_index (which rating of the order, or null), category, error_code and the facts of the call
(aim.deploy.live.rating.PROVENANCE_KEYS). A judge reply can quote the text, so it is stored as its sha256 only;
reply_text is there only when the operator asked for raw replies. An INCOMPLETE record has a stop_reason and no result,
so no location. A record of a mock or stub judge has ratings_source mock and a banner.

sha256 values show that a record changed by accident. They are not a signature: a person who edits a record can also
write new ones. To protect a record against deliberate edits, sign the file with your own key.

Check a record with `python3 -B -m aim.deploy.tools.verify_record RECORD.json`. Local files only; no network.
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping, Optional, Sequence

from aim.deploy import _build
from aim.deploy import calibration_age as CA
from aim.deploy import pack_anchor

SCHEMA = "aim.deploy.run_record.v1"
DIGEST_KEY = "record_sha256"
SOURCE_MOCK, SOURCE_LIVE, SOURCE_SUPPLIED = "mock", "live", "supplied"
RATINGS_SOURCES = (SOURCE_MOCK, SOURCE_LIVE, SOURCE_SUPPLIED)
STATUS_COMPLETE, STATUS_INCOMPLETE, STATUS_REFUSED = "COMPLETE", "INCOMPLETE", "REFUSED"
STATUSES = (STATUS_COMPLETE, STATUS_INCOMPLETE, STATUS_REFUSED)
MOCK_BANNER = "MADE-UP RATINGS. Demo only. Not a measurement."
LEVEL_SOURCE = "named by caller"
CHOSEN_NAMED, CHOSEN_SELECTED, CHOSEN_DEFAULT = "named by caller", "selected pack", "shipped default"
CLOCK_SYSTEM = "system clock"
CLOCK_OVERRIDE = CA.CLOCK_ENV + " override"
KIND_TEXT, KIND_ORDER = "text", "seat_order"
DIGEST_NOTE = ("The sha256 values show accidental change only. They are not a signature, and this record is not a "
               "certificate.")


# ---------------------------------------------------------------- digests

def canonical_json(document) -> bytes:
    """Sorted keys, no spaces, ASCII escapes, no NaN: the bytes every sha256 of a record is taken over."""
    return json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii")


def sha256_of(document) -> str:
    return hashlib.sha256(canonical_json(document)).hexdigest()


def record_digest(record: Mapping) -> str:
    return sha256_of({k: v for k, v in record.items() if k != DIGEST_KEY})


def input_entry(raw, kind: str = KIND_TEXT) -> dict:
    """The identity of one input: its kind, sha256 and length in bytes. Never the input itself."""
    data = raw.encode("utf-8", "surrogatepass") if isinstance(raw, str) else bytes(raw)
    return {"kind": kind, "input_sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}


def text_entry(text: str) -> dict:
    """The entry of a text that judges will rate: its identity and the flags of the text pre-check."""
    from aim.deploy.live import text_precheck
    return {**input_entry(text), "text_flags": text_precheck.flag_text(text)}


# ---------------------------------------------------------------- what the record says about the run

def clock_source() -> str:
    """Where calibration_age.utc_now, the clock of the record, takes its time from."""
    if CA._NOW_OVERRIDE is not None:
        return "test override"
    text = (os.environ.get(CA.CLOCK_ENV) or "").strip()
    return CLOCK_OVERRIDE if text and CA._coerce_datetime(text) is not None else CLOCK_SYSTEM


def _stamp(when: datetime) -> str:
    return when.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def environment() -> dict:
    try:
        import numpy
        numpy_version = str(getattr(numpy, "__version__", "unknown"))
    except Exception:
        numpy_version = "missing"
    return {"python": platform.python_version(), "numpy": numpy_version, "platform": platform.platform()}


def how_chosen(pack_id: Optional[str], used: Optional[str] = None) -> str:
    """How the pack was chosen, from the pack id the caller named (None when the caller named none). used is the pack
    that scored: when the selection was changed after the scoring, the answer is still that of the pack used."""
    if pack_id is not None:
        return CHOSEN_NAMED
    from aim.deploy import local_packs as LP
    try:
        active = (LP.read_registry(LP.store_dir()).get("active_by_scale") or {}).get(LP.DEFAULT_SCALE_ID)
    except LP.LocalPackError:
        return "unknown"
    if used is not None and used != active:
        from aim.deploy.pack_index import default_pack_id
        return CHOSEN_DEFAULT if used == default_pack_id(LP.shipped_repo_root()) else CHOSEN_SELECTED
    return CHOSEN_SELECTED if active else CHOSEN_DEFAULT


def _key_id(pack_id: str, root: Path, pack_dir: Path) -> Optional[str]:
    from aim.deploy.local_packs import reverify_installed
    from aim.deploy.pack_select import is_shipped_root
    from aim.deploy.pack_signature import pack_status
    if not is_shipped_root(root):
        return reverify_installed(pack_id)["key_id"]
    return pack_status(pack_dir, json.loads((pack_dir / "MANIFEST.json").read_text(encoding="utf-8")))["key_id"]


def pack_fields(data, pack_id: Optional[str], started: datetime) -> tuple:
    """(pack, calibration) of a record. data is the seat data that scored the run, or None when no pack was loaded;
    pack_id is the pack the caller named, or None."""
    if data is None:
        return ({"pack_id": pack_id, "manifest_sha256": None, "signature_status": None, "key_id": None,
                 "how_chosen": how_chosen(pack_id), "index_sha256": None, "anchor_match": None},
                {"created": None, "age_days": None, "notice": None})
    from aim.deploy.pack_select import is_shipped_root, resolve
    root, _resolved = resolve(data.pack_id)
    pack_dir = Path(root) / "packs" / data.pack_id
    signed = data.pack_commercial_status.startswith("SIGNED")
    anchor = pack_anchor.check(root) if is_shipped_root(root) else {}
    age = CA.calibration_age(data.pack_id, now=started, pack_dir=pack_dir)
    return ({"pack_id": data.pack_id, "manifest_sha256": data.manifest_sha256,
             "signature_status": data.pack_commercial_status,
             "key_id": _key_id(data.pack_id, root, pack_dir) if signed else None,
             "how_chosen": how_chosen(pack_id, data.pack_id),
             "index_sha256": anchor.get("index_sha256"), "anchor_match": anchor.get("anchor_match")},
            {"created": age["created"], "age_days": age["age_days"], "notice": age["notice"]})


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def readable_order(raw) -> Optional[dict]:
    """The order in raw (bytes, text or a mapping) when it has the seat order or multi-item order shape, else None."""
    from aim.deploy import multi_item_order, seat_scoring
    if multi_item_order.is_multi_item_order(raw):
        return None if multi_item_order.problem(raw) else json.loads(json.dumps(raw))
    try:
        if isinstance(raw, Mapping):
            raw = json.dumps(raw, allow_nan=False)
        text = raw if isinstance(raw, str) else bytes(raw).decode("utf-8")
        seat_scoring.parse_order(text)
        order = json.loads(text)
    except (seat_scoring.SeatRefusal, ValueError, TypeError, RecursionError):
        return None
    numbers = [order["level"]]
    for rating in order["ratings"]:
        numbers.append(rating["category"])
        numbers.extend([rating["level"]] if "level" in rating else [])
    return order if all(_number(n) for n in numbers) else None


def _anchor_warnings(pack: Mapping) -> list:
    if pack["anchor_match"] is not False:
        return []
    return ["packs/INDEX.json DOES NOT MATCH the release anchor: the packs in this tree are not the ones this release "
            "shipped."]


def _order_warnings(order: Optional[Mapping]) -> list:
    if order is None or order.get("ratings_are") != "distinct_items" or len(order["ratings"]) < 2:
        return []
    if len({(r["identity"], r["category"]) for r in order["ratings"]}) > 1:
        return []
    return ["This order declares distinct items, but all %d ratings come from one judge and have one value. Check that "
            "they rate different items." % len(order["ratings"])]


# ---------------------------------------------------------------- the judge calls of a live run

def judge_entries(calls: Sequence[Mapping], ratings: Sequence[Mapping], keep_replies: bool = False) -> list:
    """The "judges" of a record from the calls of a run (journal rows) and its ratings, each with text_index and
    read_index. Reply text is left out unless keep_replies is true, also when a journal holds it."""
    from aim.deploy.live.rating import PROVENANCE_KEYS
    places = {(r["text_index"], r["identity"], r["read_index"]): i for i, r in enumerate(ratings)}
    out = []
    for call in calls:
        found = call.get("provenance") if isinstance(call.get("provenance"), Mapping) else {}
        place = (call["item_index"], call["identity"], call["read_index"])
        entry = {"identity": call["identity"], "text_index": call["item_index"], "read_index": call["read_index"],
                 "rating_index": None if call["category"] is None else places.get(place),
                 "category": call["category"], "error_code": call["error_code"],
                 **{name: found.get(name) for name in PROVENANCE_KEYS}}
        entry["warnings"] = list(entry["warnings"] or [])
        if keep_replies and "reply_text" in found:
            entry["reply_text"] = found["reply_text"]
        out.append(entry)
    return out


def _judge_warnings(judges: Sequence[Mapping]) -> list:
    from aim.deploy.live.venice import MODEL_NOT_RETURNED
    unnamed = [j["identity"] for j in judges if MODEL_NOT_RETURNED in j.get("warnings", ())]
    unknown = sum(1 for j in judges if j.get("model_requested") is None)
    out = []
    if unnamed:
        out.append("Model name not returned in %d of %d judge calls (%s)."
                   % (len(unnamed), len(judges), ", ".join(dict.fromkeys(unnamed))))
    if unknown:
        out.append("The judge, prompt and settings facts of %d of %d judge calls were not recorded."
                   % (unknown, len(judges)))
    return out


def live_record(*, order: Optional[Mapping], ratings: Sequence[Mapping], result: Optional[Mapping], data, pack_id,
                calls: Sequence[Mapping], earlier_calls: int, inputs: Sequence[Mapping], started: datetime,
                stop_reason: str, partial: bool, run_settings: Mapping, ratings_source: str,
                keep_replies: bool = False) -> dict:
    """The record of a run that called judges. A partial run is INCOMPLETE and its record holds no result."""
    warnings = []
    if earlier_calls:
        warnings.append("%d of %d judge calls were made before this run was resumed. The build and environment of this "
                        "record are those of the resumed run." % (earlier_calls, len(calls)))
    status = STATUS_INCOMPLETE if partial else STATUS_COMPLETE if result is None else None
    return build_record(
        order=order if ratings else None, result=None if partial else result, data=data, pack_id=pack_id,
        ratings_source=ratings_source, started=started, status=status, stop_reason=stop_reason,
        run_settings=run_settings, warnings=warnings, judges=judge_entries(calls, ratings, keep_replies),
        inputs=[{"text_index": i, **entry} for i, entry in enumerate(inputs)])


def build_record(*, order, result: Optional[Mapping], data, pack_id: Optional[str], ratings_source: str,
                 inputs: Sequence[Mapping], started: datetime, finished: Optional[datetime] = None,
                 judges: Sequence[Mapping] = (), status: Optional[str] = None,
                 warnings: Sequence[str] = (), stop_reason: Optional[str] = None,
                 run_settings: Optional[Mapping] = None) -> dict:
    """One run record. order is the seat order that was scored (bytes, text or a mapping) or None; result is the
    scorer's document, stored unchanged; started and finished come from calibration_age.utc_now."""
    from aim.deploy import engine_loader
    from aim.deploy.multi_item_order import is_multi_item_order
    from aim.deploy.seat_scoring import RATINGS_ARE_REPEAT_CALLS
    if ratings_source not in RATINGS_SOURCES:
        raise ValueError("ratings_source must be mock, live or supplied")
    if status is None:
        status = STATUS_COMPLETE if result is not None and result.get("scored") else STATUS_REFUSED
    if status not in STATUSES:
        raise ValueError("unknown status")
    kept = readable_order(order) if order is not None else None
    pack, calibration = pack_fields(data, pack_id, started)
    record = {
        "schema": SCHEMA,
        "status": status,
        "stop_reason": stop_reason,
        "ratings_source": ratings_source,
        "run_settings": None if run_settings is None else dict(run_settings),
        "run_id": str(uuid.uuid4()),
        "started_utc": _stamp(started),
        "finished_utc": _stamp(finished if finished is not None else CA.utc_now()),
        "clock_source": clock_source(),
        "local_utc_offset": started.astimezone().isoformat()[-6:],
        "build": _build.build_info(),
        "environment": environment(),
        "engine": {"engine_py_blob_sha1": engine_loader.ENGINE_BLOB_SHA,
                   "artifact_py_blob_sha1": engine_loader.ARTIFACT_PY_BLOB_SHA},
        "pack": pack,
        "calibration": calibration,
        "inputs": [dict(entry) for entry in inputs],
        "level": None if kept is None else kept["level"],
        "level_source": LEVEL_SOURCE,
        "ratings_are": (None if kept is None or is_multi_item_order(kept)
                        else kept.get("ratings_are", RATINGS_ARE_REPEAT_CALLS)),
        "ratings_are_declared": kept is not None and "ratings_are" in kept,
        "order": kept,
        "order_sha256": None if kept is None else sha256_of(kept),
        "judges": [dict(judge) for judge in judges],
        "warnings": (list(warnings) + _judge_warnings(judges) + _order_warnings(kept) + _anchor_warnings(pack)),
        "result": result,
        "note": DIGEST_NOTE,
    }
    if ratings_source == SOURCE_MOCK:
        record = {"banner": MOCK_BANNER, **record}
    record[DIGEST_KEY] = record_digest(record)
    return record


# ---------------------------------------------------------------- the file

def path_problem(path: str, flag: str = "--record", inputs: Sequence[str] = ()) -> Optional[str]:
    """One plain reason why a record could not be written to path, else None. Leaves no file behind.

    A record goes to a regular file only, never to standard output or over one of the inputs."""
    target = Path(os.path.realpath(path))
    try:
        if path == "-" or os.path.abspath(path).startswith("/dev/") or (target.exists() and not target.is_file()):
            return "%s must name a regular file" % flag
        for name in inputs:
            if target.exists() and os.path.exists(name) and os.path.samefile(target, name):
                return "%s names the same file as the input" % flag
        if target.exists() and not os.access(target, os.W_OK):
            return "the %s file is read-only" % flag
        temp = target.with_name(".run_record-" + uuid.uuid4().hex + ".tmp")
        open(temp, "xb").close()
        temp.unlink()
    except (OSError, ValueError) as exc:
        return "a file cannot be written in the folder of %s (%s)" % (flag, type(exc).__name__)
    return None


def write_record(path: str, record: Mapping) -> None:
    """Write the record, whole or not at all. A file already at path is replaced. Raises OSError.

    A record that holds the text of a judge reply can be read and written by its owner only."""
    target = Path(os.path.realpath(path))
    temp = target.with_name(".run_record-" + uuid.uuid4().hex + ".tmp")
    try:
        mode = 0o600 if any("reply_text" in judge for judge in record["judges"]) else 0o666
        with open(temp, "x", encoding="ascii", opener=lambda name, flags: os.open(name, flags, mode)) as handle:
            json.dump(record, handle, indent=1, ensure_ascii=True, allow_nan=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)
