# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline tests of the loopback /api/packs routes. Synthetic Ed25519 keys only."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import socket
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
TREE = ROOT.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(TREE))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_stub  # noqa: E402
from aim.deploy import local_packs as LP  # noqa: E402
from aim.deploy.pack_signature import generate_seed, public_key_from_seed, sign  # noqa: E402
from aimui.server import App, MAX_PACK_BODY  # noqa: E402

SHIPPED_ID = "cal_2027_01_b9offset_only_r5"
LOCAL_ID = "local_cal_test_r1"
KEY_ID = "test-local-pack-key"
STORE_LABEL = "~/.aim-deploy/packs"
PACK_ROUTES = (
    ("GET", "/api/packs"),
    ("POST", "/api/packs/verify"),
    ("POST", "/api/packs/install"),
    ("POST", "/api/packs/select"),
    ("POST", "/api/packs/remove"),
)
ENTRY_KEYS = (
    "pack_id", "source", "scale_id", "scale_name", "release_label", "calibration_version",
    "levels", "trust", "status_label", "manifest_sha256", "supersedes", "installed_at_utc",
    "active", "removable", "key_id", "valid_until_utc", "calibrated_identities_total",
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_json(path: Path, doc) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, indent=1, ensure_ascii=True) + "\n", encoding="utf-8")


class PackFixture:
    def __init__(self, tmp: Path, seed: bytes, *, pack_id: str = LOCAL_ID, signed: bool = True,
                 issued: str = "2026-01-01T00:00:00Z", until: str = "2027-12-31T00:00:00Z",
                 key_id: str = KEY_ID):
        self.tmp = Path(tmp)
        self.seed = seed
        self.pack_id = pack_id
        self.root = self.tmp / "bundle"
        self._build(signed=signed, issued=issued, until=until, key_id=key_id)

    def _build(self, *, signed, issued, until, key_id):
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
        manifest["parent_pack_id"] = SHIPPED_ID
        _write_json(pack_dir / "MANIFEST.json", manifest)
        scale = {
            "schema": LP.SCALE_SCHEMA,
            "pack_id": self.pack_id,
            "scale_id": "mhc",
            "scale_name": "Model of Hierarchical Complexity (MHC)",
            "calibration_label": manifest["release_label"],
            "calibration_revision": str(manifest["release_no"]),
            "supersedes": [SHIPPED_ID],
            "levels": list(manifest["levels"]),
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

    def zip_bytes(self) -> bytes:
        dest = self.tmp / (self.pack_id + ".aimpack")
        with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for dirpath, _dirnames, filenames in os.walk(self.root):
                for name in filenames:
                    path = Path(dirpath) / name
                    zf.write(path, path.relative_to(self.root).as_posix())
        return dest.read_bytes()


class PacksApiTest(unittest.TestCase):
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
        self.lv = test_stub.Live(App(environ={}))
        self.addCleanup(self.lv.close)
        self.seen = []

    def _fixture(self, **kwargs) -> PackFixture:
        folder = Path(self.tmp.name) / ("fx-%s" % os.urandom(4).hex())
        folder.mkdir()
        return PackFixture(folder, self.seed, **kwargs)

    def _octet(self, method, path, raw, extra=None):
        headers = {"Content-Type": "application/octet-stream"}
        if extra:
            headers.update(extra)
        st, hd, payload = self.lv.req(method, path, headers=headers, raw=raw)
        self.seen.append(payload)
        return st, json.loads(payload.decode("utf-8"))

    def _json(self, method, path, body=None, headers=None):
        st, payload = self.lv.j(method, path, body, headers)
        self.seen.append(json.dumps(payload).encode("utf-8"))
        return st, payload

    def _assert_no_leaks(self, blob):
        text = blob if isinstance(blob, str) else blob.decode("utf-8", "replace")
        self.assertNotIn(str(self.home), text)
        self.assertNotIn(str(self.store), text)
        self.assertNotIn(str(TREE), text)
        self.assertNotIn(self.pk_hex, text)
        self.assertNotIn("/home/", text)
        self.assertNotIn("BEGIN ", text)

    def _assert_entry(self, entry):
        for key in ENTRY_KEYS:
            self.assertIn(key, entry)
        self.assertIn(entry["source"], ("shipped", "local"))
        self.assertIn(entry["trust"], ("XLNC_SIGNED", "UNSIGNED"))
        self.assertIn(entry["status_label"], (
            "SIGNED / CURRENT", "SIGNED / UPDATE AVAILABLE", "COMMUNITY / UNSIGNED"))
        if entry["trust"] == "UNSIGNED":
            self.assertEqual(entry["status_label"], "COMMUNITY / UNSIGNED")
            lowered = json.dumps(entry).lower()
            self.assertNotIn("certified", lowered)
            self.assertNotIn("validated", lowered)
            self.assertNotIn("credential", lowered)

    def test_get_packs_lists_shipped_scales_and_preview_fields(self):
        st, doc = self._json("GET", "/api/packs")
        self.assertEqual(st, 200)
        self.assertEqual(doc["schema"], "aimui.packs.v1")
        self.assertEqual(doc["store_dir"], STORE_LABEL)
        self.assertIsInstance(doc["trusted_keys"], list)
        self.assertTrue(doc["trusted_keys"])
        self.assertIsInstance(doc["scales"], list)
        self.assertTrue(doc["scales"])
        shipped = [p for p in doc["packs"] if p["source"] == "shipped"]
        self.assertTrue(shipped)
        ids = {p["pack_id"] for p in shipped}
        self.assertIn(SHIPPED_ID, ids)
        for entry in doc["packs"]:
            self._assert_entry(entry)
            self.assertIsInstance(entry["calibrated_identities_total"], int)
        default = [p for p in shipped if p["pack_id"] == SHIPPED_ID][0]
        self.assertTrue(default["active"])
        self.assertFalse(default["removable"])
        self.assertEqual(default["calibrated_identities_total"], 22)
        scale = [s for s in doc["scales"] if s["scale_id"] == "mhc"][0]
        self.assertEqual(scale["active_pack_id"], SHIPPED_ID)
        self.assertEqual(scale["active_source"], "shipped")
        self.assertIn("scale_name", scale)
        blob = json.dumps(doc)
        self._assert_no_leaks(blob)
        self.assertNotIn(STORE_LABEL.replace("~", str(self.home)), blob)

    def test_verify_signed_tampered_unsigned_unsafe_and_oversize(self):
        signed = self._fixture().zip_bytes()
        st, doc = self._octet("POST", "/api/packs/verify", signed)
        self.assertEqual(st, 200, doc)
        self.assertTrue(doc["ok"], doc)
        self.assertEqual(doc["pack_id"], LOCAL_ID)
        self.assertEqual(doc["trust"], "XLNC_SIGNED")
        self.assertEqual(doc["status_label"], "SIGNED / CURRENT")
        self.assertEqual(doc["key_id"], KEY_ID)
        self.assertEqual(doc["valid_until_utc"], "2027-12-31T00:00:00Z")
        self.assertEqual(doc["calibrated_identities_total"], 22)
        self.assertFalse(doc["requires_unsigned_opt_in"])
        self.assertEqual(doc["problems"], [])
        self._assert_no_leaks(json.dumps(doc))

        tampered_fx = self._fixture()
        table = tampered_fx.root / "packs" / LOCAL_ID / "PUBLISHED_SEVERITY_TABLE.json"
        table.write_bytes(table.read_bytes() + b"\n")
        st, doc = self._octet("POST", "/api/packs/verify", tampered_fx.zip_bytes())
        self.assertIn(st, (200, 422))
        self.assertFalse(doc.get("ok", True))
        self._assert_no_leaks(json.dumps(doc))

        unsigned = self._fixture(signed=False).zip_bytes()
        st, doc = self._octet("POST", "/api/packs/verify", unsigned)
        self.assertEqual(st, 200, doc)
        self.assertTrue(doc["requires_unsigned_opt_in"])
        self.assertEqual(doc["trust"], "UNSIGNED")
        self.assertEqual(doc["status_label"], "COMMUNITY / UNSIGNED")
        self._assert_no_leaks(json.dumps(doc))

        unsafe = Path(self.tmp.name) / "unsafe.aimpack"
        with zipfile.ZipFile(unsafe, "w") as zf:
            zf.writestr("../escape.txt", "x")
        st, doc = self._octet("POST", "/api/packs/verify", unsafe.read_bytes())
        self.assertEqual(st, 400)
        self.assertFalse(doc["ok"])
        self.assertEqual(doc["code"], "PACK_ARCHIVE_UNSAFE")

        sock = socket.create_connection(("127.0.0.1", self.lv.port), timeout=10)
        try:
            req = (
                "POST /api/packs/verify HTTP/1.1\r\n"
                "Host: 127.0.0.1:%d\r\n"
                "Content-Type: application/octet-stream\r\n"
                "Content-Length: %d\r\n"
                "\r\n"
            ) % (self.lv.port, MAX_PACK_BODY + 1)
            sock.sendall(req.encode("ascii"))
            raw = b""
            while b"\r\n\r\n" not in raw:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                raw += chunk
            header, _, rest = raw.partition(b"\r\n\r\n")
            length = 0
            for line in header.split(b"\r\n")[1:]:
                if line.lower().startswith(b"content-length:"):
                    length = int(line.split(b":", 1)[1].strip())
            body = rest
            while len(body) < length:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                body += chunk
        finally:
            sock.close()
        status_line = header.split(b"\r\n", 1)[0].decode("ascii")
        self.assertIn(" 413 ", status_line)
        doc = json.loads(body.decode("utf-8"))
        self.seen.append(body)
        self.assertEqual(doc["code"], "PACK_TOO_LARGE")
        self.assertFalse(doc["ok"])

        st, hd, payload = self.lv.req("POST", "/api/packs/verify", raw=b"abc",
                                      headers={"Content-Type": "application/json"})
        self.seen.append(payload)
        self.assertEqual(st, 415)
        st, hd, payload = self.lv.req("POST", "/api/packs/verify", raw=b"",
                                      headers={"Content-Type": "application/octet-stream"})
        self.seen.append(payload)
        self.assertEqual(st, 400)

    def test_install_unsigned_opt_in_signed_no_activate_and_reserved(self):
        unsigned = self._fixture(signed=False).zip_bytes()
        st, doc = self._octet("POST", "/api/packs/install", unsigned)
        self.assertEqual(st, 409, doc)
        self.assertEqual(doc["code"], "PACK_UNSIGNED_OPT_IN_REQUIRED")
        st, listed = self._json("GET", "/api/packs")
        self.assertFalse(any(p["pack_id"] == LOCAL_ID for p in listed["packs"]))

        st, doc = self._octet("POST", "/api/packs/install", unsigned, extra={"X-AIM-Allow-Unsigned": "1"})
        self.assertEqual(st, 201, doc)
        self.assertTrue(doc["ok"])
        self.assertTrue(doc["installed"])
        self.assertFalse(doc["active"])
        self.assertEqual(doc["trust"], "UNSIGNED")
        self.assertEqual(doc["status_label"], "COMMUNITY / UNSIGNED")
        st, listed = self._json("GET", "/api/packs")
        local = [p for p in listed["packs"] if p["pack_id"] == LOCAL_ID][0]
        self.assertEqual(local["status_label"], "COMMUNITY / UNSIGNED")
        self.assertFalse(local["active"])
        st, cfg = self._json("GET", "/api/config")
        self.assertEqual(cfg["pack_summary"]["pack_id"], SHIPPED_ID)

        st, doc = self._json("POST", "/api/packs/remove", {"pack_id": LOCAL_ID})
        self.assertEqual(st, 200, doc)

        signed = self._fixture().zip_bytes()
        st, doc = self._octet("POST", "/api/packs/install", signed)
        self.assertEqual(st, 201, doc)
        self.assertTrue(doc["ok"])
        self.assertEqual(doc["trust"], "XLNC_SIGNED")
        self.assertEqual(doc["status_label"], "SIGNED / CURRENT")
        self.assertFalse(doc["active"])
        self.assertEqual(doc["key_id"], KEY_ID)
        st, listed = self._json("GET", "/api/packs")
        local = [p for p in listed["packs"] if p["pack_id"] == LOCAL_ID][0]
        self.assertFalse(local["active"])
        self.assertTrue(local["removable"])
        st, cfg = self._json("GET", "/api/config")
        self.assertEqual(cfg["pack_summary"]["pack_id"], SHIPPED_ID)

        st, again = self._octet("POST", "/api/packs/install", signed)
        self.assertEqual(st, 200, again)
        self.assertEqual(again["code"], "PACK_ALREADY_INSTALLED")

        reserved = self._fixture(pack_id=SHIPPED_ID).zip_bytes()
        st, doc = self._octet("POST", "/api/packs/install", reserved)
        self.assertEqual(st, 409, doc)
        self.assertEqual(doc["code"], "PACK_ID_RESERVED")
        self._assert_no_leaks(json.dumps(doc))

    def test_select_updates_config_and_null_rolls_back(self):
        signed = self._fixture().zip_bytes()
        st, doc = self._octet("POST", "/api/packs/install", signed)
        self.assertEqual(st, 201, doc)
        st, selected = self._json("POST", "/api/packs/select", {"scale_id": "mhc", "pack_id": LOCAL_ID})
        self.assertEqual(st, 200, selected)
        self.assertTrue(selected["ok"])
        self.assertEqual(selected["scale"]["active_pack_id"], LOCAL_ID)
        self.assertEqual(selected["scale"]["active_source"], "local")
        local = [p for p in selected["packs"] if p["pack_id"] == LOCAL_ID][0]
        self.assertTrue(local["active"])
        st, cfg = self._json("GET", "/api/config")
        self.assertEqual(st, 200)
        self.assertEqual(cfg["pack_summary"]["pack_id"], LOCAL_ID)
        self.assertEqual(cfg["pack_summary"]["calibrated_identities_total"], 22)
        st, preview = self._json("GET", "/api/config?pack=" + SHIPPED_ID)
        self.assertEqual(preview["pack_summary"]["pack_id"], SHIPPED_ID)

        st, rolled = self._json("POST", "/api/packs/select", {"scale_id": "mhc", "pack_id": None})
        self.assertEqual(st, 200, rolled)
        self.assertEqual(rolled["scale"]["active_pack_id"], SHIPPED_ID)
        self.assertEqual(rolled["scale"]["active_source"], "shipped")
        st, cfg = self._json("GET", "/api/config")
        self.assertEqual(cfg["pack_summary"]["pack_id"], SHIPPED_ID)

    def test_remove_local_falls_back_and_shipped_is_refused(self):
        signed = self._fixture().zip_bytes()
        self.assertEqual(self._octet("POST", "/api/packs/install", signed)[0], 201)
        self.assertEqual(self._json("POST", "/api/packs/select", {"scale_id": "mhc", "pack_id": LOCAL_ID})[0], 200)
        st, removed = self._json("POST", "/api/packs/remove", {"pack_id": LOCAL_ID})
        self.assertEqual(st, 200, removed)
        self.assertTrue(removed["ok"])
        self.assertTrue(removed["removed"])
        self.assertEqual(removed["pack_id"], LOCAL_ID)
        self.assertEqual(removed["active_pack_id"], SHIPPED_ID)
        st, listed = self._json("GET", "/api/packs")
        self.assertFalse(any(p["pack_id"] == LOCAL_ID for p in listed["packs"]))
        st, cfg = self._json("GET", "/api/config")
        self.assertEqual(cfg["pack_summary"]["pack_id"], SHIPPED_ID)

        st, refused = self._json("POST", "/api/packs/remove", {"pack_id": SHIPPED_ID})
        self.assertEqual(st, 409, refused)
        self.assertEqual(refused["code"], "PACK_SHIPPED_NOT_REMOVABLE")
        st, missing = self._json("POST", "/api/packs/remove", {"pack_id": "no_such_local_pack"})
        self.assertEqual(st, 404, missing)

    def test_foreign_host_and_origin_rejected_and_no_leaks(self):
        signed = self._fixture().zip_bytes()
        for method, path in PACK_ROUTES:
            if method == "GET":
                st, body = self.lv.j("GET", path, headers={"Host": "evil.example"})
                self.assertEqual(st, 403, path)
                st, body = self.lv.j("GET", path, headers={"Origin": "http://evil.example"})
                self.assertEqual(st, 403, path)
            else:
                headers = {"Host": "evil.example"}
                raw = signed if path in ("/api/packs/verify", "/api/packs/install") else None
                body = None if raw is not None else {"scale_id": "mhc", "pack_id": None, "pack_id_remove": LOCAL_ID}
                if path == "/api/packs/remove":
                    body = {"pack_id": LOCAL_ID}
                if path == "/api/packs/select":
                    body = {"scale_id": "mhc", "pack_id": None}
                if raw is not None:
                    headers["Content-Type"] = "application/octet-stream"
                    st, hd, payload = self.lv.req(method, path, headers=headers, raw=raw)
                    self.assertEqual(st, 403, path)
                else:
                    st, body = self.lv.j(method, path, body, headers=headers)
                    self.assertEqual(st, 403, path)
                origin_headers = {"Origin": "http://evil.example"}
                if raw is not None:
                    origin_headers["Content-Type"] = "application/octet-stream"
                    st, hd, payload = self.lv.req(method, path, headers=origin_headers, raw=raw)
                    self.assertEqual(st, 403, path)
                else:
                    st, body = self.lv.j(method, path, body, headers=origin_headers)
                    self.assertEqual(st, 403, path)

        self._octet("POST", "/api/packs/verify", signed)
        self._json("GET", "/api/packs")
        self._json("GET", "/api/config")
        blob = b"".join(self.seen) + b"".join(self.lv.bodies)
        self._assert_no_leaks(blob)
        for key_hex in LP.XLNC_TRUSTED_PUBLIC_KEYS.values():
            self.assertNotIn(key_hex.encode("ascii"), blob)


if __name__ == "__main__":
    unittest.main()
