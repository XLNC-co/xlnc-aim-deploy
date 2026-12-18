"""Deterministic fixture performer for the answer-key dataset: a custom Harbor agent that writes canned answers.

No model, no network, no keys. Imported inside the Harbor process (.venv-harbor), so it uses only the standard
library and harbor itself.

How Harbor 0.28.0 loads it (verified in the installed source):
- job config ``agents: [{import_path: "aim_harbor.answer_key.fixture_agent:FixtureAgent", kwargs: {...}}]``
  (AgentConfig.import_path, harbor/models/trial/config.py:66-68), or ``--agent module:Class`` on the CLI
  (``--agent-import-path`` is a deprecated alias, harbor/cli/jobs.py:622-631 and :1674-1690);
- AgentFactory.create_agent_from_config -> create_agent_from_import_path -> import_class(...)
  (harbor/agents/factory.py:25-29, :250-271, :291-330), constructed with logs_dir, model_name, logger and the
  config kwargs (agent_config_kwargs, factory.py:32-58); the module must be importable (Harbor's PYTHONPATH;
  aim_harbor.paths.harbor_env() puts the repo root on it).
- A custom agent gets no task_dir (only the oracle does, harbor/trial/trial.py:1359-1366), so the task is read
  from the ``Task ID:`` line every fixture instruction carries.
"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

from harbor.agents.base import BaseAgent
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

from aim_harbor.answer_key.fixture_answers import (  # stdlib helpers, importable without Harbor
    DEFAULT_ANSWERS_FILE, REPO_ROOT, ANSWERS_TARGET, FixtureAgentError, canned_answers, task_id_from_instruction)


class FixtureAgent(BaseAgent):
    """kwargs: ``performer`` (a key of the fixture file), optional ``answers_file`` (path; relative to the repo)."""

    def __init__(self, logs_dir: Path, model_name: str | None = None, *, performer: str = "",
                 answers_file: str | None = None, **kwargs):
        super().__init__(logs_dir=logs_dir, model_name=model_name, **kwargs)
        if not performer:
            raise FixtureAgentError("FixtureAgent needs a 'performer' kwarg")
        self.performer = performer
        path = Path(answers_file) if answers_file else DEFAULT_ANSWERS_FILE
        self.answers_file = path if path.is_absolute() else REPO_ROOT / path

    @staticmethod
    def name() -> str:
        return "aim-fixture-performer"

    def version(self) -> str:
        return "1.0.0"

    async def setup(self, environment: BaseEnvironment) -> None:
        return

    async def run(self, instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        task_id = task_id_from_instruction(instruction)
        value = canned_answers(self.performer, task_id, self.answers_file)
        note = {"performer": self.performer, "task": task_id,
                "wrote": "nothing" if value is None else ("empty file" if value == "" else "answers")}
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        (self.logs_dir / "fixture-agent.json").write_text(json.dumps(note, sort_keys=True), encoding="utf-8")
        if value is None:
            return
        payload = "" if value == "" else json.dumps(value, sort_keys=True)
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "answers.json"
            src.write_text(payload, encoding="utf-8")
            await environment.exec(command="mkdir -p /app")
            await environment.upload_file(source_path=src, target_path=ANSWERS_TARGET)
