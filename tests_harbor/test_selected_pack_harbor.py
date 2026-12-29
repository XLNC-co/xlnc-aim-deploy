"""Harbor seat child scores with the same selected pack as seat_calibration_version."""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "tests"))

from aim.deploy import local_packs as LP  # noqa: E402
from aim_harbor import seat_score as SS  # noqa: E402
from pack_fixtures import CHANGED, build_tree  # noqa: E402


def test_harbor_seat_child_uses_selected_pack(monkeypatch):
    tmp = tempfile.TemporaryDirectory()
    try:
        store = Path(tmp.name) / "store"
        store.mkdir()
        home = Path(tmp.name) / "home"
        home.mkdir()
        monkeypatch.setenv("HOME", str(home))
        monkeypatch.setenv("AIM_PACKS_DIR", str(store))
        root = Path(tmp.name) / "fx"
        build_tree(root, "test_recal_harbor", "recal", signed=False)
        LP.install_bundle(root, allow_unsigned=True, store=store)
        LP.select_pack("mhc", "test_recal_harbor", store=store)
        version = SS.seat_calibration_version()
        assert "test_recal_harbor" in version
        order = json.dumps({
            "schema": "aim.deploy.seat_order.v1",
            "level": 10,
            "ratings": [{"identity": CHANGED, "category": 5}, {"identity": CHANGED, "category": 6},
                        {"identity": CHANGED, "category": 4}, {"identity": CHANGED, "category": 5}],
        })
        document = SS.run_seat(order)
        assert document["scored"] is True
        assert document["calibration_version"] == version
    finally:
        tmp.cleanup()
