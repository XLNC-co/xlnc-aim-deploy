# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""The run record: a separate document, written beside an unchanged result, that says what produced it.

Schema aim.deploy.run_record.v1. The result inside it is the scorer's own document with no key added or removed.
The record holds the run id, the times and the clock they come from, the build, the environment, the pinned engine
blob ids, the pack and its calibration age at run time, the sha256 and length of each input, the seat order and its
sha256, and record_sha256 over the whole record.

The scored text is never stored: only its sha256 and its length in bytes (UTF-8, no normalization). Recompute the
hash of a text file with `shasum -a 256 FILE`. A seat order is stored only when it is a readable seat order, so a
refused file that is something else is identified by its hash alone. The scorer's refusal message, kept unchanged in
the result, can quote the start of a refused value.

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
    data = raw.encode("utf-8") if isinstance(raw, str) else bytes(raw)
    return {"kind": kind, "input_sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}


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


def how_chosen(pack_id: Optional[str]) -> str:
    """How the pack was chosen, from the pack id the caller named (None when the caller named none)."""
    if pack_id is not None:
        return CHOSEN_NAMED
    from aim.deploy import local_packs as LP
    try:
        active = (LP.read_registry(LP.store_dir()).get("active_by_scale") or {}).get(LP.DEFAULT_SCALE_ID)
    except LP.LocalPackError:
        return "unknown"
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
                 "how_chosen": how_chosen(pack_id)},
                {"created": None, "age_days": None, "notice": None})
    from aim.deploy.pack_select import resolve
    root, _resolved = resolve(data.pack_id)
    pack_dir = Path(root) / "packs" / data.pack_id
    signed = data.pack_commercial_status.startswith("SIGNED")
    age = CA.calibration_age(data.pack_id, now=started, pack_dir=pack_dir)
    return ({"pack_id": data.pack_id, "manifest_sha256": data.manifest_sha256,
             "signature_status": data.pack_commercial_status,
             "key_id": _key_id(data.pack_id, root, pack_dir) if signed else None,
             "how_chosen": how_chosen(pack_id)},
            {"created": age["created"], "age_days": age["age_days"], "notice": age["notice"]})


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def readable_order(raw) -> Optional[dict]:
    """The seat order in raw (bytes, text or a mapping) when it has the seat order shape, else None."""
    from aim.deploy import seat_scoring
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


def _order_warnings(order: Optional[Mapping]) -> list:
    if order is None or order.get("ratings_are") != "distinct_items" or len(order["ratings"]) < 2:
        return []
    if len({(r["identity"], r["category"]) for r in order["ratings"]}) > 1:
        return []
    return ["This order declares distinct items, but all %d ratings come from one judge and have one value. Check that "
            "they rate different items." % len(order["ratings"])]


def build_record(*, order, result: Optional[Mapping], data, pack_id: Optional[str], ratings_source: str,
                 inputs: Sequence[Mapping], started: datetime, finished: Optional[datetime] = None,
                 judges: Sequence[Mapping] = (), status: Optional[str] = None,
                 warnings: Sequence[str] = ()) -> dict:
    """One run record. order is the seat order that was scored (bytes, text or a mapping) or None; result is the
    scorer's document, stored unchanged; started and finished come from calibration_age.utc_now."""
    from aim.deploy import engine_loader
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
        "ratings_source": ratings_source,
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
        "ratings_are": None if kept is None else kept.get("ratings_are", RATINGS_ARE_REPEAT_CALLS),
        "ratings_are_declared": kept is not None and "ratings_are" in kept,
        "order": kept,
        "order_sha256": None if kept is None else sha256_of(kept),
        "judges": [dict(judge) for judge in judges],
        "warnings": list(warnings) + _order_warnings(kept),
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
    """Write the record, whole or not at all. A file already at path is replaced. Raises OSError."""
    target = Path(os.path.realpath(path))
    temp = target.with_name(".run_record-" + uuid.uuid4().hex + ".tmp")
    try:
        with open(temp, "x", encoding="ascii") as handle:
            json.dump(record, handle, indent=1, ensure_ascii=True, allow_nan=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)
