"""Reading and validating ``task.toml``.

Every setting the shared code needs comes from here. No command contains a task
name, path or image tag, so adding a task never means editing ``bench/``.
"""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .paths import task_dir

COMMIT_RE = re.compile(r"^[0-9a-f]{40}$")
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,48}[a-z0-9]$")

# Paths inside a task folder that must never reach the agent's image.
DEFAULT_SECRET_PATHS = ("solution.patch", "grader", "checks", "notes.md")


class ConfigError(Exception):
    """A task.toml is missing or malformed."""


@dataclass(frozen=True)
class AgentConfig:
    kind: str = "claude-code"
    model: str = "claude-opus-5"
    max_turns: int = 150
    extra_args: tuple[str, ...] = ()


@dataclass(frozen=True)
class GradingConfig:
    # Executed inside the grading container with cwd set to the grader
    # directory. Must write score.json to $SCORE_PATH.
    entrypoint: str = "run.sh"
    timeout_minutes: int = 20


@dataclass(frozen=True)
class TaskConfig:
    id: str
    version: str
    skill_tested: str
    source_repo: str
    source_commit: str
    source_license: str
    time_limit_minutes: int
    pass_score: float

    dir: Path
    workdir: str = "/workspace"
    user: str = "agent"
    agent: AgentConfig = field(default_factory=AgentConfig)
    grading: GradingConfig = field(default_factory=GradingConfig)
    secret_paths: tuple[str, ...] = DEFAULT_SECRET_PATHS

    @property
    def image_tag(self) -> str:
        """Image tag pinned to the task version, so a frozen version stays frozen."""
        return f"workbench-task/{self.id}:{self.version}"

    @property
    def prompt_path(self) -> Path:
        return self.dir / "prompt.md"

    @property
    def grader_dir(self) -> Path:
        return self.dir / "grader"

    @property
    def solution_patch(self) -> Path:
        return self.dir / "solution.patch"

    @property
    def checks_dir(self) -> Path:
        return self.dir / "checks"

    def identity(self) -> dict[str, Any]:
        """The subset recorded with every run so scores stay comparable."""
        return {
            "task_id": self.id,
            "task_version": self.version,
            "skill_tested": self.skill_tested,
            "source_repo": self.source_repo,
            "source_commit": self.source_commit,
            "image_tag": self.image_tag,
            "time_limit_minutes": self.time_limit_minutes,
            "pass_score": self.pass_score,
        }


def _require(data: dict[str, Any], key: str, kind: type, where: Path) -> Any:
    if key not in data:
        raise ConfigError(f"{where}: missing required key {key!r}")
    value = data[key]
    if kind is float and isinstance(value, int):
        value = float(value)
    if not isinstance(value, kind):
        raise ConfigError(
            f"{where}: {key!r} must be {kind.__name__}, got {type(value).__name__}"
        )
    return value


def load(task_id: str) -> TaskConfig:
    """Load tasks/<task_id>/task.toml."""
    directory = task_dir(task_id)
    path = directory / "task.toml"
    if not path.is_file():
        raise ConfigError(f"no task.toml at {path}")
    return load_path(path)


def load_path(path: Path) -> TaskConfig:
    with path.open("rb") as handle:
        try:
            data = tomllib.load(handle)
        except tomllib.TOMLDecodeError as exc:
            raise ConfigError(f"{path}: {exc}") from exc

    directory = path.parent
    task_id = _require(data, "id", str, path)
    if not ID_RE.match(task_id):
        raise ConfigError(
            f"{path}: id {task_id!r} must be lowercase alphanumeric with dashes"
        )
    if directory.name != task_id and directory.name != "template":
        raise ConfigError(
            f"{path}: id {task_id!r} does not match folder name {directory.name!r}"
        )

    commit = _require(data, "source_commit", str, path)
    if not COMMIT_RE.match(commit):
        raise ConfigError(
            f"{path}: source_commit must be a full 40-character hash, got {commit!r}"
        )

    time_limit = _require(data, "time_limit_minutes", int, path)
    if time_limit <= 0:
        raise ConfigError(f"{path}: time_limit_minutes must be positive")

    pass_score = _require(data, "pass_score", float, path)
    if not 0.0 <= pass_score <= 1.0:
        raise ConfigError(f"{path}: pass_score must be between 0.0 and 1.0")

    agent_raw = data.get("agent", {})
    if not isinstance(agent_raw, dict):
        raise ConfigError(f"{path}: [agent] must be a table")
    agent = AgentConfig(
        kind=str(agent_raw.get("kind", AgentConfig.kind)),
        model=str(agent_raw.get("model", AgentConfig.model)),
        max_turns=int(agent_raw.get("max_turns", AgentConfig.max_turns)),
        extra_args=tuple(str(a) for a in agent_raw.get("extra_args", ())),
    )

    grading_raw = data.get("grading", {})
    if not isinstance(grading_raw, dict):
        raise ConfigError(f"{path}: [grading] must be a table")
    grading = GradingConfig(
        entrypoint=str(grading_raw.get("entrypoint", GradingConfig.entrypoint)),
        timeout_minutes=int(
            grading_raw.get("timeout_minutes", GradingConfig.timeout_minutes)
        ),
    )

    image_raw = data.get("image", {})
    if not isinstance(image_raw, dict):
        raise ConfigError(f"{path}: [image] must be a table")

    secret_paths = tuple(
        str(p) for p in image_raw.get("secret_paths", DEFAULT_SECRET_PATHS)
    )

    return TaskConfig(
        id=task_id,
        version=str(_require(data, "version", str, path)),
        skill_tested=_require(data, "skill_tested", str, path),
        source_repo=_require(data, "source_repo", str, path),
        source_commit=commit,
        source_license=_require(data, "source_license", str, path),
        time_limit_minutes=time_limit,
        pass_score=pass_score,
        dir=directory,
        workdir=str(image_raw.get("workdir", "/workspace")),
        user=str(image_raw.get("user", "agent")),
        agent=agent,
        grading=grading,
        secret_paths=secret_paths,
    )
