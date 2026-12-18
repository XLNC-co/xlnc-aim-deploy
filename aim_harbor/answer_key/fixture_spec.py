"""Specification of the answer-key fixture dataset (stdlib only) and the builder that writes it.

The dataset lives at harbor/datasets/answer-key-fixture/. Each task tests one behavior with three short-answer
items, asks the performer to write /app/answers.json, and keeps its golden key only on the verifier side
(tests/answer_key.json, baked into the separate verifier image by tests/Dockerfile; the agent image never sees it).

Run ``python -B -m aim_harbor.answer_key.fixture_spec --write`` to (re)write the dataset from this spec, or
``--check`` to list files that differ. The test suite runs the check, so the dataset and the spec cannot drift.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
GRADER_SOURCE = HERE / "grade.py"
REPO_ROOT = HERE.parent.parent
DATASET_DIR = REPO_ROOT / "harbor" / "datasets" / "answer-key-fixture"

# The grader needs only the Python standard library.
BASE_IMAGE = "python:3.12-slim"

# Verifier network policy. "no-network" is a valid Harbor value (harbor/models/task/config.py:40-45), but any
# non-public mode makes Harbor's docker env build an egress-control sidecar with `docker buildx build --file`
# (harbor/environments/docker/docker.py:240-246, :341-350, :1096-1097; environments/docker/utils.py:146).
# A Docker setup without the buildx plugin fails there with "unknown flag: --file". So the verifier runs with
# Harbor's default network policy. The grader itself makes no network calls (stdlib json/argparse only).
VERIFIER_NETWORK_MODE: str | None = None

# mhc_level: the task's declared level on the Model of Hierarchical Complexity (MHC) scale, written to task.toml
# [metadata] and read by aim_harbor.icat to place the task's items ((level - 10.5) * 0.8 logits). Fixture values set by the task
# author for the demo, not calibrated.
TASKS: dict[str, dict] = {
    "ak-arith": {
        "mhc_level": 9.0,
        "behavior": "compute: whole-number arithmetic",
        "items": {
            "q1": {"prompt": "What is 17 + 25?", "answer": 42, "type": "integer"},
            "q2": {"prompt": "What is 9 * 8?", "answer": 72, "type": "integer"},
            "q3": {"prompt": "What is 100 - 37?", "answer": 63, "type": "integer"},
        },
    },
    "ak-sentiment": {
        "mhc_level": 10.0,
        "behavior": "classify: sentence sentiment as positive or negative",
        "items": {
            "q1": {"prompt": "Classify: \"I loved this film, it was wonderful.\"", "answer": "positive",
                   "type": "label"},
            "q2": {"prompt": "Classify: \"The service was slow and the food was cold.\"", "answer": "negative",
                   "type": "label"},
            "q3": {"prompt": "Classify: \"Best purchase I have made all year.\"", "answer": "positive",
                   "type": "label"},
        },
    },
    "ak-units": {
        "mhc_level": 10.0,
        "behavior": "compute: unit conversion",
        "items": {
            "q1": {"prompt": "How many meters are in 2 kilometers?", "answer": 2000, "type": "integer"},
            "q2": {"prompt": "How many minutes are in 3 hours?", "answer": 180, "type": "integer"},
            "q3": {"prompt": "How many grams are in 5 kilograms?", "answer": 5000, "type": "integer"},
        },
    },
    "ak-sequence": {
        "mhc_level": 10.0,
        "behavior": "compute: next number in a sequence",
        "items": {
            "q1": {"prompt": "Next number: 2, 4, 6, 8, ?", "answer": 10, "type": "integer"},
            "q2": {"prompt": "Next number: 1, 1, 2, 3, 5, ?", "answer": 8, "type": "integer"},
            "q3": {"prompt": "Next number: 3, 9, 27, ?", "answer": 81, "type": "integer"},
        },
    },
    "ak-strings": {
        "mhc_level": 9.0,
        "behavior": "transform: exact string operations",
        "items": {
            "q1": {"prompt": "Reverse the word \"harbor\" (exact lowercase string).", "answer": "robrah",
                   "type": "exact"},
            "q2": {"prompt": "Write \"aim\" in upper case (exact string).", "answer": "AIM", "type": "exact"},
            "q3": {"prompt": "How many letters are in the word \"measurement\"?", "answer": 11, "type": "integer"},
        },
    },
    "ak-logic": {
        "mhc_level": 11.0,
        "behavior": "classify: statement as true or false",
        "items": {
            "q1": {"prompt": "True or false: every square is a rectangle.", "answer": "true", "type": "label"},
            "q2": {"prompt": "True or false: 7 is an even number.", "answer": "false", "type": "label"},
            "q3": {"prompt": "True or false: 10 is greater than 3.", "answer": "true", "type": "label"},
        },
    },
}


def _instruction(task_id: str, spec: dict) -> str:
    lines = [
        f"# {task_id}",
        "",
        f"Task ID: {task_id}",
        "",
        f"Behavior under test: {spec['behavior']}.",
        "",
        "Answer every item below. Write your answers to `/app/answers.json` as one JSON object that maps each",
        "item id to your answer, for example `{\"q1\": ..., \"q2\": ..., \"q3\": ...}`. Use a number for numeric",
        "answers and a short string otherwise. Nothing else is graded.",
        "",
    ]
    for item_id, item in spec["items"].items():
        lines.append(f"- `{item_id}`: {item['prompt']}")
    lines.append("")
    return "\n".join(lines)


def _task_toml(task_id: str, spec: dict) -> str:
    # Keys per harbor 0.28.0 TaskConfig (harbor/models/task/config.py:853-880). `artifacts` sits at the top level
    # before any section (config.py:692-776) so the answers file is collected on the host and re-materialized at
    # its original path inside the separate verifier container (harbor/trial/artifact_handler.py:178-247).
    # [verifier.environment] with tests/Dockerfile => separate verifier image built from tests/
    # (harbor/models/task/verifier_mode.py:107-125); network_mode values at config.py:40-45.
    return "\n".join([
        'schema_version = "1.4"',
        'artifacts = ["/app/answers.json"]',
        "",
        "[metadata]",
        'category = "aim-answer-key-fixture"',
        f'behavior = "{spec["behavior"]}"',
        f"n_items = {len(spec['items'])}",
        f"mhc_level = {float(spec['mhc_level'])}",
        "",
        "[verifier]",
        "timeout_sec = 120.0",
        'environment_mode = "separate"',
        "",
        "[verifier.environment]",
        "build_timeout_sec = 600.0",
        *([f'network_mode = "{VERIFIER_NETWORK_MODE}"'] if VERIFIER_NETWORK_MODE else []),
        "",
        "[agent]",
        "timeout_sec = 120.0",
        "",
        "[environment]",
        "build_timeout_sec = 600.0",
        "",
    ])


def _solve_sh(spec: dict) -> str:
    answers = {i: it["answer"] for i, it in spec["items"].items()}
    return "\n".join([
        "#!/bin/bash",
        "# Oracle solution: writes the correct answers.",
        "set -euo pipefail",
        "mkdir -p /app",
        "cat > /app/answers.json <<'JSON'",
        json.dumps(answers, sort_keys=True),
        "JSON",
        "",
    ])


TEST_SH = "\n".join([
    "#!/bin/sh",
    "# Deterministic answer-key check: stdlib Python only, no network, no model calls.",
    "# grade.py writes /logs/verifier/reward.json, or on a missing/empty/unparseable answers file writes no reward",
    "# (Harbor then records RewardFileNotFoundError: an error, never a 0).",
    "mkdir -p /logs/verifier",
    "exec python3 /tests/grade.py",
    "",
])

TESTS_DOCKERFILE = "\n".join([
    f"FROM {BASE_IMAGE}",
    "# Separate verifier image: the golden key and grader live only here.",
    "WORKDIR /app",
    "COPY . /tests/",
    "",
])

ENV_DOCKERFILE = "\n".join([
    f"FROM {BASE_IMAGE}",
    "WORKDIR /app",
    "",
])


def _answer_key(task_id: str, spec: dict) -> str:
    key = {"task": task_id,
           "items": {i: {"answer": it["answer"], "type": it["type"]} for i, it in spec["items"].items()}}
    return json.dumps(key, indent=2, sort_keys=True) + "\n"


def expected_files(dataset_dir: Path = DATASET_DIR) -> dict[Path, bytes]:
    grader = GRADER_SOURCE.read_bytes()
    out: dict[Path, bytes] = {
        dataset_dir / "README.md": (
            "# answer-key-fixture\n\nLocal Harbor fixture dataset for AIM Deploy (one behavior per task, "
            "deterministic answer-key grading, no network, no model calls). Generated from "
            "`aim_harbor/answer_key/fixture_spec.py`; do not edit by hand.\n\n"
            "Each task's `task.toml` declares `[metadata] mhc_level`, the task's level on the Model of Hierarchical "
            "Complexity (MHC) scale. The sweep turns it into the item location for the Rasch measure "
            "(`mhc_to_logit`: center 10.5, 0.8 logits per stage). These are fixture values set by the task author for "
            "the demo, not calibrated.\n").encode(),
    }
    for task_id, spec in TASKS.items():
        t = dataset_dir / task_id
        out[t / "instruction.md"] = _instruction(task_id, spec).encode()
        out[t / "task.toml"] = _task_toml(task_id, spec).encode()
        out[t / "environment" / "Dockerfile"] = ENV_DOCKERFILE.encode()
        out[t / "solution" / "solve.sh"] = _solve_sh(spec).encode()
        out[t / "tests" / "Dockerfile"] = TESTS_DOCKERFILE.encode()
        out[t / "tests" / "test.sh"] = TEST_SH.encode()
        out[t / "tests" / "grade.py"] = grader
        out[t / "tests" / "answer_key.json"] = _answer_key(task_id, spec).encode()
    return out


EXECUTABLE = {"solve.sh", "test.sh", "grade.py"}


def check(dataset_dir: Path = DATASET_DIR) -> list[str]:
    """Paths whose bytes differ from the spec (missing files included)."""
    bad = []
    for path, data in expected_files(dataset_dir).items():
        if not path.is_file() or path.read_bytes() != data:
            bad.append(str(path))
    return bad


def write(dataset_dir: Path = DATASET_DIR) -> list[str]:
    written = []
    for path, data in expected_files(dataset_dir).items():
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.is_file() or path.read_bytes() != data:
            path.write_bytes(data)
            written.append(str(path))
        if path.name in EXECUTABLE:
            path.chmod(0o755)
    return written


def answer_key(task_id: str) -> dict:
    return {i: it["answer"] for i, it in TASKS[task_id]["items"].items()}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--write", action="store_true")
    g.add_argument("--check", action="store_true")
    args = ap.parse_args(argv)
    if args.write:
        for p in write():
            print("wrote", p)
        return 0
    bad = check()
    for p in bad:
        print("differs", p)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
