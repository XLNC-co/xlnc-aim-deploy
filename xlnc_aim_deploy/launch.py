"""Put the nested install tree on sys.path, then run the unchanged CLI entry points.

The tree lives in ``aim_deploy_tree/`` beside this package so that
``aim/deploy/seat_data.py`` can keep ``repo_root() = Path(__file__).parents[2]``.
"""
from __future__ import annotations

import sys
from pathlib import Path

TREE = Path(__file__).resolve().parent.parent / "aim_deploy_tree"


def prepare() -> Path:
    tree = str(TREE)
    if tree not in sys.path:
        sys.path.insert(0, tree)
    return TREE


def score_order_main() -> int:
    prepare()
    from aim.deploy.tools.score_order import main
    return main()


def mcp_main() -> int:
    prepare()
    from aim.deploy.mcp import main
    return main()
