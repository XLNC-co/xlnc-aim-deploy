# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline tests for disabling and re-enabling calibrated judge-panel models."""
import os as _os_packs
import tempfile as _tempfile_packs
_AIM_PACKS_EMPTY = _tempfile_packs.mkdtemp(prefix="aim-packs-empty-")
import atexit as _atexit_packs
import shutil as _shutil_packs
_atexit_packs.register(_shutil_packs.rmtree, _AIM_PACKS_EMPTY, True)
_os_packs.environ["AIM_PACKS_DIR"] = _AIM_PACKS_EMPTY
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TREE = ROOT.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(TREE))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_stub  # noqa: E402
from aimui.adapter import VeniceProvider  # noqa: E402
from aimui.keystore import KeyHolder  # noqa: E402
from aimui.panel import (  # noqa: E402
    fallback_pool, normalize_disabled_judges, resolve_calibrated_panel, without_disabled,
)
from aimui.runner import Job, JobManager  # noqa: E402
from aimui.server import App  # noqa: E402
from test_live_failover import FAKE_KEY, FIRST, PACK, SAMPLE, Keys, Scripted, make_job  # noqa: E402

APP_JS = ROOT / "static" / "app.js"
INDEX_HTML = ROOT / "static" / "index.html"
STYLES = ROOT / "static" / "styles.css"


def _panel_ids(level=10):
    return [row["identity"] for row in resolve_calibrated_panel(level, PACK)]


class TestDisableHelpers(unittest.TestCase):
    def test_normalize_and_filter(self):
        self.assertEqual(normalize_disabled_judges(None), frozenset())
        self.assertEqual(normalize_disabled_judges(["a", "b", "a"]), frozenset({"a", "b"}))
        with self.assertRaises(ValueError):
            normalize_disabled_judges("a")
        with self.assertRaises(ValueError):
            normalize_disabled_judges([""])
        with self.assertRaises(ValueError):
            normalize_disabled_judges([" a"])
        self.assertEqual(without_disabled(["a", "b", "c"], {"b"}), ["a", "c"])

    def test_fallback_pool_skips_disabled_before_rank(self):
        ids = _panel_ids()
        self.assertGreaterEqual(len(ids), 2)
        pool = fallback_pool(10, already=[], pack_id=PACK, disabled={ids[0]})
        got = [row["identity"] for row in pool]
        self.assertNotIn(ids[0], got)
        self.assertTrue(got)


class TestDisableRuntime(unittest.TestCase):
    def test_disabled_judge_is_never_called_and_failover_skips_it(self):
        ids = _panel_ids()
        disabled = ids[0]
        provider = Scripted()
        manager, job = make_job(provider, reads=3, disabled_judges={disabled})
        manager._run(job, SAMPLE)
        self.assertEqual(job.status, "done", job.snapshot())
        self.assertNotIn(disabled, provider.calls)
        self.assertTrue(provider.calls)
        self.assertEqual(job.snapshot()["disabled_judges"], [disabled])
        queryable = [row["identity"] for row in manager._queryable_at(job, 10)]
        self.assertNotIn(disabled, queryable)

    def test_failover_does_not_promote_a_disabled_judge(self):
        ids = _panel_ids()
        first, second = ids[0], ids[1]
        provider = Scripted(fail=RuntimeError("down"))
        manager, job = make_job(provider, reads=2, disabled_judges={second})
        manager._run(job, SAMPLE)
        self.assertEqual(job.status, "done", job.snapshot())
        self.assertEqual(provider.calls[0], first)
        self.assertNotIn(second, provider.calls)
        self.assertGreater(job.reads_ok, 0)

    def test_one_read_refuses_to_call_a_disabled_judge(self):
        provider = Scripted()
        manager, job = make_job(provider, reads=1, disabled_judges={FIRST})
        outcome, _dollars, err = manager._one_read(job, FIRST, SAMPLE, 0, 0.0)
        self.assertEqual(outcome, "failed")
        self.assertIn("disabled judge", err)
        self.assertEqual(provider.calls, [])

    def test_all_queryable_disabled_leaves_no_pick(self):
        ids = _panel_ids()
        provider = Scripted()
        manager = JobManager(provider, Keys(), lambda value: str(value).replace(FAKE_KEY, "[redacted]"))
        probe = Job("job-probe", "L10", ids[0], len(SAMPLE), None, 1, False, judges=ids, live=True,
                    panel=resolve_calibrated_panel(10, PACK), auto_pool=True, pack_id=PACK, texts=[SAMPLE])
        blocked = set()
        for level in (8, 9, 10, 11, 12):
            blocked.update(row["identity"] for row in manager._queryable_at(probe, level))
        self.assertTrue(blocked)
        job = Job("job-x", "L10", ids[0], len(SAMPLE), None, 1, False, judges=ids, live=True,
                  panel=resolve_calibrated_panel(10, PACK), auto_pool=True, pack_id=PACK,
                  disabled_judges=blocked, texts=[SAMPLE])
        self.assertEqual(manager._queryable_at(job, 10), [])
        ident, _meta = manager._mode_a_pick(job, set())
        self.assertIsNone(ident)


class TestDisableApi(unittest.TestCase):
    def live_app(self, transport):
        holder = KeyHolder(environ={})
        holder.set_session_key(FAKE_KEY)
        app = App(provider=VeniceProvider(transport=transport), keyholder=holder, environ={})
        lv = test_stub.Live(app)
        self.addCleanup(lv.close)
        return lv

    def test_live_run_excludes_disabled_and_records_them(self):
        ids = _panel_ids()
        disabled = ids[0]
        seen = []

        def transport(url, headers, body, timeout):
            doc = json.loads(body.decode("utf-8"))
            seen.append(doc["model"])
            payload = {"model": doc["model"], "choices": [{"message": {"content": "STAGE: 10"}}]}
            return 200, json.dumps(payload).encode("utf-8"), {}

        lv = self.live_app(transport)
        st, run = lv.j("POST", "/api/run", {
            "level": "L10", "text": SAMPLE, "reads": 2, "pack": PACK,
            "disabled_judges": [disabled],
        })
        self.assertEqual(st, 200, run)
        snap = lv.wait(run["job"])
        self.assertEqual(snap["status"], "done", snap)
        self.assertEqual(snap["disabled_judges"], [disabled])
        called = [row.get("judge") for row in snap.get("iterations") or []]
        self.assertNotIn(disabled, called)
        self.assertTrue(called)

    def test_disabling_every_panel_judge_is_refused(self):
        ids = _panel_ids()
        lv = self.live_app(lambda *a, **k: (_ for _ in ()).throw(AssertionError("no call")))
        st, err = lv.j("POST", "/api/run", {
            "level": "L10", "text": SAMPLE, "reads": 1, "pack": PACK,
            "judges": ids, "disabled_judges": ids,
        })
        self.assertEqual(st, 400)
        self.assertEqual(err["error"]["code"], "PANEL_NO_ACTIVE_JUDGES")
        self.assertIn("Re-enable", err["error"]["message"])

    def test_invalid_disabled_list_is_refused(self):
        lv = self.live_app(lambda *a, **k: (_ for _ in ()).throw(AssertionError("no call")))
        st, err = lv.j("POST", "/api/run", {
            "level": "L10", "text": SAMPLE, "reads": 1, "pack": PACK,
            "disabled_judges": "not-a-list",
        })
        self.assertEqual(st, 400)
        self.assertEqual(err["error"]["code"], "DISABLED_JUDGES_INVALID")

    def test_mock_run_honors_disabled_judges(self):
        app = App(environ={})
        lv = test_stub.Live(app)
        self.addCleanup(lv.close)
        st, _cfg = lv.j("POST", "/api/key", {"key": "".join(["made", "_up_key_", "not_real"])})
        self.assertEqual(st, 200)
        judges = ["mistral-small-3-2-24b-instruct", "z-ai-glm-5-3-flash"]
        st, run = lv.j("POST", "/api/run", test_stub.good_run(
            judges=judges, disabled_judges=["mistral-small-3-2-24b-instruct"], reads=2,
        ))
        self.assertEqual(st, 200, run)
        snap = lv.wait(run["job"])
        self.assertEqual(snap["status"], "done", snap)
        called = [row.get("judge") for row in snap.get("iterations") or []]
        self.assertNotIn("mistral-small-3-2-24b-instruct", called)
        self.assertTrue(called)


class TestDisableUiSource(unittest.TestCase):
    def test_panel_has_switches_reset_and_safeguards(self):
        html = INDEX_HTML.read_text(encoding="utf-8")
        js = APP_JS.read_text(encoding="utf-8")
        css = STYLES.read_text(encoding="utf-8")
        self.assertIn('id="panelCoverage"', html)
        self.assertIn('id="panelReenableAll"', html)
        self.assertIn('id="panelDisableWarn"', html)
        self.assertIn("Re-enable all judges", html)
        self.assertIn("never called", html)
        self.assertNotIn("planned for a future release", html)
        self.assertIn("disabledJudges", js)
        self.assertIn("disabled_judges", js)
        self.assertIn('role", "switch"', js)
        self.assertIn("panelReenableAll", js)
        self.assertIn("PANEL_NO_ACTIVE_JUDGES", (ROOT / "aimui" / "labels.py").read_text(encoding="utf-8"))
        self.assertIn(".judge-card.is-disabled", css)
        self.assertIn(".judge-enable-switch", css)
        self.assertIn(".panel-disable-warn.is-blocking", css)
        self.assertNotIn("localStorage", js)
        self.assertNotIn("innerHTML", js)


if __name__ == "__main__":
    unittest.main()
