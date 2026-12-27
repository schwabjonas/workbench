"""Fixtures for the toolkit's own tests.

These cover the logic that fails silently: config validation, the expectations
file, the judging rules and the JUnit scorer. Anything that needs a container
is exercised by `bench check` against a real task instead.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "template" / "grader"))

VALID_TASK_TOML = """\
id = "{task_id}"
version = "1.0"
skill_tested = "follows codebase conventions"
source_repo = "https://github.com/owner/project"
source_commit = "{commit}"
source_license = "MIT"
time_limit_minutes = 30
pass_score = 1.0
"""

COMMIT = "26d48e0634e6ee9cdc0533996db289ce4b430177"


@pytest.fixture
def task_factory(tmp_path, monkeypatch):
    """Build a task folder on disk and return its loaded config."""
    from bench import config, paths

    tasks_dir = tmp_path / "tasks"
    tasks_dir.mkdir()
    monkeypatch.setattr(paths, "TASKS_DIR", tasks_dir)

    def make(task_id: str = "sample-task", *, toml: str | None = None) -> Path:
        directory = tasks_dir / task_id
        (directory / "checks").mkdir(parents=True)
        (directory / "grader").mkdir(parents=True)
        body = (
            toml
            if toml is not None
            else VALID_TASK_TOML.format(task_id=task_id, commit=COMMIT)
        )
        (directory / "task.toml").write_text(body, encoding="utf-8")
        return directory

    make.tasks_dir = tasks_dir  # type: ignore[attr-defined]
    make.load = config.load_path  # type: ignore[attr-defined]
    return make
