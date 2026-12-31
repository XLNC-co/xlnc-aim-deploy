# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 XLNC LLC
"""Offline tests of the live_judge command. Fake transports only."""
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
import re
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from aim.deploy.live.rating import list_level_identities
from aim.deploy.tools import live_judge

TREE = Path(__file__).resolve().parents[1]
FAKE_KEY = "".join(["cli-", "fake-", "key-", "0001"])


def _prompt_file(folder):
    path = Path(folder) / "prompt.txt"
    path.write_text("SYS\n", encoding="utf-8")
    return str(path)


def _text_file(folder):
    path = Path(folder) / "sample.txt"
    path.write_text("A short writing sample for the offline test.\n", encoding="utf-8")
    return str(path)


class TestLiveJudgeCli(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = self.tmp.name
        self.prompt = _prompt_file(self.folder)
        self.text = _text_file(self.folder)
        self.judge = list_level_identities(10)[0]

    def _run(self, argv, env=None):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, env or {}, clear=False):
            with redirect_stdout(out), redirect_stderr(err):
                status = live_judge.main(argv)
        return status, out.getvalue(), err.getvalue()

    def test_help_calls_stop_percentages_nominal_and_the_rule_uncertified(self):
        with mock.patch("aim.deploy.live.venice.urllib_transport") as send:
            status, out, _err = self._run(["--help"])
        self.assertEqual(status, 0)
        self.assertFalse(send.called)
        stated = list(re.finditer(r"\b(80|95|99) ?(%|percent)", out))
        self.assertEqual({hit.group(1) for hit in stated}, {"80", "95"})
        for hit in stated:
            self.assertRegex(out[:hit.start()], r"nominal (one-sided )?\Z")
        self.assertIn("uncertified", out.lower())

    def test_without_live_refuses_and_makes_no_call(self):
        with mock.patch("aim.deploy.live.venice.urllib_transport") as send:
            status, out, err = self._run(["--level", "10", "--judges", self.judge, "--text", self.text,
                                          "--prompt", self.prompt])
        self.assertEqual(status, 2)
        self.assertEqual(out, "")
        self.assertIn("live calls are off", err)
        send.assert_not_called()

    def test_dry_run_prints_call_count_and_makes_no_call(self):
        with mock.patch("aim.deploy.live.venice.urllib_transport") as send:
            status, out, err = self._run(["--dry-run", "--level", "10", "--judges", self.judge, "--text", self.text,
                                          "--prompt", self.prompt, "--reads", "2"])
        self.assertEqual(status, 0)
        self.assertIn("dry-run: 2 calls, 0 network calls", out)
        self.assertEqual(err, "")
        send.assert_not_called()

    def test_max_calls_refuses_before_sending(self):
        with mock.patch("aim.deploy.live.venice.urllib_transport") as send:
            status, out, err = self._run(["--live", "--level", "10", "--judges", self.judge, "--text", self.text,
                                          "--prompt", self.prompt, "--reads", "3", "--max-calls", "2"],
                                         env={"VENICE_API_KEY": FAKE_KEY})
        self.assertEqual(status, 2)
        self.assertIn("--max-calls", err)
        self.assertNotIn(FAKE_KEY, err)
        send.assert_not_called()

    def test_live_run_writes_order_and_can_score(self):
        replies = []

        def transport(url, headers, body, timeout):
            replies.append(json.loads(body.decode("utf-8")))
            doc = {"model": replies[-1]["model"], "choices": [{"message": {"content": "STAGE: 10"}}]}
            return 200, json.dumps(doc).encode("utf-8"), {}

        out_path = str(Path(self.folder) / "ORDER.json")

        def fake_chat(model, sys_prompt, user_prompt, key, transport=None, timeout=240):
            self.assertEqual(key, FAKE_KEY)
            return {"content": "STAGE: 10", "model": model, "raw": {}}

        with mock.patch("aim.deploy.live.rating.chat_complete", side_effect=fake_chat):
            status, out, err = self._run(["--live", "--level", "10", "--judges", self.judge, "--text", self.text,
                                          "--prompt", self.prompt, "--out", out_path, "--score"],
                                         env={"VENICE_API_KEY": FAKE_KEY})
        self.assertEqual(status, 0, err)
        self.assertNotIn(FAKE_KEY, out + err)
        order = json.loads(Path(out_path).read_text(encoding="utf-8"))
        self.assertEqual(order["schema"], "aim.deploy.seat_order.v1")
        self.assertEqual(order["level"], 10)
        self.assertEqual(order["ratings"], [{"identity": self.judge, "category": 5}])
        self.assertNotIn("writing sample", Path(out_path).read_text(encoding="utf-8"))
        scored = json.loads(out)
        self.assertTrue(scored.get("scored") in (True, False))
        self.assertIn("schema", scored)

    def _live_out(self, out_path, extra=(), start="--live"):
        sent = []

        def fake_rate(**kwargs):
            sent.append(kwargs["identity"])
            return {"identity": kwargs["identity"], "category": 5}

        with mock.patch("aim.deploy.tools.live_judge.rate_one", side_effect=fake_rate):
            status, out, err = self._run([start, "--level", "10", "--judges", self.judge, "--text", self.text,
                                          "--prompt", self.prompt, "--out", str(out_path)] + list(extra),
                                         env={"VENICE_API_KEY": FAKE_KEY})
        return status, out, err, sent

    def _install_rerouted(self, *, signed):
        """An installed local pack that sends self.judge to another model. Returns its id."""
        import sys
        sys.path.insert(0, str(TREE / "tests"))
        self.addCleanup(sys.path.remove, str(TREE / "tests"))
        import pack_fixtures as fx
        from aim.deploy import local_packs as LP
        pack_id = "test_reroute_" + ("signed" if signed else "unsigned")
        seed, public = fx.new_seed()
        for patch in (mock.patch.dict(os.environ, {"AIM_PACKS_DIR": str(Path(self.folder) / "store")}),
                      mock.patch.dict(LP.XLNC_TRUSTED_PUBLIC_KEYS, {fx.KEY_ID: public})):
            patch.start()
            self.addCleanup(patch.stop)
        root = fx.build_tree(Path(self.folder) / pack_id, pack_id, "add", signed=False)
        routes = root / "packs" / pack_id / "ROUTES_HOSTED.json"
        doc = json.loads(routes.read_text(encoding="utf-8"))
        doc["routes"][self.judge]["model_id"] = "some-other-\x1bmodel"
        routes.write_text(json.dumps(doc), encoding="utf-8")
        LP.install_bundle(fx.seal(root, pack_id, seed=seed if signed else None), allow_unsigned=not signed)
        return pack_id

    def test_rerouted_judges_of_an_unsigned_pack_need_consent(self):
        pack_id = self._install_rerouted(signed=False)
        out_path = Path(self.folder) / "order.json"
        status, out, err, sent = self._live_out(out_path, ["--pack", pack_id])
        self.assertEqual((status, out, sent, out_path.exists()), (2, "", [], False), err)
        for part in (json.dumps(self.judge), '"some-other-\\u001bmodel"', "--accept-rerouted-judges",
                     "No judge was called."):
            self.assertIn(part, err)
        self.assertNotIn("\x1b", err)
        status, out, err, sent = self._live_out(out_path, ["--pack", pack_id], start="--dry-run")
        self.assertEqual((status, sent), (0, []), err)
        self.assertIn("some-other", err)
        status, _out, err, sent = self._live_out(out_path, ["--pack", pack_id, "--accept-rerouted-judges"])
        self.assertEqual((status, sent), (0, [self.judge]), err)
        self.assertIn("some-other", err)

    def test_judges_that_are_not_rerouted_need_no_consent(self):
        pack_id = self._install_rerouted(signed=False)
        self.judge = "test-new-public-judge"  # a judge the shipped packs do not have, sent to the model of its name
        _status, _out, err, sent = self._live_out(Path(self.folder) / "order.json", ["--pack", pack_id])
        self.assertEqual(sent, [self.judge], err)

    def test_a_signed_pack_may_route_a_judge_without_consent(self):
        pack_id = self._install_rerouted(signed=True)
        status, _out, err, sent = self._live_out(Path(self.folder) / "order.json", ["--pack", pack_id])
        self.assertEqual((status, sent), (0, [self.judge]), err)

    def test_unwritable_out_refuses_before_any_call_and_in_dry_run(self):
        locked = Path(self.folder) / "locked"
        locked.mkdir()
        locked.chmod(0o500)
        self.addCleanup(locked.chmod, 0o700)
        read_only = Path(self.folder) / "read_only.json"
        read_only.write_text("kept", encoding="utf-8")
        read_only.chmod(0o400)
        targets = [Path(self.folder) / "missing" / "order.json", Path(self.folder)]
        if os.geteuid() != 0:
            targets += [locked / "order.json", read_only]
        for target in targets:
            for start in ("--live", "--dry-run"):
                for extra in ([], ["--mode", "fast"]):
                    status, out, err, sent = self._live_out(target, extra, start)
                    self.assertEqual((status, sent, out), (64, [], ""), (target, start, extra, err))
                    self.assertIn("--out", err)
                    self.assertIn("nothing was called", err)
                    self.assertEqual(err.count("\n"), 1)
        self.assertEqual(read_only.read_text(encoding="utf-8"), "kept")

    def test_dry_run_leaves_no_file_in_the_out_folder(self):
        folder = Path(self.folder) / "results"
        folder.mkdir()
        status, _out, err, sent = self._live_out(folder / "order.json", start="--dry-run")
        self.assertEqual((status, sent), (0, []), err)
        self.assertEqual(list(folder.iterdir()), [])

    def test_out_replaces_an_existing_file_and_leaves_no_temporary_file(self):
        folder = Path(self.folder) / "results"
        folder.mkdir()
        real = folder / "real.json"
        real.write_text("old", encoding="utf-8")
        link = folder / "order.json"
        link.symlink_to(real)
        status, _out, err, _sent = self._live_out(link)
        self.assertEqual(status, 0, err)
        self.assertTrue(link.is_symlink())
        self.assertEqual(len(json.loads(real.read_text(encoding="utf-8"))["ratings"]), 1)
        self.assertEqual(sorted(p.name for p in folder.iterdir()),
                         ["order.json", "order.json.journal.jsonl", "order.json.record.json", "real.json"])

    def test_out_may_still_name_a_device(self):
        status, out, err, sent = self._live_out("/dev/null")
        self.assertEqual((status, out, len(sent)), (0, "", 1), err)

    def test_failed_final_write_prints_the_order_and_says_why(self):
        for extra in ([], ["--mode", "fast"]):
            folder = Path(self.folder) / ("full%d" % len(extra))
            folder.mkdir()
            with mock.patch("os.replace", side_effect=OSError(28, "No space left on device")):
                status, out, err, sent = self._live_out(folder / "order.json", extra)
            self.assertEqual(status, 70)
            self.assertTrue(sent)
            self.assertIn("No space left on device", err)
            doc = json.loads(out)
            self.assertEqual(len(doc.get("order", doc)["ratings"]), len(sent))
            self.assertEqual([p.name for p in folder.iterdir()], ["order.json.journal.jsonl"])

    def test_the_order_is_printed_before_scoring_so_an_error_there_cannot_lose_it(self):
        rated = {"identity": self.judge, "category": 5}
        argv = ["--live", "--level", "10", "--judges", self.judge, "--text", self.text, "--prompt", self.prompt,
                "--score"]
        with mock.patch("aim.deploy.tools.live_judge.rate_one", return_value=rated) as called:
            real = live_judge.score_with_pack

            def score(order, pack_id):  # the check before the first call uses the scorer too, and passes
                if called.called:
                    raise RuntimeError("scoring")
                return real(order, pack_id)
            with mock.patch("aim.deploy.tools.live_judge.score_with_pack", side_effect=score):
                status, out, err = self._run(argv, env={"VENICE_API_KEY": FAKE_KEY})
            self.assertEqual((status, called.call_count), (70, 1), err)
            self.assertEqual(json.loads(out)["ratings"], [rated])
            status, out, err = self._run(argv, env={"VENICE_API_KEY": FAKE_KEY})
        self.assertEqual(status, 0, err)
        order, end = json.JSONDecoder().raw_decode(out)
        self.assertEqual(order["ratings"], [rated])
        self.assertTrue(json.loads(out[end:])["scored"])

    def test_key_is_redacted_on_failure(self):
        def boom(*a, **k):
            raise RuntimeError("bad " + FAKE_KEY)

        with mock.patch("aim.deploy.tools.live_judge.rate_one", side_effect=boom):
            status, out, err = self._run(["--live", "--level", "10", "--judges", self.judge, "--text", self.text,
                                          "--prompt", self.prompt],
                                         env={"VENICE_API_KEY": FAKE_KEY})
        self.assertEqual(status, 70)
        self.assertNotIn(FAKE_KEY, out + err)
