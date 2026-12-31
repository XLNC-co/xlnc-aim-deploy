"""End-to-end tests of versioned calibration packs in a copy of this tree: a second pack is made with the packs
command, ingested and made the default with no change to any code file; old results replay byte for byte under the
old pack; a retired seat is refused under the new default and still scores under the old pack; a deprecated seat
warns; the picker skips a retired seat; a judge is added by data alone; and a failed ingest puts every file back.
Standard library unittest only (numpy for scoring, as the scorer needs); no network, no clock, no key."""
import os as _os_packs
import tempfile as _tempfile_packs
_AIM_PACKS_EMPTY = _tempfile_packs.mkdtemp(prefix="aim-packs-empty-")
import atexit as _atexit_packs
import shutil as _shutil_packs
_atexit_packs.register(_shutil_packs.rmtree, _AIM_PACKS_EMPTY, True)
_os_packs.environ["AIM_PACKS_DIR"] = _AIM_PACKS_EMPTY
import copy
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))

from aim.deploy import pack_index as PI      # noqa: E402
from aim.deploy import pack_tools as PT      # noqa: E402
from aim.deploy import seat_data as sd       # noqa: E402
from aim.deploy import seat_scoring as ss    # noqa: E402

ENV = {"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1", "AIM_PACKS_DIR": _AIM_PACKS_EMPTY,
       "AIM_CALIBRATION_NOW_UTC": "2026-12-28T12:00:00Z"}
OLD = "cal_2027_01_l8l12"
NEW = "cal_2027_02_l8l12"
RETIRED = "deepseek-v4-pro"
DEPRECATED = "qwen-4-max"
UPDATED = ("amazon-ergo-1-0", 8)
ADDED = "zz-synthetic-judge-1"
INDEX_SHA256 = "f29a3aaf37dbcf5421bcf34fd3b8dd8744e527e85ce6878b4948db2b70ca478d"
R4 = "cal_2027_01_b9offset_only_r4"


def _copy_tree(dst: Path) -> Path:
    for name in ("aim", "data", "packs", "tools"):
        shutil.copytree(TREE / name, dst / name, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(TREE / "ui" / "severity_table", dst / "ui" / "severity_table")
    (dst / "tests").mkdir()
    shutil.copy2(TREE / "tests" / "seat_replay.json", dst / "tests" / "seat_replay.json")
    replay_dir = TREE / "tests" / "replay"
    if replay_dir.is_dir():
        shutil.copytree(replay_dir, dst / "tests" / "replay")
    return dst


def _code_digests(root: Path) -> dict:
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*.py")) if "__pycache__" not in p.parts}


def _run(root: Path, module: str, *args, stdin: str = None):
    out = subprocess.run([sys.executable, "-B", "-m", module] + [str(a) for a in args], cwd=str(root),
                         input=None if stdin is None else stdin.encode("utf-8"), capture_output=True, env=ENV)
    return out.returncode, out.stdout.decode("utf-8"), out.stderr.decode("utf-8")


def _order(level: int, ratings) -> str:
    return json.dumps({"schema": ss.ORDER_SCHEMA, "level": level,
                       "ratings": [{"identity": i, "category": c} for i, c in ratings]})


def _same(test, got, want, where):
    """Floats within 1e-9 at any depth, everything else exactly. Same rule as tests/test_seat_replay.py."""
    if isinstance(want, bool) or want is None or isinstance(want, str):
        test.assertEqual(got, want, where)
    elif isinstance(want, float):
        test.assertIsInstance(got, float, where)
        test.assertLessEqual(abs(got - want), 1e-9, where)
    elif isinstance(want, int):
        test.assertEqual((type(got), got), (int, want), where)
    elif isinstance(want, list):
        test.assertEqual(len(got), len(want), where)
        for i, (g, w) in enumerate(zip(got, want)):
            _same(test, g, w, where + (i,) if isinstance(where, tuple) else (where, i))
    else:
        test.assertEqual(list(got), list(want), where)
        for key in want:
            _same(test, got[key], want[key], (where, key) if not isinstance(where, tuple) else where + (key,))


class SecondPackTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = _copy_tree(Path(cls.tmp.name) / "tree")
        cls.code_before = _code_digests(cls.root)
        data = sd.load_seat_data(cls.root, pack_id=OLD)
        seat = data.seats[UPDATED]
        est = {"schema": PT.ESTIMATES_SCHEMA,
               "frame": {"step_values_sha256": data.step_values_sha256, "release_label": data.release_label},
               "estimates": [{"identity": UPDATED[0], "level": UPDATED[1], "severity": seat.severity + 0.1,
                              "se": 0.30}]}
        (cls.root / "estimates.json").write_text(json.dumps(est), encoding="utf-8")
        cls.update = _run(cls.root, "aim.deploy.tools.packs", "update", "--prior", OLD, "--pack-id", NEW,
                          "--label", "Cal-2027.02", "--created", "2027-01-15", "--new-estimates", "estimates.json",
                          "--retire", RETIRED + "@2027-01-15T08:00:00+08:00", "--deprecate", DEPRECATED)
        cls.ingest = _run(cls.root, "aim.deploy.tools.packs", "ingest", "packs/" + NEW, "--make-default")
        cls.code_after = _code_digests(cls.root)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_a_second_pack_loads_with_zero_code_edits(self):
        self.assertEqual(self.update[0], 0, self.update)
        self.assertEqual(self.ingest[0], 0, self.ingest)
        self.assertEqual(self.code_before, self.code_after)
        self.assertTrue(self.code_before)
        doc = json.loads(self.ingest[1])
        self.assertEqual((doc["ok"], doc["default"], doc["pack_id"]), (True, NEW, NEW))
        self.assertEqual(doc["calibration_version"], sd.CALIBRATION_PREFIX_2 + NEW + "@" + doc["manifest_sha256"][:16])
        self.assertEqual(doc["index_sha256"], hashlib.sha256((self.root / PI.INDEX_FILE).read_bytes()).hexdigest())
        self.assertNotEqual(doc["index_sha256"], INDEX_SHA256)
        listing = json.loads(_run(self.root, "aim.deploy.tools.packs", "list")[1])
        self.assertEqual([(p["pack_id"], p["status"], p["default"]) for p in listing["packs"]],
                         [("rc-frozen-20261025-l8l12", "active", False), (OLD, "active", False),
                          (R4, "active", False), ("cal_2027_01_b9offset_only_r5", "superseded", False),
                          (NEW, "active", True)])
        # the files of the old pack are unchanged byte for byte
        for rel in ("packs/%s/MANIFEST.json" % OLD, "ui/severity_table/PUBLISHED_SEVERITY_TABLE.json",
                    "data/step_values_cal_2027_01.json", "tests/replay/cal_2027_01_l8l12.json"):
            self.assertEqual((self.root / rel).read_bytes(), (TREE / rel).read_bytes(), rel)
        log = (self.root / PT.CHANGELOG_FILE).read_text(encoding="utf-8")
        self.assertLess(log.index("## " + NEW), log.index("## " + OLD))
        sums = (self.root / "packs" / NEW / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
        self.assertEqual([line.split("  ")[1] for line in sums],
                         ["../../data/step_values_cal_2027_01.json", "MANIFEST.json", "PACK.json",
                          "PUBLISHED_SEVERITY_TABLE.json", "ROUTES_HOSTED.json"])

    def test_verify_and_replay_pass_for_every_pack(self):
        for command in ("verify", "replay"):
            status, out, err = _run(self.root, "aim.deploy.tools.packs", command, "--all")
            doc = json.loads(out)
            self.assertEqual(({k: v for k, v in doc["packs"].items() if v}, err), ({}, ""), out)
            # every pack is consistent, but the index is no longer the released one, so only verify fails
            self.assertEqual((status, doc["ok"]), (4, False) if command == "verify" else (0, True))
            if command == "verify":
                self.assertIs(doc["index_anchor"]["anchor_match"], False)
        replay = json.loads((self.root / "tests" / "replay" / (NEW + ".json")).read_text(encoding="utf-8"))
        old = json.loads((self.root / "tests" / "replay" / "cal_2027_01_l8l12.json").read_text(encoding="utf-8"))
        self.assertEqual([p["order_text"] for p in replay["pairs"]], [p["order_text"] for p in old["pairs"]])
        self.assertEqual(len(replay["pairs"]), 26)
        for new_pair, old_pair in zip(replay["pairs"], old["pairs"]):
            a, b = new_pair["result"], old_pair["result"]
            self.assertNotEqual(a["calibration_version"], b["calibration_version"])
            if not b["scored"] and b["refusal"]["kind"] in ("order", "no_estimate") \
                    and b["refusal"]["code"] != "IDENTITY_STRING_MISMATCH":
                # pack-independent refusals are the same document but for the calibration version
                self.assertEqual(dict(a, calibration_version=None), dict(b, calibration_version=None), old_pair["name"])

    def test_old_results_replay_byte_for_byte_under_the_old_pack(self):
        old = json.loads((self.root / "tests" / "replay" / "cal_2027_01_l8l12.json").read_text(encoding="utf-8"))
        for pair in old["pairs"]:
            status, out, err = _run(self.root, "aim.deploy.tools.score_order", "--order", "-", "--pack", OLD,
                                    stdin=pair["order_text"])
            stored = json.loads(ss.dumps_document(pair["result"]))
            got = json.loads(out)
            self.assertEqual(got["block_lines"], stored["block_lines"], pair["name"])
            self.assertEqual(got["refusal"], stored["refusal"], pair["name"])
            _same(self, got, stored, pair["name"])
            self.assertEqual((status, err), (ss.exit_status_of(pair["result"]), ""), pair["name"])

    def test_the_new_default_scores_with_its_own_version_and_label(self):
        text = (TREE / "data" / "seat_orders" / "order_l10.json").read_text(encoding="utf-8")
        status, out, _err = _run(self.root, "aim.deploy.tools.score_order", "--order", "-", stdin=text)
        doc = json.loads(out)
        self.assertEqual(status, 0)
        self.assertTrue(doc["calibration_version"].startswith(sd.CALIBRATION_PREFIX_2 + NEW + "@"))
        self.assertEqual(doc["release_label"], "Cal-2027.02")
        self.assertIn("Calibration records: Cal-2027.02. The full release label is in the published table.",
                      doc["block_lines"])
        status, out, _err = _run(self.root, "aim.deploy.tools.score_order", "--list-level", "10")
        self.assertEqual(json.loads(out)["calibration_version"], doc["calibration_version"])
        status, out, _err = _run(self.root, "aim.deploy.tools.score_order", "--list-level", "10", "--pack", OLD)
        self.assertEqual(json.loads(out)["calibration_version"],
                         sd.load_seat_data(pack_id=OLD).calibration_version)

    def test_an_updated_seat_scores_with_the_posterior(self):
        order = _order(UPDATED[1], [(UPDATED[0], 3), (UPDATED[0], 4), (UPDATED[0], 4)])
        new = json.loads(_run(self.root, "aim.deploy.tools.score_order", "--order", "-", stdin=order)[1])
        old = json.loads(_run(self.root, "aim.deploy.tools.score_order", "--order", "-", "--pack", OLD,
                              stdin=order)[1])
        seat = sd.load_seat_data(pack_id=OLD).seats[UPDATED]
        post = PT.posterior(seat.severity, seat.severity_se, seat.severity + 0.1, 0.30)
        self.assertEqual((new["judges"][0]["seat_severity"], new["judges"][0]["seat_se"]),
                         (post["severity"], post["se"]))
        self.assertEqual(old["judges"][0]["seat_severity"], seat.severity)
        self.assertLess(new["se"], old["se"])

    def test_a_retired_seat_is_refused_under_the_new_pack_and_scores_under_the_old(self):
        order = _order(10, [(RETIRED, 4), (RETIRED, 5)])
        status, out, _err = _run(self.root, "aim.deploy.tools.score_order", "--order", "-", stdin=order)
        doc = json.loads(out)
        self.assertEqual((status, doc["scored"], doc["refusal"]["code"], doc["refusal"]["kind"]),
                         (3, False, "SEAT_RETIRED", "order"))
        self.assertIn(NEW, doc["refusal"]["message"])
        self.assertIn("--pack", doc["refusal"]["remedy"])
        status, out, _err = _run(self.root, "aim.deploy.tools.score_order", "--order", "-", "--pack", OLD,
                                 stdin=order)
        doc = json.loads(out)
        self.assertEqual((status, doc["scored"]), (0, True))
        self.assertEqual([w["code"] for w in doc["warnings"]], ["NOT_PICKABLE_AFTER"])
        status, out, _err = _run(self.root, "aim.deploy.tools.score_order", "--order", "-", "--dry-run", stdin=order)
        doc = json.loads(out)
        self.assertEqual((status, doc["would_be_refused"], doc["first_refusal"]["code"]), (3, True, "SEAT_RETIRED"))
        # the retirement keeps the earlier published cutoff
        data = sd.load_seat_data(self.root, pack_id=NEW)
        self.assertEqual({s.not_pickable_after for s in data.seats.values() if s.identity == RETIRED},
                         {"2026-12-28T08:00:00+08:00"})
        self.assertEqual({s.status for s in data.seats.values() if s.identity == RETIRED}, {"retired"})

    def test_a_deprecated_seat_scores_with_a_warning(self):
        order = _order(10, [(DEPRECATED, 4), (DEPRECATED, 5)])
        status, out, _err = _run(self.root, "aim.deploy.tools.score_order", "--order", "-", "--format", "text",
                                 stdin=order)
        self.assertEqual(status, 0)
        self.assertEqual(out.splitlines()[0], "Warning: " + "%s at L10 is deprecated in calibration pack %s. Its "
                         "ratings are still scored, and a later pack may retire it." % (DEPRECATED, NEW))
        status, out, _err = _run(self.root, "aim.deploy.tools.score_order", "--order", "-", "--pack", OLD,
                                 stdin=order)
        self.assertEqual(json.loads(out)["warnings"], [])

    def test_the_picker_never_seats_a_retired_seat(self):
        listing = self.root / "packs" / OLD / "LISTING_EXAMPLE.json"
        args = ["--routes", "packs/%s/ROUTES_HOSTED.json" % NEW, "--listing", listing, "--level", "10",
                "--run-end", "2026-12-24T00:00:00Z", "--seats", "20", "--pack-id", NEW,
                "--pack", "packs/%s/PACK.json" % NEW]
        status, out, err = _run(self.root, "aim.deploy.tools.seat_picker", *args)
        self.assertEqual((status, err), (0, ""), out)
        doc = json.loads(out)
        seated = json.dumps(doc["orders"]["L10"]["seated"])
        self.assertNotIn(RETIRED, seated)
        self.assertIn(RETIRED, [m["identity"] for m in doc["level_members"]])
        self.assertTrue(doc["calibration_version"].startswith(sd.CALIBRATION_PREFIX_2))
        # the old pack, its own files and the same run end: that judge can still be seated
        args = ["--routes", "packs/%s/ROUTES_HOSTED.json" % OLD, "--listing", listing, "--level", "10",
                "--run-end", "2026-12-24T00:00:00Z", "--seats", "20", "--pack-id", OLD,
                "--pack", "packs/%s/CAL_2027_01_L8L12.json" % OLD]
        status, out, err = _run(self.root, "aim.deploy.tools.seat_picker", *args)
        self.assertEqual(status, 0, out)
        self.assertIn(RETIRED, json.dumps(json.loads(out)["orders"]["L10"]["seated"]))

    def test_diff_names_every_change(self):
        status, out, _err = _run(self.root, "aim.deploy.tools.packs", "diff", OLD, NEW)
        doc = json.loads(out)
        self.assertEqual(status, 0)
        self.assertEqual(doc["added"], [])
        self.assertEqual(doc["removed"], [])
        self.assertEqual(sorted({c["identity"] for c in doc["retired"]}), [RETIRED])
        self.assertEqual(sorted({c["identity"] for c in doc["deprecated"]}), [DEPRECATED])
        moved = [c for c in doc["changed"] if "delta_severity" in c]
        self.assertEqual([(c["identity"], c["level"]) for c in moved], [UPDATED])
        self.assertLess(moved[0]["delta_se"], 0)
        self.assertLessEqual(abs(moved[0]["delta_severity"] - (moved[0]["severity_b"] - moved[0]["severity_a"])), 1e-15)

    def test_show_and_status_commands(self):
        doc = json.loads(_run(self.root, "aim.deploy.tools.packs", "show", NEW)[1])
        self.assertEqual((doc["default"], doc["manifest"]["parent_pack_id"]), (True, OLD))
        self.assertEqual(sum(doc["seats_by_level"].values()), 69)
        status, out, _err = _run(self.root, "aim.deploy.tools.packs", "status", NEW, "withdrawn")
        self.assertEqual((status, json.loads(out)["code"]), (4, "ARGUMENT_INVALID"))
        before = (self.root / PI.INDEX_FILE).read_bytes()
        status, out, _err = _run(self.root, "aim.deploy.tools.packs", "status", OLD, "withdrawn")
        self.assertEqual(status, 0)
        verified = json.loads(_run(self.root, "aim.deploy.tools.packs", "verify", "--all")[1])
        self.assertFalse(any(verified["packs"].values()), verified)
        (self.root / PI.INDEX_FILE).write_bytes(before)

    def test_refused_arguments_and_unknown_packs(self):
        for args in ((), ("frob",), ("diff", OLD), ("verify", OLD, "--all"), ("update", "--prior", OLD),
                     ("list", "--root"), ("show", OLD, "--bad")):
            status, out, err = _run(self.root, "aim.deploy.tools.packs", *args)
            self.assertEqual((status, out), (64, ""), args)
            self.assertTrue(err.startswith("packs refused (SC-ARGS): "), args)
        status, out, _err = _run(self.root, "aim.deploy.tools.packs", "show", "no-such-pack")
        self.assertEqual((status, json.loads(out)["code"]), (4, "PACK_UNKNOWN"))
        status, out, _err = _run(self.root, "aim.deploy.tools.score_order", "--order", "-", "--pack", "no-such-pack",
                                 stdin=_order(10, [(DEPRECATED, 4)]))
        doc = json.loads(out)
        self.assertEqual((status, doc["refusal"]["code"], doc["refusal"]["kind"]), (4, "PACK_UNKNOWN", "data"))
        status, out, err = _run(self.root, "aim.deploy.tools.score_order", "--list-level", "10", "--pack")
        self.assertEqual((status, out), (64, ""))


class IngestTests(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = _copy_tree(Path(self.tmp.name) / "tree")

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_failed_ingest_puts_every_file_back(self):
        PT.build_update(self.root, prior=OLD, pack_id="bad-pack", label="Cal-bad", created="2027-01-15",
                        deprecate=[DEPRECATED])
        pack_path = self.root / "packs" / "bad-pack" / "PACK.json"
        pack = json.loads(pack_path.read_text(encoding="utf-8"))
        pack["judge_pool"]["10"] = list(reversed(pack["judge_pool"]["10"]))
        pack_path.write_text(PT.dumps(pack), encoding="utf-8")
        before = {rel: (self.root / rel).read_bytes() for rel in (PI.INDEX_FILE, PT.CHANGELOG_FILE)}
        draft = (self.root / "packs" / "bad-pack" / "MANIFEST.json").read_bytes()
        with self.assertRaises(PT.PackToolError) as caught:
            PT.ingest(self.root, "packs/bad-pack")
        self.assertEqual(caught.exception.code, "PACK_INVALID")
        for rel, raw in before.items():
            self.assertEqual((self.root / rel).read_bytes(), raw, rel)
        self.assertEqual((self.root / "packs" / "bad-pack" / "MANIFEST.json").read_bytes(), draft)
        self.assertFalse((self.root / "packs" / "bad-pack" / "SHA256SUMS").exists())
        self.assertFalse((self.root / "tests" / "replay" / "bad-pack.json").exists())
        self.assertEqual(PT.verify(self.root), {OLD: [], "rc-frozen-20261025-l8l12": [], R4: [],
                                                "cal_2027_01_b9offset_only_r5": []})

    def test_ingest_refuses_a_folder_outside_packs_and_a_known_id(self):
        with self.assertRaises(PT.PackToolError):
            PT.ingest(self.root, "packs/" + OLD)
        PT.build_update(self.root, prior=OLD, pack_id="elsewhere", label="Cal-x", created="2027-01-15",
                        deprecate=[DEPRECATED], out=self.root / "candidate")
        with self.assertRaises(PT.PackToolError) as caught:
            PT.ingest(self.root, self.root / "candidate")
        self.assertEqual(caught.exception.code, "MANIFEST_INVALID")

    def test_a_judge_is_added_by_data_alone(self):
        code_before = _code_digests(self.root)
        pid = "cal_add_l8l12"
        folder = self.root / "packs" / pid
        folder.mkdir()
        _i, _e, m, _s = PI.load_chain(self.root, OLD)
        steps = json.loads((self.root / "data" / "step_values_cal_2027_01.json").read_text(encoding="utf-8"))
        template = "amazon-ergo-1-0"
        steps["identities"][ADDED] = copy.deepcopy(steps["identities"][template])
        steps["identities"] = dict(sorted(steps["identities"].items()))
        step_text = PT.dumps(steps)
        (folder / "STEP_VALUES.json").write_text(step_text, encoding="utf-8")
        step_sha = hashlib.sha256(step_text.encode("utf-8")).hexdigest()
        table = json.loads((self.root / "ui" / "severity_table" / "PUBLISHED_SEVERITY_TABLE.json").read_text(encoding="utf-8"))
        rel = copy.deepcopy(table["calibrations"]["releases"][1])
        rows = rel["rows"]
        row = copy.deepcopy([r for r in rows if (r["identity"], r["order"]) == (template, 11)][0])
        low = min(r["mcpk"] for r in rows if r["seatable"] and r["order"] == 11)
        row.update(identity=ADDED, mcpk=low - 0.5, mcpk_se=0.5, family_group="unknown", not_pickable_after=None)
        rows.append(row)
        PT._rank_rows(rows, sd.LEVELS)
        rel.update(release_no=3, release_id=pid, release_label="Cal-add", prior_release_no=2)
        table["calibrations"]["releases"].append(rel)
        table_text = PT.dumps(table)
        (folder / "TABLE.json").write_text(table_text, encoding="utf-8")
        pack = json.loads((self.root / m["files"]["pack"]["path"]).read_text(encoding="utf-8"))
        pack["judges"].append({"id": ADDED, "family": "unknown",
                               "levels": {"11": {"pool_position": 0, "tie_group": 0, "mcpk": 0.0, "mcpk_se": 0.0,
                                                 "seat_scoring": "SCORED"}}})
        rules = pack["pool_seating"]["seat_rules"]
        rules["pcm_frame"] = "packs/%s/STEP_VALUES.json sha256 %s" % (pid, step_sha)
        rules["pcm_frame_judges"] = sorted(rules["pcm_frame_judges"] + [ADDED])
        pack["pins"] = {"published_table_sha256": hashlib.sha256(table_text.encode("utf-8")).hexdigest(),
                        "step_values_sha256": step_sha}
        PT._pack_order(pack, rows, sd.LEVELS)
        (folder / "PACK.json").write_text(PT.dumps(pack), encoding="utf-8")
        routes = json.loads((self.root / m["files"]["routes"]["path"]).read_text(encoding="utf-8"))
        routes["routes"][ADDED] = {"provider": "hosted", "model_id": ADDED}
        (folder / "ROUTES.json").write_text(PT.dumps(routes), encoding="utf-8")
        draft = dict(copy.deepcopy(m), pack_id=pid, release_label="Cal-add", release_no=3, created="2027-02-01",
                     parent_pack_id=OLD, update_method="add_only", calibration_version_format="2",
                     changelog=["Added %s at L11." % ADDED])
        draft["expected"] = dict(m["expected"], n_entries=102, n_seatable=70, n_scored=67, n_identities=21)
        draft["files"] = {"step_values": {"path": "packs/%s/STEP_VALUES.json" % pid, "schema": sd.STEP_SCHEMA},
                          "table": {"path": "packs/%s/TABLE.json" % pid, "release_no": 3},
                          "pack": {"path": "packs/%s/PACK.json" % pid}, "routes": {"path": "packs/%s/ROUTES.json" % pid}}
        (folder / "MANIFEST.json").write_text(PT.dumps(draft), encoding="utf-8")
        status, out, err = _run(self.root, "aim.deploy.tools.packs", "ingest", "packs/" + pid)
        self.assertEqual((status, err), (0, ""), out)
        self.assertEqual(_code_digests(self.root), code_before)
        order = _order(11, [(ADDED, 4), (ADDED, 5), (ADDED, 4)])
        status, out, _err = _run(self.root, "aim.deploy.tools.score_order", "--order", "-", "--pack", pid, stdin=order)
        doc = json.loads(out)
        self.assertEqual((status, doc["scored"]), (0, True), out)
        self.assertEqual(doc["judges"][0]["rank_within_order"], doc["judges"][0]["n_at_level"])
        status, out, _err = _run(self.root, "aim.deploy.tools.score_order", "--order", "-", stdin=order)
        self.assertEqual(json.loads(out)["refusal"]["code"], "IDENTITY_UNKNOWN")
        diff = PT.diff(self.root, OLD, pid)
        self.assertEqual(diff["added"], [{"identity": ADDED, "level": 11}])
        self.assertEqual(PT.verify(self.root)[pid], [])


if __name__ == "__main__":
    unittest.main()
