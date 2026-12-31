# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline tests of Ed25519 pack signatures and commercial/freshness status."""
import hashlib
import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from aim.deploy.pack_signature import (
    COMMUNITY_NOTICE,
    CURRENT_NOTICE,
    STATUS_COMMUNITY,
    STATUS_SIGNED_CURRENT,
    STATUS_SIGNED_OTHER,
    STATUS_SIGNED_UPDATE,
    UPDATE_NOTICE,
    XLNC_TRUSTED_PUBLIC_KEYS,
    PackSignatureError,
    generate_seed,
    pack_status,
    public_key_from_seed,
    sign,
    verify_ed25519,
)


def _write_sums(folder: Path) -> str:
    manifest = b'{"files": {}}\n'
    (folder / "MANIFEST.json").write_bytes(manifest)
    body = ("%s  MANIFEST.json\n" % hashlib.sha256(manifest).hexdigest()).encode("ascii")
    path = folder / "SHA256SUMS"
    path.write_bytes(body)
    return hashlib.sha256(body).hexdigest()


def _sign_pack(folder: Path, seed: bytes, *, issued: str, until: str, key_id: str = "test-only") -> dict:
    digest = _write_sums(folder)
    signature = sign(seed, digest.encode("ascii")).hex()
    doc = {
        "signature_ed25519": signature,
        "key_id": key_id,
        "issued_at_utc": issued,
        "valid_until_utc": until,
        "tier": "commercial",
        "signed_sha256": digest,
    }
    (folder / "SIGNATURE.json").write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    return doc


class TestEd25519RoundTrip(unittest.TestCase):
    def test_rfc8032_empty_message(self):
        seed = bytes.fromhex("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60")
        pk = public_key_from_seed(seed)
        self.assertEqual(pk.hex(), "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a")
        sig = sign(seed, b"")
        self.assertTrue(verify_ed25519(pk, b"", sig))
        self.assertFalse(verify_ed25519(pk, b"x", sig))


class TestPackStatus(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        self.seed = generate_seed()
        self.pk_hex = public_key_from_seed(self.seed).hex()

    def test_unsigned_community_pack(self):
        _write_sums(self.folder)
        got = pack_status(self.folder)
        self.assertEqual(got["status"], STATUS_COMMUNITY)
        self.assertEqual(got["notice"], COMMUNITY_NOTICE)
        self.assertFalse(got["signed"])
        self.assertNotIn("trial", got["notice"].lower())

    def test_signed_current(self):
        _sign_pack(self.folder, self.seed, issued="2026-01-01T00:00:00Z", until="2027-01-01T00:00:00Z")
        now = datetime(2026, 6, 1, tzinfo=timezone.utc)
        with mock.patch.dict(XLNC_TRUSTED_PUBLIC_KEYS, {"test-only": self.pk_hex}):
            got = pack_status(self.folder, now_utc=now)
        self.assertEqual(got["status"], STATUS_SIGNED_CURRENT)
        self.assertEqual(got["notice"], CURRENT_NOTICE)
        self.assertTrue(got["signed"])

    def test_signed_update_available(self):
        _sign_pack(self.folder, self.seed, issued="2026-01-01T00:00:00Z", until="2026-03-01T00:00:00Z")
        now = datetime(2026, 6, 1, tzinfo=timezone.utc)
        with mock.patch.dict(XLNC_TRUSTED_PUBLIC_KEYS, {"test-only": self.pk_hex}):
            got = pack_status(self.folder, now_utc=now)
        self.assertEqual(got["status"], STATUS_SIGNED_UPDATE)
        self.assertEqual(got["notice"], UPDATE_NOTICE)
        self.assertTrue(got["signed"])

    def test_tampered_signature_is_refused(self):
        doc = _sign_pack(self.folder, self.seed, issued="2026-01-01T00:00:00Z", until="2027-01-01T00:00:00Z")
        bad = ("0" if doc["signature_ed25519"][0] != "0" else "1") + doc["signature_ed25519"][1:]
        doc["signature_ed25519"] = bad
        (self.folder / "SIGNATURE.json").write_text(json.dumps(doc), encoding="utf-8")
        with self.assertRaises(PackSignatureError):
            pack_status(self.folder, public_key_hex=self.pk_hex)

    def test_tampered_sums_are_refused(self):
        _sign_pack(self.folder, self.seed, issued="2026-01-01T00:00:00Z", until="2027-01-01T00:00:00Z")
        (self.folder / "SHA256SUMS").write_bytes(b"changed\n")
        with self.assertRaises(PackSignatureError):
            pack_status(self.folder, public_key_hex=self.pk_hex)

    def test_env_public_key_override(self):
        _sign_pack(self.folder, self.seed, issued="2026-01-01T00:00:00Z", until="2027-01-01T00:00:00Z")
        now = datetime(2026, 6, 1, tzinfo=timezone.utc)
        with mock.patch.dict(os.environ, {"XLNC_PACK_PUBLIC_KEY": self.pk_hex}):
            got = pack_status(self.folder, now_utc=now)
        self.assertEqual(got["status"], STATUS_SIGNED_OTHER)

    def test_bundled_default_pack_is_community_unsigned(self):
        from aim.deploy import seat_data as sd
        data = sd.load_seat_data()
        self.assertEqual(data.pack_commercial_status, STATUS_COMMUNITY)
        self.assertEqual(data.pack_status_notice, COMMUNITY_NOTICE)

    def test_builtin_public_key_matches_local_trusted_keys(self):
        from aim.deploy import local_packs as LP
        from aim.deploy.pack_signature import XLNC_ED25519_KEY_ID, XLNC_ED25519_PUBLIC_KEY_HEX
        self.assertEqual(
            XLNC_ED25519_PUBLIC_KEY_HEX,
            LP.XLNC_TRUSTED_PUBLIC_KEYS["xlnc-pack-2026-12-v1"],
        )
        self.assertEqual(XLNC_ED25519_KEY_ID, "xlnc-pack-2026-12-v1")
        self.assertEqual(LP.XLNC_TRUSTED_PUBLIC_KEYS[XLNC_ED25519_KEY_ID], XLNC_ED25519_PUBLIC_KEY_HEX)
