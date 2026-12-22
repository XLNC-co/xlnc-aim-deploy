"""The published judge severities (scoring rows r3, unchanged, plus the Cal-2027.01 calibration records) shipped
with this app. No Docker, $0, no key.

Run: .venv/bin/python -B -m pytest -q -p no:cacheprovider tests_harbor/test_severity_table.py
"""
from __future__ import annotations

import hashlib
import json

import pytest

from aim_harbor import contract as C
from aim_harbor import release_score as RS
from aim_harbor import severity_table as ST
from test_track_b_release import GLM, direct, harbor_verify, make_trial, text_of   # tests_harbor/ is on sys.path

MISTRAL = "mistral-small-3-2-24b-instruct"
DS = "deepseek-v4-1-flash-1017"
# The six rows as the UI screen shows them (level, severity, standard error), 2 decimals.
SPEC_ROWS = {(MISTRAL, 10): ("-0.39", "0.13"), (MISTRAL, 11): ("-0.15", "0.07"), (GLM, 10): ("-0.74", "0.12"),
             (GLM, 11): ("-1.34", "0.08"), (DS, 10): ("+0.54", "0.22"), (DS, 11): ("+0.22", "0.24")}


@pytest.fixture(autouse=True)
def _state(tmp_path, monkeypatch):
    monkeypatch.setenv(RS.STATE_ENV, str(tmp_path / "state"))
    for k in (C.JUDGE_BASE_URL_ENV, C.JUDGE_KEY_ENV, C.JUDGE_PRESET_ENV):
        monkeypatch.delenv(k, raising=False)


# The six scoring rows of the earlier table r3 (sha256 1e54a8f2...), value for value: judge, level, severity,
# standard error. The published table keeps them unchanged; the app scores with these and nothing else.
R3_ROWS = [(MISTRAL, 10, -0.38602524628777257, 0.12763520027636915), (MISTRAL, 11, -0.15012456905383265, 0.06960811320727951),
           ("z-ai-glm-5-3-flash", 10, -0.7356325149836026, 0.12053792255592459),
           ("z-ai-glm-5-3-flash", 11, -1.337696615044813, 0.07989398272277146),
           (DS, 10, 0.5433934879687755, 0.2161011324454901), (DS, 11, 0.2230718518475754, 0.24256021606078526)]
R3_OLD_FILE_SHA256 = "1e54a8f282808b564c723f3d61565686c67e93d124959d6d80d1c17fd7740f56"   # provenance only


def test_files_are_the_pinned_bytes():
    assert hashlib.sha256(ST.TABLE_FILE.read_bytes()).hexdigest() == ST.TABLE_SHA256
    assert ST.TABLE_SHA256.startswith("1976bc0d")
    assert hashlib.sha256(ST.NOTE_FILE.read_bytes()).hexdigest() == ST.NOTE_SHA256
    assert ST.NOTE_SHA256.startswith("0fb84925")
    assert json.loads(ST.TABLE_FILE.read_bytes())["schema"] == ST.TABLE_SCHEMA == "xlnc.aim_deploy.published_severity_table.v3"
    assert b"DRAFT" not in ST.TABLE_FILE.read_bytes()
    if ST.TABLE_DIR != ST._OWN_DIR:                                   # layered tree: the release's single copy
        return
    # SHA256SUMS lists the files as they are now
    sums = (ST.TABLE_DIR / "SHA256SUMS").read_text()
    assert sums == (f"{ST.TABLE_SHA256}  PUBLISHED_SEVERITY_TABLE_r3.json\n{ST.NOTE_SHA256}  TABLE_NOTE.txt\n")
    # SHA256SUMS.r3_provenance is kept unchanged as the provenance of the six scoring rows: it names the earlier r3 file
    old = (ST.TABLE_DIR / "SHA256SUMS.r3_provenance").read_text()
    assert f"{R3_OLD_FILE_SHA256}  PUBLISHED_SEVERITY_TABLE_r3.json" in old and ST.TABLE_SHA256 not in old
    assert hashlib.sha256((ST.TABLE_DIR / "SHA256SUMS.r3_provenance").read_bytes()).hexdigest().startswith("678eee74")


def test_the_six_scoring_rows_are_the_table_r3_values_exactly():
    doc = json.loads(ST.TABLE_FILE.read_bytes())
    assert [(r["judge"], r["level"], r["severity"], r["standard_error"]) for r in doc["rows"]] == R3_ROWS
    assert all(set(r) == {"judge", "level", "severity", "standard_error"} for r in doc["rows"])
    t = ST.load_table()["rows"]
    assert {k: (v["severity"], v["standard_error"]) for k, v in t.items()} == {(j, lv): (s, se) for j, lv, s, se in R3_ROWS}


def doc_c7() -> str:
    return json.loads(ST.TABLE_FILE.read_bytes())["calibrations"]["c7"]


def test_cal_2027_01_records_are_published_with_their_labels_and_tags():
    rel = ST.calibration_records()
    rows, summ = rel["rows"], rel["summary"]
    assert rel["release_label"] == "Cal-2027.01" and summ["release_label"] == "Cal-2027.01"
    assert len(rows) == summ["n_entries"] == 101
    assert sum(r["seatable"] for r in rows) == summ["n_seatable"] == 69
    assert sum(r["seatable"] and r["overfit_tag"] == "OVERFIT" for r in rows) == summ["overfit_admitted"] == 58
    assert sum(r["seatable"] and r["exploratory_tag"] == "EXPLORATORY" for r in rows) == summ["exploratory_admitted"] == 12
    assert sum(r["order"] >= 13 for r in rows) == summ["l13_entries"] == 0
    c7 = summ["c7"]          # the C7 sentence, as the table publishes it (read from the file, never typed in here)
    assert summ["single_family"] is True and c7 == doc_c7() and "single-family" in c7 and "no L13 cell" in c7
    cal = json.loads(ST.TABLE_FILE.read_bytes())["calibrations"]
    assert cal["not_external_validity"] is True and summ["not_external_validity"] is True
    assert isinstance(cal.get("values_note", ""), str)
    # each record carries its release estimate under exactly one field name, whichever the table uses
    est = ("lambda_", "cal_2027_01_estimate_logit")
    assert all(sum(k in r for k in est) == 1 for r in rows)
    for r in rows:
        assert r["release_label"] == "Cal-2027.01" and r["single_family"] is True and r["c7"] == c7, r["identity"]
        assert r["overfit_tag"] in ("OVERFIT", "") and r["exploratory_tag"] in ("EXPLORATORY", ""), r["identity"]
        assert (r["exploratory_tag"] == "EXPLORATORY") == bool(r["exploratory"]), r["identity"]
    with pytest.raises(ST.SeverityTableError, match="NO_CALIBRATION_RELEASE"):
        ST.calibration_records("Cal-2099.99")


def test_a_tampered_table_is_refused_for_scoring_and_for_the_records(tmp_path, monkeypatch):
    for old, new in ((b'"severity_logit": -0.8621369289569696', b'"severity_logit": -0.8621369289569697'),
                     (b'"release_label": "Cal-2027.01"', b'"release_label": "Cal-2027.02"'),
                     (b"-0.38602524628777257", b"-0.38602524628777258")):
        raw = ST.TABLE_FILE.read_bytes()
        assert raw.count(old) >= 1, old
        bad = tmp_path / "PUBLISHED_SEVERITY_TABLE_r3.json"
        bad.write_bytes(raw.replace(old, new, 1))
        monkeypatch.setattr(ST, "TABLE_FILE", bad)
        for call in (ST.load_table, ST.calibration_records, lambda: ST.severities_for([MISTRAL], "L10")):
            with pytest.raises(ST.SeverityTableError, match="SEVERITY_TABLE_CHANGED"):
                call()


@pytest.mark.parametrize("level", ["L8", "L9", "L12"])
def test_scoring_refuses_levels_that_only_have_calibration_records(level):
    lv = int(level[1:])
    recs = ST.calibration_records()["rows"]
    have = {r["identity"] for r in recs if r["order"] == lv}
    assert {MISTRAL, GLM, DS} <= have                                  # Cal-2027.01 has records for them at this level
    for j in (MISTRAL, GLM, DS):
        assert ST.row(j, level) is None
        with pytest.raises(ST.SeverityTableError, match="NO_PUBLISHED_SEVERITY"):
            ST.severities_for([j], level)
    with pytest.raises(C.AimPreflightError, match="NO_PUBLISHED_SEVERITY"):
        RS.score_work_product(text_of("aim-panel-a"), key_for=lambda c: "t|" + c, severities=ST.SOURCE_NAME,
                              severity_level=level)


def test_scoring_refuses_judges_that_only_have_calibration_records():
    recs = ST.calibration_records()["rows"]
    for lv in (10, 11):
        others = sorted({r["identity"] for r in recs if r["order"] == lv} - {MISTRAL, GLM, DS})
        assert len(others) >= 5                                       # records exist for many other judges
        for j in others:
            assert ST.row(j, lv) is None
            with pytest.raises(ST.SeverityTableError, match="NO_PUBLISHED_SEVERITY"):
                ST.severities_for([j], lv)
    # a calibration record's value for an open judge is never used: the scoring row r3 is
    rec = [r for r in recs if r["identity"] == GLM and r["order"] == 11][0]
    assert rec["severity_logit"] != ST.severities_for([GLM], 11)[GLM] == -1.337696615044813


def test_rows_match_the_spec_screen_and_cover_l10_l11_only():
    shown = {(r["judge"], int(r["level"][1:])): (r["severity"], r["standard_error"]) for r in ST.display_rows()}
    assert shown == SPEC_ROWS
    assert ST.levels() == [10, 11]
    assert ST.load_table()["units"] == "logits on the Oct 25, 2026 linked calibration scale"
    # README "Score a real text" keeps -1.34; the sign-flip test uses the full-precision glm L11 value
    assert ST.row(GLM, "L11")["severity"] == -1.337696615044813


def test_scoring_uses_full_precision_and_the_one_sign_flip():
    out = RS.score_work_product(text_of("aim-panel-a"), key_for=lambda c: "t|" + c, severities=ST.SOURCE_NAME,
                                severity_level="L10")
    sev = ST.severities_for([MISTRAL, GLM], 10)
    d = direct(RS.fake_ratings(text_of("aim-panel-a"))["ratings"], {j: -v for j, v in sev.items()})
    assert abs(out["block"]["measure"] - d[0]) <= 1e-9 and abs(out["block"]["se"] - d[1]) <= 1e-9
    assert out["severities"] == sev and sev[MISTRAL] == -0.38602524628777257
    src = {j["id"]: j["severity_source"] for j in out["block"]["judges"]}
    assert src[GLM].startswith("Severity: published table r3, L10 (-0.74 logits, standard error 0.12;")


@pytest.mark.parametrize("level", ["L9", "L12", 13, None])
def test_a_level_without_rows_is_refused_never_defaulted(level):
    with pytest.raises(C.AimPreflightError, match="NO_PUBLISHED_SEVERITY"):
        RS.score_work_product(text_of("aim-panel-a"), key_for=lambda c: "t|" + c, severities=ST.SOURCE_NAME,
                              severity_level=level)


def test_a_judge_without_a_row_is_refused():
    with pytest.raises(ST.SeverityTableError, match="NO_PUBLISHED_SEVERITY: .*judge-x"):
        ST.severities_for([GLM, "judge-x"], "L11")


def test_a_changed_table_is_refused(tmp_path, monkeypatch):
    bad = tmp_path / "PUBLISHED_SEVERITY_TABLE_r3.json"
    bad.write_bytes(ST.TABLE_FILE.read_bytes().replace(b"-1.337696615044813", b"-1.0"))
    monkeypatch.setattr(ST, "TABLE_FILE", bad)
    with pytest.raises(ST.SeverityTableError, match="SEVERITY_TABLE_CHANGED"):
        ST.load_table()


def test_mode1_published_table_and_row_keys_differ_from_entered():
    a = RS.score_text(text_of("aim-panel-a"), severity=ST.SOURCE_NAME, severity_level=11)
    b = RS.score_text(text_of("aim-panel-a"), severity=0.0)
    assert a["error"] is None and b["error"] is None and a["row_key"] != b["row_key"]
    assert "published_table_r3:L11" in a["row_key"] and a["measure"] < b["measure"]   # both judges lenient
    assert RS.score_text(text_of("aim-panel-a"), severity=ST.SOURCE_NAME, severity_level=12)["measure"] is None


def test_note_is_verbatim_and_status_never_reaches_the_screen():
    n = ST.note_text()
    assert n.startswith("These are judge values from XLNC's trial calibrations.")
    assert "\n" not in n and "none is a credential" in n
    status = json.loads(ST.TABLE_FILE.read_text())["status"]
    blob = json.dumps(ST.display_rows()) + ST.source_line(GLM, 10) + n
    assert status not in blob and "DRAFT" not in blob


def test_harbor_verifier_with_the_published_table(tmp_path):
    """The REAL AimVerifier._score in Harbor's own venv (no numpy) with the shipped job-config value
    `severities: published_table_r3`; the level is the waypoint. aim-panel-a reaches L10, aim-panel-b does not."""
    state = {RS.STATE_ENV: str(tmp_path / "state")}
    for task, reward in (("aim-panel-a", 1), ("aim-panel-b", 0)):
        t = make_trial(tmp_path / "job", f"{task}__p", text_of(task))
        got = harbor_verify(t, task, severities=ST.SOURCE_NAME, env_extra=state)
        assert got.get("rewards") == {"reward": reward, "aim_scored": 1}, got
        blk = json.loads((t / "verifier" / "aim_block.json").read_text())
        assert blk["details"]["severities"] == ST.severities_for(blk["details"]["severities"], 10)
        assert all(j["severity_source"].startswith("Severity: published table r3, L10") for j in blk["aim"]["judges"])
        # a regrade of the same trial re-scores the same row and must match it exactly
        r = make_trial(tmp_path / "job2", f"{task}__r", text_of(task), source=t)
        again = harbor_verify(r, task, severities=ST.SOURCE_NAME, env_extra=state)
        blk2 = json.loads((r / "verifier" / "aim_block.json").read_text())
        assert again["rewards"] == got["rewards"] and blk2["reused_row"] is True
        assert blk2["aim"]["measure"] == blk["aim"]["measure"] and blk2["aim"]["se"] == blk["aim"]["se"]


def test_harbor_verifier_refuses_a_waypoint_without_rows(tmp_path):
    t = make_trial(tmp_path / "job", "aim-panel-a__x", text_of("aim-panel-a"))
    got = harbor_verify(t, "aim-panel-a", severities=ST.SOURCE_NAME, waypoint="L12",
                        env_extra={RS.STATE_ENV: str(tmp_path / "state")})
    assert got.get("error") == "SeverityTableError" and "NO_PUBLISHED_SEVERITY" in got["message"], got


def test_shipped_job_configs_use_the_published_table():
    from aim_harbor import paths
    for name in ("aim_panel.yaml", "aim_panel_regrade.yaml"):
        text = (paths.REPO_ROOT / "harbor" / "job_configs" / name).read_text()
        assert "    severities: published_table_r3" in text and "0.0, z-ai" not in text
        assert "  SeverityTableError: {should_retry: false, should_grade: false, has_valid_reward: false}" in text


def _req(port, method, path, body=None):
    import urllib.error
    import urllib.request
    data = json.dumps(body).encode() if body is not None else None
    h = {"Content-Type": "application/json"} if body is not None else {}
    r = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(r, timeout=30) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8"))


def test_ui_server_serves_the_table_and_scores_with_it():
    import threading
    import time
    from aim_harbor.ui import server
    srv = server.make_server(0)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        code, t = _req(port, "GET", "/api/severity_table")
        assert code == 200 and t["units"] == ST.UNITS and t["note"] == ST.note_text() and t["levels"] == ["L10", "L11"]
        assert {(r["judge"], int(r["level"][1:])): (r["severity"], r["standard_error"]) for r in t["rows"]} == SPEC_ROWS
        assert "DRAFT" not in json.dumps(t) and "status" not in t    # the status field is never shown
        assert _req(port, "POST", "/api/setup/provider", {"kind": "fake"})[1]["setup"]["ready"] is True
        base = {"text": text_of("aim-panel-a").decode(), "performer_kind": "ai", "severity_source": "published"}
        for bad in ({"severity_level": "L12"}, {"severity_level": None}, {"severity_level": "x"}):
            code, js = _req(port, "POST", "/api/run/text", dict(base, **bad))
            assert code == 400 and js["error"]["type"] == "BadSeverity", bad
        code, js = _req(port, "POST", "/api/run/text", dict(base, severity_level="L11"))
        assert code == 202, js
        deadline = time.monotonic() + 120
        while True:
            _, st = _req(port, "GET", f"/api/jobs/{js['job']}")
            if st["status"] == "done":
                break
            assert time.monotonic() < deadline
            time.sleep(0.2)
        a, h = st["summary"]["aim"], st["html"]
        sev = ST.severities_for([MISTRAL, GLM], 11)
        d = direct(RS.fake_ratings(text_of("aim-panel-a"))["ratings"], {j: -v for j, v in sev.items()})
        assert a["error"] is None and abs(a["measure"] - d[0]) <= 1e-9
        assert "Severity: published table r3, L11 (-1.34 logits, standard error 0.08;" in h
        assert "COMMUNITY / UNSIGNED. Signed, maintained calibration updates and additional scales are available from XLNC (https://xlnc.co/aim-deploy / matt@xlnc.co)." in h
    finally:
        srv.shutdown()
        srv.server_close()


def test_form_offers_the_published_table_by_default():
    from aim_harbor import paths
    html = (paths.REPO_ROOT / "aim_harbor" / "ui" / "static" / "index.html").read_text()
    assert '<input type="radio" name="sevSource" value="published" checked>' in html
    assert 'id="judgeSeverity"' in html and "This release publishes no judge severities" not in html
