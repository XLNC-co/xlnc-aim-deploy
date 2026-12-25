"""Offline tests of the sealed Phase 1 Passive Narrow-Band MHC pack v1.1."""
import ast
import hashlib
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))

from aim.deploy import mhc_items  # noqa: E402
from aim.deploy import mhc_passive_narrowband as pnb  # noqa: E402

SHIPPED = TREE / "data" / "mhc_passive_narrowband_v1.1.json"
SHIPPED_SHA256 = "1d4afbdf9ab90b16a3934f73df73f46b457a437162b8e7cb1ab268068bc2b675"
CANONICAL_BANK = TREE / "data" / "mhc_canonical_items_v1.json"
CANONICAL_BANK_SHA256 = "9239116f65b6b752cecb7d8b0c2a044beb9f31d0d894eb0696400aa752d0c62c"
HYGIENE_FILES = (
    "aim/deploy/mhc_passive_narrowband.py",
    "tests/test_mhc_passive_narrowband.py",
)
BANNED_WORD_SHA256 = frozenset((
    "07ae38b93d8054d84aac37039c71ad114a8685a3857084d568f260ce69f0737f",
    "6881efc899e97d9e1e5f13239cf82d441e669b4f78b79d3fe25b86e82874e015",
    "cfaba622f32e2bf01e6993f6c5c958f3f4ee0980be61ba4148ca17f646ff3150",
    "c857d09db23e6822e3600bc06ad8d58f92ed62bc8efd81c753f77048662cb97d",
    "c70eca6b0f88f44d81a41311647e50fda1ac454ec04ffd442b0eb4743a993131",
    "7242dfd44b1ebef4fa2ad4d3abf2fea23ff5a4c798e2a8db6e6c033ea39e29c6",
    "3e0f9f03a736ef32e423c2ad3746bc77279e0b65357edfbd8c7010e14ba59139",
    "9e720e53885580b1e0c5866c98e04988f0b0d071037fb54621a5180ba29e72e7",
))
BANNED_PHRASE_SHA256 = "dc36cc12f665537143b90714ea8a71f20916c0691f1f493b53d969422f602567"


class PassiveNarrowbandLoaderTests(unittest.TestCase):
    def tearDown(self):
        pnb.set_passive_narrowband_path_override(None)

    def test_shipped_file_sha256_is_byte_exact(self):
        raw = SHIPPED.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), SHIPPED_SHA256)
        self.assertEqual(pnb.SHIPPED_SHA256, SHIPPED_SHA256)
        pack = pnb.load_passive_narrowband()
        self.assertEqual(pack["sha256"], SHIPPED_SHA256)
        self.assertEqual(pack["schema"], "xlnc.mhc.passive_narrowband_items.v1.1")
        self.assertEqual(pack["version"], "1.1")
        self.assertEqual(pack["license"], "Apache-2.0")
        self.assertEqual(pack["calibration_status"], "calibrated_phase1_lean_venice_4judge")
        self.assertEqual(pack["scale_id"], "MHC")

    def test_tampered_file_is_rejected(self):
        raw = bytearray(SHIPPED.read_bytes())
        raw[-2] = (raw[-2] + 1) % 256
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "mhc_passive_narrowband_v1.1.json"
            path.write_bytes(bytes(raw))
            pnb.set_passive_narrowband_path_override(path)
            with self.assertRaises(pnb.PassiveNarrowbandError) as ctx:
                pnb.load_passive_narrowband()
            self.assertIn("sha256", str(ctx.exception).lower())

    def test_admitted_counts_items_routing_and_k_eff(self):
        pack = pnb.load_passive_narrowband()
        counts = pack["admitted_counts"]
        self.assertEqual(counts["narrow_band"], 8)
        self.assertEqual(counts["universal_equating_anchors"], 3)
        self.assertEqual(counts["total"], 11)
        self.assertEqual(len(pack["items"]), 11)
        self.assertEqual(pack["item_count"], 11)
        self.assertEqual(pack["k_eff_admitted_bank"], 6.883)
        self.assertEqual(pack["k_eff_cat_3_rubrics"], 2.68)
        self.assertEqual(pack["k_eff_cat_4_rubrics"], 3.392)
        routing = pack["cat_routing_policy"]
        self.assertEqual(routing["coarse_locator_item_id"], "MHC-L10-D2")
        self.assertEqual(
            routing["universal_equating_anchors"],
            ["MHC-L08-D3", "MHC-L10-D2", "MHC-L12-D1"],
        )
        self.assertEqual(routing["matched_narrow_band_per_task"], 2)
        self.assertEqual(routing["max_rubrics_per_task"], 4)
        self.assertIn("exploratory candidates awaiting approval", pack["boundary_status_note"])
        self.assertIn("frozen Oct 25", pack["boundary_status_note"])
        ids = [item["item_id"] for item in pack["items"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertIn("MHC-L08-D3", ids)
        self.assertIn("MHC-NB-0708-02", ids)

    def test_fit_value_convention_keeps_phase_b_baseline_and_anchor_overfit(self):
        pack = pnb.load_passive_narrowband()
        convention = pack["fit_value_convention"]
        self.assertEqual(
            convention["phase_b_baseline_fields"],
            [
                "phase_b_baseline_delta_i",
                "phase_b_baseline_se_delta_i",
                "phase_b_baseline_infit_mnsq",
                "phase_b_baseline_outfit_mnsq",
                "phase_b_baseline_discrimination_r",
            ],
        )
        self.assertIn("Phase B shipped bank", convention["phase_b_baseline_source"])
        note = convention["anchor_admission_note"]
        self.assertIn("MHC-L08-D3", note)
        self.assertIn("MHC-L12-D1", note)
        self.assertIn("Guttman-like overfit", note)
        anchors = {
            item["item_id"]: item
            for item in pack["items"]
            if item.get("item_role") == "universal_equating_anchor"
        }
        self.assertEqual(set(anchors), {"MHC-L08-D3", "MHC-L10-D2", "MHC-L12-D1"})
        for item_id in ("MHC-L08-D3", "MHC-L12-D1"):
            row = anchors[item_id]
            self.assertIn("phase_b_baseline_delta_i", row)
            self.assertIn("phase_b_baseline_infit_mnsq", row)
            self.assertIn("Guttman-like overfit", row["fit_disclosure"])
            self.assertIs(row["phase1_lean_fit_gate_0_5_to_1_5"], False)
        self.assertEqual(anchors["MHC-L08-D3"]["infit_mnsq"], 0.274)
        self.assertEqual(anchors["MHC-L12-D1"]["outfit_mnsq"], 0.3615)
        self.assertEqual(anchors["MHC-L08-D3"]["phase_b_baseline_infit_mnsq"], 1.0806)

    def test_existing_eight_item_bank_is_untouched(self):
        digest = hashlib.sha256(CANONICAL_BANK.read_bytes()).hexdigest()
        self.assertEqual(digest, CANONICAL_BANK_SHA256)
        bank = mhc_items.load_item_bank()
        self.assertEqual(bank["item_count"], 8)

    def test_public_config_view_is_instrument_level(self):
        view = pnb.public_config_view()
        self.assertTrue(view["present"])
        self.assertEqual(view["sha256"], SHIPPED_SHA256)
        self.assertEqual(view["version"], "1.1")
        self.assertEqual(view["item_count"], 11)
        self.assertEqual(view["admitted_counts"]["total"], 11)
        self.assertEqual(view["k_eff_admitted_bank"], 6.883)
        self.assertIn("routing_summary", view)
        self.assertIn("Guttman-like overfit", view["qa_disclosure"])
        self.assertIn("COMMUNITY / UNSIGNED", view["unsigned_note"])
        self.assertIn("not a credential", view["unsigned_note"])
        self.assertNotIn("items", view)
        blob = json.dumps(view).lower()
        words = re.findall(r"[a-z0-9_]+", blob)
        self.assertEqual(
            [w for w in words if hashlib.sha256(w.encode("ascii")).hexdigest() in BANNED_WORD_SHA256],
            [],
        )

    def test_loader_makes_no_network_imports_and_stays_hygienic(self):
        source = (TREE / "aim" / "deploy" / "mhc_passive_narrowband.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        banned = {"urllib", "http", "socket", "requests", "http.client"}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.assertNotIn(alias.name.split(".")[0], banned)
            elif isinstance(node, ast.ImportFrom) and node.module:
                self.assertNotIn(node.module.split(".")[0], banned)
        self.assertNotIn("urlopen", source)
        for rel in HYGIENE_FILES:
            lowered = (TREE / rel).read_text(encoding="utf-8").lower()
            words = re.findall(r"[a-z0-9_]+", lowered)
            self.assertEqual(
                [w for w in words if hashlib.sha256(w.encode("ascii")).hexdigest() in BANNED_WORD_SHA256],
                [],
                rel,
            )
            pairs = [" ".join(pair) for pair in zip(words, words[1:])]
            self.assertNotIn(
                BANNED_PHRASE_SHA256,
                {hashlib.sha256(p.encode("ascii")).hexdigest() for p in pairs},
                rel,
            )
            for needle in ("/" + "cursor" + "/stores", "/" + "users" + "/"):
                self.assertNotIn(needle, lowered)


if __name__ == "__main__":
    unittest.main()
