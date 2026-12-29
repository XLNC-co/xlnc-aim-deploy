"""Tests of the warnings key, the remedies and the message table aim.deploy.messages. Standard library unittest only;
no network, no clock, no key."""
import os as _os_packs
import tempfile as _tempfile_packs
_AIM_PACKS_EMPTY = _tempfile_packs.mkdtemp(prefix="aim-packs-empty-")
import atexit as _atexit_packs
import shutil as _shutil_packs
_atexit_packs.register(_shutil_packs.rmtree, _AIM_PACKS_EMPTY, True)
_os_packs.environ["AIM_PACKS_DIR"] = _AIM_PACKS_EMPTY
import ast
import inspect
import json
import re
import subprocess
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))

from aim.deploy import messages               # noqa: E402
from aim.deploy import seat_data as sd        # noqa: E402
from aim.deploy import seat_scoring as ss     # noqa: E402

ENV = {"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1", "AIM_PACKS_DIR": _AIM_PACKS_EMPTY,
       "AIM_CALIBRATION_NOW_UTC": "2026-12-28T12:00:00Z"}
FURNITURE = ("above", "below", "button", "panel", "page", "click", "screen")
WALKTHROUGH_COMMAND = ".venv/bin/python3 -B -m aim.deploy.tools.score_order --order data/seat_orders/order_l10.json --format text"
REMEDIES = {
    "NO_RATINGS": "Add at least one rating to the order and send it again.",
    "ORDER_MALFORMED": ("Send a JSON object with the keys schema, level and ratings. The files in data/seat_orders show "
                        "the form."),
    "ORDER_UNREADABLE": "Check the path of the order file, and save the order as UTF-8 text.",
    "DUPLICATE_RATING": "Give each rating its own rating_id, or leave rating_id out.",
    "CATEGORY_INVALID": "Use a whole number from 0 to 8 for every category.",
    "LEVEL_OUT_OF_RANGE": "Name one of the levels 8, 9, 10, 11 or 12, as a whole number.",
    "SECOND_LEVEL": "Send one order for each level.",
    "IDENTITY_UNKNOWN": ("Use the identity string of a judge that this calibration lists for the level, or leave the "
                         "ratings from that judge out. The option --list-level prints the list."),
    "IDENTITY_NOT_SEATABLE": ("Leave the ratings from that judge out of this order. The option --list-level prints the "
                              "judges that have a seat at a level."),
    "IDENTITY_STRING_MISMATCH": ("Check which identity string your ratings were read under. If it is the string that "
                                 "has the seat, send them under that string. If it is not, leave them out."),
    "SEAT_SE_MISSING": "Leave the ratings from that judge out of this order and send it again.",
    "RHO_CAL_MISSING": ("Score the order with a pack whose manifest publishes rho_cal_by_level for this level, or score one "
                        "estimated seat, or one estimated seat with FIXED_ROW seats."),
    "SEAT_RETIRED": ("Score the order with --pack and an earlier pack in which this seat was active (the command "
                     "python3 -B -m aim.deploy.tools.packs list prints the packs), or leave the ratings from that judge "
                     "out."),
    "EXTREME_PATTERN": ("Report this order as not scored. No change to the form of the order gives a location for these "
                        "ratings."),
    "OUT_OF_GRID": ("Report this order as not scored. No change to the form of the order gives a location for these "
                    "ratings."),
    "SE_CHECK_FAILED": ("This is a fault in the scorer or its data, not in your order. Make a fresh clone of the "
                        "repository and score the order again."),
    "INTERNAL_ERROR": ("This is a fault in the scorer or its data, not in your order. Make a fresh clone of the "
                       "repository and score the order again."),
    "SEAT_DATA_PIN_MISMATCH": ("A data file in this copy has changed. Make a fresh clone of the repository and score "
                               "the order again."),
    "SEAT_DATA_MIXED": ("Use the step file and the published table that ship with this repository for the Cal-2027.01 "
                        "seats, unchanged."),
    "SEAT_DATA_INVALID": ("A data file in this copy is missing or has changed. Make a fresh clone of the repository and "
                          "score the order again."),
    "PACK_UNKNOWN": ("Name a pack that the command python3 -B -m aim.deploy.tools.packs list prints as a seat pack, "
                     "or leave --pack out to use the default pack."),
    "SCORER_UNAVAILABLE": "Run the command with a Python that has numpy.",
}
# Each message id with the example fields of its planned sentence and that sentence.
EXAMPLES = {
    "NOT_PICKABLE_AFTER": (
        {"identity": "deepseek-v4-pro", "not_pickable_after_utc": "2026-12-28T00:00:00Z"},
        "deepseek-v4-pro is not pickable from 2026-12-28T00:00:00Z in the published table. Ratings you already hold "
        "from it are scored here at any date."),
    "SEAT_DEPRECATED": (
        {"identity": "deepseek-v4-pro", "level": 10, "pack": "cal_2027_02_l8l12"},
        "deepseek-v4-pro at L10 is deprecated in calibration pack cal_2027_02_l8l12. Its ratings are still scored, and "
        "a later pack may retire it."),
    "CHECK_ALL": ({"n_ratings": 4, "level": 10}, "Ratings read: 4. All of them pass the scorer's checks for L10."),
    "CHECK_SOME": (
        {"n_ratings": 5, "level": 10, "n_passing": 3, "n_failing": 2, "positions": "2, 5"},
        "Ratings read: 5. Pass the scorer's checks for L10: 3. Do not pass: 2, at these positions in the order: 2, 5."),
    "CHECK_NOTE": ({}, "This check scores nothing. An order that passes it can still be refused when it is scored."),
    "ROW_REACH": (
        {"row": 1, "level": 10, "n_listed": 5, "n_reached": 4},
        "Row 1: a key is set. Of the judges of L10 its list names (5), 4 would be reached through this row at the "
        "time given."),
    "ROW_NO_LIST": (
        {"row": 1},
        "Row 1: no list yet. Give this row a list of judges or a saved listing to see what its key would reach."),
    "ROW_KEY_NOT_SET": (
        {"row": 2, "level": 10, "n_listed": 3},
        "Row 2: no key is set under the variable name this row gives. None of the judges of L10 its list names (3) "
        "would be reached through this row."),
    "ROW_NOT_NEEDED": (
        {"row": 3, "level": 10},
        "Row 3: a key is set, but no judge of L10 would be reached through this row at the time given. Each judge its "
        "list names is not pickable at that time, has no seat standard error, is already counted for an earlier row, "
        "or cannot be seated with the pack and the routes file in use."),
    "ROW_NO_JUDGE_OF_LEVEL": ({"row": 2, "level": 10}, "Row 2: its list names no judge of L10."),
    "JUDGE_REACHED": ({"row": 1}, "Would be reached through row 1."),
    "JUDGE_REACHED_UNTIL": (
        {"row": 1, "not_pickable_after_utc": "2026-12-28T00:00:00Z"},
        "Would be reached through row 1. It is not pickable from 2026-12-28T00:00:00Z on."),
    "JUDGE_NO_ROW": ({}, "No row lists it, so it would not be reached."),
    "JUDGE_KEY_NOT_SET": ({"row": 2}, "Row 2 lists it, and no key is set for that row, so it would not be reached."),
    "JUDGE_NOT_PICKABLE": (
        {"not_pickable_after_utc": "2026-12-28T00:00:00Z"},
        "Not pickable from 2026-12-28T00:00:00Z in the published table, so it would be skipped for new reads at the "
        "time given. Ratings you already hold from it still score."),
    "JUDGE_NO_SEAT_SE": (
        {}, "It has no seat standard error, so the scorer would refuse its ratings. It would be skipped."),
    "JUDGE_UNREACHABLE_PROVIDER": (
        {}, "The pack names a provider for it that this build does not support, so it would be skipped."),
    "JUDGE_NO_PERFORMER": ({}, "The routes file has no entry for it, so it would be skipped."),
    "JUDGE_RETIRED": ({}, "It is marked as retired in this seating, so it would be skipped."),
    "JUDGE_SKIPPED_OTHER": (
        {"word": "ALREADY_SEATED"}, "It would be skipped. The picker's word for the reason is ALREADY_SEATED."),
    "CALLS_OFF": (
        {}, "This release makes no live judge call. This command sends nothing anywhere and reads no key: it is told "
            "only whether a variable is set."),
    "USED_FIRST": (
        {"identity": "mistral-small-3-2-24b-instruct", "level": 10, "rank": 1, "n_judges": 15},
        "With these rows, mistral-small-3-2-24b-instruct would be used first at L10. It is number 1 of 15 in the MCpk "
        "order."),
    "FIRST_IN_ORDER_NOT_REACHED": (
        {"first_identity": "deepseek-v4-pro", "identity": "z-ai-glm-5-3-flash@2026-12-15", "level": 12, "rank": 2,
         "n_judges": 12},
        "The first judge in the MCpk order at L12 is deepseek-v4-pro. It would not be reached with these rows at the "
        "time given, so z-ai-glm-5-3-flash@2026-12-15 would be used first. That judge is number 2 of 12 in the MCpk "
        "order."),
    "NO_JUDGE_REACHABLE": (
        {"level": 10},
        "No judge of L10 would be reached with these rows at the time given. Ratings you already hold can still be "
        "scored, and that needs no key."),
    "NO_ROWS": (
        {}, "No rows were given, so no judge would be reached. This command assumes nothing about what a key would "
            "reach: give it a rows file with a list for each key."),
    "KEY_FOOTER": (
        {}, "A variable that is set counts as a key that is present. This command does not read its value, so it "
            "cannot tell whether a service would accept the key."),
}


def _example(level):
    return (TREE / "data" / "seat_orders" / ("order_l%d.json" % level)).read_text(encoding="utf-8")


def _order(level, judges):
    return json.dumps({"schema": ss.ORDER_SCHEMA, "level": level,
                       "ratings": [{"identity": i, "category": k} for i, cats in judges for k in cats]})


def _cli(args, stdin=None, env=None):
    out = subprocess.run([sys.executable, "-B", "-m", "aim.deploy.tools.score_order"] + args, cwd=str(TREE),
                         input=stdin, capture_output=True, env=env or ENV)
    return out.returncode, out.stdout.decode("utf-8"), out.stderr.decode("utf-8")


def _readme_block():
    lines = (TREE / "README.md").read_text(encoding="utf-8").split("\n")
    i = lines.index(WALKTHROUGH_COMMAND, lines.index("## Score with the Cal-2027.01 seats"))
    start = lines.index("```", i + 2) + 1
    end = lines.index("```", start)
    return lines[start:end]


def _utc(instant):
    return datetime.fromisoformat(instant).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _has_word(text, word):
    return re.search(r"\b" + word + r"\b", text, re.I) is not None


class SeatMessageTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.data = sd.load_seat_data()
        cls.cutoff = sorted((s for s in cls.data.seats.values()
                             if s.not_pickable_after is not None and s.severity_se is not None),
                            key=lambda s: (s.level, s.rank_within_order))
        cls.replay = json.loads((TREE / "tests" / "seat_replay.json").read_text(encoding="utf-8"))
        cls.vectors = json.loads((TREE / "tests" / "seat_vectors.json").read_text(encoding="utf-8"))["vectors"]

    def _vector_row(self, level, judges):
        rows = [r for r in self.vectors if r["level"] == level and r["judges"] == judges]
        self.assertEqual(len(rows), 1)
        return rows[0]

    def test_result_keys_include_warnings_and_it_is_always_a_list(self):
        self.assertIn("warnings", ss.RESULT_KEYS)
        doc = ss.score_order_document(_example(10))
        self.assertEqual(doc["warnings"], [])
        for code in sd.REFUSALS:
            refusal = ss.refusal_document(code, calibration_version="x")
            self.assertEqual(refusal["warnings"], [], code)
        for s in self.cutoff:
            doc = ss.score_order_document(_order(s.level, [(s.identity, [4, 5, 4, 5])]))
            self.assertIsInstance(doc["warnings"], list)
            for entry in doc["warnings"]:
                self.assertEqual(sorted(entry), sorted(ss.WARNING_KEYS))
        self.assertEqual(ss.WARNING_KEYS, ("code", "identity", "text"))

    def test_example_orders_carry_no_warning(self):
        for level in sd.LEVELS:
            self.assertEqual(ss.score_order_document(_example(level))["warnings"], [], level)
        status, out, _err = _cli(["--order", "data/seat_orders/order_l10.json", "--format", "text"])
        self.assertEqual(status, 0)
        self.assertEqual(out.split("\n")[:-1], _readme_block())
        self.assertNotIn(messages.WARNING_PREFIX, out)

    def test_judge_with_an_instant_carries_the_warning_at_any_date(self):
        self.assertGreater(len(self.cutoff), 0)
        for s in self.cutoff:
            doc = ss.score_order_document(_order(s.level, [(s.identity, [4, 5, 4, 5])]))
            self.assertTrue(doc["scored"])
            (entry,) = doc["warnings"]
            self.assertEqual(entry["code"], "NOT_PICKABLE_AFTER")
            self.assertEqual(entry["identity"], s.identity)
            utc = _utc(s.not_pickable_after)
            self.assertEqual(entry["text"], "%s is not pickable from %s in the published table. Ratings you already "
                                            "hold from it are scored here at any date." % (s.identity, utc))
        self.assertEqual(list(inspect.signature(ss.score_order_document).parameters), ["order", "data"])

    def test_a_warning_never_changes_a_number_or_makes_a_refusal(self):
        texts = [_order(s.level, [(s.identity, [4, 5, 4, 5])]) for s in self.cutoff]
        texts += [p["order_text"] for p in self.replay["pairs"] if p["result"]["scored"]]
        n_warned = 0
        for text in texts:
            doc = ss.score_order_document(text)
            self.assertTrue(doc["scored"])
            order = json.loads(text)
            grouped = {}
            for r in order["ratings"]:
                grouped.setdefault(r["identity"], []).append(r["category"])
            row = self._vector_row(order["level"], [
                {"rank_within_order": self.data.seats[(i, order["level"])].rank_within_order, "categories": cats}
                for i, cats in grouped.items()])
            self.assertLessEqual(abs(doc["location"] - row["location"]), 1e-9)
            self.assertLessEqual(abs(doc["se_independence"] - row["se_reported"]), 1e-9)
            self.assertLessEqual(abs(doc["se_engine"] - row["se_engine"]), 1e-9)
            with mock.patch.object(ss, "warnings_for", lambda judges: []):
                bare = ss.score_order_document(text)
            differ = sorted(k for k in ss.RESULT_KEYS if doc[k] != bare[k])
            self.assertEqual(differ, ["warnings"] if doc["warnings"] else [])
            n_warned += bool(doc["warnings"])
        self.assertGreater(n_warned, len(self.cutoff) - 1)

    def test_every_warning_text_is_rendered_by_the_table(self):
        for s in self.cutoff:
            doc = ss.score_order_document(_order(s.level, [(s.identity, [4, 5, 4, 5])]))
            for entry in doc["warnings"]:
                self.assertEqual(entry["text"], messages.render(entry["code"], identity=entry["identity"],
                                                                not_pickable_after_utc=_utc(s.not_pickable_after)))
                self.assertIn(entry["code"], messages.WARNING_IDS)
        source = (TREE / "aim" / "deploy" / "seat_scoring.py").read_text(encoding="utf-8")
        for fragment in ("is not pickable from", "Ratings you already hold", "scored here at any date"):
            self.assertNotIn(fragment, source)

    def test_text_format_prints_warnings_above_the_block_with_the_prefix(self):
        s = self.cutoff[0]
        text = _order(s.level, [(s.identity, [4, 5, 4, 5])])
        status, out, _err = _cli(["--order", "-", "--format", "text"], stdin=text.encode("utf-8"))
        doc = ss.score_order_document(text)
        self.assertEqual(status, 0)
        lines = out.split("\n")[:-1]
        n = len(doc["warnings"])
        self.assertEqual(n, 1)
        self.assertEqual(lines[:n], [messages.WARNING_PREFIX + w["text"] for w in doc["warnings"]])
        self.assertEqual(lines[n:], doc["block_lines"])
        self.assertEqual(lines[n], doc["block_lines"][0])
        status, out, _err = _cli(["--order", "data/seat_orders/order_l8.json", "--format", "text"])
        self.assertFalse(any(line.startswith(messages.WARNING_PREFIX) for line in out.split("\n")))
        self.assertEqual(out, "\n".join(ss.score_order_document(_example(8))["block_lines"]) + "\n")

    def test_text_format_prints_the_remedy_after_the_message(self):
        for text in (_order(10, []), _order(13, [("mistral-small-3-2-24b-instruct", [5])]), '{"schema": '):
            status, out, _err = _cli(["--order", "-", "--format", "text"], stdin=text.encode("utf-8"))
            doc = ss.score_order_document(text)
            self.assertEqual(status, 3)
            self.assertEqual(out, doc["refusal"]["message"] + "\n" + messages.REMEDY_PREFIX + doc["refusal"]["remedy"]
                             + "\n")
            self.assertEqual(len(out.split("\n")), 3)

    def test_every_refusal_code_has_a_remedy(self):
        self.assertEqual(list(sd.REFUSALS), list(REMEDIES))
        self.assertEqual(len(REMEDIES), 22)
        for code, (_kind, _template, remedy) in sd.REFUSALS.items():
            self.assertIsInstance(remedy, str)
            self.assertTrue(remedy and remedy.endswith("."), code)
            self.assertEqual(remedy, REMEDIES[code])
            doc = ss.refusal_document(code, calibration_version="x")
            self.assertEqual(doc["refusal"]["remedy"], remedy)
        for pair in self.replay["pairs"]:
            refusal = pair["result"]["refusal"]
            if refusal is not None:
                self.assertEqual(refusal["remedy"], REMEDIES[refusal["code"]])

    def test_remedy_text_names_no_page_furniture(self):
        for code, (_kind, _template, remedy) in sd.REFUSALS.items():
            for word in FURNITURE:
                self.assertFalse(_has_word(remedy, word), (code, word))
        self.assertTrue(_has_word("see the panel", "panel"))

    def test_message_texts_name_no_page_furniture(self):
        for message_id, template in messages.MESSAGES.items():
            for word in FURNITURE:
                self.assertFalse(_has_word(template, word), (message_id, word))

    def test_message_table_is_complete_and_read_only(self):
        groups = (messages.WARNING_IDS, messages.CHECK_IDS, messages.REACH_ROW_IDS, messages.REACH_JUDGE_IDS,
                  messages.REACH_LINE_IDS)
        ids = [i for group in groups for i in group]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(set(ids), set(messages.MESSAGES))
        self.assertEqual(len(ids), 26)
        with self.assertRaises(TypeError):
            messages.MESSAGES["NEW_ID"] = "x"
        with self.assertRaises(TypeError):
            messages.MESSAGES["CHECK_NOTE"] = "x"
        self.assertEqual(messages.WARNING_PREFIX, "Warning: ")
        self.assertEqual(messages.REMEDY_PREFIX, "What to do: ")

    def test_every_message_template_equals_its_sentence(self):
        self.assertEqual(set(EXAMPLES), set(messages.MESSAGES))
        for message_id, (fields, sentence) in EXAMPLES.items():
            self.assertEqual(messages.render(message_id, **fields), sentence, message_id)

    def test_render_refuses_an_unknown_id_and_a_missing_field(self):
        with self.assertRaises(KeyError):
            messages.render("NO_SUCH_ID")
        with self.assertRaises(KeyError):
            messages.render("NOT_PICKABLE_AFTER", identity="x")
        with self.assertRaises(KeyError):
            messages.render("CHECK_SOME", n_ratings=1, level=10)
        self.assertEqual(messages.render("CHECK_NOTE"), EXAMPLES["CHECK_NOTE"][1])

    def test_messages_module_imports_only_the_standard_library(self):
        source = (TREE / "aim" / "deploy" / "messages.py").read_text(encoding="utf-8")
        roots = set()
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Import):
                roots.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                self.assertEqual(node.level, 0)
                roots.add(node.module.split(".")[0])
        roots.discard("__future__")
        self.assertTrue(roots)
        for root in roots:
            self.assertIn(root, sys.stdlib_module_names, root)
        code = "import sys\nsys.modules['numpy'] = None\nimport aim.deploy.messages\nprint(len(aim.deploy.messages.MESSAGES))\n"
        out = subprocess.run([sys.executable, "-B", "-c", code], cwd=str(TREE), capture_output=True, text=True, env=ENV)
        self.assertEqual(out.stdout.strip(), "26")

    def test_scoring_is_the_same_with_and_without_key_variables(self):
        marker = "marker-value-0a1b2c-not-a-key"
        names = ("AIM_EXAMPLE_API_KEY", "AIM_SECOND_ROW_API_KEY", "AIM_X1_API_KEY")
        for name in names:
            self.assertRegex(name, r"^AIM_[A-Z0-9]+(?:_[A-Z0-9]+)*_API_KEY$")
        with_keys = dict(ENV, **{name: marker for name in names})
        for args in (["--order", "data/seat_orders/order_l12.json"],
                     ["--order", "data/seat_orders/order_l10.json", "--format", "text"],
                     ["--order", "data/seat_orders/order_l9.json", "--dry-run"]):
            plain = _cli(args)
            keyed = _cli(args, env=with_keys)
            self.assertEqual(keyed, plain, args)
            self.assertNotIn(marker, keyed[1] + keyed[2])


if __name__ == "__main__":
    unittest.main()
