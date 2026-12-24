# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline tests of the local pack store, selector, and CLI. Synthetic Ed25519 keys only."""
from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import stat
import tempfile
import unittest
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from aim.deploy import local_packs as LP
from aim.deploy import pack_select
from aim.deploy import seat_data as sd
from aim.deploy.pack_signature import generate_seed, public_key_from_seed, sign

TREE = Path(__file__).resolve().parents[1]
SHIPPED_ID = "cal_2027_01_b9offset_only_r5"
LOCAL_ID = "local_cal_test_r1"
KEY_ID = "test-local-pack-key"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _tree_hashes(root: Path) -> dict:
    out = {}
    for dirpath, _dirnames, filenames in os.walk(root):
        for name in filenames:
            path = Path(dirpath) / name
            out[path.relative_to(root).as_posix()] = _sha256(path)
    return out


def _write_json(path: Path, doc) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, indent=1, ensure_ascii=True) + "\n", encoding="utf-8")


class PackFixture:
    def __init__(self, tmp: Path, seed: bytes, *, pack_id: str = LOCAL_ID, signed: bool = True,
                 issued: str = "2026-01-01T00:00:00Z", until: str = "2027-12-31T00:00:00Z",
                 key_id: str = KEY_ID, levels=None, scale_schema: str = LP.SCALE_SCHEMA):
        self.tmp = Path(tmp)
        self.seed = seed
        self.pack_id = pack_id
        self.root = self.tmp / "bundle"
        self._build(signed=signed, issued=issued, until=until, key_id=key_id,
                    levels=levels, scale_schema=scale_schema)

    def _build(self, *, signed, issued, until, key_id, levels, scale_schema):
        src_manifest = json.loads((TREE / "packs" / SHIPPED_ID / "MANIFEST.json").read_text(encoding="utf-8"))
        pack_dir = self.root / "packs" / self.pack_id
        pack_dir.mkdir(parents=True)
        data_dir = self.root / "data"
        data_dir.mkdir(parents=True)
        step_src = TREE / src_manifest["files"]["step_values"]["path"]
        step_name = step_src.name
        shutil.copy2(step_src, data_dir / step_name)
        for name in ("PACK.json", "PROVENANCE.md", "PUBLISHED_SEVERITY_TABLE.json", "ROUTES_HOSTED.json"):
            shutil.copy2(TREE / "packs" / SHIPPED_ID / name, pack_dir / name)
        levels = list(src_manifest["levels"] if levels is None else levels)
        files = {}
        for key, meta in src_manifest["files"].items():
            rel = meta["path"]
            if key == "step_values":
                new_rel = "data/" + step_name
                digest = _sha256(self.root / new_rel)
            else:
                new_rel = "packs/%s/%s" % (self.pack_id, Path(rel).name)
                digest = _sha256(self.root / new_rel)
            files[key] = dict(meta, path=new_rel, sha256=digest)
        manifest = dict(src_manifest)
        manifest["pack_id"] = self.pack_id
        manifest["files"] = files
        manifest["levels"] = levels
        manifest["parent_pack_id"] = SHIPPED_ID
        _write_json(pack_dir / "MANIFEST.json", manifest)
        scale = {
            "schema": scale_schema,
            "pack_id": self.pack_id,
            "scale_id": "mhc",
            "scale_name": "Model of Hierarchical Complexity (MHC)",
            "calibration_label": manifest["release_label"],
            "calibration_revision": str(manifest["release_no"]),
            "supersedes": [SHIPPED_ID],
            "levels": levels,
            "engine": "seat_v1",
            "publisher": "XLNC",
            "min_app_version": "2.0.0",
        }
        _write_json(pack_dir / "SCALE.json", scale)
        sums = LP.canonical_signed_sums(self.root, self.pack_id)
        (pack_dir / "SHA256SUMS").write_bytes(sums)
        if signed:
            digest = hashlib.sha256(sums).hexdigest()
            signature = sign(self.seed, digest.encode("ascii")).hex()
            _write_json(pack_dir / "SIGNATURE.json", {
                "signature_ed25519": signature,
                "key_id": key_id,
                "issued_at_utc": issued,
                "valid_until_utc": until,
                "tier": "commercial",
                "signed_sha256": digest,
            })
        self.manifest = manifest
        self.sums = sums

    def zip_path(self, dest: Path) -> Path:
        dest = Path(dest)
        with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for dirpath, _dirnames, filenames in os.walk(self.root):
                for name in filenames:
                    path = Path(dirpath) / name
                    zf.write(path, path.relative_to(self.root).as_posix())
        return dest


class LocalPackStoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "home"
        self.home.mkdir()
        self.store = Path(self.tmp.name) / "store"
        self.seed = generate_seed()
        self.pk_hex = public_key_from_seed(self.seed).hex()
        self.trusted = {KEY_ID: self.pk_hex}
        self.env = mock.patch.dict(os.environ, {
            "HOME": str(self.home),
            "AIM_PACKS_DIR": str(self.store),
        }, clear=False)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.keys = mock.patch.dict(LP.XLNC_TRUSTED_PUBLIC_KEYS, self.trusted, clear=False)
        self.keys.start()
        self.addCleanup(self.keys.stop)
        self.shipped_packs = _tree_hashes(TREE / "packs")
        self.shipped_index = _sha256(TREE / "packs" / "INDEX.json")

    def _fixture(self, **kwargs) -> PackFixture:
        folder = Path(self.tmp.name) / ("fx-%s" % os.urandom(4).hex())
        folder.mkdir()
        return PackFixture(folder, self.seed, **kwargs)

    def _zip(self, fixture: PackFixture) -> Path:
        path = Path(self.tmp.name) / (fixture.pack_id + ".aimpack")
        return fixture.zip_path(path)

    def test_production_key_is_32_byte_hex(self):
        key = LP.XLNC_TRUSTED_PUBLIC_KEYS["xlnc-pack-2026-12-v1"]
        self.assertEqual(len(key), 64)
        self.assertEqual(len(bytes.fromhex(key)), 32)

    def test_signed_verify_install_select_resolve_and_rollback(self):
        fixture = self._fixture()
        archive = self._zip(fixture)
        verified = LP.verify_bundle(archive, trusted_keys=self.trusted, store=self.store)
        self.assertTrue(verified["ok"], verified)
        self.assertEqual(verified["trust"], "SIGNED")
        self.assertEqual(verified["status_label"], "SIGNED / CURRENT")
        self.assertEqual(verified["key_id"], KEY_ID)
        self.assertEqual(verified["valid_until_utc"], "2027-12-31T00:00:00Z")
        self.assertEqual(verified["calibrated_identities_total"], 22)
        installed = LP.install_bundle(archive, trusted_keys=self.trusted, store=self.store)
        self.assertTrue(installed["ok"])
        self.assertFalse(installed["active"])
        listed = LP.list_packs(store=self.store, trusted_keys=self.trusted)
        local = [p for p in listed["packs"] if p["pack_id"] == LOCAL_ID][0]
        self.assertEqual(local["key_id"], KEY_ID)
        self.assertEqual(local["valid_until_utc"], "2027-12-31T00:00:00Z")
        self.assertEqual(local["calibrated_identities_total"], 22)
        self.assertFalse(local["active"])
        root, pid = pack_select.resolve(store_dir=self.store)
        self.assertEqual(pid, SHIPPED_ID)
        self.assertEqual(root.resolve(), TREE.resolve())
        LP.select_pack("mhc", LOCAL_ID, store=self.store, trusted_keys=self.trusted)
        root, pid = pack_select.resolve(store_dir=self.store)
        self.assertEqual(pid, LOCAL_ID)
        self.assertTrue(str(root).startswith(str(self.store)))
        data = pack_select.load_seat_data(pack_id=LOCAL_ID, store_dir=self.store)
        self.assertEqual(data.pack_id, LOCAL_ID)
        LP.select_pack("mhc", None, store=self.store, trusted_keys=self.trusted)
        root, pid = pack_select.resolve(store_dir=self.store)
        self.assertEqual(pid, SHIPPED_ID)
        self.assertEqual(root.resolve(), TREE.resolve())
        self.assertEqual(_sha256(TREE / "packs" / "INDEX.json"), self.shipped_index)
        self.assertEqual(_tree_hashes(TREE / "packs"), self.shipped_packs)

    def test_tampered_payload_manifest_scale_step_and_extra_file(self):
        cases = []
        fixture = self._fixture()
        table = fixture.root / "packs" / LOCAL_ID / "PUBLISHED_SEVERITY_TABLE.json"
        table.write_bytes(table.read_bytes() + b"\n")
        cases.append(fixture.root)
        fixture = self._fixture()
        manifest = fixture.root / "packs" / LOCAL_ID / "MANIFEST.json"
        manifest.write_bytes(manifest.read_bytes() + b" ")
        cases.append(fixture.root)
        fixture = self._fixture()
        scale = fixture.root / "packs" / LOCAL_ID / "SCALE.json"
        scale.write_bytes(scale.read_bytes() + b" ")
        cases.append(fixture.root)
        fixture = self._fixture()
        step = next((fixture.root / "data").iterdir())
        step.write_bytes(step.read_bytes() + b"\n")
        cases.append(fixture.root)
        fixture = self._fixture()
        (fixture.root / "packs" / LOCAL_ID / "EXTRA.txt").write_text("nope\n", encoding="utf-8")
        cases.append(fixture.root)
        for root in cases:
            with self.assertRaises(LP.LocalPackError):
                result = LP.verify_bundle(root, trusted_keys=self.trusted, store=self.store)
                if result.get("ok"):
                    raise AssertionError("tampered pack verified")
                raise LP.LocalPackError(result.get("code") or "PACK_VERIFY_FAILED", "refused")

    def test_invalid_signature_unknown_key_and_env_foreign_key(self):
        fixture = self._fixture()
        sig_path = fixture.root / "packs" / LOCAL_ID / "SIGNATURE.json"
        doc = json.loads(sig_path.read_text(encoding="utf-8"))
        doc["signature_ed25519"] = ("0" if doc["signature_ed25519"][0] != "0" else "1") + doc["signature_ed25519"][1:]
        _write_json(sig_path, doc)
        with self.assertRaises(LP.LocalPackError) as raised:
            LP.verify_bundle(fixture.root, trusted_keys=self.trusted, store=self.store)
        self.assertEqual(raised.exception.code, "PACK_SIGNATURE_INVALID")

        fixture = self._fixture(key_id="unknown-key")
        with self.assertRaises(LP.LocalPackError) as raised:
            LP.verify_bundle(fixture.root, trusted_keys=self.trusted, store=self.store)
        self.assertEqual(raised.exception.code, "NO_TRUSTED_KEY")

        fixture = self._fixture()
        foreign_seed = generate_seed()
        foreign_hex = public_key_from_seed(foreign_seed).hex()
        with mock.patch.dict(os.environ, {"XLNC_PACK_PUBLIC_KEY": foreign_hex}):
            verified = LP.verify_bundle(fixture.root, trusted_keys=self.trusted, store=self.store)
        self.assertTrue(verified["ok"])
        other = self._fixture()
        sums = other.sums
        digest = hashlib.sha256(sums).hexdigest()
        sig = sign(foreign_seed, digest.encode("ascii")).hex()
        path = other.root / "packs" / LOCAL_ID / "SIGNATURE.json"
        doc = json.loads(path.read_text(encoding="utf-8"))
        doc["signature_ed25519"] = sig
        doc["signed_sha256"] = digest
        _write_json(path, doc)
        with mock.patch.dict(os.environ, {"XLNC_PACK_PUBLIC_KEY": foreign_hex}):
            with self.assertRaises(LP.LocalPackError) as raised:
                LP.verify_bundle(other.root, trusted_keys=self.trusted, store=self.store)
        self.assertEqual(raised.exception.code, "PACK_SIGNATURE_INVALID")

    def test_freshness_current_and_update_available(self):
        current = self._fixture(until="2027-12-31T00:00:00Z")
        got = LP.verify_bundle(current.root, trusted_keys=self.trusted, store=self.store,
                               now=datetime(2026, 6, 1, tzinfo=timezone.utc))
        self.assertEqual(got["status_label"], "SIGNED / CURRENT")
        stale = self._fixture(until="2026-03-01T00:00:00Z")
        got = LP.verify_bundle(stale.root, trusted_keys=self.trusted, store=self.store,
                               now=datetime(2026, 6, 1, tzinfo=timezone.utc))
        self.assertTrue(got["ok"])
        self.assertEqual(got["status_label"], "SIGNED / UPDATE AVAILABLE")

    def _unsafe_zip(self, name: str, writer) -> Path:
        path = Path(self.tmp.name) / name
        with zipfile.ZipFile(path, "w") as zf:
            writer(zf)
        return path

    def test_zip_safety(self):
        def traversal(zf):
            zf.writestr("../escape.txt", "x")
        def absolute(zf):
            zf.writestr("/tmp/escape.txt", "x")
        def backslash(zf):
            zf.writestr("packs\\evil\\MANIFEST.json", "{}")
        def symlink(zf):
            info = zipfile.ZipInfo("packs/link")
            info.create_system = 3
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            zf.writestr(info, "target")
        def duplicate(zf):
            zf.writestr("packs/a.txt", "one")
            zf.writestr("packs/a.txt", "two")
        def bomb(zf):
            info = zipfile.ZipInfo("packs/bomb.bin")
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, b"\x00" * (2 * 1024 * 1024))

        for name, writer, code in (
            ("trav.aimpack", traversal, "PACK_ARCHIVE_UNSAFE"),
            ("abs.aimpack", absolute, "PACK_ARCHIVE_UNSAFE"),
            ("slash.aimpack", backslash, "PACK_ARCHIVE_UNSAFE"),
            ("sym.aimpack", symlink, "PACK_ARCHIVE_UNSAFE"),
            ("dup.aimpack", duplicate, "PACK_ARCHIVE_UNSAFE"),
            ("bomb.aimpack", bomb, "PACK_ARCHIVE_BOMB"),
        ):
            path = self._unsafe_zip(name, writer)
            with self.assertRaises(LP.LocalPackError) as raised:
                LP.verify_bundle(path, trusted_keys=self.trusted, store=self.store)
            self.assertEqual(raised.exception.code, code, name)

        huge = Path(self.tmp.name) / "huge.aimpack"
        huge.write_bytes(b"PK" + b"\x00" * (LP.MAX_COMPRESSED_BYTES + 10))
        with self.assertRaises(LP.LocalPackError) as raised:
            LP.verify_bundle(huge, trusted_keys=self.trusted, store=self.store)
        self.assertIn(raised.exception.code, ("PACK_ARCHIVE_TOO_LARGE", "PACK_ARCHIVE_INVALID"))

    def test_schema_levels_and_reserved_pack_id(self):
        bad_schema = self._fixture(scale_schema="aim.deploy.pack_scale.v0")
        with self.assertRaises(LP.LocalPackError) as raised:
            LP.verify_bundle(bad_schema.root, trusted_keys=self.trusted, store=self.store)
        self.assertEqual(raised.exception.code, "PACK_SCHEMA_UNSUPPORTED")
        bad_levels = self._fixture(levels=[7, 8, 9, 10, 11])
        with self.assertRaises(LP.LocalPackError) as raised:
            LP.verify_bundle(bad_levels.root, trusted_keys=self.trusted, store=self.store)
        self.assertIn(raised.exception.code, ("PACK_LEVELS_UNSUPPORTED", "PACK_MANIFEST_INVALID", "PACK_SCALE_INVALID"))
        reserved = self._fixture(pack_id=SHIPPED_ID)
        with self.assertRaises(LP.LocalPackError) as raised:
            LP.verify_bundle(reserved.root, trusted_keys=self.trusted, store=self.store)
        self.assertEqual(raised.exception.code, "PACK_ID_RESERVED")

    def test_unsigned_requires_opt_in(self):
        fixture = self._fixture(signed=False)
        refused = LP.verify_bundle(fixture.root, trusted_keys=self.trusted, store=self.store)
        self.assertFalse(refused["ok"])
        self.assertTrue(refused["requires_unsigned_opt_in"])
        self.assertEqual(refused["status_label"], "COMMUNITY / UNSIGNED")
        with self.assertRaises(LP.LocalPackError) as raised:
            LP.install_bundle(fixture.root, trusted_keys=self.trusted, store=self.store)
        self.assertEqual(raised.exception.code, "PACK_UNSIGNED_OPT_IN_REQUIRED")
        allowed = LP.verify_bundle(fixture.root, allow_unsigned=True, trusted_keys=self.trusted, store=self.store)
        self.assertTrue(allowed["ok"])
        self.assertEqual(allowed["status_label"], "COMMUNITY / UNSIGNED")
        self.assertEqual(allowed["trust"], "UNSIGNED")
        installed = LP.install_bundle(fixture.root, allow_unsigned=True, trusted_keys=self.trusted, store=self.store)
        self.assertTrue(installed["ok"])
        self.assertEqual(installed["status_label"], "COMMUNITY / UNSIGNED")

    def test_atomic_failure_leaves_store_unchanged(self):
        fixture = self._fixture()
        table = fixture.root / "packs" / LOCAL_ID / "PACK.json"
        table.write_bytes(table.read_bytes() + b"\n")
        before = LP.read_registry(self.store)
        with self.assertRaises(LP.LocalPackError):
            LP.install_bundle(fixture.root, trusted_keys=self.trusted, store=self.store)
        after = LP.read_registry(self.store)
        self.assertEqual(before, after)
        if self.store.exists():
            leftovers = [p for p in self.store.iterdir() if p.name not in (".lock",)]
            self.assertEqual(leftovers, [])

    def test_remove_trashes_local_and_refuses_shipped(self):
        fixture = self._fixture()
        LP.install_bundle(fixture.root, trusted_keys=self.trusted, store=self.store)
        LP.select_pack("mhc", LOCAL_ID, store=self.store, trusted_keys=self.trusted)
        removed = LP.remove_pack(LOCAL_ID, store=self.store)
        self.assertTrue(removed["ok"])
        trash = Path(removed["trash"])
        self.assertTrue(trash.exists())
        self.assertIn(".trash", trash.parts)
        root, pid = pack_select.resolve(store_dir=self.store)
        self.assertEqual(pid, SHIPPED_ID)
        with self.assertRaises(LP.LocalPackError) as raised:
            LP.remove_pack(SHIPPED_ID, store=self.store)
        self.assertEqual(raised.exception.code, "PACK_SHIPPED_NOT_REMOVABLE")
        self.assertEqual(_tree_hashes(TREE / "packs"), self.shipped_packs)

    def test_cli_list_and_bad_args(self):
        from aim.deploy.tools import local_packs as cli
        buf = io.StringIO()
        with mock.patch("sys.stdout", buf):
            code = cli.main(["store"])
        self.assertEqual(code, 0)
        self.assertIn(str(self.store), buf.getvalue())
        err = io.StringIO()
        with mock.patch("sys.stderr", err):
            code = cli.main(["not-a-command"])
        self.assertEqual(code, 64)


if __name__ == "__main__":
    unittest.main()
