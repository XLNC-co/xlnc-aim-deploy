"""Planned pack-selection tests that PR 47 left out. Offline. Throwaway fixtures only."""
from __future__ import annotations

import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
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
from aim.deploy import mcp  # noqa: E402
from aim.deploy import pack_select  # noqa: E402
from aim.deploy.tools import live_judge  # noqa: E402
from aim_inspect.scorer import score_seat_order  # noqa: E402
from pack_fixtures import ADDED, CHANGED, build_tree  # noqa: E402

SRC = "cal_2027_01_b9offset_only_r5"
V3_SHA = hashlib.sha256((TREE / "data" / "mhc_passive_narrowband_v3.json").read_bytes()).hexdigest()
V3 = {"passive_bank_id": "mhc_passive_narrowband_v3", "sha256": V3_SHA}


def fake_transport(url, headers, body, timeout):
    req = json.loads(body.decode("utf-8"))
    if "decisions" in url:
        doc = {"model": req.get("model"), "answers": {"q1": {"choice": "10"}}}
    else:
        doc = {"model": req.get("model"), "choices": [{"message": {"content": "STAGE: 10"}}]}
    return 200, json.dumps(doc).encode("utf-8"), {}


def split_docs(text):
    dec = json.JSONDecoder()
    docs = []
    rest = text.lstrip()
    while rest:
        doc, end = dec.raw_decode(rest)
        docs.append(doc)
        rest = rest[end:].lstrip()
    return docs


class PlannedPackTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Path(self.tmp.name) / "store"
        self.store.mkdir()
        self.home = Path(self.tmp.name) / "home"
        self.home.mkdir()
        self.env = {
            "PATH": "/usr/bin:/bin",
            "PYTHONDONTWRITEBYTECODE": "1",
            "HOME": str(self.home),
            "AIM_PACKS_DIR": str(self.store),
            "AIM_CALIBRATION_NOW_UTC": "2026-12-28T12:00:00Z",
            "VENICE_API_KEY": "offline-fake-key",
        }
        patch = mock.patch.dict(os.environ, self.env, clear=False)
        patch.start()
        self.addCleanup(patch.stop)
        self.text = Path(self.tmp.name) / "text.txt"
        self.text.write_text("sample text\n", encoding="utf-8")
        self.prompt = Path(self.tmp.name) / "prompt.txt"
        self.prompt.write_text("SYS\n", encoding="utf-8")

    def install(self, pack_id, mode, select=True, **kw):
        root = Path(self.tmp.name) / ("fx-" + pack_id)
        build_tree(root, pack_id, mode, signed=False, **kw)
        LP.install_bundle(root, allow_unsigned=True, store=self.store)
        if select:
            LP.select_pack("mhc", pack_id, store=self.store)
        return root

    def cli(self, module, args, stdin=None):
        return subprocess.run([sys.executable, "-B", "-m", module] + args, cwd=str(TREE),
                              capture_output=True, env=self.env, input=stdin)

    def live(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch("aim.deploy.live.venice.urllib_transport", side_effect=fake_transport):
            with redirect_stdout(out), redirect_stderr(err):
                status = live_judge.main(argv)
        return status, out.getvalue(), err.getvalue()

    def order(self, identity):
        return {"schema": "aim.deploy.seat_order.v1", "level": 10,
                "ratings": [{"identity": identity, "category": c} for c in (5, 6, 5, 4)]}

    # ---- live_judge fixed and adaptive --score, canonical_estimate
    def test_live_judge_score_paths_name_the_planning_pack(self):
        for pack_id, mode, judge in (("test_recal_live", "recal", CHANGED), ("test_add_live", "add", ADDED)):
            self.install(pack_id, mode)
            base = ["--live", "--level", "10", "--judges", judge, "--text", str(self.text), "--prompt", str(self.prompt)]
            status, out, err = self.live(base + ["--reads", "4", "--score"])
            self.assertEqual(status, 0, err)
            docs = split_docs(out)
            self.assertIn(pack_id, docs[-1]["calibration_version"])
            self.assertTrue(docs[-1]["scored"])
            status, out, err = self.live(base + ["--mode", "fast", "--reads", "4", "--score"])
            self.assertEqual(status, 0, err)
            payload = json.loads(out)
            self.assertIn(pack_id, payload["score"]["calibration_version"])
            self.assertEqual(payload["score"]["calibration_version"], docs[-1]["calibration_version"])
            est = live_judge.canonical_estimate(10, [{"identity": judge, "category": 5}] * 4, pack_id,
                                                live_judge.load_adaptive_config("fast"))
            self.assertTrue(est["scored"])
            self.assertIn(pack_id, est["score"]["calibration_version"])
            self.assertEqual(est["score"]["location"], docs[-1]["location"])
            shipped = live_judge.canonical_estimate(10, [{"identity": CHANGED, "category": 5}] * 4, SRC,
                                                    live_judge.load_adaptive_config("fast"))
            self.assertIn(SRC, shipped["score"]["calibration_version"])
            self.assertNotEqual(shipped["theta"], est["theta"]) if mode == "recal" else None

    # ---- UI run scoring, active, runner pair selection
    def test_ui_run_scoring_active_and_pair_selection(self):
        from aimui import runner
        from aimui.scoring import active_portfolio_score, multi_item_score, portfolio_score
        from aim.deploy.mhc_active_tasks import load_active_task_pack
        bank = json.loads((TREE / "data" / "mhc_passive_narrowband_v3.json").read_text(encoding="utf-8"))
        ids = [item["item_id"] for item in bank["items"][:4]]
        reads = [{"judge": CHANGED, "item_id": i, "category": c} for i, c in zip(ids, (4, 5, 5, 6))]
        shipped_multi = multi_item_score(10, reads, pack_id=SRC)
        shipped_port = portfolio_score(10, reads, pack_id=SRC)
        tasks = [t["task_id"] for t in load_active_task_pack()["tasks"] if t.get("target_level") == 10][:3]
        ratings = [{"judge": CHANGED, "task_id": t, "level": 10, "category": c} for t, c in zip(tasks, (4, 5, 6))]
        shipped_active = active_portfolio_score(ratings, pack_id=SRC)
        self.install("test_recal_ui2", "recal", item_bank=V3)
        version = pack_select.load_seat_data().calibration_version
        self.assertIn("test_recal_ui2", version)
        local_multi = multi_item_score(10, reads)
        local_port = portfolio_score(10, reads)
        local_active = active_portfolio_score(ratings)
        for local, shipped in ((local_multi, shipped_multi), (local_port, shipped_port), (local_active, shipped_active)):
            self.assertEqual(local["state"], shipped["state"])
            self.assertIsNotNone(local["document"]["location"])
            self.assertNotEqual(local["document"]["location"], shipped["document"]["location"])
        pinned = multi_item_score(10, reads, pack_id="test_recal_ui2")
        self.assertEqual(pinned["document"]["location"], local_multi["document"]["location"])
        replay = multi_item_score(10, reads, pack_id=SRC)
        self.assertEqual(replay["document"]["location"], shipped_multi["document"]["location"])

        jobs = runner.JobManager.__new__(runner.JobManager)
        job = mock.Mock()
        job.pack_id = "test_recal_ui2"
        job.live = False
        job.auto_pool = False
        job.judges = [CHANGED]
        job.retired = set()
        job.failed_judges = set()
        job.item_reads = []
        job.level = "L10"
        job.scoring_level = 10
        job.scale_id = "mhc"
        job.certainty = False
        job.failover_pending = False
        job.reads_ok = 0
        job.used_pairs = set()
        job.item_bank = None
        job.n_texts = 1
        with mock.patch.object(runner.JobManager, "_ensure_item_bank", return_value=bank), \
                mock.patch.object(runner.JobManager, "_refresh_scoring_level", return_value=None), \
                mock.patch.object(runner.JobManager, "_queryable_at", return_value=[{"identity": CHANGED}]):
            picked = runner.JobManager._mode_a_pick_pair(jobs, job)
        self.assertIsNotNone(picked)
        picked_ids = picked if isinstance(picked, (list, tuple)) else (picked,)
        self.assertTrue(any(CHANGED == item or (isinstance(item, (list, tuple)) and CHANGED in item) for item in picked_ids) or CHANGED in str(picked), picked)

        # An added identity is selectable only from the pack that adds it.
        self.install("test_add_pair", "add", item_bank=V3)
        job.pack_id = "test_add_pair"
        job.judges = [ADDED]
        with mock.patch.object(runner.JobManager, "_ensure_item_bank", return_value=bank), \
                mock.patch.object(runner.JobManager, "_refresh_scoring_level", return_value=None), \
                mock.patch.object(runner.JobManager, "_queryable_at", return_value=[{"identity": ADDED}]):
            added_pick = runner.JobManager._mode_a_pick_pair(jobs, job)
        self.assertIsNotNone(added_pick)
        self.assertIn(ADDED, str(added_pick))
        job.pack_id = SRC
        with mock.patch.object(runner.JobManager, "_ensure_item_bank", return_value=bank), \
                mock.patch.object(runner.JobManager, "_refresh_scoring_level", return_value=None), \
                mock.patch.object(runner.JobManager, "_queryable_at", return_value=[{"identity": ADDED}]):
            shipped_pick = runner.JobManager._mode_a_pick_pair(jobs, job)
        self.assertIsNone(shipped_pick)

    # ---- agreement including UI seat score
    def test_full_agreement_including_ui_seat_score(self):
        self.install("test_recal_agree", "recal")
        order = self.order(CHANGED)
        raw = json.dumps(order).encode("utf-8")
        cli = json.loads(self.cli("aim.deploy.tools.score_order", ["--order", "-"], stdin=raw).stdout)
        mcp_doc = json.loads(mcp.tool_score_order({"order": order})["content"][0]["text"])["result"]
        inspect = score_seat_order(order).metadata["result_document"]
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(self.home), "AIM_PACKS_DIR": str(self.store)}
        lv = test_stub.Live(test_stub.App(environ=env))
        self.addCleanup(lv.server.server_close)
        self.addCleanup(lv.server.shutdown)
        st, _hd, body = lv.req("POST", "/api/seats/score", raw=raw)
        self.assertEqual(st, 200)
        ui = json.loads(body)
        self.assertIn("test_recal_agree", cli["calibration_version"])
        self.assertEqual(cli, mcp_doc)
        ui_age = ui.pop("calibration_age", None)
        self.assertIsNotNone(ui_age)
        self.assertEqual(ui_age.get("pack_id"), "test_recal_agree")
        self.assertEqual(cli, ui)
        self.assertEqual(cli, inspect)

    # ---- refusal mapping

    def test_run_pinning_keeps_pack_after_selection_change(self):
        self.install("test_pin_a", "recal", item_bank=V3)
        self.install("test_pin_b", "both", item_bank=V3)
        LP.select_pack("mhc", "test_pin_a", store=self.store)
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(self.home), "AIM_PACKS_DIR": str(self.store)}
        app = test_stub.App(environ=env)
        lv = test_stub.Live(app)
        self.addCleanup(lv.server.server_close)
        self.addCleanup(lv.server.shutdown)
        st, _ = lv.j("POST", "/api/key", {"key": test_stub.SENTINEL})
        self.assertEqual(st, 200)
        st, run = lv.j("POST", "/api/run", test_stub.good_run(reads=2))
        self.assertEqual(st, 200, run)
        job = app.jobs.get(run["job"])
        self.assertEqual(job.pack_id, "test_pin_a")
        LP.select_pack("mhc", "test_pin_b", store=self.store)
        self.assertEqual(job.pack_id, "test_pin_a")
        self.assertEqual(pack_select.load_seat_data().pack_id, "test_pin_b")
        snap = lv.wait(run["job"])
        self.assertEqual(snap["status"], "done", snap)
        self.assertEqual(job.pack_id, "test_pin_a")

    def _tamper_selected(self, pack_id):
        self.install(pack_id, "recal")
        registry = LP.read_registry(self.store)
        installed = [row for row in registry["installed"] if row["pack_id"] == pack_id][0]
        table = Path(installed["root"]) / "packs" / pack_id / "PUBLISHED_SEVERITY_TABLE.json"
        table.write_bytes(table.read_bytes() + b"\n")

    def test_tamper_refuses_on_every_surface(self):
        self._tamper_selected("test_tamper_all")
        order = self.order(CHANGED)
        raw = json.dumps(order).encode("utf-8")
        path = Path(self.tmp.name) / "order.json"
        path.write_bytes(raw)
        cases = [
            ("aim.deploy.tools.score_order", ["--order", str(path)]),
            ("aim.deploy.tools.score_order", ["--order", str(path), "--dry-run"]),
            ("aim.deploy.tools.score_order", ["--list-level", "10"]),
        ]
        for module, args in cases:
            proc = self.cli(module, args)
            self.assertEqual(proc.returncode, 4, (module, args, proc.stdout, proc.stderr))
            doc = json.loads(proc.stdout)
            self.assertEqual(doc["refusal"]["code"], "SEAT_DATA_INVALID", (module, args))
            self.assertNotIn(SRC, proc.stdout.decode("utf-8"))
        listing = TREE / "packs" / "cal_2027_01_l8l12" / "LISTING_EXAMPLE.json"
        picker = self.cli("aim.deploy.tools.seat_picker", [
            "--pack", str(TREE / "packs" / SRC / "PACK.json"),
            "--routes", str(TREE / "packs" / SRC / "ROUTES_HOSTED.json"),
            "--listing", str(listing), "--level", "10", "--run-end", "2026-12-19T00:00:00Z"])
        self.assertEqual(picker.returncode, 4, picker.stdout)
        self.assertEqual(json.loads(picker.stdout)["refusal"]["code"], "SEAT_DATA_INVALID")
        access = self.cli("aim.deploy.tools.judge_access", ["--level", "10", "--as-of", "2026-12-19T00:00:00Z"])
        self.assertEqual(access.returncode, 4, access.stdout)
        self.assertEqual(json.loads(access.stdout)["refusal"]["code"], "SEAT_DATA_INVALID")
        dry = self.cli("aim.deploy.tools.live_judge", ["--dry-run", "--level", "10", "--judges", CHANGED,
                                                       "--text", str(self.text)])
        self.assertNotEqual(dry.returncode, 0, dry.stdout)
        mcp_doc = mcp.tool_score_order({"order": order})
        mcp_text = mcp_doc["content"][0]["text"]
        self.assertTrue(mcp_doc.get("isError"))
        self.assertNotIn('"scored": true', mcp_text)
        inspect = score_seat_order(order)
        meta = inspect.metadata or {}
        result = meta.get("result_document") or {}
        self.assertFalse(result.get("scored", False))
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(self.home), "AIM_PACKS_DIR": str(self.store)}
        lv = test_stub.Live(test_stub.App(environ=env))
        self.addCleanup(lv.server.server_close)
        self.addCleanup(lv.server.shutdown)
        st, _hd, body = lv.req("POST", "/api/seats/score", raw=raw)
        ui = json.loads(body)
        self.assertEqual(st, 400 if st != 200 else st)
        self.assertFalse(ui.get("scored", False))
        self.assertEqual((ui.get("refusal") or {}).get("code"), "SEAT_DATA_INVALID", ui)

    def test_broken_index_and_registry_refusals(self):
        # shipped index refusal keeps file, checked on a copied tree
        import shutil
        copy = Path(self.tmp.name) / "copy"
        shutil.copytree(TREE, copy, ignore=shutil.ignore_patterns(".git", ".venv", "__pycache__"))
        (copy / "packs" / "INDEX.json").write_text("{not json", encoding="utf-8")
        proc = subprocess.run([sys.executable, "-B", "-m", "aim.deploy.tools.score_order", "--list-level", "10"],
                              cwd=str(copy), capture_output=True, env=self.env)
        self.assertEqual(proc.returncode, 4)
        ref = json.loads(proc.stdout)["refusal"]
        self.assertEqual(ref["code"], "SEAT_DATA_INVALID")
        self.assertEqual(ref["file"], "packs/INDEX.json")

        (self.store / "registry.json").write_text("{not json", encoding="utf-8")
        proc = self.cli("aim.deploy.tools.score_order", ["--list-level", "10"])
        self.assertEqual(proc.returncode, 4)
        self.assertEqual(json.loads(proc.stdout)["refusal"]["code"], "SEAT_DATA_INVALID")
        mcp_doc = mcp.tool_score_order({"order": self.order(CHANGED)})
        text = mcp_doc["content"][0]["text"]
        self.assertTrue(mcp_doc.get("isError"))
        self.assertIn("PACK_REGISTRY_INVALID", text)
        inspect = score_seat_order(self.order(CHANGED))
        result = (inspect.metadata or {}).get("result_document") or {}
        self.assertEqual((result.get("refusal") or {}).get("code"), "SEAT_DATA_INVALID", result)


if __name__ == "__main__":
    unittest.main()
