# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline tests for --disable-judges on the live_judge command."""
import os as _os_packs
import tempfile as _tempfile_packs
_AIM_PACKS_EMPTY = _tempfile_packs.mkdtemp(prefix="aim-packs-empty-")
import atexit as _atexit_packs
import shutil as _shutil_packs
_atexit_packs.register(_shutil_packs.rmtree, _AIM_PACKS_EMPTY, True)
_os_packs.environ["AIM_PACKS_DIR"] = _AIM_PACKS_EMPTY
import io
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from aim.deploy.live.rating import list_level_identities
from aim.deploy.tools import live_judge

FAKE_KEY = "".join(["cli-", "fake-", "key-", "0003"])


class TestLiveJudgeDisable(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        folder = Path(self.tmp.name)
        self.prompt = folder / "prompt.txt"
        self.prompt.write_text("SYS\n", encoding="utf-8")
        self.text = folder / "sample.txt"
        self.text.write_text("A short writing sample for the offline test.\n", encoding="utf-8")
        ids = list_level_identities(10)
        self.assertGreaterEqual(len(ids), 2)
        self.first, self.second = ids[0], ids[1]

    def _run(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            status = live_judge.main(argv)
        return status, out.getvalue(), err.getvalue()

    def test_help_names_disable_judges(self):
        self.assertIn("--disable-judges", live_judge._help())

    def test_disable_one_of_two_halves_dry_run_calls(self):
        with mock.patch("aim.deploy.live.venice.urllib_transport") as send:
            status, out, err = self._run([
                "--dry-run", "--level", "10", "--judges", self.first + "," + self.second,
                "--disable-judges", self.first, "--text", str(self.text),
                "--prompt", str(self.prompt), "--reads", "2",
            ])
        self.assertEqual(status, 0, err)
        self.assertIn("dry-run: 2 calls, 0 network calls", out)
        send.assert_not_called()

    def test_disable_every_named_judge_refuses(self):
        with mock.patch("aim.deploy.live.venice.urllib_transport") as send:
            status, out, err = self._run([
                "--live", "--level", "10", "--judges", self.first,
                "--disable-judges", self.first, "--text", str(self.text),
                "--prompt", str(self.prompt),
            ])
        self.assertEqual(status, 2)
        self.assertEqual(out, "")
        self.assertIn("every named judge is disabled", err)
        send.assert_not_called()

    def test_empty_disable_list_is_an_argument_error(self):
        status, out, err = self._run([
            "--dry-run", "--level", "10", "--judges", self.first,
            "--disable-judges", ",", "--text", str(self.text),
            "--prompt", str(self.prompt),
        ])
        self.assertEqual(status, 64)
        self.assertIn("--disable-judges needs at least one identity", err)


if __name__ == "__main__":
    unittest.main()
