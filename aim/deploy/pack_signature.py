# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Ed25519 signature verification and freshness status for calibration packs.

Core stays installable with numpy only: verification uses a pure-Python Ed25519
implementation, and the cryptography package is used when it is already present.
A pack with no signature is COMMUNITY / UNSIGNED. A valid signature inside its
freshness window is SIGNED / CURRENT. A valid signature past valid_until_utc is
SIGNED / UPDATE AVAILABLE. A present but invalid signature is refused.

The key is looked up by the key_id of the signature in XLNC_TRUSTED_PUBLIC_KEYS, the map the local store uses too. A
signature that is valid only under another key, given by hand, is SIGNED BY A NON-XLNC KEY. Every line of SHA256SUMS
must match its file, and the SHA256SUMS of a signed pack must cover MANIFEST.json and every file the manifest lists.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping, Optional

# Built-in XLNC Ed25519 public key (32-byte hex). XLNC_PACK_PUBLIC_KEY or a --public-key flag gives another key to
# verify with, but never the XLNC label.
XLNC_ED25519_PUBLIC_KEY_HEX = "e47937330347aecc18d2f865e6da534215883bf49b67c7ed5898f02e0b140d4e"
XLNC_ED25519_KEY_ID = "xlnc-pack-2026-12-v1"
XLNC_TRUSTED_PUBLIC_KEYS = {XLNC_ED25519_KEY_ID: XLNC_ED25519_PUBLIC_KEY_HEX}
PUBLIC_KEY_ENV = "XLNC_PACK_PUBLIC_KEY"
SIGNATURE_FILE = "SIGNATURE.json"
SUMS_NAME = "SHA256SUMS"
MANIFEST_NAME = "MANIFEST.json"
_SUMS_LINE = re.compile(r"([0-9a-f]{64})  (\S.*)\Z")

STATUS_SIGNED_CURRENT = "SIGNED / CURRENT"
STATUS_SIGNED_UPDATE = "SIGNED / UPDATE AVAILABLE"
STATUS_SIGNED_OTHER = "SIGNED BY A NON-XLNC KEY"
STATUS_COMMUNITY = "COMMUNITY / UNSIGNED"

COMMUNITY_NOTICE = (
    "COMMUNITY / UNSIGNED. Signed, maintained calibration updates and additional "
    "scales are available from XLNC (https://xlnc.co/aim-deploy / matt@xlnc.co)."
)
UPDATE_NOTICE = (
    "SIGNED / UPDATE AVAILABLE. Refresh the calibration pack from XLNC "
    "(https://xlnc.co/aim-deploy / matt@xlnc.co)."
)
CURRENT_NOTICE = "SIGNED / CURRENT"
OTHER_NOTICE = (
    "SIGNED BY A NON-XLNC KEY. The signature matches the public key given with XLNC_PACK_PUBLIC_KEY or --public-key. "
    "That key is not an XLNC key."
)

SIGNATURE_FIELDS = (
    "signature_ed25519", "key_id", "issued_at_utc", "valid_until_utc", "tier", "signed_sha256",
)


class PackSignatureError(ValueError):
    """A present signature that does not verify."""

    def __init__(self, message: str):
        self.message = message
        super().__init__(message)


# --------------------------------------------------------------------------- Ed25519 (RFC 8032), pure Python

_P = 2 ** 255 - 19
_L = 2 ** 252 + 27742317777372353535851937790883648493
_D = (-121665 * pow(121666, _P - 2, _P)) % _P
_I = pow(2, (_P - 1) // 4, _P)


def _sha512(data: bytes) -> bytes:
    return hashlib.sha512(data).digest()


def _inv(x: int) -> int:
    return pow(x, _P - 2, _P)


def _xrecover(y: int) -> int:
    xx = (y * y - 1) * _inv(_D * y * y + 1)
    x = pow(xx, (_P + 3) // 8, _P)
    if (x * x - xx) % _P != 0:
        x = (x * _I) % _P
    if x % 2 != 0:
        x = _P - x
    return x


_BY = (4 * _inv(5)) % _P
_BX = _xrecover(_BY)
_B = (_BX % _P, _BY % _P, 1, (_BX * _BY) % _P)
_IDENT = (0, 1, 1, 0)


def _edwards_add(p, q):
    x1, y1, z1, t1 = p
    x2, y2, z2, t2 = q
    a = ((y1 - x1) * (y2 - x2)) % _P
    b = ((y1 + x1) * (y2 + x2)) % _P
    c = (t1 * 2 * _D * t2) % _P
    d = (z1 * 2 * z2) % _P
    e = (b - a) % _P
    f = (d - c) % _P
    g = (d + c) % _P
    h = (b + a) % _P
    return ((e * f) % _P, (g * h) % _P, (f * g) % _P, (e * h) % _P)


def _scalarmult(p, e: int):
    q = _IDENT
    while e > 0:
        if e & 1:
            q = _edwards_add(q, p)
        p = _edwards_add(p, p)
        e >>= 1
    return q


def _encode_point(p) -> bytes:
    x, y, z, _t = p
    zi = _inv(z)
    x = (x * zi) % _P
    y = (y * zi) % _P
    bits = y | ((x & 1) << 255)
    return bits.to_bytes(32, "little")


def _decode_point(s: bytes):
    if len(s) != 32:
        raise ValueError("point")
    y = int.from_bytes(s, "little") & ((1 << 255) - 1)
    x = _xrecover(y)
    if (x & 1) != ((s[31] >> 7) & 1):
        x = _P - x
    p = (x, y, 1, (x * y) % _P)
    if not _on_curve(p):
        raise ValueError("point")
    return p


def _on_curve(p) -> bool:
    x, y, z, t = p
    zi = _inv(z)
    x = (x * zi) % _P
    y = (y * zi) % _P
    return ((-x * x + y * y - 1 - _D * x * x * y * y) % _P) == 0


def _hint(m: bytes) -> int:
    return int.from_bytes(_sha512(m), "little")


def public_key_from_seed(seed: bytes) -> bytes:
    if len(seed) != 32:
        raise ValueError("seed")
    h = _sha512(seed)
    a = int.from_bytes(h[:32], "little")
    a &= (1 << 254) - 8
    a |= 1 << 254
    return _encode_point(_scalarmult(_B, a))


def sign(seed: bytes, message: bytes) -> bytes:
    """Ed25519 signature of message with a 32-byte seed. Test-only helper."""
    if len(seed) != 32:
        raise ValueError("seed")
    h = _sha512(seed)
    a = int.from_bytes(h[:32], "little")
    a &= (1 << 254) - 8
    a |= 1 << 254
    pk = _encode_point(_scalarmult(_B, a))
    r = _hint(h[32:] + message) % _L
    rp = _encode_point(_scalarmult(_B, r))
    k = _hint(rp + pk + message) % _L
    s = (r + k * a) % _L
    return rp + s.to_bytes(32, "little")


def _verify_pure(public_key: bytes, message: bytes, signature: bytes) -> bool:
    if len(public_key) != 32 or len(signature) != 64:
        return False
    try:
        a = _decode_point(public_key)
        r = _decode_point(signature[:32])
    except ValueError:
        return False
    s = int.from_bytes(signature[32:], "little")
    if s >= _L:
        return False
    k = _hint(signature[:32] + public_key + message) % _L
    left = _scalarmult(_B, s)
    right = _edwards_add(r, _scalarmult(a, k))
    return _encode_point(left) == _encode_point(right)


def verify_ed25519(public_key: bytes, message: bytes, signature: bytes) -> bool:
    """True when signature is a valid Ed25519 signature of message under public_key."""
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        try:
            Ed25519PublicKey.from_public_bytes(public_key).verify(signature, message)
            return True
        except (InvalidSignature, ValueError):
            return False
    except ImportError:
        return _verify_pure(public_key, message, signature)


def generate_seed() -> bytes:
    return os.urandom(32)


# --------------------------------------------------------------------------- pack status

def _hex_bytes(text: str, size: int) -> bytes:
    raw = bytes.fromhex(text)
    if len(raw) != size:
        raise ValueError("hex")
    return raw


def _key_bytes(text: str) -> bytes:
    try:
        return _hex_bytes(text.strip(), 32)
    except ValueError:
        raise PackSignatureError("The Ed25519 public key is not 32-byte hex.") from None


def verification_key(key_id: str, override_hex: Optional[str] = None) -> tuple:
    """(public key, True when it is the trusted XLNC key named key_id). The key given by hand (flag, then env) is the
    one used when there is one; without it, key_id must be in XLNC_TRUSTED_PUBLIC_KEYS."""
    trusted = {name: _key_bytes(text) for name, text in XLNC_TRUSTED_PUBLIC_KEYS.items()}
    for candidate in (override_hex, os.environ.get(PUBLIC_KEY_ENV)):
        if isinstance(candidate, str) and candidate.strip():
            key = _key_bytes(candidate)
            if key in trusted.values() and trusted.get(key_id) != key:
                raise PackSignatureError("The key_id of the pack signature does not name the key given to check it.")
            return key, trusted.get(key_id) == key
    if key_id not in trusted:
        raise PackSignatureError("The key_id of the pack signature is not in the trusted XLNC key map.")
    return trusted[key_id], True


def _parse_utc(text: str) -> datetime:
    if not isinstance(text, str) or not text:
        raise PackSignatureError("A signature timestamp is missing.")
    stamp = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        got = datetime.fromisoformat(stamp)
    except ValueError:
        raise PackSignatureError("A signature timestamp is not an ISO-8601 instant.") from None
    if got.tzinfo is None:
        raise PackSignatureError("A signature timestamp has no time zone.")
    return got.astimezone(timezone.utc)


def _now(now_utc: Optional[datetime] = None) -> datetime:
    if now_utc is None:
        return datetime.now(timezone.utc)
    if now_utc.tzinfo is None:
        return now_utc.replace(tzinfo=timezone.utc)
    return now_utc.astimezone(timezone.utc)


def _signature_doc(pack_dir: Path, manifest: Optional[Mapping]) -> Optional[dict]:
    path = pack_dir / SIGNATURE_FILE
    if path.is_file():
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, ValueError):
            raise PackSignatureError("SIGNATURE.json could not be read.") from None
        if not isinstance(doc, dict):
            raise PackSignatureError("SIGNATURE.json is not a JSON object.")
        return doc
    if isinstance(manifest, Mapping) and any(k in manifest for k in SIGNATURE_FIELDS):
        return {k: manifest.get(k) for k in SIGNATURE_FIELDS}
    return None


def signed_payload(pack_dir: Path, signed_sha256: str) -> bytes:
    """Bytes covered by the signature: the signed_sha256 hex digest of SHA256SUMS."""
    sums = pack_dir / SUMS_NAME
    if not sums.is_file():
        raise PackSignatureError("SHA256SUMS is missing, so the signature cannot be checked.")
    digest = hashlib.sha256(sums.read_bytes()).hexdigest()
    if digest != signed_sha256:
        raise PackSignatureError("signed_sha256 does not match SHA256SUMS.")
    return digest.encode("ascii")


def check_sums(pack_dir) -> set:
    """The files SHA256SUMS lists, as absolute paths. Raises PackSignatureError for a line that does not match its
    file. Names are relative to the pack folder, or to the repository root when the file lists packs/<id>/MANIFEST.json
    (the form of the local store). A pack with no SHA256SUMS lists nothing."""
    pack_dir = Path(os.path.abspath(pack_dir))
    root = pack_dir.parent.parent
    try:
        text = (pack_dir / SUMS_NAME).read_bytes().decode("utf-8")
    except FileNotFoundError:
        return set()
    except (OSError, UnicodeDecodeError):
        raise PackSignatureError("SHA256SUMS could not be read.") from None
    rows = [_SUMS_LINE.match(line) for line in text.split("\n") if line.strip()]
    if None in rows:
        raise PackSignatureError("SHA256SUMS has a malformed line.")
    from_root = (pack_dir / MANIFEST_NAME).relative_to(root).as_posix() in [row[2] for row in rows]
    listed = set()
    for row in rows:
        digest, name = row.groups()
        path = Path(os.path.normpath((root if from_root else pack_dir) / name))
        if root not in path.parents or path in listed:
            raise PackSignatureError("SHA256SUMS lists a file outside the tree or lists a file twice: %.80s." % name)
        try:
            found = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError:
            raise PackSignatureError("SHA256SUMS lists %.80s, which could not be read." % name) from None
        if found != digest:
            raise PackSignatureError("SHA256SUMS does not match %.80s." % name)
        listed.add(path)
    return listed


def _check_coverage(pack_dir: Path, listed: set) -> None:
    """A signature covers SHA256SUMS only, so SHA256SUMS has to list the whole pack. No released pack is signed; the
    older SHA256SUMS files of the unsigned packs list fewer files and stay as they are."""
    pack_dir = Path(os.path.abspath(pack_dir))
    if pack_dir / MANIFEST_NAME not in listed:
        raise PackSignatureError("SHA256SUMS does not cover MANIFEST.json, so the signature does not cover this pack.")
    try:
        manifest = json.loads((pack_dir / MANIFEST_NAME).read_text(encoding="utf-8"))
        names = [entry["path"] for entry in manifest["files"].values()]
        missing = [n for n in names if Path(os.path.normpath(pack_dir.parent.parent / n)) not in listed]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        raise PackSignatureError("MANIFEST.json of a signed pack could not be read.") from None
    if missing:
        raise PackSignatureError("SHA256SUMS does not cover %.80s, so the signature does not cover this pack."
                                 % missing[0])


def pack_status(pack_dir, manifest: Optional[Mapping] = None, *,
                public_key_hex: Optional[str] = None,
                now_utc: Optional[datetime] = None) -> dict:
    """Commercial and freshness status of one pack folder.

    Returns {"status", "notice", "signed", "key_id", "tier", "issued_at_utc", "valid_until_utc"}.
    key_id is None for a key that is not an XLNC key: the name in the signature is then a claim nobody checked.
    Raises PackSignatureError when a line of SHA256SUMS does not match its file, and when a signature is present and
    does not verify.
    """
    pack_dir = Path(pack_dir)
    listed = check_sums(pack_dir)
    doc = _signature_doc(pack_dir, manifest)
    if doc is None:
        return {
            "status": STATUS_COMMUNITY,
            "notice": COMMUNITY_NOTICE,
            "signed": False,
            "key_id": None,
            "tier": None,
            "issued_at_utc": None,
            "valid_until_utc": None,
        }
    missing = [k for k in SIGNATURE_FIELDS if not isinstance(doc.get(k), str) or not doc.get(k)]
    if missing:
        raise PackSignatureError("The pack signature is missing fields: " + ", ".join(missing) + ".")
    public_key, trusted = verification_key(doc["key_id"], public_key_hex)
    try:
        signature = _hex_bytes(doc["signature_ed25519"], 64)
    except ValueError:
        raise PackSignatureError("signature_ed25519 is not 64-byte hex.") from None
    payload = signed_payload(pack_dir, doc["signed_sha256"])
    if not verify_ed25519(public_key, payload, signature):
        raise PackSignatureError("The Ed25519 signature of this pack is not valid.")
    _check_coverage(pack_dir, listed)
    issued = _parse_utc(doc["issued_at_utc"])
    until = _parse_utc(doc["valid_until_utc"])
    now = _now(now_utc)
    if now < issued:
        raise PackSignatureError("The pack signature is not yet valid.")
    if not trusted:
        status, notice = STATUS_SIGNED_OTHER, OTHER_NOTICE
    elif now > until:
        status, notice = STATUS_SIGNED_UPDATE, UPDATE_NOTICE
    else:
        status, notice = STATUS_SIGNED_CURRENT, CURRENT_NOTICE
    return {
        "status": status,
        "notice": notice,
        "signed": True,
        "key_id": doc["key_id"] if trusted else None,
        "tier": doc["tier"],
        "issued_at_utc": doc["issued_at_utc"],
        "valid_until_utc": doc["valid_until_utc"],
    }


def result_label_for(status_doc: Mapping) -> str:
    """The public result line for a pack status document."""
    status = status_doc.get("status")
    if status == STATUS_SIGNED_CURRENT:
        return CURRENT_NOTICE
    if status == STATUS_SIGNED_UPDATE:
        return UPDATE_NOTICE
    if status == STATUS_SIGNED_OTHER:
        return OTHER_NOTICE
    return COMMUNITY_NOTICE
