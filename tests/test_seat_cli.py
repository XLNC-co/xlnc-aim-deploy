"""Tests of the command aim.deploy.tools.score_order: text and JSON output, one JSON document on standard output, the
envelope keys, the order schema, unrounded numbers, the exit statuses, the argument rules and --list-level. Standard
library unittest only; no network, no clock, no key."""
import os as _os_packs
import tempfile as _tempfile_packs
_AIM_PACKS_EMPTY = _tempfile_packs.mkdtemp(prefix="aim-packs-empty-")
import atexit as _atexit_packs
import shutil as _shutil_packs
_atexit_packs.register(_shutil_packs.rmtree, _AIM_PACKS_EMPTY, True)
_os_packs.environ["AIM_PACKS_DIR"] = _AIM_PACKS_EMPTY
import io
import json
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
from aim.deploy.tools import score_order      # noqa: E402

ENV = {"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1", "AIM_PACKS_DIR": _AIM_PACKS_EMPTY,
       "AIM_CALIBRATION_NOW_UTC": "2026-12-28T12:00:00Z"}
NOTE_SENTENCES = {
    "se_note": ('This standard error is corrected for local dependence: several ratings of one text by one judge '
                'count as repeat calls of one prompt unless the order declares distinct items, ratings of one text by '
                'different judges may move together, and the calibration errors of estimated seats are correlated. It '
                'is not the standard error the stopping test uses. It leaves out the link terms, the uncertainty of '
                'the step values, the effect that the OVERFIT tag marks, and the gap between a FIXED_ROW seat and '
                "this calibration's own estimate, so the true uncertainty can be larger. The standard error that "
                'treats every rating and every judge as independent is given beside it as se_independence.'),
    "claim_note": ("This calibration was accepted by one model family only, with no review by a second model family. "
                   "That is not an external validity claim and not a credential. This result makes no level claim."),
    "mcpk_note": ("MCpk orders seatable judges within a level; it is not a pass mark and certifies nothing. In the form "
                  "used here one part of MCpk is never above zero, so MCpk is never above zero: the sign is not a "
                  "verdict on a judge, and MCpk does not say how good a judge is. This MCpk does not include a check of "
                  "whether a judge's ratings measure more than one thing."),
    "describes_note": ("These values describe each judge as it was read for the calibration (model version, rating "
                       "prompt, sampling settings, dates). This repository does not publish that prompt or those "
                       "settings. Ratings made any other way are scored on your own assumption that they match."),
    "limits_note": 'Limits of these numbers and the meaning of each tag: docs/CERTAINTY.md, sections "Limits" and "Tags".',
    "range_words": "It is a range, not a bound.",
}
STRICT_KEYWORDS = {"type", "properties", "required", "additionalProperties", "items", "enum"}
EXIT_LINES = (
    "- 0: a result was printed.",
    "- 3: the order was refused. The refusal code and a plain reason were printed. Nothing was scored.",
    "- 4: a data file was refused (changed, missing or mixed). Nothing was scored.",
    "- 5: the engine could not be loaded, for example because numpy is missing. Nothing was scored.",
    "- 6: `--strict` was set and the pack is stale or its age is unknown. The full result was printed.",
    "- 64: the arguments were refused. Nothing was read.",
    "- 70: the scorer stopped on a failed internal check or an unexpected error. Nothing was scored.",
)


def _example_path(level):
    return TREE / "data" / "seat_orders" / ("order_l%d.json" % level)


def _cli(args, stdin=None, cwd=None, env=None):
    out = subprocess.run([sys.executable, "-B", "-m", "aim.deploy.tools.score_order"] + args, cwd=str(cwd or TREE),
                         input=stdin, capture_output=True, env=env or ENV)
    return out.returncode, out.stdout.decode("utf-8"), out.stderr.decode("utf-8")


def _main(args):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        status = score_order.main(args)
    return status, out.getvalue(), err.getvalue()


def _order(level, judges):
    return {"schema": ss.ORDER_SCHEMA, "level": level,
            "ratings": [{"identity": i, "category": k} for i, cats in judges for k in cats]}


def _fixed_row_l9(data):
    (seat,) = [s for s in data.seats.values() if s.role == "FIXED_ROW" and s.level == 9 and s.severity_se is not None]
    return json.dumps(_order(9, [(seat.identity, [4, 4, 5, 4])]))


def _valid(value, schema):
    """True when value fits schema; reads only the keywords of the strict subset."""
    types = {"object": dict, "array": list, "string": str}
    t = schema.get("type")
    if t == "integer":
        if not (isinstance(value, int) and not isinstance(value, bool)):
            return False
    elif t is not None and not isinstance(value, types[t]):
        return False
    if "enum" in schema and value not in schema["enum"]:
        return False
    if t == "object":
        if any(k not in value for k in schema.get("required", [])):
            return False
        if schema.get("additionalProperties") is False and any(k not in schema["properties"] for k in value):
            return False
        return all(_valid(value[k], s) for k, s in schema.get("properties", {}).items() if k in value)
    if t == "array":
        return all(_valid(v, schema["items"]) for v in value)
    return True


def _walk_keywords(schema, found):
    for key, value in schema.items():
        found.add(key)
        if key == "properties":
            for sub in value.values():
                _walk_keywords(sub, found)
        elif key == "items":
            _walk_keywords(value, found)


class SeatCliTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.data = sd.load_seat_data()

    def test_text_and_json_output_for_each_level(self):
        orders = [(str(_example_path(level)), None) for level in sd.LEVELS] + [("-", _fixed_row_l9(self.data))]
        for path, stdin in orders:
            data_in = None if stdin is None else stdin.encode("utf-8")
            status, out, err = _cli(["--order", path], stdin=data_in)
            self.assertEqual((status, err), (0, ""), path)
            doc = json.loads(out)
            status, text, err = _cli(["--order", path, "--format", "text"], stdin=data_in)
            self.assertEqual((status, err), (0, ""), path)
            self.assertEqual(doc["warnings"], [])
            self.assertEqual(text, "\n".join(doc["block_lines"]) + "\n")
            for key, sentence in NOTE_SENTENCES.items():
                self.assertEqual(doc[key], sentence, (path, key))
            self.assertEqual(doc["fixed_row_notes"], [l for l in doc["block_lines"] if l.startswith("FIXED_ROW: ")])
            self.assertEqual(doc["filled_step_notes"],
                             [l for l in doc["block_lines"] if l.startswith("STEPS_UNIDENTIFIED: ")])
            roles = {j["role"] for j in doc["judges"]}
            self.assertEqual(bool(doc["fixed_row_notes"]), "FIXED_ROW" in roles, path)
        self.assertEqual(len(json.loads(_cli(["--order", "-"], stdin=_fixed_row_l9(self.data).encode())[1])
                             ["fixed_row_notes"]), 1)

    def test_json_result_holds_every_block_line(self):
        n = 0
        for s in self.data.seats.values():
            if s.severity_se is None:
                continue
            result = ss.score_order_text(json.dumps(_order(s.level, [(s.identity, [4, 5, 4, 5])])))
            doc = result.to_dict()
            self.assertEqual(doc["block_lines"], result.block_lines())
            self.assertEqual(doc, ss.score_order_document(_order(s.level, [(s.identity, [4, 5, 4, 5])])))
            self.assertIn("Judges used. " + doc["mcpk_note"], doc["block_lines"])
            fixed = [l for l in doc["block_lines"] if l.startswith("FIXED_ROW: ")]
            self.assertEqual(len(fixed), 1 if s.role == "FIXED_ROW" else 0)
            n += 1
        self.assertEqual(n, 87)

    def test_stdout_is_one_json_value_for_results_and_refusals(self):
        texts = [_example_path(level).read_text(encoding="utf-8") for level in sd.LEVELS]
        texts += [json.dumps(_order(10, [])),
                  json.dumps(_order(10, [("mistral-small-3-2-24b-instruct", [0, 0, 0])]))]
        for text in texts:
            status, out, err = _cli(["--order", "-"], stdin=text.encode("utf-8"))
            self.assertEqual(err, "")
            self.assertEqual(out, ss.dumps_document(ss.score_order_document(text)))
            json.loads(out)
            self.assertEqual(status, ss.exit_status_of(json.loads(out)))
        example = str(_example_path(10))
        cases = [("SEAT_DATA_INVALID", mock.patch.object(sd, "load_seat_data",
                                                         side_effect=sd.SeatDataRefused("SEAT_DATA_INVALID"))),
                 ("SE_CHECK_FAILED", mock.patch.object(ss, "_information", lambda *a: 2.0)),
                 ("SCORER_UNAVAILABLE", mock.patch.dict(sys.modules, {"numpy": None}))]
        for code, patch in cases:
            with patch:
                status, out, err = _main(["--order", example])
                want = ss.dumps_document(ss.score_order_document(_example_path(10).read_bytes()))
            self.assertEqual((json.loads(out)["refusal"]["code"], err), (code, ""))
            self.assertEqual(out, want)
        with mock.patch.object(ss, "score_order_document", side_effect=RuntimeError("x")):
            status, out, err = _main(["--order", example])
        self.assertEqual((status, json.loads(out)["refusal"]["code"]), (70, "INTERNAL_ERROR"))
        self.assertEqual(out, ss.dumps_document(json.loads(out)))

    def test_text_format_prints_the_message_for_a_refusal(self):
        text = json.dumps(_order(13, [("mistral-small-3-2-24b-instruct", [5, 6])]))
        status, out, err = _cli(["--order", "-", "--format", "text"], stdin=text.encode("utf-8"))
        doc = ss.score_order_document(text)
        self.assertEqual((status, err), (3, ""))
        self.assertEqual(out.split("\n")[0], doc["refusal"]["message"])
        self.assertEqual(out.split("\n")[0], "LEVEL_OUT_OF_RANGE: level 13 is not one of 8, 9, 10, 11, 12.")
        ascii_env = dict(ENV, PYTHONIOENCODING="ascii")
        text = json.dumps(_order(10, [("judge-\u00e9", [4])]))
        doc = ss.score_order_document(text)
        escaped = doc["refusal"]["message"].replace("\u00e9", "\\xe9")
        status, out, err = _cli(["--order", "-", "--format", "text"], stdin=text.encode("utf-8"), env=ascii_env)
        self.assertEqual((status, err), (ss.exit_status_of(doc), ""))
        self.assertEqual(status, 3)
        self.assertEqual(out.split("\n")[0], escaped)
        status, out, err = _cli(["--order", "-", "--dry-run", "--format", "text"], stdin=text.encode("utf-8"),
                                env=ascii_env)
        self.assertEqual((status, err), (3, ""))
        self.assertIn(escaped, out.split("\n"))
        buffer = io.BytesIO()
        ascii_out = io.TextIOWrapper(buffer, encoding="ascii")
        with mock.patch.object(ss, "score_order_document", side_effect=RuntimeError("x")), \
                mock.patch.object(score_order, "_text_lines", lambda document: ["judge-\u00e9"]), \
                mock.patch.object(sys, "stdout", ascii_out), redirect_stderr(io.StringIO()):
            status = score_order.main(["--order", str(_example_path(10)), "--format", "text"])
            ascii_out.flush()
        self.assertEqual((status, buffer.getvalue()), (70, b"judge-\\xe9\n"))

    def test_envelope_keys_equal_the_schema_required_lists(self):
        self.assertEqual(ss.RESULT_JSON_SCHEMA["required"], list(ss.RESULT_KEYS))
        refusal_schema = ss.RESULT_JSON_SCHEMA["properties"]["refusal"]
        self.assertEqual(refusal_schema["required"], list(ss.REFUSAL_KEYS))
        self.assertIn("null", refusal_schema["type"])
        self.assertEqual(set(ss.RESULT_JSON_SCHEMA["properties"]), set(ss.RESULT_KEYS))
        self.assertEqual(len(ss.RESULT_KEYS), 30)
        self.assertEqual(len(ss.REFUSAL_KEYS), 10)
        self.assertEqual(list(ss.RESULT_KEYS), sorted(ss.RESULT_KEYS))
        result = json.loads(_cli(["--order", str(_example_path(10))])[1])
        refusal = json.loads(_cli(["--order", "-"], stdin=json.dumps(_order(10, [])).encode())[1])
        for doc in (result, refusal):
            self.assertEqual(list(doc), list(ss.RESULT_KEYS))
        self.assertEqual(list(refusal["refusal"]), sorted(ss.REFUSAL_KEYS))
        self.assertEqual(set(refusal["refusal"]), set(ss.REFUSAL_KEYS))
        self.assertIsNone(result["refusal"])

    def test_order_schema_uses_only_the_strict_subset(self):
        schema = ss.ORDER_JSON_SCHEMA
        found = set()
        _walk_keywords(schema, found)
        self.assertEqual(found, STRICT_KEYWORDS)
        for obj in (schema, schema["properties"]["ratings"]["items"]):
            self.assertIs(obj["additionalProperties"], False)
            self.assertEqual(sorted(obj["required"]), sorted(obj["properties"]))
        self.assertNotIn("enum", schema["properties"]["ratings"]["items"]["properties"]["identity"])
        self.assertEqual(schema["properties"]["ratings"]["items"]["properties"]["category"]["enum"], list(range(9)))
        self.assertEqual(schema["properties"]["level"]["enum"], list(sd.LEVELS))
        self.assertEqual(schema["properties"]["schema"]["enum"], [ss.ORDER_SCHEMA])
        for level in sd.LEVELS:
            self.assertTrue(_valid(json.loads(_example_path(level).read_text(encoding="utf-8")), schema))
        self.assertFalse(_valid({"schema": ss.ORDER_SCHEMA, "level": 13, "ratings": []}, schema))
        self.assertFalse(_valid({"schema": ss.ORDER_SCHEMA, "level": 10, "ratings": [{"identity": "x"}]}, schema))
        self.assertFalse(_valid({"schema": ss.ORDER_SCHEMA, "level": 10, "ratings": [], "note": 1}, schema))

    def test_json_numbers_are_not_rounded(self):
        for level in sd.LEVELS:
            result = ss.score_order_text(_example_path(level).read_text(encoding="utf-8"))
            doc = json.loads(_cli(["--order", str(_example_path(level))])[1])
            for key in ("location", "se", "se_engine", "range_low", "range_high"):
                self.assertEqual(doc[key], getattr(result, key), key)
            for got, j in zip(doc["judges"], result.judges):
                for key in ("information", "mcpk", "mcpk_se", "own_estimate", "seat_se", "seat_severity", "weight"):
                    self.assertEqual(got[key], getattr(j, key), key)
            self.assertNotEqual(doc["location"], round(doc["location"], 3))
            self.assertIn("%+.3f" % doc["location"], doc["block_lines"][3])

    def test_command_runs_from_another_directory(self):
        here = _cli(["--order", str(_example_path(10))])
        env = dict(ENV, PYTHONPATH=str(TREE))
        with tempfile.TemporaryDirectory() as tmp:
            there = _cli(["--order", str(_example_path(10))], cwd=tmp, env=env)
            self.assertEqual(sorted(p.name for p in Path(tmp).iterdir()), [])
        self.assertEqual(there, here)
        self.assertEqual(there[0], 0)

    def test_seat_callers_do_not_use_the_release_1_entry(self):
        for rel in ("aim/deploy/seat_scoring.py", "aim/deploy/tools/score_order.py"):
            self.assertNotIn("estimate_theta_with_caller_severities(", (TREE / rel).read_text(encoding="utf-8"), rel)

    def test_exit_codes_0_3_4_5_64_70(self):
        example = str(_example_path(10))
        self.assertEqual(_cli(["--order", example])[0], 0)
        self.assertEqual(_cli(["--order", "-"], stdin=json.dumps(_order(10, [])).encode())[0], 3)
        with mock.patch.object(sd, "load_seat_data", side_effect=sd.SeatDataRefused("SEAT_DATA_PIN_MISMATCH",
                                                                                     sd.STEP_FILE)):
            self.assertEqual(_main(["--order", example])[0], 4)
        code = ("import sys\nsys.modules['numpy'] = None\nfrom aim.deploy.tools import score_order\n"
                "sys.exit(score_order.main(sys.argv[1:]))\n")
        out = subprocess.run([sys.executable, "-B", "-c", code, "--order", example], cwd=str(TREE),
                             capture_output=True, env=ENV)
        self.assertEqual(out.returncode, 5)
        self.assertEqual(_cli(["--order"])[0], 64)
        with mock.patch.object(ss, "_information", lambda *a: 2.0):
            self.assertEqual(_main(["--order", example])[0], 70)
        # The README list of the seat scorer's exit codes: these six statuses, each line as written, and no other.
        lines = (TREE / "README.md").read_text(encoding="utf-8").split("\n")
        start = lines.index("### Exit codes", lines.index("## Score with the Cal-2027.01 seats"))
        listed = []
        for line in lines[start + 2:]:
            if not line.startswith("- "):
                break
            listed.append(line)
        self.assertEqual(listed, list(EXIT_LINES))
        statuses = [int(line[2:line.index(":")]) for line in listed]
        self.assertEqual(sorted(statuses), sorted({0, 6, 64} | set(sd.EXIT_BY_KIND.values())))

    def test_help_prints_usage_and_exits_zero(self):
        for args in (["--help"], ["-h"]):
            status, out, err = _cli(args)
            self.assertEqual((status, err), (0, ""), args)
            self.assertIn("Usage (each flag once):", out)
            self.assertIn("--strict", out)

    def test_unknown_flag_and_help_are_refused(self):
        for args in (["--order", str(_example_path(10)), "--verbose"],
                     ["--order", str(_example_path(10)), "--order", str(_example_path(10))],
                     ["--order", str(_example_path(10)), "--format", "xml"], ["--format", "json"], [],
                     ["--list-level", "10", "--order", str(_example_path(10))]):
            status, out, err = _cli(args)
            self.assertEqual((status, out), (64, ""), args)
            self.assertTrue(err.startswith("score_order refused (SC-ARGS): "), err)
            self.assertTrue(err.endswith(". Exit 64; nothing was read.\n"), err)
            self.assertEqual(len(err.splitlines()), 1)

    def test_order_from_stdin(self):
        text = _example_path(11).read_bytes()
        from_stdin = _cli(["--order", "-"], stdin=text)
        from_file = _cli(["--order", str(_example_path(11))])
        self.assertEqual(from_stdin, from_file)
        self.assertEqual(from_stdin[0], 0)
        self.assertTrue(json.loads(from_stdin[1])["scored"])

    def test_list_level_for_each_level(self):
        counts = {}
        for level in sd.LEVELS:
            status, out, err = _cli(["--list-level", str(level)])
            self.assertEqual((status, err), (0, ""))
            doc = json.loads(out)
            self.assertEqual(out, ss.dumps_document(doc))
            counts[level] = len(doc["seats"])
            self.assertEqual(doc["tag_glosses"], dict(self.data.tag_glosses))
            self.assertEqual(doc["mcpk_note"], self.data.mcpk_note)
            self.assertEqual([s["rank_within_order"] for s in doc["seats"]], list(range(1, counts[level] + 1)))
            for s in doc["seats"]:
                self.assertEqual(sorted(s), sorted(["identity", "mcpk", "mcpk_se", "rank_within_order",
                                                    "rank_after_hosting_cutoffs", "tags", "seat_scoring",
                                                    "seat_refusal", "seat_se", "not_pickable_after_utc",
                                                    "family_group"]))
        self.assertEqual(counts, {8: 20, 9: 20, 10: 17, 11: 19, 12: 14})

    def test_list_level_has_schema_and_calibration_version(self):
        doc = json.loads(_cli(["--list-level", "12"])[1])
        self.assertEqual(doc["schema"], "aim.deploy.seat_list.v1")
        self.assertEqual(doc["calibration_version"], self.data.calibration_version)
        self.assertEqual(doc["order_schema"], ss.ORDER_SCHEMA)
        self.assertEqual(doc["level"], 12)
        for bad in ("7", "13", "x", "10.0"):
            status, out, _err = _cli(["--list-level", bad])
            self.assertEqual((status, out), (64, ""), bad)
        code = ("import sys\nsys.modules['numpy'] = None\nfrom aim.deploy.tools import score_order\n"
                "sys.exit(score_order.main(['--list-level', '8']))\n")
        out = subprocess.run([sys.executable, "-B", "-c", code], cwd=str(TREE), capture_output=True, env=ENV)
        self.assertEqual(out.returncode, 0)
        self.assertEqual(len(json.loads(out.stdout)["seats"]), 20)


if __name__ == "__main__":
    unittest.main()
