"""The ``bench`` command line.

Subcommands take a task id and read everything else from that task's
``task.toml``. Nothing here is specific to any task.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import (
    check,
    config,
    credentials,
    dockerlib,
    grading,
    images,
    newtask,
    report,
    runner,
)
from .paths import BENCHMARKS_DIR, RUNS_DIR, list_task_ids


def _resolve(task_id: str) -> config.TaskConfig:
    try:
        return config.load(task_id)
    except config.ConfigError as exc:
        known = ", ".join(list_task_ids()) or "none yet"
        raise SystemExit(f"error: {exc}\nknown tasks: {known}") from exc


def cmd_new(args: argparse.Namespace) -> int:
    dest = newtask.create(args.task_id)
    print(f"created {dest}")
    print("next: fill in task.toml, then write prompt.md, grader/ and checks/")
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    ids = list_task_ids()
    if not ids:
        print("no tasks yet - run: bench new <task-id>")
        return 0
    width = max(len(i) for i in ids)
    for task_id in ids:
        cfg = config.load(task_id)
        print(f"{task_id:<{width}}  v{cfg.version}  {cfg.skill_tested}")
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    ids = [args.task_id] if args.task_id else list_task_ids()
    if not ids:
        print("no tasks to validate")
        return 0

    failures = 0
    for task_id in ids:
        try:
            cfg = config.load(task_id)
        except config.ConfigError as exc:
            print(f"FAIL {task_id}: {exc}")
            failures += 1
            continue

        problems = []
        for required in ("Dockerfile", "prompt.md", ".dockerignore"):
            if not (cfg.dir / required).exists():
                problems.append(f"missing {required}")
        if not cfg.grader_dir.is_dir():
            problems.append("missing grader/")
        elif not (cfg.grader_dir / cfg.grading.entrypoint).is_file():
            problems.append(f"missing grader/{cfg.grading.entrypoint}")

        try:
            check.load_expectations(cfg)
        except config.ConfigError as exc:
            problems.append(str(exc).replace(str(cfg.dir) + "/", ""))

        if problems:
            print(f"FAIL {task_id}: " + "; ".join(problems))
            failures += 1
        else:
            print(f"ok   {task_id}  v{cfg.version}  @{cfg.source_commit[:12]}")
    return 1 if failures else 0


def cmd_build(args: argparse.Namespace) -> int:
    dockerlib.require_daemon()
    cfg = _resolve(args.task_id)
    tag = images.build_task_image(cfg, rebuild=args.rebuild)
    print(f"built {tag}")

    leaks = images.check_for_leaks(cfg)
    if leaks.clean:
        print(f"leak check: clean (looked for {', '.join(cfg.secret_paths)})")
        return 0
    print("leak check: FAILED - the agent can see:", file=sys.stderr)
    for path in leaks.found:
        print(f"  {path}", file=sys.stderr)
    return 1


def cmd_run(args: argparse.Namespace) -> int:
    cfg = _resolve(args.task_id)
    try:
        record = runner.run_trial(
            cfg,
            rebuild=args.rebuild,
            skip_grading=args.no_grade,
            prompt_override=Path(args.prompt) if args.prompt else None,
        )
    except credentials.MissingCredential as exc:
        raise SystemExit(f"error: {exc}") from exc

    print(f"\nrun {record.run_id}  [{record.status}]")
    print(f"  dir       {record.dir}")
    out = record.outcome
    print(f"  agent     exit={out.exit_code} timed_out={out.timed_out}")
    print(f"  wall      {out.wall_seconds}s  turns={out.turns}")
    if out.cost_usd is not None:
        print(f"  cost      ${out.cost_usd:.4f}")
    if out.agent_error:
        print(f"  agent err {out.agent_error}")
    if record.score.error:
        print(f"  grading   ERROR: {record.score.error}")
    else:
        verdict = "PASS" if record.score.passed else "FAIL"
        print(
            f"  score     {record.score.score:.3f} "
            f"(pass >= {cfg.pass_score}) -> {verdict}"
        )
    return 0 if record.status != "setup_failure" else 1


def cmd_grade(args: argparse.Namespace) -> int:
    dockerlib.require_daemon()
    cfg = _resolve(args.task_id)
    images.build_task_image(cfg)

    out_dir = Path(args.out) if args.out else RUNS_DIR / cfg.id / "_grade"
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.patch:
        patch: Path | None = Path(args.patch)
        if not patch.is_file():
            raise SystemExit(f"error: no patch at {patch}")
        label = patch.stem
    else:
        patch = None
        label = "untouched"

    result = grading.grade_patch(cfg, patch, out_dir=out_dir, label=label)
    print(json.dumps(result.to_dict(), indent=2))
    if result.error:
        return 1
    return 0 if result.passed else 2


def cmd_check(args: argparse.Namespace) -> int:
    dockerlib.require_daemon()
    cfg = _resolve(args.task_id)
    images.build_task_image(cfg)

    out_dir = Path(args.out) if args.out else RUNS_DIR / cfg.id / "_check"
    results = check.run_check(cfg, out_dir=out_dir, jobs=args.jobs, only=args.only)
    print(check.format_report(cfg, results))
    print(f"\nlogs and score files: {out_dir}")
    return 0 if all(r.ok for r in results) else 1


def cmd_report(args: argparse.Namespace) -> int:
    runs = report.load_runs(Path(args.runs) if args.runs else RUNS_DIR)
    if args.task_id:
        runs = [r for r in runs if r.task_id == args.task_id]

    groups = report.aggregate(runs)

    manifest: dict[str, str] | None = None
    manifest_name = ""
    if args.benchmark:
        path = Path(args.benchmark)
        if not path.is_file():
            path = BENCHMARKS_DIR / args.benchmark
        if not path.is_file():
            raise SystemExit(f"error: no benchmark manifest at {args.benchmark}")
        manifest = report.load_benchmark(path)
        manifest_name = path.stem

    if args.json:
        print(report.to_json(groups))
    else:
        print(
            report.format_report(
                groups, benchmark=manifest, benchmark_name=manifest_name
            )
        )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bench",
        description="Author AI coding tasks and run them as a benchmark.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_new = sub.add_parser("new", help="create a task folder from the template")
    p_new.add_argument("task_id")
    p_new.set_defaults(func=cmd_new)

    p_list = sub.add_parser("list", help="list tasks")
    p_list.set_defaults(func=cmd_list)

    p_val = sub.add_parser("validate", help="check task.toml and required files")
    p_val.add_argument("task_id", nargs="?")
    p_val.set_defaults(func=cmd_validate)

    p_build = sub.add_parser("build", help="build a task image and check for leaks")
    p_build.add_argument("task_id")
    p_build.add_argument("--rebuild", action="store_true")
    p_build.set_defaults(func=cmd_build)

    p_run = sub.add_parser("run", help="run one trial and grade it")
    p_run.add_argument("task_id")
    p_run.add_argument("--rebuild", action="store_true")
    p_run.add_argument(
        "--no-grade",
        action="store_true",
        help="run the agent but skip grading (for exploring a task idea)",
    )
    p_run.add_argument(
        "--prompt",
        help="use this prompt instead of the task's; the run is recorded as an "
        "experiment, not a trial",
    )
    p_run.set_defaults(func=cmd_run)

    p_grade = sub.add_parser("grade", help="grade a patch without running the agent")
    p_grade.add_argument("task_id")
    p_grade.add_argument(
        "--patch", help="patch to apply; omit to grade the untouched codebase"
    )
    p_grade.add_argument("--out", help="directory for score and log output")
    p_grade.set_defaults(func=cmd_grade)

    p_check = sub.add_parser(
        "check",
        help="grade every declared submission and compare with its expectation",
    )
    p_check.add_argument("task_id")
    p_check.add_argument(
        "--jobs",
        type=int,
        default=1,
        help="grade this many submissions at once (each needs its own container)",
    )
    p_check.add_argument("--only", help="check a single submission by name")
    p_check.add_argument("--out", help="directory for score and log output")
    p_check.set_defaults(func=cmd_check)

    p_report = sub.add_parser(
        "report", help="pass rate, trials, cost and time for each task"
    )
    p_report.add_argument("task_id", nargs="?", help="limit to one task")
    p_report.add_argument(
        "--benchmark",
        help="a manifest in benchmarks/, to flag runs that are not part of it",
    )
    p_report.add_argument("--runs", help="read runs from this directory")
    p_report.add_argument("--json", action="store_true")
    p_report.set_defaults(func=cmd_report)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (dockerlib.DockerError, config.ConfigError, FileNotFoundError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\ninterrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
