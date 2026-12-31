# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""The report names every read that is not in the score, the disabled judges, the failovers and the borrowed seats."""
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
import unittest.mock
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_performer_measure_ui as PM

from aim.deploy.pack_select import load_seat_data
from aim.deploy.passive_runtime_bank import nearest_seat, select_runtime_bank
from aimui import runner
from aimui.adapter import MockProvider, ProviderError
from aimui.panel import scored_seatable_identities
from aimui.runner import Job, build_report
from test_live_failover import FIRST, PACK, SAMPLE, make_job
from test_se_floor_runner import Varied

DATA = load_seat_data(pack_id=PACK)
AT_L10 = sorted(scored_seatable_identities(10, PACK))[:2]
NOT_AT_L10 = sorted({i for i, lv in DATA.seats if lv == 11} - {i for i, lv in DATA.seats if lv == 10})[0]
BANK = select_runtime_bank(pack_id=PACK)


def hand_job(**more):
    return Job("job-e", "L10", AT_L10[0], 5, None, 5, False, judges=AT_L10 + [NOT_AT_L10], live=True,
               pack_id=PACK, **more)


def five_reads(**more):
    """Five usable reads. The seat scorer has a seat at L10 for the judges of three of them."""
    job = hand_job(**more)
    job.ratings = [(AT_L10[0], 5), (AT_L10[1], 6), (NOT_AT_L10, 2), (AT_L10[0], 4), (NOT_AT_L10, 3)]
    job.reads_ok = job.calls_made = 5
    return job


def item_job(rows, n_texts=1):
    """A multi-item run with one (judge, category, item id, sample) per usable read."""
    job = hand_job(texts=[SAMPLE] * n_texts)
    job.item_bank = BANK
    for judge, category, item_id, text_idx in rows:
        job.ratings.append((judge, category))
        job.item_reads.append({"item_id": item_id, "judge": judge, "category": category, "text_idx": text_idx,
                               "bank_id": BANK["bank_id"]})
    job.reads_ok = job.calls_made = len(rows)
    return job


def borrowed(n_texts=1):
    items = [row["item_id"] for row in BANK["items"][:3]]
    return item_job([(judge, category, item, k % n_texts) for k, (judge, category, item) in
                     enumerate(zip(AT_L10 + [NOT_AT_L10], (5, 4, 6), items))], n_texts)


class TestEvidence(unittest.TestCase):
    def assert_adds_up(self, evidence):
        self.assertEqual(evidence["reads_attempted"], evidence["reads_scored"] + len(evidence["excluded"]))
        self.assertEqual(evidence["reads_attempted"], evidence["reads_usable"] + evidence["reads_failed"])
        for row in evidence["excluded"]:
            self.assertEqual(sorted(row), ["item", "judge", "reason", "step"])
            self.assertTrue(row["reason"])

    def assert_exported(self, report, *sentences):
        exports = report["exports"]
        for kind in ("text", "markdown", "html"):
            for sentence in sentences:
                self.assertIn(sentence, exports[kind], kind)
        self.assertEqual(json.loads(exports["json"])["evidence"], report["evidence"])

    def test_reads_left_out_of_the_score_are_listed_with_reasons(self):
        report = build_report(five_reads())
        evidence = report["evidence"]
        self.assertEqual((evidence["reads_attempted"], evidence["reads_usable"], evidence["reads_scored"]), (5, 5, 3))
        self.assertEqual(evidence["reads_scored"], report["score"]["document"]["n_ratings"])
        self.assertEqual([(row["step"], row["judge"]) for row in evidence["excluded"]],
                         [(3, NOT_AT_L10), (5, NOT_AT_L10)])
        self.assertTrue(all("no seat that can be scored at L10" in row["reason"] for row in evidence["excluded"]))
        self.assert_adds_up(evidence)
        self.assertEqual(sorted(row["judge"] for row in evidence["seats_used"]), AT_L10)
        self.assertFalse(any(row["substituted"] for row in evidence["seats_used"]))
        self.assertAlmostEqual(sum(row["weight"] for row in evidence["seats_used"]), 1.0)
        self.assert_exported(report, "5 attempted, 5 usable, 3 used in the score, 2 left out",
                             "Read 5, judge %s: left out" % NOT_AT_L10)

    def test_disabled_judges_are_in_the_saved_report(self):
        manager, job = make_job(Varied(), reads=3, disabled_judges={FIRST})
        manager._run(job, SAMPLE)
        self.assertEqual(job.report["evidence"]["disabled_judges"], [FIRST])
        self.assert_exported(job.report, "Judges turned off for this run: " + FIRST)

    def test_a_borrowed_seat_is_named(self):
        report = build_report(borrowed())
        evidence = report["evidence"]
        self.assertEqual(nearest_seat(DATA, NOT_AT_L10, 10).level, 11)
        rows = {row["judge"]: row for row in evidence["seats_used"]}
        doc = report["score"]["document"]
        self.assertEqual(rows[NOT_AT_L10], {"judge": NOT_AT_L10, "seat_level": 11, "scoring_level": 10,
                                            "substituted": True, "weight": doc["weights"][2]})
        self.assertEqual([rows[judge]["substituted"] for judge in AT_L10], [False, False])
        self.assertEqual(evidence["reads_scored"], doc["n_reads"])
        self.assertEqual(evidence["excluded"], [])
        self.assert_adds_up(evidence)
        self.assert_exported(report, "Judge %s: seat from L11 used at L10" % NOT_AT_L10)

    def test_a_portfolio_names_its_borrowed_seat_and_states_no_weight(self):
        report = build_report(borrowed(n_texts=2))
        self.assertTrue(report["score"]["document"]["scored"])
        rows = {row["judge"]: row for row in report["evidence"]["seats_used"]}
        self.assertTrue(rows[NOT_AT_L10]["substituted"])
        self.assertIsNone(rows[NOT_AT_L10]["weight"])
        self.assert_exported(report, "seat from L11 used at L10")

    def test_reads_the_multi_item_scorer_skips_are_listed(self):
        items = [row["item_id"] for row in BANK["items"][:2]]
        job = item_job([(AT_L10[0], 5, items[0], 0), ("no-such-judge", 5, items[0], 0),
                        (AT_L10[1], 4, items[1], 0), (AT_L10[1], 4, None, 0)])
        report = build_report(job)
        evidence = report["evidence"]
        self.assertEqual(evidence["reads_scored"], report["score"]["document"]["n_reads"])
        self.assertEqual([(row["step"], row["item"]) for row in evidence["excluded"]],
                         [(2, items[0]), (4, None)])
        self.assertIn("no seat in this calibration pack", evidence["excluded"][0]["reason"])
        self.assertIn("the read has no item", evidence["excluded"][1]["reason"])
        self.assertAlmostEqual(sum(row["weight"] for row in evidence["seats_used"]), 1.0)
        self.assert_adds_up(evidence)

    def test_failover_is_listed_in_order_with_the_judge_that_was_called_next(self):
        class TwoDown(Varied):
            def complete(self, **kw):
                reply = Varied.complete(self, **kw)
                if len(self.calls) <= 2:
                    raise ProviderError("down", code=("HTTP_503", "HTTP_500")[len(self.calls) - 1])
                return reply
        provider = TwoDown()
        manager, job = make_job(provider, reads=4)
        manager._run(job, SAMPLE)
        evidence = job.report["evidence"]
        calls = provider.calls
        self.assertEqual(evidence["failover"], [
            {"judge": calls[0], "reason": "HTTP 503", "next_judge": calls[1]},
            {"judge": calls[1], "reason": "HTTP 500", "next_judge": calls[2]}])
        self.assertEqual(evidence["reads_failed"], 2)
        self.assertEqual(evidence["reads_attempted"], job.calls_made)
        self.assertEqual(evidence["reads_scored"], job.report["score"]["document"]["n_reads"])
        self.assertIn({"step": 1, "judge": calls[0], "item": job.iterations[0]["item_id"],
                       "reason": "the judge call failed (HTTP 503)"}, evidence["excluded"])
        self.assert_adds_up(evidence)
        self.assert_exported(job.report, "Judge %s failed (HTTP 503). Next judge called: %s." % (calls[0], calls[1]))

    def test_a_score_with_no_location_used_no_read(self):
        items = [row["item_id"] for row in BANK["items"][:3]]
        report = build_report(item_job([(judge, 8, item, 0) for judge, item in zip(AT_L10 + AT_L10[:1], items)]))
        self.assertFalse(report["score"]["document"]["scored"])
        evidence = report["evidence"]
        self.assertEqual((evidence["reads_scored"], evidence["seats_used"]), (0, []))
        self.assertTrue(all("no location (OUT_OF_GRID)" in row["reason"] for row in evidence["excluded"]))
        self.assert_adds_up(evidence)

    def test_a_mock_run_has_the_block_and_no_seats(self):
        job = Job("job-m", "L10", "a-judge", 5, None, 2, False, judges=["a-judge"], live=False, pack_id=PACK)
        job.provider = MockProvider()
        job.categories, job.ratings = [4, 6], [("a-judge", 4), ("a-judge", 6)]
        job.reads_ok = job.calls_made = 2
        evidence = build_report(job)["evidence"]
        self.assertEqual((evidence["reads_attempted"], evidence["reads_scored"]), (2, 2))
        self.assertEqual((evidence["excluded"], evidence["seats_used"], evidence["failover"]), ([], [], []))

    def test_the_block_leaves_the_scorer_document_alone(self):
        for make in (five_reads, borrowed, lambda: borrowed(n_texts=2)):
            with_block = build_report(make())
            with unittest.mock.patch.object(runner, "evidence_block", return_value={}):
                without = build_report(make())
            self.assertTrue(with_block["evidence"])
            for key in ("score", "order"):
                self.assertEqual(json.dumps(with_block[key]), json.dumps(without[key]))
            self.assertNotIn("evidence", with_block["score"])
            self.assertNotIn("evidence", with_block["score"]["document"])


class TestEvidencePage(PM.TestPerformerMeasureUi):
    """Only the tests below run here; the helpers come from the performer tests."""

    def test_the_page_shows_the_same_sentences(self):
        self.assertIn("renderEvidence(root, r);", PM.js_function(self.js, "drawReport"))
        self.assertIn("renderEvidence(drawer, rep);", PM.js_function(self.js, "drawCompareResults"))
        evidence = {"plain": build_report(five_reads())["evidence"], "borrowed": build_report(borrowed())["evidence"]}
        self.node(PM.DOM + "const E = " + json.dumps(evidence) + ";\n" + self.extract("line", "renderEvidence") + r"""
const old = make('div');
renderEvidence(old, {}); renderEvidence(old, null);
assert.strictEqual(old.children.length, 0);
Object.keys(E).forEach(key => {
  const box = make('div');
  renderEvidence(box, { evidence: E[key] });
  const det = box.children[0];
  assert.strictEqual(det.open, true);
  assert.deepStrictEqual(det.children.slice(1).map(n => n.textContent), E[key].block_lines);
});
const quiet = make('div');
renderEvidence(quiet, { evidence: { block_lines: ['a'], excluded: [], seats_used: [], disabled_judges: [], failover: [] } });
assert.ok(!quiet.children[0].open);
""")


for _name in dir(PM.TestPerformerMeasureUi):
    if _name.startswith("test_") and _name not in vars(TestEvidencePage):
        setattr(TestEvidencePage, _name, None)

if __name__ == "__main__":
    unittest.main()
