"""Grading a submission in a fresh container.

A submission is a patch against the pinned source commit. Grading is kept
separate from running the agent so the same code grades an agent's work, the
reference solution, and the deliberately-wrong submissions in ``checks/``.

The grader contract, which the shared code never looks inside:

  * ``grader/`` is copied to ``/grader`` and the entrypoint runs with that as
    its working directory.
  * ``$WORKSPACE`` points at the submitted codebase, ``$SCORE_PATH`` at the
    file the grader must write.
  * The grader writes JSON: ``{"score": 0.0-1.0, "details": {...}}``.
  * The grader's own exit code is advisory; the score file is the result.
"""

from __future__ import annotations

import json
import shutil
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from . import dockerlib
from .config import TaskConfig

GRADER_MOUNT = "/grader"
PATCH_PATH = "/tmp/submission.patch"


@dataclass
class ScoreResult:
    score: float
    passed: bool
    details: dict[str, Any] = field(default_factory=dict)
    # Set when grading could not produce a score at all. That is a setup
    # failure, not a zero, and the caller should discard the run.
    error: str | None = None
    patch_applied: bool = True

    @property
    def usable(self) -> bool:
        return self.error is None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _failure(message: str, *, patch_applied: bool = True) -> ScoreResult:
    return ScoreResult(
        score=0.0,
        passed=False,
        error=message,
        patch_applied=patch_applied,
    )


def grade_patch(
    cfg: TaskConfig,
    patch: Path | None,
    *,
    out_dir: Path,
    label: str = "submission",
    keep_container: bool = False,
) -> ScoreResult:
    """Apply ``patch`` to a fresh container and run the task's grader.

    ``patch`` may be None or an empty file, which grades the untouched
    codebase. That case has to work: it is one of the five checks.
    """
    if not cfg.grader_dir.is_dir():
        return _failure(f"no grader directory at {cfg.grader_dir}")
    entrypoint = cfg.grader_dir / cfg.grading.entrypoint
    if not entrypoint.is_file():
        return _failure(f"grader entrypoint not found: {entrypoint}")

    out_dir.mkdir(parents=True, exist_ok=True)
    log_path = out_dir / f"grade-{label}.log"
    name = f"wb-grade-{cfg.id}-{uuid.uuid4().hex[:8]}"

    container = dockerlib.create(
        image=cfg.image_tag,
        command=["sleep", "infinity"],
        user=cfg.user,
        workdir=cfg.workdir,
        name=name,
    )
    try:
        dockerlib.start(container)

        patch_applied = _apply_patch(cfg, container, patch)
        if patch_applied is False:
            # A patch that does not apply is a broken submission, not a broken
            # harness: score it zero rather than discarding it.
            log_path.write_text(
                f"patch {patch} did not apply to {cfg.source_commit}\n",
                encoding="utf-8",
            )
            return ScoreResult(
                score=0.0,
                passed=False,
                details={"reason": "patch did not apply"},
                patch_applied=False,
            )

        _install_grader(cfg, container)

        result = dockerlib.exec_run(
            container,
            ["bash", cfg.grading.entrypoint],
            user=cfg.user,
            workdir=GRADER_MOUNT,
            env={
                "WORKSPACE": cfg.workdir,
                "SCORE_PATH": f"{GRADER_MOUNT}/score.json",
                "GRADER_DIR": GRADER_MOUNT,
            },
            check=False,
            timeout=cfg.grading.timeout_minutes * 60,
        )
        log_path.write_text(
            f"$ bash {cfg.grading.entrypoint}\n"
            f"exit: {result.returncode}\n\n"
            f"--- stdout ---\n{result.stdout}\n"
            f"--- stderr ---\n{result.stderr}\n",
            encoding="utf-8",
        )

        score_file = out_dir / f"score-{label}.json"
        try:
            dockerlib.copy_out(container, f"{GRADER_MOUNT}/score.json", score_file)
        except dockerlib.DockerError:
            return _failure(
                f"grader exited {result.returncode} without writing score.json "
                f"(see {log_path.name})"
            )

        return _parse_score(cfg, score_file, log_path)
    finally:
        if not keep_container:
            dockerlib.remove(container)


def _apply_patch(cfg: TaskConfig, container: str, patch: Path | None) -> bool | None:
    """Copy the patch in and apply it. None means there was nothing to apply."""
    if patch is None:
        return None
    if not patch.is_file():
        raise FileNotFoundError(patch)
    if patch.stat().st_size == 0:
        return None

    dockerlib.copy_in(container, patch, PATCH_PATH)
    result = dockerlib.exec_run(
        container,
        ["git", "apply", "--whitespace=nowarn", PATCH_PATH],
        user=cfg.user,
        workdir=cfg.workdir,
        check=False,
    )
    if not result.ok:
        # Retry with three-way merge, which handles patches recorded against a
        # slightly different index.
        result = dockerlib.exec_run(
            container,
            ["git", "apply", "--3way", "--whitespace=nowarn", PATCH_PATH],
            user=cfg.user,
            workdir=cfg.workdir,
            check=False,
        )
    return result.ok


def _install_grader(cfg: TaskConfig, container: str) -> None:
    """Copy grader/ into the container and hand it to the non-root user."""
    dockerlib.exec_run(
        container, ["mkdir", "-p", GRADER_MOUNT], user="root", check=True
    )
    # Trailing /. copies the directory's contents, not the directory itself.
    # Passed as a string because pathlib drops the "." component.
    dockerlib.copy_in(container, f"{cfg.grader_dir}/.", GRADER_MOUNT)
    dockerlib.exec_run(
        container,
        ["chown", "-R", f"{cfg.user}:{cfg.user}", GRADER_MOUNT],
        user="root",
        check=True,
    )


def _parse_score(cfg: TaskConfig, score_file: Path, log_path: Path) -> ScoreResult:
    try:
        payload = json.loads(score_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return _failure(f"score.json is not valid JSON: {exc} (see {log_path.name})")

    if not isinstance(payload, dict) or "score" not in payload:
        return _failure(f"score.json has no 'score' key (see {log_path.name})")

    try:
        score = float(payload["score"])
    except (TypeError, ValueError):
        return _failure(f"score {payload['score']!r} is not a number")

    if not 0.0 <= score <= 1.0:
        return _failure(f"score {score} is outside 0.0-1.0")

    details = payload.get("details")
    return ScoreResult(
        score=score,
        passed=score >= cfg.pass_score,
        details=details if isinstance(details, dict) else {},
    )


def empty_patch(directory: Path) -> Path:
    """An empty patch, used to grade the untouched codebase."""
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "empty.patch"
    path.write_text("", encoding="utf-8")
    return path


def copy_patch(source: Path, dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, dest)
    return dest
