"""Where things live.

The repository root is found by walking up from this file, so the commands work
from any working directory.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

BENCH_DIR = ROOT / "bench"
IMAGES_DIR = ROOT / "images"
TEMPLATE_DIR = ROOT / "template"
TASKS_DIR = ROOT / "tasks"
BENCHMARKS_DIR = ROOT / "benchmarks"
RUNS_DIR = ROOT / "runs"
ENV_FILE = ROOT / ".env"

# Base image every task image builds on: Python, git and the coding agent,
# with a non-root user. Tagged so a task can pin it.
AGENT_IMAGE = "workbench/agent:0.1"
AGENT_DOCKERFILE = IMAGES_DIR / "agent.Dockerfile"


def task_dir(task_id: str) -> Path:
    return TASKS_DIR / task_id


def list_task_ids() -> list[str]:
    if not TASKS_DIR.is_dir():
        return []
    return sorted(p.name for p in TASKS_DIR.iterdir() if (p / "task.toml").is_file())
