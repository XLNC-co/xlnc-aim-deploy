# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Tests of verify_record on a multi-item order (aim.deploy.multi_item_order.v1) scored by the product. Offline."""
from __future__ import annotations

import copy
import hashlib
import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))
sys.path.insert(0, str(TREE / "tests"))
sys.path.insert(0, str(TREE / "ui"))

from aim.deploy import calibration_age as CA  # noqa: E402
from aim.deploy import run_record as RR  # noqa: E402
from aim.deploy.pack_select import load_seat_data  # noqa: E402
from aim.deploy.passive_runtime_bank import V1_ID, V3_ID, select_runtime_bank  # noqa: E402
from aim.deploy.tools import verify_record  # noqa: E402
from aimui.scoring import multi_item_score, portfolio_score  # noqa: E402
from pack_fixtures import SRC  # noqa: E402
from test_run_record import RecordCase  # noqa: E402

SCHEMA = "aim.deploy.multi_item_order.v1"
FILES = {V1_ID: "data/mhc_canonical_items_v1.json", V3_ID: "data/mhc_passive_narrowband_v3.json"}
CATEGORIES = (3, 4, 5, 4, 6)


def whole_numbers_as_ints(value):
    """The JSON a browser writes: 1.0 becomes 1."""
    if isinstance(value, dict):
        return {k: whole_numbers_as_ints(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [whole_numbers_as_ints(v) for v in value]
    return int(value) if isinstance(value, float) and value.is_integer() else value


class MultiItemCase(RecordCase):
    def export(self, n_texts=1, bank_id=V3_ID, domain=None, level=10, reads=6, **limits):
        """The parts of a report export that hold the order and the result, scored by the product's own function."""
        data = load_seat_data(pack_id=SRC)
        bank = select_runtime_bank(bank_id, pack_id=SRC, domain=domain)
        judges = sorted({name for name, lv in data.seats if lv == level})[:3]
        rows = [{"item_id": bank["items"][k // 3]["item_id"], "judge": judges[k % 3],
                 "category": CATEGORIES[(k + t) % len(CATEGORIES)], "text_idx": t}
                for t in range(n_texts) for k in range(reads)]
        if n_texts > 1:
            scored = portfolio_score(level, rows, SRC, n_texts=n_texts, bank=bank, **limits)
        else:
            scored = multi_item_score(level, rows, SRC, bank=bank)
        document = scored["document"]
        self.assertTrue(document["scored"])
        order = {"schema": SCHEMA, "level": level, "pack_id": SRC, "manifest_sha256": data.manifest_sha256,
                 "bank_id": bank_id, "bank_sha256": hashlib.sha256((TREE / FILES[bank_id]).read_bytes()).hexdigest(),
                 "domain": domain,
                 "ratings": [{"judge": r["judge"], "item_id": r["item_id"], "category": r["category"],
                              "text_idx": r["text_idx"], "sample": r["text_idx"] + 1} for r in rows]}
        report = {"ratings_source": "live", "pack_id": SRC, "order": order,
                  "score": {"state": scored["state"], "document": document, "order": copy.deepcopy(order),
                            "location": document["location"], "standard_error": document["se"]}}
        if n_texts > 1:
            report["portfolio"] = {k: document[k] for k in ("n_texts", "theta_hat", "ci_95", "capability", "per_text")}
        return json.loads(json.dumps(report))

    def verify(self, document):
        path = self.write("export.json", document)
        out = io.StringIO()
        with redirect_stdout(out):
            status = verify_record.main([path])
        return status, out.getvalue()


class VerifyMultiItemTests(MultiItemCase):
    def test_an_export_scored_by_the_product_matches(self):
        for name, export in (
                ("one text", self.export()), ("older bank", self.export(bank_id=V1_ID)),
                ("domain", self.export(domain="banking_model_risk")), ("L12", self.export(level=12)),
                ("portfolio", self.export(3)), ("older bank portfolio", self.export(2, V1_ID)),
                ("limits", self.export(3, lsl=-1.5, target=0.25)), ("limit only", self.export(3, lsl=-1.5))):
            with self.subTest(name):
                status, out = self.verify(export)
                self.assertEqual((status, out[:7]), (0, "MATCH: "), out)
                self.assertEqual(self.verify(whole_numbers_as_ints(export))[0], 0)

    def test_an_edited_rating_or_result_is_a_mismatch(self):
        def rating(e):
            for order in (e["order"], e["score"]["order"]):
                order["ratings"][0]["category"] = 7

        def location(e):
            e["score"]["document"]["location"] += 0.01

        def shown_location(e):
            e["score"]["location"] += 0.01

        def one_order(e):
            e["score"]["order"]["ratings"][0]["category"] = 7

        def extra(e):
            e["score"]["document"]["certified"] = True

        def shown_pack(e):
            e["pack_id"] = "another_pack"
        for n_texts in (1, 3):
            for change in (rating, location, shown_location, one_order, extra, shown_pack):
                export = self.export(n_texts)
                change(export)
                status, out = self.verify(export)
                self.assertEqual((status, out[:10]), (1, "MISMATCH: "), (n_texts, change.__name__, out))
        export = self.export(3)
        export["portfolio"]["theta_hat"] += 0.01
        self.assertEqual(self.verify(export)[0], 1)

    def changed_order(self, **change):
        export = self.export()
        for order in (export["order"], export["score"]["order"]):
            order.update(change)
        return export

    def test_what_cannot_be_checked(self):
        no_result = self.export()
        del no_result["score"]
        ratings = self.export()["order"]["ratings"]
        far = [dict(ratings[0], text_idx=10 ** 9)] + ratings[1:]
        for words, document in (
                ("holds no result", no_result),
                ("holds no result", self.export()["order"]),
                ("not installed here", self.changed_order(pack_id="gone_r1")),
                ("its manifest sha256 differs", self.changed_order(manifest_sha256="0" * 64)),
                ("its sha256 differs", self.changed_order(bank_sha256="0" * 64)),
                ("item bank", self.changed_order(bank_id="unknown_bank")),
                ("item bank", self.changed_order(domain="unknown_domain")),
                ("readable multi-item order: ", self.changed_order(note="x")),
                ("readable multi-item order: ", self.changed_order(ratings=[{"judge": "x"}])),
                ("readable multi-item order: ", self.changed_order(level="10")),
                ("text_idx", self.changed_order(ratings=far))):
            with self.subTest(words):
                status, out = self.verify(document)
                self.assertEqual((status, out[:14]), (2, "CANNOT CHECK: "), out)
                self.assertIn(words, out)

    def test_a_run_record_keeps_a_multi_item_order_and_matches(self):
        for n_texts in (1, 3):
            export = self.export(n_texts)
            record = RR.build_record(order=export["order"], result=export["score"]["document"],
                                     data=load_seat_data(pack_id=SRC), pack_id=SRC, ratings_source="live",
                                     inputs=[], started=CA.utc_now())
            self.assertEqual((record["order"], record["level"], record["level_source"]),
                             (export["order"], 10, "named by caller"))
            self.assertEqual((record["ratings_are"], record["ratings_are_declared"]), (None, False))
            status, out = self.verify(record)
            self.assertEqual((status, out[:7]), (0, "MATCH: "), out)
            record["result"]["location"] += 0.01
            self.assertEqual(self.verify(record)[0], 1)
            record["record_sha256"] = RR.record_digest(record)
            status, out = self.verify(record)
            self.assertEqual(status, 1)
            self.assertIn("result.location", out)

    def test_answers_are_not_verdicts(self):
        for document in (self.export(), self.export(3)):
            out = self.verify(document)[1].lower()
            self.assertTrue(out.startswith("match: "), out)
            for word in ("certified", "validated", "credential", "level claim"):
                self.assertNotIn(word, out)

    def test_score_order_refuses_it_and_names_the_command_that_checks_it(self):
        point = "check a multi-item order with python3 -B -m aim.deploy.tools.verify_record"
        path = self.write("order.json", self.export()["order"])
        status, out, _err = self.cli("--order", path, "--format", "text")
        self.assertEqual(status, 3)
        self.assertTrue(out.startswith(b"ORDER_MALFORMED: "), out)
        remedy = out.decode().splitlines()[-1]
        self.assertTrue(remedy.startswith("What to do: "), remedy)
        self.assertIn(point, remedy)
        for args in ((), ("--dry-run",)):
            status, out, _err = self.cli("--order", path, *args)
            self.assertEqual((status, json.loads(out)["refusal"]["code"]), (3, "ORDER_MALFORMED"))
            self.assertIn(point, json.loads(out)["refusal"]["remedy"])
        other = self.cli("--order", self.write("bad.json", {"schema": "x", "level": 10, "ratings": []}))
        self.assertNotIn(b"multi-item", other[1])


del MultiItemCase, RecordCase
if __name__ == "__main__":
    unittest.main()
