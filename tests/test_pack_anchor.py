# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Tests of the release anchor of packs/INDEX.json and of the signature path of the packs in the packs/ tree.

Every change is made in a temporary copy of the tree. No network, no key of ours, nothing spent."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))
sys.path.insert(0, str(TREE / "tests"))

import test_pack_index as pins                                              # noqa: E402
from aim.deploy import calibration_age as CA                                # noqa: E402
from aim.deploy import local_packs as LP                                    # noqa: E402
from aim.deploy import pack_anchor as PA                                    # noqa: E402
from aim.deploy import pack_index as PI                                     # noqa: E402
from aim.deploy import pack_signature as PS                                 # noqa: E402
from aim.deploy import pack_tools as PT                                     # noqa: E402
from aim.deploy import run_record as RR                                     # noqa: E402
from aim.deploy import seat_data as sd                                      # noqa: E402
from aim.deploy.tools import doctor                                         # noqa: E402

DEFAULT = pins.DEFAULT
NEW = "signed-test-pack"
OTHER = "SIGNED BY A NON-XLNC KEY"


def _sha(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _packs(root, *args, env=None):
    full = {"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1", "HOME": str(root),
            "AIM_PACKS_DIR": str(Path(root) / "no-store")}
    full.update(env or {})
    run = subprocess.run([sys.executable, "-B", "-m", "aim.deploy.tools.packs", *args], cwd=str(root), env=full,
                         capture_output=True, text=True)
    return run.returncode, json.loads(run.stdout) if run.stdout else None


def _copy(dst: Path) -> Path:
    root = pins._copy_tree(dst)
    shutil.copytree(TREE / "tests" / "replay", root / "tests" / "replay")
    return root


def _tree(case) -> Path:
    tmp = tempfile.TemporaryDirectory()
    case.addCleanup(tmp.cleanup)
    return _copy(Path(tmp.name) / "tree")


def _rehashed_tamper(root: Path) -> None:
    """Move one severity of the default pack, then make every hash inside packs/ agree with it."""
    pdir = root / "packs" / DEFAULT
    table_path = pdir / "PUBLISHED_SEVERITY_TABLE.json"
    manifest = json.loads((pdir / "MANIFEST.json").read_text(encoding="utf-8"))
    table = json.loads(table_path.read_text(encoding="utf-8"))
    release = [r for r in table["calibrations"]["releases"] if r["release_no"] == manifest["release_no"]][0]
    [r for r in release["rows"] if r["seatable"]][0]["severity_logit"] += 2.0
    table_path.write_text(PT.dumps(table), encoding="utf-8")
    pack = json.loads((pdir / "PACK.json").read_text(encoding="utf-8"))
    pack["pins"]["published_table_sha256"] = _sha(table_path)
    (pdir / "PACK.json").write_text(PT.dumps(pack), encoding="utf-8")
    for entry in manifest["files"].values():
        entry["sha256"] = _sha(root / entry["path"])
    (pdir / "MANIFEST.json").write_text(PT.dumps(manifest), encoding="utf-8")
    names = [line.split("  ", 1)[1] for line in (pdir / "SHA256SUMS").read_text(encoding="utf-8").splitlines()]
    (pdir / "SHA256SUMS").write_text("".join("%s  %s\n" % (_sha(pdir / n), n) for n in names), encoding="utf-8")
    index = json.loads((root / PI.INDEX_FILE).read_text(encoding="utf-8"))
    for entry in index["packs"]:
        if entry["pack_id"] == DEFAULT:
            entry["manifest_sha256"] = _sha(pdir / "MANIFEST.json")
    (root / PI.INDEX_FILE).write_text(PT.dumps(index), encoding="utf-8")


class AnchorTests(unittest.TestCase):

    def test_the_anchor_is_the_test_pin_and_the_shipped_index(self):
        self.assertEqual(PA.INDEX_SHA256, pins.INDEX_SHA256)
        self.assertEqual(PA.INDEX_SHA256, _sha(TREE / PI.INDEX_FILE))

    def test_match(self):
        line = "packs/INDEX.json sha256 %s: matches the release anchor" % PA.INDEX_SHA256
        got = PA.check(TREE)
        self.assertEqual((got["index_sha256"], got["anchor_match"], got["line"]), (PA.INDEX_SHA256, True, line))
        status, doc = _packs(TREE, "verify", "--all")
        self.assertEqual((status, doc["ok"], doc["index_anchor"]["line"]), (0, True, line))
        report = doctor.collect(environ={"HOME": "/nonexistent"}, repo_root=TREE)
        self.assertIs(report["index_anchor"]["anchor_match"], True)
        self.assertIn(line, doctor.format_text(report).splitlines())

    def test_a_missing_index_does_not_match(self):
        with tempfile.TemporaryDirectory() as tmp:
            got = PA.check(Path(tmp))
            self.assertEqual((got["index_sha256"], got["anchor_match"]), (None, False))
            self.assertIn("could not be read", got["line"])

    def test_a_rehashed_edit_of_a_shipped_pack_is_refused(self):
        root = _tree(self)
        self.assertEqual(_packs(root, "verify", "--all")[0], 0)
        _rehashed_tamper(root)
        # every link inside packs/ agrees, so only the anchor outside it can tell
        self.assertEqual({k: v for k, v in PT.verify(root).items() if v}, {})
        found = _sha(root / PI.INDEX_FILE)
        line = "packs/INDEX.json sha256 %s: DOES NOT MATCH the release anchor %s" % (found, PA.INDEX_SHA256)
        for args in (("verify", "--all"), ("verify",), ("verify", DEFAULT)):
            status, doc = _packs(root, *args)
            self.assertEqual((status, doc["ok"]), (4, False), args)
            self.assertEqual((doc["index_anchor"]["line"], doc["index_anchor"]["anchor_match"]), (line, False))
        report = doctor.collect(environ={"HOME": "/nonexistent"}, repo_root=root)
        self.assertIn(line, doctor.format_text(report).splitlines())

    def test_the_run_record_carries_the_index_and_the_match(self):
        empty = tempfile.TemporaryDirectory()
        self.addCleanup(empty.cleanup)
        with mock.patch.dict(os.environ, {"AIM_PACKS_DIR": empty.name}):
            pack, _calibration = RR.pack_fields(sd.load_seat_data(), None, CA.utc_now())
            self.assertEqual((pack["index_sha256"], pack["anchor_match"]), (PA.INDEX_SHA256, True))
            none, _calibration = RR.pack_fields(None, None, CA.utc_now())
            self.assertEqual((none["index_sha256"], none["anchor_match"]), (None, None))
            with mock.patch.object(PA, "INDEX_SHA256", "0" * 64):
                record = RR.build_record(order=None, result=None, data=sd.load_seat_data(), pack_id=None,
                                         ratings_source=RR.SOURCE_SUPPLIED, inputs=[], started=CA.utc_now())
        self.assertIs(record["pack"]["anchor_match"], False)
        self.assertIn("DOES NOT MATCH the release anchor", " ".join(record["warnings"]))


class TreePackSignatureTests(unittest.TestCase):
    """The signature path of a pack in the packs/ tree, on a pack that ingest has just built."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.base = _copy(Path(cls.tmp.name) / "tree")
        judge = sorted(identity for identity, _level in sd.load_seat_data(cls.base).seats)[0]
        PT.build_update(cls.base, prior=DEFAULT, pack_id=NEW, label="Test only", created="2026-12-31",
                        deprecate=[judge])
        PT.ingest(cls.base, "packs/" + NEW)
        cls.seed = PS.generate_seed()
        cls.public = PS.public_key_from_seed(cls.seed).hex()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "tree"
        shutil.copytree(self.base, self.root)
        self.pdir = self.root / "packs" / NEW
        self.now = datetime(2027, 1, 15, tzinfo=timezone.utc)

    def sign(self, key_id):
        digest = _sha(self.pdir / "SHA256SUMS")
        (self.pdir / "SIGNATURE.json").write_text(json.dumps({
            "signature_ed25519": PS.sign(self.seed, digest.encode("ascii")).hex(), "key_id": key_id,
            "issued_at_utc": "2026-01-01T00:00:00Z", "valid_until_utc": "2099-01-01T00:00:00Z",
            "tier": "commercial", "signed_sha256": digest}), encoding="utf-8")

    def status(self, **kw):
        return PS.pack_status(self.pdir, now_utc=self.now, **kw)

    def test_ingest_covers_the_manifest_and_every_file(self):
        manifest = json.loads((self.pdir / "MANIFEST.json").read_text(encoding="utf-8"))
        want = {self.pdir / "MANIFEST.json"} | {self.root / f["path"] for f in manifest["files"].values()}
        got = {Path(os.path.normpath(self.pdir / line.split("  ", 1)[1]))
               for line in (self.pdir / "SHA256SUMS").read_text(encoding="utf-8").splitlines()}
        self.assertEqual(got, want)
        self.assertIn(self.root / manifest["files"]["step_values"]["path"], got)

    def test_a_key_of_the_trusted_map_is_looked_up_by_key_id(self):
        self.sign("test-key")
        with self.assertRaises(PS.PackSignatureError):
            self.status()
        with mock.patch.dict(LP.XLNC_TRUSTED_PUBLIC_KEYS, {"test-key": self.public}):
            got = self.status()
            self.assertEqual((got["status"], got["key_id"]), (PS.STATUS_SIGNED_CURRENT, "test-key"))
            # the same key given by hand, as the bridge of pack_select gives it, is still the trusted key
            with mock.patch.dict(os.environ, {PS.PUBLIC_KEY_ENV: self.public}):
                self.assertEqual(self.status()["status"], PS.STATUS_SIGNED_CURRENT)
                self.assertEqual(sd.load_seat_data(self.root, pack_id=NEW).pack_commercial_status,
                                 PS.STATUS_SIGNED_CURRENT)

    def test_another_key_is_never_signed_current(self):
        for key_id in (PS.XLNC_ED25519_KEY_ID, "somebody-else"):
            self.sign(key_id)
            with mock.patch.dict(os.environ, {PS.PUBLIC_KEY_ENV: self.public}):
                by_env = self.status()
                data = sd.load_seat_data(self.root, pack_id=NEW)
            for got in (by_env, self.status(public_key_hex=self.public)):
                self.assertEqual((got["status"], got["key_id"], got["signed"]), (OTHER, None, True))
                self.assertTrue(got["notice"].startswith(OTHER))
                self.assertNotIn("CURRENT", got["notice"])
                self.assertEqual(PS.result_label_for(got), got["notice"])
            self.assertEqual(data.pack_commercial_status, OTHER)
            for args, env in ((("--public-key", self.public), None), ((), {PS.PUBLIC_KEY_ENV: self.public})):
                doc = _packs(self.root, "verify", NEW, *args, env=env)[1]
                self.assertEqual(doc["packs"], {NEW: []})
                self.assertEqual(doc["commercial_status"][NEW]["status"], OTHER)

    def test_a_trusted_key_under_another_key_id_is_refused(self):
        self.sign("wrong-name")
        with mock.patch.dict(LP.XLNC_TRUSTED_PUBLIC_KEYS, {"test-key": self.public}):
            with self.assertRaises(PS.PackSignatureError):
                self.status(public_key_hex=self.public)

    def test_changed_step_values_do_not_keep_a_signature(self):
        self.sign("somebody-else")
        manifest = json.loads((self.pdir / "MANIFEST.json").read_text(encoding="utf-8"))
        steps = self.root / manifest["files"]["step_values"]["path"]
        steps.write_bytes(steps.read_bytes() + b"\n")
        with self.assertRaises(PS.PackSignatureError) as caught:
            self.status(public_key_hex=self.public)
        self.assertIn("SHA256SUMS does not match", caught.exception.message)

    def test_a_signature_over_part_of_the_pack_is_refused(self):
        sums = self.pdir / "SHA256SUMS"
        lines = sums.read_text(encoding="utf-8").splitlines(True)
        for name in ("MANIFEST.json", "step_values"):
            sums.write_text("".join(line for line in lines if name not in line), encoding="utf-8")
            self.sign("somebody-else")
            with self.assertRaises(PS.PackSignatureError, msg=name) as caught:
                self.status(public_key_hex=self.public)
            self.assertIn("does not cover", caught.exception.message)


class SumsLineTests(unittest.TestCase):

    def test_every_shipped_pack_agrees_with_its_sums(self):
        for entry in PI.read_index(TREE)["packs"]:
            self.assertEqual(PS.pack_status(TREE / "packs" / entry["pack_id"])["status"], PS.STATUS_COMMUNITY)

    def test_a_line_that_disagrees_with_its_file_is_refused(self):
        root = _tree(self)
        sums = root / "packs" / DEFAULT / "SHA256SUMS"
        good = sums.read_text(encoding="utf-8")
        first = good.splitlines(True)[0]
        for text in (("0" * 64) + good[64:],                             # another hash
                     good + "0" * 64 + "  NOT_THERE.json\n",             # a file that is missing
                     good + first,                                       # a name given twice
                     good + "0" * 64 + "  ../../../outside.json\n",      # a file outside the tree
                     good + "not a line\n"):
            sums.write_text(text, encoding="utf-8")
            with self.assertRaises(PS.PackSignatureError, msg=text[-80:]):
                PS.pack_status(sums.parent)
            self.assertTrue(PT.verify(root, DEFAULT)[DEFAULT])
        self.assertEqual(_packs(root, "verify", "--all")[0], 4)
        sums.write_text(good, encoding="utf-8")
        self.assertEqual(PT.verify(root, DEFAULT), {DEFAULT: []})


if __name__ == "__main__":
    unittest.main()
