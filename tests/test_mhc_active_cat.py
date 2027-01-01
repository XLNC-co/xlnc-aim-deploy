"""Offline tests of the sealed Phase 2 Active MHC CAT pack v1."""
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

from aim.deploy import mhc_active_cat as cat  # noqa: E402
from aim.deploy import mhc_active_tasks as mat  # noqa: E402

SHIPPED = TREE / "data" / "mhc_active_cat_v1.json"
SHIPPED_SHA256 = "04a18b78cbbe1ce9c5b7f5328ad572d6bb7e257a8ad0358dac649d47ebe5a3fb"
ACTIVE_PACK = TREE / "data" / "mhc_active_tasks_v1.json"
ACTIVE_PACK_SHA256 = "028187ee2ac702f78beb5187c23cdfeca774350c53de406da3177c0c60fbe3d8"
SCOPE = "Active CAT probes candidate LLMs only. It was calibrated on AI outputs, not on people, and has not been checked for scoring individual people."
HYGIENE_FILES = (
    "aim/deploy/mhc_active_cat.py",
    "tests/test_mhc_active_cat.py",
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


class ActiveCatLoaderTests(unittest.TestCase):
    def tearDown(self):
        cat.set_active_cat_path_override(None)

    def test_shipped_file_sha256_is_byte_exact(self):
        raw = SHIPPED.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), SHIPPED_SHA256)
        self.assertEqual(cat.SHIPPED_SHA256, SHIPPED_SHA256)
        pack = cat.load_active_cat()
        self.assertEqual(pack["sha256"], SHIPPED_SHA256)
        self.assertEqual(pack["schema"], "aim.deploy.mhc_active_cat.v1")
        self.assertEqual(pack["version"], "1.0")
        self.assertEqual(pack["license"], "Apache-2.0")
        self.assertEqual(pack["calibration_status"], "calibrated_r5_phase2_lean")
        self.assertEqual(pack["scale_id"], "mhc-l8l13-active-cat-phase2-lean")

    def test_tampered_file_is_rejected(self):
        raw = bytearray(SHIPPED.read_bytes())
        raw[-2] = (raw[-2] + 1) % 256
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "mhc_active_cat_v1.json"
            path.write_bytes(bytes(raw))
            cat.set_active_cat_path_override(path)
            with self.assertRaises(cat.ActiveCatPackError) as ctx:
                cat.load_active_cat()
            self.assertIn("sha256", str(ctx.exception).lower())

    def test_counts_scope_routing_and_invariance(self):
        pack = cat.load_active_cat()
        self.assertEqual(pack["scope_boundary"], SCOPE)
        self.assertEqual(pack["candidate_count"], 30)
        self.assertEqual(pack["admitted_count"], 13)
        self.assertEqual(pack["admitted_new_count"], 8)
        self.assertEqual(pack["admitted_anchor_count"], 5)
        self.assertEqual(pack["q3_pruned_count"], 12)
        self.assertEqual(pack["k_eff"], 12.0)
        self.assertEqual(len(pack["tasks"]), 30)
        routing = pack["cat_routing_spec"]
        self.assertIn("start_rule", routing)
        self.assertIn("selection_rule", routing)
        self.assertIn("stopping_rule", routing)
        self.assertIn("taguchi_formulas", routing)
        invariance = pack["isomorphic_invariance_summary"]
        self.assertEqual(invariance["n_variants"], 8)
        self.assertEqual(invariance["n_pass_030"], 5)
        admitted = [
            task for task in pack["tasks"]
            if task["admission_status"] in ("ADMITTED_NEW", "ADMITTED_ANCHOR")
        ]
        self.assertEqual(len(admitted), 13)
        anchors = [task for task in pack["tasks"] if task["admission_status"] == "ADMITTED_ANCHOR"]
        self.assertEqual(len(anchors), 5)
        self.assertTrue(all(task["is_anchor"] for task in anchors))

    def test_anchor_underfit_and_active_v1_baseline_fields_are_preserved(self):
        pack = cat.load_active_cat()
        disclosed = [
            task for task in pack["tasks"]
            if task["admission_status"] == "ANCHOR_UNDERFIT_DISCLOSED"
        ]
        self.assertEqual(len(disclosed), 1)
        row = disclosed[0]
        self.assertEqual(row["task_id"], "MHC-ACT-L12-07")
        self.assertTrue(row["is_anchor"])
        self.assertEqual(row["fit_flag"], "UNDERFIT_DISCLOSED")
        self.assertIs(row["fit_pass"], False)
        for field in (
            "active_v1_baseline_delta_i",
            "active_v1_baseline_se_delta_i",
            "active_v1_baseline_infit_mnsq",
            "active_v1_baseline_outfit_mnsq",
            "active_v1_baseline_discrimination_r",
        ):
            self.assertIn(field, row)
        self.assertEqual(row["active_v1_baseline_delta_i"], -0.0545)
        self.assertEqual(row["infit_mnsq"], 1.5586)
        linking = [
            task for task in pack["tasks"]
            if task["admission_status"] == "ADMITTED_ANCHOR"
        ]
        for task in linking:
            self.assertIn("active_v1_baseline_delta_i", task)
            self.assertIn("active_v1_baseline_infit_mnsq", task)

    def test_existing_twenty_task_active_pack_is_untouched(self):
        digest = hashlib.sha256(ACTIVE_PACK.read_bytes()).hexdigest()
        self.assertEqual(digest, ACTIVE_PACK_SHA256)
        pack = mat.load_active_task_pack()
        self.assertEqual(pack["task_count"], 20)

    def test_public_config_view_is_instrument_level(self):
        view = cat.public_config_view()
        self.assertTrue(view["present"])
        self.assertEqual(view["sha256"], SHIPPED_SHA256)
        self.assertEqual(view["scope_boundary"], SCOPE)
        self.assertEqual(view["candidate_count"], 30)
        self.assertEqual(view["admitted_count"], 13)
        self.assertEqual(view["k_eff"], 12.0)
        self.assertIn("routing_summary", view)
        self.assertIn("MHC-ACT-L12-07", view["qa_disclosure"])
        self.assertIn("ANCHOR_UNDERFIT_DISCLOSED", view["qa_disclosure"])
        self.assertIn("COMMUNITY / UNSIGNED", view["unsigned_note"])
        self.assertIn("not a credential", view["unsigned_note"])
        self.assertNotIn("tasks", view)
        blob = json.dumps(view).lower()
        words = re.findall(r"[a-z0-9_]+", blob)
        self.assertEqual(
            [w for w in words if hashlib.sha256(w.encode("ascii")).hexdigest() in BANNED_WORD_SHA256],
            [],
        )

    def test_loader_makes_no_network_imports_and_stays_hygienic(self):
        source = (TREE / "aim" / "deploy" / "mhc_active_cat.py").read_text(encoding="utf-8")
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
