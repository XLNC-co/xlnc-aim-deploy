# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""UI seat pipe, access child, and run scoring follow the selected local pack."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TREE = Path(__file__).resolve().parents[1]
ROOT = TREE / "ui"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(TREE))
sys.path.insert(0, str(TREE / "tests"))
sys.path.insert(0, str(ROOT / "tests"))

import test_stub  # noqa: E402
from aim.deploy import local_packs as LP  # noqa: E402
from aimui.scoring import multi_item_score, portfolio_score  # noqa: E402
from aimui.server import App  # noqa: E402
from pack_fixtures import ADDED, CHANGED, build_tree  # noqa: E402

ORDER = {
    "schema": "aim.deploy.seat_order.v1",
    "level": 10,
    "ratings": [{"identity": CHANGED, "category": 5}, {"identity": CHANGED, "category": 6},
                {"identity": CHANGED, "category": 5}, {"identity": CHANGED, "category": 4}],
}


class SelectedPackUiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Path(self.tmp.name) / "store"
        self.store.mkdir()
        self.home = Path(self.tmp.name) / "home"
        self.home.mkdir()
        self.env = mock.patch.dict(os.environ, {
            "HOME": str(self.home),
            "AIM_PACKS_DIR": str(self.store),
        }, clear=False)
        self.env.start()
        self.addCleanup(self.env.stop)

    def _install(self, pack_id, mode):
        root = Path(self.tmp.name) / pack_id
        build_tree(root, pack_id, mode, signed=False)
        LP.install_bundle(root, allow_unsigned=True, store=self.store)
        LP.select_pack("mhc", pack_id, store=self.store)
        return root

    def test_seat_pipe_score_list_and_dry_run_use_selected_pack(self):
        self._install("test_recal_ui", "recal")
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(self.home),
               "AIM_PACKS_DIR": str(self.store)}
        lv = test_stub.Live(App(environ=env))
        self.addCleanup(lv.server.server_close)
        self.addCleanup(lv.server.shutdown)
        raw = json.dumps(ORDER).encode("utf-8")
        st, _hd, body = lv.req("POST", "/api/seats/score", raw=raw)
        self.assertEqual(st, 200)
        doc = json.loads(body)
        self.assertTrue(doc["scored"], doc)
        self.assertIn("test_recal_ui", doc["calibration_version"])
        st, listing = lv.j("GET", "/api/seats?level=10")
        self.assertEqual(st, 200)
        self.assertIn("test_recal_ui", listing["calibration_version"])
        st, _hd, check = lv.req("POST", "/api/seats/check", raw=raw)
        self.assertEqual(st, 200)
        checked = json.loads(check)
        self.assertIn("test_recal_ui", checked.get("calibration_version") or "")

        custom = Path(self.tmp.name) / "custom-store"
        custom.mkdir()
        LP.install_bundle(Path(self.tmp.name) / "test_recal_ui", allow_unsigned=True, store=custom)
        LP.select_pack("mhc", "test_recal_ui", store=custom)
        env2 = dict(env, AIM_PACKS_DIR=str(custom))
        lv2 = test_stub.Live(App(environ=env2))
        self.addCleanup(lv2.server.server_close)
        self.addCleanup(lv2.server.shutdown)
        st, _hd, body = lv2.req("POST", "/api/seats/score", raw=raw)
        self.assertEqual(st, 200)
        self.assertIn("test_recal_ui", json.loads(body)["calibration_version"])

    def test_access_child_sees_new_judge_and_custom_store(self):
        self._install("test_new_ui", "add")
        env = {"PATH": "/usr/bin:/bin", "HOME": str(self.home), "AIM_PACKS_DIR": str(self.store)}
        lv = test_stub.Live(App(environ=env))
        self.addCleanup(lv.server.server_close)
        self.addCleanup(lv.server.shutdown)
        st, doc = lv.j("POST", "/api/access/reach", {
            "as_of": "2026-12-19T00:00:00Z", "level": "10", "rows": [],
        })
        self.assertEqual(st, 200, doc)
        self.assertIn("test_new_ui", doc["calibration_version"])
        ids = [row["identity"] for row in doc["judges"]]
        self.assertIn(ADDED, ids)

    def test_run_scoring_uses_job_pack_id(self):
        self._install("test_recal_ui", "recal")
        reads = [{"judge": CHANGED, "item_id": "i1", "category": 5}]
        scored = multi_item_score(10, reads, pack_id="test_recal_ui")
        self.assertIn(scored["state"], ("MULTI_ITEM", "HOLISTIC_FALLBACK", "NO_SCOREABLE_READS"))
        port = portfolio_score(10, reads, pack_id="test_recal_ui")
        self.assertIn(port["state"], ("MULTI_ITEM", "PORTFOLIO", "HOLISTIC_FALLBACK", "NO_SCOREABLE_READS", "OUT_OF_GRID"))
        LP.select_pack("mhc", None, store=self.store)
        pinned = multi_item_score(10, reads, pack_id="test_recal_ui")
        self.assertEqual(pinned["state"], scored["state"])


if __name__ == "__main__":
    unittest.main()
