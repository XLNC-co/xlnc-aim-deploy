# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline tests of the run journal, the partial order and --resume. Stub transports only; zero network calls."""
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
from time import monotonic
from unittest import mock

from aim.deploy import run_journal as RJ
from aim.deploy.live.call_limits import OUT_OF_CREDIT_NOTE
from aim.deploy.live.rating import list_level_identities, load_pack_manifest, load_routes, model_id_for
from aim.deploy.seat_scoring import score_order_document
from aim.deploy.tools import live_judge

TREE = Path(__file__).resolve().parents[1]
FAKE_KEY = "".join(["cli-", "fake-", "key-", "journal"])
SAMPLE = "A short writing sample for the offline test."
REFUSAL = "I cannot rate this sample."


def reply(body, said):
    """A stub reply that both the chat and the decisions surface can read. A number is an HTTP status."""
    if isinstance(said, int):
        return said, b"{}", {}
    doc = {"model": json.loads(body.decode("utf-8"))["model"], "choices": [{"message": {"content": said}}],
           "answers": {"q1": {"choice": said}}}
    return 200, json.dumps(doc).encode("utf-8"), {}


def header(**changes):
    args = dict(texts=[SAMPLE], sys_prompt="SYS", user_template="{text}", pack_id="p", level=10, judges=["a", "b"])
    args.update(changes)
    return RJ.make_header(**args)


class TestRunJournalFile(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "run.jsonl"

    def _lines(self):
        return [json.loads(line) for line in self.path.read_text(encoding="utf-8").splitlines()]

    def test_lines_follow_the_schema_and_reach_the_disk_before_attempt_returns(self):
        journal = RJ.RunJournal.create(self.path, header())
        with mock.patch("aim.deploy.run_journal.os.fsync", wraps=os.fsync) as sync:
            journal.attempt(identity="a", item_index=0, read_index=0, category=5)
            self.assertEqual(sync.call_count, 1)
        self.assertEqual(len(self._lines()), 2)
        journal.attempt(identity="b", item_index=0, read_index=0, error_code="REFUSED")
        journal.stopped("NO_JUDGE_LEFT", partial=True)
        first, good, missing, last = self._lines()
        self.assertEqual(tuple(first), RJ.HEADER_KEYS)
        self.assertEqual(first["schema"], "aim.deploy.run_journal.v1")
        self.assertEqual(list(good), ["seq", "identity", "item_index", "read_index", "category", "error_code", "utc"])
        self.assertEqual((good["seq"], good["category"], good["error_code"]), (0, 5, None))
        self.assertEqual((missing["seq"], missing["category"], missing["error_code"]), (1, None, "REFUSED"))
        self.assertEqual((last["event"], last["stop_reason"], last["partial"], last["reads_ok"], last["reads_failed"]),
                         ("stopped", "NO_JUDGE_LEFT", True, 1, 1))

    def test_run_key_changes_with_the_text_prompt_pack_level_and_judges(self):
        base = header()["run_key"]
        self.assertEqual(header()["run_key"], base)
        for change in (dict(texts=["other"]), dict(texts=[SAMPLE, "x"]), dict(sys_prompt="S"),
                       dict(user_template="{text}!"), dict(pack_id="q"), dict(level=9), dict(judges=["a"])):
            self.assertNotEqual(header(**change)["run_key"], base, change)

    def test_a_line_cut_short_is_ignored_and_resume_writes_whole_lines_after_it(self):
        journal = RJ.RunJournal.create(self.path, header())
        journal.attempt(identity="a", item_index=0, read_index=0, category=5)
        journal.close()
        with open(self.path, "ab") as handle:
            handle.write(b'{"seq": 1, "identity": "b", "cat')
        self.assertEqual(len(RJ.read_journal(self.path)["attempts"]), 1)
        again = RJ.RunJournal.resume(self.path, header())
        again.attempt(identity="b", item_index=0, read_index=0, category=6)
        again.stopped("COMPLETED", partial=False)
        self.assertEqual([row["category"] for row in RJ.read_journal(self.path)["attempts"]], [5, 6])
        self.assertEqual([row.get("event") for row in self._lines()], [None, None, "resumed", None, "stopped"])

    def test_a_failed_write_leaves_whole_lines_only(self):
        journal = RJ.RunJournal.create(self.path, header())
        with mock.patch("aim.deploy.run_journal.os.fsync", side_effect=OSError(28, "No space left on device")):
            with self.assertRaises(RJ.JournalError):
                journal.attempt(identity="a", item_index=0, read_index=0, category=5)
        self.assertEqual(len(self._lines()), 1)

    def test_other_files_and_other_runs_are_refused_and_left_alone(self):
        for blob in (b"notes\n", b"[]\n", b'{"schema": "x"}\n', b"\xff\xfe\n", b"no newline"):
            self.path.write_bytes(blob)
            for act in (RJ.read_journal, RJ.keep_earlier, lambda p: RJ.RunJournal.resume(p, header())):
                with self.assertRaises(RJ.JournalError):
                    act(self.path)
            with self.assertRaises(RJ.JournalError):
                RJ.RunJournal.create(self.path, header())
            self.assertEqual(self.path.read_bytes(), blob)
        self.path.unlink()
        RJ.RunJournal.create(self.path, header()).close()
        before = self.path.read_bytes()
        with self.assertRaises(RJ.JournalError):
            RJ.RunJournal.resume(self.path, header(level=9))
        self.assertEqual(self.path.read_bytes(), before)

    def test_a_rating_off_the_category_scale_is_refused(self):
        journal = RJ.RunJournal.create(self.path, header())
        journal.attempt(identity="a", item_index=0, read_index=0, category=9)
        journal.close()
        with self.assertRaises(RJ.JournalError):
            RJ.read_journal(self.path)


class TestPartialRunsAndResume(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        (self.folder / "sample.txt").write_text(SAMPLE, encoding="utf-8")
        (self.folder / "prompt.txt").write_text("SYS", encoding="utf-8")
        self.out = self.folder / "order.json"
        self.journal = self.folder / "order.json.journal.jsonl"
        pack_id, manifest, _index = load_pack_manifest(None)
        routes = load_routes(manifest)
        self.judges = [j for j in list_level_identities(10)
                       if live_judge.scoring_refusal(10, [j], pack_id) is None][:4]
        self.models = {j: model_id_for(j, routes) for j in self.judges}
        self.sent = []

    def _argv(self, *extra, judges=None):
        return ["--live", "--level", "10", "--judges", ",".join(judges or self.judges[:1]),
                "--text", str(self.folder / "sample.txt"), "--prompt", str(self.folder / "prompt.txt"),
                "--out", str(self.out), *extra]

    def _live(self, say, *extra, judges=None):
        """Run the command with a stub transport. say(call number, model) is the reply. Returns status, out, err."""
        self.sent = []

        def send(url, headers, body, timeout):
            self.sent.append(json.loads(body.decode("utf-8"))["model"])
            return reply(body, say(len(self.sent), self.sent[-1]))

        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"VENICE_API_KEY": FAKE_KEY}), \
                mock.patch("aim.deploy.live.venice.urllib_transport", side_effect=send), \
                mock.patch("aim.deploy.live.venice.time.sleep"), redirect_stdout(out), redirect_stderr(err):
            status = live_judge.main(self._argv(*extra, judges=judges))
        for text in (out.getvalue(), err.getvalue(), self._journal_text()):
            self.assertNotIn(FAKE_KEY, text)
            self.assertNotIn(SAMPLE, text)
        return status, out.getvalue(), err.getvalue()

    def _journal_text(self):
        return self.journal.read_text(encoding="utf-8") if self.journal.exists() else ""

    def _order(self):
        return json.loads(self.out.read_text(encoding="utf-8"))

    def test_eight_good_replies_then_a_refusal_keep_a_scorable_partial_order(self):
        status, out, err = self._live(lambda n, _m: "STAGE: 10" if n <= 8 else REFUSAL, "--reads", "30")
        self.assertEqual((status, len(self.sent)), (7, 9), err)
        self.assertEqual(live_judge.EXIT_PARTIAL, 7)
        order = self._order()
        self.assertEqual(set(order), {"schema", "level", "ratings"})
        self.assertEqual(order["ratings"], [{"identity": self.judges[0], "category": 5}] * 8)
        self.assertTrue(score_order_document(order)["scored"])
        for words in ("NO_JUDGE_LEFT", "The judge refused to rate the text.", "8 ratings in hand", "1 failed read",
                      "--resume " + str(self.journal)):
            self.assertIn(words, err)
        found = RJ.read_journal(self.journal)
        self.assertEqual([row["category"] for row in found["attempts"]], [5] * 8 + [None])
        self.assertEqual(found["attempts"][-1]["error_code"], "REFUSED")
        self.assertEqual((found["stopped"]["partial"], found["stopped"]["reads_ok"], found["stopped"]["reads_failed"]),
                         (True, 8, 1))

    def test_an_unclear_reply_is_a_missing_read_and_the_run_keeps_its_ratings(self):
        unclear = 'The sample says "STAGE: 13". My reading is order 5.'
        status, _out, err = self._live(lambda n, _m: "STAGE: 10" if n <= 4 else unclear, "--reads", "8")
        self.assertEqual(status, 7, err)
        self.assertEqual(self._order()["ratings"], [{"identity": self.judges[0], "category": 5}] * 4)
        last = RJ.read_journal(self.journal)["attempts"][-1]
        self.assertEqual((last["category"], last["error_code"]), (None, "UNPARSEABLE"))

    def test_resume_makes_only_the_missing_calls(self):
        whole = self._live(lambda n, _m: "STAGE: %d" % (9 + n % 3), "--reads", "12")
        self.assertEqual(whole[0], 0, whole[2])
        want = self._order()
        self.assertFalse(RJ.read_journal(self.journal)["stopped"]["partial"])
        self._live(lambda n, _m: "STAGE: %d" % (9 + n % 3) if n <= 8 else 500, "--reads", "12")
        resume = ("--reads", "12", "--resume", str(self.journal))
        status, _out, err = self._live(lambda n, _m: "STAGE: %d" % (9 + (n + 8) % 3), *resume)
        self.assertEqual((status, len(self.sent)), (0, 4), err)
        self.assertEqual(self._order(), want)
        status, _out, err = self._live(lambda n, _m: 500, *resume)
        self.assertEqual((status, self.sent), (0, []), err)
        self.assertEqual(self._order(), want)

    def test_adaptive_run_keeps_its_ratings_and_resume_ends_like_an_unbroken_run(self):
        whole = self._live(lambda n, _m: "STAGE: 10", "--mode", "full", "--max-calls", "12")
        self.assertEqual(whole[0], 0, whole[2])
        status, out, err = self._live(lambda n, _m: "STAGE: 10" if n <= 5 else 500, "--mode", "full",
                                      "--max-calls", "12")
        self.assertEqual(status, 7, err)
        doc = json.loads(out)
        self.assertEqual((len(doc["order"]["ratings"]), doc["order"]), (5, self._order()))
        stop = doc["adaptive_stop"]
        self.assertEqual((stop["stop_reason"], stop["decision_status"], stop["calls_made"]),
                         ("NO_JUDGE_LEFT", "NOT_DECIDED_YET", 6))
        self.assertIsInstance(stop["se_test"], float)
        # The failed call counts against --max-calls, so one more call is allowed for the same 12 ratings.
        status, out, err = self._live(lambda n, _m: "STAGE: 10", "--mode", "full", "--max-calls", "13",
                                      "--resume", str(self.journal))
        self.assertEqual((status, len(self.sent)), (0, 7), err)
        again, first = json.loads(out), json.loads(whole[1])
        self.assertEqual(again["order"], first["order"])
        self.assertEqual(again["adaptive_stop"]["se_test"], first["adaptive_stop"]["se_test"])

    def test_adaptive_decision_already_in_the_journal_needs_no_call(self):
        self._live(lambda n, _m: "STAGE: 10", "--mode", "fast")
        made = len(self.sent)
        status, out, err = self._live(lambda n, _m: 500, "--mode", "fast", "--resume", str(self.journal))
        self.assertEqual((status, self.sent), (0, []), err)
        self.assertEqual(json.loads(out)["adaptive_stop"]["calls_made"], made)
        self.assertEqual(json.loads(out)["adaptive_stop"]["decision_status"], "ABOVE_STANDARD")

    def test_dollar_limit_counts_the_calls_made_before_the_resume(self):
        table = self.folder / "made_up_costs.json"
        table.write_text(json.dumps({"schema": "aim.deploy.venice_call_cost.v1",
                                     "usd_per_call": {self.models[self.judges[0]]: 0.5}}), encoding="utf-8")
        limits = ("--reads", "9", "--max-dollars", "4", "--cost-table", str(table))
        self.assertEqual(self._live(lambda n, _m: "STAGE: 10" if n <= 2 else 500, *limits)[0], 7)
        status, out, err = self._live(lambda n, _m: "STAGE: 10", *limits, "--resume", str(self.journal))
        self.assertEqual((status, len(self.sent)), (0, 1), err)
        stop = json.loads(out)["adaptive_stop"]
        self.assertEqual((stop["stop_reason"], stop["calls_made"], stop["dollars_counted"]),
                         ("DOLLAR_LIMIT_REACHED", 4, 4.0))

    def test_max_calls_counts_the_calls_made_before_the_resume(self):
        self._live(lambda n, _m: "STAGE: 10" if n <= 2 else 500, "--reads", "4", "--max-calls", "4")
        resume = ("--reads", "4", "--resume", str(self.journal))
        status, _out, err = self._live(lambda n, _m: "STAGE: 10", *resume, "--max-calls", "4")
        self.assertEqual((status, self.sent), (2, []))
        self.assertIn("planned calls 5 exceed --max-calls 4", err)
        self.assertEqual(self._live(lambda n, _m: "STAGE: 10", *resume, "--max-calls", "5")[0], 0)

    def test_a_failed_judge_is_set_aside_and_the_other_named_judges_carry_on(self):
        a, b = self.judges[:2]

        def say(_n, model):
            return REFUSAL if model == self.models[a] else "STAGE: 10"

        status, _out, err = self._live(say, "--reads", "3", judges=[a, b])
        self.assertEqual(self.sent, [self.models[a]] + [self.models[b]] * 3)
        self.assertEqual(status, 7, err)
        self.assertIn("PLANNED_READS_MISSING", err)
        self.assertIn("%s (REFUSED)" % a, err)
        self.assertEqual(self._order()["ratings"], [{"identity": b, "category": 5}] * 3)

        status, out, err = self._live(say, "--mode", "fast", judges=[a, b])
        self.assertEqual(status, 0, err)
        self.assertEqual(self.sent.count(self.models[a]), 1)
        self.assertEqual({row["identity"] for row in json.loads(out)["order"]["ratings"]}, {b})
        self.assertIn("%s (REFUSED)" % a, err)

    def test_the_run_stops_at_the_failed_read_limit(self):
        for extra in (["--reads", "2"], ["--mode", "full"]):
            status, out, err = self._live(lambda n, _m: "STAGE: 10" if n == 1 else REFUSAL, *extra,
                                          judges=self.judges)
            self.assertEqual((status, len(self.sent)), (7, 4), err)
            self.assertIn("FAILED_READ_LIMIT_REACHED", err)
            self.assertEqual(len(self._order()["ratings"]), 1)

    def test_out_of_credit_stops_at_the_first_402_and_says_to_add_credit(self):
        for extra in (["--reads", "2"], ["--mode", "full"]):
            status, _out, err = self._live(lambda n, _m: "STAGE: 10" if n == 1 else 402, *extra, judges=self.judges)
            self.assertEqual((status, len(self.sent)), (7, 2), err)
            self.assertIn(OUT_OF_CREDIT_NOTE, err)
            self.assertEqual(OUT_OF_CREDIT_NOTE, "Your provider account is out of credit or over its spending limit. "
                                                 "Add credit with the provider, then run again.")
            self.assertEqual(len(self._order()["ratings"]), 1)

    def test_first_call_out_of_credit_writes_no_order_and_leaves_an_earlier_one_alone(self):
        self.out.write_text("kept", encoding="utf-8")
        status, out, err = self._live(lambda n, _m: 402, "--reads", "2", judges=self.judges)
        self.assertEqual((status, out, len(self.sent)), (7, "", 1), err)
        self.assertIn("0 ratings in hand", err)
        self.assertEqual(self.out.read_text(encoding="utf-8"), "kept")

    def test_journal_lines_survive_a_kill_and_the_run_resumes(self):
        code = ("import json, os, sys\n"
                "from aim.deploy.live import venice\n"
                "from aim.deploy.tools import live_judge\n"
                "calls = []\n"
                "def send(url, headers, body, timeout):\n"
                "    calls.append(1)\n"
                "    if len(calls) == 4: os._exit(9)\n"
                "    model = json.loads(body.decode('utf-8'))['model']\n"
                "    doc = {'model': model, 'choices': [{'message': {'content': 'STAGE: 10'}}],\n"
                "           'answers': {'q1': {'choice': 'STAGE: 10'}}}\n"
                "    return 200, json.dumps(doc).encode('utf-8'), {}\n"
                "venice.urllib_transport = send\n"
                "sys.exit(live_judge.main(sys.argv[1:]))\n")
        env = {"PATH": os.environ.get("PATH", ""), "HOME": str(self.folder), "VENICE_API_KEY": FAKE_KEY,
               "AIM_PACKS_DIR": _AIM_PACKS_EMPTY, "PYTHONPATH": str(TREE)}
        done = subprocess.run([sys.executable, "-B", "-c", code, *self._argv("--reads", "6")], env=env, cwd=str(TREE),
                              capture_output=True, timeout=60)
        self.assertEqual(done.returncode, 9, done.stderr)
        self.assertFalse(self.out.exists())
        self.assertEqual(len(RJ.read_journal(self.journal)["attempts"]), 3)
        self.assertIsNone(RJ.read_journal(self.journal)["stopped"])
        status, _out, err = self._live(lambda n, _m: "STAGE: 10", "--reads", "6", "--resume", str(self.journal))
        self.assertEqual((status, len(self.sent)), (0, 3), err)
        self.assertEqual(len(self._order()["ratings"]), 6)

    def test_unexpected_error_keeps_the_ratings_in_the_journal_and_says_how_to_go_on(self):
        def rate(**kwargs):
            if len(self.sent) == 2:
                raise RuntimeError("bad " + FAKE_KEY)
            self.sent.append(1)
            return {"identity": kwargs["identity"], "category": 5}

        with mock.patch("aim.deploy.tools.live_judge.rate_one", side_effect=rate):
            status, _out, err = self._live(None, "--reads", "3")
        self.assertEqual(status, 70)
        self.assertIn("--resume " + str(self.journal), err)
        self.assertEqual([row["error_code"] for row in RJ.read_journal(self.journal)["attempts"]],
                         [None, None, "UNEXPECTED"])

    def test_a_journal_that_cannot_be_written_stops_the_run_with_the_ratings_in_hand(self):
        real, lines = RJ.RunJournal._append, []

        def full_disk(journal, doc):
            lines.append(doc)
            if len(lines) > 3:
                raise RJ.JournalError("the journal could not be written")
            return real(journal, doc)

        with mock.patch.object(RJ.RunJournal, "_append", full_disk):
            status, _out, err = self._live(lambda n, _m: "STAGE: 10", "--reads", "9")
        self.assertEqual((status, len(self.sent), len(self._order()["ratings"])), (7, 3, 3), err)
        self.assertIn("JOURNAL_NOT_WRITTEN", err)

    def test_an_earlier_journal_is_never_written_over(self):
        self._live(lambda n, _m: "STAGE: 10" if n == 1 else 500, "--reads", "3")
        first = self._journal_text()
        status, _out, err = self._live(lambda n, _m: "STAGE: 10", "--reads", "3")
        self.assertEqual(status, 0, err)
        self.assertEqual(Path(str(self.journal) + ".1").read_text(encoding="utf-8"), first)
        self.assertIn(str(self.journal) + ".1", err)

    def test_one_copy_of_a_finished_journal_is_kept_and_an_unfinished_one_is_never_replaced(self):
        def names():
            return sorted(p.name[len(self.journal.name):] for p in self.folder.glob(self.journal.name + "*"))

        texts = []
        for _ in range(4):
            status, _out, err = self._live(lambda n, _m: "STAGE: 10", "--reads", "1")
            self.assertEqual((status, err), (0, ""))
            texts.append(self._journal_text())
        self.assertEqual(names(), ["", ".previous"])
        previous = Path(str(self.journal) + ".previous")
        self.assertEqual(previous.read_text(encoding="utf-8"), texts[2])
        self._live(lambda n, _m: "STAGE: 10" if n == 1 else 500, "--reads", "3")
        self._live(lambda n, _m: "STAGE: 10" if n == 1 else 500, "--reads", "3")
        self._live(lambda n, _m: "STAGE: 10", "--reads", "1")
        self.assertEqual(names(), ["", ".1", ".2", ".previous"])
        # Something else at PATH.previous is left alone.
        previous.write_text("my notes\n", encoding="utf-8")
        self.assertEqual(self._live(lambda n, _m: "STAGE: 10", "--reads", "1")[0], 0)
        self.assertEqual(previous.read_text(encoding="utf-8"), "my notes\n")
        self.assertEqual(names(), ["", ".1", ".2", ".3", ".previous"])

    def test_resume_with_other_settings_says_so_and_records_them(self):
        self._live(lambda n, _m: "STAGE: 10" if n <= 3 else 500, "--mode", "full")
        settings = [json.loads(line).get("settings") for line in self._journal_text().splitlines()]
        self.assertEqual(settings[0], {"mode": "full", "se_target": None, "reads": None})
        same = self._live(lambda n, _m: 500, "--mode", "full", "--resume", str(self.journal))
        self.assertNotIn("other settings", same[2])
        status, _out, err = self._live(lambda n, _m: "STAGE: 10", "--mode", "fast", "--se-target", "0.9",
                                       "--resume", str(self.journal))
        self.assertEqual(status, 0, err)
        self.assertIn("(mode was full, now fast; se target was None, now 0.9)", err)
        self.assertEqual(RJ.read_journal(self.journal)["settings"], {"mode": "fast", "se_target": 0.9, "reads": None})

    def test_a_journal_without_settings_still_resumes(self):
        self._live(lambda n, _m: "STAGE: 10" if n <= 2 else 500, "--reads", "4")
        lines = [json.loads(line) for line in self._journal_text().splitlines()]
        lines[0].pop("settings")
        self.journal.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
        status, _out, err = self._live(lambda n, _m: "STAGE: 10", "--reads", "4", "--resume", str(self.journal))
        self.assertEqual((status, len(self.sent), err), (0, 2, ""))

    def test_resume_with_fewer_reads_says_how_many_ratings_are_left_out(self):
        self._live(lambda n, _m: "STAGE: 10", "--reads", "6")
        status, _out, err = self._live(lambda n, _m: 500, "--reads", "2", "--resume", str(self.journal))
        self.assertEqual((status, self.sent), (0, []), err)
        self.assertIn("4 ratings in the journal will not be in the order", err)
        self.assertIn("reads was 6, now 2", err)
        self.assertEqual(len(self._order()["ratings"]), 2)
        self.assertEqual(len(RJ.read_journal(self.journal)["attempts"]), 6)

    def test_resume_needs_a_key_only_when_a_call_is_left(self):
        for finish, more in ((("--reads", "3"), ("--reads", "4")),
                             (("--mode", "fast"), ("--mode", "full", "--se-target", "0.01"))):
            self.assertEqual(self._live(lambda n, _m: "STAGE: 10", *finish)[0], 0)
            want = self._order()
            with mock.patch(__name__ + ".FAKE_KEY", ""), mock.patch.object(self, "assertNotIn"):
                status, _out, err = self._live(lambda n, _m: 500, *finish, "--resume", str(self.journal))
                self.assertEqual((status, self.sent), (0, []), err)
                self.assertEqual(self._order(), want)
                before = self._journal_text()
                status, _out, err = self._live(lambda n, _m: 500, *more, "--resume", str(self.journal))
                self.assertEqual((status, self.sent), (2, []), err)
                self.assertIn("no key is set", err)
                self.assertEqual(self._journal_text(), before)

    def test_unusable_journals_refuse_before_any_call(self):
        notes = self.folder / "notes.txt"
        notes.write_text("my notes\n", encoding="utf-8")
        self._live(lambda n, _m: "STAGE: 10", "--reads", "1")
        for extra, judges, want in (
                (("--journal", str(notes)), None, 64),
                (("--journal", str(self.folder)), None, 64),
                (("--journal", str(self.folder / "missing" / "j.jsonl")), None, 64),
                (("--journal", str(self.out)), None, 64),
                (("--journal", "/dev/null"), None, 64),
                (("--journal", str(self.journal), "--resume", str(self.journal)), None, 64),
                (("--resume", str(notes)), None, 2),
                (("--resume", str(self.folder / "missing.jsonl")), None, 2),
                (("--resume", str(self.journal)), self.judges[1:2], 2)):
            status, out, err = self._live(lambda n, _m: "STAGE: 10", *extra, judges=judges)
            self.assertEqual((status, out, self.sent), (want, "", []), (extra, err))
            self.assertTrue("nothing was called" in err or "No judge was called." in err, err)
        self.assertEqual(notes.read_text(encoding="utf-8"), "my notes\n")

    def test_journal_flag_names_the_file(self):
        path = self.folder / "mine.jsonl"
        self.assertEqual(self._live(lambda n, _m: "STAGE: 10", "--journal", str(path))[0], 0)
        self.assertEqual(len(RJ.read_journal(path)["attempts"]), 1)
        self.assertFalse(self.journal.exists())

    def test_each_call_gets_the_deadline_of_the_run(self):
        asked, began = [], monotonic()

        def rate(**kwargs):
            asked.append(kwargs.get("deadline"))
            return {"identity": kwargs["identity"], "category": 5}

        with mock.patch("aim.deploy.tools.live_judge.rate_one", side_effect=rate):
            self._live(None, "--reads", "1", "--max-seconds", "30")
            self._live(None, "--reads", "1")
        self.assertTrue(began + 30.0 <= asked[0] <= monotonic() + 30.0, asked)
        self.assertIsNone(asked[1])

    def test_help_documents_the_exit_codes_the_journal_and_resume(self):
        text = live_judge._help()
        for words in ("--resume JOURNAL", "--journal JOURNAL", "Exit 7: stopped early, partial ratings saved",
                      "Exit 2: refused, nothing was called"):
            self.assertIn(words, text)


if __name__ == "__main__":
    unittest.main()
