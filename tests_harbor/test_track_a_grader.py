"""Track A: answer-key grader, fixture dataset, fixture performers (fast; no Docker)."""
from __future__ import annotations

import json
import math
import re
import subprocess
from pathlib import Path

import pytest

from aim_harbor import paths
from aim_harbor.answer_key import fixture_spec, grade
from aim_harbor.answer_key.fixture_answers import canned_answers, task_id_from_instruction, FixtureAgentError

DATASET = fixture_spec.DATASET_DIR
TASK_IDS = sorted(fixture_spec.TASKS)


def run_grade(tmp_path: Path, answers, key_task="ak-arith", raw: bytes | None = None):
    tmp_path.mkdir(parents=True, exist_ok=True)
    ans = tmp_path / "answers.json"
    if raw is not None:
        ans.write_bytes(raw)
    elif answers is not None:
        ans.write_text(json.dumps(answers))
    out = tmp_path / "out"
    key = DATASET / key_task / "tests" / "answer_key.json"
    rc = grade.main(["--answers", str(ans), "--key", str(key), "--out", str(out)])
    reward = json.loads((out / "reward.json").read_text()) if (out / "reward.json").exists() else None
    err = json.loads((out / "grade_error.json").read_text()) if (out / "grade_error.json").exists() else None
    return rc, reward, err


def test_dataset_matches_spec_and_task_copies_are_byte_identical():
    assert fixture_spec.check() == []
    src = (paths.REPO_ROOT / "aim_harbor" / "answer_key" / "grade.py").read_bytes()
    copies = sorted(DATASET.glob("*/tests/grade.py"))
    assert len(copies) == len(TASK_IDS) == 6
    for c in copies:
        assert c.read_bytes() == src, c


def test_golden_key_only_on_verifier_side():
    for t in TASK_IDS:
        task = DATASET / t
        assert (task / "tests" / "answer_key.json").is_file()
        for side in ("environment", "solution"):
            assert not list((task / side).rglob("answer_key.json"))
        assert "answer_key" not in (task / "environment" / "Dockerfile").read_text()
        assert "answer_key" not in (task / "instruction.md").read_text()


def test_task_toml_has_separate_verifier_and_no_secrets():
    for t in TASK_IDS:
        text = (DATASET / t / "task.toml").read_text()
        assert 'environment_mode = "separate"' in text
        assert 'artifacts = ["/app/answers.json"]' in text
        assert not re.search(r"(?i)(api_key|secret|token|password)", text)


def test_oracle_solution_writes_the_key():
    for t in TASK_IDS:
        sh = (DATASET / t / "solution" / "solve.sh").read_text()
        body = sh.split("<<'JSON'\n", 1)[1].split("\nJSON", 1)[0]
        assert json.loads(body) == fixture_spec.answer_key(t)


def test_grade_all_correct(tmp_path):
    rc, reward, err = run_grade(tmp_path, {"q1": 42, "q2": 72, "q3": 63})
    assert rc == 0 and err is None
    assert reward == {"reward": 1, "n_items": 3, "n_correct": 3, "item__q1": 1, "item__q2": 1, "item__q3": 1}
    assert all(isinstance(v, int) and not isinstance(v, bool) and math.isfinite(v) for v in reward.values())


def test_grade_partial_is_pass_flag_zero(tmp_path):
    rc, reward, _ = run_grade(tmp_path, {"q1": "42", "q2": 81, "q3": 63.0})
    assert rc == 0
    assert reward["reward"] == 0 and reward["n_correct"] == 2 and reward["item__q2"] == 0
    assert reward["item__q1"] == 1 and reward["item__q3"] == 1


def test_grade_missing_item_is_an_error_not_zero(tmp_path):
    # An unanswered item is missing work product -> an error, never 0.
    rc, reward, err = run_grade(tmp_path, {"q1": 42})
    assert rc == 2 and reward is None and err["error_type"] == "AnswersIncomplete"
    rc, reward, err = run_grade(tmp_path / "null", {"q1": 42, "q2": None, "q3": 63})
    assert rc == 2 and reward is None and err["error_type"] == "AnswersIncomplete"


def test_label_and_exact_comparisons(tmp_path):
    rc, reward, _ = run_grade(tmp_path, {"q1": " Positive ", "q2": "NEGATIVE", "q3": "positive"},
                              key_task="ak-sentiment")
    assert rc == 0 and reward["reward"] == 1
    rc, reward, _ = run_grade(tmp_path / "x", {"q1": "robrah", "q2": "aim", "q3": "11"}, key_task="ak-strings")
    assert rc == 0 and reward["item__q2"] == 0 and reward["item__q3"] == 1


@pytest.mark.parametrize("case,raw,etype", [
    ("missing", None, "AnswersFileMissing"),
    ("empty", b"", "AnswersFileEmpty"),
    ("whitespace", b"  \n", "AnswersFileEmpty"),
    ("unparseable", b"{not json", "AnswersFileUnparseable"),
    ("list", b"[1, 2, 3]", "AnswersFileInvalid"),
    ("empty-object", b"{}", "AnswersFileEmpty"),
    ("no-known-items", b'{"zz": 1}', "AnswersFileInvalid"),
])
def test_bad_answers_file_is_an_error_not_zero(tmp_path, case, raw, etype):
    if raw is None:
        rc, reward, err = run_grade(tmp_path, None)
    else:
        rc, reward, err = run_grade(tmp_path, None, raw=raw)
    assert rc == grade.EXIT_ERROR
    assert reward is None, "an error must not write a reward file"
    assert err["error_type"] == etype


def test_grader_runs_as_a_script_with_stdlib_only(tmp_path):
    ans = tmp_path / "a.json"
    ans.write_text(json.dumps({"q1": 10, "q2": 8, "q3": 81}))
    src = DATASET / "ak-sequence" / "tests" / "grade.py"
    r = subprocess.run(["python3", "-I", "-B", str(src), "--answers", str(ans), "--key",
                        str(src.parent / "answer_key.json"), "--out", str(tmp_path / "o")], capture_output=True)
    assert r.returncode == 0, r.stderr
    assert json.loads((tmp_path / "o" / "reward.json").read_text())["reward"] == 1
    imports = re.findall(r"^(?:import|from) (\w+)", src.read_text(), re.M)
    assert set(imports) <= {"__future__", "argparse", "json", "math", "os", "sys"}


def test_fixture_performers_cover_every_task_and_spread():
    table = json.loads((paths.REPO_ROOT / "aim_harbor" / "answer_key" / "fixture_performers.json").read_text())
    performers = [p for p in table if not p.startswith("_")]
    assert len(performers) == 3
    kinds = set()
    for p in performers:
        assert set(table[p]) == set(TASK_IDS)
        for t in TASK_IDS:
            v = canned_answers(p, t)
            kinds.add("none" if v is None else "empty" if v == "" else "answers")
    assert kinds == {"none", "empty", "answers"}  # the error paths are exercised


def test_fixture_agent_reads_task_id():
    for t in TASK_IDS:
        assert task_id_from_instruction((DATASET / t / "instruction.md").read_text()) == t
    with pytest.raises(FixtureAgentError):
        task_id_from_instruction("no id here")
    with pytest.raises(FixtureAgentError):
        canned_answers("nobody", "ak-arith")


def _harbor_py(code: str) -> subprocess.CompletedProcess:
    return subprocess.run([str(paths.harbor_python()), "-B", "-c", code], cwd=str(paths.REPO_ROOT),
                          env=paths.harbor_env(), capture_output=True, text=True, timeout=120)


@pytest.mark.skipif(not paths.harbor_python().exists(), reason=".venv-harbor missing")
def test_tasks_configs_and_agent_load_in_harbor():
    code = (
        "import yaml\n"
        "from pathlib import Path\n"
        "from harbor.models.task.task import Task\n"
        "from harbor.models.job.config import JobConfig\n"
        "from harbor.agents.factory import AgentFactory\n"
        "from harbor.models.trial.config import AgentConfig\n"
        "for d in sorted(Path('harbor/datasets/answer-key-fixture').iterdir()):\n"
        "    if d.is_dir():\n"
        "        assert Task.is_valid_dir(d), d\n"
        "        assert Task(d).config.verifier.environment_mode.value == 'separate'\n"
        "for f in ['harbor/job_configs/answer_key.yaml', 'harbor/job_configs/answer_key_oracle.yaml']:\n"
        "    JobConfig.model_validate(yaml.safe_load(open(f)))\n"
        "cls = AgentFactory.get_agent_class_from_config(AgentConfig(import_path="
        "'aim_harbor.answer_key.fixture_agent:FixtureAgent'))\n"
        "print(cls.__name__, cls.name())\n"
    )
    r = _harbor_py(code)
    assert r.returncode == 0, r.stderr[-2000:]
    assert "FixtureAgent aim-fixture-performer" in r.stdout
