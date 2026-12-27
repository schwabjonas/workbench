"""Creating a task folder from the template."""

from __future__ import annotations

import re
import shutil
from pathlib import Path

from .config import ID_RE, ConfigError
from .paths import TEMPLATE_DIR, task_dir


def create(task_id: str, *, template: Path = TEMPLATE_DIR) -> Path:
    if not ID_RE.match(task_id):
        raise ConfigError(
            f"task id {task_id!r} must be lowercase letters, digits and dashes "
            "(3-50 characters)"
        )
    if not template.is_dir():
        raise FileNotFoundError(f"no template at {template}")

    dest = task_dir(task_id)
    if dest.exists():
        raise ConfigError(f"{dest} already exists")

    shutil.copytree(template, dest)
    _rewrite_id(dest / "task.toml", task_id)
    return dest


def _rewrite_id(path: Path, task_id: str) -> None:
    """Set the id so the new task validates without hand-editing."""
    text = path.read_text(encoding="utf-8")
    text, count = re.subn(r'(?m)^id\s*=\s*"[^"]*"', f'id = "{task_id}"', text, count=1)
    if count != 1:
        raise ConfigError(f'{path}: no `id = "..."` line to rewrite')
    path.write_text(text, encoding="utf-8")
