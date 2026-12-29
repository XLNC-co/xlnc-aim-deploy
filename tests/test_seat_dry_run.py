"""Tests of the dry run (--dry-run, seat_scoring.check_order_document): it agrees with the scorer, lists every rating
that does not pass, shares the scorer's check functions, scores nothing, writes nothing and runs without numpy.
Standard library unittest only; no network, no clock, no key."""
import os as _os_packs
import tempfile as _tempfile_packs
_AIM_PACKS_EMPTY = _tempfile_packs.mkdtemp(prefix="aim-packs-empty-")
import atexit as _atexit_packs
import shutil as _shutil_packs
_atexit_packs.register(_shutil_packs.rmtree, _AIM_PACKS_EMPTY, True)
_os_packs.environ["AIM_PACKS_DIR"] = _AIM_PACKS_EMPTY
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))

from aim.deploy import messages               # noqa: E402
from aim.deploy import seat_data as sd        # noqa: E402
from aim.deploy import seat_scoring as ss     # noqa: E402
from aim.deploy.tools import score_order      # noqa: E402

ENV = {"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1", "AIM_PACKS_DIR": _AIM_PACKS_EMPTY,
       "AIM_CALIBRATION_NOW_UTC": "2026-12-28T12:00:00Z"}
M = "mistral-small-3-2-24b-instruct"
FORBIDDEN_KEYS = {"level", "level_claim", "cut", "reward", "pass", "score", "decision_status"}
ENGINE_CODES = {"OUT_OF_GRID", "SCORER_UNAVAILABLE", "RHO_CAL_MISSING"}
NO_PASSING_PAIRS = {"identity_unknown", "identity_not_seatable", "string_mismatch_l8",
                    "string_mismatch_refused_seat_l10", "seat_se_missing_l10"}
# One order with three faults at three positions: a category of 9, an unknown identity and a repeated rating_id.
THREE_FAULTS = json.dumps({"schema": "aim.deploy.seat_order.v1", "level": 10, "ratings": [
    {"identity": M, "category": 5, "rating_id": "a"}, {"identity": M, "category": 9},
    {"identity": "my-judge", "category": 5}, {"identity": M, "category": 6, "rating_id": "a"},
    {"identity": M, "category": 4}]})
# An order given as text in which one rating lacks category and another has a key that is not known.
TWO_SHAPE_FAULTS = ('{"schema": "aim.deploy.seat_order.v1", "level": 10, "ratings": [{"identity": "' + M + '", '
                    '"category": 5}, {"identity": "' + M + '"}, {"identity": "' + M + '", "category": 6, "note": 1}, '
                    '{"identity": "' + M + '", "category": 4}]}')


def _order(level, judges):
    return json.dumps({"schema": ss.ORDER_SCHEMA, "level": level,
                       "ratings": [{"identity": i, "category": k} for i, cats in judges for k in cats]})


def _cli(args, stdin=None, cwd=None, env=None):
    out = subprocess.run([sys.executable, "-B", "-m", "aim.deploy.tools.score_order"] + args, cwd=str(cwd or TREE),
                         input=stdin, capture_output=True, env=env or ENV)
    return out.returncode, out.stdout.decode("utf-8"), out.stderr.decode("utf-8")


def _main(args):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        status = score_order.main(args)
    return status, out.getvalue(), err.getvalue()


def _keys(value):
    if isinstance(value, dict):
        for k, v in value.items():
            yield k
            yield from _keys(v)
    elif isinstance(value, list):
        for v in value:
            yield from _keys(v)


def _listing(root):
    out = []
    for folder, dirs, files in os.walk(root):
        for name in dirs + files:
            out.append(os.path.relpath(os.path.join(folder, name), root))
    return sorted(out)


class SeatDryRunTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.data = sd.load_seat_data()
        cls.replay = json.loads((TREE / "tests" / "seat_replay.json").read_text(encoding="utf-8"))
        vectors = json.loads((TREE / "tests" / "seat_vectors.json").read_text(encoding="utf-8"))["vectors"]
        by_rank = {(s.level, s.rank_within_order): s.identity for s in cls.data.seats.values()}
        cls.vector_texts = [_order(row["level"], [(by_rank[(row["level"], j["rank_within_order"])], j["categories"])
                                                  for j in row["judges"]]) for row in vectors]

    def _agree(self, text, name):
        check = ss.check_order_document(text)
        scored = ss.score_order_document(text)
        if check["schema"] != ss.CHECK_SCHEMA:
            self.assertNotIn("would_be_refused", check)
            self.assertEqual(ss.dumps_document(check), ss.dumps_document(scored), name)
            return None
        if not check["would_be_refused"]:
            self.assertTrue(scored["scored"] or scored["refusal"]["code"] in ENGINE_CODES
                            or scored["refusal"]["kind"] == "internal", name)
            self.assertIsNone(check["first_refusal"])
        else:
            self.assertFalse(scored["scored"], name)
            self.assertEqual(check["first_refusal"], scored["refusal"], name)
        order = json.loads(text)
        passing = [r for r, e in zip(order["ratings"], check["ratings"]) if e["passes_checks"]]
        second = ss.score_order_document(dict(order, ratings=passing))
        if check["n_passing"] > 0:
            self.assertTrue(second["scored"] or second["refusal"]["kind"] != "order"
                            or second["refusal"]["code"] == "RHO_CAL_MISSING", name)
        else:
            self.assertEqual(second["refusal"]["code"], "NO_RATINGS", name)
        return check

    def test_dry_run_agrees_with_score_order_on_every_vector(self):
        self.assertEqual(len(self.vector_texts), 3129)
        for i, text in enumerate(self.vector_texts):
            self.assertEqual(self._agree(text, i)["schema"], ss.CHECK_SCHEMA)
        none_passing = set()
        refusal_documents = 0
        for pair in self.replay["pairs"]:
            check = self._agree(pair["order_text"], pair["name"])
            if check is None:
                refusal_documents += 1
            elif check["n_passing"] == 0:
                none_passing.add(pair["name"])
        self.assertEqual(none_passing, NO_PASSING_PAIRS)
        self.assertEqual(refusal_documents, 7)

    def test_dry_run_message_equals_the_refusal_message(self):
        n = 0
        for pair in self.replay["pairs"]:
            refusal = pair["result"]["refusal"]
            if refusal is None or refusal["position"] is None:
                continue
            check = ss.check_order_document(pair["order_text"])
            entry = check["ratings"][refusal["position"] - 1]
            self.assertFalse(entry["passes_checks"], pair["name"])
            for key in ("code", "message", "remedy"):
                self.assertEqual(entry["refusal"][key], refusal[key], (pair["name"], key))
            self.assertEqual(check["first_refusal"], refusal)
            n += 1
        self.assertGreater(n, 5)

    def test_dry_run_lists_every_rating_that_does_not_pass(self):
        check = ss.check_order_document(THREE_FAULTS)
        scored = ss.score_order_document(THREE_FAULTS)
        failing = [e["position"] for e in check["ratings"] if not e["passes_checks"]]
        self.assertEqual(failing, [2, 3, 4])
        self.assertEqual([e["refusal"]["code"] for e in check["ratings"] if not e["passes_checks"]],
                         ["CATEGORY_INVALID", "IDENTITY_UNKNOWN", "DUPLICATE_RATING"])
        self.assertEqual((check["n_ratings"], check["n_passing"], check["n_failing"]), (5, 2, 3))
        self.assertFalse(scored["scored"])
        self.assertEqual(scored["refusal"]["code"], "CATEGORY_INVALID")
        self.assertEqual(check["first_refusal"], scored["refusal"])
        check = ss.check_order_document(TWO_SHAPE_FAULTS)
        scored = ss.score_order_document(TWO_SHAPE_FAULTS)
        self.assertEqual(check["schema"], ss.CHECK_SCHEMA)
        self.assertEqual([e["passes_checks"] for e in check["ratings"]], [True, False, False, True])
        malformed = ss.refusal_document("ORDER_MALFORMED", detail="x")["refusal"]["message"][:-len("x.")]
        self.assertEqual(check["ratings"][1]["refusal"]["message"], malformed + "key 'category' is missing.")
        self.assertEqual(check["ratings"][2]["refusal"]["message"], malformed + "key 'note' is not known.")
        for e in check["ratings"][1:3]:
            self.assertEqual(e["refusal"]["code"], "ORDER_MALFORMED")
            self.assertIsNone(e["refusal"]["position"])
            self.assertEqual(e["identity"], M)
        self.assertEqual(check["first_refusal"], scored["refusal"])

    def test_dry_run_and_scorer_share_the_check_functions(self):
        fault = {"code": "IDENTITY_UNKNOWN", "detail": {"repr": "'patched'"}, "position": 1,
                 "level_named_by_caller": 10}
        text = (TREE / "data" / "seat_orders" / "order_l10.json").read_text(encoding="utf-8")
        self.assertTrue(ss.score_order_document(text)["scored"])
        self.assertFalse(ss.check_order_document(text)["would_be_refused"])
        for name in ("_check_rating_object", "_check_rating_level", "_check_category", "_check_duplicate",
                     "_check_identity", "_check_seat_se"):
            with mock.patch.object(ss, name, lambda *a, **k: fault):
                scored = ss.score_order_document(text)
                check = ss.check_order_document(text)
            self.assertFalse(scored["scored"], name)
            self.assertEqual(scored["refusal"]["message"], "IDENTITY_UNKNOWN: 'patched' is not an identity of the "
                                                           "Cal-2027.01 records.")
            self.assertTrue(check["would_be_refused"], name)
            self.assertTrue(all(not e["passes_checks"] for e in check["ratings"]), name)
            self.assertEqual(check["ratings"][0]["refusal"]["message"], scored["refusal"]["message"])

    def test_dry_run_scores_nothing_and_writes_nothing(self):
        before = _listing(TREE)
        env = dict(ENV, PYTHONPATH=str(TREE))
        with tempfile.TemporaryDirectory() as tmp:
            for level in sd.LEVELS:
                path = str(TREE / "data" / "seat_orders" / ("order_l%d.json" % level))
                status, out, err = _cli(["--order", path, "--dry-run"], cwd=tmp, env=env)
                self.assertEqual((status, err), (0, ""))
                doc = json.loads(out)
                for key in ("location", "se", "se_engine", "range_low", "range_high", "block_lines"):
                    self.assertNotIn(key, doc)
            status, out, _err = _cli(["--order", "-", "--dry-run"], stdin=THREE_FAULTS.encode(), cwd=tmp, env=env)
            self.assertEqual(status, 3)
            self.assertEqual(os.listdir(tmp), [])
        self.assertEqual(_listing(TREE), before)

    def test_dry_run_runs_without_numpy(self):
        code = ("import sys\nsys.modules['numpy'] = None\nfrom aim.deploy.tools import score_order\n"
                "status = score_order.main(sys.argv[1:])\n"
                "assert 'aim.deploy.severity' not in sys.modules\nsys.exit(status)\n")
        for level in sd.LEVELS:
            path = "data/seat_orders/order_l%d.json" % level
            out = subprocess.run([sys.executable, "-B", "-c", code, "--order", path, "--dry-run"], cwd=str(TREE),
                                 capture_output=True, text=True, env=ENV)
            self.assertEqual((out.returncode, out.stderr), (0, ""), level)
            self.assertEqual(json.loads(out.stdout)["schema"], ss.CHECK_SCHEMA)

    def test_dry_run_returns_the_refusal_document_when_the_order_cannot_be_read(self):
        texts = ['{"schema": ', '{"schema": "aim.deploy.seat_order.v1", "level": 10, "level": 11, "ratings": []}',
                 _order(13, [(M, [5, 6])]), json.dumps({"schema": ss.ORDER_SCHEMA, "level": [10, 11],
                                                         "ratings": [{"identity": M, "category": 5}]}),
                 _order(10, []), "[" * 100000]
        codes = []
        for text in texts:
            doc = ss.check_order_document(text)
            self.assertEqual(doc["schema"], ss.RESULT_SCHEMA)
            self.assertEqual(list(doc), list(ss.RESULT_KEYS))
            self.assertEqual(doc, ss.score_order_document(text))
            codes.append(doc["refusal"]["code"])
        self.assertEqual(codes, ["ORDER_MALFORMED", "ORDER_MALFORMED", "LEVEL_OUT_OF_RANGE", "SECOND_LEVEL",
                                 "NO_RATINGS", "ORDER_MALFORMED"])
        # text nested deeper than the JSON reader can follow is a refused order through the command too, not exit 70
        status, out, err = _cli(["--order", "-", "--dry-run"], stdin=texts[-1].encode("utf-8"))
        self.assertEqual((status, err, out), (3, "", ss.dumps_document(ss.score_order_document(texts[-1]))))
        with mock.patch.object(sd, "load_seat_data", side_effect=sd.SeatDataRefused("SEAT_DATA_PIN_MISMATCH",
                                                                                     sd.TABLE_FILE)):
            doc = ss.check_order_document(texts[2])
        self.assertEqual((doc["schema"], doc["refusal"]["code"], doc["refusal"]["file"]),
                         (ss.RESULT_SCHEMA, "SEAT_DATA_PIN_MISMATCH", sd.TABLE_FILE))
        self.assertEqual(ss.check_order_document(b"\xff")["refusal"]["code"], "ORDER_UNREADABLE")

    def test_check_document_keys(self):
        for text in [THREE_FAULTS, TWO_SHAPE_FAULTS] + self.vector_texts[:40]:
            doc = ss.check_order_document(text)
            self.assertEqual(sorted(doc), sorted(ss.CHECK_KEYS))
            self.assertEqual(len(ss.CHECK_KEYS), 13)
            for entry in doc["ratings"]:
                self.assertEqual(sorted(entry), ["identity", "passes_checks", "position", "refusal"])
                if entry["refusal"] is not None:
                    self.assertEqual(sorted(entry["refusal"]), sorted(ss.REFUSAL_KEYS))
            for key in _keys(doc):
                self.assertNotIn(key, FORBIDDEN_KEYS)
            self.assertEqual(doc["note"], messages.render("CHECK_NOTE"))
            self.assertEqual(json.loads(ss.dumps_document(doc)), doc)

    def test_dry_run_exit_codes(self):
        example = str(TREE / "data" / "seat_orders" / "order_l10.json")
        self.assertEqual(_cli(["--order", example, "--dry-run"])[0], 0)
        self.assertEqual(_cli(["--order", "-", "--dry-run"], stdin=THREE_FAULTS.encode())[0], 3)
        self.assertEqual(_cli(["--order", "-", "--dry-run"], stdin=_order(13, [(M, [5])]).encode())[0], 3)
        self.assertEqual(_cli(["--order", "-", "--dry-run"], stdin=_order(10, [(M, [0, 0])]).encode())[0], 3)
        with mock.patch.object(sd, "load_seat_data", side_effect=sd.SeatDataRefused("SEAT_DATA_INVALID")):
            self.assertEqual(_main(["--order", example, "--dry-run"])[0], 4)
        self.assertEqual(_cli(["--dry-run"])[0], 64)
        with mock.patch.object(ss, "check_order_document", side_effect=RuntimeError("x")):
            status, out, err = _main(["--order", example, "--dry-run"])
        self.assertEqual((status, json.loads(out)["refusal"]["code"]), (70, "INTERNAL_ERROR"))

    def test_dry_run_flag_rules(self):
        example = str(TREE / "data" / "seat_orders" / "order_l10.json")
        for args in (["--dry-run"], ["--dry-run", "--format", "text"], ["--list-level", "10", "--dry-run"],
                     ["--order", example, "--dry-run", "--dry-run"], ["--dry-run", "--list-level", "10"]):
            status, out, err = _cli(args)
            self.assertEqual((status, out), (64, ""), args)
            self.assertTrue(err.startswith("score_order refused (SC-ARGS): "))

    def test_dry_run_text_format(self):
        status, out, err = _cli(["--order", "-", "--dry-run", "--format", "text"], stdin=THREE_FAULTS.encode())
        check = ss.check_order_document(THREE_FAULTS)
        self.assertEqual((status, err), (3, ""))
        lines = out.split("\n")[:-1]
        want = [check["summary"]]
        for e in check["ratings"]:
            if not e["passes_checks"]:
                want += [e["refusal"]["message"], messages.REMEDY_PREFIX + e["refusal"]["remedy"]]
        want.append(check["note"])
        self.assertEqual(lines, want)
        self.assertEqual(lines[0], "Ratings read: 5. Pass the scorer's checks for L10: 2. Do not pass: 3, at these "
                                   "positions in the order: 2, 3, 4.")
        self.assertEqual(lines[-1], "This check scores nothing. An order that passes it can still be refused when it "
                                    "is scored.")
        status, out, _err = _cli(["--order", "-", "--dry-run", "--format", "text"],
                                 stdin=_order(10, [(M, [0, 0, 0])]).encode())
        lines = out.split("\n")[:-1]
        self.assertEqual(status, 3)
        self.assertEqual(lines[0], "Ratings read: 3. All of them pass the scorer's checks for L10.")
        self.assertTrue(lines[1].startswith("EXTREME_PATTERN: "))
        self.assertTrue(lines[2].startswith(messages.REMEDY_PREFIX))
        status, out, _err = _cli(["--order", "data/seat_orders/order_l10.json", "--dry-run", "--format", "text"])
        self.assertEqual((status, out.split("\n")[:-1]),
                         (0, ["Ratings read: 4. All of them pass the scorer's checks for L10.",
                              "This check scores nothing. An order that passes it can still be refused when it is "
                              "scored."]))


if __name__ == "__main__":
    unittest.main()
