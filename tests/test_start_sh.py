"""Offline tests of the root start.sh bootstrap and the ui/start.sh fallback.

Standard library unittest only; no network, no clock, no key.
"""
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
ROOT_START = TREE / "start.sh"
UI_START = TREE / "ui" / "start.sh"
BASE_ENV = {"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1"}
NEED_PY = "Python 3.12 or newer is needed."


def _run(script, args, env=None, cwd=None):
    merged = dict(BASE_ENV)
    if env:
        merged.update(env)
    return subprocess.run(
        ["/bin/bash", str(script), *args],
        cwd=str(cwd or TREE),
        env=merged,
        capture_output=True,
        text=True,
    )


def _write_exec(path, text):
    path.write_text(text, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


class StartScriptTests(unittest.TestCase):

    def test_scripts_are_executable(self):
        self.assertTrue(ROOT_START.is_file())
        self.assertTrue(UI_START.is_file())
        self.assertTrue(os.access(ROOT_START, os.X_OK))
        self.assertTrue(os.access(UI_START, os.X_OK))

    def test_check_succeeds_with_python_312_or_newer(self):
        self.assertGreaterEqual(sys.version_info[:2], (3, 12))
        for script in (ROOT_START, UI_START):
            out = _run(script, ["--check"])
            self.assertEqual(out.returncode, 0, out.stderr + out.stdout)
            self.assertTrue(out.stdout.startswith("OK:"), out.stdout)
            self.assertEqual(out.stderr, "")

    def test_check_exits_4_when_only_python_311_is_on_path_and_uv_is_absent(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "tree"
            shim = Path(folder) / "shim"
            root.mkdir()
            shim.mkdir()
            self._copy_scripts(root)
            for name in ("python3", "python3.12", "python3.13", "python3.14"):
                _write_exec(shim / name, "#!/bin/sh\nexit 1\n")
            for tool in ("dirname", "uname"):
                target = Path("/usr/bin") / tool
                if not target.exists():
                    target = Path("/bin") / tool
                (shim / tool).symlink_to(target)
            env = {"PATH": str(shim), "PYTHONDONTWRITEBYTECODE": "1"}
            for script in (root / "start.sh", root / "ui" / "start.sh"):
                out = _run(script, ["--check"], env=env, cwd=root)
                self.assertEqual(out.returncode, 4, out.stderr + out.stdout)
                self.assertIn(NEED_PY, out.stdout)
                self.assertIn("uv", out.stdout)
                self.assertNotIn("OK:", out.stdout)

    def test_check_does_not_create_venv(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self._copy_scripts(root)
            out = _run(root / "start.sh", ["--check"], cwd=root)
            self.assertEqual(out.returncode, 0, out.stderr + out.stdout)
            self.assertFalse((root / ".venv").exists())
            self.assertFalse((root / "ui" / ".venv").exists())

    def test_scorer_python_is_exported_to_repo_venv_without_network(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self._copy_scripts(root)
            self._stub_ui(root)
            venv_bin = root / ".venv" / "bin"
            venv_bin.mkdir(parents=True)
            real = sys.executable
            wrapper = venv_bin / "python"
            _write_exec(
                wrapper,
                "#!/bin/sh\nexec %s \"$@\"\n" % real,
            )
            (venv_bin / "python3").symlink_to("python")
            marker = root / "scorer.txt"
            env = {
                "PATH": "/usr/bin:/bin",
                "PYTHONDONTWRITEBYTECODE": "1",
                "AIM_START_NO_INSTALL": "1",
                "AIM_START_TEST_OUT": str(marker),
            }
            for script in (root / "start.sh", root / "ui" / "start.sh"):
                if marker.exists():
                    marker.unlink()
                out = _run(script, [], env=env, cwd=root)
                self.assertEqual(out.returncode, 0, out.stderr + out.stdout)
                self.assertEqual(marker.read_text(encoding="utf-8"), str(wrapper))

    def _copy_scripts(self, root):
        (root / "ui").mkdir()
        for src, dest in ((ROOT_START, root / "start.sh"), (UI_START, root / "ui" / "start.sh")):
            dest.write_bytes(src.read_bytes())
            dest.chmod(dest.stat().st_mode | stat.S_IEXEC)
        (root / "requirements.txt").write_text("numpy>=2.5,<3\n", encoding="utf-8")

    def _stub_ui(self, root):
        pkg = root / "ui" / "aimui"
        pkg.mkdir()
        (pkg / "__init__.py").write_text("", encoding="utf-8")
        (pkg / "__main__.py").write_text(
            "import os\n"
            "from pathlib import Path\n"
            "Path(os.environ['AIM_START_TEST_OUT']).write_text("
            "os.environ.get('AIM_UI_SCORER_PYTHON', ''), encoding='utf-8')\n",
            encoding="utf-8",
        )


if __name__ == "__main__":
    unittest.main()
