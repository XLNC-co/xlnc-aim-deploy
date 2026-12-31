# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Tests of the pack selection history and of the level sentence in the scorer's help. Offline. Throwaway keys only."""
from __future__ import annotations

import io
import json
import os
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))
sys.path.insert(0, str(TREE / "tests"))

from aim.deploy import local_packs as LP  # noqa: E402
from aim.deploy.tools import local_packs as command  # noqa: E402
from aim.deploy.tools import score_order  # noqa: E402
from pack_fixtures import SRC, build_tree  # noqa: E402
from test_run_record import RecordCase  # noqa: E402

LOCAL = "test_recal_r1"


class SelectionHistoryTests(RecordCase):
    def install(self, change="recal", **kwargs):
        root = self.tmp / ("fx_" + change)
        build_tree(root, LOCAL, change, signed=False)
        return LP.install_bundle(root, allow_unsigned=True, **kwargs)

    def lines(self):
        path = self.store / "selection_history.jsonl"
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []

    def run_command(self, *args):
        with redirect_stdout(io.StringIO()):
            return command.main(list(args))

    def test_each_selection_change_appends_one_line(self):
        self.install()
        self.assertEqual(self.lines(), [])
        self.assertEqual(self.run_command("select", LOCAL), 0)
        (line,) = self.lines()
        self.assertRegex(line.pop("time_utc"), r"\A20\d\d-\d\d-\d\dT\d\d:\d\d:\d\dZ\Z")
        self.assertEqual(line, {"source": "cli", "action": "select", "scale_id": "mhc", "old_pack_id": None,
                                "new_pack_id": LOCAL})
        self.assertEqual(self.run_command("select", LOCAL), 0)
        self.assertEqual(len(self.lines()), 1, "selecting the selected pack again is not a change")
        LP.select_pack("mhc", SRC, selection_source="ui")
        LP.select_pack("mhc", None, selection_source="mcp")
        LP.select_pack("mhc", LOCAL)
        self.assertEqual([(x["source"], x["old_pack_id"], x["new_pack_id"]) for x in self.lines()[1:]],
                         [("ui", LOCAL, SRC), ("mcp", SRC, None), ("not stated", None, LOCAL)])

    def test_a_removed_or_replaced_selected_pack_is_a_change(self):
        self.install()
        LP.select_pack("mhc", LOCAL, selection_source="ui")
        self.install("newjudge", replace=True, selection_source="cli")
        LP.select_pack("mhc", LOCAL, selection_source="ui")
        self.assertEqual(self.run_command("remove", LOCAL), 0)
        self.assertEqual([(x["source"], x["action"], x["new_pack_id"]) for x in self.lines()],
                         [("ui", "select", LOCAL), ("cli", "replace", None), ("ui", "select", LOCAL),
                          ("cli", "remove", None)])

    def test_a_refused_or_failed_change_leaves_no_line(self):
        self.install()
        with self.assertRaises(LP.LocalPackError):
            LP.select_pack("mhc", "absent_r1", selection_source="cli")
        with self.assertRaises(ValueError):
            LP.select_pack("mhc", LOCAL, selection_source="someone@example.com")
        with mock.patch.object(LP, "_atomic_write_registry", side_effect=OSError("disk")):
            with self.assertRaises(OSError):
                LP.select_pack("mhc", LOCAL, selection_source="cli")
        self.assertEqual(self.lines(), [])
        self.assertEqual(LP.read_registry()["active_by_scale"], {})

    def test_the_history_never_leaves_the_store_folder(self):
        self.install()
        outside = self.tmp / "outside.txt"
        outside.write_text("mine\n", encoding="utf-8")
        os.symlink(outside, self.store / "selection_history.jsonl")
        with self.assertRaises(LP.LocalPackError) as caught:
            LP.select_pack("mhc", LOCAL, selection_source="cli")
        self.assertEqual(caught.exception.code, "PACK_REGISTRY_INVALID")
        self.assertEqual(outside.read_text(encoding="utf-8"), "mine\n")
        self.assertEqual(LP.read_registry()["active_by_scale"], {})

    def test_a_pack_whose_removal_cannot_be_recorded_stays_usable(self):
        self.install()
        LP.select_pack("mhc", LOCAL, selection_source="cli")
        history = self.store / "selection_history.jsonl"
        history.unlink()
        history.mkdir()
        with self.assertRaises(LP.LocalPackError):
            LP.remove_pack(LOCAL, selection_source="cli")
        self.assertEqual(LP.read_registry()["active_by_scale"], {"mhc": LOCAL})
        self.assertTrue(LP.reverify_installed(LOCAL)["ok"])


class LevelSentenceTests(unittest.TestCase):
    def test_help_quotes_the_level_sentence_of_the_certainty_page(self):
        page = (TREE / "docs" / "CERTAINTY.md").read_text(encoding="utf-8")
        start = page.index("A result holds only if the caller names the right level")
        sentence = page[start:page.index(".", start) + 1]
        self.assertTrue(sentence.endswith("so a seat location is not a level claim."), sentence)
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(score_order.main(["--help"]), 0)
        self.assertIn(sentence, " ".join(out.getvalue().split()))


del RecordCase
if __name__ == "__main__":
    unittest.main()
