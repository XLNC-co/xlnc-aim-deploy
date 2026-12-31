"""Tests of the pack index and the manifests: the trust chain packs/INDEX.json -> MANIFEST.json -> file sha256 that
replaces the sha256 pins held in code, and the legacy-1 calibration version of release 2. Standard library unittest
only; no network, no clock, no key."""
import copy
import hashlib
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))

from aim.deploy import pack_index as PI      # noqa: E402
from aim.deploy import pack_tools as PT      # noqa: E402
from aim.deploy import seat_data as sd       # noqa: E402

# The one pin of the chain. A new pack changes packs/INDEX.json, and with it this line and INDEX_SHA256 in
# aim/deploy/pack_anchor.py (tests/test_pack_anchor.py keeps the two equal).
INDEX_SHA256 = "f29a3aaf37dbcf5421bcf34fd3b8dd8744e527e85ce6878b4948db2b70ca478d"
# The release 2 seat files, byte for byte. The manifest gives these values; they are repeated here so that a manifest
# and an index changed together are still caught.
RELEASE_2_STEP_SHA256 = "ccb42cbe54f50245996997832b29038f148ae30259afaf638a40be63cbb1491d"
RELEASE_2_TABLE_SHA256 = "1976bc0de7340809364237cfca239429dc5c68832708db24749c0429df0d990c"
RELEASE_2_VERSION = ("aim-deploy-seats-1:step_values_cal_2027_01.json@ccb42cbe54f50245"
                     "+PUBLISHED_SEVERITY_TABLE.json@1976bc0de7340809")
DEFAULT = "cal_2027_01_b9offset_only_r5"
RELEASE_1 = "rc-frozen-20261025-l8l12"
R4 = "cal_2027_01_b9offset_only_r4"
L8 = "cal_2027_01_l8l12"
NEW_FILES = ("aim/deploy/pack_index.py", "aim/deploy/pack_tools.py", "aim/deploy/tools/packs.py", "docs/PACKS.md",
             "aim/deploy/pack_anchor.py",
             "packs/INDEX.json", "packs/CHANGELOG.md", "packs/cal_2027_01_l8l12/MANIFEST.json",
             "packs/rc-frozen-20261025-l8l12/MANIFEST.json", "tests/test_pack_index.py",
             "tests/test_pack_bayes_update.py", "tests/test_pack_lifecycle.py")
# sha256 of words and phrases that never appear in these files (lower case).
BARRED_SHA256 = frozenset((
    "c857d09db23e6822e3600bc06ad8d58f92ed62bc8efd81c753f77048662cb97d",
    "c70eca6b0f88f44d81a41311647e50fda1ac454ec04ffd442b0eb4743a993131",
    "add92b9cde2bdbf3daaf65a0db79e9b1a7fa428b71b4d6ce38c742eb6dca0c1c",
    "07ae38b93d8054d84aac37039c71ad114a8685a3857084d568f260ce69f0737f",
    "dc36cc12f665537143b90714ea8a71f20916c0691f1f493b53d969422f602567",
    "6fcba5d96a4fadfdd63064cf21da843c31de9a702bbee7fe306d4754fc9dd262",
    "7d3194f79e645c42e4396dda38be04766810ec6a00d00aced3ffc2a0a1f1a9ef",
    "60965168ce762e949600281ba6d01fee136e5b6e8257b1f216f9025ed324474c",
))


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _copy_tree(dst: Path) -> Path:
    for name in ("aim", "data", "packs", "tools"):
        shutil.copytree(TREE / name, dst / name, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(TREE / "ui" / "severity_table", dst / "ui" / "severity_table")
    (dst / "tests").mkdir()
    shutil.copy2(TREE / "tests" / "seat_replay.json", dst / "tests" / "seat_replay.json")
    return dst


class PackIndexTests(unittest.TestCase):

    def test_index_is_pinned_and_has_the_index_form(self):
        raw = (TREE / PI.INDEX_FILE).read_bytes()
        self.assertEqual(_sha(raw), INDEX_SHA256)
        index = json.loads(raw)
        PI.check_index(index)
        self.assertEqual(index["default"], DEFAULT)
        self.assertEqual([e["pack_id"] for e in index["packs"]], [RELEASE_1, L8, R4, DEFAULT])
        self.assertEqual([e["kind"] for e in index["packs"]], ["rc_frozen", "seat", "seat", "seat"])
        self.assertEqual([e["status"] for e in index["packs"]], ["active", "active", "active", "active"])
        self.assertEqual(raw.decode("utf-8"), PT.dumps(index))

    def test_every_manifest_matches_the_index_and_every_file_its_manifest(self):
        index = PI.read_index(TREE)
        for entry in index["packs"]:
            manifest, msha = PI.read_manifest(TREE, entry)
            self.assertEqual(msha, entry["manifest_sha256"])
            self.assertEqual(manifest["pack_id"], entry["pack_id"])
            self.assertTrue(manifest["unsigned"] and manifest["not_a_credential"])
            listed = PI.verify_all_files(TREE, manifest)
            self.assertTrue(listed)
            for _key, rel in listed:
                self.assertTrue(PI.safe_rel(rel), rel)

    def test_release_2_manifest_names_the_release_2_files_and_counts(self):
        _i, _e, m, _s = PI.load_chain(TREE, L8)
        self.assertEqual(m["files"]["step_values"], {"path": "data/step_values_cal_2027_01.json",
                                                     "sha256": RELEASE_2_STEP_SHA256, "schema": sd.STEP_SCHEMA})
        self.assertEqual(m["files"]["table"], {"path": "ui/severity_table/PUBLISHED_SEVERITY_TABLE.json",
                                               "sha256": RELEASE_2_TABLE_SHA256,
                                               "schema": sd.TABLE_SCHEMA, "release_no": 2})
        self.assertEqual(m["expected"], {"n_entries": 101, "n_seatable": 69, "n_scored": 66, "n_refused": 3,
                                         "n_identities": 20})
        self.assertEqual(m["levels"], [8, 9, 10, 11, 12])
        self.assertEqual(m["steps_from_allowed"], ["oct25", "cal_2027_01"])
        self.assertEqual((m["seat_status"], m["bayes_update"], m["calibration_version_format"]), ([], None, "legacy-1"))
        self.assertEqual((m["parent_pack_id"], m["release_no"], m["single_family"]), (RELEASE_1, 2, True))
        # the pack file pins agree with the manifest
        pack = json.loads((TREE / m["files"]["pack"]["path"]).read_text(encoding="utf-8"))
        self.assertEqual(pack["pins"], {"published_table_sha256": RELEASE_2_TABLE_SHA256,
                                        "step_values_sha256": RELEASE_2_STEP_SHA256})

    def test_release_2_loads_unchanged_with_the_legacy_version(self):
        data = sd.load_seat_data(pack_id=L8)
        self.assertEqual(data.calibration_version, RELEASE_2_VERSION)
        self.assertEqual((data.pack_id, data.step_values_sha256, data.table_sha256),
                         (L8, RELEASE_2_STEP_SHA256, RELEASE_2_TABLE_SHA256))
        self.assertEqual(sd.calibration_version(RELEASE_2_STEP_SHA256, RELEASE_2_TABLE_SHA256,
                                                step_file="data/step_values_cal_2027_01.json",
                                                table_file="ui/severity_table/PUBLISHED_SEVERITY_TABLE.json"),
                         RELEASE_2_VERSION)
        self.assertIs(sd.load_seat_data(pack_id=L8), sd.load_seat_data(pack_id=L8))
        self.assertEqual(sd.load_seat_data(pack_id=L8).calibration_version, RELEASE_2_VERSION)
        self.assertEqual(len(data.seats), 69)
        self.assertEqual({s.status for s in data.seats.values()}, {"active"})
        self.assertEqual(data.levels, (8, 9, 10, 11, 12))
        self.assertEqual(sd.list_seat_packs(), [(L8, "active", False), (R4, "active", False), (DEFAULT, "active", True)])
        default = sd.load_seat_data()
        self.assertEqual(default.pack_id, DEFAULT)
        self.assertEqual(len(default.seats), 90)

    def test_no_sha256_pin_of_a_seat_file_is_held_in_application_code(self):
        for rel in ("aim/deploy/seat_data.py", "aim_harbor/severity_table.py", "aim/deploy/pack_index.py",
                    "aim/deploy/pack_tools.py", "aim/deploy/tools/packs.py"):
            text = (TREE / rel).read_text(encoding="utf-8")
            self.assertNotIn(RELEASE_2_STEP_SHA256[:16], text, rel)
            self.assertNotIn(RELEASE_2_TABLE_SHA256[:16], text, rel)

    def test_the_release_1_pack_is_not_a_seat_pack(self):
        with self.assertRaises(sd.SeatDataRefused) as caught:
            sd.load_seat_data(TREE, pack_id=RELEASE_1)
        self.assertEqual((caught.exception.code, caught.exception.file), ("PACK_UNKNOWN", RELEASE_1))
        with self.assertRaises(sd.SeatDataRefused) as caught:
            sd.load_seat_data(TREE, pack_id="no-such-pack")
        self.assertEqual(caught.exception.code, "PACK_UNKNOWN")
        self.assertEqual(sd.EXIT_BY_KIND[sd.REFUSALS["PACK_UNKNOWN"][0]], 4)

    def test_a_changed_byte_anywhere_in_the_chain_is_refused(self):
        _i, _e, m, _s = PI.load_chain(TREE)
        # packs/INDEX.json itself is checked by its pin in test_index_is_pinned_and_has_the_index_form
        targets = ["packs/%s/MANIFEST.json" % DEFAULT, m["files"]["step_values"]["path"], m["files"]["table"]["path"]]
        with tempfile.TemporaryDirectory() as tmp:
            root = _copy_tree(Path(tmp) / "tree")
            for rel in targets:
                path = root / rel
                raw = path.read_bytes()
                path.write_bytes(raw.replace(b"\n", b"\n ", 1))
                with self.assertRaises(sd.SeatDataRefused) as caught:
                    sd.load_seat_data(root)
                self.assertEqual((caught.exception.code, caught.exception.file), ("SEAT_DATA_PIN_MISMATCH", rel))
                path.write_bytes(raw)
            self.assertEqual(sd.load_seat_data(root).pack_id, DEFAULT)
            # a manifest edited and the index edited to match: the chain loads, and only the index pin and the
            # release anchor (tests/test_pack_anchor.py) catch it
            mpath = root / "packs" / DEFAULT / "MANIFEST.json"
            manifest = json.loads(mpath.read_text(encoding="utf-8"))
            manifest["changelog"].append("an extra line")
            mpath.write_text(PT.dumps(manifest), encoding="utf-8")
            index = json.loads((root / PI.INDEX_FILE).read_text(encoding="utf-8"))
            index["packs"][3]["manifest_sha256"] = _sha(mpath.read_bytes())
            (root / PI.INDEX_FILE).write_text(PT.dumps(index), encoding="utf-8")
            sd.load_seat_data(root)
            self.assertNotEqual(_sha((root / PI.INDEX_FILE).read_bytes()), INDEX_SHA256)

    def test_a_changed_manifest_sha_names_the_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _copy_tree(Path(tmp) / "tree")
            index = json.loads((root / PI.INDEX_FILE).read_text(encoding="utf-8"))
            index["packs"][1]["manifest_sha256"] = "0" * 64
            (root / PI.INDEX_FILE).write_text(PT.dumps(index), encoding="utf-8")
            with self.assertRaises(sd.SeatDataRefused) as caught:
                sd.load_seat_data(root, pack_id=L8)
            self.assertEqual((caught.exception.code, caught.exception.file),
                             ("SEAT_DATA_PIN_MISMATCH", "packs/%s/MANIFEST.json" % L8))
            (root / PI.INDEX_FILE).unlink()
            with self.assertRaises(sd.SeatDataRefused) as caught:
                sd.load_seat_data(root)
            self.assertEqual((caught.exception.code, caught.exception.file), ("SEAT_DATA_INVALID", PI.INDEX_FILE))

    def test_expected_counts_levels_and_release_are_enforced_from_the_manifest(self):
        _i, entry, m, _s = PI.load_chain(TREE, L8)
        steps = json.loads((TREE / "data" / "step_values_cal_2027_01.json").read_text(encoding="utf-8"))
        table = json.loads((TREE / "ui" / "severity_table" / "PUBLISHED_SEVERITY_TABLE.json").read_text(encoding="utf-8"))
        data = sd._build(steps, table, RELEASE_2_STEP_SHA256, RELEASE_2_TABLE_SHA256, m, entry["manifest_sha256"])
        self.assertEqual(data.calibration_version, RELEASE_2_VERSION)
        for change in ({"expected": dict(m["expected"], n_seatable=70)}, {"expected": dict(m["expected"], n_scored=65)},
                       {"levels": [8, 9, 10, 11]}, {"files": dict(m["files"], table=dict(m["files"]["table"],
                                                                                         release_no=3))},
                       {"steps_from_allowed": ["oct25"]}, {"steps_from_allowed": ["cal_2027_01"]},
                       {"seat_status": [{"identity": "no-such-judge", "levels": [10], "status": "retired",
                                         "effective": None, "reason": "x", "replaced_by": None}]}):
            changed = dict(copy.deepcopy(m), **change)
            with self.assertRaises(sd.SeatDataRefused, msg=str(change)) as caught:
                sd._build(steps, table, RELEASE_2_STEP_SHA256, RELEASE_2_TABLE_SHA256, changed, "0" * 64)
            self.assertEqual(caught.exception.code, "SEAT_DATA_INVALID")
        bad = dict(copy.deepcopy(m), unsigned=False)
        with self.assertRaises(PI.PackChainError):
            PI.check_manifest(bad, entry)
        bad = copy.deepcopy(m)
        bad["files"]["table"]["path"] = "../outside.json"
        with self.assertRaises(PI.PackChainError):
            PI.check_manifest(bad, entry)

    def test_index_form_is_checked(self):
        index = PI.read_index(TREE)
        for change in (lambda d: d.update(default=RELEASE_1), lambda d: d.update(default="x"),
                       lambda d: d["packs"].append(dict(d["packs"][1])),
                       lambda d: d["packs"][3].update(status="withdrawn"),
                       lambda d: d["packs"][1].update(manifest="packs/other/MANIFEST.json"),
                       lambda d: d["packs"][1].update(replay="/abs/path.json"),
                       lambda d: d.update(extra=1)):
            doc = copy.deepcopy(index)
            change(doc)
            with self.assertRaises(PI.PackChainError):
                PI.check_index(doc)

    def test_changelog_has_a_section_for_every_pack_newest_first(self):
        text = (TREE / PT.CHANGELOG_FILE).read_text(encoding="utf-8")
        index = PI.read_index(TREE)
        manifests = [PI.read_manifest(TREE, e)[0] for e in reversed(index["packs"])]
        self.assertEqual(text, PT.changelog_text(manifests))
        self.assertEqual(re.findall(r"^## (\S+)$", text, re.M), [DEFAULT, R4, L8, RELEASE_1])

    def test_verify_passes_for_every_pack_of_this_tree(self):
        self.assertEqual(PT.verify(TREE), {L8: [], RELEASE_1: [], R4: [], DEFAULT: []})

    def test_new_files_hold_no_barred_word_private_path_or_cost(self):
        for rel in NEW_FILES:
            text = (TREE / rel).read_text(encoding="utf-8")
            words = re.findall(r"[a-z]+", text.lower())
            grams = set(words) | {a + " " + b for a, b in zip(words, words[1:])}
            self.assertFalse({_sha(g.encode("utf-8")) for g in grams} & BARRED_SHA256, rel)
            for private in ["/%s/" % name for name in ("Users", "home", "tmp", "private")]:
                self.assertFalse(private in text, (rel, private))
            if not rel.endswith(".py"):
                # code names the cost and currency signs it refuses; data and docs never hold them
                self.assertFalse("USD" in text or "$" in text, rel)


if __name__ == "__main__":
    unittest.main()
