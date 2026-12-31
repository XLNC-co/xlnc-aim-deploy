# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Tests of the command aim.deploy.tools.verify_record. Offline. Throwaway keys only."""
from __future__ import annotations

import io
import json
import subprocess
import sys
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))
sys.path.insert(0, str(TREE / "tests"))

from aim.deploy import local_packs as LP  # noqa: E402
from aim.deploy import pack_signature as PS  # noqa: E402
from aim.deploy import run_record as RR  # noqa: E402
from aim.deploy.tools import verify_record  # noqa: E402
from pack_fixtures import KEY_ID, build_tree, new_seed  # noqa: E402
from test_run_record import EXAMPLE, RecordCase, order_doc  # noqa: E402


class VerifyRecordTests(RecordCase):
    def fresh(self, order_path=str(EXAMPLE), *args):
        self.record(order_path, *args)
        return self.tmp / "record.json"

    def verify(self, path):
        out = io.StringIO()
        with redirect_stdout(out):
            status = verify_record.main([str(path)])
        return status, out.getvalue()

    def edited(self, path, change, redigest=False):
        record = json.loads(path.read_text(encoding="utf-8"))
        change(record)
        if redigest:
            record["record_sha256"] = RR.record_digest(record)
        target = self.tmp / "edited.json"
        target.write_text(json.dumps(record), encoding="utf-8")
        return target

    def test_fresh_record_matches_through_the_command(self):
        path = self.fresh()
        out = subprocess.run([sys.executable, "-B", "-m", "aim.deploy.tools.verify_record", str(path)], cwd=str(TREE),
                             capture_output=True, env=self.env)
        self.assertEqual((out.returncode, out.stderr), (0, b""))
        self.assertTrue(out.stdout.startswith(b"MATCH: "), out.stdout)

    def test_distinct_items_multi_judge_and_refused_orders_match(self):
        for name, order in (("d", order_doc(ratings_are="distinct_items")), ("empty", order_doc(()))):
            status, out = self.verify(self.fresh(self.write(name + ".json", order)))
            self.assertEqual(status, 0, out)
        for level in (8, 9, 11, 12):
            status, out = self.verify(self.fresh(str(EXAMPLE.with_name("order_l%d.json" % level))))
            self.assertEqual(status, 0, out)

    def test_edited_location_is_a_mismatch_with_or_without_a_new_digest(self):
        path = self.fresh()

        def move(record):
            record["result"]["location"] = 2.5
        status, out = self.verify(self.edited(path, move))
        self.assertEqual(status, 1)
        self.assertTrue(out.startswith("MISMATCH: record_sha256 does not match"), out)
        status, out = self.verify(self.edited(path, move, redigest=True))
        self.assertEqual(status, 1)
        self.assertIn("result.location: record 2.5, scored again ", out)

    def test_match_claims_no_more_than_the_digest_shows(self):
        """A record edited outside its order and result and then given a new digest also matches."""
        def moved(record):
            record["started_utc"] = "2026-01-01T00:00:00Z"
        path = self.fresh()
        self.assertIn("started_utc", json.loads(path.read_text(encoding="utf-8")))
        for target in (path, self.edited(path, moved, redigest=True)):
            status, out = self.verify(target)
            self.assertEqual(status, 0, out)
            self.assertTrue(out.startswith("MATCH: the record matches its own digest, and scoring its order again gives "
                                           "the same result."), out)
        docs = (TREE / "docs" / "VERIFY_A_RESULT.md").read_text(encoding="utf-8")
        self.assertIn("| The record matches its own digest, and scoring its order again gives the same result. |", docs)
        for text in (docs, verify_record.__doc__):
            self.assertNotIn("record is unchanged", text)

    def test_other_edits_are_mismatches(self):
        path = self.fresh()

        def words(record):
            record["result"]["block_lines"][3] += " "

        def order(record):
            record["order"]["ratings"][0]["category"] = 6

        def declaration(record):
            record["ratings_are"] = "distinct_items"

        def extra(record):
            record["result"]["certified"] = True

        def missing(record):
            del record["result"]["se"]
        for change in (words, order, declaration, extra, missing):
            status, out = self.verify(self.edited(path, change, redigest=True))
            self.assertEqual((status, out[:9]), (1, "MISMATCH:"), change.__name__)

    def test_numbers_agree_within_1e_9(self):
        path = self.fresh()

        def nudge(size):
            def change(record):
                record["result"]["location"] += size
            return change
        self.assertEqual(self.verify(self.edited(path, nudge(5e-10), redigest=True))[0], 0)
        self.assertEqual(self.verify(self.edited(path, nudge(1e-8), redigest=True))[0], 1)

    def test_absent_or_different_pack_cannot_be_checked(self):
        root = self.tmp / "fx"
        build_tree(root, "test_recal_r1", "recal", signed=False)
        LP.install_bundle(root, allow_unsigned=True, store=self.store)
        path = self.fresh(self.write("o.json", order_doc()), "--pack", "test_recal_r1")
        self.assertEqual(self.verify(path)[0], 0)

        def other(record):
            record["pack"]["manifest_sha256"] = "0" * 64
        status, out = self.verify(self.edited(path, other, redigest=True))
        self.assertEqual(status, 2)
        self.assertIn("manifest sha256 differs", out)
        LP.remove_pack("test_recal_r1", store=self.store)
        status, out = self.verify(path)
        self.assertEqual(status, 2)
        self.assertTrue(out.startswith('CANNOT CHECK: the calibration pack "test_recal_r1" is not installed here'), out)

    def test_signed_pack_past_its_window_still_matches(self):
        seed, pub = new_seed()
        root = self.tmp / "fx"
        build_tree(root, "test_signed_r1", "recal", signed=True, seed=seed)
        with mock.patch.dict(LP.XLNC_TRUSTED_PUBLIC_KEYS, {KEY_ID: pub}, clear=False):
            LP.install_bundle(root, store=self.store)
            path = self.fresh(self.write("o.json", order_doc()), "--pack", "test_signed_r1")
            self.assertEqual(json.loads(path.read_text())["pack"]["signature_status"], "SIGNED / CURRENT")
            later = datetime.now(timezone.utc) + timedelta(days=4000)
            with mock.patch.object(PS, "_now", lambda now_utc=None: later):
                status, out = self.verify(path)
        self.assertEqual(status, 0, out)
        self.assertIn("SIGNED / UPDATE AVAILABLE now", out)

    def test_records_without_an_order_or_a_result_cannot_be_checked(self):
        for order in ("not json", order_doc(text="x")):
            self.assertEqual(self.verify(self.fresh(self.write("bad.json", order)))[0], 2)

        def stopped(record):
            record.update(status="INCOMPLETE", result=None)
        self.assertEqual(self.verify(self.edited(self.fresh(), stopped, redigest=True))[0], 2)

    def test_files_that_are_not_records(self):
        path = self.fresh()
        text = path.read_text(encoding="utf-8")
        cases = {"absent": None, "text": "hello", "list": "[]", "result": json.dumps({"schema": "x"}),
                 "nan": '{"schema": NaN}', "deep": "[" * 100000,
                 "twice": text.replace('"status"', '"level": 9, "status"', 1)}
        for name, content in cases.items():
            target = self.tmp / (name + ".case")
            if content is not None:
                target.write_text(content, encoding="utf-8")
            status, out = self.verify(target)
            self.assertEqual((status, out[:13]), (2, "CANNOT CHECK:"), name)

        def broken(record):
            record["pack"] = []
        self.assertEqual(self.verify(self.edited(path, broken, redigest=True))[0], 2)

    def test_mock_record_shows_the_banner(self):
        path = self.fresh()

        def mock_source(record):
            record["ratings_source"] = "mock"
        status, out = self.verify(self.edited(path, mock_source, redigest=True))
        self.assertEqual(status, 0)
        self.assertEqual(out.splitlines()[0], "MADE-UP RATINGS. Demo only. Not a measurement.")

    def test_arguments(self):
        with mock.patch.object(sys, "stderr", io.StringIO()):
            for args in ([], ["a", "b"], ["--json"], [""]):
                self.assertEqual(verify_record.main(args), 64, args)
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(verify_record.main(["--help"]), 0)
        self.assertIn("CANNOT CHECK", out.getvalue())


del RecordCase
if __name__ == "__main__":
    unittest.main()
