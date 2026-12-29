"""Tests of the command aim.deploy.tools.seat_picker: one level, the cutoffs one second before, at and after, the skip
of a seat with no seat standard error, failover, the family rule, the argument rules, the pauses, the output keys and
the README command. Standard library unittest only; no network, no clock, no key. Instants come from the data files
and from the README command."""
import os as _os_packs
import tempfile as _tempfile_packs
_AIM_PACKS_EMPTY = _tempfile_packs.mkdtemp(prefix="aim-packs-empty-")
import atexit as _atexit_packs
import shutil as _shutil_packs
_atexit_packs.register(_shutil_packs.rmtree, _AIM_PACKS_EMPTY, True)
_os_packs.environ["AIM_PACKS_DIR"] = _AIM_PACKS_EMPTY
import io
import json
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))
sys.path.insert(0, str(TREE / "tests"))

import seat_checks                              # noqa: E402
from aim.deploy import pool_pack as PP          # noqa: E402
from aim.deploy import pool_wiring as PF        # noqa: E402
from aim.deploy import seat_data as sd          # noqa: E402
from aim.deploy import seat_pack_check as SPC   # noqa: E402
from aim.deploy import seat_scoring as ss       # noqa: E402
from aim.deploy.tools import seat_picker        # noqa: E402

PACK_DIR = TREE / "packs" / "cal_2027_01_l8l12"
PACK = PACK_DIR / "CAL_2027_01_L8L12.json"
ROUTES = PACK_DIR / "ROUTES_HOSTED.json"
LISTING = PACK_DIR / "LISTING_EXAMPLE.json"
ENV = {"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1", "AIM_PACKS_DIR": _AIM_PACKS_EMPTY,
       "AIM_CALIBRATION_NOW_UTC": "2026-12-28T12:00:00Z"}
COMMAND_START = "python3 -B -m aim.deploy.tools.seat_picker "
PC_1 = "SEAT_PACK_INVALID: the pack or the routes file cannot be used, or the pack, the routes file and the published table do not describe the same seats."
PC_3 = "ONE_LEVEL_ONLY: the Cal-2027.01 picker seats one level per order; 2 levels were given."
PC_4 = ("SEAT_SE_MISSING: llama-3.3-70b at L10 has no seat standard error, so the scorer would refuse its ratings. "
        "Skipped.")
PC_5 = "SAME_FAMILY_GROUP: NVIDIA"
PC_6 = "This seating is a location-and-range seat order from a calibration pack. It makes no level claim."
PC_7 = ("5 seats were asked for at L9 and 4 were seated. No other judge of the level can be seated under the family "
        "rule, the cutoffs and the listing.")
PC_8 = '--listing must name a readable JSON file of the form {"data": [{"id": "MODEL_ID"}]}'
PC_9 = "seat_picker refused (SC-ARGS): {msg}. Exit 64; nothing was read."
PC_10 = "--level must be one integer"
# a word that stands nowhere in the tree; built from parts so that this file does not hold it either
MARKER = "".join(("qz", "vw", "kx", "jq"))
NO_NUMPY = ("import sys\nsys.modules['numpy'] = None\nfrom aim.deploy.tools import seat_picker\n"
            "sys.exit(seat_picker.main(sys.argv[1:]))\n")
AVAILABLE_AFTER_THE_LAST_CUTOFF = {8: 15, 9: 5, 10: 12, 11: 14, 12: 11}


def _utc_text(when):
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _instant(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def _readme_command():
    lines = [line for line in (TREE / "README.md").read_text(encoding="utf-8").splitlines()
             if line.startswith(COMMAND_START)]
    assert len(lines) == 1, lines
    return shlex.split(lines[0])


def _readme_run_end():
    words = _readme_command()
    return words[words.index("--run-end") + 1]


def _main(args):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        status = seat_picker.main([str(a) for a in args])
    text = out.getvalue()
    return status, (json.loads(text) if text else None), err.getvalue(), text


def _args(level, run_end, *, seats=None, drop=(), pack=PACK, routes=ROUTES, listing=LISTING):
    args = ["--pack", pack, "--routes", routes, "--listing", listing, "--level", level, "--run-end", run_end,
            "--pack-id", "cal_2027_01_l8l12"]
    if seats is not None:
        args += ["--seats", seats]
    if drop:
        args += ["--drop", ",".join(drop)]
    return args


def _keys_at_any_depth(value):
    if isinstance(value, dict):
        for key, inner in value.items():
            yield key
            yield from _keys_at_any_depth(inner)
    elif isinstance(value, list):
        for inner in value:
            yield from _keys_at_any_depth(inner)


def _values_of(value, key):
    if isinstance(value, dict):
        for k, inner in value.items():
            if k == key:
                yield inner
            yield from _values_of(inner, key)
    elif isinstance(value, list):
        for inner in value:
            yield from _values_of(inner, key)


class SeatPickerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = sd.load_seat_data(pack_id="cal_2027_01_l8l12")
        cls.pack = PP.load_pack(PACK)
        cls.routes = PF.load_routes(ROUTES)
        cls.run_end = _readme_run_end()

    def _members(self, level):
        return sorted((s for s in self.data.seats.values() if s.level == level), key=lambda s: s.rank_within_order)

    def _model_ids_above(self, level, rank, keep=()):
        return [self.routes[s.identity]["model_id"] for s in self._members(level)
                if s.rank_within_order < rank and s.identity not in keep]

    def _seat(self, level, run_end=None, **kw):
        status, doc, err, _text = _main(_args(level, run_end or self.run_end, **kw))
        self.assertEqual(err, "")
        return status, doc

    def _tree_copy(self, root):
        root = Path(root)
        shutil.copytree(TREE / "aim", root / "aim", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(TREE / "data", root / "data")
        shutil.copytree(TREE / "ui" / "severity_table", root / "ui" / "severity_table")
        shutil.copytree(TREE / "packs", root / "packs")
        return root

    def _cli(self, cwd, args):
        out = subprocess.run([sys.executable, "-B", "-m", "aim.deploy.tools.seat_picker"] + [str(a) for a in args],
                             cwd=str(cwd), capture_output=True, env=ENV)
        return out.returncode, out.stdout.decode("utf-8"), out.stderr.decode("utf-8")

    def test_seats_rank_1_at_each_level_at_the_fixed_instant(self):
        for level in sd.LEVELS:
            status, doc = self._seat(level)
            self.assertEqual(status, 0, level)
            rank_1 = self._members(level)[0]
            self.assertEqual(rank_1.rank_within_order, 1)
            self.assertEqual(doc["orders"]["L%d" % level]["seated"], [rank_1.identity])
            self.assertEqual(doc["order_status"][str(level)]["status"], PF.ORDER_OK)
            self.assertEqual(doc["levels"], [level])

    def test_one_level_only(self):
        status, doc = self._seat("10,11")
        self.assertEqual(status, 3)
        self.assertEqual(doc["pause"], SPC.ONE_LEVEL_ONLY)
        self.assertEqual(doc["detail"], PC_3)
        for k in ("10", "11"):
            reason = doc["order_status"][k]["reason"]
            self.assertEqual(reason.count(SPC.ONE_LEVEL_ONLY), 1, reason)
            self.assertIn("(" + PC_3 + ")", reason)
        status, doc = self._seat("8,9,10")
        self.assertEqual((status, doc["pause"]), (3, SPC.ONE_LEVEL_ONLY))
        self.assertEqual(doc["detail"], PC_3.replace(" 2 levels ", " 3 levels "))
        self.assertNotIn("orders", doc)

    def test_repeated_level_flag_is_refused_as_arguments(self):
        missing = TREE / "no_such_folder"
        args = _args(10, self.run_end, pack=missing / "a.json", routes=missing / "b.json",
                     listing=missing / "c.json") + ["--level", "11"]
        with mock.patch.object(sd, "load_seat_data", side_effect=AssertionError("read")):
            status, doc, err, text = _main(args)
        self.assertEqual(status, 64)
        self.assertEqual(text, "")
        self.assertEqual(err, PC_9.replace("{msg}", "--level given twice") + "\n")
        # a part is an integer only when written in ASCII digits (a superscript two and Arabic-Indic ten are not)
        for level in ("abc", "10,x", "10,", "1_0", " 10", "\u00b2", "\u0661\u0660"):
            with mock.patch.object(sd, "load_seat_data", side_effect=AssertionError("read")):
                status, doc, err, text = _main(_args(level, self.run_end))
            self.assertEqual((status, text), (64, ""), level)
            self.assertEqual(err, PC_9.replace("{msg}", PC_10) + "\n", level)
        self.assertEqual(err, "seat_picker refused (SC-ARGS): --level must be one integer. Exit 64; "
                              "nothing was read.\n")
        for seats in ("0", "00", "-1", "x", "1_0", " 2", "\u00b2", "\u0661", "9" * 5000):
            with mock.patch.object(sd, "load_seat_data", side_effect=AssertionError("read")):
                status, doc, err, text = _main(_args(10, self.run_end, seats=seats))
            self.assertEqual((status, text), (64, ""), seats[:9])
            self.assertEqual(err, PC_9.replace("{msg}", "--seats must be an integer >= 1") + "\n", seats[:9])
        for args, msg in ((_args("\u00b2", self.run_end), PC_10),
                          (_args(10, self.run_end, seats="\u00b2"), "--seats must be an integer >= 1"),
                          (_args(10, self.run_end, seats="0"), "--seats must be an integer >= 1")):
            status, out, err = self._cli(TREE, args)
            self.assertNotIn("Traceback", err)
            self.assertEqual((status, out, err), (64, "", PC_9.replace("{msg}", msg) + "\n"))

    def test_listing_that_cannot_be_used_is_refused_as_arguments(self):
        want = PC_9.replace("{msg}", PC_8) + "\n"
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / MARKER
            folder.mkdir()
            cases = {"(a) a path that names no file": folder / (MARKER + "_none.json")}
            (folder / (MARKER + "_folder.json")).mkdir()
            cases["(b) a folder"] = folder / (MARKER + "_folder.json")
            raw = {"(b) bytes that are not UTF-8": b'\xff\xfe{"data": []}',
                   "(b) text that is not JSON": ('{"data": [{"id": "' + MARKER).encode("utf-8"),
                   "(b) a document nested deeper than the parser takes": b'{"data": ' + b"[" * 100000 + b"]" * 100000
                   + b"}",
                   "(b) a right-shaped listing that starts with a byte order mark": b"\xef\xbb\xbf" + LISTING.read_bytes()}
            shapes = {"(c) a list": [], "(c) an object with no data": {"note": MARKER},
                      "(c) a data that is null": {"data": None}, "(c) a data that is an object": {"data": {}},
                      "(c) a data list with a string in it": {"data": [MARKER]},
                      "(c) an entry with no id": {"data": [{"name": MARKER}]},
                      "(c) an entry whose id is a number": {"data": [{"id": 7}]}}
            for n, (name, value) in enumerate(list(raw.items()) + [(k, json.dumps(v).encode("utf-8"))
                                                                    for k, v in shapes.items()]):
                cases[name] = folder / ("%s_%d.json" % (MARKER, n))
                cases[name].write_bytes(value)
            self.assertEqual(len(cases), 13)
            missing = folder / (MARKER + "_none.json")
            # the listing is the last argument check: with another bad value as well, that value's message is given
            for bad, msg in (({"run_end": self.run_end[:-1]}, "--run-end needs a zone"),
                             ({"run_end": "x"}, "--run-end must be an ISO instant"),
                             ({"level": "x"}, PC_10), ({"seats": "0"}, "--seats must be an integer >= 1")):
                values = dict({"level": 10, "run_end": self.run_end}, **bad)
                args = _args(values.pop("level"), values.pop("run_end"), listing=missing, **values)
                self.assertEqual(self._cli(TREE, args), (64, "", PC_9.replace("{msg}", msg) + "\n"), msg)
            for name, listing in cases.items():
                for kw in ({}, {"pack": missing, "routes": missing}):
                    status, out, err = self._cli(TREE, _args(10, self.run_end, listing=listing, **kw))
                    self.assertEqual((status, out, err), (64, "", want), (name, kw))
                    self.assertNotIn("Traceback", err)
                    self.assertNotIn(MARKER, out + err)
                    self.assertNotIn(tmp, out + err)
                with mock.patch.object(sd, "load_seat_data", side_effect=AssertionError("read")), \
                        mock.patch.object(PP, "load_pack", side_effect=AssertionError("read")), \
                        mock.patch.object(PF, "load_routes", side_effect=AssertionError("read")):
                    status, doc, err, text = _main(_args(10, self.run_end, listing=listing))
                self.assertEqual((status, text, err), (64, "", want), name)
            # (d) the marker word stands nowhere in the tree
            for path in TREE.rglob("*"):
                if path.is_file():
                    self.assertNotIn(MARKER.encode("utf-8"), path.read_bytes(), path.name)
            # a copy of the tree with a changed table: the listing is still refused first, so nothing else was read
            root = self._tree_copy(Path(tmp) / "tree")
            table = root / "ui" / "severity_table" / "PUBLISHED_SEVERITY_TABLE.json"
            table.write_bytes(table.read_bytes() + b"\n")
            relative = dict(pack=PACK.relative_to(TREE), routes=ROUTES.relative_to(TREE))
            self.assertEqual(self._cli(root, _args(10, self.run_end, listing=missing, **relative)), (64, "", want))
            self.assertEqual(self._cli(root, _args(10, self.run_end, listing=LISTING.relative_to(TREE),
                                                   **relative))[0], 4)
            # not refused as arguments: an empty data list, and keys beside data and beside an id
            empty = folder / "empty.json"
            empty.write_text(json.dumps({"data": []}), encoding="utf-8")
            status, doc, err, text = _main(_args(10, self.run_end, listing=empty))
            self.assertEqual((status, err), (3, ""))
            self.assertIn("pause", doc)
            listed = json.loads(LISTING.read_text(encoding="utf-8"))
            listed["more"] = {"kept": True}
            listed["data"] = [dict(entry, created=1) for entry in listed["data"]]
            extra = folder / "extra.json"
            extra.write_text(json.dumps(listed), encoding="utf-8")
            status, doc, err, text = _main(_args(10, self.run_end, listing=extra))
            self.assertEqual((status, err), (0, ""))
            self.assertEqual(doc["orders"]["L10"]["seated"], [self._members(10)[0].identity])

    def test_picker_without_numpy_exits_5_with_the_refusal_document(self):
        want = ss.refusal_document("SCORER_UNAVAILABLE", calibration_version=self.data.calibration_version)
        self.assertEqual(want["refusal"]["code"], "SCORER_UNAVAILABLE")
        self.assertEqual((want["refusal"]["kind"], want["refusal"]["exit_status"]), ("environment", 5))
        self.assertEqual(want["refusal"]["message"], sd.REFUSALS["SCORER_UNAVAILABLE"][1])
        self.assertEqual(want["refusal"]["remedy"], sd.REFUSALS["SCORER_UNAVAILABLE"][2])
        for args, version in ((_readme_command()[4:], sd.load_seat_data().calibration_version),
                              (_args("10,11", self.run_end), self.data.calibration_version)):
            want = ss.refusal_document("SCORER_UNAVAILABLE", calibration_version=version)
            out = subprocess.run([sys.executable, "-B", "-c", NO_NUMPY] + [str(a) for a in args], cwd=str(TREE),
                                 capture_output=True, text=True, env=ENV)
            self.assertNotIn("Traceback", out.stderr)
            self.assertEqual((out.returncode, out.stderr), (5, ""))
            self.assertEqual(out.stdout, ss.dumps_document(want))
            doc = json.loads(out.stdout)
            self.assertEqual(doc["refusal"]["code"], "SCORER_UNAVAILABLE")
        # the listing check comes first: a --listing that names no file is refused as arguments, also here
        args = _args(10, self.run_end, listing=TREE / "packs" / "no_such_listing.json")
        out = subprocess.run([sys.executable, "-B", "-c", NO_NUMPY] + [str(a) for a in args], cwd=str(TREE),
                             capture_output=True, text=True, env=ENV)
        self.assertEqual((out.returncode, out.stdout, out.stderr), (64, "", PC_9.replace("{msg}", PC_8) + "\n"))
        # an import error that is not about numpy is a fault of the tree: it is raised, not given as this refusal
        other = NO_NUMPY.replace("sys.modules['numpy']", "sys.modules['aim.deploy.pool_wiring']")
        out = subprocess.run([sys.executable, "-B", "-c", other] + _readme_command()[4:], cwd=str(TREE),
                             capture_output=True, text=True, env=ENV)
        self.assertEqual((out.returncode, out.stdout), (1, ""))
        self.assertNotIn("SCORER_UNAVAILABLE", out.stdout + out.stderr)
        self.assertIn("aim.deploy.pool_wiring", out.stderr.splitlines()[-1])

    def test_level_outside_8_to_12_is_not_offered(self):
        for level in (7, 13):
            status, doc = self._seat(level)
            self.assertEqual(status, 3)
            self.assertEqual(doc["pause"], PF.LEVEL_NOT_OFFERED)
            self.assertEqual(doc["order_status"][str(level)]["status"], PF.ORDER_NOT_OFFERED)
            self.assertNotIn("orders", doc)

    def test_run_end_needs_a_zone(self):
        naive = self.run_end[:-1]
        self.assertEqual(_instant(self.run_end).tzinfo, timezone.utc)
        status, doc, err, text = _main(_args(10, naive))
        self.assertEqual((status, text), (64, ""))
        self.assertIn("--run-end needs a zone", err)

    def test_cutoff_one_second_before_at_and_after(self):
        cases = 0
        with_cutoff = sorted(i for i, r in self.routes.items() if r["removes_at"] is not None)
        self.assertEqual(len(with_cutoff), 3)
        for identity in with_cutoff:
            seat = min((s for s in self.data.seats.values() if s.identity == identity and s.seat_scoring == "SCORED"),
                       key=lambda s: s.rank_within_order)
            level = seat.level
            companion = next(s for s in self._members(level)
                             if s.identity != identity and s.seat_scoring == "SCORED"
                             and s.family_group != seat.family_group and s.not_pickable_after is None)
            drop = self._model_ids_above(level, seat.rank_within_order, keep=(companion.identity,))
            instant = _instant(self.routes[identity]["removes_at"])
            self.assertEqual(instant, datetime.fromisoformat(seat.not_pickable_after))
            for offset in (-1, 0, 1):
                run_end = _utc_text(instant + timedelta(seconds=offset))
                status, doc = self._seat(level, run_end, seats=2, drop=drop)
                self.assertEqual(status, 0)
                report = doc["orders"]["L%d" % level]
                self.assertIn(companion.identity, report["seated"])
                if offset < 0:
                    self.assertEqual(sorted(report["seated"]), sorted([companion.identity, identity]))
                else:
                    self.assertNotIn(identity, report["seated"])
                    (skip,) = [s for s in report["skipped"] if s["judge_id"] == identity]
                    self.assertTrue(skip["reason"].startswith(PF.SKIP_REMOVES_BEFORE_RUN_END + ": "))
                cases += 1
        self.assertEqual(cases, 9)

    def test_available_counts_after_the_last_cutoff(self):
        last = max(_instant(r["removes_at"]) for r in self.routes.values() if r["removes_at"] is not None)
        run_end = _utc_text(last + timedelta(seconds=1))
        rules = PP.rules_from_pack(self.pack)
        listed = PF.listing_from_file(LISTING)
        counts = {}
        for level in sd.LEVELS:
            design = PF.build_design(self.pack, [level], self.routes, seats=1, rules=rules)
            available = PF.deploy_availability(design, self.routes, listed, rules, run_end=run_end)
            counts[level] = sum(1 for s in self._members(level) if available(s.identity) is None)
        self.assertEqual(counts, AVAILABLE_AFTER_THE_LAST_CUTOFF)

    def test_picker_skips_cells_without_seat_se(self):
        for level in (9, 10, 11):
            (refused,) = [s for s in self._members(level) if s.seat_scoring == "REFUSED"]
            status, doc = self._seat(level)
            self.assertEqual(status, 0)
            self.assertEqual(doc["orders"]["L%d" % level]["skipped"], [])
            (member,) = [m for m in doc["level_members"] if m["identity"] == refused.identity]
            self.assertEqual((member["seat_scoring"], member["rank"]), ("REFUSED", refused.rank_within_order))
            status, doc = self._seat(level, drop=self._model_ids_above(level, refused.rank_within_order))
            self.assertEqual(status, 0)
            report = doc["orders"]["L%d" % level]
            (skip,) = [s for s in report["skipped"] if s["judge_id"] == refused.identity]
            self.assertEqual(skip["reason"], PC_4.replace(" at L10 ", " at L%d " % level))
            nxt = next(s for s in self._members(level)
                       if s.rank_within_order > refused.rank_within_order and s.seat_scoring == "SCORED")
            self.assertEqual(report["seated"], [nxt.identity])
        self.assertEqual(skip["reason"].replace(" at L11 ", " at L10 "), PC_4)

    def test_output_has_no_priority_skipped_key(self):
        outputs = [self._seat(10)[1], self._seat(9, seats=5)[1], self._seat("10,11")[1], self._seat(13)[1]]
        for doc in outputs:
            self.assertNotIn("priority_skipped", set(_keys_at_any_depth(doc)))

    def test_failover_takes_the_next_rank(self):
        for level in sd.LEVELS:
            members = self._members(level)
            status, doc = self._seat(level, drop=[self.routes[members[0].identity]["model_id"]])
            self.assertEqual(status, 0)
            report = doc["orders"]["L%d" % level]
            nxt = next(s for s in members[1:] if s.seat_scoring == "SCORED")
            self.assertEqual(report["seated"], [nxt.identity])
            self.assertEqual(report["skipped"][0]["judge_id"], members[0].identity)
            self.assertTrue(report["skipped"][0]["reason"].startswith("NOT_LISTED: "))

    def test_default_is_one_seat(self):
        for level in sd.LEVELS:
            status, doc = self._seat(level)
            self.assertEqual(status, 0)
            self.assertEqual((doc["seats_asked"], doc["seats_seated"], doc["seats_per_order"]), (1, 1, 1))
            self.assertEqual(len(doc["orders"]["L%d" % level]["seated"]), 1)
            self.assertEqual(doc["seats_note"], "")

    def test_two_seats_never_share_a_family_group(self):
        family_skips = 0
        for level in sd.LEVELS:
            group = {s.identity: s.family_group for s in self._members(level)}
            for seats in (2, 3, 5):
                status, doc = self._seat(level, seats=seats)
                self.assertEqual(status, 0)
                report = doc["orders"]["L%d" % level]
                groups = [group[i] for i in report["seated"]]
                self.assertEqual(len(groups), len(set(groups)), (level, seats))
                family_skips += sum(1 for s in report["skipped"] if "(SAME_FAMILY_GROUP: " in s["reason"])
                pairs = report["never_together"]
                self.assertEqual(pairs, SPC.family_pairs(level, self.data))
        self.assertGreater(family_skips, 0)
        self.assertIn(PC_5, [p["reason"] for p in SPC.family_pairs(8, self.data)])

    def test_family_rule_adds_nothing_with_one_seat(self):
        rules = PP.rules_from_pack(self.pack)
        listed = PF.listing_from_file(LISTING)
        for level in sd.LEVELS:
            got = SPC.seat_one_level(self.pack, self.routes, listed, self.data, level=level, seats=1,
                                     run_end=self.run_end)
            self.assertEqual(got["design"]["judge_pool"]["orders"][str(level)]["never_together"], [])
            design = PF.build_design(self.pack, [level], self.routes, seats=1, rules=rules)
            plain = PF.launch(design, self.routes, listed, rules=rules, run_end=self.run_end)
            self.assertEqual(got["seating"]["seated"], plain["seated"])
            self.assertEqual(got["design"], design)
        self.assertNotEqual(SPC.family_pairs(8, self.data), [])

    def test_fewer_seats_than_asked_is_reported(self):
        status, doc = self._seat(9, seats=5)
        self.assertEqual(status, 0)
        seated = doc["orders"]["L9"]["seated"]
        self.assertEqual(doc["seats_asked"], 5)
        self.assertEqual(doc["seats_seated"], len(seated))
        self.assertLess(len(seated), 5)
        self.assertEqual(doc["seats_note"], PC_7)
        status, doc = self._seat(9, seats=1)
        self.assertEqual((status, doc["seats_note"]), (0, ""))

    def test_unknown_group_is_its_own_family(self):
        def seat(identity, rank, group):
            return SimpleNamespace(identity=identity, level=10, rank_within_order=rank, family_group=group)
        seats = [seat("u-one", 1, "unknown"), seat("g-one", 2, "group-01"), seat("u-two", 3, "unknown"),
                 seat("g-two", 4, "group-01"), seat("h-one", 5, "group-02")]
        fake = SimpleNamespace(seats={(s.identity, s.level): s for s in seats})
        pairs = SPC.family_pairs(10, fake)
        self.assertEqual(pairs, [{"judges": ["u-one", "u-two"], "reason": "SAME_FAMILY_GROUP: unknown"},
                                 {"judges": ["g-one", "g-two"], "reason": "SAME_FAMILY_GROUP: group-01"}])
        unknown = {s.identity for s in self.data.seats.values() if s.family_group == "unknown"}
        self.assertEqual(len(unknown), 1)
        for level in sd.LEVELS:
            for pair in SPC.family_pairs(level, self.data):
                self.assertEqual(set(pair["judges"]) & unknown, set())

    def test_changed_pack_or_table_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            pack = json.loads(PACK.read_text(encoding="utf-8"))
            pack["judges"][0]["levels"][next(iter(pack["judges"][0]["levels"]))]["mcpk_se"] += 1e-9
            changed_pack = Path(tmp) / "pack.json"
            changed_pack.write_text(json.dumps(pack, indent=1) + "\n", encoding="utf-8")
            routes = json.loads(ROUTES.read_text(encoding="utf-8"))
            first = next(iter(routes["routes"]))
            routes["routes"][first]["model_id"] += "-x"
            changed_routes = Path(tmp) / "routes.json"
            changed_routes.write_text(json.dumps(routes, indent=1) + "\n", encoding="utf-8")
            not_json = Path(tmp) / "not.json"
            not_json.write_text("{", encoding="utf-8")
            cases = [{"pack": changed_pack}, {"routes": changed_routes}, {"pack": not_json},
                     {"routes": Path(tmp) / "missing.json"}]
            # files the unchanged loaders stop on with an error other than OSError or ValueError
            wrong = {}
            rules = json.loads(PACK.read_text(encoding="utf-8"))["pool_seating"]["seat_rules"]
            for key in sorted(k for k, v in rules.items() if isinstance(v, list)):
                pack = json.loads(PACK.read_text(encoding="utf-8"))
                pack["pool_seating"]["seat_rules"][key] = [None]
                wrong["pack_%s_null" % key] = ("pack", json.dumps(pack).encode("utf-8"))
            pack = json.loads(PACK.read_text(encoding="utf-8"))
            pack["pool_seating"]["seat_rules"]["offered_levels"] = [float("inf")]
            wrong["pack_offered_levels_infinity"] = ("pack", json.dumps(pack).encode("utf-8"))
            for n, value in enumerate(([1], "abc", 7)):
                routes = json.loads(ROUTES.read_text(encoding="utf-8"))
                routes["routes"] = value
                wrong["routes_%d" % n] = ("routes", json.dumps(routes).encode("utf-8"))
            for flag in ("pack", "routes"):
                wrong[flag + "_nested"] = (flag, b"[" * 100000 + b"]" * 100000)
            self.assertGreaterEqual(len(wrong), 9)
            for name, (flag, raw) in wrong.items():
                path = Path(tmp) / (name + ".json")
                path.write_bytes(raw)
                cases.append({flag: path})
                status, out, err = self._cli(TREE, _args(10, self.run_end, **{flag: path}))
                self.assertNotIn("Traceback", err)
                self.assertEqual((status, err), (3, ""), name)
                doc = json.loads(out)
                self.assertEqual((doc["pause"], doc["detail"]), (SPC.SEAT_PACK_INVALID, PC_1), name)
            for kw in cases:
                status, doc = self._seat(10, **kw)
                self.assertEqual(status, 3, kw)
                self.assertEqual((doc["pause"], doc["detail"]), (SPC.SEAT_PACK_INVALID, PC_1))
                self.assertNotIn("orders", doc)
                for state in doc.get("order_status", {}).values():
                    self.assertEqual(state["reason"].count(SPC.SEAT_PACK_INVALID), 1, state["reason"])
                    self.assertIn("(" + PC_1 + ")", state["reason"])
            self.assertIn("order_status", self._seat(10, pack=changed_pack)[1])
            pack = json.loads(PACK.read_text(encoding="utf-8"))
            pool = pack["judge_pool"]["10"]
            pool[0], pool[1] = pool[1], pool[0]
            reordered = Path(tmp) / "reordered.json"
            reordered.write_text(json.dumps(pack, indent=1) + "\n", encoding="utf-8")
            status, doc = self._seat(10, pack=reordered)
            self.assertEqual((status, doc["pause"]), (3, SPC.POOL_RANKING_MISMATCH))
            reason = doc["order_status"]["10"]["reason"]
            self.assertEqual(reason.count(SPC.POOL_RANKING_MISMATCH), 1, reason)
            self.assertIn("(" + doc["detail"] + ")", reason)
            root = self._tree_copy(Path(tmp) / "tree")
            table = root / "ui" / "severity_table" / "PUBLISHED_SEVERITY_TABLE.json"
            table.write_bytes(table.read_bytes() + b"\n")
            status, out, err = self._cli(root, _args(10, self.run_end, pack=PACK.relative_to(TREE),
                                                     routes=ROUTES.relative_to(TREE),
                                                     listing=LISTING.relative_to(TREE)))
            self.assertEqual((status, err), (4, ""))
            doc = json.loads(out)
            self.assertEqual(doc["refusal"]["code"], "SEAT_DATA_PIN_MISMATCH")
            self.assertEqual(doc["refusal"]["file"], "ui/severity_table/PUBLISHED_SEVERITY_TABLE.json")

    def test_picker_output_carries_mcpk_note_and_no_level_claim(self):
        outputs = [_main(_args(level, self.run_end, seats=seats))
                   for level in sd.LEVELS for seats in (1, 2)]
        outputs += [_main(_args("10,11", self.run_end)), _main(_args(13, self.run_end))]
        sentences = seat_checks.mcpk_sentences(self.data)
        for _status, doc, _err, text in outputs:
            keys = set(_keys_at_any_depth(doc))
            for barred in ("cuts", "cut_se", "level_claim"):
                self.assertNotIn(barred, keys)
            self.assertEqual(doc["status"], PF.STATUS)
            self.assertTrue(doc["status"].startswith("UNCERTIFIED"))
            labels = list(_values_of(doc, "level_label"))
            self.assertTrue(labels)
            self.assertEqual(set(labels), {PF.LEVEL_UNCERTIFIED})
            inner = PF.LEVEL_UNCERTIFIED[len("UN"):]
            self.assertEqual(text.count(inner), text.count(PF.LEVEL_UNCERTIFIED))
            self.assertEqual(doc["seat_note"], PC_6)
            self.assertEqual(doc["mcpk_note"], self.data.mcpk_note)
            for sentence in sentences:
                self.assertIn(sentence, doc["mcpk_note"])

    def test_picker_output_has_schema_and_calibration_version(self):
        status, doc = self._seat(10)
        order = (TREE / "data" / "seat_orders" / "order_l10.json").read_text(encoding="utf-8")
        result = ss.score_order_document(order, data=self.data)
        self.assertEqual(doc["schema"], "aim.deploy.seat_picker.v1")
        self.assertEqual(doc["calibration_version"], result["calibration_version"])
        self.assertEqual(doc["calibration_version"], self.data.calibration_version)
        self.assertEqual(self._seat("10,11")[1]["calibration_version"], result["calibration_version"])
        with tempfile.TemporaryDirectory() as tmp:
            root = self._tree_copy(tmp)
            step = root / "data" / "step_values_cal_2027_01.json"
            step.write_bytes(step.read_bytes().replace(b"\n", b"\n ", 1))
            status, out, err = self._cli(root, _args(10, self.run_end, pack=PACK.relative_to(TREE),
                                                     routes=ROUTES.relative_to(TREE),
                                                     listing=LISTING.relative_to(TREE)))
            self.assertEqual((status, err), (4, ""))
            doc = json.loads(out)
            self.assertEqual(sorted(doc), sorted(ss.RESULT_KEYS))
            self.assertEqual(doc["schema"], ss.RESULT_SCHEMA)
            self.assertIs(doc["scored"], False)
            self.assertEqual(doc["refusal"]["kind"], "data")
            self.assertEqual(doc["refusal"]["exit_status"], 4)
            self.assertEqual(doc["refusal"]["file"], "data/step_values_cal_2027_01.json")
            self.assertEqual(out, ss.dumps_document(doc))

    def test_readme_picker_command_runs(self):
        words = _readme_command()
        self.assertEqual(words[:4], ["python3", "-B", "-m", "aim.deploy.tools.seat_picker"])
        out = subprocess.run([sys.executable] + words[1:], cwd=str(TREE), capture_output=True, env=ENV)
        self.assertEqual((out.returncode, out.stderr), (0, b""))
        doc = json.loads(out.stdout.decode("utf-8"))
        level = int(words[words.index("--level") + 1])
        self.assertEqual(level, 10)
        default = sd.load_seat_data()
        members = sorted((s for s in default.seats.values() if s.level == 10), key=lambda s: s.rank_within_order)
        self.assertEqual(doc["orders"]["L10"]["seated"], [members[0].identity])


if __name__ == "__main__":
    unittest.main()
