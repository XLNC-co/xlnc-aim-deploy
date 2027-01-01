# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Tests of the run record sidecar, the build id and score_order --record. Offline. Throwaway keys only."""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
import uuid
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))
sys.path.insert(0, str(TREE / "tests"))

from aim.deploy import _build, engine_loader, mcp  # noqa: E402
from aim.deploy import calibration_age as CA  # noqa: E402
from aim.deploy import local_packs as LP  # noqa: E402
from aim.deploy import pack_select  # noqa: E402
from aim.deploy import run_record as RR  # noqa: E402
from aim.deploy import seat_scoring as ss  # noqa: E402
from aim.deploy.tools import doctor, score_order  # noqa: E402
from pack_fixtures import CHANGED, KEY_ID, SRC, build_tree, new_seed  # noqa: E402

EXAMPLE = TREE / "data" / "seat_orders" / "order_l10.json"
DISTINCT_LINE = "This order declares distinct items; the repeat-call correlation is set to 0.\n"
RECORD_KEYS = {
    "schema", "status", "stop_reason", "ratings_source", "run_settings",
"run_id", "started_utc", "finished_utc", "clock_source", "local_utc_offset",
    "build", "environment", "engine", "pack", "calibration", "inputs", "level", "level_source", "ratings_are",
    "ratings_are_declared", "order", "order_sha256", "judges", "warnings", "result", "note", "record_sha256",
}


def order_doc(categories=(5, 6, 5, 4), **extra):
    return dict({"schema": "aim.deploy.seat_order.v1", "level": 10,
                 "ratings": [{"identity": CHANGED, "category": c} for c in categories]}, **extra)


class RecordCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.store = self.tmp / "store"
        self.store.mkdir()
        self.env = {"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1", "HOME": str(self.tmp),
                    "AIM_PACKS_DIR": str(self.store), "AIM_CALIBRATION_NOW_UTC": "2026-12-28T12:00:00Z"}
        patch = mock.patch.dict(os.environ, self.env, clear=False)
        patch.start()
        self.addCleanup(patch.stop)

    def write(self, name, document):
        path = self.tmp / name
        path.write_text(document if isinstance(document, str) else json.dumps(document), encoding="utf-8")
        return str(path)

    def cli(self, *args, env=None, stdin=None):
        out = subprocess.run([sys.executable, "-B", "-m", "aim.deploy.tools.score_order"] + list(args), cwd=str(TREE),
                             capture_output=True, env=env or self.env, input=stdin)
        return out.returncode, out.stdout, out.stderr.decode("utf-8")

    def main(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            status = score_order.main(list(args))
        return status, out.getvalue(), err.getvalue()

    def record(self, order_path, *args):
        """(status, record) of one run of the command in this process."""
        path = self.tmp / "record.json"
        status, _out, _err = self.main("--order", order_path, "--record", str(path), *args)
        return status, json.loads(path.read_text(encoding="utf-8"))


class ScoreOrderRecordTests(RecordCase):
    def test_stdout_is_identical_with_and_without_record(self):
        for fmt in ("json", "text"):
            path = self.tmp / ("r-%s.json" % fmt)
            plain = self.cli("--order", str(EXAMPLE), "--format", fmt)
            with_record = self.cli("--order", str(EXAMPLE), "--format", fmt, "--record", str(path))
            self.assertEqual(with_record, plain)
            self.assertEqual(plain[0], 0)
            self.assertTrue(path.is_file())
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir()), ["r-json.json", "r-text.json", "store"])

    def test_record_fields_and_digest(self):
        path = self.tmp / "record.json"
        _status, out, _err = self.cli("--order", str(EXAMPLE), "--record", str(path))
        record = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(set(record), RECORD_KEYS)
        self.assertEqual(record["schema"], "aim.deploy.run_record.v1")
        self.assertEqual(record["status"], "COMPLETE")
        self.assertEqual(record["ratings_source"], "supplied")
        self.assertEqual(uuid.UUID(record["run_id"]).version, 4)
        self.assertEqual(record["started_utc"], "2026-12-28T12:00:00.000Z")
        self.assertEqual(record["clock_source"], "AIM_CALIBRATION_NOW_UTC override")
        self.assertRegex(record["local_utc_offset"], r"\A[+-]\d\d:\d\d\Z")
        self.assertEqual(set(record["build"]), {"version", "commit", "dirty", "build_id"})
        self.assertEqual(record["build"]["version"], "2.1.1")
        import numpy
        self.assertEqual(record["environment"]["numpy"], numpy.__version__)
        self.assertEqual(record["environment"]["python"], sys.version.split()[0])
        self.assertTrue(record["environment"]["platform"])
        self.assertEqual(record["engine"], {"engine_py_blob_sha1": engine_loader.ENGINE_BLOB_SHA,
                                            "artifact_py_blob_sha1": engine_loader.ARTIFACT_PY_BLOB_SHA})
        manifest = (TREE / "packs" / SRC / "MANIFEST.json").read_bytes()
        self.assertEqual(record["pack"], {"pack_id": SRC, "manifest_sha256": hashlib.sha256(manifest).hexdigest(),
                                          "signature_status": "COMMUNITY / UNSIGNED", "key_id": None,
                                          "how_chosen": "shipped default",
                                          "index_sha256": hashlib.sha256((TREE / "packs" / "INDEX.json").read_bytes())
                                          .hexdigest(), "anchor_match": True})
        age = CA.calibration_age(SRC)
        self.assertEqual(record["calibration"], {k: age[k] for k in ("created", "age_days", "notice")})
        raw = EXAMPLE.read_bytes()
        self.assertEqual(record["inputs"], [{"kind": "seat_order", "input_sha256": hashlib.sha256(raw).hexdigest(),
                                             "bytes": len(raw)}])
        self.assertEqual((record["level"], record["level_source"]), (10, "named by caller"))
        self.assertEqual((record["ratings_are"], record["ratings_are_declared"]), ("repeat_calls", False))
        self.assertEqual(record["order"], json.loads(raw))
        self.assertEqual(record["result"], json.loads(out))
        self.assertEqual(set(record["result"]), set(ss.RESULT_KEYS))
        self.assertEqual((record["judges"], record["warnings"]), ([], []))

        def canonical(doc):
            text = json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
            return hashlib.sha256(text.encode("ascii")).hexdigest()
        self.assertEqual(record["order_sha256"], canonical(record["order"]))
        digest = record.pop("record_sha256")
        self.assertEqual(digest, canonical(record))

    def test_age_and_notice_of_an_old_pack_are_in_the_record_and_strict_still_exits_6(self):
        env = dict(self.env, AIM_CALIBRATION_NOW_UTC="2028-02-01T00:00:00Z")
        path = self.tmp / "record.json"
        status, out, _err = self.cli("--order", str(EXAMPLE), "--strict", "--record", str(path), env=env)
        self.assertEqual(status, 6)
        record = json.loads(path.read_text(encoding="utf-8"))
        self.assertGreater(record["calibration"]["age_days"], 100)
        self.assertIn("days ago", record["calibration"]["notice"])
        self.assertNotIn(b"days ago", out)
        self.assertEqual(record["status"], "COMPLETE")

    def test_system_clock_is_named(self):
        env = {k: v for k, v in self.env.items() if k != "AIM_CALIBRATION_NOW_UTC"}
        path = self.tmp / "record.json"
        before = datetime.now(timezone.utc) - timedelta(seconds=1)
        self.cli("--order", str(EXAMPLE), "--record", str(path), env=env)
        record = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(record["clock_source"], "system clock")
        started, finished = (datetime.fromisoformat(record[k].replace("Z", "+00:00"))
                             for k in ("started_utc", "finished_utc"))
        self.assertLessEqual(before, started)
        self.assertLessEqual(started, finished)

    def test_how_the_pack_was_chosen(self):
        self.assertEqual(self.record(str(EXAMPLE), "--pack", SRC)[1]["pack"]["how_chosen"], "named by caller")
        root = self.tmp / "fx"
        build_tree(root, "test_recal_r1", "recal", signed=False)
        LP.install_bundle(root, allow_unsigned=True, store=self.store)
        LP.select_pack("mhc", "test_recal_r1", store=self.store)
        pack = self.record(self.write("o.json", order_doc()))[1]["pack"]
        self.assertEqual((pack["pack_id"], pack["how_chosen"]), ("test_recal_r1", "selected pack"))
        self.assertEqual((pack["index_sha256"], pack["anchor_match"]), (None, None))

    def test_how_chosen_is_that_of_the_pack_that_scored(self):
        # The selection can change between the scoring and the record; the record speaks of the pack it names.
        root = self.tmp / "fx"
        build_tree(root, "test_recal_r1", "recal", signed=False)
        LP.install_bundle(root, allow_unsigned=True, store=self.store)
        shipped = pack_select.load_seat_data()
        LP.select_pack("mhc", "test_recal_r1", store=self.store)
        selected = pack_select.load_seat_data()
        self.assertEqual(RR.pack_fields(shipped, None, CA.utc_now())[0]["how_chosen"], "shipped default")
        LP.select_pack("mhc", None, store=self.store)
        self.assertEqual(RR.pack_fields(selected, None, CA.utc_now())[0]["how_chosen"], "selected pack")

    def test_signed_pack_records_its_key_id(self):
        seed, pub = new_seed()
        root = self.tmp / "fx"
        build_tree(root, "test_signed_r1", "recal", signed=True, seed=seed)
        with mock.patch.dict(LP.XLNC_TRUSTED_PUBLIC_KEYS, {KEY_ID: pub}, clear=False):
            LP.install_bundle(root, store=self.store)
            status, record = self.record(self.write("o.json", order_doc()), "--pack", "test_signed_r1")
        self.assertEqual(status, 0)
        self.assertTrue(record["pack"]["signature_status"].startswith("SIGNED"))
        self.assertEqual(record["pack"]["key_id"], KEY_ID)

    def test_distinct_items_line_and_declaration(self):
        distinct = self.write("d.json", order_doc(ratings_are="distinct_items"))
        repeat = self.write("r.json", order_doc(ratings_are="repeat_calls"))
        path = self.tmp / "record.json"
        plain = self.cli("--order", distinct)
        self.assertEqual((plain[0], plain[2]), (0, DISTINCT_LINE))
        self.assertEqual(self.cli("--order", distinct, "--record", str(path))[1:], plain[1:])
        record = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual((record["ratings_are"], record["ratings_are_declared"]), ("distinct_items", True))
        self.assertNotIn("ratings_are", record["result"])
        self.assertEqual(self.cli("--order", repeat)[2], "")
        self.assertEqual(self.cli("--order", str(EXAMPLE))[2], "")
        self.assertEqual(self.cli("--order", distinct, "--dry-run")[2], DISTINCT_LINE)

    def test_distinct_items_of_one_value_give_a_warning_in_the_record(self):
        path = self.write("same.json", order_doc((5, 5, 5, 5), ratings_are="distinct_items"))
        (line,) = self.record(path)[1]["warnings"]
        self.assertIn("all 4 ratings come from one judge and have one value", line)
        self.assertEqual(self.record(self.write("o.json", order_doc((5, 5, 5, 5))))[1]["warnings"], [])
        varied = self.write("v.json", order_doc(ratings_are="distinct_items"))
        self.assertEqual(self.record(varied)[1]["warnings"], [])

    def test_refused_order_is_recorded_and_text_is_never_stored(self):
        status, record = self.record(self.write("empty.json", order_doc(())))
        self.assertEqual((status, record["status"]), (3, "REFUSED"))
        self.assertIsNone(record["result"]["location"])
        secret = "a private sentence of the text. "
        long_text = secret * 20
        for bad in (order_doc(text=long_text), long_text, order_doc((long_text,)), dict(order_doc(), level=long_text)):
            path = self.write("bad.json", bad)
            status, record = self.record(path)
            self.assertEqual(status, 3)
            self.assertIsNone(record["order"])
            # The scorer's refusal message can quote the start of a refused value; the result is stored unchanged.
            self.assertNotIn(long_text, json.dumps(record.pop("result")))
            self.assertNotIn(secret, json.dumps(record))
            self.assertEqual(record["inputs"][0]["input_sha256"], hashlib.sha256(Path(path).read_bytes()).hexdigest())
        status, record = self.record(str(self.tmp / "absent.json"))
        self.assertEqual((status, record["inputs"], record["order"]), (3, [], None))
        status, record = self.record(str(EXAMPLE), "--pack", "no-such-pack")
        self.assertEqual((status, record["pack"]["pack_id"], record["pack"]["manifest_sha256"]),
                         (4, "no-such-pack", None))

    def test_record_arguments(self):
        copy = self.write("order.json", EXAMPLE.read_text(encoding="utf-8"))
        link = self.tmp / "link.json"
        link.symlink_to(copy)
        before = Path(copy).read_bytes()
        for extra in (["--record", copy], ["--record", str(link)], ["--record", str(self.tmp)], ["--record", "-"],
                      ["--record", "/dev/stdout"], ["--record", str(self.tmp / "none" / "r.json")], ["--record"],
                      ["--record", str(self.tmp / "r.json"), "--dry-run"]):
            status, out, err = self.main("--order", copy, *extra)
            self.assertEqual((status, out), (64, ""), extra)
            self.assertTrue(err.endswith("Exit 64; nothing was read.\n"), err)
        self.assertEqual(self.main("--list-level", "10", "--record", str(self.tmp / "r.json"))[0], 64)
        self.assertEqual(Path(copy).read_bytes(), before)
        self.assertEqual(sorted(p.name for p in self.tmp.iterdir()), ["link.json", "order.json", "store"])

    def test_a_record_that_cannot_be_written_is_reported(self):
        path = self.tmp / "record.json"
        want = self.main("--order", str(EXAMPLE))[1]
        with mock.patch.object(RR.os, "replace", side_effect=OSError("disk full")):
            status, out, err = self.main("--order", str(EXAMPLE), "--record", str(path))
        self.assertEqual((status, out), (70, want))
        self.assertIn("the run record was not written", err)
        self.assertEqual([p.name for p in self.tmp.iterdir()], ["store"])

    def test_record_from_standard_input(self):
        path = self.tmp / "record.json"
        raw = EXAMPLE.read_bytes()
        self.assertEqual(self.cli("--order", "-", "--record", str(path), stdin=raw)[0], 0)
        record = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(record["inputs"][0]["bytes"], len(raw))


class BuildRecordTests(RecordCase):
    def build(self, **changes):
        data = pack_select.load_seat_data()
        order = order_doc()
        fields = dict(order=order, result=ss.score_order_document(order, data=data), data=data, pack_id=None,
                      ratings_source="live", inputs=[RR.input_entry("caf\u00e9")], started=CA.utc_now())
        fields.update(changes)
        return RR.build_record(**fields)

    def test_text_input_is_hashed_as_utf8_and_not_stored(self):
        record = self.build()
        raw = "caf\u00e9".encode("utf-8")
        self.assertEqual(record["inputs"], [{"kind": "text", "input_sha256": hashlib.sha256(raw).hexdigest(),
                                             "bytes": 5}])
        self.assertNotIn("caf", json.dumps(record["inputs"]))

    def test_ratings_source_is_checked_and_mock_carries_the_banner(self):
        self.assertNotIn("banner", self.build())
        record = self.build(ratings_source="mock")
        self.assertEqual(list(record)[0], "banner")
        self.assertEqual(record["banner"], "MADE-UP RATINGS. Demo only. Not a measurement.")
        self.assertEqual(record["record_sha256"], RR.record_digest(record))
        for bad in ("demo", "", None):
            with self.assertRaises(ValueError):
                self.build(ratings_source=bad)
        with self.assertRaises(ValueError):
            self.build(status="DONE")

    def test_the_result_is_not_changed(self):
        result = ss.score_order_document(order_doc(), data=pack_select.load_seat_data())
        before = ss.dumps_document(result)
        self.assertEqual(ss.dumps_document(self.build(result=result)["result"]), before)
        self.assertEqual(ss.dumps_document(result), before)


class BuildIdTests(unittest.TestCase):
    def git(self, root, *args):
        subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.com"] + list(args),
                       check=True, capture_output=True)

    def test_one_version_source(self):
        text = (TREE / "pyproject.toml").read_text(encoding="utf-8")
        self.assertEqual(re.search(r'^version = "([^"]+)"$', text, re.M).group(1), _build.VERSION)
        self.assertEqual((LP.APP_VERSION, mcp.SERVER_VERSION), (_build.VERSION, _build.VERSION))
        for rel in ("aim/deploy/local_packs.py", "aim/deploy/mcp.py", "aim/deploy/tools/doctor.py"):
            self.assertNotIn(_build.VERSION, (TREE / rel).read_text(encoding="utf-8"), rel)

    def test_build_id_names_the_commit_and_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "tree"
            (root / "lib").mkdir(parents=True)
            self.assertEqual(_build.build_info(root), {"version": "2.1.1", "commit": "unknown", "dirty": "unknown",
                                                       "build_id": "2.1.1+unknown"})
            (root / "a.txt").write_text("one", encoding="utf-8")
            self.git(root, "init", "-q")
            self.git(root, "add", "a.txt")
            self.git(root, "commit", "-q", "-m", "one")
            _build._state.cache_clear()
            clean = _build.build_info(root)
            self.assertRegex(clean["commit"], r"\A[0-9a-f]{40}\Z")
            self.assertEqual((clean["dirty"], clean["build_id"]), (False, "2.1.1+g" + clean["commit"][:12]))
            (root / "a.txt").write_text("two", encoding="utf-8")
            _build._state.cache_clear()
            dirty = _build.build_info(root)
            self.assertEqual((dirty["dirty"], dirty["build_id"]), (True, clean["build_id"] + ".dirty"))
            # A package folder inside another project's checkout does not take that project's commit.
            self.assertEqual(_build.build_info(root / "lib")["commit"], "unknown")
        _build._state.cache_clear()

    def test_doctor_prints_the_build_id(self):
        doc = doctor.collect(environ={"PATH": "/usr/bin:/bin", "HOME": "/nonexistent"}, repo_root=TREE)
        want = _build.build_info(TREE)
        self.assertEqual(doc["environment"]["build_id"], want["build_id"])
        self.assertEqual(doc["environment"]["commit"], want["commit"])
        self.assertIn("\nBuild: %s\n" % want["build_id"], doctor.format_text(doc))


if __name__ == "__main__":
    unittest.main()
