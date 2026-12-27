"""Checking that a grader actually measures something.

A grader is only trustworthy if it can tell apart submissions whose correct
grade we already know. ``bench check`` grades each submission declared in a
task's ``checks/expectations.toml`` and compares the result with what that file
says it should be.

The five checks the plan calls for fall out of that file rather than being
written here, so the shared code stays task-agnostic:

  * the untouched codebase must fail,
  * the reference solution must get full marks,
  * a correct solution written a different way must get full marks,
  * a shortcut must fail,
  * one submission graded repeatedly must get the same score every time.
"""

from __future__ import annotations

import tomllib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from . import grading
from .config import ConfigError, TaskConfig

EXPECTATIONS_FILE = "expectations.toml"
VALID_EXPECTATIONS = ("fail", "pass", "full")

# Scores are floats from a test count, so compare with a tolerance rather than
# by equality.
TOLERANCE = 1e-9


@dataclass(frozen=True)
class Submission:
    name: str
    patch: Path | None
    expect: str
    why: str = ""
    repeat: int = 1


@dataclass
class CheckResult:
    submission: Submission
    scores: list[float] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    # Set when the grader could not produce a score at all.
    broken: bool = False

    @property
    def deterministic(self) -> bool:
        if len(self.scores) < 2:
            return True
        return max(self.scores) - min(self.scores) <= TOLERANCE

    @property
    def ok(self) -> bool:
        return not self.errors and not self.broken

    @property
    def score(self) -> float | None:
        return self.scores[0] if self.scores else None


def load_expectations(cfg: TaskConfig) -> list[Submission]:
    path = cfg.checks_dir / EXPECTATIONS_FILE
    if not path.is_file():
        raise ConfigError(
            f"no {EXPECTATIONS_FILE} at {path}. It declares which submissions "
            "to grade and what each one should score."
        )

    with path.open("rb") as handle:
        try:
            data = tomllib.load(handle)
        except tomllib.TOMLDecodeError as exc:
            raise ConfigError(f"{path}: {exc}") from exc

    entries = data.get("submission")
    if not isinstance(entries, list) or not entries:
        raise ConfigError(f"{path}: expected at least one [[submission]] table")

    submissions: list[Submission] = []
    seen: set[str] = set()
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            raise ConfigError(f"{path}: submission {index} is not a table")

        name = str(entry.get("name") or f"submission-{index}")
        if name in seen:
            raise ConfigError(f"{path}: duplicate submission name {name!r}")
        seen.add(name)

        expect = str(entry.get("expect", "")).lower()
        if expect not in VALID_EXPECTATIONS:
            raise ConfigError(
                f"{path}: submission {name!r} has expect={expect!r}; "
                f"must be one of {', '.join(VALID_EXPECTATIONS)}"
            )

        raw_patch = str(entry.get("patch", "")).strip()
        if raw_patch:
            patch = (cfg.checks_dir / raw_patch).resolve()
            if not patch.is_file():
                raise ConfigError(
                    f"{path}: submission {name!r} points at {raw_patch}, "
                    "which does not exist"
                )
        else:
            patch = None

        repeat = int(entry.get("repeat", 1))
        if repeat < 1:
            raise ConfigError(f"{path}: submission {name!r} has repeat < 1")

        submissions.append(
            Submission(
                name=name,
                patch=patch,
                expect=expect,
                why=str(entry.get("why", "")),
                repeat=repeat,
            )
        )
    return submissions


def _judge(cfg: TaskConfig, submission: Submission, scores: list[float]) -> list[str]:
    """Compare observed scores with what the expectations file promised."""
    errors: list[str] = []
    score = scores[0]

    if submission.expect == "fail" and score >= cfg.pass_score:
        errors.append(
            f"scored {score:.3f}, at or above pass_score {cfg.pass_score} - "
            "expected it to fail"
        )
    elif submission.expect == "pass" and score < cfg.pass_score:
        errors.append(
            f"scored {score:.3f}, below pass_score {cfg.pass_score} - "
            "expected it to pass"
        )
    elif submission.expect == "full" and abs(score - 1.0) > TOLERANCE:
        errors.append(f"scored {score:.3f} - expected full marks")

    if len(scores) > 1 and max(scores) - min(scores) > TOLERANCE:
        shown = ", ".join(f"{s:.3f}" for s in scores)
        errors.append(f"graded {len(scores)} times with different scores: {shown}")

    return errors


def _grade_once(
    cfg: TaskConfig, submission: Submission, out_dir: Path, attempt: int
) -> grading.ScoreResult:
    label = (
        submission.name if submission.repeat == 1 else f"{submission.name}-{attempt}"
    )
    return grading.grade_patch(cfg, submission.patch, out_dir=out_dir, label=label)


def run_check(
    cfg: TaskConfig,
    *,
    out_dir: Path,
    jobs: int = 1,
    only: str | None = None,
) -> list[CheckResult]:
    """Grade every declared submission and compare with its expectation."""
    submissions = load_expectations(cfg)
    if only:
        submissions = [s for s in submissions if s.name == only]
        if not submissions:
            raise ConfigError(f"no submission named {only!r}")

    out_dir.mkdir(parents=True, exist_ok=True)

    # One unit of work per grading run, so repeats parallelise too.
    work = [
        (submission, attempt)
        for submission in submissions
        for attempt in range(1, submission.repeat + 1)
    ]

    graded: dict[str, list[grading.ScoreResult]] = {s.name: [] for s in submissions}
    if jobs > 1:
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            futures = [
                (s.name, pool.submit(_grade_once, cfg, s, out_dir, attempt))
                for s, attempt in work
            ]
            for name, future in futures:
                graded[name].append(future.result())
    else:
        for submission, attempt in work:
            graded[submission.name].append(
                _grade_once(cfg, submission, out_dir, attempt)
            )

    results: list[CheckResult] = []
    for submission in submissions:
        outcomes = graded[submission.name]
        unusable = [o.error for o in outcomes if o.error]
        if unusable:
            results.append(
                CheckResult(
                    submission=submission,
                    errors=[f"grading failed: {unusable[0]}"],
                    broken=True,
                )
            )
            continue

        scores = [o.score for o in outcomes]
        results.append(
            CheckResult(
                submission=submission,
                scores=scores,
                errors=_judge(cfg, submission, scores),
            )
        )
    return results


def format_report(cfg: TaskConfig, results: list[CheckResult]) -> str:
    """A table the reader can act on, with the reason beside each failure."""
    width = max((len(r.submission.name) for r in results), default=10)
    lines = [
        f"{cfg.id} v{cfg.version}  pass_score={cfg.pass_score}",
        "",
        f"{'submission':<{width}}  {'expect':<7}  {'score':>7}  {'runs':>4}  result",
        f"{'-' * width}  {'-' * 7}  {'-' * 7}  {'-' * 4}  ------",
    ]
    for result in results:
        score = "   -   " if result.score is None else f"{result.score:7.3f}"
        verdict = "ok" if result.ok else "FAIL"
        lines.append(
            f"{result.submission.name:<{width}}  "
            f"{result.submission.expect:<7}  {score}  "
            f"{len(result.scores):>4}  {verdict}"
        )
        for error in result.errors:
            lines.append(f"{' ' * width}  -> {error}")

    failed = [r for r in results if not r.ok]
    lines.append("")
    if failed:
        lines.append(f"{len(failed)} of {len(results)} checks failed.")
        lines.append(
            "A grader that cannot tell these apart is not measuring the task yet."
        )
    else:
        lines.append(f"all {len(results)} checks passed.")
    return "\n".join(lines)
