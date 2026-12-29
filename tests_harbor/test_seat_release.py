"""The seat path of the add-on: the seat child, the seat block, the seat verifier, the seat metric and the seat summary.

Every number comes from the release's seat scorer (aim.deploy.seat_scoring), run in a .venv child process. The ratings
are the FAKE SEAT JUDGES (test data). No Docker, no network, no key, $0.

Run: .venv/bin/python -B -m pytest -q -p no:cacheprovider tests_harbor/test_seat_release.py
"""
from __future__ import annotations

import ast
import copy
import dataclasses
import hashlib
import importlib.machinery
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from aim.deploy import seat_data as sd
from aim.deploy import seat_scoring as ss
from aim_harbor import aim_results, metric, paths, seat_metric, summary
from aim_harbor import contract as C
from aim_harbor import release_score as RS
from aim_harbor import seat_results as SR
from aim_harbor import seat_score as SS
from aim_harbor.ui import backend

REPO = paths.REPO_ROOT
FIX = REPO / "harbor" / "datasets" / "aim-panel-fixture"
SEAT_CONFIG = REPO / "harbor" / "job_configs" / "aim_seat_panel.yaml"
NEW_SEAT_FILES = ("aim_harbor/seat_child.py", "aim_harbor/seat_score.py", "aim_harbor/seat_results.py",
                  "aim_harbor/seat_verifier.py", "aim_harbor/seat_metric.py", "harbor/job_configs/aim_seat_panel.yaml",
                  "harbor/datasets/aim-panel-fixture/_judges/build_fake_seat_judges.py",
                  "harbor/datasets/aim-panel-fixture/_judges/fake_seats/FAKE_SEAT_JUDGES.json",
                  "harbor/datasets/aim-panel-fixture/_judges/fake_seats/README.md")
NEW_SEAT_MODULES = [f for f in NEW_SEAT_FILES if f.endswith(".py")]
# The recorded seat example is recorded output of the base: it is not searched for base sentences or pins.
RECORDED_SEAT = REPO / "aim_harbor" / "ui" / "recorded" / "recorded_seat_examples.json"
SEAT_COUNTS_LINE = "seat results: 3 of 3 trials scored, 0 errored. Location and range only; no pass rate."
REGRADE_REFUSED_LINE = "regrade refused: a seat job has no reward to regrade."
SIX = ("pass_at_1", "reward", "rewards", "aim", "level", "measure")
RELEASE_1_ONLY = ("gates", "level_status_word", "label_lines")
AIM_RESULTS_SHA256 = "aeb2869ba4a8768063c4cca2347e00e436a9f10a270f89064a3c34b9097f1530"
METRIC_SHA256 = "7693e18938d30c6d275712748f498d3120feb2ed017c09556455e41bf1c286f4"
TOL = 1e-9
EXACT = ("block_lines", "refusal", "warnings")
BY_KIND = {"order": C.AimGateFailed, "no_estimate": C.AimNoEstimate, "data": C.AimPreflightError,
           "environment": C.AimPreflightError, "internal": C.AimUnexpectedError}


def text_of(task: str) -> bytes:
    return (FIX / task / "solution" / "work_product.txt").read_bytes()


def example_order(level: int) -> str:
    return (REPO / "data" / "seat_orders" / f"order_l{level}.json").read_text(encoding="utf-8")


def replay() -> dict:
    return json.loads((REPO / "tests" / "seat_replay.json").read_text(encoding="utf-8"))


def pair(name: str) -> dict:
    (p,) = [p for p in replay()["pairs"] if p["name"] == name]
    return p


def same(got, want, where=()):
    """Floats within 1e-9 at any depth, everything else exactly."""
    if isinstance(want, bool) or want is None or isinstance(want, str):
        assert got == want, where
    elif isinstance(want, float):
        assert isinstance(got, float) and abs(got - want) <= TOL, where
    elif isinstance(want, int):
        assert (type(got), got) == (int, want), where
    elif isinstance(want, list):
        assert isinstance(got, list) and len(got) == len(want), where
        for i, (g, w) in enumerate(zip(got, want)):
            same(g, w, where + (i,))
    else:
        assert list(got) == list(want), where
        for k in want:
            same(got[k], want[k], where + (k,))


def compare(doc: dict, stored: dict, name: str) -> None:
    assert sorted(doc) == sorted(ss.RESULT_KEYS), name
    for k in EXACT:
        assert doc[k] == stored[k], (name, k)
    same(json.loads(ss.dumps_document(doc)), stored, (name,))


def keys_at_any_depth(value):
    if isinstance(value, dict):
        for k, v in value.items():
            yield k
            yield from keys_at_any_depth(v)
    elif isinstance(value, list):
        for v in value:
            yield from keys_at_any_depth(v)


def base_message(level, ratings) -> str:
    """The refusal message the base gives for the order the add-on builds from these fixture ratings."""
    doc = ss.score_order_document(json.dumps({"schema": ss.ORDER_SCHEMA, "level": level, "ratings": ratings}))
    assert doc["scored"] is False
    return doc["refusal"]["message"]


def pinned_classes() -> set:
    """The error classes the seat job config pins to has_valid_reward false."""
    pat = re.compile(r"^  (\w+): \{should_retry: false, should_grade: false, has_valid_reward: false\}$")
    return {m.group(1) for m in map(pat.match, SEAT_CONFIG.read_text(encoding="utf-8").splitlines()) if m}


def load_cli():
    loader = importlib.machinery.SourceFileLoader("aim_deploy_cli", str(REPO / "bin" / "aim-deploy"))
    spec = importlib.util.spec_from_loader("aim_deploy_cli", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def run_cli(*args, work: Path):
    env = {"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1", "AIM_DEPLOY_NO_REEXEC": "1",
           "AIM_HARBOR_WORK": str(work)}
    return subprocess.run([str(REPO / ".venv" / "bin" / "python"), "-B", str(REPO / "bin" / "aim-deploy"), *args],
                          cwd=str(REPO), env=env, capture_output=True, text=True, timeout=300)


# ------------------------------------------------------------------------------------------------ the verifier in Harbor
SEAT_VERIFY = r"""
import asyncio, json, sys
from types import SimpleNamespace
from pathlib import Path
from aim_harbor.seat_verifier import AimSeatVerifier
from aim_harbor import contract as C
out = []
for a in json.loads(sys.argv[1]):
    t = Path(a["trial"])
    tp = SimpleNamespace(trial_dir=t, artifacts_dir=t / "artifacts", verifier_dir=t / "verifier")
    try:
        v = AimSeatVerifier(task=SimpleNamespace(name=a["task"]), trial_paths=tp, environment=None, **a["kwargs"])
        out.append({"rewards": asyncio.run(v.verify()).rewards})
    except C.AimError as e:
        out.append({"error": type(e).__name__, "message": str(e)})
print(json.dumps(out))
"""


def make_trial(root: Path, name: str, text: bytes) -> Path:
    t = root / name
    (t / "artifacts" / "app").mkdir(parents=True)
    (t / "artifacts" / "app" / "work_product.txt").write_bytes(text)
    (t / "config.json").write_text(json.dumps({"source_trial": None}))
    return t


def write_seat_fixture(d: Path, text: bytes, levels: dict) -> Path:
    d.mkdir(parents=True, exist_ok=True)
    doc = {"schema": SS.FAKE_SEAT_SCHEMA, "label": SS.FAKE_SEAT_LABEL, "data_label": "FAKE",
           "fixtures": {C.fixture_id_for_text(text): {"task": "t", "levels": levels}}}
    (d / SS.FAKE_SEAT_JUDGES_FILE).write_text(json.dumps(doc))
    return d


def harbor_cases(cases: list) -> tuple:
    """Run the real AimSeatVerifier inside Harbor's own venv (.venv-harbor: no numpy), as Harbor would."""
    py = paths.harbor_python()
    if not py.exists():
        pytest.skip(".venv-harbor missing: install Harbor's venv as harbor/MODULE.md (Install) says")
    r = subprocess.run([str(py), "-B", "-c", SEAT_VERIFY, json.dumps(cases)], env=paths.harbor_env(), cwd=str(REPO),
                       capture_output=True, text=True, timeout=900)
    assert r.returncode == 0, r.stderr[-2000:]
    return json.loads(r.stdout.strip().splitlines()[-1]), r.stderr


@pytest.fixture(scope="module")
def harbor_run(tmp_path_factory):
    """Every verifier case of this module in one Harbor process: name -> (case, outcome, trial folder)."""
    root = tmp_path_factory.mktemp("seat_verifier")
    odd = b"a text that only the test fixtures of this module hold ratings for\n"
    cases = {}

    def add(name, task, text, kwargs):
        cases[name] = {"trial": str(make_trial(root, name, text)), "task": task, "kwargs": kwargs}

    for task in ("aim-panel-a", "aim-panel-b"):
        add(f"scored-{task}", task, text_of(task), {"level": 10})
    for level in sd.LEVELS:
        add(f"level-{level}", "aim-panel-a", text_of("aim-panel-a"), {"level": level})
    for i, bad in enumerate((None, 7, 13, "10", True, 10.25)):
        add(f"badlevel-{i}", "aim-panel-a", text_of("aim-panel-a"), {"level": bad})
    add("waypoint", "aim-panel-a", text_of("aim-panel-a"), {"level": 10, "waypoint": "L10"})
    add("severities", "aim-panel-a", text_of("aim-panel-a"), {"level": 10, "severities": "published_table_r3"})
    add("base-kwargs", "aim-panel-a", text_of("aim-panel-a"), {"level": 10, "step_name": None, "include_logs": None})
    add("cal-right", "aim-panel-a", text_of("aim-panel-a"),
        {"level": 10, "expected_calibration_version": sd.load_seat_data().calibration_version})
    add("cal-wrong", "aim-panel-a", text_of("aim-panel-a"), {"level": 10, "expected_calibration_version": "other"})
    refusals = {}
    for name in ("rating_with_another_level", "seat_se_missing_l10", "all_lowest", "out_of_grid"):
        order = json.loads(pair(name)["order_text"])
        fx = write_seat_fixture(root / f"fx-{name}", odd, {json.dumps(order["level"]): order["ratings"]})
        refusals[name] = (order["level"], order["ratings"])
        add(f"refused-{name}", "t", odd, {"level": order["level"], "fixtures_dir": str(fx)})
    for name, ratings in (("not_an_object", [5]), ("identity_not_a_string", [{"identity": 5, "category": 4}]),
                          ("ratings_not_a_list", {"identity": "x", "category": 4})):
        fx = write_seat_fixture(root / f"fx-{name}", odd, {"10": ratings})
        refusals[name] = (10, ratings)
        add(f"refused-{name}", "t", odd, {"level": 10, "fixtures_dir": str(fx)})
    add("nofixture", "t", odd, {"level": 10})
    names = list(cases)
    outcomes, stderr = harbor_cases([cases[n] for n in names])
    return {"out": dict(zip(names, outcomes)), "trial": {n: Path(cases[n]["trial"]) for n in names},
            "refusals": refusals, "stderr": stderr}


def read_block(trial: Path) -> dict:
    block = json.loads((trial / "verifier" / SS.SEAT_BLOCK_FILE).read_text())
    SS.validate_seat_block(block)
    return block


# ------------------------------------------------------------------------------------------------ the child
def test_child_result_equals_the_base_function():
    for level in sd.LEVELS:
        text = example_order(level)
        want = json.loads(ss.dumps_document(ss.score_order_document(text)))
        compare(SS.run_seat(text), want, f"L{level}")


def test_child_does_not_call_the_release_1_entry():
    src = (REPO / "aim_harbor" / "seat_child.py").read_text(encoding="utf-8")
    assert "estimate_theta_with_caller_severities(" not in src and "release_lambda(" not in src
    tree = ast.parse(src)
    called = {getattr(n.func, "attr", getattr(n.func, "id", None)) for n in ast.walk(tree) if isinstance(n, ast.Call)}
    assert {"score_order_document", "dumps_document", "exit_status_of"} <= called
    assert not called & {"estimate_theta_with_caller_severities", "release_lambda", "run_release", "score_text",
                         "score_work_product", "check_order_document"}
    modules = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | {
        a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    assert {m for m in modules if m and m.startswith("aim")} <= {"aim.deploy", "aim.deploy.pack_select", "aim.deploy.seat_data"}, modules
    assert "aim.deploy" in {m for m in modules if m and m.startswith("aim")}


def test_seat_child_environment_carries_no_key(monkeypatch):
    for name in (C.JUDGE_KEY_ENV, "SOME_SERVICE_TOKEN", "SOME_SERVICE_SECRET", "SOME_SERVICE_PASSWORD"):
        monkeypatch.setenv(name, "test-value")
    seen = {}

    def fake_run(argv, **kw):
        seen.update(argv=argv, env=kw.get("env"))
        raise OSError("not started in this test")

    monkeypatch.setattr(SS.subprocess, "run", fake_run)
    with pytest.raises(C.AimResultInvalid):
        SS.run_seat("{}")
    env = seen["env"]
    assert isinstance(env, dict)
    assert set(RS._child_env()) <= set(env)
    assert not [k for k in env if k.endswith(("_KEY", "_TOKEN", "_SECRET", "_PASSWORD"))]
    assert set(env) <= {"PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "PYTHONPATH", "PYTHONDONTWRITEBYTECODE", "AIM_PACKS_DIR"}
    assert seen["argv"][1:] == ["-B", "-m", "aim_harbor.seat_child"]


# ------------------------------------------------------------------------------------------------ the seat block
def test_seat_block_keys_and_no_level_no_reward():
    scored = SS.seat_block(SS.run_seat(example_order(10)), row_key="k")
    refused = SS.seat_block(SS.run_seat(pair("category_9")["order_text"]), row_key=None)
    for block in (scored, refused):
        assert set(block) == set(SS.SEAT_BLOCK_KEYS) and len(block) == 5
        found = set(keys_at_any_depth(block))
        assert not found & set(SIX) and not found & set(RELEASE_1_ONLY), found & set(SIX + RELEASE_1_ONLY)
        assert block["calibration_version"] == block["result"]["calibration_version"]
    assert scored["error"] is None and scored["result"]["scored"] is True
    assert refused["error"] == refused["result"]["refusal"]["message"] and refused["result"]["scored"] is False
    bad = dict(scored, error="x")
    with pytest.raises(C.AimResultInvalid, match="SEAT_BLOCK_INVALID"):
        SS.validate_seat_block(bad)
    with pytest.raises(C.AimResultInvalid, match="SEAT_BLOCK_INVALID"):
        SS.validate_seat_block(dict(scored, level=10))


def test_seat_block_stores_the_base_result_unchanged():
    for level in sd.LEVELS:
        text = example_order(level)
        doc = ss.score_order_document(text)
        r = subprocess.run([str(RS.release_python()), "-B", "-m", "aim_harbor.seat_child"], input=text.encode("utf-8"),
                           capture_output=True, cwd=str(REPO), env=RS._child_env(), timeout=300)
        assert r.stdout == ss.dumps_document(doc).encode("utf-8"), level
        assert r.returncode == ss.exit_status_of(doc)
        block = SS.seat_block(SS.run_seat(text), row_key=None)
        assert list(block["result"]) == list(json.loads(ss.dumps_document(doc)))
        compare(block["result"], json.loads(ss.dumps_document(doc)), f"L{level}")


def test_replay_pairs_through_the_child():
    pairs = replay()["pairs"]
    assert len(pairs) == 26
    for p in pairs:
        compare(SS.run_seat(p["order_text"]), p["result"], p["name"])
    assert sum(1 for p in pairs if p["result"]["scored"]) == 8
    assert {"repeated_level_key", "not_json"} <= {p["name"] for p in pairs}


def test_refusal_kind_maps_to_an_error_class(monkeypatch):
    refused = pair("category_9")["result"]
    message = refused["refusal"]["message"]
    for kind in tuple(sd.KINDS) + ("a_kind_the_add_on_does_not_know",):
        doc = copy.deepcopy(refused)
        doc["refusal"]["kind"] = kind
        e = SS.error_for(doc)
        assert type(e) is BY_KIND.get(kind, C.AimUnexpectedError), kind
        assert str(e) == message and isinstance(e, C.AimError)
    assert set(sd.KINDS) == set(BY_KIND)
    assert type(SS.error_for(None)) is C.AimResultInvalid
    assert type(SS.error_for(pair("example_l10")["result"])) is C.AimResultInvalid
    monkeypatch.setenv(RS.RELEASE_PYTHON_ENV, "/usr/bin/false")
    with pytest.raises(C.AimResultInvalid, match="SEAT_NO_DOCUMENT"):
        SS.run_seat(example_order(10))
    # Output that is not one whole result document, or a document with another exit status, is no document either.
    whole = ss.dumps_document(ss.score_order_document(example_order(10))).encode("utf-8")
    part = json.dumps({k: v for k, v in json.loads(whole).items() if k != "warnings"}).encode("utf-8")
    for out, status in ((b'{"scored": true}', 0), (b"[1]", 0), (part, 0), (whole, 1)):
        monkeypatch.setattr(SS.subprocess, "run", lambda argv, _o=out, _s=status, **kw: subprocess.CompletedProcess(
            argv, _s, _o, b""))
        with pytest.raises(C.AimResultInvalid, match="SEAT_NO_DOCUMENT"):
            SS.run_seat(example_order(10))
    monkeypatch.setattr(SS.subprocess, "run", lambda argv, **kw: subprocess.CompletedProcess(argv, 0, whole, b""))
    assert SS.run_seat(example_order(10)) == json.loads(whole)


# ------------------------------------------------------------------------------------------------ no copy of the base
def _text_files(*tops):
    for top in tops:
        for p in sorted((REPO / top).rglob("*")) if (REPO / top).is_dir() else [REPO / top]:
            if not p.is_file() or p == RECORDED_SEAT or "__pycache__" in p.parts:
                continue
            try:
                yield p, p.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue


def _digest(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def test_add_on_holds_no_copy_of_a_base_sentence():
    from aim.deploy.severity import RESULT_LABEL
    targets = set()
    for level in sd.LEVELS:
        targets.update(_digest(line) for line in ss.score_order_document(example_order(level))["block_lines"])
    # The first block line is the release's trial label, which the release 1 add-on already holds (contract.TRIAL_LABEL).
    assert C.TRIAL_LABEL == RESULT_LABEL
    targets.discard(_digest(RESULT_LABEL))
    targets.update(_digest(p["result"]["refusal"]["message"]) for p in replay()["pairs"] if not p["result"]["scored"])
    ids = (ss.ORDER_SCHEMA, ss.RESULT_SCHEMA, ss.CHECK_SCHEMA, sd.CALIBRATION_PREFIX)
    targets.update(_digest(s) for s in ids)
    hits, n = [], 0
    for p, text in _text_files("aim_harbor", "harbor", "bin"):
        units = set()
        for line in text.splitlines():
            units.update({line, line.strip(), line.strip().lstrip("#-*> ").strip()})
        units.update(re.findall(r'"([^"\n]*)"', text))
        units.update(re.findall(r"'([^'\n]*)'", text))
        n += 1
        hits += [p.relative_to(REPO).as_posix() for u in units if _digest(u) in targets]
        hits += [p.relative_to(REPO).as_posix() for s in ids if s in text]
    assert n > 50 and not hits, sorted(set(hits))


def test_no_caller_holds_a_literal_of_a_base_pin():
    pins = (sd.TABLE_SHA256, sd.STEP_FILE_SHA256)
    assert all(len(p) == 64 for p in pins)
    for rel in NEW_SEAT_FILES:
        text = (REPO / rel).read_text(encoding="utf-8").lower()
        for pin in pins:
            assert pin.lower() not in text and pin.lower()[:16] not in text, rel


def test_seat_callers_do_not_use_the_release_1_entry():
    barred_calls = {"estimate_theta_with_caller_severities", "release_lambda", "run_release", "score_work_product",
                    "waypoint_reward", "score_text", "caller_severity"}
    for rel in NEW_SEAT_MODULES:
        src = (REPO / rel).read_text(encoding="utf-8")
        assert "estimate_theta_with_caller_severities" not in src and "release_lambda(" not in src, rel
        tree = ast.parse(src)
        calls = {getattr(n.func, "attr", getattr(n.func, "id", None)) for n in ast.walk(tree) if isinstance(n, ast.Call)}
        assert not calls & barred_calls, (rel, calls & barred_calls)
        imported = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        assert not imported & {"aim.deploy.severity", "aim_harbor.release_child", "aim_harbor.aim_results"}, rel


def test_caller_section_points_to_an_existing_heading():
    lines = (REPO / "README.md").read_text(encoding="utf-8").splitlines()
    named = {m for line in lines for m in re.findall(r'see "([^"]*Harbor[^"]*)"', line)}
    assert named, "no line of the README points to a Harbor section"
    for heading in named:
        assert "## " + heading in lines, heading


# ------------------------------------------------------------------------------------------------ the seat verifier
def test_rewards_are_only_the_seat_scored_flag(harbor_run):
    for task in ("aim-panel-a", "aim-panel-b"):
        got = harbor_run["out"][f"scored-{task}"]
        assert got == {"rewards": SR.SEAT_REWARDS} and SR.SEAT_REWARDS == {"aim_seat_scored": 1}
        block = read_block(harbor_run["trial"][f"scored-{task}"])
        assert block["error"] is None and block["result"]["scored"] is True
        assert block["result"] == json.loads(ss.dumps_document(ss.score_order_document(
            SS.fake_seat_order(text_of(task), 10))))
    assert "aim_scored" not in json.dumps(harbor_run["out"]) and '"reward"' not in json.dumps(harbor_run["out"])


def test_waypoint_kwarg_is_refused(harbor_run):
    got = harbor_run["out"]["waypoint"]
    assert got["error"] == "AimPreflightError" and got["message"].startswith("SEAT_WAYPOINT_REFUSED")
    assert not (harbor_run["trial"]["waypoint"] / "verifier" / SS.SEAT_BLOCK_FILE).exists()
    got = harbor_run["out"]["severities"]
    assert got == {"error": "AimPreflightError", "message": "severities"}
    assert not (harbor_run["trial"]["severities"] / "verifier" / SS.SEAT_BLOCK_FILE).exists()
    assert harbor_run["out"]["base-kwargs"] == {"rewards": SR.SEAT_REWARDS}


def test_level_is_required_and_8_to_12(harbor_run):
    assert list(sd.LEVELS) == list(range(8, 13))
    for level in sd.LEVELS:
        assert harbor_run["out"][f"level-{level}"] == {"rewards": SR.SEAT_REWARDS}, level
        assert read_block(harbor_run["trial"][f"level-{level}"])["result"]["level_named_by_caller"] == level
    for i in range(6):
        got = harbor_run["out"][f"badlevel-{i}"]
        assert got["error"] == "AimPreflightError" and got["message"].startswith("SEAT_LEVEL_REQUIRED"), got
        assert not (harbor_run["trial"][f"badlevel-{i}"] / "verifier" / SS.SEAT_BLOCK_FILE).exists()


def test_refusals_become_errors_never_zero(harbor_run):
    pinned = pinned_classes()
    for name, (level, ratings) in harbor_run["refusals"].items():
        got = harbor_run["out"][f"refused-{name}"]
        assert "rewards" not in got, name
        want = C.AimNoEstimate if name in ("all_lowest", "out_of_grid") else C.AimGateFailed
        assert got["error"] == want.__name__ and got["error"] in pinned, (name, got)
        assert got["message"] == base_message(level, ratings), name
        assert read_block(harbor_run["trial"][f"refused-{name}"])["error"] == got["message"]
    got = harbor_run["out"]["nofixture"]
    assert got["error"] == "AimJudgeError" and got["message"].startswith("FAKE_SEAT_FIXTURE_UNKNOWN")
    assert got["error"] in pinned
    assert "Traceback" not in harbor_run["stderr"]
    assert {"AimGateFailed", "AimNoEstimate", "AimPreflightError", "AimUnexpectedError", "AimResultInvalid",
            "AimJudgeError", "AimEmptyArtifact"} <= pinned


def test_shipped_seat_config_sets_no_expected_calibration_version(harbor_run):
    text = SEAT_CONFIG.read_text(encoding="utf-8")
    assert "expected_calibration_version" not in text and sd.CALIBRATION_PREFIX not in text
    assert "import_path: aim_harbor.seat_verifier:AimSeatVerifier" in text and "waypoint" not in text
    assert re.search(r"^    level: 10$", text, re.M) and "script_path: aim_harbor/seat_metric.py" in text
    assert harbor_run["out"]["cal-right"] == {"rewards": SR.SEAT_REWARDS}
    wrong = harbor_run["out"]["cal-wrong"]
    assert wrong["error"] == "AimPreflightError" and wrong["message"].startswith("SEAT_CALIBRATION_MISMATCH")
    panel = (REPO / "harbor" / "job_configs" / "aim_panel.yaml").read_text(encoding="utf-8")
    policy = [ln for ln in panel.splitlines() if "should_retry" in ln]
    assert policy and policy == [ln for ln in text.splitlines() if "should_retry" in ln]


# ------------------------------------------------------------------------------------------------ calibration versions
def test_seat_calibration_version_prefix_and_inputs(monkeypatch):
    data = sd.load_seat_data()
    version = SS.seat_calibration_version()
    assert version == data.calibration_version
    assert version == sd.calibration_version_2(data.pack_id, data.manifest_sha256)
    assert version.startswith(sd.CALIBRATION_PREFIX_2)
    assert data.pack_id in version and data.manifest_sha256[:16] in version
    other_manifest = sd.calibration_version_2(data.pack_id, "0" * 64)
    other_pack = sd.calibration_version_2("other-pack", data.manifest_sha256)
    assert len({version, other_manifest, other_pack}) == 3
    l8 = sd.load_seat_data(pack_id="cal_2027_01_l8l12")
    assert l8.calibration_version.startswith(sd.CALIBRATION_PREFIX)
    assert l8.calibration_version == sd.calibration_version(
        l8.step_values_sha256, l8.table_sha256, step_file=l8.step_file, table_file=l8.table_file)
    monkeypatch.setattr(sd, "load_seat_data",
                        lambda *a, **k: dataclasses.replace(data, calibration_version=other_manifest))
    assert SS.seat_calibration_version() == other_manifest


def test_release_1_calibration_version_unchanged():
    s = hashlib.sha256((REPO / "data" / "step_values_oct25.json").read_bytes()).hexdigest()
    c = hashlib.sha256((REPO / "data" / "cut_se_cert_r2.json").read_bytes()).hexdigest()
    assert RS.calibration_version() == f"aim-deploy-r1:step_values_oct25.json@{s[:16]}+cut_se_cert_r2.json@{c[:16]}"
    assert not RS.calibration_version().startswith(sd.CALIBRATION_PREFIX)


def test_fake_seat_fixture_uses_seatable_identities_only(tmp_path):
    spec = importlib.util.spec_from_file_location("seat_checks_by_path", REPO / "tests" / "seat_checks.py")
    checks = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(checks)
    doc = json.loads((SS.FAKE_SEAT_JUDGES_DIR / SS.FAKE_SEAT_JUDGES_FILE).read_text(encoding="utf-8"))
    assert doc["schema"] == SS.FAKE_SEAT_SCHEMA and doc["label"] == SS.FAKE_SEAT_LABEL and doc["data_label"] == "FAKE"
    data = sd.load_seat_data()
    tasks = set()
    for fid, fx in doc["fixtures"].items():
        assert fid == C.fixture_id_for_text(text_of(fx["task"]))
        tasks.add(fx["task"])
        assert set(fx["levels"]) == {json.dumps(level) for level in sd.LEVELS}
        for key, ratings in fx["levels"].items():
            for r in ratings:
                assert set(r) == {"identity", "category"}
                seat = data.seats.get((r["identity"], int(key)))
                assert seat is not None and seat.severity_se is not None, (r["identity"], key)
                assert checks.barred_word_hits(r["identity"]) == []
                assert not summary.forbidden_words(r["identity"])
    assert tasks == {"aim-panel-a", "aim-panel-b", "aim-panel-gatefail"}
    readme = (SS.FAKE_SEAT_JUDGES_DIR / "README.md").read_text(encoding="utf-8")
    assert ("FAKE SEAT JUDGES. The ratings in this folder are test data. They are not ratings of any text by any "
            "judge. The identity strings are real seat identities so that the seat scorer can be exercised.") in readme
    assert (FIX / "_judges" / "fake").is_dir()
    assert SS.FAKE_SEAT_LABEL == "FAKE SEAT JUDGES. test-only fixture"
    # A copy of the fixture file with its label spoiled is refused, never read as ratings; the copy as it is reads.
    for label, kept in ((doc["label"], True), (doc["label"].replace("test-only", "test"), False)):
        spoiled = tmp_path / ("kept" if kept else "spoiled")
        spoiled.mkdir()
        (spoiled / SS.FAKE_SEAT_JUDGES_FILE).write_text(json.dumps(dict(doc, label=label)), encoding="utf-8")
        if kept:
            assert json.loads(SS.fake_seat_order(text_of("aim-panel-a"), 10, spoiled))["ratings"]
        else:
            with pytest.raises(C.AimJudgeError, match="^FAKE_SEAT_JUDGES_SCHEMA: "):
                SS.fake_seat_order(text_of("aim-panel-a"), 10, spoiled)
    for rel in ("harbor/MODULE.md", "README.md"):
        assert ("The release 1 verifier (`AimVerifier`) does not score with them. The seat verifier "
                "(`AimSeatVerifier`) scores with the seatable ones that have a seat standard error, and it reports a "
                "location and a range only.") in (REPO / rel).read_text(encoding="utf-8"), rel
    text = " ".join((REPO / "README.md").read_text(encoding="utf-8").split())
    for sentence in (
            "The release 1 judge-panel job configs (`aim_panel.yaml` and `aim_panel_regrade.yaml`) say `severities: "
            "published_table_r3` and use the task's waypoint as the level; any other level, or a judge with no row, is "
            "refused with NO_PUBLISHED_SEVERITY, never defaulted.",
            "The scorer holds its level claims (`aim/deploy/ladder.py`), so a release 1 judge-panel task's reward is "
            "whether the level band of the measure is at or above the chosen level, every gate shows NOT REPORTED, and "
            "the standard error shown is the scorer's plain one, not the stopping test's (`data/README.md`).",
            "Such a task's Harbor reward is only that pass flag; the measure, standard error and level are in the "
            "trial's `verifier/aim_block.json`.",
            "A seat job (`harbor/job_configs/aim_seat_panel.yaml`) has no waypoint and no pass flag: each trial "
            "reports a location and a range, and its only reward value, `aim_seat_scored`, marks a scored trial; it is "
            "not a pass (see `harbor/MODULE.md`)."):
        assert text.count(sentence) == 1, sentence
    for old in (
            "The shipped job configs say `severities: published_table_r3` and use the task's waypoint as the level; "
            "any other level, or a judge with no row, is refused with NO_PUBLISHED_SEVERITY, never defaulted.",
            "The scorer holds its level claims (`aim/deploy/ladder.py`), so a task's reward is whether the level band "
            "of the measure is at or above the chosen level, every gate shows NOT REPORTED, and the standard error "
            "shown is the scorer's plain one, not the stopping test's (`data/README.md`).",
            "A task's Harbor reward is only that pass flag;"):
        assert old not in text, old


# ------------------------------------------------------------------------------------------------ metrics
def test_seat_metric_counts_and_has_no_pass_rate(tmp_path):
    rows = [{"aim_seat_scored": 1}, {"aim_seat_scored": 1}, {"aim_seat_scored": True}, None, {},
            {"aim_seat_scored": 1, "reward": 1}]
    got = seat_metric.aggregate(rows)
    assert got == {"n_received": 6, "n_seat_scored": 2, "n_not_scored": 4}
    src = tmp_path / "rewards.jsonl"
    src.write_text("\n".join(json.dumps(r) for r in rows) + "\nnot json\n")
    out = tmp_path / "metric.json"
    assert seat_metric.main(["-i", str(src), "-o", str(out)]) == 0
    written = json.loads(out.read_text())
    assert written == {"n_received": 7, "n_seat_scored": 2, "n_not_scored": 5}
    assert not [k for k in written if "pass" in k or "rate" in k or "mean" in k]
    assert ("A job that uses `aim_harbor.seat_verifier:AimSeatVerifier` scores each trial's fixture ratings with the "
            "Cal-2027.01 seats at the level the job config names. It writes `seat_block.json`, which holds the seat "
            "scorer's result document unchanged: the location, the standard error, the range and the label lines. It "
            "writes no pass or fail reward and no level. Its only reward value, `aim_seat_scored`, marks a scored "
            "trial; it is not a pass, and a mean of it is not a pass rate. A refusal by the scorer ends the trial as an "
            "error, never as a number. The release 1 verifier and its waypoint reward are unchanged."
            ) in (REPO / "harbor" / "MODULE.md").read_text(encoding="utf-8")
    text = " ".join((REPO / "harbor" / "MODULE.md").read_text(encoding="utf-8").split())
    for sentence in (
            "The release 1 verifier (`AimVerifier`) scores with the six scoring rows r3 of the published severity "
            "table (sha256 1976bc0de7340809364237cfca239429dc5c68832708db24749c0429df0d990c).",
            "For the release 1 verifier, a changed file, a judge without a row or a level other than L10 or L11 is "
            "refused, never defaulted."):
        assert text.count(sentence) == 1, sentence
    for old in ("The add-on scores with the six scoring rows r3 of the published severity table",
                "A changed file, a judge without a row or a level other than L10 or L11 is refused, never defaulted."):
        assert old not in text, old


def test_release_1_metric_ignores_seat_rows():
    assert hashlib.sha256((REPO / "aim_harbor" / "metric.py").read_bytes()).hexdigest() == METRIC_SHA256
    got = metric.aggregate([{"aim_seat_scored": 1}] * 3)
    assert got == {"n_received": 3, "n_valid": 0, "n_not_scored": 3, "n_genuine_zero": 0}
    assert "pass_at_1" not in got


# ------------------------------------------------------------------------------------------------ seat job folders
@pytest.fixture(scope="module")
def blocks():
    out = {}
    for task in ("aim-panel-a", "aim-panel-b", "aim-panel-gatefail"):
        out[task] = SS.score_seat_text(text_of(task), level=10)
    assert out["aim-panel-gatefail"]["error"] and out["aim-panel-a"]["error"] is None
    return out


def make_seat_job(root: Path, trials: list, blocks: dict) -> Path:
    """A finished seat job folder as Harbor writes it: the job's config.json and result.json, and per trial its
    result.json, config.json and verifier/seat_block.json."""
    job = root / "seat-job"
    job.mkdir(parents=True)
    (job / "config.json").write_text(json.dumps({"verifier": {"import_path": "aim_harbor.seat_verifier:AimSeatVerifier"},
                                                 "datasets": [{"path": "harbor/datasets/aim-panel-fixture"}]}))
    (job / "result.json").write_text(json.dumps({"stats": {}}))
    for name, task in trials:
        t = job / name
        (t / "verifier").mkdir(parents=True)
        block = blocks[task]
        (t / "verifier" / SS.SEAT_BLOCK_FILE).write_text(json.dumps(block, indent=1, sort_keys=True) + "\n")
        res = {"trial_name": name, "task_name": task, "verifier_result": {"rewards": SR.SEAT_REWARDS},
               "exception_info": None}
        if block["error"]:
            res.update(verifier_result=None, exception_info={"exception_type": "AimGateFailed",
                                                             "exception_message": block["error"]})
        (t / "result.json").write_text(json.dumps(res))
        (t / "config.json").write_text(json.dumps({"agent": {"name": "oracle"}}))
    return job


def test_summarize_job_on_a_seat_job_folder(tmp_path, blocks):
    job = make_seat_job(tmp_path, [("a__1", "aim-panel-a"), ("b__1", "aim-panel-b"), ("g__1", "aim-panel-gatefail")],
                        blocks)
    assert summary.job_kind(job) == ("seat_panel", False)
    doc = summary.summarize_job(job)
    SR.validate_seat_summary(doc)
    assert list(doc) == list(SR.SEAT_SUMMARY_KEYS) and doc["source"] == "job" and doc["job_dir"] == job.name
    c = doc["counts"]
    assert c == {"n_total": 3, "n_seat_scored": 2, "n_errored": 1}
    assert c["n_total"] == c["n_seat_scored"] + c["n_errored"]
    assert not [t for t in doc["trials"] if "RewardInvalid" in str(t["error"])]
    (err,) = [t for t in doc["trials"] if t["status"] == "error"]
    assert err["error"] == blocks["aim-panel-gatefail"]["error"] and err["seat"] is None
    assert not {"pass_at_1", "reward", "aim"} & set(keys_at_any_depth({k: v for k, v in doc.items()}))
    for t in doc["trials"]:
        if t["status"] == "seat_scored":
            assert t["seat"] == blocks[t["task"]]
    assert doc["note"] == "Seat results: a location and a range for each scored trial. No pass or fail, no rate and no level."
    # A trial whose rewards are not exactly the seat flag is an error row, even with a valid scored block.
    for i, rewards in enumerate(({"aim_seat_scored": 1, "reward": 1}, {"aim_seat_scored": 0}, {}, None)):
        other = make_seat_job(tmp_path / f"rewards-{i}", [("a__1", "aim-panel-a")], blocks)
        res = json.loads((other / "a__1" / "result.json").read_text())
        res["verifier_result"] = {"rewards": rewards}
        (other / "a__1" / "result.json").write_text(json.dumps(res))
        got = summary.summarize_job(other)
        assert got["counts"] == {"n_total": 1, "n_seat_scored": 0, "n_errored": 1}, rewards
        assert got["trials"][0]["status"] == "error" and got["trials"][0]["seat"] is None


def test_seat_summary_validator_refuses_rate_reward_and_level_keys(blocks):
    good = SR.seat_summary_for_text(blocks["aim-panel-a"], performer="p")
    SR.validate_seat_summary(good)
    for key in SIX:
        bad = copy.deepcopy(good)
        bad[key] = 1
        with pytest.raises(SR.SeatSummaryInvalid, match=r"has no key summary\.%s$" % key):
            SR.validate_seat_summary(bad)
        for spoil in (lambda d: d["counts"].__setitem__(key, 1), lambda d: d["trials"][0].__setitem__(key, 1),
                      lambda d: d["seat"].__setitem__(key, 1), lambda d: d["trials"][0]["seat"].__setitem__(key, 1)):
            bad = copy.deepcopy(good)
            spoil(bad)
            with pytest.raises(SR.SeatSummaryInvalid, match=r"has no key summary\..*\.%s$" % key):
                SR.validate_seat_summary(bad)
    bad = copy.deepcopy(good)
    bad["counts"]["n_errored"] = 1
    with pytest.raises(SR.SeatSummaryInvalid, match="add up"):
        SR.validate_seat_summary(bad)
    refused = SR.seat_summary_for_text(blocks["aim-panel-gatefail"], performer="p")
    assert refused["trials"][0]["status"] == "error" and refused["counts"]["n_errored"] == 1
    # The UI backend checks a seat summary with this validator before it hands it on.
    assert backend._as_summary(good) is good
    for key in SIX:
        bad = copy.deepcopy(good)
        bad["trials"][0][key] = 1
        with pytest.raises(SR.SeatSummaryInvalid):
            backend._as_summary(bad)


def test_release_1_validators_are_unchanged_and_refuse_a_seat_summary(blocks):
    assert hashlib.sha256((REPO / "aim_harbor" / "aim_results.py").read_bytes()).hexdigest() == AIM_RESULTS_SHA256
    doc = SR.seat_summary_for_text(blocks["aim-panel-a"], performer="p")
    with pytest.raises(Exception):
        aim_results.validate_summary(doc)
    with pytest.raises(Exception):
        summary.validate_summary(doc)


def test_cli_summary_of_a_seat_job_prints_no_rate(tmp_path, blocks):
    job = make_seat_job(tmp_path, [("a__1", "aim-panel-a"), ("a__2", "aim-panel-a"), ("b__1", "aim-panel-b")], blocks)
    out = tmp_path / "summary.json"
    r = run_cli("harbor", "sweep", str(job), "-o", str(out), work=tmp_path / "work")
    assert r.returncode == 0, r.stderr[-2000:]
    assert SEAT_COUNTS_LINE in r.stdout.splitlines()
    assert "pass@1" not in r.stdout and "%" not in r.stdout and r.stdout.count("rate") == 1
    SR.validate_seat_summary(json.loads(out.read_text()))


def test_regrade_refuses_a_seat_job(tmp_path, blocks, monkeypatch):
    job = make_seat_job(tmp_path, [("a__1", "aim-panel-a")], blocks)
    r = run_cli("harbor", "regrade", str(job), work=tmp_path / "work")
    assert r.returncode == 2 and REGRADE_REFUSED_LINE in r.stderr and "regrade job:" not in r.stdout
    assert not (tmp_path / "work" / "jobs").exists()
    assert backend.regrade(job, None) == {"error": {"type": "RegradeRefused", "message": REGRADE_REFUSED_LINE}}
    monkeypatch.setenv("AIM_DEPLOY_NO_REEXEC", "1")
    cli = load_cli()
    panel = REPO / "harbor" / "job_configs" / "aim_panel.yaml"
    assert cli._is_seat_panel_config(SEAT_CONFIG) and not cli._is_aim_panel_config(SEAT_CONFIG)
    assert cli._is_aim_panel_config(panel) and not cli._is_seat_panel_config(panel)
    assert not backend._is_aim_panel_job(job)


# ------------------------------------------------------------------------------------------------ the hold
def test_no_ladder_import_and_hold_unchanged():
    for rel in NEW_SEAT_MODULES:
        tree = ast.parse((REPO / rel).read_text(encoding="utf-8"))
        names = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        names |= {n.module + "." + a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module
                  for a in n.names}
        names |= {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        assert not {"aim.deploy.ladder", "aim.deploy.cut_se"} & names, rel
    code = ("import sys\nfrom aim_harbor import seat_score, seat_results, seat_child, seat_metric\n"
            "from aim.deploy import seat_scoring\n"
            "seat_scoring.score_order_document(open(sys.argv[1]).read())\n"
            "print(sorted(m for m in ('aim.deploy.ladder', 'aim.deploy.cut_se') if m in sys.modules))")
    r = subprocess.run([str(RS.release_python()), "-B", "-c", code,
                        str(REPO / "data" / "seat_orders" / "order_l10.json")], cwd=str(REPO), env=RS._child_env(),
                       capture_output=True, text=True, timeout=300)
    assert r.returncode == 0 and r.stdout.strip() == "[]", r.stderr[-2000:]
    from aim.deploy import ladder
    assert ladder.HOLD_FIX_LANDED is False and ladder.OPEN_PACK_TOP_CLAIM_LEVEL == 11
    with pytest.raises(Exception):
        ladder.require_results_released()


def test_no_study_scope_string(blocks):
    from aim.deploy import ladder
    from aim_harbor.ui import render
    scope = ladder.ONE_JUDGE_STOP_STATUS_IN_SCOPE
    for rel in NEW_SEAT_FILES:
        assert scope not in (REPO / rel).read_text(encoding="utf-8"), rel
    assert scope not in RECORDED_SEAT.read_text(encoding="utf-8")
    for block in blocks.values():
        doc = SR.seat_summary_for_text(block, performer="p")
        assert scope not in json.dumps(doc) and scope not in render.render_seat_summary(doc)
