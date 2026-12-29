"""Tests of aim/deploy/judge_access.py: the rows file, the lists, whether a key is present, and the reach document beside
the picker, held against the unchanged picker code. Standard library unittest only; no network, no clock, no key.
Identities and instants are read from the data files and from the README; no test names a service."""
import os as _os_packs
import tempfile as _tempfile_packs
_AIM_PACKS_EMPTY = _tempfile_packs.mkdtemp(prefix="aim-packs-empty-")
import atexit as _atexit_packs
import shutil as _shutil_packs
_atexit_packs.register(_shutil_packs.rmtree, _AIM_PACKS_EMPTY, True)
_os_packs.environ["AIM_PACKS_DIR"] = _AIM_PACKS_EMPTY
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Mapping
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))
sys.path.insert(0, str(TREE / "tests"))

import seat_checks                              # noqa: E402
from aim.deploy import judge_access as ja       # noqa: E402
from aim.deploy import messages                 # noqa: E402
from aim.deploy import pool_pack as PP          # noqa: E402
from aim.deploy import pool_picker as JP        # noqa: E402
from aim.deploy import pool_wiring as PF        # noqa: E402
from aim.deploy import seat_data as sd          # noqa: E402
from aim.deploy.tools import judge_access as command  # noqa: E402

PACK_DIR = TREE / "packs" / "cal_2027_01_b9offset_only_r5"
PACK = PACK_DIR / "PACK.json"
ROUTES = PACK_DIR / "ROUTES_HOSTED.json"
LISTING = TREE / "packs" / "cal_2027_01_l8l12" / "LISTING_EXAMPLE.json"
ENV = {"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1", "AIM_PACKS_DIR": _AIM_PACKS_EMPTY}
PICKER_COMMAND_START = "python3 -B -m aim.deploy.tools.seat_picker "
VARIABLES = ("AIM_FIRST_API_KEY", "AIM_SECOND_API_KEY", "AIM_EXAMPLE_API_KEY")
# a word that stands nowhere in the tree; built from parts so that this file does not hold it either
MARKER = "".join(("qz", "vw", "kx", "jq"))
PICKER_SHA256 = {
    "aim/deploy/pool_picker.py": "d2702c27e4bf04374f7411da1b27c81f8e27f25c257df32ae9b2d623dd179c5a",
    "aim/deploy/pool_pack.py": "cf627179cfc1bd33cbf34f7ebd67267f47a1474e3bf1e5b66e011b0334d111ee",
    "aim/deploy/pool_wiring.py": "18e97a026b8368e6ca2d264871ea80bceb955e2e0b0735aa690103cc8bfb1b65",
}
CR_FILES = ("aim/deploy/judge_access.py", "aim/deploy/tools/judge_access.py", "tests/test_judge_access.py",
            "tests/test_judge_access_cli.py")
ROWS_ID_FILES = CR_FILES + ("ui/aimui/access.py", "ui/tests/test_access.py")
PICKER_PHRASES = ("has no transport", "names no performer", "is listed", "removes at", "has no scoring row")
PAST_FORMS = ("was skipped", "was reached", "was used", "is sent", "is called", "reaches", "can reach", "failed over")
BARRED_DOCUMENT_KEYS = ("key", "value", "secret", "token", "service", "provider", "url")
SCORE_KEYS = ("location", "se", "range_low", "range_high", "block_lines")


def _utc_text(when):
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _instant(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def _picker_run_end():
    lines = [line for line in (TREE / "README.md").read_text(encoding="utf-8").splitlines()
             if line.startswith(PICKER_COMMAND_START)]
    assert len(lines) == 1, lines
    words = lines[0].split()
    return words[words.index("--run-end") + 1]


def _row(number, judges=None, listing=None, name=None, variable=None):
    row = {"name": name if name is not None else "row %d" % number,
           "key_variable": variable if variable is not None else VARIABLES[(number - 1) % len(VARIABLES)]}
    if judges is not None:
        row["judges"] = list(judges)
    if listing is not None:
        row["listing"] = listing
    return row


def _rows_text(*rows):
    return json.dumps({"schema": ja.ROWS_SCHEMA, "rows": list(rows)})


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


def _main(args, stdin_text=None):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        if stdin_text is None:
            status = command.main([str(a) for a in args])
        else:
            fake = mock.Mock()
            fake.buffer = io.BytesIO(stdin_text.encode("utf-8"))
            with mock.patch.object(sys, "stdin", fake):
                status = command.main([str(a) for a in args])
    return status, out.getvalue(), err.getvalue()


def _listing_state(root):
    """Every path under root with its size and change time: the same before and after a run that writes nothing."""
    state = []
    for folder, dirs, files in os.walk(root):
        dirs.sort()
        for name in sorted(files):
            path = Path(folder) / name
            info = path.stat()
            state.append((str(path.relative_to(root)), info.st_size, info.st_mtime_ns))
    return state


class SpyEnviron(Mapping):
    """A mapping of variable names that fails the test on any read of a value."""

    def __init__(self, test, names):
        self._test, self._names = test, tuple(names)

    def __getitem__(self, name):
        self._test.fail("a value was read")

    def get(self, name, default=None):
        self._test.fail("a value was read")

    def __iter__(self):
        return iter(self._names)

    def __len__(self):
        return len(self._names)


class JudgeAccessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = sd.load_seat_data()
        cls.pack = PP.load_pack(PACK)
        cls.routes = PF.load_routes(ROUTES)
        cls.rules = PP.rules_from_pack(cls.pack)
        cls.as_of = _picker_run_end()

    def _members(self, level):
        return sorted((s for s in self.data.seats.values() if s.level == level), key=lambda s: s.rank_within_order)

    def _model(self, identity):
        return self.routes[identity]["model_id"]

    def _available(self, level, rows, key_set, as_of):
        design = PF.build_design(self.pack, [level], self.routes, seats=1, rules=self.rules)
        listed = ja.build_listed(rows, key_set, self.data)
        return PF.deploy_availability(design, self.routes, listed, self.rules, run_end=as_of)

    def _first_seated(self, level, rows, key_set, as_of):
        design = PF.build_design(self.pack, [level], self.routes, seats=1, rules=self.rules)
        listed = ja.build_listed(rows, key_set, self.data)
        try:
            seating = PF.launch(design, self.routes, listed, rules=self.rules, run_end=as_of)
        except JP.PoolExhausted:
            return None
        return seating["seated"][str(level)][0]

    def _reachable(self, level, as_of=None):
        """The members of a level that a row listing every judge of the level would reach."""
        members = self._members(level)
        rows = ja.parse_rows(_rows_text(_row(1, [s.identity for s in members])), folder=TREE)
        available = self._available(level, rows, (True,), as_of or self.as_of)
        return [s for s in members if available(s.identity) is None]

    def _reach(self, level, rows_text, key_set, as_of=None, folder=TREE):
        rows = ja.parse_rows(rows_text, folder=folder) if rows_text is not None else ()
        return ja.reach(self.pack, self.routes, rows, key_set, self.data, level=level, as_of=as_of or self.as_of)

    def _judge(self, doc, identity):
        (entry,) = [j for j in doc["judges"] if j["identity"] == identity]
        return entry

    def _row_sets(self, level):
        """Made-up rows for one level: none, all, every other judge, all but the first, keys not set, two rows."""
        members = [s.identity for s in self._members(level)]
        # the model ids that differ from the identities of their judges; at some levels one of them is not an identity
        # of the table at all (test_reach_marks_equal_the_unchanged_availability counts them)
        model_ids = [self._model(i) for i in members if self._model(i) != i]
        self.assertTrue(model_ids, level)
        return [
            (None, ()),
            (_rows_text(_row(1, members)), (True,)),
            (_rows_text(_row(1, members[::2])), (True,)),
            (_rows_text(_row(1, members[1:])), (True,)),
            (_rows_text(_row(1, members)), (False,)),
            (_rows_text(_row(1, members[:3]), _row(2, members[2:])), (False, True)),
            (_rows_text(_row(1, model_ids), _row(2)), (True, True)),
        ]

    def _instants(self):
        return [self.as_of] + seat_checks.table_instants_utc(self.data)

    def _case_documents(self):
        """The reach documents of the five cases of the command, and of a few more."""
        docs = [self._reach(level, None, ()) for level in sd.LEVELS]
        docs.append(self._reach(10, _rows_text(_row(1)), (True,)))
        for level in sd.LEVELS:
            for rows_text, key_set in self._row_sets(level):
                for as_of in self._instants()[:2]:
                    docs.append(self._reach(level, rows_text, key_set, as_of))
        return docs

    def test_picker_files_have_the_release_1_bytes(self):
        for rel, digest in PICKER_SHA256.items():
            self.assertEqual(hashlib.sha256((TREE / rel).read_bytes()).hexdigest(), digest, rel)

    def test_no_default_reach_without_a_list(self):
        for level in sd.LEVELS:
            for rows_text, key_set in ((None, ()), (_rows_text(_row(1)), (True,))):
                doc = self._reach(level, rows_text, key_set)
                self.assertTrue(doc["judges"])
                self.assertEqual([j["reached"] for j in doc["judges"]], [False] * len(doc["judges"]))
                self.assertIsNone(doc["used_first"])
                self.assertEqual(doc["n_reached"], 0)
                self.assertIn("NO_JUDGE_REACHABLE", [line["code"] for line in doc["lines"]])
                for judge in doc["judges"]:
                    self.assertIsNone(judge["row"])
                    self.assertIn(judge["reason"], (JP.SKIP_NOT_LISTED, PF.SKIP_NO_PCM_ROW,
                                                    PF.SKIP_REMOVES_BEFORE_RUN_END))
                    if judge["reason"] == JP.SKIP_NOT_LISTED:
                        self.assertEqual(judge["code"], "JUDGE_NO_ROW")
            doc = self._reach(level, None, ())
            self.assertEqual([line["code"] for line in doc["lines"]], ["CALLS_OFF", "NO_ROWS", "NO_JUDGE_REACHABLE"])
            self.assertEqual([line["warning"] for line in doc["lines"]], [False, True, True])
            self.assertEqual(doc["rows"], [])

    def test_the_tree_ships_no_rows_file(self):
        needle = ja.ROWS_SCHEMA.encode("ascii")
        holders, json_files = [], []
        for folder, dirs, files in os.walk(TREE):
            dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d != "__pycache__")
            for name in sorted(files):
                path = Path(folder) / name
                raw = path.read_bytes()
                rel = path.relative_to(TREE).as_posix()
                if needle in raw:
                    holders.append(rel)
                if name.endswith(".json"):
                    json_files.append(path)
        self.assertTrue(set(holders) <= set(ROWS_ID_FILES), holders)
        self.assertIn("aim/deploy/judge_access.py", holders)
        self.assertTrue(json_files)
        for path in json_files:
            try:
                text = path.read_bytes().decode("utf-8")
            except UnicodeDecodeError:
                continue
            with self.assertRaises(ja.RowsRefused, msg=str(path)):
                ja.parse_rows(text, folder=path.parent)

    def test_one_row_and_no_list_reaches_nothing_and_says_so(self):
        for level in sd.LEVELS:
            for key_set in ((True,), (False,)):
                doc = self._reach(level, _rows_text(_row(1)), key_set)
                (row,) = doc["rows"]
                self.assertEqual((row["row"], row["list_form"], row["n_listed"], row["n_unknown"], row["n_reached"]),
                                 (1, "none", 0, 0, 0))
                self.assertEqual((row["code"], row["warning"], row["key_set"]), ("ROW_NO_LIST", True, key_set[0]))
                self.assertEqual(row["text"], messages.render("ROW_NO_LIST", row=1))
                self.assertEqual([line["code"] for line in doc["lines"]],
                                 ["CALLS_OFF", "NO_JUDGE_REACHABLE", "KEY_FOOTER"])
                self.assertIsNone(doc["used_first"])
                self.assertEqual(doc["judges"], self._reach(level, None, ())["judges"])

    def test_a_row_whose_key_is_not_set_reaches_nothing_and_says_so(self):
        for level in sd.LEVELS:
            reachable = self._reachable(level)
            self.assertGreaterEqual(len(reachable), 3, level)
            only_first = [s.identity for s in reachable[:2]]
            own = reachable[2].identity
            doc = self._reach(level, _rows_text(_row(1, only_first), _row(2, [own])), (False, True))
            first, second = doc["rows"]
            self.assertEqual((first["key_set"], first["n_reached"], first["n_listed"]), (False, 0, 2))
            self.assertEqual((first["code"], first["warning"]), ("ROW_KEY_NOT_SET", True))
            self.assertEqual(first["text"], messages.render("ROW_KEY_NOT_SET", row=1, level=level, n_listed=2))
            for identity in only_first:
                judge = self._judge(doc, identity)
                self.assertEqual((judge["reached"], judge["reason"], judge["row"], judge["code"]),
                                 (False, JP.SKIP_NOT_LISTED, 1, "JUDGE_KEY_NOT_SET"))
                self.assertEqual(judge["text"], messages.render("JUDGE_KEY_NOT_SET", row=1))
            judge = self._judge(doc, own)
            self.assertEqual((judge["reached"], judge["row"], judge["reason"]), (True, 2, None))
            self.assertEqual((second["code"], second["n_reached"], second["warning"]), ("ROW_REACH", 1, False))
            self.assertEqual(doc["used_first"]["identity"], own)
            alone = self._reach(level, _rows_text(_row(1, only_first)), (False,))
            self.assertIsNone(alone["used_first"])
            self.assertIn("NO_JUDGE_REACHABLE", [line["code"] for line in alone["lines"]])
        # a row whose list names judges of other levels only, or made-up entries only: it names no judge of this level
        checked = 0
        for level in sd.LEVELS:
            here = {self._model(s.identity) for s in self._members(level)}
            elsewhere = sorted({s.identity for other in sd.LEVELS if other != level for s in self._members(other)
                                if self._model(s.identity) not in here})
            for entries, unknown in ((elsewhere, 0), ([MARKER, MARKER + " 2"], 2)):
                if not entries:
                    continue
                for key_set in ((True,), (False,)):
                    doc = self._reach(level, _rows_text(_row(1, entries)), key_set)
                    (row,) = doc["rows"]
                    self.assertEqual((row["n_listed"], row["n_unknown"], row["n_reached"]), (0, unknown, 0))
                    self.assertEqual((row["code"], row["warning"]), ("ROW_NO_JUDGE_OF_LEVEL", True))
                    self.assertEqual(row["text"], messages.render("ROW_NO_JUDGE_OF_LEVEL", row=1, level=level))
                    self.assertIsNone(doc["used_first"])
                    checked += 1
        self.assertGreater(checked, 2 * len(sd.LEVELS))

    def test_a_judge_past_its_instant_is_skipped_at_every_level(self):
        checked = zoned = 0
        for level in sd.LEVELS:
            for seat in self._members(level):
                if seat.not_pickable_after_utc is None or not seat.seat_scoring:
                    continue
                at = _utc_text(_instant(seat.not_pickable_after_utc))
                before = _utc_text(_instant(seat.not_pickable_after_utc) - timedelta(seconds=1))
                rows_text = _rows_text(_row(1, [seat.identity]))
                judge = self._judge(self._reach(level, rows_text, (True,), at), seat.identity)
                self.assertEqual((judge["reached"], judge["reason"], judge["code"], judge["row"]),
                                 (False, PF.SKIP_REMOVES_BEFORE_RUN_END, "JUDGE_NOT_PICKABLE", 1))
                self.assertEqual(judge["text"], messages.render(
                    "JUDGE_NOT_PICKABLE", not_pickable_after_utc=seat.not_pickable_after_utc))
                judge = self._judge(self._reach(level, rows_text, (True,), before), seat.identity)
                self.assertEqual((judge["reached"], judge["reason"], judge["code"], judge["row"]),
                                 (True, None, "JUDGE_REACHED_UNTIL", 1))
                self.assertEqual(judge["text"], messages.render(
                    "JUDGE_REACHED_UNTIL", row=1, not_pickable_after_utc=seat.not_pickable_after_utc))
                checked += 1
                # the same two instants in the table's own zone: instants are compared, not their texts
                if seat.not_pickable_after.endswith("Z"):
                    continue
                own = _instant(seat.not_pickable_after)
                for when, want in ((own, (False, "JUDGE_NOT_PICKABLE")),
                                   (own - timedelta(seconds=1), (True, "JUDGE_REACHED_UNTIL"))):
                    self.assertNotEqual(when.utcoffset(), timedelta(0))
                    judge = self._judge(self._reach(level, rows_text, (True,), when.isoformat()), seat.identity)
                    self.assertEqual((judge["reached"], judge["code"], judge["row"]), want + (1,))
                zoned += 1
        self.assertGreater(checked, 0)
        self.assertGreater(zoned, 0)

    def test_a_row_with_nothing_left_to_reach_is_marked_not_needed(self):
        level, seat = next((level, s) for level in sd.LEVELS for s in self._members(level)
                           if s.not_pickable_after_utc is not None and s.seat_scoring)
        as_of = _utc_text(_instant(seat.not_pickable_after_utc))
        other = next(s for s in self._reachable(level, as_of) if s.identity != seat.identity)
        doc = self._reach(level, _rows_text(_row(1, [other.identity]), _row(2, [other.identity, seat.identity])),
                          (True, True), as_of)
        first, second = doc["rows"]
        self.assertEqual((first["code"], first["n_reached"]), ("ROW_REACH", 1))
        self.assertEqual((second["n_listed"], second["n_reached"], second["key_set"]), (2, 0, True))
        self.assertEqual((second["code"], second["warning"]), ("ROW_NOT_NEEDED", True))
        self.assertEqual(second["text"], messages.render("ROW_NOT_NEEDED", row=2, level=level))

    def test_two_rows_that_list_one_judge_count_it_once(self):
        for level in sd.LEVELS:
            judge = self._reachable(level)[0].identity
            doc = self._reach(level, _rows_text(_row(1, [judge]), _row(2, [judge]), _row(3, [self._model(judge)])),
                              (False, True, True))
            entry = self._judge(doc, judge)
            self.assertEqual((entry["reached"], entry["row"]), (True, 2))
            self.assertEqual([r["n_listed"] for r in doc["rows"]], [1, 1, 1])
            self.assertEqual([r["n_reached"] for r in doc["rows"]], [0, 1, 0])
            self.assertEqual([r["code"] for r in doc["rows"]], ["ROW_KEY_NOT_SET", "ROW_REACH", "ROW_NOT_NEEDED"])
            self.assertEqual(doc["n_reached"], 1)
            alone = self._reach(level, _rows_text(_row(1, [judge])), (True,))
            self.assertEqual(doc["used_first"], alone["used_first"])
            # no key set: the judge is named by the first row from the top that lists it
            other = self._reachable(level)[1].identity
            doc = self._reach(level, _rows_text(_row(1, [other]), _row(2, [judge]), _row(3, [self._model(judge)])),
                              (False, False, False))
            entry = self._judge(doc, judge)
            self.assertEqual((entry["reached"], entry["row"], entry["code"]), (False, 2, "JUDGE_KEY_NOT_SET"))
            self.assertEqual(entry["text"], messages.render("JUDGE_KEY_NOT_SET", row=2))
            doc = self._reach(level, _rows_text(_row(1, [judge]), _row(2, [judge])), (False, False))
            entry = self._judge(doc, judge)
            self.assertEqual((entry["reached"], entry["row"], entry["code"]), (False, 1, "JUDGE_KEY_NOT_SET"))
            self.assertEqual(entry["text"], messages.render("JUDGE_KEY_NOT_SET", row=1))

    def test_a_judge_listed_twice_in_one_list_does_not_count(self):
        level = 10
        judge, other = [s.identity for s in self._reachable(level)[:2]]
        for twice in ([judge, judge], [judge, self._model(judge)]):
            doc = self._reach(level, _rows_text(_row(1, twice + [other])), (True,))
            entry = self._judge(doc, judge)
            self.assertEqual((entry["reached"], entry["reason"], entry["row"]), (False, JP.SKIP_NOT_LISTED, None))
            self.assertEqual(doc["rows"][0]["n_listed"], 1)
            self.assertTrue(self._judge(doc, other)["reached"])
        # nothing is trimmed or guessed: an entry with space around it, or in another case, is counted in n_unknown,
        # as a made-up entry is, and lists nothing
        model = self._model(judge)
        near = [" " + judge, judge + " ", judge.upper(), " " + model, model.upper(), MARKER]
        self.assertFalse({judge, model} & set(near))
        doc = self._reach(level, _rows_text(_row(1, near + [other])), (True,))
        self.assertEqual((doc["rows"][0]["n_listed"], doc["rows"][0]["n_unknown"]), (1, len(near)))
        entry = self._judge(doc, judge)
        self.assertEqual((entry["reached"], entry["reason"], entry["row"]), (False, JP.SKIP_NOT_LISTED, None))
        doc = self._reach(level, _rows_text(_row(1, near + [judge])), (True,))
        self.assertEqual((doc["rows"][0]["n_listed"], doc["rows"][0]["n_unknown"]), (1, len(near)))
        self.assertEqual((self._judge(doc, judge)["reached"], self._judge(doc, judge)["row"]), (True, 1))
        with tempfile.TemporaryDirectory() as tmp:
            body = {"data": [{"id": i} for i in [" " + model, model.upper(), MARKER, model]]}
            (Path(tmp) / "near.json").write_text(json.dumps(body), encoding="utf-8")
            doc = self._reach(level, _rows_text(_row(1, listing="near.json")), (True,), folder=Path(tmp))
            self.assertEqual((doc["rows"][0]["n_listed"], doc["rows"][0]["n_unknown"]), (1, 3))
            self.assertTrue(self._judge(doc, judge)["reached"])
        with tempfile.TemporaryDirectory() as tmp:
            for name, ids in (("twice.json", [judge, judge]), ("once.json", [judge])):
                body = {"data": [{"id": self._model(i)} for i in ids]}
                (Path(tmp) / name).write_text(json.dumps(body), encoding="utf-8")
            doc = self._reach(level, _rows_text(_row(1, listing="twice.json")), (True,), folder=Path(tmp))
            self.assertFalse(self._judge(doc, judge)["reached"])
            self.assertEqual(doc["rows"][0]["n_listed"], 0)
            doc = self._reach(level, _rows_text(_row(1, listing="once.json")), (True,), folder=Path(tmp))
            self.assertTrue(self._judge(doc, judge)["reached"])
            self.assertEqual(doc["rows"][0]["n_listed"], 1)

    def test_saved_listing_is_read_by_the_unchanged_function(self):
        rows = ja.parse_rows(_rows_text(_row(1, listing=LISTING.name)), folder=LISTING.parent)
        self.assertEqual(rows[0].list_form, "listing")
        listed = PF.listing_from_file(LISTING)
        ids = [entry["id"] for entry in json.loads(LISTING.read_text(encoding="utf-8"))["data"]]
        for level in sd.LEVELS:
            with mock.patch.object(PF, "listing_from_file", wraps=PF.listing_from_file) as spy:
                doc = ja.reach(self.pack, self.routes, rows, (True,), self.data, level=level, as_of=self.as_of)
            self.assertTrue(spy.called)
            self.assertEqual({Path(call.args[0]) for call in spy.call_args_list}, {LISTING})
            design = PF.build_design(self.pack, [level], self.routes, seats=1, rules=self.rules)
            available = PF.deploy_availability(design, self.routes, listed, self.rules, run_end=self.as_of)
            for judge in doc["judges"]:
                self.assertEqual(judge["reached"], available(judge["identity"]) is None, judge["identity"])
            row = doc["rows"][0]
            self.assertEqual(row["n_listed"], sum(1 for s in self._members(level) if listed(self._model(s.identity))
                                                  is None))
            model_ids = {i.split("@")[0] for i in self.data.table_identities}
            self.assertEqual(row["n_unknown"], sum(1 for i in ids if i not in model_ids))

    def test_reach_marks_equal_the_unchanged_availability(self):
        checked = 0
        for level in sd.LEVELS:
            for rows_text, key_set in self._row_sets(level):
                for as_of in self._instants():
                    rows = ja.parse_rows(rows_text, folder=TREE) if rows_text else ()
                    doc = ja.reach(self.pack, self.routes, rows, key_set, self.data, level=level, as_of=as_of)
                    available = self._available(level, rows, key_set, as_of)
                    self.assertEqual([j["identity"] for j in doc["judges"]],
                                     [s.identity for s in self._members(level)])
                    # each entry of these lists is an identity or a model id of a judge of the level, once
                    for row, entry in zip(rows, doc["rows"]):
                        self.assertEqual((entry["n_listed"], entry["n_unknown"]), (len(row.judges), 0))
                        checked += sum(1 for i in row.judges if i not in self.data.table_identities)
                    for judge in doc["judges"]:
                        why = available(judge["identity"])
                        self.assertEqual(judge["reached"], why is None)
                        self.assertEqual(judge["reason"], None if why is None else why.split(":", 1)[0])
        # some entries are model ids that are not identities of the table
        self.assertGreater(checked, 0)

    def test_used_first_equals_the_unchanged_picker(self):
        for level in sd.LEVELS:
            for rows_text, key_set in self._row_sets(level):
                for as_of in self._instants():
                    rows = ja.parse_rows(rows_text, folder=TREE) if rows_text else ()
                    doc = ja.reach(self.pack, self.routes, rows, key_set, self.data, level=level, as_of=as_of)
                    first = self._first_seated(level, rows, key_set, as_of)
                    got = doc["used_first"]["identity"] if doc["used_first"] else None
                    self.assertEqual(got, first, (level, as_of))
                    if first is not None:
                        self.assertEqual(doc["used_first"]["rank_within_order"],
                                         self.data.seats[(first, level)].rank_within_order)

    def test_another_judge_than_the_first_is_always_said(self):
        said = 0
        for level in sd.LEVELS:
            members = self._members(level)
            for start in range(len(members)):
                for as_of in self._instants():
                    doc = self._reach(level, _rows_text(_row(1, [s.identity for s in members[start:]])), (True,),
                                      as_of)
                    codes = [line["code"] for line in doc["lines"]]
                    picked = [c for c in codes if c in ("USED_FIRST", "FIRST_IN_ORDER_NOT_REACHED",
                                                        "NO_JUDGE_REACHABLE")]
                    self.assertEqual(len(picked), 1, codes)
                    used = doc["used_first"]
                    if used is None:
                        self.assertEqual(picked, ["NO_JUDGE_REACHABLE"])
                    elif used["identity"] == members[0].identity:
                        self.assertEqual(picked, ["USED_FIRST"])
                        self.assertEqual([(x["code"], x["warning"]) for x in doc["lines"]],
                                         [("CALLS_OFF", False), ("USED_FIRST", False), ("KEY_FOOTER", False)])
                    else:
                        self.assertEqual(picked, ["FIRST_IN_ORDER_NOT_REACHED"])
                        self.assertEqual([(x["code"], x["warning"]) for x in doc["lines"]],
                                         [("CALLS_OFF", False), ("FIRST_IN_ORDER_NOT_REACHED", True),
                                          ("KEY_FOOTER", False)])
                        (line,) = [x for x in doc["lines"] if x["code"] == "FIRST_IN_ORDER_NOT_REACHED"]
                        self.assertTrue(line["warning"])
                        self.assertIn(members[0].identity, line["text"])
                        self.assertIn(used["identity"], line["text"])
                        self.assertIn("number %d of %d" % (used["rank_within_order"], len(members)), line["text"])
                        said += 1
        self.assertGreater(said, 0)

    def test_no_judge_reachable_says_held_ratings_still_score(self):
        for level in sd.LEVELS:
            members = [s.identity for s in self._members(level)]
            for rows_text, key_set in ((None, ()), (_rows_text(_row(1, members)), (False,))):
                doc = self._reach(level, rows_text, key_set)
                (line,) = [x for x in doc["lines"] if x["code"] == "NO_JUDGE_REACHABLE"]
                self.assertEqual(line["text"], messages.render("NO_JUDGE_REACHABLE", level=level))
                self.assertIn("Ratings you already hold can still be scored, and that needs no key.", line["text"])
                self.assertTrue(line["warning"])
                self.assertEqual([(x["code"], x["warning"]) for x in doc["lines"]],
                                 [("CALLS_OFF", False), ("NO_ROWS", True), ("NO_JUDGE_REACHABLE", True)]
                                 if rows_text is None else
                                 [("CALLS_OFF", False), ("NO_JUDGE_REACHABLE", True), ("KEY_FOOTER", False)])
                self.assertIsNone(doc["used_first"])

    def test_message_table_words_every_picker_skip_word(self):
        words = ja.skip_word_ids()
        self.assertEqual(set(words), {JP.SKIP_NOT_LISTED, JP.SKIP_UNREACHABLE_PROVIDER, JP.SKIP_NO_PERFORMER,
                                      JP.SKIP_RETIRED, PF.SKIP_NO_PCM_ROW, PF.SKIP_REMOVES_BEFORE_RUN_END})
        for word, message_id in words.items():
            self.assertIn(message_id, messages.REACH_JUDGE_IDS)
            self.assertNotEqual(message_id, "JUDGE_SKIPPED_OTHER")
            self.assertEqual(ja.message_id_for_word(word), message_id)
        self.assertEqual(len(set(words.values())), len(words))
        self.assertEqual(ja.message_id_for_word(MARKER.upper()), "JUDGE_SKIPPED_OTHER")
        # a word the unchanged code might give one day: it is named, and nothing after its colon is kept
        word = MARKER.upper()
        with mock.patch.object(PF, "deploy_availability",
                               return_value=lambda identity: word + ": " + MARKER + " detail"):
            doc = self._reach(10, None, ())
        for judge in doc["judges"]:
            self.assertEqual((judge["reason"], judge["code"]), (word, "JUDGE_SKIPPED_OTHER"))
            self.assertEqual(judge["text"], messages.render("JUDGE_SKIPPED_OTHER", word=word))
        self.assertNotIn(MARKER + " detail", json.dumps(doc))

    def test_no_raw_picker_string_in_output(self):
        docs = self._case_documents()
        for word in (JP.SKIP_UNREACHABLE_PROVIDER, JP.SKIP_NO_PERFORMER, JP.SKIP_RETIRED):
            with mock.patch.object(PF, "deploy_availability",
                                   return_value=lambda identity, w=word: w + ": " + identity + " has no transport"):
                docs.append(self._reach(10, None, ()))
        for doc in docs:
            text = json.dumps(doc)
            for phrase in PICKER_PHRASES + (ja.NOT_LISTED_REASON,):
                self.assertNotIn(phrase, text)
        for level in sd.LEVELS:
            for rows_text, key_set in self._row_sets(level):
                rows = ja.parse_rows(rows_text, folder=TREE) if rows_text else ()
                doc = ja.reach(self.pack, self.routes, rows, key_set, self.data, level=level, as_of=self.as_of)
                available = self._available(level, rows, key_set, self.as_of)
                text = json.dumps(doc)
                for judge in doc["judges"]:
                    why = available(judge["identity"])
                    if why is not None:
                        self.assertNotIn(why.split(":", 1)[1].strip(), text)

    def test_reach_texts_are_conditional(self):
        ids = messages.REACH_ROW_IDS + messages.REACH_JUDGE_IDS + messages.REACH_LINE_IDS
        self.assertEqual(len(ids), 21)
        texts = [messages.MESSAGES[i] for i in ids]
        texts += [entry["text"] for doc in self._case_documents()
                  for entry in doc["lines"] + doc["rows"] + doc["judges"]]
        for text in texts:
            words = text.lower().replace(".", " ").replace(",", " ").replace(":", " ").split()
            self.assertTrue({"would", "not", "no", "nothing", "none"} & set(words), text)
            for form in PAST_FORMS:
                self.assertNotIn(form, text)

    def test_judge_lines_name_a_row_by_number_only(self):
        names = [MARKER + " %d" % n for n in (1, 2, 3)]
        for level in sd.LEVELS:
            members = [s.identity for s in self._members(level)]
            rows_text = _rows_text(_row(1, members[:2], name=names[0]), _row(2, members[1:4], name=names[1]),
                                   _row(3, name=names[2]))
            for key_set in ((True, True, True), (False, True, False), (False, False, False)):
                doc = self._reach(level, rows_text, key_set)
                judges = json.dumps(doc["judges"])
                self.assertNotIn(MARKER, judges)
                for variable in VARIABLES:
                    self.assertNotIn(variable, judges)
                for text in _values_of(doc, "text"):
                    self.assertNotIn(MARKER, text)
                self.assertEqual([r["name"] for r in doc["rows"]], names)
                self.assertEqual(json.dumps(doc).count(MARKER), len(names))

    def test_reach_document_has_no_key_value_and_no_service_key(self):
        environ = {variable: MARKER + variable for variable in VARIABLES}
        rows_text = _rows_text(*[_row(n, [s.identity for s in self._members(10)][:n]) for n in (1, 2, 3)])
        rows = ja.parse_rows(rows_text, folder=TREE)
        key_set = ja.key_presence(rows, environ)
        self.assertEqual(key_set, (True, True, True))
        docs = self._case_documents() + [
            ja.reach(self.pack, self.routes, rows, key_set, self.data, level=10, as_of=self.as_of)]
        for doc in docs:
            self.assertFalse(set(_keys_at_any_depth(doc)) & set(BARRED_DOCUMENT_KEYS))
            self.assertNotIn(MARKER, json.dumps(doc))

    def test_reach_document_keys(self):
        self.assertEqual(ja.REACH_KEYS, ("as_of_utc", "calibration_version", "judges", "level", "lines", "mcpk_note",
                                         "n_reached", "rows", "schema", "used_first"))
        self.assertEqual(list(ja.REACH_KEYS), sorted(ja.REACH_KEYS))
        row_keys = {"row", "name", "key_variable", "key_set", "list_form", "n_listed", "n_unknown", "n_reached",
                    "warning", "code", "text"}
        judge_keys = {"identity", "rank_within_order", "reached", "row", "reason", "not_pickable_after_utc", "code",
                      "text"}
        for doc in self._case_documents():
            self.assertEqual(tuple(sorted(doc)), ja.REACH_KEYS)
            self.assertEqual(doc["schema"], ja.REACH_SCHEMA)
            self.assertEqual(doc["calibration_version"], self.data.calibration_version)
            self.assertTrue(doc["as_of_utc"].endswith("Z"))
            for row in doc["rows"]:
                self.assertEqual(set(row), row_keys)
                self.assertIn(row["code"], messages.REACH_ROW_IDS)
            for judge in doc["judges"]:
                self.assertEqual(set(judge), judge_keys)
                self.assertIn(judge["code"], messages.REACH_JUDGE_IDS)
            for line in doc["lines"]:
                self.assertEqual(set(line), {"code", "text", "warning"})
                self.assertIn(line["code"], messages.REACH_LINE_IDS)
            self.assertEqual(doc["n_reached"], sum(1 for j in doc["judges"] if j["reached"]))
            if doc["used_first"] is not None:
                self.assertEqual(set(doc["used_first"]), {"identity", "rank_within_order"})
        # as_of_utc is the instant given, in UTC: the table's own instants carry another zone, and seat_data gives
        # each in UTC
        zoned = [s for s in self.data.seats.values()
                 if s.not_pickable_after is not None and not s.not_pickable_after.endswith("Z")]
        self.assertTrue(zoned)
        for seat in zoned:
            self.assertNotEqual(seat.not_pickable_after, seat.not_pickable_after_utc)
            doc = self._reach(seat.level, None, (), seat.not_pickable_after)
            self.assertEqual(doc["as_of_utc"], seat.not_pickable_after_utc)
            # a fraction of a second is kept: the same instant less a fraction, in the table's own zone
            for fraction, spec in ((timedelta(microseconds=250000), "milliseconds"),
                                   (timedelta(microseconds=250000), "microseconds"),
                                   (timedelta(microseconds=1), "microseconds")):
                when = _instant(seat.not_pickable_after) - fraction
                self.assertNotEqual(when.utcoffset(), timedelta(0))
                doc = self._reach(seat.level, None, (), when.isoformat(timespec=spec))
                self.assertEqual(doc["as_of_utc"], (_instant(seat.not_pickable_after_utc) - fraction).strftime(
                    "%Y-%m-%dT%H:%M:%S.%fZ"))
        # the first and the last instant of the datetime range, one hour from UTC: each still gives a document
        hour = timedelta(hours=1)
        first = datetime.min.replace(tzinfo=timezone(hour))
        last = datetime.max.replace(microsecond=0, tzinfo=timezone(-hour))
        for when, utc_date, utc_time in ((first, (datetime.min.year - 1, 12, 31), (23, 0, 0)),
                                         (last, (datetime.max.year + 1, 1, 1), (0, 59, 59))):
            doc = self._reach(10, None, (), when.isoformat())
            self.assertEqual(doc["as_of_utc"], "%04d-%02d-%02dT%02d:%02d:%02dZ" % (utc_date + utc_time))
            self.assertEqual(tuple(sorted(doc)), ja.REACH_KEYS)

    def test_rows_file_shape_is_strict(self):
        reached = set()

        def refused(text, folder=TREE):
            with self.assertRaises(ja.RowsRefused) as caught:
                ja.parse_rows(text, folder=folder)
            reached.add(caught.exception.detail)
            return caught.exception.detail

        def doc(*rows, **top):
            return json.dumps(dict({"schema": ja.ROWS_SCHEMA, "rows": list(rows)}, **top))

        self.assertEqual(refused("{"), ja.ROWS_NOT_JSON)
        self.assertEqual(refused("[]"), ja.ROWS_NOT_OBJECT)
        self.assertEqual(refused(json.dumps({"schema": ja.REACH_SCHEMA, "rows": []})), ja.ROWS_SCHEMA_WRONG)
        self.assertEqual(refused(json.dumps({"rows": []})), ja.ROWS_SCHEMA_WRONG)
        self.assertEqual(refused(doc(extra=1)), ja.ROWS_SCHEMA_WRONG)
        self.assertEqual(refused(json.dumps({"schema": ja.ROWS_SCHEMA, "rows": {}})), ja.ROWS_NOT_LIST)
        self.assertEqual(ja.MAX_ROWS, 6)
        self.assertEqual(refused(doc(*[_row(n) for n in range(1, 8)])), "there are more than 6 rows")
        self.assertEqual(len(ja.parse_rows(doc(*[_row(n) for n in range(1, 7)]), folder=TREE)), 6)
        self.assertEqual(refused(doc(_row(1), 7)), "row 2 is not an object")
        self.assertEqual(refused(doc(_row(1), {"key_variable": VARIABLES[1]})), "row 2 has no name")
        self.assertEqual(refused(doc(_row(1), _row(2, name="a/b"))), "the name of row 2 is not allowed")
        self.assertEqual(refused(doc(_row(1), _row(2, name=""))), "the name of row 2 is not allowed")
        self.assertEqual(refused(doc(_row(1), _row(2, name="x" * 41))), "the name of row 2 is not allowed")
        self.assertEqual(len(ja.parse_rows(doc(_row(1, name="x" * 40)), folder=TREE)), 1)
        self.assertEqual(refused(doc(_row(1), _row(2, name="row 1"))), "the name of row 2 is used twice")
        self.assertEqual(refused(doc(_row(1), _row(2, variable="PATH"))),
                         "the key_variable of row 2 is not an allowed variable name")
        self.assertEqual(refused(doc(_row(1), {"name": "x"})),
                         "the key_variable of row 2 is not an allowed variable name")
        self.assertEqual(refused(doc(_row(1), _row(2, [], listing=LISTING.name))),
                         "row 2 has both judges and listing")
        self.assertEqual(refused(doc(_row(1), _row(2, [1]))), "the judges of row 2 is not a list of strings")
        self.assertEqual(refused(doc(_row(1), dict(_row(2), judges="x"))),
                         "the judges of row 2 is not a list of strings")
        self.assertEqual(refused(doc(_row(1), _row(2, ["x"] * 201))), "the judges of row 2 is not a list of strings")
        self.assertEqual(len(ja.parse_rows(doc(_row(1, ["x"] * 200)), folder=TREE)), 1)
        self.assertEqual(refused(doc(_row(1), _row(2, listing="no_such_listing.json")), folder=PACK_DIR),
                         "the listing of row 2 could not be read")
        self.assertEqual(refused(doc(_row(1), _row(2, listing=PACK.name)), folder=PACK_DIR),
                         "the listing of row 2 could not be read")
        self.assertEqual(refused(doc(_row(1), dict(_row(2), key="x"))), "row 2 has a key it may not have")
        self.assertEqual(refused(doc(_row(1), dict(_row(2), note="x"))), "row 2 has a key it may not have")
        with self.assertRaises(ja.RowsRefused) as caught:
            command._read_rows(str(PACK_DIR / "no_such_rows.json"))
        reached.add(caught.exception.detail)
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "rows.json"
            bad.write_bytes(b"\xff\xfe")
            with self.assertRaises(ja.RowsRefused) as caught:
                command._read_rows(str(bad))
            self.assertEqual(caught.exception.detail, ja.ROWS_UNREADABLE)
        self.assertEqual(reached, {d.format(row=2) for d in ja.ROWS_DETAILS})

    def test_rows_refusal_echoes_no_value_from_the_file(self):
        bad = [
            {"schema": MARKER, "rows": []},
            {"schema": ja.ROWS_SCHEMA, "rows": [], MARKER: MARKER},
            {"schema": ja.ROWS_SCHEMA, "rows": MARKER},
            {"schema": ja.ROWS_SCHEMA, "rows": [MARKER]},
            {"schema": ja.ROWS_SCHEMA, "rows": [_row(1, name=MARKER + "/")]},
            {"schema": ja.ROWS_SCHEMA, "rows": [_row(1, variable=MARKER)]},
            {"schema": ja.ROWS_SCHEMA, "rows": [_row(1, variable="AIM_" + MARKER + "_API_KEY")]},
            {"schema": ja.ROWS_SCHEMA, "rows": [dict(_row(1), key=MARKER)]},
            {"schema": ja.ROWS_SCHEMA, "rows": [dict(_row(1), **{MARKER: MARKER})]},
            {"schema": ja.ROWS_SCHEMA, "rows": [_row(1, [MARKER, 7])]},
            {"schema": ja.ROWS_SCHEMA, "rows": [_row(1, listing=MARKER)]},
            {"schema": ja.ROWS_SCHEMA, "rows": [_row(1, [MARKER], listing=MARKER)]},
            {"schema": ja.ROWS_SCHEMA, "rows": [_row(1, name=MARKER), _row(2, name=MARKER)]},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            texts = [json.dumps(body) for body in bad] + ['{"' + MARKER + '"']
            for n, text in enumerate(texts):
                path = Path(tmp) / ("rows_%d.json" % n)
                path.write_text(text, encoding="utf-8")
                for args, stdin_text in ((["--rows", path], None), (["--rows", "-"], text)):
                    status, out, err = _main(["--level", 10, "--as-of", self.as_of] + args, stdin_text)
                    self.assertEqual((status, out), (64, ""), text)
                    self.assertTrue(err.startswith("judge_access refused (ACCESS-ROWS): "), err)
                    self.assertTrue(err.endswith(". Exit 64; no judge was looked up.\n"), err)
                    self.assertNotIn(MARKER, err)

    def test_variable_name_rule(self):
        for name in (ja.RELEASE_1_KEY_NAME,) + VARIABLES + ("AIM_A1_B2_API_KEY", "AIM_9_API_KEY"):
            self.assertTrue(ja.is_key_name(name), name)
        for name in (ja.RELEASE_1_KEY_NAME.lower(), "aim_first_api_key", "AIM_first_API_KEY", "AIM FIRST_API_KEY",
                     "AIM_FIRST_API_KEY ", "AIM__API_KEY", "AIM_API_KEY", "AIM_FIRST__X_API_KEY", "OTHER_API_KEY",
                     "AIM_FIRST_KEY", "PATH", "HOME", "", None, 7):
            self.assertFalse(ja.is_key_name(name), name)
        for name in ("aim_first_api_key", "AIM FIRST_API_KEY", "PATH", ""):
            with self.assertRaises(ja.RowsRefused) as caught:
                ja.parse_rows(_rows_text(_row(1, variable=name)), folder=TREE)
            self.assertEqual(caught.exception.detail, "the key_variable of row 1 is not an allowed variable name")

    def test_key_presence_never_reads_a_value(self):
        rows = ja.parse_rows(_rows_text(_row(1), _row(2), _row(3, variable=ja.RELEASE_1_KEY_NAME)), folder=TREE)
        spy = SpyEnviron(self, ["PATH", VARIABLES[0], ja.RELEASE_1_KEY_NAME])
        self.assertEqual(ja.key_presence(rows, spy), (True, False, True))
        self.assertEqual(ja.key_presence(rows, SpyEnviron(self, [])), (False, False, False))
        self.assertEqual(ja.key_presence((), spy), ())

    def test_reach_child_environment_carries_no_key_variable(self):
        blocked = list(VARIABLES) + [ja.RELEASE_1_KEY_NAME, "OTHER_KEY", "some_token", "A_Secret", "DB_PASSWORD"]
        kept = {"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1", "LANG": "C"}

        class Spy(SpyEnviron):
            def __getitem__(inner, name):
                if name in blocked:
                    self.fail("a value was read")
                return kept[name]

        child = ja.child_environment(Spy(self, list(kept) + blocked))
        self.assertEqual(child, kept)
        environ = dict(kept, **{name: MARKER for name in blocked})
        out = subprocess.run([sys.executable, "-B", "-c", "import os, sys; sys.stdout.write(' '.join(sorted(os.environ)))"],
                             capture_output=True, text=True, env=ja.child_environment(environ))
        self.assertEqual(out.returncode, 0)
        names = out.stdout.split()
        for name in blocked:
            self.assertNotIn(name, names)
        self.assertNotIn(MARKER, out.stdout + out.stderr)

    def test_reach_reads_no_clock_and_opens_no_socket(self):
        for module in (ja, command):
            source = Path(module.__file__).read_text(encoding="utf-8")
            for call in ("datetime.now", "datetime.utcnow", "date.today", "time.time", "time.monotonic",
                         "time.perf_counter", "import time", "import socket", "urllib", "http.client"):
                self.assertNotIn(call, source, module.__name__)

        def refuse(*args, **kwargs):
            raise AssertionError("a socket was opened")

        rows_text = _rows_text(_row(1, [s.identity for s in self._members(10)][:3]))
        with mock.patch("socket.socket", side_effect=refuse), mock.patch("socket.create_connection",
                                                                         side_effect=refuse):
            first = self._reach(10, rows_text, (True,))
            second = self._reach(10, rows_text, (True,))
            out_1 = _main(["--level", 10, "--as-of", self.as_of, "--keys", "none"])
            out_2 = _main(["--level", 10, "--as-of", self.as_of, "--keys", "none"])
        self.assertEqual(json.dumps(first), json.dumps(second))
        self.assertEqual(out_1, out_2)
        self.assertEqual(out_1[0], 0)

    def test_reach_writes_no_file(self):
        before_tree = _listing_state(TREE)
        with tempfile.TemporaryDirectory() as rows_dir, tempfile.TemporaryDirectory() as work:
            cases = self._command_cases(Path(rows_dir))
            before_work = _listing_state(work)
            before_rows = _listing_state(rows_dir)
            for args in cases:
                out = subprocess.run([sys.executable, "-B", "-m", "aim.deploy.tools.judge_access"] + args,
                                     cwd=work, capture_output=True, env=dict(ENV, PYTHONPATH=str(TREE)))
                self.assertEqual(out.returncode, 0, out.stderr)
                _main(args)
            self.assertEqual(_listing_state(work), before_work)
            self.assertEqual(_listing_state(rows_dir), before_rows)
        self.assertEqual(_listing_state(TREE), before_tree)

    def _command_cases(self, folder):
        """The arguments of the five cases of the command, with the rows files written into folder."""
        l10 = [s.identity for s in self._members(10)]
        level, seat = next((level, self._members(level)[0]) for level in sd.LEVELS
                           if self._members(level)[0].not_pickable_after_utc is not None)
        second = self._members(level)[1].identity
        files = {
            "one_row.json": _rows_text(_row(1)),
            "past.json": _rows_text(_row(1, [seat.identity, second])),
            "key_not_set.json": _rows_text(_row(1, l10[:1]), _row(2, l10[1:2])),
            "two_rows.json": _rows_text(_row(1, l10[:1]), _row(2, l10[:1])),
        }
        for name, text in files.items():
            (folder / name).write_text(text, encoding="utf-8")
        return [
            ["--level", "10", "--as-of", self.as_of],
            ["--level", "10", "--as-of", self.as_of, "--rows", str(folder / "one_row.json"), "--keys", "1"],
            ["--level", str(level), "--as-of", seat.not_pickable_after_utc, "--rows", str(folder / "past.json"),
             "--keys", "1"],
            ["--level", "10", "--as-of", self.as_of, "--rows", str(folder / "key_not_set.json"), "--keys", "2"],
            ["--level", "10", "--as-of", self.as_of, "--rows", str(folder / "two_rows.json"), "--keys", "1,2"],
        ]

    def test_reach_scores_nothing(self):
        for doc in self._case_documents():
            self.assertFalse(set(_keys_at_any_depth(doc)) & set(SCORE_KEYS))
        with tempfile.TemporaryDirectory() as tmp:
            cases = self._command_cases(Path(tmp))
            script = ("import contextlib, io, sys\nfrom aim.deploy.tools import judge_access as c\n"
                      "with contextlib.redirect_stdout(io.StringIO()):\n"
                      "    codes = [c.main(a) for a in %r]\n"
                      "sys.stdout.write(repr((codes, 'aim.deploy.severity' in sys.modules)))\n" % (cases,))
            out = subprocess.run([sys.executable, "-B", "-c", script], cwd=str(TREE), capture_output=True, text=True,
                                 env=ENV)
        self.assertEqual((out.returncode, out.stderr), (0, ""))
        self.assertEqual(out.stdout, repr(([0] * len(cases), False)))

    def test_reach_output_carries_the_mcpk_note_from_the_table(self):
        sentences = seat_checks.mcpk_sentences(self.data)
        for doc in self._case_documents():
            self.assertEqual(doc["mcpk_note"], self.data.mcpk_note)
            for sentence in sentences:
                self.assertIn(sentence, doc["mcpk_note"])
        status, out, err = _main(["--level", 10, "--as-of", self.as_of, "--format", "text"])
        self.assertEqual((status, err), (0, ""))
        self.assertEqual(out.splitlines()[-1], self.data.mcpk_note)


if __name__ == "__main__":
    unittest.main()
