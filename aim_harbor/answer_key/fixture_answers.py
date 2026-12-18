"""Stdlib helpers for the fixture performers (importable without Harbor; the agent class lives in fixture_agent.py).

Kept apart because in .venv the name ``harbor`` resolves to this repo's harbor/ folder (a namespace package), not the
Harbor library, so anything importing ``harbor.agents`` can only load inside .venv-harbor.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_ANSWERS_FILE = Path(__file__).resolve().parent / "fixture_performers.json"
ANSWERS_TARGET = "/app/answers.json"
TASK_ID_RE = re.compile(r"^Task ID:\s*(\S+)\s*$", re.MULTILINE)


class FixtureAgentError(RuntimeError):
    pass


def task_id_from_instruction(instruction: str) -> str:
    m = TASK_ID_RE.search(instruction or "")
    if not m:
        raise FixtureAgentError("the instruction carries no 'Task ID:' line")
    return m.group(1)


def canned_answers(performer: str, task_id: str, answers_file: Path = DEFAULT_ANSWERS_FILE):
    """The canned value for (performer, task): a dict (write it), "" (write an empty file) or None (write nothing)."""
    table = json.loads(Path(answers_file).read_text(encoding="utf-8"))
    if performer not in table or performer.startswith("_"):
        raise FixtureAgentError(f"unknown fixture performer {performer!r}")
    return table[performer].get(task_id)
