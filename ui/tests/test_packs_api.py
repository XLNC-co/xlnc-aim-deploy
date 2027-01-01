# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline tests of the loopback /api/packs routes. Synthetic Ed25519 keys only."""
from __future__ import annotations

import hashlib
import json
import os
import re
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

import test_live_wizard as WIZARD  # noqa: E402
import test_performer_measure_ui as PM  # noqa: E402
import test_stub  # noqa: E402
from aim.deploy import local_packs as LP  # noqa: E402
from aim.deploy.mhc_active_tasks import load_active_task_pack  # noqa: E402
from aim.deploy.pack_signature import generate_seed, public_key_from_seed, sign  # noqa: E402
from aimui import server as SERVER  # noqa: E402
from aimui.adapter import VeniceProvider  # noqa: E402
from aimui.keystore import KeyHolder  # noqa: E402
from aimui.panel import resolve_calibrated_panel  # noqa: E402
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
                 key_id: str = KEY_ID, reroute=None,
                 scale_name: str = "Model of Hierarchical Complexity (MHC)"):
        self.reroute, self.scale_name = reroute or {}, scale_name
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
        if self.reroute:
            routes = json.loads((pack_dir / "ROUTES_HOSTED.json").read_text(encoding="utf-8"))
            for judge, model in self.reroute.items():
                routes["routes"][judge]["model_id"] = model
            _write_json(pack_dir / "ROUTES_HOSTED.json", routes)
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
            "scale_name": self.scale_name,
            "calibration_label": manifest["release_label"],
            "calibration_revision": str(manifest["release_no"]),
            "supersedes": [SHIPPED_ID],
            "levels": list(manifest["levels"]),
            "engine": "seat_v1",
            "publisher": "XLNC" if signed else "Example publisher",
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
                "X-AIM-Session: %s\r\n"
                "Content-Type: application/octet-stream\r\n"
                "Content-Length: %d\r\n"
                "\r\n"
            ) % (self.lv.port, self.lv.app.session_token, MAX_PACK_BODY + 1)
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

    def _install_and_tamper(self, active=False):
        """A signed pack that no longer verifies, listed by the real list_packs."""
        signed = self._fixture().zip_bytes()
        self.assertEqual(self._octet("POST", "/api/packs/install", signed)[0], 201)
        if active:
            self.assertEqual(self._json("POST", "/api/packs/select", {"scale_id": "mhc", "pack_id": LOCAL_ID})[0], 200)
        table = next(p for p in self.store.rglob("PUBLISHED_SEVERITY_TABLE.json") if LOCAL_ID in str(p))
        table.write_bytes(table.read_bytes() + b"\n")
        return signed

    def _local_row(self):
        return [p for p in self._json("GET", "/api/packs")[1]["packs"] if p["pack_id"] == LOCAL_ID][0]

    def test_a_pack_that_failed_verification_is_listed_as_failed_and_can_be_replaced(self):
        signed = self._install_and_tamper()
        row = self._local_row()
        self.assertEqual(
            (row["trust"], row["status_label"], row.get("ok"), row.get("problems"), row["removable"]),
            ("UNVERIFIED", "FAILED VERIFICATION", False, ["PACK_SIGNATURE_INVALID"], True))
        shipped = [p for p in self._json("GET", "/api/packs")[1]["packs"] if p["pack_id"] == SHIPPED_ID][0]
        self.assertEqual((shipped["ok"], shipped["problems"]), (True, []))
        # The same file is not called installed while the installed copy is damaged.
        st, again = self._octet("POST", "/api/packs/install", signed)
        self.assertEqual((st, again["ok"], again["code"]), (422, False, "PACK_VERIFY_FAILED"))
        self.assertIn("Remove it first", again["message"])
        self.assertEqual(self._json("POST", "/api/packs/remove", {"pack_id": LOCAL_ID})[0], 200)
        self.assertEqual(self._octet("POST", "/api/packs/install", signed)[0], 201)
        self.assertEqual(self._local_row()["status_label"], "SIGNED / CURRENT")

    def test_a_row_with_ok_false_is_failed_whatever_its_stored_label_says(self):
        for trust, label in (("SIGNED", "SIGNED / CURRENT"), ("UNSIGNED", "COMMUNITY / UNSIGNED")):
            row = SERVER._api_pack_entry({"pack_id": LOCAL_ID, "source": "local", "trust": trust,
                                          "status_label": label, "ok": False, "problems": ["PACK_HASH_MISMATCH"]})
            self.assertEqual((row["trust"], row["status_label"]), ("UNVERIFIED", "FAILED VERIFICATION"))

    def test_the_page_opens_when_the_pack_in_use_failed_verification(self):
        self._install_and_tamper(active=True)
        st, cfg = self._json("GET", "/api/config")
        self.assertEqual(st, 200, cfg)
        self.assertEqual(cfg["pack_summary"]["pack_id"], SHIPPED_ID)
        self.assertEqual((self._local_row()["active"], self._local_row()["status_label"]), (True, "FAILED VERIFICATION"))
        self._json("POST", "/api/key", {"key": test_stub.SENTINEL})
        for extra in ({}, {"pack": LOCAL_ID}):  # nothing is scored with the shipped pack in its place
            self.assertEqual(self._json("POST", "/api/run", test_stub.good_run(reads=1, **extra))[0], 400, extra)
        st, removed = self._json("POST", "/api/packs/remove", {"pack_id": LOCAL_ID})
        self.assertEqual((st, removed["active_pack_id"]), (200, SHIPPED_ID))

    def test_text_an_unsigned_pack_supplies_follows_pack_says(self):
        raw = self._fixture(signed=False, scale_name="Example local scale").zip_bytes()
        seen = self._octet("POST", "/api/packs/verify", raw)[1]
        st, made = self._octet("POST", "/api/packs/install", raw, extra={"X-AIM-Allow-Unsigned": "1"})
        self.assertEqual(st, 201, made)
        self.assertEqual(self._json("POST", "/api/packs/select", {"scale_id": "mhc", "pack_id": LOCAL_ID})[0], 200)
        listed = self._json("GET", "/api/packs")[1]
        row = self._local_row()
        for entry in (seen, made, row, listed["scales"][0]):
            self.assertEqual(entry["scale_name"], "pack says: Example local scale")
        for entry in (seen, row):
            self.assertTrue(entry["release_label"].startswith("pack says: "), entry["release_label"])
            self.assertEqual(entry["status_label"], "COMMUNITY / UNSIGNED")
        self.assertEqual(SERVER._api_pack_entry(
            {"source": "local", "trust": "UNSIGNED", "publisher": "Someone"}).get("publisher"), "pack says: Someone")
        for entry in listed["packs"]:
            if entry["source"] == "shipped":
                self.assertNotIn("pack says", json.dumps(entry))
        signed = self._octet("POST", "/api/packs/verify", self._fixture().zip_bytes())[1]
        self.assertNotIn("pack says", json.dumps(signed))

    def _live(self):
        self.models = []

        def transport(url, headers, body, timeout):
            self.models.append(json.loads(body.decode("utf-8"))["model"])
            reply = WIZARD.decisions_transport if url.endswith("/decisions") else WIZARD.chat_transport
            return reply(url, headers, body, timeout)

        holder = KeyHolder(environ={})
        holder.set_session_key(WIZARD.FAKE_KEY)
        lv = test_stub.Live(App(provider=VeniceProvider(transport=transport), keyholder=holder, environ={}))
        self.addCleanup(lv.close)
        return lv

    def _install_rerouting(self, judge, signed=False):
        raw = self._fixture(signed=signed, reroute={judge: "another-model"}).zip_bytes()
        self.assertEqual(self._octet("POST", "/api/packs/install", raw, extra={"X-AIM-Allow-Unsigned": "1"})[0], 201)

    def test_a_live_run_on_an_unsigned_pack_that_reroutes_a_judge_needs_the_list_confirmed(self):
        judge = resolve_calibrated_panel(10, SHIPPED_ID)[0]["identity"]
        self._install_rerouting(judge)
        lv = self._live()
        self.assertEqual(lv.j("GET", "/api/config")[1].get("rerouted_judges"), [])
        rows = lv.j("GET", "/api/config?pack=" + LOCAL_ID)[1]["rerouted_judges"]
        self.assertEqual([(r["judge"], r["model"]) for r in rows], [(judge, "another-model")])
        self.assertNotEqual(rows[0]["shipped_model"], "another-model")

        run = {"level": "L10", "text": "A short text.", "reads": 1, "pack": LOCAL_ID}
        for given in ({}, {"confirmed_routes": True}, {"confirmed_routes": []}, {"certainty": "95%"}, {"level": "L8"},
                      {"confirmed_routes": [dict(rows[0], model="a-third-model")]},
                      {"confirmed_routes": [{"judge": [], "model": {}}]}):
            st, err = lv.j("POST", "/api/run", dict(run, **given))
            self.assertEqual((st, err.get("error", {}).get("code")), (409, "ROUTES_NOT_CONFIRMED"), given)
        self.assertEqual(self.models, [])
        # A judge that is turned off is not called, so it needs no answer.
        for given, called in (({"disabled_judges": [judge]}, False), ({"confirmed_routes": rows}, True)):
            st, job = lv.j("POST", "/api/run", dict(run, **given))
            self.assertEqual(st, 200, job)
            self.assertEqual(lv.wait(job["job"])["status"], "done")
            self.assertEqual("another-model" in self.models, called)

    def test_active_scoring_needs_the_same_answer(self):
        task = load_active_task_pack()["tasks"][0]["task_id"]
        lv = self._live()
        body = {"level": "L10", "responses": {task: "A short text."}}
        judges = lv.j("POST", "/api/active/score", body)[1]["judge_ids"]
        self._install_rerouting(judges[0])
        self.assertEqual(self._json("POST", "/api/packs/select", {"scale_id": "mhc", "pack_id": LOCAL_ID})[0], 200)
        body["confirmed_calls"] = len(judges)
        st, err = lv.j("POST", "/api/active/score", body)
        self.assertEqual((st, err.get("error", {}).get("code")), (409, "ROUTES_NOT_CONFIRMED"))
        self.assertEqual(self.models, [])
        rows = lv.j("GET", "/api/config")[1]["rerouted_judges"]
        st, job = lv.j("POST", "/api/active/score", dict(body, confirmed_routes=rows))
        self.assertEqual(st, 200, job)
        lv.wait(job["job"])
        self.assertIn("another-model", self.models)

    def test_a_signed_pack_may_change_a_route_without_a_question(self):
        self._install_rerouting(resolve_calibrated_panel(10, SHIPPED_ID)[0]["identity"], signed=True)
        self.assertEqual(self._json("GET", "/api/config?pack=" + LOCAL_ID)[1].get("rerouted_judges"), [])

    def test_the_app_and_the_command_line_share_one_definition_of_a_rerouted_judge(self):
        from aim.deploy.live import rating
        judge = resolve_calibrated_panel(10, SHIPPED_ID)[0]["identity"]
        self._install_rerouting(judge)
        routes = rating.load_routes(rating.load_pack_manifest(LOCAL_ID)[1])
        core = rating.rerouted_judges(SERVER._pack_judges(LOCAL_ID), routes, LOCAL_ID)
        self.assertEqual([row[:2] for row in core], [(judge, "another-model")])
        keys = ("judge", "model", "shipped_model")
        self.assertEqual(SERVER._rerouted_judges(LOCAL_ID), [dict(zip(keys, row)) for row in core])
        with mock.patch.object(rating, "rerouted_judges", return_value=[("a", "b", "c")]):
            self.assertEqual(SERVER._rerouted_judges(LOCAL_ID, ["a"]), [dict(zip(keys, "abc"))])

    def test_the_intended_use_page_is_served_from_this_copy_and_linked_in_help(self):
        html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
        drawer = html[html.index('<div id="helpDrawer"'):]
        self.assertIn('href="/docs/INTENDED_USE.md"', drawer)
        page = Path(self.tmp.name) / "INTENDED_USE.md"
        with mock.patch.object(SERVER, "INTENDED_USE_FILE", page, create=True):
            self.assertEqual(self.lv.req("GET", "/docs/INTENDED_USE.md")[0], 404)
            page.write_text("# Intended use\n", encoding="utf-8")
            st, head, body = self.lv.req("GET", "/docs/INTENDED_USE.md")
        self.assertEqual(st, 200)
        self.assertIn(b"<h1>Intended use</h1>", body)
        self.assertNotIn(b"# Intended use", body)
        self.assertEqual({k.lower(): v for k, v in dict(head).items()}["content-type"], "text/html; charset=utf-8")
        st, _, body = self.lv.req("GET", "/docs/INTENDED_USE.md")
        self.assertEqual(st, 200)
        links = re.findall(r'<a href="([^"]+)">', body.decode("utf-8"))
        self.assertEqual(sorted(links), ["CERTAINTY.md", "KNOWN_PROBLEMS.md", "MHC_SCALE.md",
                                         "RELEASE_NOTES.md", "REQUIREMENTS.md", "TRUST_AND_RIGOR.md"])
        for link in links:
            st, _, linked = self.lv.req("GET", "/docs/" + link)
            self.assertEqual(st, 200, link)
            self.assertEqual(linked, (SERVER.INTENDED_USE_FILE.parent / link).read_bytes())
        self.assertEqual(self.lv.req("GET", "/docs/README.md")[0], 404)
        self.assertEqual(self.lv.req("GET", "/docs/../README.md")[0], 404)

    def test_the_selection_history_names_the_app_as_the_source(self):
        signed = self._fixture().zip_bytes()
        with mock.patch.object(LP, "install_bundle", wraps=LP.install_bundle) as install:
            self.assertEqual(self._octet("POST", "/api/packs/install", signed)[0], 201)
        self.assertEqual(install.call_args.kwargs.get("selection_source"), "ui")
        for path, body in (("/api/packs/select", {"scale_id": "mhc", "pack_id": LOCAL_ID}),
                           ("/api/packs/select", {"scale_id": "mhc", "pack_id": None}),
                           ("/api/packs/select", {"scale_id": "mhc", "pack_id": LOCAL_ID}),
                           ("/api/packs/remove", {"pack_id": LOCAL_ID})):
            st, doc = self._json("POST", path, body)
            self.assertEqual(st, 200, doc)
        lines = [json.loads(line) for line in
                 (self.store / "selection_history.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual([(row["source"], row["action"], row["old_pack_id"], row["new_pack_id"]) for row in lines],
                         [("ui", "select", None, LOCAL_ID), ("ui", "select", LOCAL_ID, None),
                          ("ui", "select", None, LOCAL_ID), ("ui", "remove", LOCAL_ID, None)])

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


# The page stand-in, with the pack list and the route question.
PAGE = PM.DOM + r"""
const S = { live: true, activeScaleId: 'mhc', disabledJudges: {}, packsApiAvailable: true, cfg: { rerouted_judges: [] } };
const focused = [], made = [];
Node.prototype.focus = function () { focused.push(this.id); };
Node.prototype.click = function () { (this.listeners.click || []).forEach(f => f.call(this)); };
function focusView(n) { focused.push(n.id); }
function removeLocalPack(id, again) { made.push([id, again]); }
function selectScaleAndPack() {} function setScaleMode() {}
let packButtons = []; function syncPackSwitch() {}
let trust = 'UNSIGNED';
function getScaleDisplay() { return { trust: trust }; }
function getActivePackObj() { return S.packsData.packs[0]; }
function getActiveScaleObj() { return S.packsData.scales[0]; }
['scaleList', 'scaleActiveCount', 'runRoutes', 'runBtn', 'runMsg'].forEach(id => add(id, 'div'));
function texts(tag) { return root.all().filter(n => n.tagName === tag).map(n => n.textContent); }
"""


class PackPageTest(unittest.TestCase):
    def node(self, body, *names):
        PM.TestPerformerMeasureUi.node(self, PAGE + PM.TestPerformerMeasureUi.extract(self, *names) + body)

    def setUp(self):
        self.js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")

    def test_failed_row_shows_the_label_the_problem_and_remove_and_reinstall(self):
        self.node(r"""
const failed = { pack_id: 'local_a_r1', source: 'local', scale_id: 'mhc', trust: 'XLNC_SIGNED', status_label: 'SIGNED / CURRENT',
  release_label: 'pack says: Example', levels: [10], ok: false, problems: ['PACK_SIGNATURE_INVALID'], removable: true };
S.packsData = { scales: [{ scale_id: 'mhc', scale_name: 'MHC', active_pack_id: 'shipped_r1' }], packs: [
  { pack_id: 'shipped_r1', source: 'shipped', scale_id: 'mhc', trust: 'UNSIGNED', status_label: 'COMMUNITY / UNSIGNED', ok: true }, failed] };
drawScaleList();
const row = root.querySelectorAll('.scale-version-row')[1];
assert.ok(row.textContent.includes('FAILED VERIFICATION'), row.textContent);
assert.ok(row.textContent.includes('pack says: Example'));
assert.ok(row.textContent.includes('PACK_SIGNATURE_INVALID: The cryptographic signature did not verify'));
assert.ok(!/Signed ·|✓|CURRENT|Unsigned/.test(row.textContent), row.textContent);
const buttons = row.all().filter(n => n.tagName === 'button');
assert.deepStrictEqual(buttons.map(b => b.textContent), ['Remove and reinstall']);
buttons[0].click();
assert.deepStrictEqual(made, [['local_a_r1', true]]);
assert.strictEqual(trustPillSpec({ trust: 'UNVERIFIED' }).shortText, 'FAILED VERIFICATION');
assert.strictEqual(trustPillSpec({ trust: 'UNSIGNED', status_label: 'SIGNED / CURRENT' }).shortText, 'Unsigned');
assert.strictEqual(shortScaleName('other', 'pack says: Fake (MHC)'), 'other');
assert.strictEqual(displayVersion({ pack_id: 'cal_2031_01_x_r9', release_label: 'pack says: Example' }), 'pack says: Example');
""", "formatPackLabel", "isPackClaim", "displayVersion", "formatLevelList", "shortScaleName", "packFailed",
                  "packProblemText", "packErrorExplanation", "trustPillSpec", "drawScaleList")

    def test_removing_a_failed_pack_opens_the_import_sheet(self):
        body = PM.js_function(self.js, "removeLocalPack")
        self.assertIn("if (reinstall) { openPackSheet(null); }", body)

    def test_a_live_run_asks_about_each_rerouted_judge_once_per_start(self):
        self.node(r"""
let starts = 0;
byId('runBtn').addEventListener('click', () => { if (packReady('run', 'runBtn', 'runMsg')) starts += 1; });
const press = id => byId(id).click();
press('runBtn');
assert.strictEqual(starts, 1);
S.cfg.rerouted_judges = [{ judge: 'judge-a', model: 'another-model', shipped_model: 'judge-a' }];
press('runBtn');
assert.strictEqual(starts, 1);
assert.strictEqual(byId('runRoutes').hidden, false);
assert.deepStrictEqual(texts('li'), ['judge-a: sent to another-model (shipped route: judge-a)']);
assert.ok(texts('p')[0].startsWith('This pack is COMMUNITY / UNSIGNED. It sends this judge to a different model'));
assert.strictEqual(focused.pop(), 'runRoutesText');
press('runRoutesCancelBtn');
assert.deepStrictEqual([starts, byId('runRoutes').hidden, byId('runMsg').textContent, focused.pop()],
  [1, true, 'No judge call was made.', 'runBtn']);
press('runBtn'); press('runRoutesConfirmBtn');
assert.deepStrictEqual([starts, byId('runRoutes').hidden], [2, true]);
press('runBtn');
assert.strictEqual(starts, 2);
S.cfg.rerouted_judges = S.cfg.rerouted_judges.concat([{ judge: 'judge-b', model: 'm', shipped_model: 'judge-b' }]);
press('runRoutesConfirmBtn');
assert.strictEqual(starts, 2, 'an answer covers only the list that was shown');
S.disabledJudges = { 'judge-a': true, 'judge-b': true }; press('runBtn');
assert.strictEqual(starts, 3);
S.disabledJudges = {}; S.live = false; press('runBtn');
assert.strictEqual(starts, 4);
trust = 'UNVERIFIED'; press('runBtn');
assert.strictEqual(starts, 4);
assert.ok(byId('runMsg').textContent.startsWith('The pack in use failed verification, so nothing was run.'));
""", "isJudgeDisabled", "reroutedJudges", "packReady")

    def test_every_live_start_asks_first_and_sends_the_answer(self):
        for name, call in (("run", "runBtn"), ("cmp", "cmpRunBtn")):
            start = self.js.index('  byId("%s").addEventListener("click"' % call)
            handler = self.js[start:self.js.index("\n  });", start)]
            self.assertIn('if (!packReady("%s", "%s", "%sMsg")) { return; }' % (name, call, call[:-3]), handler)
        active = PM.js_function(self.js, "startActiveScore")
        self.assertIn('if (!packReady("active", "activeScoreBtn", "activeScoreStatus")) { return; }', active)
        # Measuring the missing samples of a comparison is a start of its own.
        rerun = PM.js_function(self.js, "rerunMissingSamples")
        ask = 'if (!packReady("cmpRerun", "cmpRerunBtn", "cmpRerunMsg")) { return; }'
        self.assertIn(ask, rerun)
        self.assertLess(rerun.index(ask), rerun.index("runComparison(plan, limits);"))
        partial = PM.js_function(self.js, "renderPartialComparison")
        for name in ("cmpRerunBtn", "cmpRerunMsg", "cmpRerunRoutes"):
            self.assertIn('.id = "%s";' % name, partial)
        self.assertEqual(self.js.count("if (S.live) { body.confirmed_routes = reroutedJudges(); }"), 3)
        html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
        for name in ("run", "cmp", "active"):
            self.assertEqual(html.count('id="%sRoutes" role="group" aria-labelledby="%sRoutesText" hidden' % (name, name)), 1)


if __name__ == "__main__":
    unittest.main()
