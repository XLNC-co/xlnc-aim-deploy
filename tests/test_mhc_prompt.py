# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline tests of the built-in MHC prompt and of both custom prompt JSON schemas."""
import os as _os_packs
import tempfile as _tempfile_packs
_AIM_PACKS_EMPTY = _tempfile_packs.mkdtemp(prefix="aim-packs-empty-")
import atexit as _atexit_packs
import shutil as _shutil_packs
_atexit_packs.register(_shutil_packs.rmtree, _AIM_PACKS_EMPTY, True)
_os_packs.environ["AIM_PACKS_DIR"] = _AIM_PACKS_EMPTY
import json
import tempfile
import unittest
from pathlib import Path

from aim.deploy.live.mhc_prompt import (
    CATEGORY_ORDERS,
    DECISION_CHOICE_LABELS,
    SYSTEM_PROMPT,
    USER_TEMPLATE,
    default_prompt,
)
from aim.deploy.live.rating import fill_user, load_prompt, parse_prompt_document
from aim.deploy.live.venice import DECISION_CRITERIA
from aim.deploy.tools import live_judge


class TestBuiltinMhcPrompt(unittest.TestCase):
    def test_default_prompt_covers_orders_5_to_13_and_stage_line(self):
        system, user = default_prompt()
        self.assertEqual((system, user), (SYSTEM_PROMPT, USER_TEMPLATE))
        self.assertIn("Model of Hierarchical Complexity (MHC) scale", system)
        self.assertIn("STAGE: N", system)
        for order in range(5, 14):
            self.assertIn("Order %d" % order, system)
        for category, label in CATEGORY_ORDERS:
            self.assertIn(label, system)
            self.assertIn("- %d:" % category, system)
        self.assertEqual(len(DECISION_CHOICE_LABELS), 17)
        self.assertEqual(DECISION_CHOICE_LABELS, DECISION_CRITERIA)
        for label in DECISION_CHOICE_LABELS:
            self.assertIn(label, system)
        self.assertIn("{text}", user)

    def test_load_prompt_without_file_returns_builtin(self):
        self.assertEqual(load_prompt(None), default_prompt())
        self.assertEqual(load_prompt(""), default_prompt())

    def test_live_judge_help_names_builtin_default(self):
        help_text = live_judge._help()
        self.assertIn("built-in Model of Hierarchical Complexity (MHC) scale prompt", help_text)
        self.assertNotIn("ships no rating prompt", help_text)


class TestCustomPromptSchemas(unittest.TestCase):
    def test_system_user_schema_with_text_placeholder(self):
        raw = json.dumps({"system": "SYS-A", "user": "Rate this:\n{text}"})
        self.assertEqual(parse_prompt_document(raw), ("SYS-A", "Rate this:\n{text}"))
        self.assertEqual(fill_user("Rate this:\n{text}", "SAMPLE"), "Rate this:\nSAMPLE")

    def test_system_prompt_user_template_schema_with_sample_placeholder(self):
        raw = json.dumps({"system_prompt": "SYS-B", "user_template": "Look at {sample}."})
        self.assertEqual(parse_prompt_document(raw), ("SYS-B", "Look at {sample}."))
        self.assertEqual(fill_user("Look at {sample}.", "SAMPLE"), "Look at SAMPLE.")

    def test_load_prompt_file_overrides_builtin(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "prompt.json"
            path.write_text(json.dumps({"system": "CUSTOM", "user": "{text}"}), encoding="utf-8")
            self.assertEqual(load_prompt(str(path)), ("CUSTOM", "{text}"))
            path.write_text(json.dumps({"system_prompt": "CUSTOM2", "user_template": "{sample}"}), encoding="utf-8")
            self.assertEqual(load_prompt(str(path)), ("CUSTOM2", "{sample}"))

    def test_plain_text_prompt_file_still_loads(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "prompt.txt"
            path.write_text("PLAIN SYS\n", encoding="utf-8")
            self.assertEqual(load_prompt(str(path)), ("PLAIN SYS\n", "{text}"))


class TestLiveJudgeDefaultPrompt(unittest.TestCase):
    def test_dry_run_without_prompt_uses_builtin_and_makes_no_call(self):
        from aim.deploy.live.rating import list_level_identities
        import io
        from contextlib import redirect_stderr, redirect_stdout
        from unittest import mock

        judge = list_level_identities(10)[0]
        with tempfile.TemporaryDirectory() as folder:
            text = Path(folder) / "sample.txt"
            text.write_text("A short writing sample for the offline test.\n", encoding="utf-8")
            out, err = io.StringIO(), io.StringIO()
            with mock.patch("aim.deploy.live.venice.urllib_transport") as send:
                with redirect_stdout(out), redirect_stderr(err):
                    status = live_judge.main(["--dry-run", "--level", "10", "--judges", judge, "--text", str(text)])
            self.assertEqual(status, 0, err.getvalue())
            self.assertIn("dry-run: 1 calls, 0 network calls", out.getvalue())
            send.assert_not_called()
