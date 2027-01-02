# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline checks of the commands in the docs, the MCP launcher path, the offline-use page, the level wording and the
incomplete .venv entry."""
import json
import re
import sys
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import seat_checks  # noqa: E402
from aim.deploy.live.venice import ALLOWED_HOST, chat_body  # noqa: E402

MCP = "docs/MCP.md"
OFFLINE = "docs/OFFLINE_USE.md"
QUICK = "docs/QUICKSTART.md"
TROUBLE = "docs/TROUBLESHOOTING.md"
EXPORT = "docs/EXPORT_TO_SEAT_ORDER.md"
PYPI = "PYPI_README.md"
LAUNCHER = "/absolute/path/to/xlnc-aim-deploy/bin/aim-deploy-mcp"
VENV_RULE = ("After `./start.sh`, run every `python3` command on this page with `.venv/bin/python3`, or activate `.venv` "
             "first with `source .venv/bin/activate`. numpy is installed there.")
INCOMPLETE = "The .venv folder is incomplete. Delete it (rm -rf .venv) and run ./start.sh again."
LEVEL_LIMIT = ("A result holds only if the caller names the right level, and there is no rule for a text whose level is "
               "not known")
# A python3 or python command that is not the one inside .venv.
BARE = r"(?<![\w/.-])python3? (?:-\w+ )*"


def read(name):
    path = TREE / name
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def flat(text):
    return " ".join(text.split())


class CommandDocsTests(unittest.TestCase):
    def assert_all(self, text, wanted):
        for want in wanted:
            with self.subTest(want=want):
                self.assertIn(want, text)

    def test_venv_rule_is_stated_once_at_the_top(self):
        for name in (QUICK, TROUBLE):
            with self.subTest(name=name):
                self.assertEqual(flat(read(name)).count(VENV_RULE), 1)
                self.assertIn(VENV_RULE, flat(read(name).split("\n## ", 1)[0]))

    def test_readme_top_and_pypi_commands_use_the_venv(self):
        top = read("README.md").split("\n## Get started\n", 1)[0]
        for name, text in (("README.md", top), (PYPI, read(PYPI))):
            with self.subTest(name=name):
                self.assertEqual(re.findall(BARE + r"-m aim\.deploy\.(?:mcp|tools\.(?:score_order|live_judge))\b", text), [])
                self.assertIn(".venv/bin/python3 -B -m aim.deploy.tools.live_judge --dry-run", text)
                self.assertIn("bin/aim-deploy-mcp", text)
        self.assertEqual(re.findall(BARE + r"(?:example\.py|-m unittest discover)", read(PYPI).split("## Score a real text")[0]), [])
        self.assertIn("python3 -m venv .venv", read(PYPI).split("\n## Get started\n", 1)[1].split("example.py", 1)[0])

    def test_no_client_runs_the_server_from_the_current_folder(self):
        text = read(MCP)
        self.assertNotIn("-m aim.deploy.mcp", text)
        self.assertNotIn('"python3"', text)
        self.assertNotIn('"aim.deploy.mcp"', text)
        configs = [json.loads(block) for block in re.findall(r"(?ms)^```json\n(.*?)^```", text)]
        self.assertGreaterEqual(len(configs), 2)
        fence = chr(96) * 3
        pattern = "(?ms)^" + fence + "toml" + chr(10) + "(.*?)^" + fence
        toml_configs = [__import__("tomllib").loads(block) for block in re.findall(pattern, text)]
        self.assertEqual(len(toml_configs), 2)
        for config in toml_configs:
            self.assertEqual(config["mcp_servers"]["aim-deploy"]["command"], LAUNCHER)
        for config in configs:
            self.assertEqual(config["mcpServers"]["aim-deploy"], {"command": LAUNCHER})
        for line in re.findall(r"(?m)^\w+ mcp add .*$", text):
            self.assertTrue(line.endswith(" " + LAUNCHER), line)
        self.assert_all(flat(text), (
            "never imports code from the current folder", "`aim-deploy-mcp`", "`pip`", "absolute path"))
        for name in (TROUBLE, "aim/deploy/mcp.py", "skills/aim-deploy-score-seat-order/SKILL.md"):
            with self.subTest(name=name):
                self.assertNotIn("-m aim.deploy.mcp", read(name))
                self.assertIn("bin/aim-deploy-mcp", read(name))

    def test_offline_page_states_the_rating_conditions_the_code_sends(self):
        text = flat(read(OFFLINE))
        body = chat_body("MODEL", "SYSTEM", "USER")
        rows = dict(re.findall(r"(?m)^\| ([^|]+?) \| ([^|]+?) \|$", read(OFFLINE)))
        self.assertEqual(float(rows["`temperature`"]), body["temperature"])
        self.assertEqual(float(rows["`top_p`"]), body["top_p"])
        self.assertEqual(int(rows["`max_tokens`"]), body["max_tokens"])
        self.assertIn(ALLOWED_HOST, rows["Host"])
        self.assertIn("built-in", rows["Prompt"])
        self.assertIn("ROUTES_HOSTED.json", rows["Model id"])
        self.assert_all(text, (
            "needs no key and makes no network call",
            "Ratings from any other model, host, prompt or settings are outside the calibration.",
            "A model you host yourself is outside the calibration too, even when it has the same name.",
            "does not publish the calibration items or the exact prompt and settings the calibration judges used",
            ".venv/bin/python3 -B -m aim.deploy.tools.live_judge --live",
            ".venv/bin/python3 -B -m aim.deploy.tools.score_order --order ORDER.json"))

    def test_offline_page_is_linked(self):
        for name in (EXPORT, QUICK):
            with self.subTest(name=name):
                self.assertIn("[OFFLINE_USE.md](OFFLINE_USE.md)", read(name))
        for target in re.findall(r"\]\(([^)#:]+)(?:#[^)]*)?\)", read(OFFLINE)):
            self.assertTrue((TREE / "docs" / target).is_file(), target)

    def test_quickstart_says_who_names_the_level(self):
        text = flat(read(QUICK))
        self.assertIn(LEVEL_LIMIT, read("docs/CERTAINTY.md"))
        self.assert_all(text, (
            "You name the level.", LEVEL_LIMIT, "The same ratings can give different locations at different levels.",
            "makes no level claim", "never a pass or a fail"))

    def test_incomplete_venv_entry(self):
        entry = next((part for part in read(TROUBLE).split("**Symptom.**") if INCOMPLETE in part), "")
        self.assert_all(entry, ("**Cause.**", "**Fix.**", "rm -rf .venv", "./start.sh"))

    def test_words(self):
        self.assertTrue(read(OFFLINE))
        self.assertEqual(seat_checks.barred_word_hits(read(OFFLINE)), [])
        self.assertIsNone(re.search(r"\b(pilot|certified|validated)\b", read(OFFLINE), re.I))


if __name__ == "__main__":
    unittest.main()
