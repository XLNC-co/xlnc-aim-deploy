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
    TREE / "aim_deepeval",
    TREE / "aim_promptfoo",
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
SCORING_CALLS = {"score_order_document", "check_order_document"}
CHILD_ALLOWLISTS = (
    TREE / "ui" / "aimui" / "seats.py",
    TREE / "ui" / "aimui" / "access.py",
)
# Shipped r5 defaults used only when the resolved pack is the shipped tree.
ALLOWED_LITERAL_PACK_PATHS = {
    ("aim/deploy/tools/judge_access.py", "packs/cal_2027_01_b9offset_only_r5/PACK.json"),
    ("aim/deploy/tools/judge_access.py", "packs/cal_2027_01_b9offset_only_r5/ROUTES_HOSTED.json"),
}


def _rel(path: Path) -> str:
    return path.relative_to(TREE).as_posix()


def _allowed(rel: str) -> bool:
    return rel in ALLOW_LOAD or any(rel.startswith(prefix) for prefix in ALLOW_PREFIX)


def _doc_nodes(tree):
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if (node.body and isinstance(node.body[0], ast.Expr)
                    and isinstance(getattr(node.body[0], "value", None), ast.Constant)
                    and isinstance(node.body[0].value.value, str)):
                found.add(id(node.body[0].value))
    return found


def _strings(node):
    out = []
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        out.append(node.value)
    elif isinstance(node, ast.BinOp):
        out.extend(_strings(node.left))
        out.extend(_strings(node.right))
    elif isinstance(node, ast.Call):
        out.extend(_strings(node.func))
        for arg in node.args:
            out.extend(_strings(arg))
    elif isinstance(node, ast.Attribute):
        out.extend(_strings(node.value))
    elif isinstance(node, ast.JoinedStr):
        for value in node.values:
            out.extend(_strings(value))
    return out


def _literal_pack_path(text: str) -> bool:
    if text.startswith("/api/"):
        return False
    pieces = [x for x in text.replace("\\", "/").split("/") if x]
    if "packs" not in pieces:
        return False
    j = pieces.index("packs")
    return j + 1 < len(pieces) and pieces[j + 1] != "INDEX.json" and j + 2 <= len(pieces) - 1


def _split_index(node) -> bool:
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        if isinstance(node.right, ast.Constant) and node.right.value == "INDEX.json":
            left = node.left
            if isinstance(left, ast.Constant) and left.value == "packs":
                return True
            if isinstance(left, ast.BinOp) and isinstance(left.right, ast.Constant) and left.right.value == "packs":
                return True
    return False


def _split_pack_folder(node) -> bool:
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        left = node.left
        if isinstance(left, ast.BinOp) and isinstance(left.op, ast.Div):
            mid = left.right
            right = node.right
            if (isinstance(mid, ast.Constant) and mid.value == "packs"
                    and isinstance(right, ast.Constant) and isinstance(right.value, str)
                    and right.value != "INDEX.json"):
                return True
    return False


def scan_source(rel: str, source: str) -> list:
    tree = ast.parse(source, filename=rel)
    hits = []
    loader_names = set()
    seat_modules = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module in ("aim.deploy.seat_data", "seat_data"):
            for alias in node.names:
                if alias.name == "load_seat_data":
                    loader_names.add(alias.asname or alias.name)
        if isinstance(node, ast.ImportFrom) and node.module == "aim.deploy":
            for alias in node.names:
                if alias.name == "seat_data":
                    seat_modules.add(alias.asname or alias.name)
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name in ("aim.deploy.seat_data", "seat_data"):
                    seat_modules.add(alias.asname or alias.name.split(".")[-1])
    docs = _doc_nodes(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and func.id in loader_names:
                hits.append("%s:%s load_seat_data" % (rel, node.lineno))
            if isinstance(func, ast.Attribute) and func.attr == "load_seat_data":
                owner = func.value
                if isinstance(owner, ast.Name) and (owner.id in seat_modules or owner.id in ("sd", "seat_data")):
                    hits.append("%s:%s load_seat_data" % (rel, node.lineno))
                if isinstance(owner, ast.Attribute) and owner.attr == "seat_data":
                    hits.append("%s:%s load_seat_data" % (rel, node.lineno))
            if isinstance(func, ast.Name) and func.id == "getattr" and len(node.args) >= 2:
                attr = node.args[1]
                if isinstance(attr, ast.Constant) and attr.value == "load_seat_data":
                    hits.append("%s:%s getattr load_seat_data" % (rel, node.lineno))
            if isinstance(func, ast.Attribute) and func.attr == "import_module" and node.args:
                arg = node.args[0]
                if isinstance(arg, ast.Constant) and arg.value in ("aim.deploy.seat_data", "seat_data"):
                    hits.append("%s:%s importlib seat_data" % (rel, node.lineno))
            name = func.id if isinstance(func, ast.Name) else (func.attr if isinstance(func, ast.Attribute) else None)
            if name in SCORING_CALLS and rel != "aim/deploy/seat_scoring.py" and not rel.startswith("tools/certainty/"):
                if not any(kw.arg == "data" for kw in node.keywords):
                    hits.append("%s:%s %s without data" % (rel, node.lineno, name))
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
            text = node.value.replace("\\", "/")
            if text.endswith("packs/INDEX.json") or text == "packs/INDEX.json":
                hits.append("%s:%s INDEX.json" % (rel, node.lineno))
            elif _literal_pack_path(text) and (rel, text) not in ALLOWED_LITERAL_PACK_PATHS:
                hits.append("%s:%s packs folder" % (rel, node.lineno))
        if _split_index(node):
            hits.append("%s:%s INDEX.json" % (rel, getattr(node, "lineno", 0)))
        if _split_pack_folder(node):
            hits.append("%s:%s packs folder" % (rel, getattr(node, "lineno", 0)))
    return hits


class PackSelectGuardTests(unittest.TestCase):
    def test_no_direct_seat_or_index_loads_outside_allowlist(self):
        hits = []
        for root in ROOTS:
            if not root.is_dir():
                continue
            for path in sorted(root.rglob("*.py")):
                rel = _rel(path)
                if _allowed(rel):
                    continue
                hits.extend(scan_source(rel, path.read_text(encoding="utf-8")))
        self.assertEqual(hits, [])

    def test_guard_catches_bypass_forms(self):
        samples = {
            "alias": "from aim.deploy.seat_data import load_seat_data as lsd\ndef f():\n    return lsd()\n",
            "importlib": "import importlib\ndef f():\n    return importlib.import_module(\"aim.deploy.seat_data\").load_seat_data()\n",
            "getattr": "from aim.deploy import seat_data as sd\ndef f():\n    return getattr(sd, \"load_seat_data\")()\n",
            "split_index": "from pathlib import Path\ndef f(root):\n    return (Path(root) / \"packs\" / \"INDEX.json\").read_text()\n",
            "folder": "from pathlib import Path\ndef f(root):\n    return (Path(root) / \"packs\" / \"some_pack\" / \"PACK.json\").read_bytes()\n",
            "plain": "from aim.deploy.seat_data import load_seat_data\ndef f():\n    return load_seat_data()\n",
            "scoring": "from aim.deploy import seat_scoring\ndef f(raw):\n    return seat_scoring.score_order_document(raw)\n",
        }
        for name, source in samples.items():
            self.assertTrue(scan_source("aim/deploy/bypass_%s.py" % name, source), name)

    def test_child_allowlists_keep_packs_dir(self):
        for path in CHILD_ALLOWLISTS:
            text = path.read_text(encoding="utf-8")
            tree = ast.parse(text)
            found = False
            for node in ast.walk(tree):
                if isinstance(node, ast.Assign):
                    for target in node.targets:
                        if isinstance(target, ast.Name) and target.id == "CHILD_ENV_NAMES":
                            found = True
                            values = [elt.value for elt in node.value.elts if isinstance(elt, ast.Constant)] \
                                if isinstance(node.value, (ast.Tuple, ast.List)) else []
                            self.assertIn("AIM_PACKS_DIR", values, path.name)
            self.assertTrue(found, path.name)
        harbor = (TREE / "aim_harbor" / "seat_score.py").read_text(encoding="utf-8")
        self.assertIn("AIM_PACKS_DIR", harbor)


if __name__ == "__main__":
    unittest.main()
