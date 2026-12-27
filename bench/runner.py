"""Running one trial: agent in a container, then a graded submission.

Everything specific to a task comes from its ``task.toml``. The only thing this
module knows about a task is where its folder is.
"""

from __future__ import annotations

import json
import platform
import shlex
import subprocess
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import credentials, dockerlib, grading, images
from .config import TaskConfig
from .paths import AGENT_IMAGE, RUNS_DIR

SCHEMA_VERSION = 1

# Outside the workspace, so the prompt never shows up in the agent's diff.
PROMPT_PATH = "/tmp/prompt.md"
PATCH_PATH = "/tmp/submission.patch"

# The exit code GNU timeout uses when it had to kill the command.
TIMEOUT_EXIT = 124


@dataclass
class AgentOutcome:
    exit_code: int
    timed_out: bool
    wall_seconds: float
    turns: int | None = None
    cost_usd: float | None = None
    api_duration_ms: int | None = None
    session_id: str | None = None
    result_text: str | None = None
    agent_error: str | None = None


@dataclass
class RunRecord:
    run_id: str
    status: str
    outcome: AgentOutcome
    score: grading.ScoreResult
    meta: dict[str, Any] = field(default_factory=dict)

    @property
    def dir(self) -> Path:
        return Path(self.meta["run_dir"])


def new_run_dir(cfg: TaskConfig, *, root: Path = RUNS_DIR) -> tuple[str, Path]:
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    run_id = f"{stamp}-{uuid.uuid4().hex[:6]}"
    path = root / cfg.id / run_id
    path.mkdir(parents=True, exist_ok=False)
    return run_id, path


def agent_command(cfg: TaskConfig) -> list[str]:
    """The agent invocation, as a single shell string for the container."""
    flags = [
        "--output-format",
        "stream-json",
        "--verbose",
        "--model",
        cfg.agent.model,
        "--max-turns",
        str(cfg.agent.max_turns),
        "--permission-mode",
        "bypassPermissions",
        *cfg.agent.extra_args,
    ]
    seconds = cfg.time_limit_minutes * 60
    inner = shlex.join(["claude", "-p", *flags])
    return [
        "bash",
        "-c",
        f"timeout -k 15 {seconds} {inner} < {PROMPT_PATH}",
    ]


def run_trial(
    cfg: TaskConfig,
    *,
    rebuild: bool = False,
    skip_grading: bool = False,
    prompt_override: Path | None = None,
    runs_root: Path = RUNS_DIR,
) -> RunRecord:
    docker_version = dockerlib.require_daemon()
    env = credentials.agent_env()

    images.build_task_image(cfg, rebuild=rebuild)
    leaks = images.check_for_leaks(cfg)
    if not leaks.clean:
        raise RuntimeError(
            "the task image contains files the agent must not see: "
            + ", ".join(leaks.found)
            + "\nCheck the task's .dockerignore and Dockerfile."
        )

    # An overridden prompt is for exploring a task idea. It is recorded in
    # run.json so such a run can never be counted as a trial of the task.
    prompt_source = prompt_override or cfg.prompt_path
    if not prompt_source.is_file():
        raise FileNotFoundError(f"no prompt at {prompt_source}")

    run_id, run_dir = new_run_dir(cfg, root=runs_root)
    prompt_copy = run_dir / "prompt.md"
    prompt_copy.write_bytes(prompt_source.read_bytes())

    transcript = run_dir / "transcript.jsonl"
    stderr_log = run_dir / "agent.stderr.log"
    patch_path = run_dir / "submission.patch"

    name = f"wb-run-{cfg.id}-{run_id}"
    container = dockerlib.create(
        image=cfg.image_tag,
        command=["sleep", "infinity"],
        user=cfg.user,
        workdir=cfg.workdir,
        name=name,
    )

    status = "scored"
    setup_error: str | None = None
    try:
        dockerlib.start(container)
        agent_version = _agent_version(cfg, container)
        dockerlib.copy_in(container, prompt_source, PROMPT_PATH)

        started = time.monotonic()
        started_at = datetime.now(UTC).isoformat()
        try:
            exit_code = dockerlib.exec_stream(
                container,
                agent_command(cfg),
                stdout_path=transcript,
                stderr_path=stderr_log,
                user=cfg.user,
                workdir=cfg.workdir,
                env=env,
                # Grace beyond the in-container timeout, so a hung docker exec
                # is still bounded.
                timeout=cfg.time_limit_minutes * 60 + 120,
            )
        except subprocess.TimeoutExpired:
            exit_code = TIMEOUT_EXIT
        wall = time.monotonic() - started

        outcome = _summarise_transcript(transcript, exit_code, wall)
        _capture_patch(cfg, container, patch_path)
    except Exception as exc:  # noqa: BLE001 - recorded, then re-raised below
        status = "setup_failure"
        setup_error = str(exc)
        outcome = AgentOutcome(
            exit_code=-1, timed_out=False, wall_seconds=0.0, agent_error=str(exc)
        )
        started_at = datetime.now(UTC).isoformat()
    finally:
        dockerlib.remove(container)

    if status == "setup_failure":
        score = grading.ScoreResult(
            score=0.0, passed=False, error=setup_error, patch_applied=False
        )
    elif skip_grading:
        score = grading.ScoreResult(
            score=0.0, passed=False, error="grading skipped (--no-grade)"
        )
        status = "ungraded"
    else:
        score = grading.grade_patch(cfg, patch_path, out_dir=run_dir)
        if not score.usable:
            status = "setup_failure"

    meta = {
        "schema_version": SCHEMA_VERSION,
        "run_id": run_id,
        "run_dir": str(run_dir),
        "started_at": started_at,
        "finished_at": datetime.now(UTC).isoformat(),
        "task": cfg.identity(),
        # False means the prompt came from somewhere other than the task, so
        # this run is an experiment and not a trial of task_version.
        "is_trial": prompt_override is None,
        "prompt_source": str(prompt_source),
        "agent": {
            "kind": cfg.agent.kind,
            "version": agent_version if status != "setup_failure" else None,
            "model": cfg.agent.model,
            "max_turns": cfg.agent.max_turns,
            "credential": credentials.describe(env),
            "command": agent_command(cfg)[-1],
        },
        "environment": {
            "docker_version": docker_version,
            "base_image": AGENT_IMAGE,
            "host_platform": platform.platform(),
        },
    }

    record = RunRecord(
        run_id=run_id,
        status=status,
        outcome=outcome,
        score=score,
        meta=meta,
    )
    _write_record(run_dir / "run.json", record)
    return record


def _agent_version(cfg: TaskConfig, container: str) -> str:
    result = dockerlib.exec_run(
        container, ["claude", "--version"], user=cfg.user, check=False
    )
    return result.stdout.strip() or "unknown"


def _capture_patch(cfg: TaskConfig, container: str, dest: Path) -> None:
    """Record everything the agent changed, including new files."""
    dockerlib.exec_run(
        container, ["git", "add", "-A"], user=cfg.user, workdir=cfg.workdir, check=False
    )
    dockerlib.exec_run(
        container,
        [
            "bash",
            "-c",
            f"git diff --cached --binary > {PATCH_PATH}",
        ],
        user=cfg.user,
        workdir=cfg.workdir,
        check=False,
    )
    try:
        dockerlib.copy_out(container, PATCH_PATH, dest)
    except dockerlib.DockerError:
        dest.write_text("", encoding="utf-8")


def _summarise_transcript(
    transcript: Path, exit_code: int, wall: float
) -> AgentOutcome:
    """Pull turns, cost and duration out of the stream-json result message."""
    outcome = AgentOutcome(
        exit_code=exit_code,
        timed_out=exit_code == TIMEOUT_EXIT,
        wall_seconds=round(wall, 1),
    )
    if not transcript.is_file():
        return outcome

    final: dict[str, Any] | None = None
    with transcript.open(encoding="utf-8", errors="replace") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(event, dict) and event.get("type") == "result":
                final = event

    if final is None:
        return outcome

    outcome.turns = final.get("num_turns")
    cost = final.get("total_cost_usd")
    outcome.cost_usd = float(cost) if isinstance(cost, (int, float)) else None
    duration = final.get("duration_ms")
    outcome.api_duration_ms = int(duration) if isinstance(duration, int) else None
    outcome.session_id = final.get("session_id")
    result_text = final.get("result")
    if isinstance(result_text, str):
        outcome.result_text = result_text[:4000]
    if final.get("is_error"):
        outcome.agent_error = final.get("subtype") or "agent reported an error"
    return outcome


def _write_record(path: Path, record: RunRecord) -> None:
    payload = dict(record.meta)
    payload["status"] = record.status
    payload["outcome"] = {
        "exit_code": record.outcome.exit_code,
        "timed_out": record.outcome.timed_out,
        "wall_seconds": record.outcome.wall_seconds,
        "turns": record.outcome.turns,
        "cost_usd": record.outcome.cost_usd,
        "api_duration_ms": record.outcome.api_duration_ms,
        "session_id": record.outcome.session_id,
        "result_text": record.outcome.result_text,
        "agent_error": record.outcome.agent_error,
    }
    payload["score"] = record.score.to_dict()
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
