"""Track B and Mode 1 through the OPEN-SOURCE AIM Deploy release scorer. No Docker, $0, no key.

Only the open-source AIM Deploy is involved. Plain tests that prove scoring goes through
aim.deploy.severity.estimate_theta_with_caller_severities in this repo, with FAKE JUDGES (test data, not a calibration).

Run: .venv/bin/python -B -m pytest -q -p no:cacheprovider tests_harbor/test_track_b_release.py
"""
from __future__ import annotations

import json
import re
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from aim_harbor import contract as C
from aim_harbor import aim_results as R
from aim_harbor import paths
from aim_harbor import release_score as RS

SENTINEL = "sk-TEST-" + "SENTINEL-DO-NOT-USE-0000"
REPO = paths.REPO_ROOT
FIX = REPO / "harbor" / "datasets" / "aim-panel-fixture"
FAKE = FIX / "_judges" / "fake"
STEPS = json.loads((REPO / "data" / "step_values_oct25.json").read_text())["judges"]
GLM = "z-ai-glm-5-3-flash"


def text_of(task: str) -> bytes:
    return (FIX / task / "solution" / "work_product.txt").read_bytes()


def direct(ratings, lambdas):
    """A DIRECT call of the release's public scorer, in this test process (no aim_harbor code in between)."""
    from aim.deploy.severity import estimate_theta_with_caller_severities
    return estimate_theta_with_caller_severities([(j, STEPS[j]["steps_scoring"], c) for j, c in ratings], lambdas)


@pytest.fixture(autouse=True)
def _state(tmp_path, monkeypatch):
    monkeypatch.setenv(RS.STATE_ENV, str(tmp_path / "state"))
    for k in (C.JUDGE_BASE_URL_ENV, C.JUDGE_KEY_ENV, C.JUDGE_PRESET_ENV):
        monkeypatch.delenv(k, raising=False)


def write_fixture(d: Path, text: bytes, ratings) -> Path:
    d.mkdir(parents=True, exist_ok=True)
    doc = {"schema": RS.FAKE_JUDGES_SCHEMA, "label": "FAKE JUDGES. test-only fixture", "data_label": "FAKE",
           "fixtures": {C.fixture_id_for_text(text): {"task": "t", "ratings": [
               {"judge": j, "read": f"r{i}", "category": c} for i, (j, c) in enumerate(ratings)]}}}
    (d / RS.FAKE_JUDGES_FILE).write_text(json.dumps(doc))
    return d


# ------------------------------------------------------------------------------------------------ sign flip
def test_sign_flip_is_locked():
    """Sign flip: ratings (6, 7, 6, 7) from z-ai-glm-5-3-flash, stored severity -1.337696615044813."""
    stored = -1.337696615044813
    assert RS.release_lambda(stored) == 1.337696615044813 and RS.release_lambda(0.5) == -0.5
    ratings = [[GLM, c] for c in (6, 7, 6, 7)]
    app = RS.run_release(ratings, {GLM: stored})                       # the app path: severity -> release_lambda
    flipped = direct(ratings, {GLM: +1.337696615044813})               # (a) release with lambda = +stored magnitude
    assert abs(app["theta"] - flipped[0]) <= 1e-9
    assert abs(app["theta"] - (-0.9186485071819611)) <= 1e-6         # (b) platform-drift guard
    unflipped = direct(ratings, {GLM: stored})                         # (c) the wrong (unflipped) sign
    assert abs((unflipped[0] - app["theta"]) - 2.675393230089626) <= 1e-6


def test_only_one_function_flips_the_sign_and_one_file_calls_the_release():
    src = {p.name: p.read_text() for p in (REPO / "aim_harbor").rglob("*.py")}
    callers = sorted(n for n, t in src.items() if re.search(r"estimate_theta_with_caller_severities\(", t))
    assert callers == ["release_child.py"], callers
    assert "lambdas" in src["release_child.py"] and "release_lambda(" not in src["release_child.py"]
    assert len(re.findall(r"def release_lambda\(", "".join(src.values()))) == 1
    import ast
    calls = []
    for n, t in src.items():
        for node in ast.walk(ast.parse(t)):
            f = getattr(node, "func", None)
            if isinstance(node, ast.Call) and getattr(f, "id", getattr(f, "attr", None)) == "release_lambda":
                calls.append(n)
    assert calls == ["release_score.py"]                               # one call site: run_release builds the lambdas
    rs = src["release_score.py"]
    assert re.search(r'lambdas = \{str\(j\): release_lambda\(s\) for j, s in severities\.items\(\)\}', rs)


# ------------------------------------------------------------------------------------------------ release equality
@pytest.mark.parametrize("task", ["aim-panel-a", "aim-panel-b"])
def test_release_scorer_equality_on_the_fixture(task):
    fx = RS.fake_ratings(text_of(task))
    sev = {j: 0.0 for j, _ in fx["ratings"]}
    out = RS.score_work_product(text_of(task), key_for=lambda c: f"t:{task}|{c}", severities=sev)
    d = direct(fx["ratings"], {j: RS.release_lambda(v) for j, v in sev.items()})
    assert abs(out["block"]["measure"] - d[0]) <= 1e-9 and abs(out["block"]["se"] - d[1]) <= 1e-9
    assert d.result_label == out["block"]["trial_label"] == C.TRIAL_LABEL
    from aim.deploy import cut_se as CSE
    cuts = CSE.load_cut_se()
    k = cuts.order_of(d[0])
    assert out["block"]["level"] == f"L{k}" and out["block"]["level_status_word"] == CSE.band_label(cuts, k)
    R.validate_aim_block(out["block"])


HARBOR_VERIFY = r"""
import json, sys
from types import SimpleNamespace
from pathlib import Path
from aim_harbor.verifier import AimVerifier
from aim_harbor import contract as C
a = json.loads(sys.argv[1])
v = AimVerifier.__new__(AimVerifier)
v.waypoint, v.artifact_relpath, v.fixtures_dir = a["waypoint"], "app/work_product.txt", None
v.severities, v.expected_calibration_version, v.timeout_s = a["severities"], a.get("pin"), 120.0
t = Path(a["trial"])
v.trial_paths = SimpleNamespace(trial_dir=t, artifacts_dir=t / "artifacts", verifier_dir=t / "verifier")
v.task = SimpleNamespace(name=a["task"])
try:
    print(json.dumps({"rewards": v._score()}))
except C.AimError as e:
    print(json.dumps({"error": type(e).__name__, "message": str(e)}))
"""


def need_harbor_python() -> Path:
    """Harbor's own Python (.venv-harbor). Without it the test is skipped, with the reason, instead of crashing."""
    py = paths.harbor_python()
    if not py.exists():
        pytest.skip(".venv-harbor missing: install Harbor's venv as harbor/MODULE.md (Install) says")
    return py


def harbor_verify(trial: Path, task: str, *, severities, waypoint="L10", pin=None, env_extra=None) -> dict:
    """Run the REAL AimVerifier._score inside Harbor's own venv (.venv-harbor: no numpy), as Harbor would."""
    env = paths.harbor_env(env_extra)
    r = subprocess.run([str(need_harbor_python()), "-B", "-c", HARBOR_VERIFY,
                        json.dumps({"trial": str(trial), "task": task, "severities": severities, "waypoint": waypoint,
                                    "pin": pin})], env=env, capture_output=True, text=True, timeout=300,
                       cwd=str(REPO))
    assert r.returncode == 0, r.stderr[-2000:]
    return json.loads(r.stdout.strip().splitlines()[-1])


def make_trial(root: Path, name: str, text: bytes, source: Path | None = None) -> Path:
    t = root / name
    (t / "artifacts" / "app").mkdir(parents=True)
    (t / "artifacts" / "app" / "work_product.txt").write_bytes(text)
    src = None if source is None else {"action": "regrade", "type": "local", "path": str(source)}
    (t / "config.json").write_text(json.dumps({"source_trial": src}))
    return t


def test_track_b_scores_through_the_release_scorer(tmp_path):
    """Replaces the strict xfail: the Harbor verifier, in Harbor's numpy-free process, scores aim-panel-a and -b
    through the release scorer; its measure equals a direct call of estimate_theta_with_caller_severities to 1e-9."""
    state = {RS.STATE_ENV: str(tmp_path / "state")}
    sev = {"mistral-small-3-2-24b-instruct": 0.0, GLM: 0.0}
    for task, reward in (("aim-panel-a", 1), ("aim-panel-b", 0)):
        t = make_trial(tmp_path / "job1", f"{task}__x", text_of(task))
        got = harbor_verify(t, task, severities=sev, env_extra=state)
        rw = got["rewards"]
        d = direct(RS.fake_ratings(text_of(task))["ratings"], {j: RS.release_lambda(v) for j, v in sev.items()})
        # rewards carry only the decision and the scored flag (no gate "pass", no numbers that
        # Harbor would average on the CLI route); the numbers are in aim_block.json
        assert rw == {"reward": reward, "aim_scored": 1}
        blk = json.loads((t / "verifier" / "aim_block.json").read_text())
        assert abs(blk["aim"]["measure"] - d[0]) <= 1e-9 and abs(blk["aim"]["se"] - d[1]) <= 1e-9
        assert blk["engine"] == RS.RELEASE_ENGINE and blk["aim"]["error"] is None
        assert {g["status"] for g in blk["aim"]["gates"]} == {"not_reported"}
        assert all(j["severity_source"].startswith(RS.SEVERITY_SOURCE_CONFIG) and RS.SEVERITY_PLACEHOLDER_NOTE in
                   j["severity_source"] for j in blk["aim"]["judges"])   # a job-config placeholder, not "you entered"
        assert all(j["provider"].startswith("FAKE JUDGES") for j in blk["aim"]["judges"])


def test_regrade_gives_identical_level_and_se_and_no_duplicate_row(tmp_path):
    state = {RS.STATE_ENV: str(tmp_path / "state")}
    sev = {"mistral-small-3-2-24b-instruct": 0.0, GLM: 0.0}
    orig = make_trial(tmp_path / "j0", "aim-panel-a__orig", text_of("aim-panel-a"))
    r1 = make_trial(tmp_path / "j1", "aim-panel-a__r1", text_of("aim-panel-a"), source=orig)
    r2 = make_trial(tmp_path / "j2", "aim-panel-a__r2", text_of("aim-panel-a"), source=r1)
    outs = [harbor_verify(t, "aim-panel-a", severities=sev, env_extra=state)["rewards"] for t in (orig, r1, r2)]
    assert outs[0] == outs[1] == outs[2]                               # same level index, measure, SE, reward
    blocks = [json.loads((t / "verifier" / "aim_block.json").read_text()) for t in (orig, r1, r2)]
    assert blocks[0]["aim"] == blocks[1]["aim"] == blocks[2]["aim"]    # same row key (original trial), same block
    assert "aim-panel-a__orig" in blocks[2]["aim"]["row_key"]
    assert [b["reused_row"] for b in blocks] == [False, True, True]
    assert len(list((tmp_path / "state" / "release_rows").glob("*.json"))) == 1        # one row, never two
    # the same row with other severities is refused, never mixed into the row
    other = harbor_verify(r2, "aim-panel-a", severities={"mistral-small-3-2-24b-instruct": 0.5, GLM: 0.0},
                          env_extra=state)
    assert other["error"] == "AimResultInvalid"


def test_undecided_waypoint_stores_no_row(tmp_path):
    """The waypoint decision runs before the row is written."""
    state = tmp_path / "state"
    t = make_trial(tmp_path / "j", "aim-panel-a__w", text_of("aim-panel-a"))
    got = harbor_verify(t, "aim-panel-a", severities={"mistral-small-3-2-24b-instruct": 0.0, GLM: 0.0},
                        waypoint="L9", env_extra={RS.STATE_ENV: str(state)})
    assert got["error"] == "AimUndecided"
    assert not list(state.rglob("*.json"))                             # nothing stored for an errored trial
    blk = json.loads((t / "verifier" / "aim_block.json").read_text())["aim"]
    assert blk["measure"] is None and blk["error"]["type"] == "AimUndecided"


def test_regrade_config_carries_the_source_jobs_severities_and_waypoint(tmp_path):
    """A job run with other severities regrades with the same inputs."""
    src = tmp_path / "src-job"
    src.mkdir()
    (src / "result.json").write_text("{}")
    sev = {"mistral-small-3-2-24b-instruct": 0.75, GLM: -0.5}
    (src / "config.json").write_text(json.dumps({"verifier": {"import_path": "aim_harbor.verifier:AimVerifier",
                                                              "kwargs": {"severities": sev, "waypoint": "L11",
                                                                         "expected_calibration_version": "cal-x"}}}))
    out = R.write_regrade_config(src, tmp_path / "cfg" / "r.yaml")
    text = out.read_text()
    assert f"    severities: {json.dumps(sev, sort_keys=True)}\n" in text and "0.0," not in text
    assert '    waypoint: "L11"\n' in text and '    expected_calibration_version: "cal-x"\n' in text
    assert text.count("    severities:") == 1 and text.count("    waypoint:") == 1
    r = subprocess.run([str(need_harbor_python()), "-B", "-c",             # pyyaml lives in Harbor's venv only
                        "import json, sys, yaml; print(json.dumps(yaml.safe_load(open(sys.argv[1]))))", str(out)],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr[-1000:]
    kw = json.loads(r.stdout)["verifier"]["kwargs"]
    assert kw["severities"] == sev and kw["waypoint"] == "L11" and kw["expected_calibration_version"] == "cal-x"
    # a source job with no AimVerifier config keeps the template
    src2 = tmp_path / "src2"
    src2.mkdir()
    (src2 / "result.json").write_text("{}")
    t2 = R.write_regrade_config(src2, tmp_path / "cfg" / "r2.yaml").read_text()
    assert "    waypoint: L10\n" in t2 and "expected_calibration_version" not in t2


def test_preflight_failure_errors_the_trial(tmp_path):
    t = make_trial(tmp_path, "aim-panel-a__p", text_of("aim-panel-a"))
    got = harbor_verify(t, "aim-panel-a", severities={"mistral-small-3-2-24b-instruct": 0.0, GLM: 0.0},
                        pin="aim-deploy-r1:other", env_extra={RS.STATE_ENV: str(tmp_path / "s")})
    assert got["error"] == "AimPreflightError" and "CALIBRATION_MISMATCH" in got["message"]
    blk = json.loads((t / "verifier" / "aim_block.json").read_text())["aim"]
    assert blk["measure"] is None and blk["se"] is None and blk["error"]["type"] == "AimPreflightError"
    got = harbor_verify(t, "aim-panel-a", severities=None, env_extra={RS.STATE_ENV: str(tmp_path / "s")})
    assert got["error"] == "AimPreflightError" and "SEVERITIES_UNSET" in got["message"]


# ------------------------------------------------------------------------------------------------ errors, never 0
def test_no_estimate_is_an_error_not_zero(tmp_path):
    text = b"every fake judge gives the top category\n"
    ratings = [(GLM, 8)] * 4
    d = direct(ratings, {GLM: 0.0})
    assert d[2] == "mle_prior_mode" and d[0] == 0.0                    # the release's raw number would read as 0.0
    fx = write_fixture(tmp_path / "fx", text, ratings)
    with pytest.raises(C.AimNoEstimate):
        RS.score_work_product(text, key_for=lambda c: "k|" + c, severities={GLM: 0.0}, fixtures_dir=fx)
    blk = RS.score_text(text, fixtures_dir=fx, severity=0.0)
    assert blk["measure"] is None and blk["se"] is None and blk["level"] is None
    assert blk["error"]["type"] == "AimNoEstimate" and "EXTREME" in blk["error"]["message"]
    doc = R.summary_for_text(blk)
    assert doc["aim"]["measure"] is None


def test_judge_without_step_values_is_an_error_never_dropped(tmp_path):
    text = b"a text rated by a judge the release has no steps for\n"
    fx = write_fixture(tmp_path / "fx", text, [(GLM, 5), ("mock-judge-x@v1", 5), (GLM, 6)])
    with pytest.raises(C.AimJudgeError) as e:
        RS.score_work_product(text, key_for=lambda c: "k|" + c, severities={GLM: 0.0, "mock-judge-x@v1": 0.0},
                              fixtures_dir=fx)
    assert "JUDGE_STEPS_MISSING" in str(e.value) and "mock-judge-x@v1" in str(e.value)
    assert not list((tmp_path / "state").rglob("*.json"))              # nothing was scored or stored


def test_release_refusals_raise_as_gate_failures(tmp_path):
    blk = RS.score_text(text_of("aim-panel-gatefail"), severity=0.0)    # category 9: outside 0..8
    assert blk["error"]["type"] == "AimGateFailed" and "RATING_CATEGORY_OUT_OF_RANGE" in blk["error"]["message"]
    # a judge with no entered severity: an input the caller did not supply, reported as a preflight failure
    # still an error and never a 0
    with pytest.raises(C.AimPreflightError) as e:
        RS.score_work_product(text_of("aim-panel-a"), key_for=lambda c: "k|" + c, severities={GLM: 0.0})
    assert "CALLER_SEVERITIES_REQUIRED" in str(e.value)
    for t, typ in (("aim-panel-nofixture", "AimJudgeError"), ("aim-panel-empty", "AimEmptyArtifact")):
        assert RS.score_text(text_of(t), severity=0.0)["error"]["type"] == typ


def test_entered_severity_range_is_refused_with_the_spec_sentence():
    for bad in (3.01, -3.5, "x", True, float("nan"), float("inf"), None):
        with pytest.raises(C.AimPreflightError) as e:
            RS.caller_severity(bad)
        assert RS.SEVERITY_REFUSAL in str(e.value)
    assert RS.caller_severity("-1.25") == -1.25 and RS.caller_severity(3) == 3.0
    blk = RS.score_text(text_of("aim-panel-a"), severity=4)
    assert blk["error"]["type"] == "AimPreflightError" and blk["measure"] is None
    # no default severity; missing or blank is refused, never scored as 0.0
    for missing in ({}, {"severity": None}, {"severity": ""}, {"severity": "   "}):
        blk = RS.score_text(text_of("aim-panel-a"), **missing)
        assert blk["error"]["type"] == "AimPreflightError" and RS.SEVERITY_REFUSAL in blk["error"]["message"]
        assert blk["measure"] is None


def test_mode1_same_text_at_two_severities_gives_two_scores():
    """The entered severity is in the Mode 1 row key, so a second value for a
    text already scored is scored (its own row) instead of being refused as a mixed row."""
    a0 = RS.score_text(text_of("aim-panel-a"), severity=0.0)
    a5 = RS.score_text(text_of("aim-panel-a"), severity=0.5)
    again = RS.score_text(text_of("aim-panel-a"), severity="0")
    assert a0["error"] is None and a5["error"] is None, (a0["error"], a5["error"])
    assert a5["measure"] > a0["measure"]                               # harsher judges raise the measure
    assert a0 == again                                                 # same value: the same row, the same result
    assert a0["row_key"] != a5["row_key"] and "severity:0.5|" in a5["row_key"]
    fx = RS.fake_ratings(text_of("aim-panel-a"))["ratings"]
    assert abs(a5["measure"] - direct(fx, {j: RS.release_lambda(0.5) for j, _ in fx})[0]) <= 1e-9


def test_live_judge_is_refused_before_any_call(tmp_path):
    env = {C.JUDGE_PRESET_ENV: "venice", C.JUDGE_KEY_ENV: SENTINEL}
    blk = RS.score_text(text_of("aim-panel-a"), environ=env)
    assert blk["error"]["type"] == "LiveJudgeNotAuthorized" and blk["measure"] is None
    assert SENTINEL not in json.dumps(blk)
    assert not (tmp_path / "state").exists()                           # the release was never called


def test_child_environment_carries_no_key(monkeypatch):
    monkeypatch.setenv(C.JUDGE_KEY_ENV, SENTINEL)
    monkeypatch.setenv("AIM_HARBOR_AIM_TOKEN", SENTINEL)          # another token-like name
    env = RS._child_env()
    assert SENTINEL not in json.dumps(env) and set(env) <= {"PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "PYTHONPATH",
                                                            "PYTHONDONTWRITEBYTECODE"}


# ------------------------------------------------------------------------------------------------ mapping
def test_gates_show_only_what_the_release_reports_and_waypoints():
    out = RS.score_work_product(text_of("aim-panel-a"), key_for=lambda c: "g|" + c,
                                severities={"mistral-small-3-2-24b-instruct": 0.0, GLM: 0.0})
    g = {x["name"]: x["status"] for x in out["block"]["gates"]}
    assert g == {"intake": "not_reported", "estimate": "not_reported", "level_claim": "not_reported",
                 "stopping": "not_reported", "mcpk": "not_reported", "fit": "not_reported",
                 "point_measure": "not_reported", "multidimensionality": "not_reported"}
    detail = {x["name"]: x["detail"] for x in out["block"]["gates"]}
    assert "held in release 1" in detail["level_claim"] and "aim/deploy/ladder.py" in detail["level_claim"]
    assert "require_results_released" in detail["level_claim"] and not re.search(r"\b[A-Z]{2,}[-_]?\d", detail["level_claim"])
    ok = out["ok"]
    assert RS.waypoint_reward(ok["level_order"], "L10", ok["ladder_levels"]) == 1
    assert RS.waypoint_reward(ok["level_order"], "L12", ok["ladder_levels"]) == 0
    for bad in ("L9", "L13", None, ""):
        with pytest.raises(C.AimUndecided):
            RS.waypoint_reward(ok["level_order"], bad, ok["ladder_levels"])


def test_calibration_version_is_derived_from_the_two_release_files():
    import hashlib
    s = hashlib.sha256((REPO / "data" / "step_values_oct25.json").read_bytes()).hexdigest()
    c = hashlib.sha256((REPO / "data" / "cut_se_cert_r2.json").read_bytes()).hexdigest()
    assert RS.calibration_version() == f"aim-deploy-r1:step_values_oct25.json@{s[:16]}+cut_se_cert_r2.json@{c[:16]}"


def test_fake_judge_fixture_is_labeled_and_uses_only_release_judge_ids():
    doc = json.loads((FAKE / RS.FAKE_JUDGES_FILE).read_text())
    assert doc["schema"] == RS.FAKE_JUDGES_SCHEMA and doc["label"].startswith("FAKE JUDGES")
    ids = {r["judge"] for f in doc["fixtures"].values() for r in f["ratings"]}
    assert ids and ids <= set(STEPS)
    assert ids <= {"mistral-small-3-2-24b-instruct", "z-ai-glm-5-3-flash", "deepseek-v4-1-flash-1017"}
    tasks = {f["task"] for f in doc["fixtures"].values()}
    assert tasks == {"aim-panel-a", "aim-panel-b", "aim-panel-gatefail"}
    r = subprocess.run([str(RS.release_python()), "-B", str(FIX / "_judges" / "build_fake_judges.py")],
                       capture_output=True, text=True, timeout=120, cwd=str(REPO),
                       env={"PYTHONDONTWRITEBYTECODE": "1", "PATH": "/usr/bin:/bin"})
    assert r.returncode == 0 and "unchanged" in r.stdout              # deterministic: the builder reproduces it


# ------------------------------------------------------------------------------------------------ Mode 1 via the UI
def _req(port, method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    h = {"Content-Type": "application/json"} if body is not None else {}
    r = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(r, timeout=60) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8"))


def test_mode1_fake_judges_give_a_scored_result_through_the_ui_server():
    from aim_harbor.ui import server
    srv = server.make_server(0)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        assert _req(port, "POST", "/api/setup/provider", {"kind": "fake"})[1]["setup"]["ready"] is True
        code, js = _req(port, "POST", "/api/run/text", {"text": text_of("aim-panel-a").decode(), "performer_kind": "ai",
                                                        "severity": 3.5})
        assert code == 400 and js["error"]["type"] == "BadSeverity" and js["error"]["message"] == RS.SEVERITY_REFUSAL
        # A missing, cleared or unreadable field ("1,5" reaches the server as "") is refused too
        for body in ({}, {"severity": None}, {"severity": ""}, {"severity": "1,5"}):
            code, js = _req(port, "POST", "/api/run/text", dict({"text": text_of("aim-panel-a").decode(),
                                                                 "performer_kind": "ai"}, **body))
            assert code == 400 and js["error"]["type"] == "BadSeverity", body
        code, js = _req(port, "POST", "/api/run/text", {"text": text_of("aim-panel-a").decode(), "performer_kind": "ai",
                                                        "severity": "0"})
        assert code == 202, js
        deadline = time.monotonic() + 120
        while True:
            _, st = _req(port, "GET", f"/api/jobs/{js['job']}")
            if st["status"] == "done":
                break
            assert time.monotonic() < deadline
            time.sleep(0.2)
        s, h = st["summary"], st["html"]
        assert s["kind"] == "aim_text" and s["source"] == "live"
        assert s["pass_at_1"] == {"value": None, "n_total": 0, "n_valid": 0, "n_errored": 0}
        a = s["aim"]
        assert a["error"] is None and a["level"] == "L11" and a["level_status_word"] == "EXPLORATORY"
        fx = RS.fake_ratings(text_of("aim-panel-a"))["ratings"]
        assert abs(a["measure"] - direct(fx, {"mistral-small-3-2-24b-instruct": 0.0, GLM: 0.0})[0]) <= 1e-9
        assert "Not applicable" in h and h.index("Pass rate (pass@1)") < h.index("Level on the")
        for needle in ("L11", "EXPLORATORY", "Severity: a value you entered", "FAKE JUDGES", "NOT REPORTED",
                       "COMMUNITY / UNSIGNED. Signed, maintained calibration updates and additional scales are available from XLNC (https://xlnc.co/aim-deploy / matt@xlnc.co).", "Judges (provenance)",
                       "held in release 1", "plain standard error"):
            assert needle in h, needle
        assert {g["status"] for g in a["gates"]} == {"not_reported"}  # no gate is shown as passed
        assert 'data-field="se-label"' in h                            # the plain SE carries its label
        assert "RECORDED EXAMPLE" not in h
    finally:
        srv.shutdown()
        srv.server_close()
