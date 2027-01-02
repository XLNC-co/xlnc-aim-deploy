# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline checks of the package metadata and the installed command's entry points."""
import ast
import sys
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


class PackagingMetadataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        cls.project = cls.config["project"]
        cls.targets = cls.config["tool"]["hatch"]["build"]["targets"]

    def test_project_metadata(self):
        from aim.deploy._build import VERSION
        p = self.project
        self.assertEqual(p["name"], "xlnc-aim-deploy")
        self.assertEqual(p["version"], VERSION)
        self.assertEqual(p["version"], "2.2.0")
        self.assertEqual(p["license"], "Apache-2.0")
        self.assertEqual(p["requires-python"], ">=3.12")
        self.assertEqual(p["dependencies"], [(ROOT / "requirements.txt").read_text(encoding="utf-8").strip()])
        for name in [p["readme"], *p["license-files"]]:
            self.assertTrue((ROOT / name).is_file(), name)
        self.assertTrue(p["classifiers"])
        self.assertFalse([c for c in p["classifiers"] if c.startswith("License ::")])
        for label, url in p["urls"].items():
            with self.subTest(label=label):
                self.assertTrue(url.startswith("https://"))
        self.assertIn("utm_source=pypi&utm_medium=package&utm_campaign=aim-deploy-2027", p["urls"]["Homepage"])

    def test_console_scripts_point_to_functions(self):
        scripts = self.project["scripts"]
        self.assertEqual(scripts["aim-deploy"], "xlnc_aim_deploy.launch:main")
        for name, target in scripts.items():
            with self.subTest(script=name):
                module, function = target.split(":")
                path = ROOT.joinpath(*module.split(".")).with_suffix(".py")
                tree = ast.parse(path.read_text(encoding="utf-8"))
                functions = {n.name for n in tree.body if isinstance(n, ast.FunctionDef)}
                self.assertIn(function, functions)

    def test_both_distributions_ship_runtime_files_without_test_suites(self):
        wheel = self.targets["wheel"]["force-include"]
        sdist = self.targets["sdist"]["include"]
        needed = ("aim", "aim_harbor", "aim_inspect", "bin", "data", "docs", "packs", "tools",
                  "ui", "tests/replay", "xlnc_aim_deploy")
        for name in needed:
            with self.subTest(name=name):
                dest = name if name == "xlnc_aim_deploy" else "aim_deploy_tree/" + name
                self.assertEqual(wheel.get(name), dest)
                self.assertIn("/" + name, sdist)
        for name in list(wheel) + [s.lstrip("/") for s in sdist]:
            with self.subTest(path=name):
                self.assertTrue((ROOT / name).exists(), name)
                self.assertNotIn(name.split("/")[0], (".git", ".github", "tests_harbor"))
                if name.split("/")[0] == "tests":
                    self.assertEqual(name, "tests/replay")
                self.assertFalse(name.startswith("ui/tests"))
        hook = self.config["tool"]["hatch"]["build"]["hooks"]["custom"]["path"]
        self.assertTrue((ROOT / hook).is_file())
        self.assertIn("/" + hook, sdist)

    def test_installation_docs_give_the_pip_command(self):
        for name in ("README.md", "PYPI_README.md", "docs/QUICKSTART.md"):
            with self.subTest(name=name):
                self.assertIn("pip install xlnc-aim-deploy", (ROOT / name).read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
