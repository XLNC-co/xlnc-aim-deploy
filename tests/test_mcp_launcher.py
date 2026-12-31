# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline tests of bin/aim-deploy-mcp: the MCP server of a clone starts from any folder and never imports from it."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
LAUNCHER = TREE / "bin" / "aim-deploy-mcp"
BASE_COMMIT = "fe6ae0b67903ead6467eec750fc923c4a525641a"  # the last commit before this launcher was added
INITIALIZE = (json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                          "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                                     "clientInfo": {"name": "test", "version": "0"}}}) + "\n").encode("utf-8")
DECOY = "import os, pathlib\npathlib.Path(os.environ['DECOY_MARKER']).write_text('ran')\nprint('DECOY')\n"
# Stands in for the server in a small copy of the tree, to show what the launcher hands to it.
PROBE = ("import json, os, sys\n"
         "def main():\n"
         "    print(json.dumps({'argv': sys.argv[1:], 'path': sys.path, 'safe_path': sys.flags.safe_path,\n"
         "                      'no_bytecode': bool(sys.flags.dont_write_bytecode), 'cwd': os.getcwd(),\n"
         "                      'venv': os.environ.get('PROBE_VENV')}))\n"
         "    return 7\n")


class TestMcpLauncher(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="aim-mcp-launcher-")
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name).resolve()
        self.project = self.tmp / "other project"
        self.marker = self.tmp / "marker"
        (self.project / "aim" / "deploy").mkdir(parents=True)
        for name in ("aim/deploy/__init__.py", "aim/deploy/mcp.py", "json.py", "sitecustomize.py"):
            (self.project / name).write_text(DECOY, encoding="utf-8")
        python_dir = self.tmp / "python"
        python_dir.mkdir()
        self.write_script(python_dir / "python3", '#!/bin/sh\nexec "%s" "$@"\n' % sys.executable)
        self.env = {"PATH": "%s:/usr/bin:/bin" % python_dir, "HOME": str(self.tmp), "DECOY_MARKER": str(self.marker),
                    "AIM_PACKS_DIR": str(self.tmp / "packs")}

    @staticmethod
    def write_script(path, text):
        path.write_text(text, encoding="utf-8")
        path.chmod(0o755)

    def small_tree(self, name="clone"):
        """The launcher in a tree whose server only prints what it was given."""
        root = self.tmp / name
        (root / "bin").mkdir(parents=True)
        (root / "aim" / "deploy").mkdir(parents=True)
        (root / "aim" / "deploy" / "__init__.py").write_text("", encoding="utf-8")
        (root / "aim" / "deploy" / "mcp.py").write_text(PROBE, encoding="utf-8")
        shutil.copy(LAUNCHER, root / "bin" / "aim-deploy-mcp")
        return root

    def run_from_project(self, command, data=b"", **env):
        return subprocess.run([str(part) for part in command], input=data, capture_output=True, cwd=self.project,
                              env=dict(self.env, **env), timeout=60)

    def assert_real_server(self, done):
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)["result"]["serverInfo"]["name"], "aim-deploy")
        self.assertFalse(self.marker.exists(), "code in the current folder ran")

    def test_the_module_command_runs_the_decoy(self):
        """The reason for the launcher, and proof that the decoy would be noticed."""
        done = self.run_from_project([sys.executable, "-B", "-m", "aim.deploy.mcp"], INITIALIZE, PYTHONPATH=str(TREE))
        self.assertIn(b"DECOY", done.stdout)
        self.assertTrue(self.marker.exists())

    def test_the_launcher_starts_the_real_server_from_another_project(self):
        self.assert_real_server(self.run_from_project([LAUNCHER], INITIALIZE))

    def test_an_inherited_import_path_does_not_bring_the_current_folder_back(self):
        for value in (".", ":", str(self.project)):
            self.assert_real_server(self.run_from_project([LAUNCHER], INITIALIZE, PYTHONPATH=value))

    def test_the_launcher_works_through_symbolic_links(self):
        (self.tmp / "first").symlink_to(LAUNCHER)
        (self.project / "aim-deploy-mcp").symlink_to("../first")
        self.assert_real_server(self.run_from_project([self.project / "aim-deploy-mcp"], INITIALIZE))
        self.assert_real_server(self.run_from_project(["./aim-deploy-mcp"], INITIALIZE))

    def test_the_repository_root_is_the_only_added_import_path(self):
        root = self.small_tree("clone with a space:and a colon")
        done = self.run_from_project([root / "bin" / "aim-deploy-mcp", "--one", "two words", ""])
        self.assertEqual(done.returncode, 7, done.stderr)  # the server's own exit code
        seen = json.loads(done.stdout)
        self.assertEqual(seen["argv"], ["--one", "two words", ""])
        self.assertTrue(seen["safe_path"])
        self.assertTrue(seen["no_bytecode"])
        self.assertEqual(seen["cwd"], str(self.project))
        plain = subprocess.run([sys.executable, "-P", "-c", "import json, sys; print(json.dumps(sys.path))"],
                               capture_output=True, cwd=self.project, env=self.env, timeout=60, check=True)
        self.assertEqual(seen["path"], [str(root)] + json.loads(plain.stdout))

    def test_the_python_of_the_clone_is_used_when_present(self):
        root = self.small_tree()
        self.assertIsNone(json.loads(self.run_from_project([root / "bin" / "aim-deploy-mcp"]).stdout)["venv"])
        (root / ".venv" / "bin").mkdir(parents=True)
        self.write_script(root / ".venv" / "bin" / "python3",
                          '#!/bin/sh\nPROBE_VENV=yes exec "%s" "$@"\n' % sys.executable)
        self.assertEqual(json.loads(self.run_from_project([root / "bin" / "aim-deploy-mcp"]).stdout)["venv"], "yes")

    def test_a_python_that_is_too_old_is_named_on_standard_error_only(self):
        self.write_script(self.tmp / "python" / "python3", "#!/bin/sh\nexit 1\n")
        done = self.run_from_project([self.small_tree() / "bin" / "aim-deploy-mcp"], INITIALIZE)
        self.assertEqual(done.returncode, 4)
        self.assertEqual(done.stdout, b"")  # standard output carries MCP messages only
        self.assertIn(b"Python 3.12 or newer is needed", done.stderr)

    def test_the_launcher_is_executable(self):
        self.assertTrue(os.access(LAUNCHER, os.X_OK))

    def test_bin_aim_deploy_is_unchanged(self):
        git = ["git", "-C", str(TREE)]
        if shutil.which("git") is None or subprocess.run(git + ["cat-file", "-e", BASE_COMMIT + "^{commit}"],
                                                         capture_output=True).returncode != 0:
            self.skipTest("the base commit is not in this copy of the repository")
        self.assertEqual(subprocess.run(git + ["diff", "--quiet", BASE_COMMIT, "--", "bin/aim-deploy"]).returncode, 0)


if __name__ == "__main__":
    unittest.main()
