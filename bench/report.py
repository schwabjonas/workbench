"""Combining scores from many runs.

A pass rate is only meaningful next to the conditions that produced it, so runs
are grouped by task version *and* model: a score from one task version cannot
be compared with a score from another, and a rate that silently mixed two
models would be worse than no number at all.

Three kinds of run are deliberately excluded from the denominator:

  * experiments, where the prompt did not come from the task,
  * setup failures, where the container or the grader broke rather than the
    agent, which the plan says to fix and discard,
  * ungraded runs from ``bench run --no-grade``.

Each is counted and shown separately, because silently dropping runs is how a
pass rate starts lying.
"""

from __future__ import annotations

import json
import statistics
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .paths import RUNS_DIR

SUPPORTED_SCHEMA = 1


@dataclass(frozen=True)
class RunSummary:
    path: Path
    task_id: str
    task_version: str
    model: str
    agent_version: str | None
    status: str
    is_trial: bool
    passed: bool
    score: float | None
    cost_usd: float | None
    wall_seconds: float | None
    turns: int | None
    timed_out: bool
    started_at: str
    note: str | None = None

    @property
    def counts_as_trial(self) -> bool:
        return self.is_trial and self.status == "scored"


@dataclass
class Group:
    """Runs sharing a task version and model: the unit a rate is reported for."""

    task_id: str
    task_version: str
    model: str
    trials: list[RunSummary] = field(default_factory=list)
    discarded: list[RunSummary] = field(default_factory=list)
    ungraded: list[RunSummary] = field(default_factory=list)
    experiments: list[RunSummary] = field(default_factory=list)
    agent_versions: set[str] = field(default_factory=set)

    @property
    def n(self) -> int:
        return len(self.trials)

    @property
    def passed(self) -> int:
        return sum(1 for run in self.trials if run.passed)

    @property
    def pass_rate(self) -> float | None:
        return self.passed / self.n if self.n else None

    @property
    def mean_score(self) -> float | None:
        scores = [r.score for r in self.trials if r.score is not None]
        return statistics.fmean(scores) if scores else None

    @property
    def total_cost(self) -> float | None:
        costs = [r.cost_usd for r in self.trials if r.cost_usd is not None]
        # Subscription auth often reports no cost at all; absent is not zero.
        return sum(costs) if costs else None

    @property
    def mean_cost(self) -> float | None:
        costs = [r.cost_usd for r in self.trials if r.cost_usd is not None]
        return statistics.fmean(costs) if costs else None

    @property
    def mean_wall(self) -> float | None:
        walls = [r.wall_seconds for r in self.trials if r.wall_seconds is not None]
        return statistics.fmean(walls) if walls else None

    @property
    def timed_out(self) -> int:
        return sum(1 for run in self.trials if run.timed_out)

    def warnings(self) -> list[str]:
        """Things a reader of the pass rate needs to know about it."""
        notes: list[str] = []
        if self.n == 0:
            notes.append("no usable trials")
            return notes

        if len(self.agent_versions) > 1:
            shown = ", ".join(sorted(self.agent_versions))
            notes.append(
                f"trials span {len(self.agent_versions)} agent versions "
                f"({shown}); the rate mixes conditions"
            )
        if self.discarded:
            notes.append(
                f"{len(self.discarded)} run(s) discarded as setup failures, not counted"
            )
        if self.timed_out:
            notes.append(f"{self.timed_out} of {self.n} trials hit the time limit")

        # Straight from the plan: a task nobody fails measures nothing, and a
        # task nobody passes is more likely broken than hard.
        if self.passed == self.n:
            notes.append(f"all {self.n} trials passed - the task is probably too easy")
        elif self.passed == 0:
            notes.append(
                f"all {self.n} trials failed - check for a task fault before "
                "blaming the agent"
            )
        return notes


def _as_float(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) else None


def load_run(path: Path) -> RunSummary | None:
    """Read one run.json. A record we cannot trust is skipped, not guessed at."""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None

    schema = payload.get("schema_version")
    if schema != SUPPORTED_SCHEMA:
        return RunSummary(
            path=path,
            task_id=str(payload.get("task", {}).get("task_id", "?")),
            task_version="?",
            model="?",
            agent_version=None,
            status="unreadable",
            is_trial=False,
            passed=False,
            score=None,
            cost_usd=None,
            wall_seconds=None,
            turns=None,
            timed_out=False,
            started_at="",
            note=f"unsupported schema_version {schema!r}",
        )

    task = payload.get("task", {})
    agent = payload.get("agent", {})
    outcome = payload.get("outcome", {})
    score = payload.get("score", {})

    return RunSummary(
        path=path,
        task_id=str(task.get("task_id", "?")),
        task_version=str(task.get("task_version", "?")),
        model=str(agent.get("model", "?")),
        agent_version=agent.get("version"),
        status=str(payload.get("status", "?")),
        # Older records predate the flag; absent means it was a real trial.
        is_trial=bool(payload.get("is_trial", True)),
        passed=bool(score.get("passed", False)),
        score=_as_float(score.get("score")),
        cost_usd=_as_float(outcome.get("cost_usd")),
        wall_seconds=_as_float(outcome.get("wall_seconds")),
        turns=outcome.get("turns") if isinstance(outcome.get("turns"), int) else None,
        timed_out=bool(outcome.get("timed_out", False)),
        started_at=str(payload.get("started_at", "")),
    )


def load_runs(runs_root: Path = RUNS_DIR) -> list[RunSummary]:
    if not runs_root.is_dir():
        return []
    runs = [load_run(path) for path in sorted(runs_root.glob("*/*/run.json"))]
    return [run for run in runs if run is not None]


def load_benchmark(path: Path) -> dict[str, str]:
    """Return {task_id: version} for a benchmark manifest."""
    with path.open("rb") as handle:
        data = tomllib.load(handle)
    entries = data.get("tasks", [])
    return {
        str(entry["id"]): str(entry.get("version", "?"))
        for entry in entries
        if isinstance(entry, dict) and "id" in entry
    }


def aggregate(runs: list[RunSummary]) -> list[Group]:
    groups: dict[tuple[str, str, str], Group] = {}
    for run in runs:
        key = (run.task_id, run.task_version, run.model)
        group = groups.get(key)
        if group is None:
            group = Group(
                task_id=run.task_id, task_version=run.task_version, model=run.model
            )
            groups[key] = group

        if not run.is_trial:
            group.experiments.append(run)
            continue
        if run.status == "ungraded":
            group.ungraded.append(run)
            continue
        if run.status != "scored":
            group.discarded.append(run)
            continue

        group.trials.append(run)
        if run.agent_version:
            group.agent_versions.add(run.agent_version)

    return sorted(groups.values(), key=lambda g: (g.task_id, g.task_version, g.model))


def format_report(
    groups: list[Group],
    *,
    benchmark: dict[str, str] | None = None,
    benchmark_name: str = "",
) -> str:
    if not groups:
        return (
            "no runs yet.\n"
            "Run one with: bench run <task-id>\n"
            "A pass rate needs trials; there is nothing to combine."
        )

    task_width = max(max(len(g.task_id) for g in groups), len("task"))
    model_width = max(max(len(g.model) for g in groups), len("model"))

    lines: list[str] = []
    if benchmark_name:
        lines.append(f"benchmark {benchmark_name}")
        lines.append("")

    # Each cell is built as a plain string and padded once, so a wide value
    # such as "5/5 (100%)" cannot shift the columns after it.
    rate_width = 10
    score_width = 10
    cost_width = 9
    time_width = 9

    header = (
        f"{'task':<{task_width}}  {'ver':<5}  {'model':<{model_width}}  "
        f"{'n':>3}  {'pass rate':>{rate_width}}  {'mean score':>{score_width}}  "
        f"{'mean cost':>{cost_width}}  {'mean time':>{time_width}}"
    )
    lines.append(header)
    lines.append("-" * len(header))

    for group in groups:
        if group.pass_rate is None:
            rate = "-"
        else:
            rate = f"{group.passed}/{group.n} ({group.pass_rate * 100:.0f}%)"
        score = "-" if group.mean_score is None else f"{group.mean_score:.3f}"
        cost = "-" if group.mean_cost is None else f"${group.mean_cost:.4f}"
        wall = "-" if group.mean_wall is None else f"{group.mean_wall:.0f}s"
        lines.append(
            f"{group.task_id:<{task_width}}  {group.task_version:<5}  "
            f"{group.model:<{model_width}}  {group.n:>3}  "
            f"{rate:>{rate_width}}  {score:>{score_width}}  "
            f"{cost:>{cost_width}}  {wall:>{time_width}}"
        )

    lines.append("")
    lines.append("n is the number of usable trials. Always read the rate next to it.")

    notes: list[str] = []
    for group in groups:
        label = f"{group.task_id} v{group.task_version} / {group.model}"
        for warning in group.warnings():
            notes.append(f"  {label}: {warning}")
        if benchmark is not None:
            expected = benchmark.get(group.task_id)
            if expected is None:
                notes.append(f"  {label}: not listed in the benchmark manifest")
            elif expected != group.task_version:
                notes.append(
                    f"  {label}: manifest pins v{expected}; these runs are not "
                    "part of that benchmark"
                )
        if group.experiments:
            notes.append(
                f"  {label}: {len(group.experiments)} experiment(s) with an "
                "overridden prompt, excluded"
            )
        if group.ungraded:
            notes.append(f"  {label}: {len(group.ungraded)} ungraded run(s), excluded")

    if notes:
        lines.append("")
        lines.append("notes:")
        lines.extend(notes)

    total_cost = [g.total_cost for g in groups if g.total_cost is not None]
    if total_cost:
        lines.append("")
        lines.append(f"total recorded cost across trials: ${sum(total_cost):.4f}")

    return "\n".join(lines)


def to_json(groups: list[Group]) -> str:
    payload = [
        {
            "task_id": g.task_id,
            "task_version": g.task_version,
            "model": g.model,
            "agent_versions": sorted(g.agent_versions),
            "trials": g.n,
            "passed": g.passed,
            "pass_rate": g.pass_rate,
            "mean_score": g.mean_score,
            "mean_cost_usd": g.mean_cost,
            "total_cost_usd": g.total_cost,
            "mean_wall_seconds": g.mean_wall,
            "timed_out": g.timed_out,
            "discarded": len(g.discarded),
            "ungraded": len(g.ungraded),
            "experiments": len(g.experiments),
            "warnings": g.warnings(),
        }
        for g in groups
    ]
    return json.dumps(payload, indent=2)
