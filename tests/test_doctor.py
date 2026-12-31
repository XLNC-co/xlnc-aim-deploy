# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline tests of aim.deploy.tools.doctor. Local files only. No network. No key values."""
import os as _os_packs
import tempfile as _tempfile_packs
_AIM_PACKS_EMPTY = _tempfile_packs.mkdtemp(prefix="aim-packs-empty-")
import atexit as _atexit_packs
import shutil as _shutil_packs
_atexit_packs.register(_shutil_packs.rmtree, _AIM_PACKS_EMPTY, True)
_os_packs.environ["AIM_PACKS_DIR"] = _AIM_PACKS_EMPTY
import io
import json
import os
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))

from aim.deploy.tools import doctor  # noqa: E402

ENV = {
    "PATH": "/usr/bin:/bin",
    "PYTHONDONTWRITEBYTECODE": "1",
    "AIM_PACKS_DIR": _AIM_PACKS_EMPTY,
    "HOME": os.environ.get("HOME", "/tmp"),
}
DUMMY_KEY = "".join(["DOC", "TOR-", "SECRET-", "VALUE-", "9f3a"])
DUMMY_PREFIX = DUMMY_KEY[:8]
KEY_NAMES = (
    "VENICE_API_KEY",
    "OPENROUTER_API_KEY",
    "OPENAI_API_KEY",
    "XAI_API_KEY",
    "AIM_CUSTOM_API_KEY",
)
BANNED_UNSIGNED = ("certified", "validated", "credential")
NETWORK_MARKERS = (
    "urllib", "http.client", "socket", "requests", "httpx", "aiohttp",
)


def _cli(args, env=None):
    out = subprocess.run(
        [sys.executable, "-B", "-m", "aim.deploy.tools.doctor"] + list(args),
        cwd=str(TREE), capture_output=True, env=env or ENV,
    )
    return out.returncode, out.stdout.decode("utf-8"), out.stderr.decode("utf-8")


class TestDoctorCollect(unittest.TestCase):
    def test_collect_reports_os_python_numpy_and_version(self):
        doc = doctor.collect(environ=ENV, repo_root=TREE)
        self.assertEqual(doc["schema"], "aim.deploy.doctor.v1")
        env = doc["environment"]
        self.assertTrue(env["os"])
        self.assertTrue(env["python"])
        self.assertIn("numpy", env)
        self.assertEqual(env["aim_deploy_version"], "2.1.0")
        self.assertTrue(env["commit"] == "unknown" or len(env["commit"]) == 40)

    def test_shipped_packs_are_unsigned_and_never_called_credentials(self):
        doc = doctor.collect(environ=ENV, repo_root=TREE)
        packs = doc["packs"]
        self.assertTrue(packs)
        ids = [row["pack_id"] for row in packs]
        self.assertIn("cal_2027_01_b9offset_only_r5", ids)
        for row in packs:
            self.assertTrue(row["json_loadable"])
            self.assertIn(row["signature"], ("unsigned", "signed", "invalid"))
            if row["signature"] == "unsigned":
                self.assertEqual(row["status_label"], "COMMUNITY / UNSIGNED")
                blob = json.dumps(row).lower()
                for word in BANNED_UNSIGNED:
                    self.assertNotIn(word, blob, row["pack_id"])

    def test_key_status_is_set_or_not_set_only(self):
        environ = dict(ENV)
        environ["VENICE_API_KEY"] = DUMMY_KEY
        doc = doctor.collect(environ=environ, repo_root=TREE)
        keys = {row["name"]: row["status"] for row in doc["keys"]}
        for name in KEY_NAMES:
            self.assertIn(name, keys)
            self.assertIn(keys[name], ("set", "not set"))
        self.assertEqual(keys["VENICE_API_KEY"], "set")
        self.assertEqual(keys["OPENAI_API_KEY"], "not set")
        blob = json.dumps(doc)
        self.assertNotIn(DUMMY_KEY, blob)
        self.assertNotIn(DUMMY_PREFIX, blob)

    def test_readiness_names_index_and_example_order(self):
        doc = doctor.collect(environ=ENV, repo_root=TREE)
        files = {row["path"]: row["present"] for row in doc["files"]}
        self.assertTrue(files["pack index"])
        self.assertTrue(files["data/seat_orders/order_l10.json"])

    def test_text_block_is_paste_ready_and_hides_secrets(self):
        environ = dict(ENV)
        environ["VENICE_API_KEY"] = DUMMY_KEY
        text = doctor.format_text(doctor.collect(environ=environ, repo_root=TREE))
        self.assertIn("AIM Deploy diagnostics", text)
        self.assertIn("VENICE_API_KEY: set", text)
        self.assertIn("OPENAI_API_KEY: not set", text)
        self.assertIn("COMMUNITY / UNSIGNED", text)
        self.assertNotIn(DUMMY_KEY, text)
        self.assertNotIn(DUMMY_PREFIX, text)
        lowered = text.lower()
        self.assertNotIn("certified pack", lowered)
        self.assertNotIn("validated pack", lowered)

    def test_home_path_is_redacted(self):
        home = ENV["HOME"]
        text = doctor.format_text(doctor.collect(environ=ENV, repo_root=TREE))
        if home and home not in ("/", ""):
            self.assertNotIn(home, text)


class TestDoctorCli(unittest.TestCase):
    def test_plain_cli_prints_markdown_block(self):
        code, out, err = _cli([])
        self.assertEqual(code, 0, err)
        self.assertIn("AIM Deploy diagnostics", out)
        self.assertIn("Python:", out)
        self.assertEqual(err, "")

    def test_json_cli_prints_one_document(self):
        code, out, err = _cli(["--json"])
        self.assertEqual(code, 0, err)
        doc = json.loads(out)
        self.assertEqual(doc["schema"], "aim.deploy.doctor.v1")
        self.assertIn("environment", doc)
        self.assertIn("packs", doc)
        self.assertIn("keys", doc)

    def test_dummy_env_key_never_appears_in_text_or_json(self):
        env = dict(ENV)
        env["VENICE_API_KEY"] = DUMMY_KEY
        env["OPENROUTER_API_KEY"] = DUMMY_KEY
        code, text, err = _cli([], env=env)
        self.assertEqual(code, 0, err)
        self.assertNotIn(DUMMY_KEY, text)
        self.assertNotIn(DUMMY_PREFIX, text)
        self.assertNotIn(DUMMY_KEY, err)
        code, raw, err = _cli(["--json"], env=env)
        self.assertEqual(code, 0, err)
        self.assertNotIn(DUMMY_KEY, raw)
        self.assertNotIn(DUMMY_PREFIX, raw)
        self.assertIn('"status": "set"', raw)

    def test_unknown_flag_exits_64(self):
        code, out, err = _cli(["--nope"])
        self.assertEqual(code, 64)
        self.assertEqual(out, "")
        self.assertIn("doctor refused", err)

    def test_main_plain_and_json(self):
        buf = io.StringIO()
        err = io.StringIO()
        with redirect_stdout(buf), redirect_stderr(err):
            code = doctor.main([])
        self.assertEqual(code, 0)
        self.assertIn("AIM Deploy diagnostics", buf.getvalue())
        buf = io.StringIO()
        with redirect_stdout(buf), redirect_stderr(err):
            code = doctor.main(["--json"])
        self.assertEqual(code, 0)
        json.loads(buf.getvalue())


class TestDoctorSourceGuards(unittest.TestCase):
    def test_source_has_no_network_imports(self):
        src = (TREE / "aim" / "deploy" / "tools" / "doctor.py").read_text(encoding="utf-8")
        for marker in NETWORK_MARKERS:
            self.assertNotIn(marker, src)

    def test_source_never_reads_key_values_into_output_helpers(self):
        src = (TREE / "aim" / "deploy" / "tools" / "doctor.py").read_text(encoding="utf-8")
        self.assertIn("set", src)
        self.assertIn("not set", src)
        self.assertNotIn("print(os.environ", src)


if __name__ == "__main__":
    unittest.main()
