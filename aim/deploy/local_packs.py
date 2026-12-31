# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Strictly offline local calibration-pack store.

Shipped packs stay in the frozen repository packs/ tree. Customer packs install
into a local store (default ~/.aim-deploy/packs/, override AIM_PACKS_DIR).
Verification is local-file only: no network, no telemetry, no XLNC server.
Local-store signatures verify against XLNC_TRUSTED_PUBLIC_KEYS (or an explicit
trusted_keys map for tests). XLNC_PACK_PUBLIC_KEY and --public-key are ignored.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shutil
import stat
import tempfile
import unicodedata
import zipfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Mapping, Optional

from aim.deploy import pack_index as PI
from aim.deploy._build import VERSION as APP_VERSION
from aim.deploy.pack_signature import (
    STATUS_COMMUNITY,
    STATUS_SIGNED_CURRENT,
    STATUS_SIGNED_UPDATE,
    XLNC_TRUSTED_PUBLIC_KEYS,
    verify_ed25519,
)
LEVELS = (8, 9, 10, 11, 12)
_APP_VERSION_RE = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+\Z")
ITEM_BANK_IDS = ("mhc_passive_narrowband_v3", "mhc_canonical_items_v1")
ITEM_BANK_FILES = {
    "mhc_passive_narrowband_v3": Path("data") / "mhc_passive_narrowband_v3.json",
    "mhc_canonical_items_v1": Path("data") / "mhc_canonical_items_v1.json",
}


def shipped_repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def parse_app_version(text: str) -> tuple:
    if not isinstance(text, str) or not _APP_VERSION_RE.match(text):
        raise LocalPackError("PACK_SCALE_INVALID", "min_app_version must be three dotted integers.")
    return tuple(int(part) for part in text.split("."))


def check_min_app_version(scale: Mapping) -> None:
    required = parse_app_version(scale.get("min_app_version"))
    if parse_app_version(APP_VERSION) < required:
        raise LocalPackError("PACK_APP_TOO_OLD", "This pack needs a newer AIM Deploy than this app.")


def check_item_bank(scale: Mapping, repo_root: Optional[Path] = None) -> None:
    declared = scale.get("item_bank")
    if declared is None:
        return
    if not isinstance(declared, Mapping):
        raise LocalPackError("PACK_SCALE_INVALID", "SCALE.json item_bank must be an object.")
    bank_id = declared.get("passive_bank_id")
    digest = declared.get("sha256")
    if bank_id not in ITEM_BANK_IDS or not isinstance(digest, str) or not _SHA.match(digest):
        raise LocalPackError("PACK_ITEM_BANK_UNKNOWN", "SCALE.json item_bank is not a known shipped bank.")
    repo = shipped_repo_root() if repo_root is None else Path(repo_root)
    path = repo / ITEM_BANK_FILES[bank_id]
    try:
        got = _sha256_file(path)
    except OSError:
        raise LocalPackError("PACK_ITEM_BANK_UNKNOWN", "The declared item bank file is missing.") from None
    if got != digest:
        raise LocalPackError("PACK_ITEM_BANK_UNKNOWN", "SCALE.json item_bank sha256 does not match the shipped bank.")

REGISTRY_SCHEMA = "aim.deploy.local_pack_registry.v1"
SCALE_SCHEMA = "aim.deploy.pack_scale.v1"
INDEX_LOCAL_NAME = "packs/INDEX.local.json"
HISTORY_NAME = "selection_history.jsonl"
SELECTION_SOURCES = ("cli", "ui", "mcp")
SOURCE_NOT_STATED = "not stated"
DEFAULT_SCALE_ID = "mhc"
DEFAULT_SCALE_NAME = "Model of Hierarchical Complexity (MHC)"
ENGINE_SEAT_V1 = "seat_v1"
STORE_ENV = "AIM_PACKS_DIR"
SIGNATURE_FILE = "SIGNATURE.json"
SUMS_NAME = "SHA256SUMS"
SCALE_NAME = "SCALE.json"
MANIFEST_NAME = "MANIFEST.json"

MAX_ZIP_ENTRIES = 256
MAX_COMPRESSED_BYTES = 32 * 1024 * 1024
MAX_UNPACKED_BYTES = 64 * 1024 * 1024
MAX_COMPRESSION_RATIO = 100

TRUST_SIGNED = "SIGNED"
TRUST_UNSIGNED = "UNSIGNED"
TRUST_UNVERIFIED = "UNVERIFIED"
STATUS_UNSIGNED = STATUS_COMMUNITY
STATUS_FAILED = "FAILED VERIFICATION"

# What the text of an unsigned pack may not say about itself. The word stems cover certificate and accreditation too.
MAX_LABEL_CHARS = 120
BARRED_LABEL_WORDS = ("certified", "certificat", "validated", "credential", "accredit")

_SHA = re.compile(r"[0-9a-f]{64}\Z")
_SCALE_ID = re.compile(r"[a-z0-9][a-z0-9_.-]{0,63}\Z")
_HEX32 = re.compile(r"[0-9a-f]{64}\Z")
_HEX64 = re.compile(r"[0-9a-f]{128}\Z")

SIGNATURE_FIELDS = (
    "signature_ed25519", "key_id", "issued_at_utc", "valid_until_utc", "tier", "signed_sha256",
)
SCALE_KEYS = (
    "schema", "pack_id", "scale_id", "scale_name", "calibration_label",
    "calibration_revision", "supersedes", "levels", "engine", "publisher",
    "min_app_version",
)


class LocalPackError(ValueError):
    """A local-pack refusal. code is a stable identifier; message is one sentence."""

    def __init__(self, code: str, message: str):
        self.code = code
        self.message = message
        super().__init__(code + ": " + message)


def default_store_dir() -> Path:
    override = os.environ.get(STORE_ENV)
    if isinstance(override, str) and override.strip():
        return Path(override.strip()).expanduser()
    return Path.home() / ".aim-deploy" / "packs"


def store_dir(store_dir: Optional[Path] = None) -> Path:
    return Path(store_dir) if store_dir is not None else default_store_dir()


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _utc_stamp(when: Optional[datetime] = None) -> str:
    stamp = _utc_now() if when is None else when
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_utc(text: str) -> datetime:
    if not isinstance(text, str) or not text:
        raise LocalPackError("PACK_SIGNATURE_INVALID", "A signature timestamp is missing.")
    stamp = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        got = datetime.fromisoformat(stamp)
    except ValueError:
        raise LocalPackError("PACK_SIGNATURE_INVALID", "A signature timestamp is not an ISO-8601 instant.") from None
    if got.tzinfo is None:
        raise LocalPackError("PACK_SIGNATURE_INVALID", "A signature timestamp has no time zone.")
    return got.astimezone(timezone.utc)


def _sha256_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _sha256_file(path: Path) -> str:
    return _sha256_bytes(path.read_bytes())


def _read_json(path: Path, code: str) -> dict:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        raise LocalPackError(code, "%s could not be read as JSON." % path.name) from None
    if not isinstance(doc, dict):
        raise LocalPackError(code, "%s is not a JSON object." % path.name)
    return doc


def _dumps(doc) -> str:
    return json.dumps(doc, indent=1, ensure_ascii=True, allow_nan=False) + "\n"


def _trusted_map(trusted_keys: Optional[Mapping[str, str]]) -> dict:
    src = XLNC_TRUSTED_PUBLIC_KEYS if trusted_keys is None else trusted_keys
    out = {}
    for key_id, hex_key in dict(src).items():
        if not isinstance(key_id, str) or not key_id:
            raise LocalPackError("NO_TRUSTED_KEY", "A trusted key id is missing.")
        if not isinstance(hex_key, str) or not _HEX32.match(hex_key):
            raise LocalPackError("NO_TRUSTED_KEY", "A trusted public key is not 32-byte hex.")
        out[key_id] = hex_key
    return out


def _hex_bytes(text: str, size: int, code: str) -> bytes:
    try:
        raw = bytes.fromhex(text)
    except ValueError:
        raise LocalPackError(code, "A hex field is not valid hex.") from None
    if len(raw) != size:
        raise LocalPackError(code, "A hex field has the wrong length.")
    return raw


def shipped_index(repo_root: Optional[Path] = None) -> dict:
    root = shipped_repo_root() if repo_root is None else Path(repo_root)
    return PI.read_index(root)


def shipped_pack_ids(repo_root: Optional[Path] = None) -> set:
    return {e["pack_id"] for e in shipped_index(repo_root)["packs"]}


def _is_within(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except (OSError, ValueError):
        return False


def _safe_zip_name(name: str) -> str:
    if not isinstance(name, str) or not name:
        raise LocalPackError("PACK_ARCHIVE_UNSAFE", "An archive entry has an empty name.")
    if "\\" in name:
        raise LocalPackError("PACK_ARCHIVE_UNSAFE", "An archive entry uses a backslash.")
    if name.startswith("/") or name.startswith("\\"):
        raise LocalPackError("PACK_ARCHIVE_UNSAFE", "An archive entry has an absolute path.")
    if len(name) >= 2 and name[1] == ":":
        raise LocalPackError("PACK_ARCHIVE_UNSAFE", "An archive entry has an absolute path.")
    parts = PurePosixPath(name).parts
    if any(part in ("", ".", "..") for part in parts):
        raise LocalPackError("PACK_ARCHIVE_UNSAFE", "An archive entry has a path traversal segment.")
    if PurePosixPath(name).is_absolute():
        raise LocalPackError("PACK_ARCHIVE_UNSAFE", "An archive entry has an absolute path.")
    return name


def _zip_is_symlink(info: zipfile.ZipInfo) -> bool:
    mode = (info.external_attr >> 16) & 0xFFFF
    if stat.S_ISLNK(mode):
        return True
    if info.create_system == 3 and stat.S_ISLNK(mode):
        return True
    return False


def _zip_is_hardlink_or_special(info: zipfile.ZipInfo) -> bool:
    mode = (info.external_attr >> 16) & 0xFFFF
    if mode == 0:
        return False
    if stat.S_ISLNK(mode) or stat.S_ISCHR(mode) or stat.S_ISBLK(mode) or stat.S_ISFIFO(mode) or stat.S_ISSOCK(mode):
        return True
    return False


def check_zip_safety(archive: Path) -> None:
    """Refuse an unsafe .aimpack before any extraction."""
    archive = Path(archive)
    try:
        size = archive.stat().st_size
    except OSError:
        raise LocalPackError("PACK_UNREADABLE", "The pack archive could not be read.") from None
    if size > MAX_COMPRESSED_BYTES:
        raise LocalPackError("PACK_ARCHIVE_TOO_LARGE", "The compressed pack is larger than 32 MiB.")
    try:
        zf = zipfile.ZipFile(archive, "r")
    except (OSError, zipfile.BadZipFile):
        raise LocalPackError("PACK_ARCHIVE_INVALID", "The pack archive is not a readable zip.") from None
    with zf:
        infos = zf.infolist()
        if len(infos) > MAX_ZIP_ENTRIES:
            raise LocalPackError("PACK_ARCHIVE_UNSAFE", "The archive has more than 256 entries.")
        seen = set()
        unpacked = 0
        for info in infos:
            name = info.filename
            _safe_zip_name(name.rstrip("/") if name.endswith("/") else name)
            if name in seen:
                raise LocalPackError("PACK_ARCHIVE_UNSAFE", "The archive has a duplicate entry.")
            seen.add(name)
            if info.flag_bits & 0x1:
                raise LocalPackError("PACK_ARCHIVE_UNSAFE", "Encrypted archive entries are refused.")
            if _zip_is_symlink(info) or _zip_is_hardlink_or_special(info):
                raise LocalPackError("PACK_ARCHIVE_UNSAFE", "Symlinks and hardlinks are refused.")
            if info.file_size < 0 or info.compress_size < 0:
                raise LocalPackError("PACK_ARCHIVE_UNSAFE", "An archive entry has an invalid size.")
            unpacked += info.file_size
            if unpacked > MAX_UNPACKED_BYTES:
                raise LocalPackError("PACK_ARCHIVE_TOO_LARGE", "The unpacked pack is larger than 64 MiB.")
            compressed = info.compress_size if info.compress_size > 0 else 1
            if info.file_size > 0 and (info.file_size / compressed) > MAX_COMPRESSION_RATIO:
                raise LocalPackError("PACK_ARCHIVE_BOMB", "An archive entry exceeds the compression-ratio limit.")
        if size > 0 and unpacked / max(size, 1) > MAX_COMPRESSION_RATIO and unpacked > 1024 * 1024:
            raise LocalPackError("PACK_ARCHIVE_BOMB", "The archive exceeds the compression-ratio limit.")


def _extract_zip(archive: Path, dest: Path) -> None:
    check_zip_safety(archive)
    dest.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive, "r") as zf:
        for info in zf.infolist():
            name = info.filename
            target_name = name.rstrip("/") if name.endswith("/") else name
            _safe_zip_name(target_name)
            target = dest / target_name
            if not _is_within(target, dest) and target != dest:
                raise LocalPackError("PACK_ARCHIVE_UNSAFE", "An archive entry escaped the staging folder.")
            if name.endswith("/"):
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out, 1024 * 64)


def _copy_unpacked(src: Path, dest: Path) -> None:
    src = Path(src)
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    file_count = 0
    unpacked = 0
    for dirpath, dirnames, filenames in os.walk(src, followlinks=False):
        current = Path(dirpath)
        if current.is_symlink():
            raise LocalPackError("PACK_ARCHIVE_UNSAFE", "Symlinks are refused.")
        for name in list(dirnames) + list(filenames):
            path = current / name
            if path.is_symlink():
                raise LocalPackError("PACK_ARCHIVE_UNSAFE", "Symlinks are refused.")
            rel = path.relative_to(src).as_posix()
            if "\\" in rel or ".." in PurePosixPath(rel).parts:
                raise LocalPackError("PACK_ARCHIVE_UNSAFE", "An unpacked path is unsafe.")
        for name in filenames:
            path = current / name
            if path.is_symlink() or not path.is_file():
                raise LocalPackError("PACK_ARCHIVE_UNSAFE", "Only regular files may be installed.")
            file_count += 1
            if file_count > MAX_ZIP_ENTRIES:
                raise LocalPackError("PACK_ARCHIVE_UNSAFE", "The pack has more than 256 files.")
            size = path.stat().st_size
            unpacked += size
            if unpacked > MAX_UNPACKED_BYTES:
                raise LocalPackError("PACK_ARCHIVE_TOO_LARGE", "The unpacked pack is larger than 64 MiB.")
            rel = path.relative_to(src)
            target = dest / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target, follow_symlinks=False)


def _find_pack_root(tree: Path) -> tuple:
    """Return (repo_shaped_root, pack_id). Accept a repo-shaped tree or a pack folder."""
    tree = Path(tree)
    packs = tree / "packs"
    if packs.is_dir():
        candidates = [p for p in packs.iterdir() if p.is_dir() and (p / MANIFEST_NAME).is_file()]
        if len(candidates) == 1:
            return tree, candidates[0].name
        if (tree / "packs" / "INDEX.json").is_file() or (tree / "packs" / "INDEX.local.json").is_file():
            index_path = tree / "packs" / "INDEX.json"
            if not index_path.is_file():
                index_path = tree / "packs" / "INDEX.local.json"
            doc = _read_json(index_path, "PACK_MANIFEST_INVALID")
            pid = doc.get("default")
            if isinstance(pid, str) and (tree / "packs" / pid / MANIFEST_NAME).is_file():
                return tree, pid
        raise LocalPackError("PACK_LAYOUT_INVALID", "The pack tree must contain exactly one packs/<pack_id>/ folder.")
    if (tree / MANIFEST_NAME).is_file():
        manifest = _read_json(tree / MANIFEST_NAME, "PACK_MANIFEST_INVALID")
        pid = manifest.get("pack_id")
        if not isinstance(pid, str) or not PI.PACK_ID.match(pid):
            raise LocalPackError("PACK_MANIFEST_INVALID", "MANIFEST.json has no valid pack_id.")
        return tree, pid
    nested = [p for p in tree.iterdir() if p.is_dir() and (p / MANIFEST_NAME).is_file()]
    if len(nested) == 1:
        return nested[0], nested[0].name
    raise LocalPackError("PACK_LAYOUT_INVALID", "The pack folder has no MANIFEST.json.")


def _normalize_to_repo_shape(src_root: Path, pack_id: str, dest_root: Path) -> Path:
    """Copy a verified or staging tree into dest_root as a repo-shaped tree. Returns dest_root."""
    src_root = Path(src_root)
    dest_root = Path(dest_root)
    dest_root.mkdir(parents=True, exist_ok=True)
    if (src_root / "packs" / pack_id / MANIFEST_NAME).is_file():
        _copy_unpacked(src_root, dest_root)
        return dest_root
    pack_src = src_root if (src_root / MANIFEST_NAME).is_file() else src_root / pack_id
    pack_dest = dest_root / "packs" / pack_id
    pack_dest.mkdir(parents=True, exist_ok=True)
    for dirpath, dirnames, filenames in os.walk(pack_src, followlinks=False):
        current = Path(dirpath)
        rel_dir = current.relative_to(pack_src)
        for name in filenames:
            src = current / name
            if src.is_symlink() or not src.is_file():
                raise LocalPackError("PACK_ARCHIVE_UNSAFE", "Only regular files may be installed.")
            if rel_dir.as_posix() in (".", "") and name in ("INDEX.json", "INDEX.local.json"):
                continue
            target = pack_dest / rel_dir / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, target, follow_symlinks=False)
    data_src = src_root / "data"
    if data_src.is_dir():
        _copy_unpacked(data_src, dest_root / "data")
    parent_data = src_root.parent / "data"
    if not (dest_root / "data").exists() and parent_data.is_dir() and src_root.name == pack_id:
        _copy_unpacked(parent_data, dest_root / "data")
    return dest_root


def _iter_files(root: Path) -> list:
    out = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        current = Path(dirpath)
        if current.is_symlink():
            raise LocalPackError("PACK_ARCHIVE_UNSAFE", "Symlinks are refused.")
        dirnames[:] = [d for d in dirnames if not (current / d).is_symlink()]
        for name in filenames:
            path = current / name
            if path.is_symlink() or not path.is_file():
                raise LocalPackError("PACK_ARCHIVE_UNSAFE", "Only regular files are allowed in a pack.")
            out.append(path)
    return out


def _rel(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()


def canonical_signed_sums(root: Path, pack_id: str) -> bytes:
    """Canonical SIGNED_SUMS: every signed file except SIGNATURE.json, SHA256SUMS, and generated indexes."""
    root = Path(root)
    skip = {
        "packs/%s/%s" % (pack_id, SIGNATURE_FILE),
        "packs/%s/%s" % (pack_id, SUMS_NAME),
        "packs/INDEX.json",
        INDEX_LOCAL_NAME,
    }
    rows = []
    for path in _iter_files(root):
        rel = _rel(root, path)
        if rel in skip:
            continue
        if not PI.safe_rel(rel):
            raise LocalPackError("PACK_ARCHIVE_UNSAFE", "A pack path is unsafe.")
        rows.append((_sha256_file(path), rel))
    rows.sort(key=lambda item: item[1])
    body = "".join("%s  %s\n" % (digest, rel) for digest, rel in rows)
    return body.encode("utf-8")


def _parse_sums(raw: bytes) -> dict:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise LocalPackError("PACK_HASH_MISMATCH", "SHA256SUMS is not UTF-8.") from None
    out = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        if "  " not in line:
            raise LocalPackError("PACK_HASH_MISMATCH", "SHA256SUMS has a malformed line.")
        digest, rel = line.split("  ", 1)
        if not _SHA.match(digest) or not rel or rel in out:
            raise LocalPackError("PACK_HASH_MISMATCH", "SHA256SUMS has a malformed or duplicate line.")
        out[rel] = digest
    return out


def _sums_lookup(sums: Mapping[str, str], pack_id: str, rel: str) -> Optional[str]:
    if rel in sums:
        return sums[rel]
    prefix = "packs/%s/" % pack_id
    if rel.startswith(prefix):
        short = rel[len(prefix):]
        if short in sums:
            return sums[short]
    return None


def _default_scale(pack_id: str, manifest: Mapping) -> dict:
    return {
        "schema": SCALE_SCHEMA,
        "pack_id": pack_id,
        "scale_id": DEFAULT_SCALE_ID,
        "scale_name": DEFAULT_SCALE_NAME,
        "calibration_label": manifest.get("release_label") or pack_id,
        "calibration_revision": str(manifest.get("release_no") or ""),
        "supersedes": [],
        "levels": list(manifest.get("levels") or list(LEVELS)),
        "engine": ENGINE_SEAT_V1,
        "publisher": "XLNC",
        "min_app_version": "2.0.0",
    }


def check_scale(doc: Mapping, pack_id: str, manifest: Mapping) -> dict:
    if not isinstance(doc, Mapping):
        raise LocalPackError("PACK_SCALE_INVALID", "SCALE.json is not a JSON object.")
    if doc.get("schema") != SCALE_SCHEMA:
        raise LocalPackError("PACK_SCHEMA_UNSUPPORTED", "SCALE.json schema is not aim.deploy.pack_scale.v1.")
    if doc.get("pack_id") != pack_id:
        raise LocalPackError("PACK_SCALE_INVALID", "SCALE.json pack_id does not match the pack folder.")
    scale_id = doc.get("scale_id")
    if not isinstance(scale_id, str) or not _SCALE_ID.match(scale_id):
        raise LocalPackError("PACK_SCALE_INVALID", "SCALE.json scale_id is invalid.")
    for key in ("scale_name", "calibration_label", "publisher", "min_app_version"):
        if not isinstance(doc.get(key), str) or not doc.get(key):
            raise LocalPackError("PACK_SCALE_INVALID", "SCALE.json is missing %s." % key)
    if not isinstance(doc.get("calibration_revision"), (str, int)) or doc.get("calibration_revision") in ("", None):
        raise LocalPackError("PACK_SCALE_INVALID", "SCALE.json calibration_revision is missing.")
    supersedes = doc.get("supersedes")
    if not isinstance(supersedes, list) or any(not isinstance(x, str) or not PI.PACK_ID.match(x) for x in supersedes):
        raise LocalPackError("PACK_SCALE_INVALID", "SCALE.json supersedes must be a list of pack ids.")
    levels = doc.get("levels")
    if (not isinstance(levels, list) or not levels
            or any(type(x) is not int for x in levels)
            or levels != sorted(set(levels))
            or any(x not in LEVELS for x in levels)):
        raise LocalPackError("PACK_LEVELS_UNSUPPORTED", "SCALE.json levels must be unique sorted values within 8-12.")
    manifest_levels = manifest.get("levels")
    if isinstance(manifest_levels, list) and list(levels) != list(manifest_levels):
        if not set(levels) <= set(LEVELS) or not set(manifest_levels) <= set(levels):
            raise LocalPackError("PACK_LEVELS_UNSUPPORTED", "SCALE.json levels must match the pack levels within 8-12.")
    if doc.get("engine") != ENGINE_SEAT_V1:
        raise LocalPackError("PACK_SCALE_INVALID", "SCALE.json engine must be seat_v1.")
    parse_app_version(doc.get("min_app_version"))
    if "item_bank" in doc:
        declared = doc.get("item_bank")
        if not isinstance(declared, Mapping):
            raise LocalPackError("PACK_SCALE_INVALID", "SCALE.json item_bank must be an object.")
        bank_id = declared.get("passive_bank_id")
        digest = declared.get("sha256")
        if not isinstance(bank_id, str) or not bank_id or not isinstance(digest, str) or not _SHA.match(digest):
            raise LocalPackError("PACK_SCALE_INVALID", "SCALE.json item_bank is missing passive_bank_id or sha256.")
    return dict(doc)


def label_problem(field: str, text) -> Optional[str]:
    """One plain sentence when an unsigned pack may not use this text as a label, else None."""
    text = str(text)
    if len(text) > MAX_LABEL_CHARS:
        return "%s is longer than %d characters." % (field, MAX_LABEL_CHARS)
    if any(unicodedata.category(ch)[0] == "C" or unicodedata.category(ch) in ("Zl", "Zp") for ch in text):
        return "%s has a control or invisible character." % field
    plain = unicodedata.normalize("NFKC", text).casefold()
    if any(word in plain for word in BARRED_LABEL_WORDS):
        return "%s of an unsigned pack may not use the words certified, validated, credential or accredited." % field
    if field == "publisher" and "xlnc" in plain:
        return "The publisher of an unsigned pack may not be XLNC."
    return None


def _check_unsigned_labels(scale: Mapping, manifest: Mapping) -> None:
    """Every text of an unsigned pack that a result, a list or a verify output shows."""
    fields = [("release_label", manifest["release_label"])]
    fields += [(key, scale[key]) for key in (
        "pack_id", "scale_id", "scale_name", "calibration_label", "calibration_revision", "publisher")]
    fields += [("The name of the %s file" % key, Path(manifest["files"][key]["path"]).name)
               for key in PI.SEAT_FILE_KEYS]  # shown in calibration_version
    for field, text in fields:
        problem = label_problem(field, text)
        if problem:
            raise LocalPackError("PACK_LABEL_NOT_ALLOWED", problem)


def _one_entry_index(pack_id: str, manifest_sha256: str, kind: str = "seat") -> dict:
    return {
        "schema": PI.INDEX_SCHEMA,
        "default": pack_id,
        "packs": [
            {
                "pack_id": pack_id,
                "kind": kind,
                "manifest": "packs/%s/%s" % (pack_id, MANIFEST_NAME),
                "manifest_sha256": manifest_sha256,
                "status": "active",
                "replay": None,
            }
        ],
    }


def _write_local_index(root: Path, pack_id: str, manifest_sha256: str, kind: str) -> None:
    doc = _one_entry_index(pack_id, manifest_sha256, kind)
    text = json.dumps(doc, indent=1, ensure_ascii=True) + "\n"
    packs = root / "packs"
    packs.mkdir(parents=True, exist_ok=True)
    (packs / "INDEX.json").write_text(text, encoding="utf-8")
    (packs / "INDEX.local.json").write_text(text, encoding="utf-8")


def _calibration_version(manifest: Mapping, manifest_sha: str) -> str:
    fmt = manifest.get("calibration_version_format")
    files = manifest.get("files") or {}
    if fmt == "legacy-1":
        step = files.get("step_values") or {}
        table = files.get("table") or {}
        step_name = Path(str(step.get("path") or "step.json")).name
        table_name = Path(str(table.get("path") or "table.json")).name
        return ("aim-deploy-seats-1:%s@%s+%s@%s" % (
            step_name, str(step.get("sha256") or "")[:16],
            table_name, str(table.get("sha256") or "")[:16]))
    return "aim-deploy-seats-2:%s@%s" % (manifest.get("pack_id"), manifest_sha[:16])


def _identities_total(root: Path, manifest: Mapping) -> Optional[int]:
    expected = manifest.get("expected")
    if isinstance(expected, Mapping) and type(expected.get("n_identities")) is int:
        return expected["n_identities"]
    files = manifest.get("files") or {}
    table = files.get("table") if isinstance(files, Mapping) else None
    if not isinstance(table, Mapping) or not isinstance(table.get("path"), str):
        return None
    path = root / table["path"]
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        release_no = table.get("release_no")
        releases = doc["calibrations"]["releases"]
        release = next(r for r in releases if r.get("release_no") == release_no)
        ids = {row.get("identity") for row in release.get("rows") or []
               if isinstance(row, Mapping) and row.get("seatable") is True and isinstance(row.get("identity"), str)}
        return len(ids)
    except (OSError, ValueError, KeyError, TypeError, StopIteration):
        return None


def _load_scale(pack_dir: Path, pack_id: str, manifest: Mapping, *, required: bool) -> dict:
    path = pack_dir / SCALE_NAME
    if not path.is_file():
        if required:
            raise LocalPackError("PACK_SCALE_INVALID", "SCALE.json is missing.")
        return _default_scale(pack_id, manifest)
    return check_scale(_read_json(path, "PACK_SCALE_INVALID"), pack_id, manifest)


def _signature_status(pack_dir: Path, signed_sums: bytes, trusted: Mapping[str, str],
                      now: Optional[datetime] = None) -> dict:
    path = pack_dir / SIGNATURE_FILE
    if not path.is_file():
        return {
            "trust": TRUST_UNSIGNED,
            "status_label": STATUS_UNSIGNED,
            "key_id": None,
            "valid_until_utc": None,
            "issued_at_utc": None,
            "signed": False,
        }
    doc = _read_json(path, "PACK_SIGNATURE_INVALID")
    missing = [k for k in SIGNATURE_FIELDS if not isinstance(doc.get(k), str) or not doc.get(k)]
    if missing:
        raise LocalPackError("PACK_SIGNATURE_INVALID", "SIGNATURE.json is missing fields.")
    key_id = doc["key_id"]
    if key_id not in trusted:
        raise LocalPackError("NO_TRUSTED_KEY", "SIGNATURE.json key_id is not in the trusted key map.")
    digest = _sha256_bytes(signed_sums)
    if doc["signed_sha256"] != digest:
        raise LocalPackError("PACK_SIGNATURE_INVALID", "signed_sha256 does not match canonical SIGNED_SUMS.")
    public_key = _hex_bytes(trusted[key_id], 32, "NO_TRUSTED_KEY")
    signature = _hex_bytes(doc["signature_ed25519"], 64, "PACK_SIGNATURE_INVALID")
    if not verify_ed25519(public_key, digest.encode("ascii"), signature):
        raise LocalPackError("PACK_SIGNATURE_INVALID", "The Ed25519 signature of this pack is not valid.")
    issued = _parse_utc(doc["issued_at_utc"])
    until = _parse_utc(doc["valid_until_utc"])
    clock = _utc_now() if now is None else now
    if clock.tzinfo is None:
        clock = clock.replace(tzinfo=timezone.utc)
    clock = clock.astimezone(timezone.utc)
    if clock < issued:
        raise LocalPackError("PACK_SIGNATURE_INVALID", "The pack signature is not yet valid.")
    status = STATUS_SIGNED_CURRENT if clock <= until else STATUS_SIGNED_UPDATE
    return {
        "trust": TRUST_SIGNED,
        "status_label": status,
        "key_id": key_id,
        "valid_until_utc": doc["valid_until_utc"],
        "issued_at_utc": doc["issued_at_utc"],
        "signed": True,
    }


def _check_values(root: Path, pack_id: str, manifest: Mapping, manifest_raw: bytes) -> None:
    """Refuse a pack whose numbers cannot be used, or that the canonical loader refuses. Writes nothing under root."""
    from aim.deploy import seat_data as sd
    step_file, table_file = (manifest["files"][key]["path"] for key in PI.SEAT_FILE_KEYS)
    docs = {}
    for path in _iter_files(root):
        rel = _rel(root, path)
        if path.suffix.lower() == ".json" or rel in (step_file, table_file):
            try:
                docs[rel] = PI.strict_json(path.read_bytes(), rel)
            except PI.PackChainError:
                raise LocalPackError("PACK_VALUES_INVALID", "%s is not valid JSON with finite numbers." % path.name
                                     ) from None
    problem = PI.seat_values_problem(docs[step_file], docs[table_file], manifest["release_no"])
    if problem:
        raise LocalPackError("PACK_VALUES_INVALID", problem)
    # The loader needs an index, which a bundle does not carry. The signature was checked before this.
    with tempfile.TemporaryDirectory(prefix="aim-pack-check-") as tmp:
        shaped = Path(tmp)
        _write_local_index(shaped, pack_id, _sha256_bytes(manifest_raw), "seat")
        (shaped / "packs" / pack_id).mkdir()
        (shaped / "packs" / pack_id / MANIFEST_NAME).write_bytes(manifest_raw)
        try:
            sd.load_seat_data(shaped, step_path=root / step_file, table_path=root / table_file, pack_id=pack_id)
        except Exception as exc:
            raise LocalPackError("PACK_VALUES_INVALID", "The seat loader refuses this pack (%s)."
                                 % getattr(exc, "code", type(exc).__name__)) from None


def verify_tree(root: Path, *, allow_unsigned: bool = False, trusted_keys: Optional[Mapping[str, str]] = None,
                repo_root: Optional[Path] = None, require_scale: bool = True,
                now: Optional[datetime] = None, check_reserved: bool = True) -> dict:
    """Verify a repo-shaped pack tree. Returns a structured result; raises LocalPackError on hard refusal."""
    root = Path(root)
    problems = []
    pack_root, pack_id = _find_pack_root(root)
    if pack_root != root or not (root / "packs" / pack_id / MANIFEST_NAME).is_file():
        raise LocalPackError("PACK_LAYOUT_INVALID", "Verification needs a repo-shaped packs/<pack_id>/ tree.")
    if not PI.PACK_ID.match(pack_id):
        raise LocalPackError("PACK_MANIFEST_INVALID", "pack_id is invalid.")
    if check_reserved and pack_id in shipped_pack_ids(repo_root):
        raise LocalPackError("PACK_ID_RESERVED", "This pack_id is reserved by the shipped packs index.")
    pack_dir = root / "packs" / pack_id
    manifest_path = pack_dir / MANIFEST_NAME
    manifest_raw = manifest_path.read_bytes()
    manifest_sha = _sha256_bytes(manifest_raw)
    try:
        manifest = json.loads(manifest_raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise LocalPackError("PACK_MANIFEST_INVALID", "MANIFEST.json could not be read.") from None
    entry = {
        "pack_id": pack_id,
        "kind": manifest.get("kind") if isinstance(manifest, Mapping) else None,
        "manifest": "packs/%s/%s" % (pack_id, MANIFEST_NAME),
        "manifest_sha256": manifest_sha,
        "status": "active",
        "replay": None,
    }
    try:
        PI.check_manifest(manifest, entry)
    except PI.PackChainError:
        raise LocalPackError("PACK_MANIFEST_INVALID", "MANIFEST.json failed the v1 schema check.") from None
    if manifest.get("pack_id") != pack_id:
        raise LocalPackError("PACK_MANIFEST_INVALID", "MANIFEST.json pack_id does not match the folder name.")
    levels = manifest.get("levels") or []
    if any(type(x) is not int or x not in LEVELS for x in levels):
        raise LocalPackError("PACK_LEVELS_UNSUPPORTED", "Pack levels must be within 8-12.")
    scale = _load_scale(pack_dir, pack_id, manifest, required=require_scale)
    check_item_bank(scale, repo_root=repo_root)
    check_min_app_version(scale)
    sums_path = pack_dir / SUMS_NAME
    if not sums_path.is_file():
        raise LocalPackError("PACK_HASH_MISMATCH", "SHA256SUMS is missing.")
    signed_sums = canonical_signed_sums(root, pack_id)
    if sums_path.read_bytes() != signed_sums:
        problems.append("SHA256SUMS does not match canonical SIGNED_SUMS")
    expected_sums = _parse_sums(signed_sums)
    present = {_rel(root, p) for p in _iter_files(root)}
    allowed = set(expected_sums) | {
        "packs/INDEX.json", INDEX_LOCAL_NAME,
        "packs/%s/%s" % (pack_id, SIGNATURE_FILE),
        "packs/%s/%s" % (pack_id, SUMS_NAME),
    }
    for rel in sorted(present - allowed):
        problems.append("extra unlisted file %s" % rel)
    for rel, digest in expected_sums.items():
        path = root / rel
        if not path.is_file():
            problems.append("missing signed file %s" % rel)
        elif _sha256_file(path) != digest:
            problems.append("hash mismatch %s" % rel)
    for key, meta in manifest["files"].items():
        rel = meta["path"]
        path = root / rel
        if not path.is_file():
            problems.append("missing payload %s" % rel)
            continue
        if _sha256_file(path) != meta["sha256"]:
            problems.append("MANIFEST.files mismatch %s" % key)
        if rel not in expected_sums:
            problems.append("SIGNED_SUMS does not cover %s" % rel)
    must = ["packs/%s/%s" % (pack_id, MANIFEST_NAME)]
    if (pack_dir / SCALE_NAME).is_file():
        must.append("packs/%s/%s" % (pack_id, SCALE_NAME))
    for rel in must:
        if rel not in expected_sums:
            problems.append("SIGNED_SUMS does not cover %s" % rel)
    trusted = _trusted_map(trusted_keys)
    try:
        sig = _signature_status(pack_dir, signed_sums, trusted, now=now)
    except LocalPackError:
        raise
    requires_opt_in = sig["trust"] == TRUST_UNSIGNED
    if requires_opt_in:
        _check_unsigned_labels(scale, manifest)
    if not problems:
        _check_values(root, pack_id, manifest, manifest_raw)
    if requires_opt_in and not allow_unsigned:
        problems.append("PACK_UNSIGNED_OPT_IN_REQUIRED")
    ok = not problems
    summary = {
        "ok": ok,
        "problems": problems,
        "pack_id": pack_id,
        "source": "bundle",
        "scale_id": scale["scale_id"],
        "scale_name": scale["scale_name"],
        "release_label": manifest.get("release_label"),
        "publisher": scale["publisher"],
        "calibration_version": _calibration_version(manifest, manifest_sha),
        "levels": list(scale["levels"]),
        "trust": sig["trust"],
        "status_label": sig["status_label"],
        "manifest_sha256": manifest_sha,
        "supersedes": list(scale.get("supersedes") or []),
        "installed_at_utc": None,
        "active": False,
        "removable": True,
        "key_id": sig["key_id"],
        "valid_until_utc": sig["valid_until_utc"],
        "calibrated_identities_total": _identities_total(root, manifest),
        "would_supersede": list(scale.get("supersedes") or []),
        "requires_unsigned_opt_in": requires_opt_in,
        "signed_sha256": _sha256_bytes(signed_sums),
    }
    if not ok:
        code = "PACK_UNSIGNED_OPT_IN_REQUIRED" if problems == ["PACK_UNSIGNED_OPT_IN_REQUIRED"] else "PACK_VERIFY_FAILED"
        if "PACK_UNSIGNED_OPT_IN_REQUIRED" in problems and not allow_unsigned:
            code = "PACK_UNSIGNED_OPT_IN_REQUIRED"
        summary["code"] = code
    return summary


def _empty_registry() -> dict:
    return {"schema": REGISTRY_SCHEMA, "installed": [], "active_by_scale": {}, "removed": []}


def _registry_path(store: Path) -> Path:
    return Path(store) / "registry.json"


def read_registry(store: Optional[Path] = None) -> dict:
    path = _registry_path(store_dir(store))
    if not path.is_file():
        return _empty_registry()
    doc = _read_json(path, "PACK_REGISTRY_INVALID")
    if doc.get("schema") != REGISTRY_SCHEMA:
        raise LocalPackError("PACK_REGISTRY_INVALID", "registry.json schema is not aim.deploy.local_pack_registry.v1.")
    if not isinstance(doc.get("installed"), list) or not isinstance(doc.get("active_by_scale"), dict):
        raise LocalPackError("PACK_REGISTRY_INVALID", "registry.json is missing installed or active_by_scale.")
    if not isinstance(doc.get("removed"), list):
        doc["removed"] = []
    return doc


@contextmanager
def _store_lock(store: Path):
    store = Path(store)
    store.mkdir(parents=True, exist_ok=True)
    lock_path = store / ".lock"
    fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o644)
    try:
        try:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX)
        except ImportError:
            pass
        yield
    finally:
        try:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_UN)
        except ImportError:
            pass
        os.close(fd)


def _atomic_write_registry(store: Path, doc: Mapping) -> None:
    store = Path(store)
    store.mkdir(parents=True, exist_ok=True)
    path = _registry_path(store)
    tmp = store / (".registry-%s.tmp" % secrets.token_hex(8))
    tmp.write_text(_dumps(doc), encoding="utf-8")
    os.replace(str(tmp), str(path))


def _write_selection(store: Path, doc: Mapping, before: Mapping, action: str, source: Optional[str]) -> None:
    """Write the registry, and one line in the selection history of the store for each selection it changes.

    A line holds the UTC time, the source, the action, the scale, and the old and new pack id (null: the shipped
    default). The caller holds the store lock. When the history cannot be written, the selection is not changed."""
    if source is not None and source not in SELECTION_SOURCES:
        raise ValueError("selection_source must be one of " + ", ".join(SELECTION_SOURCES))
    old, new = dict(before.get("active_by_scale") or {}), doc["active_by_scale"]
    lines = [json.dumps({"time_utc": _utc_stamp(), "source": source or SOURCE_NOT_STATED, "action": action,
                         "scale_id": scale_id, "old_pack_id": old.get(scale_id), "new_pack_id": new.get(scale_id)})
             for scale_id in sorted(set(old) | set(new)) if old.get(scale_id) != new.get(scale_id)]
    if not lines:
        _atomic_write_registry(store, doc)
        return
    path = Path(store) / HISTORY_NAME
    try:
        fd = os.open(str(path), os.O_CREAT | os.O_RDWR | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0), 0o644)
    except OSError:
        raise LocalPackError("PACK_REGISTRY_INVALID", "%s in the pack store cannot be written, so the selection was "
                             "not changed." % HISTORY_NAME) from None
    with os.fdopen(fd, "ab", buffering=0) as history:
        size = os.fstat(history.fileno()).st_size
        try:
            history.write(("\n".join(lines) + "\n").encode("ascii"))
            _atomic_write_registry(store, doc)
        except BaseException:
            os.ftruncate(history.fileno(), size)
            raise


def _install_root(store: Path, pack_id: str, manifest_sha256: str) -> Path:
    return Path(store) / pack_id / manifest_sha256[:16]


def _entry_for(registry: Mapping, pack_id: str) -> Optional[dict]:
    for item in registry.get("installed") or []:
        if isinstance(item, Mapping) and item.get("pack_id") == pack_id:
            return dict(item)
    return None


def reverify_installed(pack_id: str, *, store: Optional[Path] = None,
                       trusted_keys: Optional[Mapping[str, str]] = None,
                       repo_root: Optional[Path] = None) -> dict:
    registry = read_registry(store)
    entry = _entry_for(registry, pack_id)
    if entry is None:
        raise LocalPackError("PACK_UNKNOWN", "The local store has no installed pack with that id.")
    root = Path(entry["root"])
    allow_unsigned = entry.get("trust") == TRUST_UNSIGNED
    result = verify_tree(root, allow_unsigned=allow_unsigned, trusted_keys=trusted_keys,
                         repo_root=repo_root, require_scale=True, check_reserved=True)
    if not result["ok"]:
        raise LocalPackError(result.get("code") or "PACK_VERIFY_FAILED",
                             "The installed pack failed re-verification.")
    if result["manifest_sha256"] != entry.get("manifest_sha256"):
        raise LocalPackError("PACK_HASH_MISMATCH", "The installed pack manifest hash changed.")
    return result


def _stage_source(source: Path, staging: Path) -> Path:
    source = Path(source)
    if source.is_file():
        if source.stat().st_size > MAX_COMPRESSED_BYTES:
            raise LocalPackError("PACK_ARCHIVE_TOO_LARGE", "The compressed pack is larger than 32 MiB.")
        extract_dir = staging / "extract"
        _extract_zip(source, extract_dir)
        pack_root, pack_id = _find_pack_root(extract_dir)
        shaped = staging / "tree"
        _normalize_to_repo_shape(pack_root if (pack_root / "packs").is_dir() else extract_dir, pack_id, shaped)
        if not (shaped / "packs" / pack_id).is_dir():
            _normalize_to_repo_shape(extract_dir, pack_id, shaped)
        return shaped
    if source.is_dir():
        copy_dir = staging / "extract"
        _copy_unpacked(source, copy_dir)
        pack_root, pack_id = _find_pack_root(copy_dir)
        shaped = staging / "tree"
        if (copy_dir / "packs" / pack_id / MANIFEST_NAME).is_file():
            _copy_unpacked(copy_dir, shaped)
        else:
            _normalize_to_repo_shape(copy_dir, pack_id, shaped)
        return shaped
    raise LocalPackError("PACK_UNREADABLE", "The pack path is not a file or directory.")


def _to_trash(store: Path, src: Path, pack_id: str) -> Path:
    trash_root = Path(store) / ".trash"
    trash_root.mkdir(parents=True, exist_ok=True)
    dest = trash_root / ("%s-%s" % (_utc_now().strftime("%Y%m%dT%H%M%SZ"), pack_id))
    if dest.exists():
        dest = dest.with_name("%s-%s" % (dest.name, secrets.token_hex(4)))
    if src.exists():
        os.rename(str(src), str(dest))
    return dest


def _same_build(entry: Mapping, result: Mapping) -> bool:
    """True when the installed pack has the same signed files. Records made before signed_sha256 was kept name only
    the manifest."""
    return (entry.get("manifest_sha256") == result["manifest_sha256"]
            and entry.get("scale_id") == result["scale_id"]
            and entry.get("signed_sha256") in (None, result["signed_sha256"]))


def _check_same_id(entry: Optional[Mapping], result: Mapping, replace: bool) -> bool:
    """True when this install replaces another build of an installed pack id. Raises LocalPackError if it may not."""
    if entry is None:
        return False
    if entry.get("trust") != TRUST_UNSIGNED and result["trust"] == TRUST_UNSIGNED:
        raise LocalPackError("UNSIGNED_REPLACES_SIGNED",
                             "An unsigned pack cannot replace the signed pack installed with this id. "
                             "Remove the signed pack first.")
    if _same_build(entry, result):
        return False
    if not replace:
        raise LocalPackError("PACK_ID_IN_USE",
                             "A different build with this pack id is installed. Use --replace to replace it.")
    return True


def verify_bundle(source, *, allow_unsigned: bool = False, trusted_keys: Optional[Mapping[str, str]] = None,
                  store: Optional[Path] = None, repo_root: Optional[Path] = None,
                  now: Optional[datetime] = None) -> dict:
    source = Path(source)
    store_path = store_dir(store)
    staging = store_path / (".staging-verify-%s" % secrets.token_hex(8))
    try:
        staging.mkdir(parents=True, exist_ok=True)
        tree = _stage_source(source, staging)
        result = verify_tree(tree, allow_unsigned=allow_unsigned, trusted_keys=trusted_keys,
                             repo_root=repo_root, require_scale=True, now=now, check_reserved=True)
        result["source"] = "bundle"
        return result
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def install_bundle(source, *, allow_unsigned: bool = False, trusted_keys: Optional[Mapping[str, str]] = None,
                   store: Optional[Path] = None, repo_root: Optional[Path] = None,
                   now: Optional[datetime] = None, replace: bool = False,
                   selection_source: Optional[str] = None) -> dict:
    """Install a pack. It is never selected by this: a build that replaces another one is not active afterwards."""
    store_path = store_dir(store)
    source = Path(source)
    with _store_lock(store_path):
        registry_before = read_registry(store_path)
        staging = store_path / (".staging-%s" % secrets.token_hex(8))
        dest_created = None
        try:
            staging.mkdir(parents=True, exist_ok=True)
            tree = _stage_source(source, staging)
            result = verify_tree(tree, allow_unsigned=allow_unsigned, trusted_keys=trusted_keys,
                                 repo_root=repo_root, require_scale=True, now=now, check_reserved=True)
            if result["requires_unsigned_opt_in"] and not allow_unsigned:
                raise LocalPackError("PACK_UNSIGNED_OPT_IN_REQUIRED",
                                     "An unsigned pack needs an explicit unsigned opt-in.")
            if not result["ok"]:
                raise LocalPackError(result.get("code") or "PACK_VERIFY_FAILED",
                                     "; ".join(result["problems"]) or "Pack verification failed.")
            pack_id = result["pack_id"]
            manifest_sha = result["manifest_sha256"]
            earlier = _entry_for(registry_before, pack_id)
            replaced = _check_same_id(earlier, result, replace)
            active_by_scale = dict(registry_before.get("active_by_scale") or {})
            deselected = sorted(k for k, v in active_by_scale.items() if v == pack_id) if replaced else []
            for scale_id in deselected:
                del active_by_scale[scale_id]
            active = active_by_scale.get(result["scale_id"]) == pack_id
            dest = _install_root(store_path, pack_id, manifest_sha)
            _write_local_index(tree, pack_id, manifest_sha, "seat")
            dest.parent.mkdir(parents=True, exist_ok=True)
            if dest.exists():
                shutil.rmtree(dest)
            os.rename(str(tree), str(dest))
            dest_created = dest
            installed_at = _utc_stamp()
            record = {
                "pack_id": pack_id,
                "manifest_sha256": manifest_sha,
                "root": str(dest),
                "scale_id": result["scale_id"],
                "scale_name": result["scale_name"],
                "release_label": result["release_label"],
                "calibration_version": result["calibration_version"],
                "levels": result["levels"],
                "trust": result["trust"],
                "status_label": result["status_label"],
                "supersedes": result["supersedes"],
                "installed_at_utc": installed_at,
                "active": False,
                "signed_sha256": result["signed_sha256"],
                "key_id": result["key_id"],
                "valid_until_utc": result["valid_until_utc"],
                "calibrated_identities_total": result["calibrated_identities_total"],
            }
            installed = [item for item in registry_before["installed"]
                         if not (isinstance(item, Mapping) and item.get("pack_id") == pack_id)]
            installed.append(record)
            new_reg = {
                "schema": REGISTRY_SCHEMA,
                "installed": installed,
                "active_by_scale": active_by_scale,
                "removed": list(registry_before.get("removed") or []),
            }
            _write_selection(store_path, new_reg, registry_before, "replace", selection_source)
            out = dict(result)
            out["installed_at_utc"] = installed_at
            out["active"] = active
            if replaced:
                out["replaced_manifest_sha256"] = earlier.get("manifest_sha256")
                out["deselected_scales"] = deselected
                out["message"] = "The earlier build with this pack id was replaced and is no longer listed." + (
                    " It was the selected pack for %s, so that selection was cleared and the shipped default is used. "
                    "Run select to use the new build." % ", ".join(deselected) if deselected else "")
                old_root = Path(str(earlier.get("root") or ""))
                if old_root != dest and _is_within(old_root, store_path / pack_id):
                    try:
                        _to_trash(store_path, old_root, pack_id)
                    except OSError:
                        pass  # the new build is installed; the unlisted old folder is harmless
            out["source"] = "local"
            out["ok"] = True
            return out
        except Exception:
            shutil.rmtree(staging, ignore_errors=True)
            registry_now = read_registry(store_path)
            recorded = any(isinstance(item, Mapping) and dest_created is not None
                           and item.get("root") == str(dest_created)
                           for item in registry_now.get("installed") or [])
            if dest_created is not None and dest_created.exists() and not recorded:
                shutil.rmtree(dest_created, ignore_errors=True)
            if registry_now != registry_before:
                _atomic_write_registry(store_path, registry_before)
            raise
        finally:
            shutil.rmtree(staging, ignore_errors=True)


def _shipped_summary(entry: Mapping, repo: Path, registry: Mapping) -> dict:
    manifest, msha = PI.read_manifest(repo, entry)
    pack_dir = repo / "packs" / entry["pack_id"]
    scale = _load_scale(pack_dir, entry["pack_id"], manifest, required=False)
    active_id = (registry.get("active_by_scale") or {}).get(scale["scale_id"])
    default_id = PI.read_index(repo)["default"]
    is_active = (active_id == entry["pack_id"]) or (active_id in (None, "") and entry["pack_id"] == default_id
                                                    and scale["scale_id"] == DEFAULT_SCALE_ID)
    sig_path = pack_dir / SIGNATURE_FILE
    trust = TRUST_UNSIGNED
    status = STATUS_UNSIGNED
    key_id = None
    valid_until = None
    if sig_path.is_file():
        # Shipped listing reports signature fields when present; shipped verification of
        # commercial status remains the existing pack_status path for bundled packs.
        try:
            doc = json.loads(sig_path.read_text(encoding="utf-8"))
            key_id = doc.get("key_id")
            valid_until = doc.get("valid_until_utc")
        except (OSError, ValueError):
            pass
    return {
        "pack_id": entry["pack_id"],
        "source": "shipped",
        "scale_id": scale["scale_id"],
        "scale_name": scale["scale_name"],
        "release_label": manifest.get("release_label"),
        "calibration_version": _calibration_version(manifest, msha),
        "levels": list(manifest.get("levels") or []),
        "trust": trust,
        "status_label": status,
        "manifest_sha256": msha,
        "supersedes": list(scale.get("supersedes") or []),
        "installed_at_utc": None,
        "active": bool(is_active),
        "removable": False,
        "key_id": key_id,
        "valid_until_utc": valid_until,
        "calibrated_identities_total": _identities_total(repo, manifest),
    }


def list_packs(*, store: Optional[Path] = None, repo_root: Optional[Path] = None,
               trusted_keys: Optional[Mapping[str, str]] = None) -> dict:
    repo = shipped_repo_root() if repo_root is None else Path(repo_root)
    store_path = store_dir(store)
    registry = read_registry(store_path)
    packs = []
    index = PI.read_index(repo)
    for entry in index["packs"]:
        if entry["kind"] != "seat":
            continue
        packs.append(_shipped_summary(entry, repo, registry))
    for item in registry.get("installed") or []:
        if not isinstance(item, Mapping):
            continue
        pack_id = item.get("pack_id")
        try:
            verified = reverify_installed(pack_id, store=store_path, trusted_keys=trusted_keys, repo_root=repo)
        except (ValueError, OSError, KeyError, TypeError, AttributeError) as exc:
            # Fail closed: nothing the registry says about trust or freshness is repeated for this pack.
            release_label, scale_name = item.get("release_label"), item.get("scale_name")
            if label_problem("release_label", release_label):
                release_label = None
            if label_problem("scale_name", scale_name):
                scale_name = item.get("scale_id")
            verified = {
                "pack_id": pack_id,
                "source": "local",
                "scale_id": item.get("scale_id"),
                "scale_name": scale_name,
                "release_label": release_label,
                "calibration_version": item.get("calibration_version"),
                "levels": item.get("levels"),
                "trust": TRUST_UNVERIFIED,
                "status_label": STATUS_FAILED,
                "manifest_sha256": item.get("manifest_sha256"),
                "supersedes": item.get("supersedes") or [],
                "key_id": None,
                "valid_until_utc": None,
                "calibrated_identities_total": item.get("calibrated_identities_total"),
                "problems": [getattr(exc, "code", None) or "PACK_UNREADABLE"],
                "ok": False,
            }
        scale_id = verified.get("scale_id")
        active_id = (registry.get("active_by_scale") or {}).get(scale_id)
        packs.append({
            "pack_id": pack_id,
            "source": "local",
            "scale_id": scale_id,
            "scale_name": verified.get("scale_name"),
            "release_label": verified.get("release_label"),
            "calibration_version": verified.get("calibration_version"),
            "levels": verified.get("levels"),
            "ok": verified["ok"],
            "problems": verified["problems"],
            "trust": verified["trust"],
            "status_label": verified["status_label"],
            "manifest_sha256": verified.get("manifest_sha256"),
            "supersedes": verified.get("supersedes") or [],
            "installed_at_utc": item.get("installed_at_utc"),
            "active": active_id == pack_id,
            "removable": True,
            "key_id": verified.get("key_id"),
            "valid_until_utc": verified.get("valid_until_utc"),
            "calibrated_identities_total": verified.get("calibrated_identities_total"),
        })
    return {
        "schema": "aim.deploy.local_pack_list.v1",
        "store": str(store_path),
        "default_shipped": index["default"],
        "active_by_scale": dict(registry.get("active_by_scale") or {}),
        "packs": packs,
    }


def select_pack(scale_id: str, pack_id: Optional[str], *, store: Optional[Path] = None,
                repo_root: Optional[Path] = None, trusted_keys: Optional[Mapping[str, str]] = None,
                selection_source: Optional[str] = None) -> dict:
    if not isinstance(scale_id, str) or not _SCALE_ID.match(scale_id):
        raise LocalPackError("PACK_SCALE_INVALID", "scale_id is invalid.")
    store_path = store_dir(store)
    repo = shipped_repo_root() if repo_root is None else Path(repo_root)
    with _store_lock(store_path):
        registry = read_registry(store_path)
        active = dict(registry.get("active_by_scale") or {})
        if pack_id is None:
            active.pop(scale_id, None)
        else:
            if not isinstance(pack_id, str) or not PI.PACK_ID.match(pack_id):
                raise LocalPackError("PACK_UNKNOWN", "pack_id is invalid.")
            shipped_ids = {e["pack_id"] for e in PI.read_index(repo)["packs"] if e["kind"] == "seat"}
            if pack_id in shipped_ids:
                entry = PI.index_entry(PI.read_index(repo), pack_id)
                manifest, _sha = PI.read_manifest(repo, entry)
                scale = _load_scale(repo / "packs" / pack_id, pack_id, manifest, required=False)
                if scale["scale_id"] != scale_id:
                    raise LocalPackError("PACK_SCALE_INVALID", "That pack is not on the named scale.")
            else:
                verified = reverify_installed(pack_id, store=store_path, trusted_keys=trusted_keys, repo_root=repo)
                if verified["scale_id"] != scale_id:
                    raise LocalPackError("PACK_SCALE_INVALID", "That pack is not on the named scale.")
            active[scale_id] = pack_id
        new_reg = {
            "schema": REGISTRY_SCHEMA,
            "installed": list(registry.get("installed") or []),
            "active_by_scale": active,
            "removed": list(registry.get("removed") or []),
        }
        _write_selection(store_path, new_reg, registry, "select", selection_source)
        return {"ok": True, "scale_id": scale_id, "pack_id": pack_id, "active_by_scale": active}


def remove_pack(pack_id: str, *, store: Optional[Path] = None, repo_root: Optional[Path] = None,
                selection_source: Optional[str] = None) -> dict:
    repo = shipped_repo_root() if repo_root is None else Path(repo_root)
    if pack_id in shipped_pack_ids(repo):
        raise LocalPackError("PACK_SHIPPED_NOT_REMOVABLE", "A shipped pack cannot be removed from the local store.")
    store_path = store_dir(store)
    with _store_lock(store_path):
        registry = read_registry(store_path)
        entry = _entry_for(registry, pack_id)
        if entry is None:
            raise LocalPackError("PACK_UNKNOWN", "The local store has no installed pack with that id.")
        dest = _to_trash(store_path, Path(entry["root"]), pack_id)
        active = dict(registry.get("active_by_scale") or {})
        fell_back = False
        for scale_id, active_id in list(active.items()):
            if active_id == pack_id:
                active.pop(scale_id, None)
                fell_back = True
        removed = list(registry.get("removed") or [])
        removed.append({
            "pack_id": pack_id,
            "manifest_sha256": entry.get("manifest_sha256"),
            "removed_at_utc": _utc_stamp(),
            "trash": str(dest),
        })
        installed = [item for item in registry.get("installed") or []
                     if not (isinstance(item, Mapping) and item.get("pack_id") == pack_id)]
        new_reg = {
            "schema": REGISTRY_SCHEMA,
            "installed": installed,
            "active_by_scale": active,
            "removed": removed,
        }
        try:
            _write_selection(store_path, new_reg, registry, "remove", selection_source)
        except Exception:
            if dest.exists():
                os.replace(str(dest), str(entry["root"]))  # still listed, so its folder goes back
            raise
        return {"ok": True, "pack_id": pack_id, "trash": str(dest), "fell_back_to_shipped": fell_back}


def local_root_for(pack_id: str, *, store: Optional[Path] = None,
                   trusted_keys: Optional[Mapping[str, str]] = None,
                   repo_root: Optional[Path] = None) -> Path:
    reverify_installed(pack_id, store=store, trusted_keys=trusted_keys, repo_root=repo_root)
    entry = _entry_for(read_registry(store), pack_id)
    return Path(entry["root"])


def trusted_key_hex_for_installed(pack_id: str, *, store: Optional[Path] = None,
                                  trusted_keys: Optional[Mapping[str, str]] = None) -> Optional[str]:
    """Public key hex for a verified local signed pack, for the frozen seat_data loader."""
    result = reverify_installed(pack_id, store=store, trusted_keys=trusted_keys)
    key_id = result.get("key_id")
    if not key_id:
        return None
    return _trusted_map(trusted_keys)[key_id]
