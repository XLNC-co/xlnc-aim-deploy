"""requirements.lock: one exact, hash-pinned numpy for a reproducible or offline install.

Reads files only; nothing here opens a network connection.
"""
import re
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCK = ROOT / "requirements.lock"
PYPROJECT = ROOT / "pyproject.toml"
REQUIREMENT = re.compile(r"([A-Za-z0-9][A-Za-z0-9._-]*)==(\d+(?:\.\d+)*)")
HASH = re.compile(r"--hash=sha256:[0-9a-f]{64}")


def _logical_lines(text):
    """Requirement lines as pip reads them: comments dropped, continuations joined."""
    kept = [line for line in text.splitlines() if not line.lstrip().startswith("#")]
    joined = "\n".join(kept).replace("\\\n", " ")
    return [line.strip() for line in joined.splitlines() if line.strip()]


def _version(text):
    parts = tuple(int(part) for part in text.split("."))
    return parts + (0,) * (4 - len(parts))


class RequirementsLock(unittest.TestCase):
    def _requirements(self):
        self.assertTrue(LOCK.is_file(), "requirements.lock is missing")
        return _logical_lines(LOCK.read_text(encoding="utf-8"))

    def _numpy_version(self):
        lines = self._requirements()
        self.assertEqual(len(lines), 1, "expected one requirement")
        match = REQUIREMENT.fullmatch(lines[0].split()[0])
        self.assertIsNotNone(match, "not an exact name==version pin: " + lines[0][:80])
        self.assertEqual(match.group(1).lower(), "numpy")
        return match.group(2)

    def test_names_exactly_one_numpy_version(self):
        self._numpy_version()

    def test_version_is_inside_the_declared_ranges(self):
        locked = _version(self._numpy_version())
        project = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"]
        self.assertEqual(len(project["dependencies"]), 1, "lock every runtime dependency")
        declared = [project["dependencies"][0],
                    (ROOT / "requirements.txt").read_text(encoding="utf-8").strip()]
        for spec in declared:
            with self.subTest(spec=spec):
                bounds = re.fullmatch(r"numpy>=([\d.]+),<([\d.]+)", spec)
                self.assertIsNotNone(bounds, spec)
                self.assertGreaterEqual(locked, _version(bounds.group(1)))
                self.assertLess(locked, _version(bounds.group(2)))

    def test_every_requirement_carries_only_sha256_hashes(self):
        for line in self._requirements():
            hashes = line.split()[1:]
            self.assertTrue(hashes, "no hash on: " + line)
            for item in hashes:
                self.assertIsNotNone(HASH.fullmatch(item), "not a sha256 hash: " + item)
            self.assertEqual(len(hashes), len(set(hashes)), "a hash is listed twice")

    def test_sdist_and_wheel_ship_the_lock(self):
        targets = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))[
            "tool"]["hatch"]["build"]["targets"]
        self.assertIn("/requirements.lock", targets["sdist"]["include"])
        self.assertEqual(targets["wheel"]["force-include"].get("requirements.lock"),
                         "aim_deploy_tree/requirements.lock")


if __name__ == "__main__":
    unittest.main()
