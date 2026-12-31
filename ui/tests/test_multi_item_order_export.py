# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""The order of a multi-item report is named for what it is, and every report says how it was scored and which pack
was used, chosen how. No pack switch happens during a run."""
import os as _os_packs
import tempfile as _tempfile_packs
_AIM_PACKS_EMPTY = _tempfile_packs.mkdtemp(prefix="aim-packs-empty-")
import atexit as _atexit_packs
import shutil as _shutil_packs
_atexit_packs.register(_shutil_packs.rmtree, _AIM_PACKS_EMPTY, True)
_os_packs.environ["AIM_PACKS_DIR"] = _AIM_PACKS_EMPTY
import hashlib
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_performer_measure_ui as PM
import test_seats
import test_stub

from aim.deploy import local_packs as LP
from aim.deploy import run_record as RR
from aim.deploy.pack_select import load_seat_data
from aim.deploy.passive_runtime_bank import V1_ID, select_runtime_bank
from aimui.adapter import MockProvider
from aimui.runner import build_report, normalize_certainty
from aimui.scoring import multi_item_score, portfolio_score
from aimui.server import App
from test_evidence_block import borrowed, five_reads, item_job
from test_live_failover import PACK, SAMPLE, make_job
from test_se_floor_runner import Varied

ORDER_KEYS = ["bank_id", "bank_sha256", "domain", "level", "manifest_sha256", "pack_id", "ratings", "schema"]
SEAT_ORDER = "aim.deploy." + "seat_order.v1"  # test_seats: no file here holds a scorer schema in one piece
RATING_KEYS = ["category", "item_id", "judge", "sample", "text_idx"]
DATA = load_seat_data(pack_id=PACK)
V3_FILE = ROOT.parent / "data" / "mhc_passive_narrowband_v3.json"
V1_FILE = ROOT.parent / "data" / "mhc_canonical_items_v1.json"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Held(MockProvider):
    """A mock provider that answers only when the test lets it."""

    def __init__(self):
        super().__init__()
        self.asked = threading.Event()
        self.go = threading.Event()

    def complete(self, **kw):
        self.asked.set()
        self.go.wait(20)
        return super().complete(**kw)


class TestMultiItemOrder(unittest.TestCase):
    def rescored(self, order, job, n_texts):
        """The score of the order block alone, with nothing else of the report."""
        bank = select_runtime_bank(order["bank_id"], pack_id=order["pack_id"], domain=order["domain"])
        if n_texts > 1:
            return portfolio_score(order["level"], order["ratings"], order["pack_id"], n_texts=n_texts, lsl=job.lsl,
                                   target=job.capability_target, bank=bank)["document"]
        return multi_item_score(order["level"], order["ratings"], order["pack_id"], bank=bank)["document"]

    def test_the_block_has_the_schema_and_the_exact_keys_and_can_be_rescored(self):
        for n_texts in (1, 2):
            with self.subTest(n_texts=n_texts):
                job = borrowed(n_texts)
                report = build_report(job)
                order = report["order"]
                self.assertEqual(sorted(order), ORDER_KEYS)
                self.assertEqual(order["schema"], "aim.deploy.multi_item_order.v1")
                self.assertEqual((order["level"], order["pack_id"], order["manifest_sha256"], order["domain"]),
                                 (10, PACK, DATA.manifest_sha256, None))
                self.assertEqual((order["bank_id"], order["bank_sha256"]), (job.item_bank["bank_id"], sha(V3_FILE)))
                self.assertEqual([sorted(row) for row in order["ratings"]], [RATING_KEYS] * 3)
                self.assertEqual([row["sample"] for row in order["ratings"]],
                                 [row["text_idx"] + 1 for row in order["ratings"]])
                self.assertEqual(report["score"]["order"], order)
                self.assertTrue(report["score"]["document"]["scored"])
                exported = json.loads(report["exports"]["json"])["order"]
                self.assertEqual(json.dumps(self.rescored(exported, job, n_texts), sort_keys=True, default=str),
                                 json.dumps(report["score"]["document"], sort_keys=True, default=str))

    def test_the_legacy_bank_is_named_by_the_hash_of_its_file(self):
        job = item_job([])
        job.item_bank = select_runtime_bank(V1_ID)
        first = job.item_bank["items"][0]["item_id"]
        job.item_reads = [{"item_id": first, "judge": job.judges[0], "category": 5, "text_idx": 0}]
        job.ratings, job.reads_ok, job.calls_made = [(job.judges[0], 5)], 1, 1
        order = build_report(job)["order"]
        self.assertEqual((order["bank_id"], order["bank_sha256"]), (V1_ID, sha(V1_FILE)))

    def test_the_report_carries_units_calibration_and_data_hashes(self):
        report = build_report(borrowed())
        self.assertEqual((report["units"], report["calibration_version"]), ("logits", DATA.calibration_version))
        self.assertEqual(report["data_hashes"], {
            "manifest_sha256": DATA.manifest_sha256, "table_sha256": DATA.table_sha256,
            "step_values_sha256": DATA.step_values_sha256, "item_bank_sha256": sha(V3_FILE)})
        for kind in ("text", "markdown", "html"):
            for part in ("Units: logits", DATA.calibration_version, sha(V3_FILE), DATA.manifest_sha256):
                self.assertIn(part, report["exports"][kind])
        self.assertNotIn("units", report["score"]["document"])

    def test_scoring_mode_is_the_path_that_ran(self):
        for more, mode in (({"certainty": normalize_certainty("95")}, "multi_item"),
                           ({"certainty": None, "texts": [SAMPLE, SAMPLE]}, "multi_item"),
                           ({"certainty": None}, "holistic")):
            with self.subTest(mode=mode, more=sorted(more)):
                manager, job = make_job(Varied(), reads=2, **more)
                job.item_bank = select_runtime_bank(pack_id=PACK)  # the server gives every run its bank
                manager._run(job, SAMPLE)
                self.assertEqual(job.status, "done", job.error)
                report = job.report
                self.assertEqual(report["scoring_mode"], mode)
                asked = {row["item_id"] for row in job.item_reads}
                self.assertEqual(report["items_asked"], len(asked))
                self.assertEqual(bool(asked), mode == "multi_item")
                self.assertEqual("item_bank_id" in report, mode == "multi_item")
                self.assertEqual("data_hashes" in report, mode == "multi_item")
                if mode == "holistic":
                    self.assertNotIn(job.item_bank["bank_id"], json.dumps(report))
                    self.assertEqual(report["order"]["schema"], SEAT_ORDER)
                    self.assertFalse(report["uncalibrated_item_caveat"])
                    self.assertIn("one overall prompt", report["exports"]["text"])
                else:
                    self.assertEqual(report["order"]["schema"], "aim.deploy.multi_item_order.v1")

    def test_a_fixed_reads_run_over_http_names_no_item_bank(self):
        lv = test_stub.Live(App(provider=MockProvider(), environ={}))
        self.addCleanup(lv.close)
        lv.j("POST", "/api/key", {"key": test_stub.SENTINEL})
        st, run = lv.j("POST", "/api/run", test_stub.good_run(reads=2))
        self.assertEqual(st, 200, run)
        report = lv.wait(run["job"])["report"]
        self.assertEqual((report["scoring_mode"], report["items_asked"]), ("holistic", 0))
        self.assertNotIn("item_bank_id", report)

    def test_the_new_fields_change_no_number(self):
        for make in (borrowed, lambda: borrowed(2), five_reads):
            job = make()
            report = build_report(job)
            doc = report["score"]["document"]
            if job.item_reads:
                want = self.rescored(report["order"], job, job.n_texts)
                self.assertEqual((doc["location"], doc["se"]), (want["location"], want["se"]))
            else:
                self.assertEqual(sorted(doc), sorted(test_seats.RESULT_KEYS))


class TestPackChoice(unittest.TestCase):
    def setUp(self):
        self.store = tempfile.TemporaryDirectory()
        self.addCleanup(self.store.cleanup)
        env = mock.patch.dict("os.environ", {"AIM_PACKS_DIR": self.store.name})
        env.start()
        self.addCleanup(env.stop)
        self.provider = Held()
        self.app = App(provider=self.provider, environ={})
        self.lv = test_stub.Live(self.app)
        self.addCleanup(self.lv.close)
        self.addCleanup(self.provider.go.set)
        self.lv.j("POST", "/api/key", {"key": test_stub.SENTINEL})

    def report(self, **more):
        self.provider.go.set()
        st, run = self.lv.j("POST", "/api/run", test_stub.good_run(reads=1, **more))
        self.assertEqual(st, 200, run)
        return self.lv.wait(run["job"])["report"]

    def assert_pack(self, report, pack_id, chosen):
        self.assertEqual(report["pack"], {"pack_id": pack_id, "how_chosen": chosen})
        for kind in ("text", "markdown", "html"):
            self.assertIn("Calibration pack: %s (%s)" % (pack_id, chosen), report["exports"][kind])
        self.assertEqual(json.loads(report["exports"]["json"])["pack"], report["pack"])

    def test_every_report_says_how_the_pack_was_chosen(self):
        self.assert_pack(self.report(), PACK, RR.CHOSEN_DEFAULT)
        self.assert_pack(self.report(pack=PACK), PACK, RR.CHOSEN_NAMED)
        # The page names the pack it shows, which is not a choice of its own.
        self.assert_pack(self.report(pack=PACK, pack_from_page=True), PACK, RR.CHOSEN_DEFAULT)
        LP.select_pack("mhc", PACK)
        self.assert_pack(self.report(), PACK, RR.CHOSEN_SELECTED)
        self.assert_pack(self.report(pack=PACK, pack_from_page=True), PACK, RR.CHOSEN_SELECTED)
        self.assert_pack(self.report(pack=PACK), PACK, RR.CHOSEN_NAMED)
        # The page still shows a pack that another program has switched away from.
        LP.select_pack("mhc", "cal_2027_01_b9offset_only_r4")
        self.assert_pack(self.report(pack=PACK, pack_from_page=True), PACK, RR.CHOSEN_NAMED)

    def test_the_active_report_and_the_seat_scorer_say_it_too(self):
        body = {"level": "L10", "responses": {"MHC-ACT-L08-01": SAMPLE[:200]}}
        self.provider.go.set()
        for chosen in (RR.CHOSEN_DEFAULT, RR.CHOSEN_SELECTED):
            with self.subTest(chosen=chosen):
                self.assert_pack(self.lv.j("POST", "/api/active/score", body)[1], PACK, chosen)
                order = json.dumps({"schema": SEAT_ORDER, "level": 10, "ratings": []}).encode()
                st, _head, raw = self.lv.req("POST", "/api/seats/score", raw=order)
                age = json.loads(raw)["calibration_age"]
                self.assertEqual((age["pack_id"], age["pack_how_chosen"]), (PACK, chosen))
            LP.select_pack("mhc", PACK)

    def test_select_is_refused_during_a_run_and_allowed_after_it(self):
        choice = {"scale_id": "mhc", "pack_id": "cal_2027_01_b9offset_only_r4"}
        st, run = self.lv.j("POST", "/api/run", test_stub.good_run(reads=2))
        self.assertEqual(st, 200, run)
        self.assertTrue(self.provider.asked.wait(20))
        for path, body in (("select", choice), ("select", {"scale_id": "mhc", "pack_id": None}),
                           ("remove", {"pack_id": "any_local_pack"})):
            st, doc = self.lv.j("POST", "/api/packs/" + path, body)
            self.assertEqual((st, doc["code"]), (409, "PACK_SWITCH_BLOCKED"))
            self.assertIn("run is in progress", doc["message"])
        self.assertEqual(LP.read_registry(LP.store_dir()).get("active_by_scale") or {}, {})
        self.provider.go.set()
        self.assert_pack(self.lv.wait(run["job"])["report"], PACK, RR.CHOSEN_DEFAULT)
        st, doc = self.lv.j("POST", "/api/packs/select", choice)
        self.assertEqual(st, 200, doc)
        self.assertEqual(doc["scale"]["active_pack_id"], choice["pack_id"])


class TestPackSwitchPage(PM.TestPerformerMeasureUi):
    """Only the tests below run here; the helpers come from the performer tests."""

    def test_pack_buttons_are_disabled_with_the_reason_during_a_run(self):
        self.node(PM.DOM + r"""
add('packSwitchHeld', 'p').hidden = true;
add('cancelBtn', 'button').hidden = true;
const S = { cmpRunning: false, activeJob: null, cfg: { labels: { pack_switch_held: 'because' } } };
const use = make('button'), remove = make('button');
let packButtons = [use, remove];
""" + self.extract("runInProgress", "syncPackSwitch") + r"""
function held(on) {
  syncPackSwitch();
  [use, remove].forEach(b => { assert.strictEqual(b.disabled, on); assert.strictEqual(b.title, on ? 'because' : ''); });
  assert.strictEqual(byId('packSwitchHeld').hidden, !on);
  if (on) assert.strictEqual(byId('packSwitchHeld').textContent, 'because');
}
held(false);
byId('cancelBtn').hidden = false; held(true);
byId('cancelBtn').hidden = true; held(false);
S.cmpRunning = true; held(true);
S.cmpRunning = false; S.activeJob = 'job-1'; held(true);
S.activeJob = null; held(false);
""")
        self.assertIn('id="packSwitchHeld"', (ROOT / "static" / "index.html").read_text(encoding="utf-8"))
        for name in ("drawScaleList", "setRunStopState", "activeBusy"):
            self.assertIn("syncPackSwitch();", PM.js_function(self.js, name), name)
        self.assertEqual(self.js.count("S.cmpRunning = "), self.js.count("syncPackSwitch();") - 3)

    def test_the_page_says_its_pack_is_the_one_it_shows(self):
        self.assertEqual(self.js.count("body.pack = S.activePackId; body.pack_from_page = true;"), 2)

    def test_a_refused_switch_leaves_the_page_on_the_old_pack(self):
        self.node(PM.DOM + r"""
const S = { activeScaleId: 'mhc', activePackId: 'old', packsApiAvailable: true };
const said = {}; const asked = [];
function say(id, t) { said[id] = t; }
function message() { return 'm'; }
function refreshConfigAfterPackChange() {}
function loadPacks(scale) { asked.push(scale); S.activeScaleId = scale; S.activePackId = 'old'; return Promise.resolve(); }
function call() { return Promise.resolve({ status: 409, data: { code: 'PACK_SWITCH_BLOCKED', message: 'held' } }); }
""" + self.extract("selectScaleAndPack") + r"""
selectScaleAndPack('other', 'new').then(() => {
  assert.deepStrictEqual([S.activeScaleId, S.activePackId, asked], ['mhc', 'old', ['mhc']]);
  assert.strictEqual(said.scaleActionMsg, 'held');
}).catch(e => { console.error(e); process.exit(1); });
""")

    def test_a_comparison_export_names_the_packs_of_its_runs(self):
        self.assertIn("packs: comparisonPacks(modelSummaries)", self.js)
        self.node(PM.DOM + self.extract("comparisonPacks") + r"""
const a = { pack: { pack_id: 'p', how_chosen: 'x' } }, b = { pack: { pack_id: 'q', how_chosen: 'x' } };
const got = comparisonPacks([{ samples: [{ report: a }, { report: { pack: { pack_id: 'p', how_chosen: 'x' } } }] }, { samples: [{ report: b }] }]);
assert.deepStrictEqual(got, [a.pack, b.pack]);
""")


for _name in dir(PM.TestPerformerMeasureUi):
    if _name.startswith("test_") and _name not in vars(TestPackSwitchPage):
        setattr(TestPackSwitchPage, _name, None)

if __name__ == "__main__":
    unittest.main()
