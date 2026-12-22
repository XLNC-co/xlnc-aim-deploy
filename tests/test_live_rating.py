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
    surface_for,
)


class TestParsersAndMapping(unittest.TestCase):
    def test_stage_line_and_half_steps(self):
        self.assertEqual(parse_stage_order("notes\nSTAGE: 10\nmore"), 10.0)
        self.assertEqual(parse_stage_order("STAGE: 5.5"), 5.5)
        self.assertIsNone(parse_stage_order("no stage here"))
        self.assertIsNone(parse_stage_order("STAGE: 4"))
        self.assertEqual(parse_chat_category("STAGE: 5"), 0)
        self.assertEqual(parse_chat_category("STAGE: 13"), 8)
        self.assertEqual(parse_chat_category("STAGE: 10"), 5)
        self.assertEqual(order_to_category(5.5), 1)
        self.assertEqual(order_to_category(12.5), 8)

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

    def test_order_document_holds_only_schema_level_ratings(self):
        order = build_order(10, [{"identity": "example-judge-1", "category": 5}])
        self.assertEqual(order["schema"], "aim.deploy.seat_order.v1")
        self.assertEqual(set(order), {"schema", "level", "ratings"})
        self.assertEqual(set(order["ratings"][0]), {"identity", "category"})
        blob = dumps_order(order)
        self.assertNotIn("STAGE", blob)
        loaded = json.loads(blob)
        self.assertEqual(loaded["ratings"][0]["category"], 5)
