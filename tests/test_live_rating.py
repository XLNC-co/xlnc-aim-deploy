# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline tests of parsers, category mapping, surfaces, and order documents."""
import json
import unittest

from aim.deploy.live.rating import (
    DEFAULT_SURFACES,
    SURFACE_CHAT,
    SURFACE_DECISIONS,
    build_order,
    dumps_order,
    load_surfaces,
    order_to_category,
    parse_chat_category,
    parse_decision_category,
    parse_decision_order,
    parse_stage_order,
    classify_unusable_reply,
    extract_labeled_order,
    surface_for,
)


class TestParsersAndMapping(unittest.TestCase):
    def test_stage_line_and_half_steps(self):
        self.assertEqual(parse_stage_order("notes\nSTAGE: 10\n"), 10.0)
        self.assertIsNone(parse_stage_order("notes\nSTAGE: 10\nmore"))
        self.assertEqual(parse_stage_order("STAGE: 5.5"), 5.5)
        self.assertIsNone(parse_stage_order("no stage here"))
        self.assertIsNone(parse_stage_order("STAGE: 4"))
        self.assertEqual(parse_chat_category("STAGE: 5"), 0)
        self.assertEqual(parse_chat_category("STAGE: 13"), 8)
        self.assertEqual(parse_chat_category("STAGE: 10"), 5)
        self.assertEqual(order_to_category(5.5), 1)
        self.assertEqual(order_to_category(12.5), 8)

    def test_labeled_order_variants_map_for_every_judge_reply(self):
        labeled = (
            "STAGE: 12",
            "STAGE: L12",
            "STAGE: Order 12",
            "**STAGE:** L12",
            "stage: 12",
            "`STAGE:` 12",
            "*STAGE*: 12",
            "**STAGE:** **12**",
            "STAGE:L12",
        )
        for reply in labeled:
            self.assertEqual(parse_stage_order(reply), 12.0, reply)
            self.assertEqual(parse_chat_category(reply), 7, reply)
            self.assertEqual(parse_decision_order(reply), 12.0, reply)
        self.assertEqual(parse_stage_order("STAGE: 5.5"), 5.5)

    def test_labels_other_than_stage_are_read_on_the_decisions_surface_only(self):
        for reply in ("MHC order 12", "MHC stage: 12", "Order 12"):
            self.assertIsNone(parse_stage_order(reply), reply)
            self.assertIsNone(parse_chat_category(reply), reply)
            self.assertEqual(parse_decision_order(reply), 12.0, reply)
        self.assertIsNone(parse_stage_order("MHC Order 12.5"))
        self.assertEqual(parse_decision_order("MHC Order 12.5"), 12.5)

    def test_each_decision_choice_is_read_and_only_as_the_whole_choice(self):
        from aim.deploy.live.mhc_prompt import DECISION_CHOICE_LABELS, HALF_STEP_ORDERS
        self.assertEqual(len(DECISION_CHOICE_LABELS), 17)
        for label, order in zip(DECISION_CHOICE_LABELS, HALF_STEP_ORDERS):
            self.assertEqual(parse_decision_order(label), float(order), label)
            self.assertEqual(parse_decision_category(label), order_to_category(float(order)), label)
        for choice in ("MHC order 7-8", "MHC order 8 or 12", "MHC order 10.25", "steps in order 5 times",
                       "MHC order 8, not MHC order 12", "notes\nMHC order 12\nmore"):
            self.assertIsNone(parse_decision_order(choice), choice)
            self.assertIsNone(parse_decision_category(choice), choice)
            self.assertEqual(classify_unusable_reply(choice), "UNPARSEABLE", choice)

    def test_bare_unlabeled_integers_are_rejected(self):
        for reply in ("7", "12", "bare 7 in prose", "the score is 12", "category 7"):
            self.assertIsNone(parse_stage_order(reply), reply)
            self.assertIsNone(extract_labeled_order(reply), reply)
            self.assertEqual(classify_unusable_reply(reply), "UNPARSEABLE", reply)
        self.assertEqual(parse_decision_order("7"), 7.0)
        self.assertIsNone(parse_decision_order("4"))

    def test_off_scale_only_for_labeled_orders_outside_5_to_13(self):
        for reply in ("STAGE: 4", "STAGE: 14", "STAGE: L3", "MHC order 14", "Order 4"):
            self.assertIsNone(parse_stage_order(reply), reply)
            self.assertEqual(classify_unusable_reply(reply), "OFF_SCALE", reply)
        for reply in ("Rating: 9", "score: -2", "the model scored 12 points", "whole number 9 in prose"):
            self.assertEqual(classify_unusable_reply(reply), "UNPARSEABLE", reply)
        self.assertEqual(classify_unusable_reply("NS"), "UNPARSEABLE")
        self.assertEqual(classify_unusable_reply("STAGE: 10"), "UNPARSEABLE")

    def test_decision_choice_and_selected_shape(self):
        self.assertEqual(parse_decision_order("MHC order 10"), 10.0)
        self.assertEqual(parse_decision_order("MHC order 7.5"), 7.5)
        self.assertEqual(parse_decision_category("MHC order 5"), 0)
        self.assertEqual(parse_decision_category("MHC order 13"), 8)
        self.assertEqual(parse_decision_category("MHC order 9"), 4)
        self.assertIsNone(parse_decision_category("none"))

    def test_default_surface_routes_clef_api_to_decisions(self):
        surfaces = load_surfaces()
        self.assertEqual(surfaces["clef-api"], SURFACE_DECISIONS)
        self.assertEqual(surface_for("clef-api", surfaces), SURFACE_DECISIONS)
        self.assertEqual(surface_for("example-judge-1", surfaces), SURFACE_CHAT)
        self.assertEqual(DEFAULT_SURFACES, {"clef-api": "venice_decisions"})

    def test_r5_default_pack_routes_clef_api_and_gemma_live_surfaces(self):
        from aim.deploy import seat_data as sd
        from aim.deploy.live.rating import load_pack_manifest, load_routes, rate_one
        from aim.deploy.live.venice import CHAT_URL, DECISIONS_URL

        data = sd.load_seat_data()
        self.assertEqual(data.pack_id, "cal_2027_01_b9offset_only_r5")
        pack_id, manifest, index = load_pack_manifest()
        self.assertEqual(pack_id, "cal_2027_01_b9offset_only_r5")
        self.assertEqual(index["default"], pack_id)
        routes = load_routes(manifest)
        self.assertEqual(routes["clef-api"]["model_id"], "clef-api")
        self.assertEqual(routes["google-gemma-4-31b-it"]["model_id"], "google-gemma-4-31b-it")
        self.assertIn("clef-api", {s.identity for s in data.seats.values()})
        self.assertIn("google-gemma-4-31b-it", {s.identity for s in data.seats.values()})

        seen = []

        def transport(url, headers, body, timeout):
            seen.append(url)
            doc = json.loads(body.decode("utf-8"))
            if url == DECISIONS_URL:
                payload = {"model": doc["model"], "answers": {"q1": {"choice": "MHC order 10"}}}
            else:
                payload = {"model": doc["model"], "choices": [{"message": {"content": "STAGE: 10"}}]}
            return 200, json.dumps(payload).encode("utf-8"), {}

        surfaces = load_surfaces(manifest=manifest)
        clef = rate_one(identity="clef-api", model="clef-api", text="sample", sys_prompt="SYS",
                        user_template="{text}", key="offline-key", surfaces=surfaces, transport=transport)
        gemma = rate_one(identity="google-gemma-4-31b-it", model="google-gemma-4-31b-it", text="sample",
                         sys_prompt="SYS", user_template="{text}", key="offline-key", surfaces=surfaces,
                         transport=transport)
        self.assertEqual(clef["surface"], SURFACE_DECISIONS)
        self.assertEqual(gemma["surface"], SURFACE_CHAT)
        self.assertEqual(seen, [DECISIONS_URL, CHAT_URL])
        self.assertTrue(DECISIONS_URL.endswith("/api/v1/decisions"))
        self.assertTrue(CHAT_URL.endswith("/api/v1/chat/completions"))

    def test_rate_one_classifies_refused_off_scale_and_unparseable(self):
        from aim.deploy.live.rating import rate_one
        from aim.deploy.live.venice import LiveError

        def chat_transport(content):
            def transport(url, headers, body, timeout):
                doc = json.loads(body.decode("utf-8"))
                payload = {"model": doc["model"], "choices": [{"message": {"content": content}}]}
                return 200, json.dumps(payload).encode("utf-8"), {}
            return transport

        kwargs = dict(identity="example-judge-1", model="example-judge-1", text="sample",
                      sys_prompt="SYS", user_template="{text}", key="offline-key", surfaces={})
        with self.assertRaises(LiveError) as refused:
            rate_one(transport=chat_transport("I cannot rate this sample."), **kwargs)
        self.assertEqual(refused.exception.code, "REFUSED")
        with self.assertRaises(LiveError) as off:
            rate_one(transport=chat_transport("STAGE: 14"), **kwargs)
        self.assertEqual(off.exception.code, "OFF_SCALE")
        with self.assertRaises(LiveError) as off_low:
            rate_one(transport=chat_transport("STAGE: L3"), **kwargs)
        self.assertEqual(off_low.exception.code, "OFF_SCALE")
        with self.assertRaises(LiveError) as prose:
            rate_one(transport=chat_transport("Rating: 9"), **kwargs)
        self.assertEqual(prose.exception.code, "UNPARSEABLE")
        with self.assertRaises(LiveError) as other:
            rate_one(transport=chat_transport("no stage here"), **kwargs)
        self.assertEqual(other.exception.code, "UNPARSEABLE")
        got_labeled = rate_one(transport=chat_transport("**STAGE:** L12"), **kwargs)
        self.assertEqual(got_labeled["category"], 7)
        got = rate_one(transport=chat_transport("I cannot skip this.\nSTAGE: 10"), **kwargs)
        self.assertEqual(got["category"], 5)
        for said in ("STAGE: 7-8", "STAGE: 10.25", "steps in order 5 times", 'It says "STAGE: 13".\nSTAGE: 8',
                     'It says "STAGE: 13". My reading is MHC order 8.'):
            with self.assertRaises(LiveError) as unclear:
                rate_one(transport=chat_transport(said), **kwargs)
            self.assertEqual(unclear.exception.code, "UNPARSEABLE", said)

    def test_order_document_holds_only_schema_level_ratings(self):
        order = build_order(10, [{"identity": "example-judge-1", "category": 5}])
        self.assertEqual(order["schema"], "aim.deploy.seat_order.v1")
        self.assertEqual(set(order), {"schema", "level", "ratings"})
        self.assertEqual(set(order["ratings"][0]), {"identity", "category"})
        blob = dumps_order(order)
        self.assertNotIn("STAGE", blob)
        loaded = json.loads(blob)
        self.assertEqual(loaded["ratings"][0]["category"], 5)
