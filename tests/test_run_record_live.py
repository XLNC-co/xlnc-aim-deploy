# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline tests of the run record of live_judge. Stub transports only; zero network calls."""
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
import stat
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from aim.deploy import run_journal as RJ
from aim.deploy import run_record as RR
from aim.deploy.live.mhc_prompt import default_prompt
from aim.deploy.live.rating import list_level_identities, load_pack_manifest, load_routes, model_id_for
from aim.deploy.tools import live_judge, verify_record

FAKE_KEY = "".join(["cli-", "fake-", "key-", "record"])
SAMPLE = "A short writing sample, na\u00efve and offline."
REASON = "The sample quotes a private matter."
REFUSAL = "I cannot rate this private matter."
READ_FACTS = {"model_requested", "model_returned", "host", "surface", "settings", "prompt_sha256", "prompt_kind",
              "response_id", "system_fingerprint", "called_utc", "attempts", "reply_sha256", "warnings"}


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class TestLiveRunRecord(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        self.text = self.folder / "sample.txt"
        self.text.write_text(SAMPLE, encoding="utf-8")
        self.out = self.folder / "order.json"
        self.path = self.folder / "order.json.record.json"
        self.journal = self.folder / "order.json.journal.jsonl"
        pack_id, manifest, _index = load_pack_manifest(None)
        routes = load_routes(manifest)
        self.judges = [j for j in list_level_identities(10) if j != "clef-api"
                       and live_judge.scoring_refusal(10, [j], pack_id) is None][:2]
        self.models = {j: model_id_for(j, routes) for j in self.judges}
        self.extra = {}

    def _live(self, say, *extra, judges=None, texts=None, out=True):
        """say(call number) is the reply text, or a number: the HTTP status. self.extra is merged into each reply."""
        self.sent = []

        def send(url, headers, body, timeout):
            asked = json.loads(body.decode("utf-8"))
            self.sent.append(asked)
            said = say(len(self.sent))
            if isinstance(said, int):
                return said, b"{}", {}
            doc = {"model": asked["model"], "choices": [{"message": {"content": said}}], **self.extra}
            return 200, json.dumps({k: v for k, v in doc.items() if v is not None}).encode("utf-8"), {}

        argv = ["--live", "--level", "10", "--judges", ",".join(judges or self.judges[:1]),
                *(texts or ["--text", str(self.text)]), *(["--out", str(self.out)] if out else []), *extra]
        stdout, stderr = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"VENICE_API_KEY": FAKE_KEY}), \
                mock.patch("aim.deploy.live.venice.urllib_transport", side_effect=send), \
                mock.patch("aim.deploy.live.venice.time.sleep"), redirect_stdout(stdout), redirect_stderr(stderr):
            status = live_judge.main(argv)
        for path in self.folder.iterdir():
            if path.is_file():
                self.assertNotIn(FAKE_KEY, path.read_text(encoding="utf-8"), path.name)
        return status, stdout.getvalue(), stderr.getvalue()

    def _record(self, path=None):
        record = json.loads((path or self.path).read_text(encoding="utf-8"))
        self.assertEqual(record["record_sha256"], RR.record_digest(record))
        return record

    def _verify(self, path=None):
        out = io.StringIO()
        with redirect_stdout(out):
            status = verify_record.main([str(path or self.path)])
        return status, out.getvalue()

    def test_every_read_has_its_provenance_and_the_record_verifies(self):
        self.extra = {"id": "resp-1", "system_fingerprint": "fp-1"}
        said = REASON + "\nSTAGE: 10"
        status, out, err = self._live(lambda _n: said, "--reads", "2", "--score", judges=self.judges)
        self.assertEqual((status, err), (0, ""))
        record = self._record()
        self.assertEqual((record["schema"], record["status"], record["stop_reason"], record["ratings_source"]),
                         (RR.SCHEMA, "COMPLETE", "COMPLETED", "live"))
        self.assertNotIn("banner", record)
        self.assertEqual(record["run_settings"], {"mode": None, "se_target": None, "reads": 2})
        self.assertEqual(record["order"], json.loads(self.out.read_text(encoding="utf-8")))
        self.assertEqual(record["result"], json.loads(out))
        self.assertEqual([(r["identity"], r["read_index"]) for r in record["judges"]],
                         [(j, n) for j in self.judges for n in (0, 1)])
        for i, read in enumerate(record["judges"]):
            self.assertEqual(set(read), READ_FACTS | {"identity", "text_index", "read_index", "rating_index",
                                                      "category", "error_code"})
            self.assertEqual((read["text_index"], read["rating_index"], read["category"], read["error_code"]),
                             (0, i, 5, None))
            model = self.models[read["identity"]]
            self.assertEqual((read["model_requested"], read["model_returned"]), (model, model))
            self.assertEqual((read["host"], read["surface"]), ("api.venice.ai", "chat_completions"))
            self.assertEqual({k: read["settings"][k] for k in ("temperature", "top_p", "max_tokens")},
                             {k: self.sent[i][k] for k in ("temperature", "top_p", "max_tokens")})
            self.assertEqual(read["prompt_kind"], "built-in prompt")
            self.assertEqual(read["prompt_sha256"], sha(json.dumps(list(default_prompt()))))
            self.assertEqual((read["response_id"], read["system_fingerprint"]), ("resp-1", "fp-1"))
            self.assertRegex(read["called_utc"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z$")
            self.assertEqual((read["attempts"], read["reply_sha256"], read["warnings"]), (1, sha(said), []))
        status, said = self._verify()
        self.assertEqual(status, 0, said)
        self.assertTrue(said.startswith("MATCH"))

    def test_a_reply_that_names_no_model_is_a_warning_and_never_a_refusal(self):
        self.extra = {"model": None}
        status, _out, err = self._live(lambda _n: "STAGE: 10", "--reads", "2")
        self.assertEqual(status, 0, err)
        record = self._record()
        for read in record["judges"]:
            self.assertEqual((read["model_requested"], read["model_returned"], read["category"]),
                             (self.models[self.judges[0]], None, 5))
            self.assertEqual(read["warnings"], ["model name not returned"])
        self.assertEqual([w for w in record["warnings"] if w.startswith("Model name not returned")],
                         ["Model name not returned in 2 of 2 judge calls (%s)." % self.judges[0]])

    def test_the_reply_is_stored_as_a_hash_unless_the_flag_asks_for_its_text(self):
        said = REASON + "\nSTAGE: 10"
        self.assertEqual(self._live(lambda _n: said)[0], 0)
        for path in (self.path, self.journal, self.out):
            self.assertNotIn("private matter", path.read_text(encoding="utf-8"), path.name)
            self.assertNotIn("writing sample", path.read_text(encoding="utf-8"), path.name)
        self.assertEqual(self._record()["judges"][0]["reply_sha256"], sha(said))
        self.assertNotIn("reply_text", self._record()["judges"][0])
        self.assertEqual(self._live(lambda _n: said, "--save-raw-replies")[0], 0)
        read = self._record()["judges"][0]
        self.assertEqual((read["reply_text"], read["reply_sha256"]), (said, sha(said)))
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        # A later run without the flag leaves the text out, also of the reads a journal already holds.
        status, _out, err = self._live(lambda _n: said, "--reads", "2", "--resume", str(self.journal))
        self.assertEqual((status, len(self.sent)), (0, 1), err)
        self.assertNotIn("private matter", self.path.read_text(encoding="utf-8"))
        self.assertEqual([r["reply_sha256"] for r in self._record()["judges"]], [sha(said)] * 2)

    def test_a_key_in_a_reply_is_never_stored(self):
        self.extra = {"id": "id-" + FAKE_KEY, "system_fingerprint": FAKE_KEY}
        status, _out, err = self._live(lambda _n: FAKE_KEY + "\nSTAGE: 10", "--save-raw-replies")
        self.assertEqual(status, 0, err)  # _live checks every file for the key
        read = self._record()["judges"][0]
        self.assertEqual(read["reply_text"], "[redacted]\nSTAGE: 10")
        self.assertEqual(read["reply_sha256"], sha(read["reply_text"]))

    def test_a_failure_gives_an_incomplete_record_with_the_reason_and_no_location(self):
        for fail, code, attempts, reply_sha in ((500, "HTTP_500", 2, None), (REFUSAL, "REFUSED", 1, sha(REFUSAL))):
            for extra in (["--reads", "9"], ["--mode", "full"]):
                status, _out, err = self._live(lambda n: "STAGE: 10" if n <= 3 else fail, "--score", *extra)
                self.assertEqual(status, 7, err)
                record = self._record()
                stop = RJ.read_journal(self.journal)["stopped"]["stop_reason"]
                self.assertEqual((record["status"], record["stop_reason"], record["result"]),
                                 ("INCOMPLETE", stop, None))
                self.assertEqual(stop, "NO_JUDGE_LEFT")
                self.assertNotIn('"location"', self.path.read_text(encoding="utf-8"))
                self.assertEqual(len(record["order"]["ratings"]), 3)
                last = record["judges"][-1]
                self.assertEqual((last["category"], last["error_code"], last["rating_index"], last["attempts"],
                                  last["reply_sha256"]), (None, code, None, attempts, reply_sha))
                self.assertEqual(last["model_requested"], self.models[self.judges[0]])
                self.assertNotIn("private matter", self.path.read_text(encoding="utf-8"))
                self.assertEqual(self._verify()[0], 2)

    def test_each_text_has_its_hash_and_length_and_each_rating_a_text_index(self):
        items = self.folder / "items.json"
        texts = ["First text.", "Second t\u00e9xt."]
        items.write_text(json.dumps(texts), encoding="utf-8")
        for extra in (["--reads", "2"], ["--mode", "fast"]):
            status, _out, err = self._live(lambda n: "STAGE: %d" % (9 + n % 3), *extra, texts=["--items", str(items)],
                                           judges=self.judges)
            self.assertEqual(status, 0, err)
            record = self._record()
            self.assertEqual(record["inputs"], [
                {"text_index": i, "kind": "text", "input_sha256": sha(text), "bytes": len(text.encode("utf-8")),
                 "text_flags": [], "file_sha256": sha(json.dumps(texts))} for i, text in enumerate(texts)])
            self.assertEqual({r["text_index"] for r in record["judges"]}, {0, 1})
            self.assertEqual(sorted(r["rating_index"] for r in record["judges"]),
                             list(range(len(record["order"]["ratings"]))))
            for read in record["judges"]:
                self.assertEqual(record["order"]["ratings"][read["rating_index"]],
                                 {"identity": read["identity"], "category": read["category"]})
            for order in (record["order"], json.loads(self.out.read_text(encoding="utf-8"))):
                self.assertEqual({key for row in order["ratings"] for key in row}, {"identity", "category"})

    def test_a_text_file_with_other_line_ends_can_still_be_matched_to_its_file(self):
        self.text.write_bytes(b"One.\r\nTwo.\r\n")
        self.assertEqual(self._live(lambda _n: "STAGE: 10")[0], 0)
        self.assertIn("One.\nTwo.\n", self.sent[0]["messages"][1]["content"])
        entry = self._record()["inputs"][0]
        self.assertEqual((entry["input_sha256"], entry["bytes"]), (sha("One.\nTwo.\n"), 10))
        self.assertEqual(entry["file_sha256"], hashlib.sha256(b"One.\r\nTwo.\r\n").hexdigest())

    def test_custom_prompt_is_named_and_hashed(self):
        prompt = self.folder / "prompt.txt"
        prompt.write_text("SYS", encoding="utf-8")
        self.assertEqual(self._live(lambda _n: "STAGE: 10", "--prompt", str(prompt))[0], 0)
        read = self._record()["judges"][0]
        self.assertEqual((read["prompt_kind"], read["prompt_sha256"]),
                         ("custom prompt", sha(json.dumps(["SYS", "{text}"]))))
        self.assertEqual(read["prompt_sha256"], RJ.read_journal(self.journal)["header"]["prompt_sha256"])

    def test_a_resumed_run_keeps_the_provenance_of_the_reads_before_it(self):
        self._live(lambda n: "STAGE: 10" if n <= 2 else 500, "--reads", "4")
        before = self._record()["judges"]
        status, _out, err = self._live(lambda _n: "STAGE: 11", "--reads", "4", "--score", "--resume",
                                       str(self.journal))
        self.assertEqual((status, len(self.sent)), (0, 2), err)
        record = self._record()
        self.assertEqual(record["judges"][:3], before)
        self.assertEqual([r["rating_index"] for r in record["judges"]], [0, 1, None, 2, 3])
        self.assertIn("3 of 5 judge calls were made before this run was resumed. The build and environment of this "
                      "record are those of the resumed run.", record["warnings"])
        self.assertEqual(self._verify()[0], 0)

    def test_a_journal_from_before_this_record_leaves_the_facts_empty_and_says_so(self):
        self._live(lambda n: "STAGE: 10" if n <= 2 else 500, "--reads", "3")
        rows = [json.loads(line) for line in self.journal.read_text(encoding="utf-8").splitlines()]
        for row in rows:
            row.pop("provenance", None)
        self.journal.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
        status, _out, err = self._live(lambda _n: "STAGE: 10", "--reads", "3", "--resume", str(self.journal))
        self.assertEqual(status, 0, err)
        record = self._record()
        self.assertEqual([r["model_requested"] is None for r in record["judges"]], [True] * 3 + [False])
        self.assertIn("The judge, prompt and settings facts of 3 of 4 judge calls were not recorded.",
                      record["warnings"])

    def test_a_run_without_a_score_says_so(self):
        self.assertEqual(self._live(lambda _n: "STAGE: 10")[0], 0)
        self.assertEqual((self._record()["status"], self._record()["result"]), ("COMPLETE", None))
        status, out = self._verify()
        self.assertEqual(status, 2)
        self.assertIn("were not scored in this run", out)
        self.assertNotIn("did not finish", out)

    def test_record_flag_names_the_file_and_works_without_out(self):
        path = self.folder / "mine.json"
        status, out, err = self._live(lambda _n: "STAGE: 10", "--record", str(path), out=False)
        self.assertEqual((status, err), (0, ""))
        self.assertEqual(self._record(path)["order"], json.loads(out))
        self.assertFalse(self.path.exists())

    def test_with_no_rating_only_a_named_record_is_written(self):
        self.out.write_text("kept", encoding="utf-8")
        self.path.write_text("kept too", encoding="utf-8")
        self.assertEqual(self._live(lambda _n: 402)[0], 7)
        self.assertEqual(self.path.read_text(encoding="utf-8"), "kept too")
        path = self.folder / "mine.json"
        for extra in ([], ["--mode", "fast"]):
            path.unlink(missing_ok=True)
            self.assertEqual(self._live(lambda _n: 402, "--record", str(path), *extra)[0], 7)
            record = self._record(path)
            self.assertEqual((record["status"], record["stop_reason"], record["order"], record["result"]),
                             ("INCOMPLETE", "PROVIDER_OUT_OF_CREDIT", None, None))
            self.assertEqual(record["judges"][0]["error_code"], "HTTP_402")

    def test_a_limit_met_before_the_first_call_does_not_leave_an_earlier_record_beside_a_new_order(self):
        self.assertEqual(self._live(lambda _n: "STAGE: 10")[0], 0)
        before = self._record()["run_id"]
        table = self.folder / "made_up_costs.json"
        table.write_text(json.dumps({"schema": "aim.deploy.venice_call_cost.v1",
                                     "usd_per_call": {self.models[self.judges[0]]: 0.5}}), encoding="utf-8")
        status, _out, err = self._live(lambda _n: "STAGE: 10", "--max-dollars", "0", "--cost-table", str(table))
        self.assertEqual((status, self.sent), (0, []), err)
        record = self._record()
        self.assertNotEqual(record["run_id"], before)
        self.assertEqual((record["stop_reason"], record["judges"], record["result"]),
                         ("DOLLAR_LIMIT_REACHED", [], None))

    def test_unusable_record_paths_refuse_before_any_call(self):
        self._live(lambda _n: "STAGE: 10")
        for extra in (("--record", str(self.folder)), ("--record", str(self.text)), ("--record", str(self.out)),
                      ("--record", str(self.folder / "missing" / "r.json")), ("--record", str(self.journal)),
                      ("--record", "/dev/null"), ("--record", "-")):
            status, out, err = self._live(lambda _n: "STAGE: 10", *extra)
            self.assertEqual((status, out, self.sent), (64, "", []), (extra, err))
            self.assertIn("--record", err)
        self.assertEqual(self.text.read_text(encoding="utf-8"), SAMPLE)
        self.path.unlink()
        self.path.mkdir()
        status, _out, err = self._live(lambda _n: "STAGE: 10")
        self.assertEqual((status, self.sent), (64, []), err)
        status, _out, err = self._live(lambda _n: "STAGE: 10", "--save-raw-replies", out=False)
        self.assertEqual((status, self.sent), (64, []), err)
        self.assertIn("--save-raw-replies needs --out or --record", err)

    def test_a_record_that_cannot_be_written_keeps_the_order_and_is_said(self):
        with mock.patch("aim.deploy.run_record.write_record", side_effect=OSError(28, "No space left on device")):
            status, _out, err = self._live(lambda _n: "STAGE: 10")
        self.assertEqual(status, 70)
        self.assertIn("the run record was not written", err)
        self.assertEqual(len(json.loads(self.out.read_text(encoding="utf-8"))["ratings"]), 1)

    def test_help_documents_the_record_and_the_reply_flag(self):
        text = live_judge._help()
        for words in ("--record PATH", "ORDER.json.record.json", "--save-raw-replies", "sha256"):
            self.assertIn(words, text)


if __name__ == "__main__":
    unittest.main()
