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
            "publisher": "XLNC" if signed else "Test publisher",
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


class PackInstallCheckTest(unittest.TestCase):
    """Number sanity, same-id replacement, labels of unsigned packs, and rows that fail re-verification."""

    ID = "local_checks_r1"

    def setUp(self):
        import sys
        sys.path.insert(0, str(TREE / "tests"))
        self.addCleanup(sys.path.remove, str(TREE / "tests"))
        import pack_fixtures
        self.fx = pack_fixtures
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.store = self.tmp / "store"
        self.seed, public = pack_fixtures.new_seed()
        for patch in (mock.patch.dict(os.environ, {"HOME": str(self.tmp), "AIM_PACKS_DIR": str(self.store)}),
                      mock.patch.dict(LP.XLNC_TRUSTED_PUBLIC_KEYS, {pack_fixtures.KEY_ID: public})):
            patch.start()
            self.addCleanup(patch.stop)

    def _pack(self, edit=None, *, signed=False, mode="recal", pack_id=ID):
        """The folder of a pack with coherent hashes. edit(pack folder, tree) may change files before they are hashed."""
        root = self.tmp / os.urandom(4).hex()
        self.fx.build_tree(root, pack_id, mode, signed=False)
        if edit:
            edit(root / "packs" / pack_id, root)
        return self.fx.seal(root, pack_id, seed=self.seed if signed else None)

    def _refused(self, code, call, *args, **kwargs):
        before = LP.read_registry(self.store)
        with self.assertRaises(LP.LocalPackError) as raised:
            call(*args, **kwargs)
        self.assertEqual(raised.exception.code, code, raised.exception.message)
        self.assertEqual(LP.read_registry(self.store), before)
        return raised.exception.message

    def _install(self, root, **kwargs):
        return LP.install_bundle(root, allow_unsigned=True, **kwargs)

    def _row(self, pack_id=ID):
        return next(row for row in LP.list_packs()["packs"] if row["pack_id"] == pack_id)

    def _cli(self, *argv):
        from aim.deploy.tools import local_packs as cli
        out = io.StringIO()
        with mock.patch("sys.stdout", out):
            status = cli.main(list(argv))
        return status, out.getvalue()

    @staticmethod
    def _table_edit(key, value):
        def edit(pack_dir, _root):
            path = pack_dir / "PUBLISHED_SEVERITY_TABLE.json"
            doc = json.loads(path.read_text(encoding="utf-8"))
            release_no = json.loads((pack_dir / "MANIFEST.json").read_text(encoding="utf-8"))["release_no"]
            row = next(r for rel in doc["calibrations"]["releases"] if rel["release_no"] == release_no
                       for r in rel["rows"] if r["seatable"] and r["seat_scoring"] == "SCORED")
            row[key] = value
            path.write_text(json.dumps(doc).replace('"BIG"', "1e999"), encoding="utf-8")
        return edit

    @staticmethod
    def _field_edit(name, field, value):
        def edit(pack_dir, _root):
            path = pack_dir / name
            _write_json(path, dict(json.loads(path.read_text(encoding="utf-8")), **{field: value}))
        return edit

    def test_unusable_numbers_are_refused_at_verify_and_install(self):
        nan, inf = float("nan"), float("inf")
        cases = [("severity_se_logit", v) for v in (nan, inf, -5.0, 0.0, 0, "BIG", 10 ** 400, True, "0.2")]
        cases += [("severity_logit", nan), ("severity_logit", None), ("mcpk", None), ("mcpk_se", -1.0)]
        for key, value in cases:
            with self.subTest(key=key, value=str(value)[:20]):
                root = self._pack(self._table_edit(key, value))
                self._refused("PACK_VALUES_INVALID", self._install, root)
                self._refused("PACK_VALUES_INVALID", LP.verify_bundle, root, allow_unsigned=True)
        root = self._pack(self._table_edit("severity_se_logit", nan), signed=True)
        self._refused("PACK_VALUES_INVALID", LP.install_bundle, root)

    def test_non_finite_numbers_anywhere_in_the_pack_json_are_refused(self):
        def steps(_pack_dir, root):
            path = next((root / "data").iterdir())
            doc = json.loads(path.read_text(encoding="utf-8"))
            next(iter(doc["identities"].values()))["steps"][2] = float("nan")
            path.write_text(json.dumps(doc), encoding="utf-8")

        for name, edit in (("manifest", self._field_edit("MANIFEST.json", "bayes_update", {"x": float("nan")})),
                           ("pack", self._field_edit("PACK.json", "extra", float("-inf"))), ("steps", steps)):
            with self.subTest(name):
                self._refused("PACK_VALUES_INVALID", self._install, self._pack(edit))

    def test_a_pack_the_canonical_loader_refuses_is_not_installed(self):
        message = self._refused("PACK_VALUES_INVALID", self._install,
                                self._pack(self._table_edit("seat_scoring", "REFUSED")))
        self.assertIn("SEAT_DATA_INVALID", message)

    def test_same_id_with_other_content_needs_replace(self):
        first = self._install(self._pack())
        LP.select_pack("mhc", self.ID)
        again = self._install(self._pack())
        self.assertEqual((again["manifest_sha256"], again["active"]), (first["manifest_sha256"], True))
        other = self._pack(self._table_edit("severity_se_logit", 0.25))
        self._refused("PACK_ID_IN_USE", self._install, other)
        self.assertEqual(pack_select.resolve()[1], self.ID)

        status, out = self._cli("install", str(other), "--allow-unsigned", "--replace", "--json")
        doc = json.loads(out)
        self.assertEqual((status, doc["active"], doc["deselected_scales"]), (0, False, ["mhc"]))
        self.assertEqual(doc["replaced_manifest_sha256"], first["manifest_sha256"])
        self.assertIn("selection was cleared", doc["message"])
        self.assertEqual(LP.read_registry()["active_by_scale"], {})
        self.assertEqual(pack_select.resolve()[1], SHIPPED_ID)
        self.assertEqual(self._row()["manifest_sha256"], doc["manifest_sha256"])
        self.assertEqual([p.name for p in (self.store / self.ID).iterdir()], [doc["manifest_sha256"][:16]])
        self.assertEqual(len(list((self.store / ".trash").iterdir())), 1)

    def test_replacing_a_pack_that_is_not_selected_keeps_the_selection(self):
        self._install(self._pack())
        self._install(self._pack(pack_id="local_other_r1"))
        LP.select_pack("mhc", "local_other_r1")
        got = self._install(self._pack(mode="both"), replace=True)
        self.assertEqual((got["active"], got["deselected_scales"]), (False, []))
        self.assertEqual(LP.read_registry()["active_by_scale"], {"mhc": "local_other_r1"})

    def test_an_unsigned_build_never_replaces_a_signed_one(self):
        LP.install_bundle(self._pack(signed=True))
        LP.select_pack("mhc", self.ID)
        for replace in (False, True):
            self._refused("UNSIGNED_REPLACES_SIGNED", self._install, self._pack(mode="both"), replace=replace)
        # The manifest does not cover the signature, so the same pack without it has the manifest of the signed one.
        stripped = self._pack()
        self.assertEqual(LP.verify_bundle(stripped, allow_unsigned=True)["manifest_sha256"],
                         self._row()["manifest_sha256"])
        self._refused("UNSIGNED_REPLACES_SIGNED", self._install, stripped, replace=True)
        self.assertEqual((self._row()["trust"], self._row()["active"]), ("SIGNED", True))
        LP.remove_pack(self.ID)
        self.assertTrue(self._install(stripped)["ok"])

    def test_a_build_that_differs_only_in_its_scale_file_needs_replace(self):
        other_scale = self._field_edit("SCALE.json", "scale_id", "other")
        self._install(self._pack())
        LP.select_pack("mhc", self.ID)
        self._refused("PACK_ID_IN_USE", self._install, self._pack(other_scale))
        self.assertEqual(self._install(self._pack(other_scale), replace=True)["deselected_scales"], ["mhc"])
        self.assertEqual(self._row()["scale_id"], "other")

    def test_a_pack_that_fails_reverification_is_listed_as_failed(self):
        LP.install_bundle(self._pack(signed=True))
        LP.select_pack("mhc", self.ID)
        self.assertEqual((self._row()["ok"], self._row()["problems"], self._row()["status_label"]),
                         (True, [], "SIGNED / CURRENT"))
        root = Path(LP.read_registry()["installed"][0]["root"])
        table = root / "packs" / self.ID / "PUBLISHED_SEVERITY_TABLE.json"
        table.write_bytes(table.read_bytes() + b"\n")

        def failed(problem):
            row = self._row()
            self.assertEqual((row["trust"], row["status_label"], row["ok"], row["problems"]),
                             ("UNVERIFIED", "FAILED VERIFICATION", False, [problem]))
            self.assertEqual((row["key_id"], row["valid_until_utc"]), (None, None))
            status, out = self._cli("list")
            self.assertEqual(status, 0)
            line = next(line for line in out.splitlines() if line.startswith(self.ID))
            self.assertIn("FAILED VERIFICATION", line)
            self.assertNotIn("SIGNED /", line)
            self.assertIn(problem, out)

        failed("PACK_SIGNATURE_INVALID")
        shutil.rmtree(root)
        failed("PACK_UNREADABLE")

    def test_labels_of_an_unsigned_pack(self):
        bad = [("MANIFEST.json", "release_label", text) for text in (
            "CERTIFIED by XLNC", "a validated scale", "Credentialed judges", "accredited", "Certificate r1",
            "\uff23ertified", "red \x1b[31m", "zero\u200bwidth", "x" * 121)]
        bad += [("SCALE.json", "scale_name", "Validated MHC"), ("SCALE.json", "calibration_label", "certified"),
                ("SCALE.json", "publisher", "XLNC"), ("SCALE.json", "publisher", " xlnc llc "),
                ("SCALE.json", "publisher", "a credential body")]
        for case in bad:
            with self.subTest(case):
                self._refused("PACK_LABEL_NOT_ALLOWED", self._install, self._pack(self._field_edit(*case)))
        self._refused("PACK_LABEL_NOT_ALLOWED", self._install, self._pack(pack_id="certified_by_xlnc"))
        self.assertTrue(self._install(self._pack(self._field_edit("MANIFEST.json", "release_label", "Draft r1")))["ok"])
        # The rule is for unsigned packs only.
        self.assertTrue(LP.verify_bundle(self._pack(self._field_edit("MANIFEST.json", "release_label", "x" * 121),
                                                    signed=True))["ok"])

    def test_verify_shows_pack_supplied_text_after_pack_says(self):
        root = str(self._pack())
        for command in ("verify", "install"):
            status, out = self._cli(command, root, "--allow-unsigned")
            doc = json.loads(out)
            self.assertEqual((status, doc["status_label"]), (0, "COMMUNITY / UNSIGNED"))
            self.assertEqual(doc["release_label"], "pack says: TEST ONLY " + self.ID)
            self.assertEqual(doc["publisher"], "pack says: Test publisher")
            self.assertTrue(doc["scale_name"].startswith("pack says: "))
        raw = json.loads(self._cli("verify", root, "--allow-unsigned", "--json")[1])
        self.assertEqual(raw["publisher"], "Test publisher")


if __name__ == "__main__":
    unittest.main()
