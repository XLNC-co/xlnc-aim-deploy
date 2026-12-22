"""Tests of the result block of a seat result: its lines, its notes, the label read from the table, the judge lines,
the cutoff instant in UTC and the rules on key names. Standard library unittest only; no network, no clock, no key."""
import ast
import dataclasses
import json
import re
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import seat_checks                            # noqa: E402
from aim.deploy import seat_data as sd        # noqa: E402
from aim.deploy import seat_scoring as ss     # noqa: E402
from aim.deploy import severity               # noqa: E402

RB_2 = ("This calibration was accepted by one model family only, with no review by a second model family. That is not "
        "an external validity claim and not a credential.")
RB_6 = ('This standard error is corrected for local dependence: several ratings of one text by one judge count as repeat calls of one prompt unless the order declares distinct '
       'items, ratings of one text by different judges may move together, and the calibration errors of estimated seats are correlated. It is not the standard error the stopping test uses.')
RB_6B = ("It leaves out the link terms, the uncertainty of the step values, the effect that the OVERFIT tag marks, and the gap between a FIXED_ROW seat and this calibration's "
       'own estimate, so the true uncertainty can be larger. The standard error that treats every rating and every judge as independent is given beside it as se_independence.')
RB_8 = ("Judges used. MCpk orders seatable judges within a level; it is not a pass mark and certifies nothing. In the "
        "form used here one part of MCpk is never above zero, so MCpk is never above zero: the sign is not a verdict on "
        "a judge, and MCpk does not say how good a judge is. This MCpk does not include a check of whether a judge's "
        "ratings measure more than one thing.")
RB_11 = "STEPS_UNIDENTIFIED: for z-ai-glm-5-3-flash@2026-12-15, step 1 was filled in, not estimated."
RB_12 = ("These values describe each judge as it was read for the calibration (model version, rating prompt, sampling "
         "settings, dates). This repository does not publish that prompt or those settings. Ratings made any other way "
         "are scored on your own assumption that they match.")
RB_13 = 'Limits of these numbers and the meaning of each tag: docs/CERTAINTY.md, sections "Limits" and "Tags".'
FORBIDDEN_KEYS = {"level", "level_claim", "cut", "reward", "pass", "score", "decision_status"}
STUDY_SCOPE = "IN_SIMULATION_STUDY_SCOPE"
FIXED_LINES = 12


def _example(level):
    return (TREE / "data" / "seat_orders" / ("order_l%d.json" % level)).read_text(encoding="utf-8")


def _order(level, judges):
    return {"schema": ss.ORDER_SCHEMA, "level": level,
            "ratings": [{"identity": i, "category": k} for i, cats in judges for k in cats]}


def _keys(value, path=()):
    """Every (key, path) at every depth of a JSON value."""
    if isinstance(value, dict):
        for k, v in value.items():
            yield k, path + (k,)
            yield from _keys(v, path + (k,))
    elif isinstance(value, list):
        for i, v in enumerate(value):
            yield from _keys(v, path + (i,))


def _string_constants(source):
    """The string constants of a module source, its docstring left out."""
    tree = ast.parse(source)
    doc = ast.get_docstring(tree, clean=False)
    return [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)
            and n.value != doc]


def _imports(source):
    names = set()
    for n in ast.walk(ast.parse(source)):
        if isinstance(n, ast.Import):
            names.update(a.name for a in n.names)
        elif isinstance(n, ast.ImportFrom):
            names.add(n.module or "")
            names.update((n.module or "") + "." + a.name for a in n.names)
    return names


class SeatResultBlockTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.data = sd.load_seat_data()
        cls.scored = sorted((s for s in cls.data.seats.values() if s.severity_se is not None),
                            key=lambda s: (s.level, s.rank_within_order))
        cls.cells = [(s, ss.score_order_document(_order(s.level, [(s.identity, [4, 5, 4, 5])]))) for s in cls.scored]
        cls.examples = {level: ss.score_order_document(_example(level)) for level in sd.LEVELS}
        cls.source = (TREE / "aim" / "deploy" / "seat_scoring.py").read_text(encoding="utf-8")
        cls.replay = json.loads((TREE / "tests" / "seat_replay.json").read_text(encoding="utf-8"))

    def _all_docs(self):
        return [doc for _s, doc in self.cells] + list(self.examples.values())

    def test_block_lines_for_each_level(self):
        for level, doc in self.examples.items():
            lines = doc["block_lines"]
            n_judges = len(doc["judges"])
            self.assertEqual(len(lines), FIXED_LINES + n_judges + len(doc["fixed_row_notes"]) +
                             len(doc["filled_step_notes"]), level)
            self.assertEqual(lines[0], severity.RESULT_LABEL)
            self.assertEqual(lines[1], "Calibration records: " + self.data.release_label +
                             ". The full release label is in the published table.")
            self.assertEqual(lines[2], RB_2)
            self.assertEqual(lines[3], "Location: %+.3f " % doc["location"] + self.data.units)
            self.assertEqual(lines[4], "Standard error: %.3f" % doc["se"])
            self.assertEqual(lines[5], "Range: %+.3f to %+.3f (location plus or minus 2 standard errors). It is a range, "
                                       "not a bound." % (doc["range_low"], doc["range_high"]))
            self.assertEqual(lines[6], RB_6)
            self.assertEqual(lines[7], RB_6B)
            self.assertEqual(lines[8], "Level: L%d, the level the caller named. This result makes no level claim." % level)
            self.assertEqual(lines[9], RB_8)
            self.assertTrue(lines[10].startswith("- "))
            self.assertEqual(lines[-2:], [RB_12, RB_13])
        self.assertEqual(len(self.examples[10]["block_lines"]), 14)
        self.assertEqual(self.examples[10]["block_lines"][1],
                         "Calibration records: Cal-2027.01. The full release label is in the published table.")

    def test_label_line_is_the_short_label_read_from_the_table(self):
        other = dataclasses.replace(self.data, release_label="Another-Label")
        doc = ss.score_order_document(_example(10), data=other)
        self.assertEqual(doc["block_lines"][1],
                         "Calibration records: Another-Label. The full release label is in the published table.")
        self.assertEqual(doc["release_label"], "Another-Label")
        table = json.loads((TREE / sd.TABLE_FILE).read_text(encoding="utf-8"))
        self.assertEqual(self.data.release_label, table["calibrations"]["releases"][1]["release_label"])
        for text in _string_constants(self.source):
            self.assertNotIn("Cal-2027.01", text)
        for doc in self._all_docs():
            for line in doc["block_lines"]:
                self.assertEqual(seat_checks.barred_word_hits(line), [], line)

    def test_single_family_line_is_in_every_result(self):
        self.assertEqual(len(self.cells), 66)
        for s, doc in self.cells:
            self.assertTrue(doc["scored"], (s.identity, s.level))
            self.assertEqual(doc["block_lines"][2], RB_2)
            self.assertTrue(doc["claim_note"].startswith(RB_2))
            self.assertEqual(doc["claim_note"], RB_2 + " This result makes no level claim.")

    def test_range_words_and_no_coverage_figure(self):
        for doc in self._all_docs():
            self.assertEqual(doc["range_words"], "It is a range, not a bound.")
            self.assertTrue(doc["block_lines"][5].endswith(" It is a range, not a bound."))
            for line in doc["block_lines"]:
                self.assertNotIn("%", line)
                self.assertNotIn("confidence", line.lower())
            for key in ("se_note", "claim_note", "mcpk_note", "describes_note", "limits_note", "range_words"):
                self.assertNotIn("%", doc[key])
                self.assertNotIn("confidence", doc[key].lower())

    def test_se_note_says_not_the_stopping_test_se(self):
        for doc in self._all_docs():
            self.assertEqual(doc["block_lines"][6], RB_6)
            self.assertIn("It is not the standard error the stopping test uses.", doc["se_note"])
            self.assertEqual(doc["se_note"], RB_6 + " " + RB_6B)

    def test_se_leaves_out_sentence_is_in_block_json_and_readme(self):
        for doc in self._all_docs():
            self.assertEqual(doc["block_lines"][7], RB_6B)
            self.assertIn(RB_6B, doc["se_note"])
        readme = (TREE / "README.md").read_text(encoding="utf-8").split("\n")
        rm_n7 = [line for line in readme if line.startswith("- The standard error is corrected for local dependence")]
        self.assertEqual(len(rm_n7), 1)
        self.assertIn(RB_6B, rm_n7[0])
        self.assertTrue(rm_n7[0].endswith(RB_6B))

    def test_level_line_says_the_caller_named_it(self):
        for s, doc in self.cells:
            self.assertEqual(doc["block_lines"][8],
                             "Level: L%d, the level the caller named. This result makes no level claim." % s.level)
            self.assertEqual(doc["level_named_by_caller"], s.level)

    def test_every_judge_line_has_mcpk_rank_tags_seat_se_and_instant(self):
        two = []
        r4 = sd.load_seat_data(pack_id="cal_2027_01_b9offset_only_r4")
        r4_scored = sorted((s for s in r4.seats.values() if s.severity_se is not None),
                           key=lambda s: (s.level, s.rank_within_order))
        for level in sd.LEVELS:
            seats = [s for s in r4_scored if s.level == level][:2]
            two.append(ss.score_order_document(_order(level, [(s.identity, [4, 5]) for s in seats]), data=r4))
        pattern = re.compile(r"^- (\S+): (\d+) ratings, weight (\d\.\d{3}), MCpk ([+-]\d+\.\d{3}) \(SE (\d+\.\d{3})\), "
                             r"rank (\d+) of (\d+) at L(\d+), seat severity ([+-]\d+\.\d{3}), seat SE (\d+\.\d{3}), "
                             r"tags (.+), not pickable from: (none set|\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z)$")
        n = 0
        for doc in self._all_docs() + two:
            judge_lines = doc["block_lines"][10:10 + len(doc["judges"])]
            for line, j in zip(judge_lines, doc["judges"]):
                m = pattern.match(line)
                self.assertIsNotNone(m, line)
                self.assertEqual(m.group(1), j["identity"])
                self.assertEqual(m.group(4), "%+.3f" % j["mcpk"])
                self.assertEqual((int(m.group(6)), int(m.group(7)), int(m.group(8))),
                                 (j["rank_within_order"], j["n_at_level"], doc["level_named_by_caller"]))
                self.assertEqual(m.group(10), "%.3f" % j["seat_se"])
                self.assertEqual(m.group(11), " ".join(j["tags"]))
                self.assertEqual(m.group(12), j["not_pickable_after_utc"] or "none set")
                n += 1
        self.assertGreater(n, 66)

    def test_fixed_row_note_present_only_for_fixed_row_judges(self):
        fixed = [s for s in self.data.seats.values() if s.role == "FIXED_ROW"]
        self.assertTrue(fixed)
        for s, doc in self.cells:
            notes = [line for line in doc["block_lines"] if line.startswith("FIXED_ROW: ")]
            self.assertEqual(len(notes), 1 if s.role == "FIXED_ROW" else 0, (s.identity, s.level))
            self.assertEqual(notes, doc["fixed_row_notes"])
        l10 = self.examples[10]
        (j,) = l10["judges"]
        self.assertEqual(j["role"], "FIXED_ROW")
        (seat_l9,) = [s for s in fixed if s.level == 9 and s.severity_se is not None]
        doc_l9 = ss.score_order_document(_order(9, [(seat_l9.identity, [4, 4, 5, 4])]))
        for doc in (l10, doc_l9):
            (j,) = doc["judges"]
            (note,) = doc["fixed_row_notes"]
            diff = j["own_estimate"] - j["seat_severity"]
            self.assertEqual(note, "FIXED_ROW: the seat of %s is its Oct 25 value (%+.3f), kept unchanged. This "
                                   "calibration's own estimate for it at this level is %+.3f, a difference of %+.3f. "
                                   "The seat standard error (%.3f) was not estimated to include that difference, and "
                                   "the standard error above does not include it."
                             % (j["identity"], j["seat_severity"], j["own_estimate"], diff, j["seat_se"]))
            self.assertIn(note, doc["block_lines"])
        (j,) = doc_l9["judges"]
        self.assertLess(abs(float("%+.3f" % (j["own_estimate"] - j["seat_severity"]))), float("%.3f" % j["seat_se"]))
        self.assertIn("was not estimated to include that difference", doc_l9["fixed_row_notes"][0])

    def test_filled_step_note(self):
        for s, doc in self.cells:
            filled = [k + 1 for k, mark in enumerate(s.filled_in) if mark]
            notes = doc["filled_step_notes"]
            self.assertEqual(notes, [line for line in doc["block_lines"] if line.startswith("STEPS_UNIDENTIFIED: ")])
            if not filled:
                self.assertEqual(notes, [])
                continue
            self.assertIn("STEPS_UNIDENTIFIED", s.tags)
            if len(filled) == 1:
                words = "step %d was" % filled[0]
            else:
                words = "steps %s and %d were" % (", ".join(str(k) for k in filled[:-1]), filled[-1])
            self.assertEqual(notes, ["STEPS_UNIDENTIFIED: for %s, %s filled in, not estimated." % (s.identity, words)])
        self.assertEqual(self.examples[12]["filled_step_notes"], [RB_11])

    def test_no_level_claim_key_and_no_study_scope_string(self):
        docs = [doc for _s, doc in self.cells]
        docs += [pair["result"] for pair in self.replay["pairs"]]
        refusals = [ss.refusal_document(code, calibration_version="x") for code in sd.REFUSALS]
        docs += refusals
        self.assertEqual(len(docs), 66 + 26 + 22)
        for doc in docs:
            for key, path in _keys(doc):
                self.assertNotIn(key, FORBIDDEN_KEYS, path)
            self.assertNotIn(STUDY_SCOPE, ss.dumps_document(doc))
            self.assertNotIn(STUDY_SCOPE, "\n".join(doc["block_lines"]))
        self.assertNotIn(STUDY_SCOPE, self.source)
        seat = [s for s in self.data.seats.values() if s.severity_se is None][0]
        doc = ss.score_order_document(_order(seat.level, [(seat.identity, [4, 5])]))
        self.assertEqual(doc["refusal"]["code"], "SEAT_SE_MISSING")
        self.assertEqual(doc["refusal"]["level_named_by_caller"], seat.level)
        self.assertIsNone(doc["level_named_by_caller"])

    def test_block_prints_no_cut_value(self):
        for doc in self._all_docs():
            for key, path in _keys(doc):
                self.assertFalse(key in ("cut", "cuts") or key.startswith("cut_"), path)
            for line in doc["block_lines"]:
                self.assertIsNone(re.search(r"\bcut\b", line, re.I), line)
        imports = _imports(self.source)
        for name in imports:
            for bad in ("ladder", "cut_se", "cuts_source"):
                self.assertNotIn(bad, name.split("."), name)

    def test_cutoff_instant_is_printed_in_utc(self):
        n = 0
        for s, doc in self.cells:
            (j,) = doc["judges"]
            line = doc["block_lines"][10]
            if s.not_pickable_after is None:
                self.assertTrue(line.endswith("not pickable from: none set"))
                continue
            utc = datetime.fromisoformat(s.not_pickable_after).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            self.assertEqual(j["not_pickable_after_utc"], utc)
            self.assertTrue(line.endswith("not pickable from: " + utc), line)
            self.assertIn(utc, seat_checks.table_instants_utc(self.data))
            n += 1
        self.assertGreater(n, 0)

    def test_mcpk_line_has_the_sign_sentence_and_the_more_than_one_thing_sentence(self):
        table = json.loads((TREE / sd.TABLE_FILE).read_text(encoding="utf-8"))
        mcpk, sign, more = seat_checks.mcpk_sentences(table)
        self.assertEqual(more, "This MCpk does not include a check of whether a judge's ratings measure more than one "
                               "thing.")
        for doc in self._all_docs():
            line = doc["block_lines"][9]
            for sentence in (mcpk, sign, more):
                self.assertIn(sentence, line)
                self.assertIn(sentence, doc["mcpk_note"])
            self.assertEqual(doc["mcpk_note"], RB_8[len("Judges used. "):])


if __name__ == "__main__":
    unittest.main()
