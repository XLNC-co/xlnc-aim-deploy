"""The pack index and the pack manifests: the trust chain of the calibration packs. Standard library only.

packs/INDEX.json lists every pack with the sha256 of its MANIFEST.json, and each MANIFEST.json lists the sha256 of
every file its pack is made of. A loader reads the index, checks the manifest of the pack it was asked for against
the sha256 the index gives, and checks every file it reads against the sha256 the manifest gives. Any byte that differs
is refused. The one sha256 of packs/INDEX.json is pinned in a test (tests/test_pack_index.py), not in this code, so a
new pack is a data change and a test pin change, with no change to application code.

A manifest is never edited after its pack is ingested. The lifecycle status of a pack (active, superseded, withdrawn)
is held in the index, so that superseding a pack changes no byte of that pack. The status of a seat inside a pack
(active, deprecated, retired) is held in the manifest of the pack that made the change.

This module reads no clock, no environment variable and no network, and it writes nothing.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path, PurePosixPath
from typing import Mapping, Optional

INDEX_FILE = "packs/INDEX.json"
INDEX_SCHEMA = "aim.deploy.seat_pack_index.v1"
MANIFEST_SCHEMA = "aim.deploy.seat_pack_manifest.v1"
MANIFEST_NAME = "MANIFEST.json"
PACK_KINDS = ("seat", "rc_frozen")
PACK_STATUSES = ("active", "superseded", "withdrawn")
SEAT_STATUSES = ("deprecated", "retired")
UPDATE_METHODS = ("initial", "refit", "bayes_severity_update", "retire_only", "add_only")
VERSION_FORMATS = ("legacy-1", "2")
SEAT_FILE_KEYS = ("step_values", "table")
EXPECTED_KEYS = ("n_entries", "n_seatable", "n_scored", "n_refused", "n_identities")
INDEX_ENTRY_KEYS = ("pack_id", "kind", "manifest", "manifest_sha256", "status", "replay")
PACK_ID = re.compile(r"[a-z0-9][a-z0-9_.-]{0,63}\Z")
_SHA = re.compile(r"[0-9a-f]{64}\Z")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}\Z")


class PackChainError(ValueError):
    """A break in the trust chain. code is SEAT_DATA_INVALID (a file is missing or has the wrong form),
    SEAT_DATA_PIN_MISMATCH (a file does not have the sha256 the chain gives) or PACK_UNKNOWN (the index lists no seat
    pack with that id). file is the path relative to the repository root, or the pack id for PACK_UNKNOWN."""

    def __init__(self, code: str, file: Optional[str] = None):
        self.code = code
        self.file = file
        super().__init__(code + ": " + str(file))


def sha256_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def safe_rel(rel) -> bool:
    """True for a relative POSIX path with no empty, '.' or '..' part."""
    if not isinstance(rel, str) or not rel or "\\" in rel:
        return False
    p = PurePosixPath(rel)
    return not p.is_absolute() and all(part not in ("", ".", "..") for part in p.parts)


def _read(root: Path, rel: str) -> bytes:
    if not safe_rel(rel):
        raise PackChainError("SEAT_DATA_INVALID", str(rel))
    try:
        return (Path(root) / rel).read_bytes()
    except OSError:
        raise PackChainError("SEAT_DATA_INVALID", rel) from None


def _json(raw: bytes, rel: str):
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise PackChainError("SEAT_DATA_INVALID", rel) from None


def check_index(doc) -> None:
    """Raises PackChainError(SEAT_DATA_INVALID) unless doc has the form of the index."""
    bad = PackChainError("SEAT_DATA_INVALID", INDEX_FILE)
    if not isinstance(doc, dict) or list(doc) != ["schema", "default", "packs"] or doc["schema"] != INDEX_SCHEMA:
        raise bad
    packs = doc["packs"]
    if not isinstance(packs, list) or not packs:
        raise bad
    seen = set()
    for e in packs:
        if not isinstance(e, dict) or tuple(e) != INDEX_ENTRY_KEYS:
            raise bad
        pid = e["pack_id"]
        if not isinstance(pid, str) or not PACK_ID.match(pid) or pid in seen:
            raise bad
        seen.add(pid)
        if e["kind"] not in PACK_KINDS or e["status"] not in PACK_STATUSES:
            raise bad
        if e["manifest"] != "packs/" + pid + "/" + MANIFEST_NAME:
            raise bad
        if not isinstance(e["manifest_sha256"], str) or not _SHA.match(e["manifest_sha256"]):
            raise bad
        if e["replay"] is not None and not safe_rel(e["replay"]):
            raise bad
    default = [e for e in packs if e["pack_id"] == doc["default"]]
    if len(default) != 1 or default[0]["kind"] != "seat" or default[0]["status"] != "active":
        raise bad


def read_index(root) -> dict:
    doc = _json(_read(root, INDEX_FILE), INDEX_FILE)
    check_index(doc)
    return doc


def index_entry(index: Mapping, pack_id: str) -> dict:
    for e in index["packs"]:
        if e["pack_id"] == pack_id:
            return e
    raise PackChainError("PACK_UNKNOWN", pack_id)


def check_manifest(m, entry: Mapping) -> None:
    """Raises PackChainError(SEAT_DATA_INVALID) unless m is a manifest of the form the index entry names."""
    rel = entry["manifest"]
    bad = PackChainError("SEAT_DATA_INVALID", rel)
    try:
        ok = (m["schema"] == MANIFEST_SCHEMA and m["pack_id"] == entry["pack_id"] and m["kind"] == entry["kind"]
              and isinstance(m["release_label"], str) and m["release_label"]
              and isinstance(m["created"], str) and _DATE.match(m["created"])
              and (m["parent_pack_id"] is None or (isinstance(m["parent_pack_id"], str)
                                                   and PACK_ID.match(m["parent_pack_id"])
                                                   and m["parent_pack_id"] != m["pack_id"]))
              and m["update_method"] in UPDATE_METHODS
              and isinstance(m["changelog"], list) and m["changelog"]
              and all(isinstance(x, str) and x for x in m["changelog"])
              and m["unsigned"] is True and m["not_a_credential"] is True
              and isinstance(m["files"], dict) and m["files"])
        for name, f in (m["files"].items() if ok else ()):
            ok = ok and isinstance(name, str) and isinstance(f, dict) and safe_rel(f.get("path")) \
                and isinstance(f.get("sha256"), str) and bool(_SHA.match(f["sha256"]))
        if ok and m["kind"] == "seat":
            levels = m["levels"]
            ok = (all(k in m["files"] for k in SEAT_FILE_KEYS)
                  and type(m["release_no"]) is int and m["release_no"] >= 1
                  and m["files"]["table"].get("release_no") == m["release_no"]
                  and isinstance(levels, list) and levels and levels == sorted(set(levels))
                  and all(type(x) is int for x in levels)
                  and isinstance(m["expected"], dict) and tuple(m["expected"]) == EXPECTED_KEYS
                  and all(type(v) is int and v >= 0 for v in m["expected"].values())
                  and isinstance(m["steps_from_allowed"], list) and m["steps_from_allowed"]
                  and all(isinstance(x, str) and x for x in m["steps_from_allowed"])
                  and m["calibration_version_format"] in VERSION_FORMATS
                  and isinstance(m["seat_status"], list)
                  and isinstance(m["bayes_update"], (dict, type(None))))
            for s in (m["seat_status"] if ok else ()):
                ok = ok and (isinstance(s, dict) and isinstance(s.get("identity"), str)
                             and s.get("status") in SEAT_STATUSES and isinstance(s.get("levels"), list)
                             and bool(s["levels"]) and all(type(x) is int for x in s["levels"])
                             and isinstance(s.get("reason"), str) and bool(s["reason"])
                             and (s.get("effective") is None or isinstance(s.get("effective"), str))
                             and (s.get("replaced_by") is None or isinstance(s.get("replaced_by"), str)))
    except (KeyError, TypeError, AttributeError):
        ok = False
    if not ok:
        raise bad


def read_manifest(root, entry: Mapping) -> tuple:
    """(manifest, its sha256), checked against the index entry."""
    rel = entry["manifest"]
    raw = _read(root, rel)
    got = sha256_bytes(raw)
    if got != entry["manifest_sha256"]:
        raise PackChainError("SEAT_DATA_PIN_MISMATCH", rel)
    m = _json(raw, rel)
    check_manifest(m, entry)
    return m, got


def load_chain(root, pack_id: Optional[str] = None, *, seat_only: bool = True) -> tuple:
    """(index, entry, manifest, manifest_sha256) of one pack, the default pack when pack_id is None."""
    index = read_index(root)
    pid = index["default"] if pack_id is None else pack_id
    if not isinstance(pid, str):
        raise PackChainError("PACK_UNKNOWN", repr(pid)[:60])
    entry = index_entry(index, pid)
    if seat_only and entry["kind"] != "seat":
        raise PackChainError("PACK_UNKNOWN", pid)
    manifest, msha = read_manifest(root, entry)
    return index, entry, manifest, msha


def read_pack_file(root, manifest: Mapping, key: str, path=None) -> bytes:
    """The bytes of one file of a pack, checked against the manifest. path, when given, is read in place of the
    manifest's path (the bytes must still match)."""
    f = manifest["files"][key]
    raw = _read(root, f["path"]) if path is None else _read_abs(Path(path), f["path"])
    if sha256_bytes(raw) != f["sha256"]:
        raise PackChainError("SEAT_DATA_PIN_MISMATCH", f["path"])
    return raw


def _read_abs(path: Path, rel: str) -> bytes:
    try:
        return path.read_bytes()
    except OSError:
        raise PackChainError("SEAT_DATA_INVALID", rel) from None


def verify_all_files(root, manifest: Mapping) -> list:
    """[(key, path)] of every file of the pack, each checked against the manifest. Raises PackChainError."""
    out = []
    for key in manifest["files"]:
        read_pack_file(root, manifest, key)
        out.append((key, manifest["files"][key]["path"]))
    return out


def default_pack_id(root) -> str:
    return read_index(root)["default"]


__all__ = ["INDEX_FILE", "INDEX_SCHEMA", "MANIFEST_SCHEMA", "MANIFEST_NAME", "PACK_KINDS", "PACK_STATUSES",
           "SEAT_STATUSES", "UPDATE_METHODS", "VERSION_FORMATS", "SEAT_FILE_KEYS", "EXPECTED_KEYS",
           "INDEX_ENTRY_KEYS", "PACK_ID", "PackChainError", "sha256_bytes", "safe_rel", "check_index", "read_index",
           "index_entry", "check_manifest", "read_manifest", "load_chain", "read_pack_file", "verify_all_files",
           "default_pack_id"]
