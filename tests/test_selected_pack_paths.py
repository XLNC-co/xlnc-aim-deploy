# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Selected local packs reach every scoring and listing path. Offline. Throwaway keys only."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))
sys.path.insert(0, str(TREE / "tests"))

from aim.deploy import local_packs as LP  # noqa: E402
from aim.deploy import mcp  # noqa: E402
from aim.deploy import pack_select  # noqa: E402
from aim.deploy import passive_runtime_bank as runtime  # noqa: E402
from aim.deploy import seat_scoring as ss  # noqa: E402
from aim.deploy.tools import live_judge  # noqa: E402
from aim_inspect.scorer import score_seat_order  # noqa: E402
from pack_fixtures import ADDED, CHANGED, KEY_ID, SRC, build_tree, new_seed  # noqa: E402

ORDER_CLEF = {
    "schema": "aim.deploy.seat_order.v1",
    "level": 10,
    "ratings": [{"identity": CHANGED, "category": 5}, {"identity": CHANGED, "category": 6},
                {"identity": CHANGED, "category": 5}, {"identity": CHANGED, "category": 4}],
}
ORDER_NEW = {
    "schema": "aim.deploy.seat_order.v1",
    "level": 10,
    "ratings": [{"identity": ADDED, "category": 5}, {"identity": ADDED, "category": 6},
                {"identity": ADDED, "category": 4}, {"identity": ADDED, "category": 5}],
}
EMPTY_SHA = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
BASELINE = {
    "order": "ba003b7ca49f395093ede0816bb60062cf0fe8d79505a3bc084964b8c120cb13",
    "dry": "3c90e95bc527fd02b7ef5310fb92ba3e4136d117936d37be0814401cde45b8e2",
    "text": "ad82f919c0ff54884688a98f26bd70f10b9a96cf91ddd6dc45c48c4828161af4",
    "list10": "69db0860cdc1d5fd91e7ea8cc65c24bdd1255da84856a86b5f31a526651d150f",
    "list8": "ff8f599eab80907d9334501dac925cede7ca10839f2a68dd9989b4553aeca419",
    "r4": "85a521b36320839a0e2f46c66966d6b5a39e86d9ef8cbde38c09d43f9b82a6dc",
    "r4list": "94e2e5b07129e72cec60dc4b59d2fae241d38ddbcb5d818a42af5a1b183be213",
    "r4dry": "b235a2b1eadfa6b6f66f56233686987c6db4036dffbbd50fab33244ef9f4bab1",
    "l8": "ad578800abee4d8c106984fafc48aa576e2b8a62115f0fec9112de0161a208f1",
    "l8list": "5e3b01b0a678aae24d8e6b3f31e173e901a34083bee462add80eeb235a3b32a1",
    "l8dry": "5f57e155d9182ce12300776fbc4f2e101220c794c22fe05c5b4d98da38f8c32d",
}


def _cli(args, env):
    return subprocess.run(
        [sys.executable, "-B", "-m", "aim.deploy.tools.score_order"] + args,
        cwd=str(TREE), capture_output=True, env=env,
    )


class SelectedPackPathTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Path(self.tmp.name) / "store"
        self.store.mkdir()
        self.home = Path(self.tmp.name) / "home"
        self.home.mkdir()
        self.env = {
            "PATH": "/usr/bin:/bin",
            "PYTHONDONTWRITEBYTECODE": "1",
            "HOME": str(self.home),
            "AIM_PACKS_DIR": str(self.store),
            "AIM_CALIBRATION_NOW_UTC": "2026-12-28T12:00:00Z",
        }
        self.env_patch = mock.patch.dict(os.environ, self.env, clear=False)
        self.env_patch.start()
        self.addCleanup(self.env_patch.stop)

    def _install_unsigned(self, pack_id, mode, **kwargs):
        root = Path(self.tmp.name) / ("fx-" + pack_id)
        build_tree(root, pack_id, mode, signed=False, **kwargs)
        LP.install_bundle(root, allow_unsigned=True, store=self.store)
        return root

    def _install_signed(self, pack_id, mode, seed, trusted, **kwargs):
        root = Path(self.tmp.name) / ("fx-" + pack_id)
        build_tree(root, pack_id, mode, signed=True, seed=seed, **kwargs)
        LP.install_bundle(root, trusted_keys=trusted, store=self.store)
        return root

    def test_app_version_matches_release_files(self):
        pyproject = (TREE / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn('version = "2.1.0"', pyproject)
        self.assertEqual(LP.APP_VERSION, "2.1.0")
        self.assertEqual(mcp.SERVER_VERSION, LP.APP_VERSION)
        citation = (TREE / "CITATION.cff").read_text(encoding="utf-8")
        self.assertIn('version: "2.1.0"', citation)
        server = json.loads((TREE / "server.json").read_text(encoding="utf-8"))
        self.assertEqual(server["version"], "2.1.0")

    def test_byte_identical_with_empty_store_and_unselected_pack(self):
        order = str(TREE / "data" / "seat_orders" / "order_l10.json")
        cases = [
            (["--order", order], BASELINE["order"]),
            (["--order", order, "--dry-run"], BASELINE["dry"]),
            (["--order", order, "--format", "text"], BASELINE["text"]),
            (["--list-level", "10"], BASELINE["list10"]),
            (["--list-level", "8"], BASELINE["list8"]),
            (["--order", order, "--pack", SRC], BASELINE["order"]),
            (["--list-level", "10", "--pack", SRC], BASELINE["list10"]),
            (["--order", order, "--dry-run", "--pack", SRC], BASELINE["dry"]),
            (["--order", order, "--pack", "cal_2027_01_b9offset_only_r4"], BASELINE["r4"]),
            (["--list-level", "10", "--pack", "cal_2027_01_b9offset_only_r4"], BASELINE["r4list"]),
            (["--order", order, "--dry-run", "--pack", "cal_2027_01_b9offset_only_r4"], BASELINE["r4dry"]),
            (["--order", order, "--pack", "cal_2027_01_l8l12"], BASELINE["l8"]),
            (["--list-level", "10", "--pack", "cal_2027_01_l8l12"], BASELINE["l8list"]),
            (["--order", order, "--dry-run", "--pack", "cal_2027_01_l8l12"], BASELINE["l8dry"]),
        ]
        for args, digest in cases:
            out = _cli(args, self.env)
            self.assertEqual(out.returncode, 0, args)
            self.assertEqual(hashlib.sha256(out.stdout).hexdigest(), digest, args)
            self.assertEqual(hashlib.sha256(out.stderr).hexdigest(), EMPTY_SHA, args)
        self._install_unsigned("test_unselected_r1", "recal")
        for args, digest in cases:
            out = _cli(args, self.env)
            self.assertEqual(hashlib.sha256(out.stdout).hexdigest(), digest, args)

    def test_cli_uses_selected_recal_and_new_judge_packs(self):
        self._install_unsigned("test_recal_r1", "recal")
        LP.select_pack("mhc", "test_recal_r1", store=self.store)
        order_path = Path(self.tmp.name) / "clef.json"
        order_path.write_text(json.dumps(ORDER_CLEF), encoding="utf-8")
        shipped = _cli(["--order", str(order_path), "--pack", SRC], self.env)
        local = _cli(["--order", str(order_path)], self.env)
        self.assertEqual(local.returncode, 0, local.stderr)
        shipped_doc = json.loads(shipped.stdout)
        local_doc = json.loads(local.stdout)
        self.assertTrue(local_doc["scored"])
        self.assertNotEqual(local_doc["location"], shipped_doc["location"])
        self.assertIn("test_recal_r1", local_doc["calibration_version"])
        replay = _cli(["--order", str(order_path), "--pack", SRC], self.env)
        self.assertEqual(replay.stdout, shipped.stdout)
        explicit = _cli(["--order", str(order_path), "--pack", "test_recal_r1"], self.env)
        self.assertEqual(explicit.stdout, local.stdout)
        dry = _cli(["--order", str(order_path), "--dry-run"], self.env)
        self.assertEqual(dry.returncode, 0)
        unknown = _cli(["--order", str(order_path), "--pack", "no-such-local-pack"], self.env)
        self.assertEqual(unknown.returncode, 4)
        self.assertEqual(json.loads(unknown.stdout)["refusal"]["code"], "PACK_UNKNOWN")

        self._install_unsigned("test_newjudge_r1", "add")
        LP.select_pack("mhc", "test_newjudge_r1", store=self.store)
        listing = json.loads(_cli(["--list-level", "10"], self.env).stdout)
        ids = [row["identity"] for row in listing["seats"]]
        self.assertIn(ADDED, ids)
        new_path = Path(self.tmp.name) / "new.json"
        new_path.write_text(json.dumps(ORDER_NEW), encoding="utf-8")
        scored = json.loads(_cli(["--order", str(new_path)], self.env).stdout)
        self.assertTrue(scored["scored"], scored)
        self.assertIn("test_newjudge_r1", scored["calibration_version"])

        self._install_unsigned("test_both_r1", "both")
        LP.select_pack("mhc", "test_both_r1", store=self.store)
        both = json.loads(_cli(["--order", str(order_path)], self.env).stdout)
        self.assertTrue(both["scored"])
        self.assertIn("test_both_r1", both["calibration_version"])

    def test_mcp_inspect_and_cli_agree(self):
        self._install_unsigned("test_recal_r1", "recal")
        LP.select_pack("mhc", "test_recal_r1", store=self.store)
        raw = json.dumps(ORDER_CLEF)
        cli = json.loads(_cli(["--order", "-"], dict(self.env)).stdout) if False else None
        proc = subprocess.run(
            [sys.executable, "-B", "-m", "aim.deploy.tools.score_order", "--order", "-"],
            input=raw.encode("utf-8"), cwd=str(TREE), capture_output=True, env=self.env,
        )
        cli = json.loads(proc.stdout)
        mcp_doc = mcp.tool_score_order({"order": ORDER_CLEF})
        mcp_result = json.loads(mcp_doc["content"][0]["text"])["result"]
        inspect = score_seat_order(ORDER_CLEF)
        self.assertEqual(cli["location"], mcp_result["location"])
        self.assertEqual(cli["se"], mcp_result["se"])
        self.assertEqual(cli["calibration_version"], mcp_result["calibration_version"])
        self.assertEqual(inspect.value["location"], cli["location"])
        listed = json.loads(_cli(["--list-level", "10"], self.env).stdout)
        mcp_list = json.loads(mcp.tool_list_seats({"level": 10})["content"][0]["text"])
        self.assertEqual(mcp_list["pack_id"], "test_recal_r1")
        self.assertTrue(mcp_list["seats"])
        listed_ids = {row["identity"] for row in listed["seats"]}
        self.assertTrue(set(mcp_list["seats"]) <= listed_ids)

    def test_live_judge_dry_run_and_canonical_estimate_use_planning_pack(self):
        self._install_unsigned("test_recal_r1", "recal")
        LP.select_pack("mhc", "test_recal_r1", store=self.store)
        text = Path(self.tmp.name) / "text.txt"
        text.write_text("sample text for dry run\n", encoding="utf-8")
        out = subprocess.run(
            [sys.executable, "-B", "-m", "aim.deploy.tools.live_judge", "--dry-run",
             "--level", "10", "--judges", CHANGED, "--text", str(text)],
            cwd=str(TREE), capture_output=True, env=self.env,
        )
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("test_recal_r1", out.stdout.decode("utf-8"))
        data = pack_select.load_seat_data(pack_id="test_recal_r1")
        self.assertEqual(data.pack_id, "test_recal_r1")
        doc = ss.score_order_document(ORDER_CLEF, data=data)
        self.assertTrue(doc["scored"])
        self.assertIn("test_recal_r1", doc["calibration_version"])

    def test_picker_and_judge_access_use_selected_pack(self):
        root = self._install_unsigned("test_newjudge_r1", "add")
        LP.select_pack("mhc", "test_newjudge_r1", store=self.store)
        listing = TREE / "packs" / "cal_2027_01_l8l12" / "LISTING_EXAMPLE.json"
        picker = subprocess.run(
            [sys.executable, "-B", "-m", "aim.deploy.tools.seat_picker",
             "--pack", str(root / "packs" / "test_newjudge_r1" / "PACK.json"),
             "--routes", str(root / "packs" / "test_newjudge_r1" / "ROUTES_HOSTED.json"),
             "--listing", str(listing), "--level", "10", "--run-end", "2026-12-19T00:00:00Z"],
            cwd=str(TREE), capture_output=True, env=self.env,
        )
        self.assertEqual(picker.returncode, 0, picker.stderr)
        picked = json.loads(picker.stdout)
        self.assertIn("test_newjudge_r1", picked["calibration_version"])
        access = subprocess.run(
            [sys.executable, "-B", "-m", "aim.deploy.tools.judge_access",
             "--level", "10", "--as-of", "2026-12-19T00:00:00Z"],
            cwd=str(TREE), capture_output=True, env=self.env,
        )
        self.assertEqual(access.returncode, 0, access.stderr)
        reached = json.loads(access.stdout)
        self.assertIn("test_newjudge_r1", reached["calibration_version"])
        ids = [row["identity"] for row in reached["judges"]]
        self.assertIn(ADDED, ids)

    def test_rollback_tamper_registry_and_concurrency(self):
        self._install_unsigned("test_recal_r1", "recal")
        self._install_unsigned("test_both_r1", "both")
        LP.select_pack("mhc", "test_recal_r1", store=self.store)
        first = pack_select.load_seat_data().pack_id
        self.assertEqual(first, "test_recal_r1")
        LP.select_pack("mhc", "test_both_r1", store=self.store)
        self.assertEqual(pack_select.load_seat_data().pack_id, "test_both_r1")
        LP.select_pack("mhc", None, store=self.store)
        self.assertEqual(pack_select.load_seat_data().pack_id, SRC)
        LP.select_pack("mhc", "test_recal_r1", store=self.store)
        LP.remove_pack("test_recal_r1", store=self.store)
        self.assertEqual(pack_select.resolve()[1], SRC)

        root = Path(self.tmp.name) / "fx-retamper"
        build_tree(root, "test_retamper_r1", "recal", signed=False)
        LP.install_bundle(root, allow_unsigned=True, store=self.store)
        LP.select_pack("mhc", "test_retamper_r1", store=self.store)
        registry = LP.read_registry(self.store)
        installed = [row for row in registry["installed"] if row["pack_id"] == "test_retamper_r1"][0]
        table = Path(installed["root"]) / "packs" / "test_retamper_r1" / "PUBLISHED_SEVERITY_TABLE.json"
        table.write_bytes(table.read_bytes() + b"\n")
        tampered = _cli(["--list-level", "10"], self.env)
        self.assertEqual(tampered.returncode, 4)
        self.assertEqual(json.loads(tampered.stdout)["refusal"]["code"], "SEAT_DATA_INVALID")

        (self.store / "registry.json").write_text("{not json", encoding="utf-8")
        bad = _cli(["--list-level", "10"], self.env)
        self.assertEqual(bad.returncode, 4)
        self.assertEqual(json.loads(bad.stdout)["refusal"]["code"], "SEAT_DATA_INVALID")

        empty = Path(self.tmp.name) / "empty-store"
        empty.mkdir()
        env = dict(self.env, AIM_PACKS_DIR=str(empty))
        missing = _cli(["--list-level", "10"], env)
        self.assertEqual(missing.returncode, 0)

        seed, pub = new_seed()
        trusted = {KEY_ID: pub}
        store2 = Path(self.tmp.name) / "store2"
        store2.mkdir()
        root = Path(self.tmp.name) / "signed"
        build_tree(root, "test_signed_r1", "recal", signed=True, seed=seed)
        with mock.patch.dict(LP.XLNC_TRUSTED_PUBLIC_KEYS, trusted, clear=False):
            LP.install_bundle(root, trusted_keys=trusted, store=store2)
            LP.select_pack("mhc", "test_signed_r1", store=store2, trusted_keys=trusted)
            before = dict(os.environ)
            errors = []

            def worker(kind):
                try:
                    if kind == "local":
                        data = pack_select.load_seat_data(store_dir=store2)
                        if data.pack_id != "test_signed_r1":
                            errors.append(data.pack_id)
                    else:
                        data = pack_select.load_seat_data(pack_id=SRC, store_dir=store2)
                        if data.pack_id != SRC:
                            errors.append(data.pack_id)
                except Exception as exc:
                    errors.append(repr(exc))

            threads = [threading.Thread(target=worker, args=("local" if i % 2 == 0 else "shipped",))
                       for i in range(8)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            self.assertEqual(errors, [])
            self.assertEqual(dict(os.environ), before)

    def test_item_bank_and_min_app_version(self):
        v3_sha = hashlib.sha256((TREE / "data" / "mhc_passive_narrowband_v3.json").read_bytes()).hexdigest()
        v1_sha = hashlib.sha256((TREE / "data" / "mhc_canonical_items_v1.json").read_bytes()).hexdigest()
        self.assertEqual(runtime.select_runtime_bank(pack_id=SRC)["bank_id"], runtime.V3_ID)

        root = Path(self.tmp.name) / "bank-v3"
        build_tree(root, "test_bank_v3", "recal", signed=False,
                   item_bank={"passive_bank_id": "mhc_passive_narrowband_v3", "sha256": v3_sha})
        LP.install_bundle(root, allow_unsigned=True, store=self.store)
        LP.select_pack("mhc", "test_bank_v3", store=self.store)
        self.assertEqual(runtime.select_runtime_bank()["bank_id"], runtime.V3_ID)

        LP.select_pack("mhc", None, store=self.store)
        root = Path(self.tmp.name) / "bank-none"
        build_tree(root, "test_bank_none", "recal", signed=False)
        LP.install_bundle(root, allow_unsigned=True, store=self.store)
        LP.select_pack("mhc", "test_bank_none", store=self.store)
        bank = runtime.select_runtime_bank()
        self.assertEqual(bank["bank_id"], runtime.V1_ID)

        bad = Path(self.tmp.name) / "bank-bad"
        build_tree(bad, "test_bank_bad", "recal", signed=False,
                   item_bank={"passive_bank_id": "not-a-bank", "sha256": v1_sha})
        with self.assertRaises(LP.LocalPackError) as raised:
            LP.verify_bundle(bad, allow_unsigned=True, store=self.store)
        self.assertEqual(raised.exception.code, "PACK_ITEM_BANK_UNKNOWN")

        mismatch = Path(self.tmp.name) / "bank-mismatch"
        build_tree(mismatch, "test_bank_mismatch", "recal", signed=False,
                   item_bank={"passive_bank_id": "mhc_passive_narrowband_v3", "sha256": v1_sha})
        with self.assertRaises(LP.LocalPackError) as raised:
            LP.install_bundle(mismatch, allow_unsigned=True, store=self.store)
        self.assertEqual(raised.exception.code, "PACK_ITEM_BANK_UNKNOWN")

        old = Path(self.tmp.name) / "too-old-format"
        build_tree(old, "test_bad_ver", "recal", signed=False, min_app_version="2.1")
        with self.assertRaises(LP.LocalPackError) as raised:
            LP.verify_bundle(old, allow_unsigned=True, store=self.store)
        self.assertEqual(raised.exception.code, "PACK_SCALE_INVALID")

        future = Path(self.tmp.name) / "future"
        build_tree(future, "test_future_ver", "recal", signed=False, min_app_version="9.0.0")
        with self.assertRaises(LP.LocalPackError) as raised:
            LP.verify_bundle(future, allow_unsigned=True, store=self.store)
        self.assertEqual(raised.exception.code, "PACK_APP_TOO_OLD")
        with self.assertRaises(LP.LocalPackError) as raised:
            LP.install_bundle(future, allow_unsigned=True, store=self.store)
        self.assertEqual(raised.exception.code, "PACK_APP_TOO_OLD")

        cli = subprocess.run(
            [sys.executable, "-B", "-m", "aim.deploy.tools.local_packs", "verify", str(future), "--allow-unsigned"],
            cwd=str(TREE), capture_output=True, env=self.env,
        )
        self.assertEqual(cli.returncode, 4)
        self.assertEqual(json.loads(cli.stdout)["code"], "PACK_APP_TOO_OLD")

    def test_signed_in_process_labels_and_refusals(self):
        seed, pub = new_seed()
        trusted = {KEY_ID: pub}
        root = Path(self.tmp.name) / "signed-ok"
        build_tree(root, "test_signed_ok", "recal", signed=True, seed=seed)
        with mock.patch.dict(LP.XLNC_TRUSTED_PUBLIC_KEYS, trusted, clear=False):
            verified = LP.verify_bundle(root, trusted_keys=trusted, store=self.store)
            self.assertEqual(verified["status_label"], "SIGNED / CURRENT")
            LP.install_bundle(root, trusted_keys=trusted, store=self.store)
            LP.select_pack("mhc", "test_signed_ok", store=self.store, trusted_keys=trusted)
            data = pack_select.load_seat_data()
            self.assertEqual(data.pack_id, "test_signed_ok")
            self.assertEqual(data.pack_commercial_status, "SIGNED / CURRENT")

        bad_key = Path(self.tmp.name) / "signed-bad"
        other, _pub = new_seed()
        build_tree(bad_key, "test_signed_bad", "recal", signed=True, seed=other)
        with self.assertRaises(LP.LocalPackError) as raised:
            LP.verify_bundle(bad_key, trusted_keys=trusted, store=self.store)
        self.assertIn(raised.exception.code, ("PACK_SIGNATURE_INVALID", "NO_TRUSTED_KEY"))

        unknown = Path(self.tmp.name) / "signed-unknown"
        build_tree(unknown, "test_signed_unknown", "recal", signed=True, seed=seed, key_id="no-such-key")
        with self.assertRaises(LP.LocalPackError) as raised:
            LP.verify_bundle(unknown, trusted_keys=trusted, store=self.store)
        self.assertEqual(raised.exception.code, "NO_TRUSTED_KEY")

        future_sig = Path(self.tmp.name) / "signed-future"
        build_tree(future_sig, "test_signed_future", "recal", signed=True, seed=seed,
                   issued="2099-01-01T00:00:00Z", until="2099-02-01T00:00:00Z")
        with self.assertRaises(LP.LocalPackError) as raised:
            LP.verify_bundle(future_sig, trusted_keys=trusted, store=self.store)
        self.assertEqual(raised.exception.code, "PACK_SIGNATURE_INVALID")

        expired = Path(self.tmp.name) / "signed-expired"
        build_tree(expired, "test_signed_expired", "recal", signed=True, seed=seed,
                   issued="2020-01-01T00:00:00Z", until="2020-02-01T00:00:00Z")
        got = LP.verify_bundle(expired, trusted_keys=trusted, store=self.store)
        self.assertTrue(got["ok"])
        self.assertEqual(got["status_label"], "SIGNED / UPDATE AVAILABLE")

        altered = Path(self.tmp.name) / "signed-altered"
        build_tree(altered, "test_signed_altered", "recal", signed=True, seed=seed)
        scale = altered / "packs" / "test_signed_altered" / "SCALE.json"
        scale.write_bytes(scale.read_bytes() + b" ")
        with self.assertRaises(LP.LocalPackError) as raised:
            LP.verify_bundle(altered, trusted_keys=trusted, store=self.store)
        self.assertEqual(raised.exception.code, "PACK_SIGNATURE_INVALID")

        unsigned = Path(self.tmp.name) / "unsigned-child"
        build_tree(unsigned, "test_untrusted_child", "recal", signed=True, seed=seed)
        LP.install_bundle  # keep install path unused for untrusted child
        # Install is refused without the throwaway key; a child with production keys must refuse a signed pack.
        with self.assertRaises(LP.LocalPackError):
            LP.install_bundle(unsigned, store=self.store)


if __name__ == "__main__":
    unittest.main()
