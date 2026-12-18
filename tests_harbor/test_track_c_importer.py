"""Track C: Harbor job folder -> xlnc.ingest.evidence.v1 rows with the standalone importer (no AIM ingest import, fast)."""
from __future__ import annotations

import json
import subprocess

import pytest

from aim_harbor import importer, paths, summary, sweep
from conftest import FIXTURES, SENTINEL, build_synthetic_job, tree_contains

RECORDED_FULL = paths.jobs_dir() / "ak-full-1"
INT_FULL = paths.jobs_dir() / "int-ak-full-1"


def test_importer_is_standalone():
    src = (paths.REPO_ROOT / "aim_harbor" / "importer.py").read_text()
    code = "\n".join(l for l in src.splitlines() if l.startswith(("import ", "from ")))
    assert "aim.ingest" not in code and "subprocess" not in code and "aim_main_src" not in src


def test_local_validator_follows_the_evidence_rules():
    errs: list[str] = []
    assert importer.validate_row({"performer_id": " ", "item_id": "i", "rater_id": "r", "raw_score": 1}, 3, errs) is None
    assert errs == ["row 3, field 'performer_id': performer_id is missing or blank; it is required"]
    errs = []
    assert importer.validate_row({"performer_id": "p", "item_id": "i", "rater_id": "r", "raw_score": float("nan")},
                                 4, errs) is None
    assert errs and "not a finite number" in errs[0]
    errs = []
    r = importer.validate_row({"performer_id": "p", "item_id": "i", "rater_id": "r", "raw_score": 1,
                               "score_scheme": "binary", "modality": "text", "condition_tags": {"a": 1}}, 5, errs)
    assert errs == ["row 5, field 'score_scheme': 'binary' is not a recognized scheme; expected one of dichotomous, "
                    "polytomous_k, rubric_mhc"]
    assert list(r) == ["performer_id", "item_id", "rater_id", "raw_score", "modality", "condition_tags"]
    assert r["raw_score"] == 1.0 and isinstance(r["raw_score"], float)
    errs = []
    a = {"performer_id": "p", "item_id": "i", "rater_id": "r", "raw_score": 1.0}
    importer.check_batch([(1, a), (2, dict(a, raw_score=0.0))], errs)
    assert len(errs) == 1 and errs[0].startswith("row 2, field 'raw_score': duplicate")


def test_evidence_files_jsonl_and_csv(synthetic_job, tmp_path):
    payload = importer.import_job(synthetic_job)
    jl = importer.write_evidence(payload["rows"], tmp_path / "e.jsonl")
    assert [json.loads(l) for l in jl.read_text().splitlines()] == payload["rows"]
    cv = importer.write_evidence(payload["rows"], tmp_path / "e.csv").read_text().splitlines()
    assert cv[0].startswith("performer_id,item_id,rater_id,raw_score,scale_id,dimension_hint,score_scheme,")
    assert "condition_harbor_trial" in cv[0] and len(cv) == len(payload["rows"]) + 1


@pytest.mark.skipif(not (INT_FULL / "result.json").is_file(), reason="needs a saved Harbor job that is not part of this tree")
def test_int_full_job_rows_and_rasch():
    payload = importer.import_job(INT_FULL)
    assert payload["ok"] and len(payload["rows"]) == 66 and payload["report"]["n_dropped"] == 2
    assert payload["summary"]["rasch"] == sweep.sweep(INT_FULL)["rasch"]


def _core(rows):
    return sorted((r["performer_id"], r["item_id"], r["rater_id"], int(r["raw_score"])) for r in rows)


def test_import_yields_the_sweep_rows(synthetic_job):
    payload = importer.import_job(synthetic_job)
    assert payload["ok"] is True and payload["adapter"] == "harbor" and payload["errors"] == []
    assert _core(payload["rows"]) == sorted(sweep.response_rows(sweep.read_job(synthetic_job)))


def test_errors_excluded_the_same_way(synthetic_job):
    payload = importer.import_job(synthetic_job)
    dropped = {d["source_ref"] for d in payload["report"]["dropped"]}
    errored = {t["trial"] for t in sweep.read_job(synthetic_job) if t["status"] == "error"}
    assert dropped == errored and len(errored) == 1
    assert all("excluded" in d["reason"] for d in payload["report"]["dropped"])
    assert not any(r["performer_id"] == "fixture-mid" and r["item_id"].startswith("t-one/") for r in payload["rows"])


def test_rows_are_evidence_v1_with_manifest_and_atif(synthetic_job):
    payload = importer.import_job(synthetic_job)
    rows = payload["rows"]
    assert all(r["score_scheme"] == "dichotomous" and r["raw_score"] in (0.0, 1.0) for r in rows)
    assert all(r["response_ref"].endswith("artifacts/app/answers.json") and len(r["response_hash"]) == 64
               for r in rows)
    atif_rows = [r for r in rows if "atif_schema_version" in r["condition_tags"]]
    assert {(r["performer_id"], r["item_id"].split("/")[0]) for r in atif_rows} == {("fixture-strong", "t-one")}
    assert atif_rows[0]["condition_tags"]["atif_schema_version"] == "ATIF-v1.8"
    assert atif_rows[0]["condition_tags"]["atif_steps"] == 3


def test_import_summary_matches_sweep_summary(synthetic_job):
    payload = importer.import_job(synthetic_job)
    s_imp, s_sw = payload["summary"], sweep.sweep(synthetic_job)
    summary.validate_summary(s_imp)
    assert s_imp["kind"] == "import" and s_imp["pass_at_1"] == s_sw["pass_at_1"]
    # Same rows, possibly in a different order: identical up to floating-point summation order.
    for a, b in zip(s_imp["rasch"]["persons"], s_sw["rasch"]["persons"]):
        assert (a["performer"], a["status"], a["note"]) == (b["performer"], b["status"], b["note"])
        assert (a["measure"] is None) == (b["measure"] is None)
        if a["measure"] is not None:
            assert a["measure"] == pytest.approx(b["measure"], abs=1e-9)
            assert a["se"] == pytest.approx(b["se"], abs=1e-9)


def test_non_job_folder_fails_closed(tmp_path):
    (tmp_path / "x.json").write_text("{}")
    payload = importer.import_job(tmp_path)
    assert payload["ok"] is False or payload["rows"] == []


@pytest.mark.skipif(not paths.harbor_python().exists(), reason=".venv-harbor missing")
def test_atif_fixture_validates_against_harbors_model():
    code = ("import json, sys\nfrom harbor.models.trajectories.trajectory import Trajectory\n"
            "t = Trajectory.model_validate(json.load(open(sys.argv[1])))\nprint(t.schema_version, len(t.steps))\n")
    r = subprocess.run([str(paths.harbor_python()), "-B", "-c", code, str(FIXTURES / "atif_trajectory.json")],
                       env=paths.harbor_env(), capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr
    assert r.stdout.split() == ["ATIF-v1.8", "3"]


def test_no_secret_reaches_disk(tmp_path, monkeypatch):
    monkeypatch.setenv("AIM_HARBOR_TEST_KEY", SENTINEL)
    job = build_synthetic_job(tmp_path)
    payload = importer.import_job(job)
    (tmp_path / "out.json").write_text(json.dumps(payload))
    assert tree_contains(tmp_path, SENTINEL) == []


@pytest.mark.skipif(not (RECORDED_FULL / "result.json").is_file(), reason="needs a saved Harbor job that is not part of this tree")
def test_recorded_real_job_import_equals_sweep():
    payload = importer.import_job(RECORDED_FULL)
    assert payload["ok"]
    assert _core(payload["rows"]) == sorted(sweep.response_rows(sweep.read_job(RECORDED_FULL)))
    assert len(payload["rows"]) == 66 and payload["report"]["n_dropped"] == 2
