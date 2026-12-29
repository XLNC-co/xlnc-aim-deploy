# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Guard: scoring and listing paths load seats through pack_select."""
from __future__ import annotations

import ast
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
ROOTS = (
    TREE / "aim" / "deploy",
    TREE / "ui" / "aimui",
    TREE / "aim_harbor",
    TREE / "aim_inspect",
    TREE / "tools",
)
ALLOW_LOAD = {
    "aim/deploy/pack_select.py",
    "aim/deploy/seat_data.py",
    "aim/deploy/local_packs.py",
    "aim/deploy/pack_tools.py",
    "aim/deploy/pack_index.py",
    "aim/deploy/tools/packs.py",
    "aim/deploy/precision_escalation.py",
    "aim/deploy/seat_scoring.py",
}
ALLOW_PREFIX = ("tools/certainty/",)
CHILD_ALLOWLISTS = (
    TREE / "ui" / "aimui" / "seats.py",
    TREE / "ui" / "aimui" / "access.py",
)


def _rel(path: Path) -> str:
    return path.relative_to(TREE).as_posix()


def _allowed(rel: str) -> bool:
    if rel in ALLOW_LOAD:
        return True
    return any(rel.startswith(prefix) for prefix in ALLOW_PREFIX)


class PackSelectGuardTests(unittest.TestCase):
    def test_no_direct_seat_or_index_loads_outside_allowlist(self):
        hits = []
        for root in ROOTS:
            for path in sorted(root.rglob("*.py")):
                rel = _rel(path)
                if _allowed(rel):
                    continue
                tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel)
                imported_seat_loader = False
                seat_aliases = set()
                for node in ast.walk(tree):
                    if isinstance(node, ast.ImportFrom) and node.module in ("aim.deploy.seat_data", "seat_data"):
                        for alias in node.names:
                            if alias.name == "load_seat_data":
                                imported_seat_loader = True
                    if isinstance(node, ast.ImportFrom) and node.module == "aim.deploy.pack_select":
                        continue
                    if isinstance(node, ast.ImportFrom) and node.module == "aim.deploy":
                        for alias in node.names:
                            if alias.name == "seat_data":
                                seat_aliases.add(alias.asname or alias.name)
                    if isinstance(node, ast.Import):
                        for alias in node.names:
                            if alias.name == "aim.deploy.seat_data":
                                seat_aliases.add(alias.asname or "seat_data")
                doc_nodes = set()
                for node in ast.walk(tree):
                    if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                        if (node.body and isinstance(node.body[0], ast.Expr)
                                and isinstance(getattr(node.body[0], "value", None), ast.Constant)
                                and isinstance(node.body[0].value.value, str)):
                            doc_nodes.add(id(node.body[0].value))
                for node in ast.walk(tree):
                    if isinstance(node, ast.Call):
                        func = node.func
                        if isinstance(func, ast.Name) and func.id == "load_seat_data" and imported_seat_loader:
                            hits.append("%s:%s load_seat_data" % (rel, node.lineno))
                        if isinstance(func, ast.Attribute) and func.attr in ("load_seat_data",):
                            owner = func.value.id if isinstance(func.value, ast.Name) else None
                            if owner in seat_aliases or owner in ("sd", "seat_data", "SEAT_DATA"):
                                hits.append("%s:%s load_seat_data" % (rel, node.lineno))
                    if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in doc_nodes:
                        text = node.value.replace("\\", "/")
                        if text.endswith("packs/INDEX.json") or text == "packs/INDEX.json":
                            hits.append("%s:%s INDEX.json" % (rel, node.lineno))
        self.assertEqual(hits, [])

    def test_child_allowlists_keep_packs_dir(self):
        for path in CHILD_ALLOWLISTS:
            text = path.read_text(encoding="utf-8")
            self.assertIn("AIM_PACKS_DIR", text, path.name)
            tree = ast.parse(text)
            found = False
            for node in ast.walk(tree):
                if isinstance(node, ast.Assign):
                    for target in node.targets:
                        if isinstance(target, ast.Name) and target.id == "CHILD_ENV_NAMES":
                            found = True
                            values = []
                            if isinstance(node.value, (ast.Tuple, ast.List)):
                                for elt in node.value.elts:
                                    if isinstance(elt, ast.Constant):
                                        values.append(elt.value)
                            self.assertIn("AIM_PACKS_DIR", values, path.name)
            self.assertTrue(found, path.name)
        harbor = (TREE / "aim_harbor" / "seat_score.py").read_text(encoding="utf-8")
        self.assertIn("AIM_PACKS_DIR", harbor)


if __name__ == "__main__":
    unittest.main()
