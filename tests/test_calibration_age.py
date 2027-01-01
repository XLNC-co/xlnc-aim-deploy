"""Offline tests of the stale-calibration notice. Fixed clocks only. No network."""
import os as _os_packs
import tempfile as _tempfile_packs
_AIM_PACKS_EMPTY = _tempfile_packs.mkdtemp(prefix="aim-packs-empty-")
import atexit as _atexit_packs
import shutil as _shutil_packs
_atexit_packs.register(_shutil_packs.rmtree, _AIM_PACKS_EMPTY, True)
_os_packs.environ["AIM_PACKS_DIR"] = _AIM_PACKS_EMPTY
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

TREE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TREE))

from aim.deploy import calibration_age as CA  # noqa: E402
from aim.deploy import seat_scoring as ss  # noqa: E402
from aim.deploy.tools import score_order  # noqa: E402
from aim_harbor.calibration_notice import write_sidecar  # noqa: E402
from aim_inspect.scorer import score_seat_order  # noqa: E402

DEFAULT = "cal_2027_01_b9offset_only_r5"
OLDER = "cal_2027_01_l8l12"
OCT25 = "rc-frozen-20261025-l8l12"
ORDER = TREE / "data" / "seat_orders" / "order_l10.json"
ENV = {"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1", "AIM_PACKS_DIR": _AIM_PACKS_EMPTY}

FROZEN = [
    "aim/deploy/cut_se.py",
    "aim/deploy/ladder.py",
    "aim/deploy/seat_data.py",
    "aim/deploy/cuts_source.py",
    "aim/deploy/sequential_test.py",
    "aim/deploy/severity.py",
    "aim/deploy/engine_loader.py",
    "aim/deploy/pool_picker.py",
    "aim/deploy/pool_pack.py",
    "aim/deploy/pool_wiring.py",
    "aim/deploy/pinned_engine/artifact.py",
    "aim/deploy/dual_mcpk.py",
    "aim_harbor/metric.py",
    "aim_harbor/aim_results.py",
    "tools/derive_rc_frozen_cut.py",
    "tools/certainty/reference_model.R",
    "harbor/LAYER_MANIFEST.json",
    "bin/aim-deploy",
    "aim/deploy/tools/pool_seating.py",
    "ui/aimui/seats.py",
]


def _utc(text):
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc)


def _cli(args, env=None):
    out = subprocess.run(
        [sys.executable, "-B", "-m", "aim.deploy.tools.score_order"] + args,
        cwd=str(TREE), capture_output=True, env=env or ENV,
    )
    return out.returncode, out.stdout.decode("utf-8"), out.stderr.decode("utf-8")


def _sha(path):
    return hashlib.sha256((TREE / path).read_bytes()).hexdigest()


class CalibrationAgeTests(unittest.TestCase):
    def tearDown(self):
        CA.set_now_override(None)

    def test_days_0_100_101(self):
        created = "2026-12-22"
        CA.set_now_override(_utc("2026-12-22T12:00:00"))
        day0 = CA.calibration_age(DEFAULT)
        self.assertEqual(day0["created"], created)
        self.assertEqual(day0["age_days"], 0)
        self.assertFalse(day0["stale"])
        self.assertIsNone(day0["notice"])
        CA.set_now_override(_utc("2027-04-01T12:00:00"))
        day100 = CA.calibration_age(DEFAULT)
        self.assertEqual(day100["age_days"], 100)
        self.assertFalse(day100["stale"])
        CA.set_now_override(_utc("2027-04-02T12:00:00"))
        day101 = CA.calibration_age(DEFAULT)
        self.assertEqual(day101["age_days"], 101)
        self.assertTrue(day101["stale"])
        self.assertIn("older than 100 days", day101["notice"])
        self.assertEqual(day101["threshold_days"], 100)
        self.assertEqual(
            set(day101),
            {"pack_id", "created", "age_days", "threshold_days", "stale", "notice"},
        )

    def test_default_explicit_local_and_historical_packs(self):
        CA.set_now_override(_utc("2026-12-28T12:00:00"))
        default = CA.calibration_age()
        self.assertEqual(default["pack_id"], DEFAULT)
        self.assertFalse(default["stale"])
        explicit = CA.calibration_age(OLDER)
        self.assertEqual(explicit["pack_id"], OLDER)
        self.assertEqual(explicit["created"], "2026-12-18")
        historical = CA.calibration_age(OCT25)
        self.assertEqual(historical["created"], "2026-10-25")
        self.assertEqual(historical["age_days"], 64)
        self.assertFalse(historical["stale"])

    def test_missing_date_is_age_unknown(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "MANIFEST.json").write_text('{"pack_id": "tmp-pack"}\n', encoding="utf-8")
            age = CA.calibration_age("tmp-pack", pack_dir=folder, now=_utc("2026-12-28T00:00:00"))
            self.assertIsNone(age["created"])
            self.assertIsNone(age["age_days"])
            self.assertFalse(age["stale"])
            self.assertIn("age unknown", age["notice"])
            self.assertTrue(CA.needs_attention(age))

    def test_resigned_old_pack_still_stale(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "MANIFEST.json").write_text(
                json.dumps({"pack_id": "old-pack", "created": "2026-10-25"}) + "\n",
                encoding="utf-8",
            )
            (folder / "SIGNATURE.json").write_text(
                json.dumps({"issued_at_utc": "2026-12-27T00:00:00Z"}) + "\n",
                encoding="utf-8",
            )
            age = CA.calibration_age("old-pack", pack_dir=folder, now=_utc("2027-04-15T00:00:00"))
            self.assertEqual(age["created"], "2026-10-25")
            self.assertTrue(age["stale"])

    def test_default_and_strict_exit_text_and_json(self):
        env_fresh = dict(ENV, AIM_CALIBRATION_NOW_UTC="2026-12-28T12:00:00Z")
        status, out, err = _cli(["--order", str(ORDER), "--format", "text"], env=env_fresh)
        self.assertEqual((status, err), (0, ""))
        self.assertIn("Location:", out)
        status, out, err = _cli(["--order", str(ORDER)], env=env_fresh)
        self.assertEqual(status, 0)
        doc = json.loads(out)
        self.assertEqual(list(doc), list(ss.RESULT_KEYS))
        env_stale = dict(ENV, AIM_CALIBRATION_NOW_UTC="2027-04-15T12:00:00Z")
        status, out, err = _cli(["--order", str(ORDER), "--format", "text"], env=env_stale)
        self.assertEqual(status, 0)
        self.assertIn("Notice: calibration pack", err)
        self.assertIn("Location:", out)
        status, out, err = _cli(["--order", str(ORDER), "--strict"], env=env_stale)
        self.assertEqual(status, 6)
        doc = json.loads(out)
        self.assertTrue(doc["scored"])
        self.assertIn("Notice: calibration pack", err)
        status, out, err = _cli(["--order", str(ORDER), "--strict"], env=env_fresh)
        self.assertEqual((status, err), (0, ""))

    def test_refusals_take_precedence_over_strict(self):
        env_stale = dict(ENV, AIM_CALIBRATION_NOW_UTC="2027-04-15T12:00:00Z")
        status, out, err = _cli(["--order", str(ORDER), "--strict", "--format", "xml"], env=env_stale)
        self.assertEqual(status, 64)
        bad = json.dumps({"schema": "aim.deploy.seat_order.v1", "level": 10, "ratings": []})
        proc = subprocess.run(
            [sys.executable, "-B", "-m", "aim.deploy.tools.score_order", "--order", "-", "--strict"],
            cwd=str(TREE), input=bad.encode("utf-8"), capture_output=True, env=env_stale,
        )
        self.assertEqual(proc.returncode, 3)
        self.assertFalse(json.loads(proc.stdout.decode("utf-8"))["scored"])

    def test_location_and_se_unchanged(self):
        CA.set_now_override(_utc("2027-04-15T12:00:00"))
        raw = ORDER.read_bytes()
        doc = ss.score_order_document(raw)
        status, out, err = _cli(
            ["--order", str(ORDER)],
            env=dict(ENV, AIM_CALIBRATION_NOW_UTC="2027-04-15T12:00:00Z"),
        )
        got = json.loads(out)
        self.assertEqual(got["location"], doc["location"])
        self.assertEqual(got["se"], doc["se"])
        self.assertEqual(got["block_lines"], doc["block_lines"])
        self.assertIn("COMMUNITY / UNSIGNED", "\n".join(got["block_lines"]))
        self.assertEqual(status, 0)
        self.assertIn("Notice:", err)

    def test_mcp_inspect_and_harbor_wrapper(self):
        from aim.deploy import mcp
        CA.set_now_override(_utc("2027-04-15T12:00:00"))
        order = json.loads(ORDER.read_text(encoding="utf-8"))
        reply = mcp.handle_rpc({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "aim_score_order", "arguments": {"order": order}},
        })
        payload = json.loads(reply["result"]["content"][0]["text"])
        self.assertIn("calibration_age", payload)
        self.assertTrue(payload["calibration_age"]["stale"])
        self.assertEqual(sorted(payload["result"]), sorted(ss.RESULT_KEYS))
        texts = [item["text"] for item in reply["result"]["content"]]
        self.assertTrue(any("Notice: calibration pack" in text for text in texts))
        score = score_seat_order(order)
        self.assertIn("calibration_age", score.metadata)
        self.assertEqual(score.value["location"], payload["location"])
        self.assertEqual(score.value["se"], payload["se"])
        with tempfile.TemporaryDirectory() as tmp:
            result_path = Path(tmp) / "result.json"
            out_path = Path(tmp) / "calibration_age.json"
            result_path.write_text(json.dumps(payload["result"]), encoding="utf-8")
            sidecar = write_sidecar(result_path, out_path)
            self.assertEqual(sidecar["location"], payload["result"]["location"])
            self.assertEqual(sidecar["se"], payload["result"]["se"])
            self.assertTrue(sidecar["calibration_age"]["stale"])
            saved = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["calibration_age"]["pack_id"], DEFAULT)

    def test_ui_field_and_banner_source(self):
        server = (TREE / "ui" / "aimui" / "server.py").read_text(encoding="utf-8")
        seats_js = (TREE / "ui" / "static" / "seats.js").read_text(encoding="utf-8")
        app_js = (TREE / "ui" / "static" / "app.js").read_text(encoding="utf-8")
        html = (TREE / "ui" / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn('doc["calibration_age"] = age', server)
        self.assertIn("calibration-age-notice", seats_js)
        self.assertIn("calibration-age-notice", app_js)
        self.assertIn("seatCalibrationNotice", html)
        self.assertIn("Advanced: Score existing ratings", html)

    def test_frozen_hashes_match_main(self):
        # Fixed baseline. Later commits to main must not change any frozen file.
        base = "351b2847086178a57343b93e4de530abfeac5434"
        # One approved change: ui/aimui/seats.py in 91dc05e7 passes AIM_PACKS_DIR to the scorer.
        seats_sha256 = "67a41fe27433321fa9fe8ee2a96d0efd78144396733abba916ae3623abef78e9"
        for rel in FROZEN:
            shown = subprocess.run(
                ["git", "show", base + ":" + rel], cwd=str(TREE), capture_output=True, check=True,
            ).stdout
            expected = hashlib.sha256(shown).hexdigest()
            if rel == "ui/aimui/seats.py":
                expected = seats_sha256
            self.assertEqual(expected, _sha(rel), rel)
        for folder in ("aim/deploy/pinned_engine", "ui/severity_table", "data", "packs"):
            for path in sorted((TREE / folder).rglob("*")):
                if path.is_file():
                    rel = str(path.relative_to(TREE))
                    shown = subprocess.run(
                        ["git", "show", base + ":" + rel], cwd=str(TREE), capture_output=True, check=True,
                    ).stdout
                    expected = hashlib.sha256(shown).hexdigest()
                    if rel == "data/mhc_active_cat_v1.json":
                        # scope_boundary wording changed per owner ruling Jan 2, 2027; item parameters unchanged.
                        expected = "04a18b78cbbe1ce9c5b7f5328ad572d6bb7e257a8ad0358dac649d47ebe5a3fb"
                    self.assertEqual(expected, hashlib.sha256(path.read_bytes()).hexdigest(), rel)

    def test_help_exits_zero(self):
        status, out, err = score_order.main(["--help"]), None, None
        self.assertEqual(status, 0)


if __name__ == "__main__":
    unittest.main()
