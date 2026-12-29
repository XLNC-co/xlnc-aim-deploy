"""Tests of the seat refusals: one test per code with its exact message, and through the command its exit status;
the refusal table, its kinds, the echo caps, the order of the checks. Standard library unittest only; no network, no
clock, no key."""
import os as _os_packs
import tempfile as _tempfile_packs
_AIM_PACKS_EMPTY = _tempfile_packs.mkdtemp(prefix="aim-packs-empty-")
import atexit as _atexit_packs
import shutil as _shutil_packs
_atexit_packs.register(_shutil_packs.rmtree, _AIM_PACKS_EMPTY, True)
_os_packs.environ["AIM_PACKS_DIR"] = _AIM_PACKS_EMPTY
import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))

from aim.deploy import seat_data as sd        # noqa: E402
from aim.deploy import seat_scoring as ss     # noqa: E402
from aim.deploy import severity               # noqa: E402
from aim.deploy.tools import score_order      # noqa: E402

CODES = ("NO_RATINGS", "ORDER_MALFORMED", "ORDER_UNREADABLE", "DUPLICATE_RATING", "CATEGORY_INVALID",
         "LEVEL_OUT_OF_RANGE", "SECOND_LEVEL", "IDENTITY_UNKNOWN", "IDENTITY_NOT_SEATABLE", "IDENTITY_STRING_MISMATCH",
         "SEAT_SE_MISSING", "RHO_CAL_MISSING", "SEAT_RETIRED", "EXTREME_PATTERN", "OUT_OF_GRID", "SE_CHECK_FAILED", "INTERNAL_ERROR",
         "SEAT_DATA_PIN_MISMATCH", "SEAT_DATA_MIXED", "SEAT_DATA_INVALID", "PACK_UNKNOWN", "SCORER_UNAVAILABLE")
KIND = {"NO_RATINGS": "order", "ORDER_MALFORMED": "order", "ORDER_UNREADABLE": "order", "DUPLICATE_RATING": "order",
        "CATEGORY_INVALID": "order", "LEVEL_OUT_OF_RANGE": "order", "SECOND_LEVEL": "order",
        "IDENTITY_UNKNOWN": "order", "IDENTITY_NOT_SEATABLE": "order", "IDENTITY_STRING_MISMATCH": "order",
        "SEAT_SE_MISSING": "order", "RHO_CAL_MISSING": "order", "SEAT_RETIRED": "order", "EXTREME_PATTERN": "no_estimate", "OUT_OF_GRID": "no_estimate",
        "SE_CHECK_FAILED": "internal", "INTERNAL_ERROR": "internal", "SEAT_DATA_PIN_MISMATCH": "data",
        "SEAT_DATA_MIXED": "data", "SEAT_DATA_INVALID": "data", "PACK_UNKNOWN": "data",
        "SCORER_UNAVAILABLE": "environment"}
EXIT = {"order": 3, "no_estimate": 3, "data": 4, "environment": 5, "internal": 70}
M = "mistral-small-3-2-24b-instruct"
ENV = {"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1", "AIM_PACKS_DIR": _AIM_PACKS_EMPTY,
       "AIM_CALIBRATION_NOW_UTC": "2026-12-28T12:00:00Z"}


def _text(level, ratings, **extra):
    doc = {"schema": ss.ORDER_SCHEMA, "level": level, "ratings": ratings}
    doc.update(extra)
    return json.dumps(doc)


def _r(identity, category, **extra):
    out = {"identity": identity, "category": category}
    out.update(extra)
    return out


def _cli(args, stdin=None):
    out = subprocess.run([sys.executable, "-B", "-m", "aim.deploy.tools.score_order"] + args, cwd=str(TREE),
                         input=stdin, capture_output=True, env=ENV)
    return out.returncode, out.stdout.decode("utf-8"), out.stderr.decode("utf-8")


def _cli_text(text):
    return _cli(["--order", "-"], stdin=text.encode("utf-8"))


def _main(args, stdin=None):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        status = score_order.main(args)
    return status, out.getvalue(), err.getvalue()


def _message(code, **fields):
    """The message of a code, built here from the template of the refusal table."""
    return re.sub(r"<([a-z ]+)>", lambda m: fields[m.group(1).replace(" ", "_")], sd.REFUSALS[code][1])


def _malformed(detail):
    return _message("ORDER_MALFORMED", detail=detail)


def _readme_lines():
    return (TREE / "README.md").read_text(encoding="utf-8").split("\n")


def _level_words(levels):
    """Levels as the README writes them: "L8 and L12", "L9, L10 and L11"."""
    names = ["L%d" % level for level in sorted(set(levels))]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _seats(data, level=None, scored=None):
    out = [s for (_i, lv), s in data.seats.items() if level is None or lv == level]
    if scored is not None:
        out = [s for s in out if (s.severity_se is not None) == scored]
    return sorted(out, key=lambda s: (s.level, s.rank_within_order))


def _out_of_grid_cases(data):
    found = []
    for s in _seats(data, scored=True):
        for cats in ((0, 0, 0, 1), (8, 8, 8, 7)):
            doc = ss.score_order_document(_text(s.level, [_r(s.identity, k) for k in cats]))
            if not doc["scored"] and doc["refusal"]["code"] == "OUT_OF_GRID":
                found.append((s, cats, doc))
    return found


# Text-order cases of ORDER_MALFORMED: (name, text, detail, position)
GOOD = _r(M, 5)
MALFORMED_TEXT = [
    ("not_json", '{"schema": ', "the text is not JSON", None),
    ("not_object", "[10, 11]", "the order is not a JSON object", None),
    ("missing_key", json.dumps({"schema": ss.ORDER_SCHEMA, "ratings": [GOOD]}), "key 'level' is missing", None),
    ("unknown_key", _text(10, [GOOD], note="x"), "key 'note' is not known", None),
    ("repeated_key", '{"schema": "aim.deploy.seat_order.v1", "level": 10, "level": 11, "ratings": []}',
     "key 'level' is given twice", None),
    ("nan", _text(10, [GOOD]).replace('"category": 5', '"category": NaN'), "a number is NaN or Infinity", None),
    ("schema", _text(10, [GOOD]).replace("seat_order.v1", "seat_order.v2"), "schema is not aim.deploy.seat_order.v1",
     None),
    ("ratings_5", _text(10, 5), "ratings is not a list", None),
    ("ratings_ab", _text(10, "ab"), "ratings is not a list", None),
    ("ratings_list_5", _text(10, [GOOD, 5]), "rating 2 is not an object", 2),
    ("identity_list", _text(10, [GOOD, _r([M], 5)]), "the identity of rating 2 is not a string", 2),
    ("identity_number", _text(10, [GOOD, _r(7, 5)]), "the identity of rating 2 is not a string", 2),
    ("rating_id_number", _text(10, [GOOD, _r(M, 5, rating_id=7)]), "the rating_id of rating 2 is not a string", 2),
    ("level_one_value", _text([10], [GOOD]), "level is a list that does not name two levels", None),
    ("level_same_twice", _text([10, 10], [GOOD]), "level is a list that does not name two levels", None),
    # nested deeper than Python's JSON reader can follow: still a refused order, never an internal error
    ("nested_too_deep", "[" * 100000, "the text is not JSON", None),
    ("object_nested_too_deep", '{"a": ' * 50000 + "1" + "}" * 50000, "the text is not JSON", None),
]
# score_order cases: (name, ratings, detail, position)
MALFORMED_DIRECT = [
    ("ratings_5", 5, "ratings is not a list", None),
    ("rating_string", [(M, 5), "ab"], "rating 2 is not a pair or a triple", 2),
    ("rating_length_1", [(M, 5), (M,)], "rating 2 is not a pair or a triple", 2),
    ("rating_length_4", [(M, 5), (M, 5, "a", "b")], "rating 2 is not a pair or a triple", 2),
    ("identity_list", [(M, 5), ([M], 5)], "the identity of rating 2 is not a string", 2),
]


class SeatRefusalTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.data = sd.load_seat_data()
        cls.cli_malformed = {name: _cli_text(text) for name, text, _d, _p in MALFORMED_TEXT}

    def _refusal(self, order):
        doc = ss.score_order_document(order)
        self.assertFalse(doc["scored"])
        self.assertEqual(list(doc["refusal"]), list(ss.REFUSAL_KEYS))
        return doc["refusal"]

    def test_no_ratings(self):
        r = self._refusal(_text(10, []))
        self.assertEqual((r["code"], r["message"], r["level_named_by_caller"]),
                         ("NO_RATINGS", _message("NO_RATINGS"), 10))
        status, out, _err = _cli_text(_text(10, []))
        self.assertEqual(status, 3)
        self.assertEqual(json.loads(out)["refusal"]["code"], "NO_RATINGS")
        with self.assertRaises(ss.SeatRefusal) as cm:
            ss.score_order(10, [])
        self.assertEqual(cm.exception.code, "NO_RATINGS")

    def test_order_malformed(self):
        for name, _text_, detail, position in MALFORMED_TEXT:
            status, out, _err = self.cli_malformed[name]
            self.assertEqual(status, 3, name)
            r = json.loads(out)["refusal"]
            self.assertEqual((r["code"], r["message"], r["position"]), ("ORDER_MALFORMED", _malformed(detail), position),
                             name)
        for name, ratings, detail, position in MALFORMED_DIRECT:
            with self.assertRaises(ss.SeatRefusal, msg=name) as cm:
                ss.score_order(10, ratings)
            self.assertEqual((cm.exception.code, cm.exception.message, cm.exception.position),
                             ("ORDER_MALFORMED", _malformed(detail), position), name)

    def test_no_input_raises_a_python_error(self):
        for name, (status, out, err) in self.cli_malformed.items():
            self.assertEqual(status, 3, name)
            self.assertNotIn("Traceback", err)
            self.assertEqual(err, "")
            self.assertEqual(ss.dumps_document(json.loads(out)), out)
        for name, ratings, _d, _p in MALFORMED_DIRECT:
            with self.assertRaises(ss.SeatRefusal):
                ss.score_order(10, ratings)

    def test_order_unreadable(self):
        with tempfile.TemporaryDirectory() as tmp:
            status, out, err = _cli(["--order", str(Path(tmp) / "absent.json")])
            self.assertEqual(status, 3)
            self.assertEqual(json.loads(out)["refusal"]["code"], "ORDER_UNREADABLE")
            self.assertEqual(err, "")
            bad = Path(tmp) / "latin1.json"
            bad.write_bytes(_text(10, [_r("café", 5)]).encode("latin-1").replace(b"\\u00e9", b"\xe9"))
            status, out, _err = _cli(["--order", str(bad)])
            self.assertEqual(status, 3)
            self.assertEqual(json.loads(out)["refusal"]["code"], "ORDER_UNREADABLE")
        r = self._refusal(b'{"schema": "\xff"}')
        self.assertEqual((r["code"], r["message"], r["exit_status"]),
                         ("ORDER_UNREADABLE", _message("ORDER_UNREADABLE"), 3))
        self.assertIsNone(r["level_named_by_caller"])

    def _produce_every_code(self):
        """One refusal document for each of the 22 codes, made the way the tests of this file make them."""
        docs = {}
        docs["NO_RATINGS"] = ss.score_order_document(_text(10, []))
        docs["ORDER_MALFORMED"] = ss.score_order_document(_text(10, 5))
        docs["ORDER_UNREADABLE"] = ss.score_order_document(b"\xff")
        docs["DUPLICATE_RATING"] = ss.score_order_document(_text(10, [_r(M, 5, rating_id="a1"),
                                                                       _r(M, 6, rating_id="a1")]))
        docs["CATEGORY_INVALID"] = ss.score_order_document(_text(10, [_r(M, 5), _r(M, 6), _r(M, 9)]))
        docs["LEVEL_OUT_OF_RANGE"] = ss.score_order_document(_text(13, [_r(M, 5)]))
        docs["SECOND_LEVEL"] = ss.score_order_document(_text([10, 11], [_r(M, 5)]))
        docs["IDENTITY_UNKNOWN"] = ss.score_order_document(_text(10, [_r("my-judge", 5)]))
        docs["IDENTITY_NOT_SEATABLE"] = ss.score_order_document(_text(9, [_r("deepseek-v4-1-flash", 4)]))
        refused = _seats(self.data, scored=False)[0]
        sibling = [i for i in self.data.table_identities
                   if i != refused.identity and sd._base_identity(i) == refused.identity][0]
        docs["IDENTITY_STRING_MISMATCH"] = ss.score_order_document(_text(refused.level, [_r(sibling, 5)]))
        docs["SEAT_SE_MISSING"] = ss.score_order_document(_text(refused.level, [_r(refused.identity, 5)]))
        estimated = [s.identity for s in _seats(self.data, scored=True) if s.level == 8 and s.role != "FIXED_ROW"][:2]
        l8 = sd.load_seat_data(pack_id="cal_2027_01_l8l12")
        estimated_l8 = [s.identity for s in _seats(l8, scored=True) if s.level == 8 and s.role != "FIXED_ROW"][:2]
        docs["RHO_CAL_MISSING"] = ss.score_order_document(_text(8, [_r(estimated_l8[0], 4), _r(estimated_l8[1], 5)]),
                                                          data=l8)
        docs["EXTREME_PATTERN"] = ss.score_order_document(_text(10, [_r(M, 0), _r(M, 0)]))
        docs["OUT_OF_GRID"] = _out_of_grid_cases(self.data)[0][2]
        example = (TREE / "data" / "seat_orders" / "order_l10.json").read_text(encoding="utf-8")
        with mock.patch.object(ss, "_information", lambda *a: 2.0):
            docs["SE_CHECK_FAILED"] = ss.score_order_document(example)
        with mock.patch.object(ss, "_score", side_effect=RuntimeError("boom")):
            docs["INTERNAL_ERROR"] = ss.score_order_document(example)
        for code, detail, file in (("SEAT_DATA_PIN_MISMATCH", None, sd.STEP_FILE),
                                   ("SEAT_DATA_INVALID", None, None)):
            with mock.patch.object(sd, "load_seat_data", side_effect=sd.SeatDataRefused(code, file, detail)):
                docs[code] = ss.score_order_document(example)
        try:
            sd.load_seat_data(step_path=TREE / "data" / "step_values_oct25.json")
        except sd.SeatDataRefused as e:
            with mock.patch.object(sd, "load_seat_data", side_effect=e):
                docs["SEAT_DATA_MIXED"] = ss.score_order_document(example)
        with mock.patch.dict(sys.modules, {"numpy": None}):
            docs["SCORER_UNAVAILABLE"] = ss.score_order_document(example)
        import dataclasses
        seats = dict(self.data.seats)
        seats[(M, 10)] = dataclasses.replace(seats[(M, 10)], status="retired")
        docs["SEAT_RETIRED"] = ss.score_order_document(example, data=dataclasses.replace(self.data, seats=seats))
        try:
            sd.load_seat_data(pack_id="no-such-pack")
        except sd.SeatDataRefused as e:
            with mock.patch.object(sd, "load_seat_data", side_effect=e):
                docs["PACK_UNKNOWN"] = ss.score_order_document(example)
        return docs

    def test_refusal_table_is_complete(self):
        self.assertEqual(tuple(sd.REFUSALS), CODES)
        docs = self._produce_every_code()
        self.assertEqual(set(docs), set(CODES))
        for code, doc in docs.items():
            self.assertFalse(doc["scored"], code)
            self.assertEqual(doc["refusal"]["code"], code)
            template = re.escape(sd.REFUSALS[code][1])
            pattern = re.sub(r"<([a-z ]+)>", ".+", template.replace(r"\ ", " ").replace("\\<", "<").replace("\\>", ">"))
            if code == "IDENTITY_STRING_MISMATCH":
                pattern = ".+"
            self.assertRegex(doc["refusal"]["message"], "^" + pattern + "$", code)
            self.assertTrue(doc["refusal"]["message"].startswith(code + ": "))
        # The README refusal table: one row for each code, in the order of the table, with the code's kind and the
        # fixed part of its message as the table holds it (fields in angle brackets, not filled in); for
        # SEAT_DATA_MIXED its two fixed sentences.
        readme = (TREE / "README.md").read_text(encoding="utf-8").split("\n")
        start = readme.index("| code | kind | message (values in angle brackets are filled in) |")
        self.assertEqual(readme[start + 1], "|---|---|---|")
        rows = readme[start + 2:start + 2 + len(CODES)]
        self.assertFalse(readme[start + 2 + len(CODES)].startswith("|"))
        self.assertEqual(len([line for line in readme if re.match(r"^\| `[A-Z_]+` \| [a-z_]+ \| ", line)]), len(CODES))
        for code, line in zip(CODES, rows):
            kind, template = sd.REFUSALS[code][0], sd.REFUSALS[code][1]
            if code == "SEAT_DATA_MIXED":
                cell = " or ".join("`%s`" % _message(code, detail=d) for d in (sd._MIXED_STEP_FILE, sd._MIXED_ROWS))
            else:
                cell = "`%s`" % template
            self.assertEqual(line, "| `%s` | %s | %s |" % (code, kind, cell), code)

    def test_refusal_kind_for_every_code(self):
        for code in CODES:
            kind, _template, remedy = sd.REFUSALS[code]
            self.assertEqual(kind, KIND[code])
            doc = ss.refusal_document(code, calibration_version="x")
            self.assertEqual(doc["refusal"]["kind"], KIND[code])
            self.assertEqual(doc["refusal"]["exit_status"], EXIT[KIND[code]])
            self.assertEqual(ss.exit_status_of(doc), EXIT[KIND[code]])
        self.assertEqual(sd.EXIT_BY_KIND, EXIT)
        status, out, _err = _cli_text(_text(10, []))
        self.assertEqual(status, json.loads(out)["refusal"]["exit_status"])
        example = (TREE / "data" / "seat_orders" / "order_l10.json")
        with mock.patch.object(sd, "load_seat_data", side_effect=sd.SeatDataRefused("SEAT_DATA_INVALID")):
            status, out, _err = _main(["--order", str(example)])
        self.assertEqual((status, json.loads(out)["refusal"]["exit_status"]), (4, 4))
        with mock.patch.object(ss, "_information", lambda *a: 2.0):
            status, out, _err = _main(["--order", str(example)])
        self.assertEqual((status, json.loads(out)["refusal"]["exit_status"]), (70, 70))

    def test_document_function_never_raises_for_a_refusal(self):
        for name, text, _d, _p in MALFORMED_TEXT:
            for order in (text, text.encode("utf-8")):
                self.assertEqual(ss.score_order_document(order)["refusal"]["code"], "ORDER_MALFORMED", name)
            try:
                mapping = json.loads(text)
            except (ValueError, RecursionError):
                continue
            if name not in ("repeated_key", "nan"):
                self.assertFalse(ss.score_order_document(mapping)["scored"], name)
        for odd in (5, None, [1, 2], 3.5, object()):
            r = ss.score_order_document(odd)["refusal"]
            self.assertEqual((r["code"], r["message"]), ("ORDER_MALFORMED", _malformed("the order is not a JSON object")))
        for doc in self._produce_every_code().values():
            self.assertFalse(doc["scored"])

    def test_internal_error_is_a_refusal_with_exit_70(self):
        secret = "/srv/example-private-folder/order.json"
        example = (TREE / "data" / "seat_orders" / "order_l10.json")
        with mock.patch.object(ss, "_score", side_effect=RuntimeError("could not open " + secret)):
            doc = ss.score_order_document(example.read_text(encoding="utf-8"))
            status, out, err = _main(["--order", str(example)])
        self.assertEqual((doc["refusal"]["code"], doc["refusal"]["message"]), ("INTERNAL_ERROR", _message("INTERNAL_ERROR")))
        self.assertNotIn("example-private-folder", ss.dumps_document(doc))
        self.assertEqual(status, 70)
        self.assertEqual(json.loads(out)["refusal"]["code"], "INTERNAL_ERROR")
        self.assertNotIn("example-private-folder", out)
        with mock.patch.object(ss, "score_order_document", side_effect=RuntimeError("could not open " + secret)):
            status, out, err = _main(["--order", str(example)])
        self.assertEqual(status, 70)
        self.assertEqual(json.loads(out)["refusal"]["code"], "INTERNAL_ERROR")
        self.assertNotIn("example-private-folder", out)
        self.assertEqual(len(err.splitlines()), 1)
        self.assertTrue(err.startswith("RuntimeError: "))
        self.assertNotIn("Traceback", err)

    def test_echoed_values_are_capped(self):
        long_identity = "j" * 5000
        r = self._refusal(_text(10, [_r(long_identity, 5)]))
        self.assertEqual(r["code"], "IDENTITY_UNKNOWN")
        echoed = r["message"][len("IDENTITY_UNKNOWN: "):-len(" is not an identity of the Cal-2027.01 records.")]
        self.assertLessEqual(len(echoed), 63)
        self.assertTrue(echoed.endswith("..."))
        self.assertEqual(len(r["given_identity"]), 200)
        self.assertNotIn("\n", r["message"])
        long_id = "r" * 5000
        r = self._refusal(_text(10, [_r(M, 5, rating_id=long_id), _r(M, 6, rating_id=long_id)]))
        self.assertEqual(r["code"], "DUPLICATE_RATING")
        echoed = r["message"][len("DUPLICATE_RATING: rating_id "):-len(" appears more than once.")]
        self.assertLessEqual(len(echoed), 63)
        longest = max(self.data.table_identities, key=len)
        self.assertLessEqual(len(repr(longest)), 60)
        seated = max((s for s in _seats(self.data) if "@" in s.identity), key=lambda s: len(s.identity))
        given = sd._base_identity(seated.identity) + "@2000-01-01" + "x" * 300
        r = self._refusal(_text(seated.level, [_r(given, 5)]))
        if r["code"] == "IDENTITY_STRING_MISMATCH":
            self.assertIn(repr(seated.identity), r["message"])
            self.assertEqual(r["expected_identity"], seated.identity)
            self.assertNotIn("x" * 70, r["message"])
        # A value nested deeper than repr can follow is echoed the same way, and the order is refused, not an
        # internal error (an order given as a mapping, where the JSON reader does not stand in the way).
        deep, twin, other, deep_map = 5, 5, 6, 5
        for _ in range(100000):
            deep, twin, other, deep_map = [deep], [twin], [other], {"a": deep_map}
        with self.assertRaises(RecursionError):
            repr(deep)
        order = {"schema": ss.ORDER_SCHEMA, "level": 10, "ratings": [{"identity": M, "category": deep}]}
        r = ss.score_order_document(order)["refusal"]
        self.assertEqual((r["code"], r["message"]), ("CATEGORY_INVALID", _message("CATEGORY_INVALID", n="1",
                                                                                  repr="[" * 60 + "...")))
        check = ss.check_order_document(order)
        self.assertEqual(check["first_refusal"], r)
        r = ss.score_order_document(dict(order, level=deep_map, ratings=[GOOD]))["refusal"]
        self.assertEqual((r["code"], r["message"]), ("LEVEL_OUT_OF_RANGE", _message("LEVEL_OUT_OF_RANGE",
                                                                                    repr="{'a': " * 10 + "...")))
        r = ss.score_order_document(dict(order, level=[deep, twin], ratings=[GOOD]))["refusal"]
        self.assertEqual((r["code"], r["message"]), ("ORDER_MALFORMED",
                                                     _malformed("level is a list that does not name two levels")))
        r = ss.score_order_document(dict(order, level=[deep, other], ratings=[GOOD]))["refusal"]
        self.assertEqual((r["code"], r["message"]), ("SECOND_LEVEL", _message("SECOND_LEVEL", a="[" * 60 + "...",
                                                                              b="[" * 60 + "...")))
        r = ss.score_order_document(dict(order, ratings=[dict(GOOD, level=deep)]))["refusal"]
        self.assertEqual((r["code"], r["position"]), ("SECOND_LEVEL", 1))

    def test_repeated_key_is_refused_on_every_route(self):
        text = dict((n, t) for n, t, _d, _p in MALFORMED_TEXT)["repeated_key"]
        want = _malformed("key 'level' is given twice")
        with self.assertRaises(ss.SeatRefusal) as cm:
            ss.parse_order(text)
        self.assertEqual(cm.exception.message, want)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "order.json"
            path.write_text(text, encoding="utf-8")
            status, out, _err = _cli(["--order", str(path)])
        self.assertEqual((status, json.loads(out)["refusal"]["message"]), (3, want))
        status, out, _err = _cli_text(text)
        self.assertEqual((status, json.loads(out)["refusal"]["message"]), (3, want))

    def test_duplicate_rating(self):
        r = self._refusal(_text(10, [_r(M, 5, rating_id="a1"), _r(M, 6, rating_id="a1")]))
        self.assertEqual((r["code"], r["message"], r["position"], r["level_named_by_caller"]),
                         ("DUPLICATE_RATING", _message("DUPLICATE_RATING", repr="'a1'"), 2, 10))
        with self.assertRaises(ss.SeatRefusal) as cm:
            ss.score_order(10, [(M, 5, "a1"), (M, 6, "a2"), (M, 5, "a1")])
        self.assertEqual((cm.exception.code, cm.exception.position), ("DUPLICATE_RATING", 3))
        self.assertTrue(ss.score_order_document(_text(10, [_r(M, 5, rating_id="a1"), _r(M, 6)]))["scored"])

    def test_category_invalid(self):
        for value, shown in ((9, "9"), (-1, "-1"), (5.0, "5.0"), ("5", "'5'"), (True, "True"), (None, "None")):
            r = self._refusal(_text(10, [_r(M, 5), _r(M, 6), _r(M, value)]))
            self.assertEqual((r["code"], r["message"], r["position"], r["level_named_by_caller"]),
                             ("CATEGORY_INVALID", _message("CATEGORY_INVALID", n="3", repr=shown), 3, 10), value)
        status, out, _err = _cli_text(_text(10, [_r(M, 5), _r(M, 6), _r(M, 9)]))
        self.assertEqual((status, json.loads(out)["refusal"]["code"]), (3, "CATEGORY_INVALID"))

    def test_level_out_of_range(self):
        for value, shown in ((7, "7"), (13, "13"), ("10", "'10'"), (True, "True"), (10.0, "10.0")):
            r = self._refusal(_text(value, [_r(M, 5)]))
            self.assertEqual((r["code"], r["message"], r["level_named_by_caller"], r["position"]),
                             ("LEVEL_OUT_OF_RANGE", _message("LEVEL_OUT_OF_RANGE", repr=shown), None, None), value)
        status, out, _err = _cli_text(_text(13, [_r(M, 5)]))
        self.assertEqual((status, json.loads(out)["refusal"]["code"]), (3, "LEVEL_OUT_OF_RANGE"))

    def test_second_level(self):
        want = _message("SECOND_LEVEL", a="10", b="11")
        r = self._refusal(_text([10, 11], [_r(M, 5)]))
        self.assertEqual((r["code"], r["message"], r["position"]), ("SECOND_LEVEL", want, None))
        r = self._refusal(_text(10, [_r(M, 5), _r(M, 6, level=11)]))
        self.assertEqual((r["code"], r["message"], r["position"]), ("SECOND_LEVEL", want, 2))
        self.assertTrue(ss.score_order_document(_text(10, [_r(M, 5), _r(M, 6, level=10)]))["scored"])
        status, out, _err = _cli_text(_text([10, 11], [_r(M, 5)]))
        self.assertEqual((status, json.loads(out)["refusal"]["code"]), (3, "SECOND_LEVEL"))

    def test_identity_unknown(self):
        r = self._refusal(_text(10, [_r(M, 5), _r("my-judge", 5)]))
        self.assertEqual((r["code"], r["message"], r["position"], r["level_named_by_caller"], r["given_identity"]),
                         ("IDENTITY_UNKNOWN", _message("IDENTITY_UNKNOWN", repr="'my-judge'"), 2, 10, "my-judge"))
        r = self._refusal(_text(10, [_r(M.upper(), 5)]))
        self.assertEqual(r["code"], "IDENTITY_UNKNOWN")
        r = self._refusal(_text(10, [_r(" " + M, 5)]))
        self.assertEqual(r["code"], "IDENTITY_UNKNOWN")

    def test_identity_not_seatable(self):
        r = self._refusal(_text(9, [_r("deepseek-v4-1-flash", 4), _r("deepseek-v4-1-flash", 5)]))
        self.assertEqual((r["code"], r["message"], r["position"], r["given_identity"]),
                         ("IDENTITY_NOT_SEATABLE",
                          _message("IDENTITY_NOT_SEATABLE", identity="deepseek-v4-1-flash", level="9"),
                          1, "deepseek-v4-1-flash"))
        never = sorted(i for i in self.data.table_identities
                       if not any(i == j for j, _l in self.data.seats) and
                       not any(sd._base_identity(j) == sd._base_identity(i) for j, _l in self.data.seats))
        self.assertTrue(never)
        for identity in never:
            for level in sd.LEVELS:
                self.assertEqual(self._refusal(_text(level, [_r(identity, 4)]))["code"], "IDENTITY_NOT_SEATABLE")

    def test_identity_string_mismatch_names_the_right_string(self):
        bases = sorted({sd._base_identity(i) for i in self.data.table_identities if "@" in i})
        self.assertEqual(len(bases), 4)
        checked = 0
        for base in bases:
            strings = {base} | {i for i in self.data.table_identities if sd._base_identity(i) == base}
            for level in sd.LEVELS:
                seated = [i for i in strings if (i, level) in self.data.seats]
                if len(seated) != 1:
                    continue
                for given in sorted(strings - set(seated)):
                    r = self._refusal(_text(level, [_r(given, 4), _r(given, 5)]))
                    self.assertEqual((r["code"], r["expected_identity"], r["given_identity"], r["position"]),
                                     ("IDENTITY_STRING_MISMATCH", seated[0], given, 1), (given, level))
                    self.assertIn("the seat for this model is %r, not %r." % (seated[0], given), r["message"])
                    checked += 1
        bare_glm = [i for i in self.data.table_identities
                    if "@" not in i and not any(i == j for j, _l in self.data.seats)
                    and any(sd._base_identity(j) == i for j, _l in self.data.seats)]
        self.assertEqual(len(bare_glm), 1)
        for level in sd.LEVELS:
            self.assertEqual(self._refusal(_text(level, [_r(bare_glm[0], 4)]))["code"], "IDENTITY_STRING_MISMATCH")
        self.assertGreater(checked, 5)

    def test_identity_string_mismatch_says_when_the_right_seat_is_refused(self):
        refused = _seats(self.data, scored=False)
        bare = {s.identity for s in refused}
        self.assertEqual(len(bare), 1)
        (bare,) = bare
        dated = [i for i in self.data.table_identities if i != bare and sd._base_identity(i) == bare][0]
        too = sd._SEAT_REFUSED_TOO
        for s in refused:
            r = self._refusal(_text(s.level, [_r(dated, 5), _r(dated, 6)]))
            self.assertEqual(r["code"], "IDENTITY_STRING_MISMATCH")
            self.assertEqual(r["message"],
                             "IDENTITY_STRING_MISMATCH: at L%d the seat for this model is %r, not %r. %s Ratings read "
                             "under one string are not scored under the other." % (s.level, bare, dated, too))
        for level in sorted({lv for i, lv in self.data.seats if i == dated}):
            r = self._refusal(_text(level, [_r(bare, 5)]))
            self.assertEqual(r["message"], _message("IDENTITY_STRING_MISMATCH", level=str(level),
                                                    repr_right=repr(dated), repr_given=repr(bare)))
        # The README's example of a model with two strings is this one, with the levels of the data.
        self.assertIn("For example `%s` has a seat at %s, and `%s` at %s." % (
            dated, _level_words(lv for i, lv in self.data.seats if i == dated), bare,
            _level_words(lv for i, lv in self.data.seats if i == bare)), "\n".join(_readme_lines()))

    def test_three_cells_without_seat_se_are_refused(self):
        refused = _seats(self.data, scored=False)
        self.assertEqual(len(refused), 3)
        for s in refused:
            r = self._refusal(_text(s.level, [_r(s.identity, 5), _r(s.identity, 6)]))
            self.assertEqual((r["code"], r["message"], r["given_identity"], r["level_named_by_caller"]),
                             ("SEAT_SE_MISSING", _message("SEAT_SE_MISSING", identity=s.identity, level=str(s.level)),
                              s.identity, s.level))
            other = _seats(self.data, level=s.level, scored=True)[0]
            r = self._refusal(_text(s.level, [_r(other.identity, 5), _r(s.identity, 6)]))
            self.assertEqual((r["code"], r["position"]), ("SEAT_SE_MISSING", 2))
        # The README names the three seats, read here from the data.
        (identity,) = {s.identity for s in refused}
        self.assertIn("Three seats have no seat standard error: `%s` at %s. The table lists them with their rank. The "
                      "scorer refuses an order that uses one (`SEAT_SE_MISSING`), and the picker skips them."
                      % (identity, _level_words([s.level for s in refused])), _readme_lines())
        status, out, _err = _cli_text(_text(refused[0].level, [_r(refused[0].identity, 5)]))
        self.assertEqual((status, json.loads(out)["refusal"]["code"]), (3, "SEAT_SE_MISSING"))

    def test_extreme_pattern(self):
        for level in sd.LEVELS:
            scored = _seats(self.data, level=level, scored=True)
            for k in (0, 8):
                for judges in (scored[:1], scored[:2]):
                    r = self._refusal(_text(level, [_r(s.identity, k) for s in judges for _ in range(3)]))
                    self.assertEqual((r["code"], r["message"], r["level_named_by_caller"]),
                                     ("EXTREME_PATTERN", _message("EXTREME_PATTERN"), level))
        vectors = json.loads((TREE / "tests" / "seat_vectors.json").read_text(encoding="utf-8"))["vectors"]
        for row in vectors:
            cats = [k for j in row["judges"] for k in j["categories"]]
            extreme = all(k == 0 for k in cats) or all(k == 8 for k in cats)
            self.assertEqual(row["expect"] == "EXTREME_PATTERN", extreme)

    def test_out_of_grid(self):
        cases = _out_of_grid_cases(self.data)
        self.assertGreater(len(cases), 0)
        for _s, _cats, doc in cases:
            self.assertEqual((doc["refusal"]["message"], doc["refusal"]["kind"]),
                             (_message("OUT_OF_GRID"), "no_estimate"))
            self.assertIsNone(doc["location"])
        s, cats, _doc = cases[0]
        status, out, _err = _cli_text(_text(s.level, [_r(s.identity, k) for k in cats]))
        self.assertEqual((status, json.loads(out)["refusal"]["code"]), (3, "OUT_OF_GRID"))
        example = (TREE / "data" / "seat_orders" / "order_l10.json").read_text(encoding="utf-8")
        with mock.patch.object(severity, "_stop_reason", lambda *a: "OUT_OF_CALIBRATED_RANGE"):
            self.assertEqual(self._refusal(example)["code"], "OUT_OF_GRID")

    def test_out_of_grid_is_not_called_extreme(self):
        for _s, cats, doc in _out_of_grid_cases(self.data):
            self.assertNotIn("no finite location estimate", doc["refusal"]["message"])
            self.assertFalse(all(k == cats[0] for k in cats))

    def test_se_check_failed(self):
        example = (TREE / "data" / "seat_orders" / "order_l10.json")
        with mock.patch.object(ss, "_information", lambda *a: 2.0):
            r = self._refusal(example.read_text(encoding="utf-8"))
            status, out, _err = _main(["--order", str(example)])
        self.assertEqual((r["code"], r["message"], r["kind"], r["exit_status"]),
                         ("SE_CHECK_FAILED", _message("SE_CHECK_FAILED"), "internal", 70))
        self.assertEqual((status, json.loads(out)["refusal"]["code"]), (70, "SE_CHECK_FAILED"))

    def test_refusal_precedence(self):
        with mock.patch.object(sd, "load_seat_data", side_effect=sd.SeatDataRefused("SEAT_DATA_INVALID")):
            self.assertEqual(self._refusal(_text(10, []))["code"], "SEAT_DATA_INVALID")
        refused = _seats(self.data, level=10, scored=False)[0]
        ratings = [_r(M, 0, rating_id="x"), _r(M, 0, rating_id="x"), _r(refused.identity, 0), _r("my-judge", 0),
                   _r(M, 9), 5]
        steps = [(13, ratings, "ORDER_MALFORMED"),
                 (13, ratings[:5], "LEVEL_OUT_OF_RANGE"),
                 (10, ratings[:5], "CATEGORY_INVALID"),
                 (10, ratings[:4], "DUPLICATE_RATING"),
                 (10, [ratings[0]] + ratings[2:4], "IDENTITY_UNKNOWN"),
                 (10, ratings[:1] + ratings[2:3], "SEAT_SE_MISSING"),
                 (10, ratings[:1], "EXTREME_PATTERN")]
        for level, rs, code in steps:
            self.assertEqual(self._refusal(_text(level, rs))["code"], code, code)
        self.assertEqual(self._refusal(_text(13, []))["code"], "LEVEL_OUT_OF_RANGE")
        self.assertEqual(self._refusal(_text(10, []))["code"], "NO_RATINGS")
        s, cats, _doc = _out_of_grid_cases(self.data)[0]
        with mock.patch.object(ss, "_information", lambda *a: 2.0):
            self.assertEqual(self._refusal(_text(s.level, [_r(s.identity, k) for k in cats]))["code"], "OUT_OF_GRID")
            self.assertEqual(self._refusal(_text(10, [_r(M, 5), _r(M, 6)]))["code"], "SE_CHECK_FAILED")

    def test_scorer_unavailable_without_numpy(self):
        code = ("import sys, json\nsys.modules['numpy'] = None\nfrom aim.deploy import seat_scoring as ss\n"
                "doc = ss.score_order_document(open('data/seat_orders/order_l10.json').read())\n"
                "sys.stdout.write(json.dumps([doc['refusal']['code'], doc['refusal']['kind'], doc['refusal']['message']]))\n")
        out = subprocess.run([sys.executable, "-B", "-c", code], cwd=str(TREE), capture_output=True, text=True, env=ENV)
        self.assertEqual(json.loads(out.stdout), ["SCORER_UNAVAILABLE", "environment", _message("SCORER_UNAVAILABLE")])
        code = ("import sys\nsys.modules['numpy'] = None\nfrom aim.deploy.tools import score_order\n"
                "sys.exit(score_order.main(['--order', 'data/seat_orders/order_l10.json']))\n")
        out = subprocess.run([sys.executable, "-B", "-c", code], cwd=str(TREE), capture_output=True, text=True, env=ENV)
        self.assertEqual(out.returncode, 5)
        self.assertEqual(json.loads(out.stdout)["refusal"]["code"], "SCORER_UNAVAILABLE")
        self.assertEqual(out.stderr, "")


if __name__ == "__main__":
    unittest.main()
