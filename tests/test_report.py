"""Aggregating run records into a pass rate.

The dangerous failures here are quiet ones: counting a setup failure as an
agent failure, mixing two task versions into one rate, or reporting a rate
without the trial count beside it.
"""

from __future__ import annotations

import json

import pytest

from bench import report


def _write_run(
    runs_root,
    *,
    task_id: str = "sample-task",
    task_version: str = "1.0",
    model: str = "claude-opus-5",
    agent_version: str | None = "2.1.220",
    status: str = "scored",
    is_trial: bool = True,
    passed: bool = True,
    score: float | None = 1.0,
    cost_usd: float | None = 0.25,
    wall_seconds: float | None = 120.0,
    timed_out: bool = False,
    schema_version: int = 1,
    run_id: str | None = None,
):
    run_id = run_id or f"run-{len(list(runs_root.glob('*/*/run.json')))}"
    directory = runs_root / task_id / run_id
    directory.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": schema_version,
        "run_id": run_id,
        "status": status,
        "is_trial": is_trial,
        "started_at": "2026-12-27T12:00:00+00:00",
        "task": {"task_id": task_id, "task_version": task_version},
        "agent": {"model": model, "version": agent_version},
        "outcome": {
            "cost_usd": cost_usd,
            "wall_seconds": wall_seconds,
            "timed_out": timed_out,
            "turns": 20,
        },
        "score": {"score": score, "passed": passed},
    }
    (directory / "run.json").write_text(json.dumps(payload), encoding="utf-8")
    return directory


@pytest.fixture
def runs_root(tmp_path):
    root = tmp_path / "runs"
    root.mkdir()
    return root


def test_no_runs_says_so_rather_than_printing_a_rate(runs_root):
    groups = report.aggregate(report.load_runs(runs_root))
    text = report.format_report(groups)
    assert "no runs yet" in text
    assert "%" not in text


def test_pass_rate_over_usable_trials(runs_root):
    for passed in (True, True, True, False, False):
        _write_run(runs_root, passed=passed, score=1.0 if passed else 0.5)

    (group,) = report.aggregate(report.load_runs(runs_root))
    assert group.n == 5
    assert group.passed == 3
    assert group.pass_rate == pytest.approx(0.6)


def test_setup_failures_are_discarded_not_counted_as_agent_failures(runs_root):
    # The plan is explicit: a container that broke during setup is a setup
    # fault, and the run is discarded rather than scored zero.
    _write_run(runs_root, passed=True)
    _write_run(runs_root, passed=True)
    _write_run(runs_root, status="setup_failure", passed=False, score=0.0)

    (group,) = report.aggregate(report.load_runs(runs_root))
    assert group.n == 2
    assert group.pass_rate == 1.0
    assert len(group.discarded) == 1
    assert any("discarded" in w for w in group.warnings())


def test_prompt_override_experiments_are_excluded(runs_root):
    _write_run(runs_root, passed=False, score=0.0)
    _write_run(runs_root, is_trial=False, passed=True)

    (group,) = report.aggregate(report.load_runs(runs_root))
    assert group.n == 1
    assert group.pass_rate == 0.0
    assert len(group.experiments) == 1


def test_ungraded_runs_are_excluded(runs_root):
    _write_run(runs_root, passed=True)
    _write_run(runs_root, status="ungraded", passed=False, score=None)

    (group,) = report.aggregate(report.load_runs(runs_root))
    assert group.n == 1
    assert len(group.ungraded) == 1


def test_task_versions_are_never_pooled(runs_root):
    # A grader or prompt change makes scores incomparable, so v1.0 and v1.1
    # must not average together.
    _write_run(runs_root, task_version="1.0", passed=True, run_id="a")
    _write_run(runs_root, task_version="1.1", passed=False, run_id="b")

    groups = report.aggregate(report.load_runs(runs_root))
    assert len(groups) == 2
    assert {g.task_version for g in groups} == {"1.0", "1.1"}


def test_models_are_never_pooled(runs_root):
    _write_run(runs_root, model="claude-opus-5", passed=True, run_id="a")
    _write_run(runs_root, model="claude-sonnet-5", passed=False, run_id="b")

    groups = report.aggregate(report.load_runs(runs_root))
    assert len(groups) == 2
    assert {g.model for g in groups} == {"claude-opus-5", "claude-sonnet-5"}


def test_mixed_agent_versions_are_flagged(runs_root):
    _write_run(runs_root, agent_version="2.1.220", run_id="a")
    _write_run(runs_root, agent_version="2.2.0", run_id="b")

    (group,) = report.aggregate(report.load_runs(runs_root))
    assert any("agent versions" in w for w in group.warnings())


def test_all_passing_is_flagged_as_too_easy(runs_root):
    for _ in range(5):
        _write_run(runs_root, passed=True)

    (group,) = report.aggregate(report.load_runs(runs_root))
    assert any("too easy" in w for w in group.warnings())


def test_all_failing_is_flagged_as_a_possible_task_fault(runs_root):
    for _ in range(5):
        _write_run(runs_root, passed=False, score=0.0)

    (group,) = report.aggregate(report.load_runs(runs_root))
    assert any("task fault" in w for w in group.warnings())


def test_a_mixed_result_gets_no_difficulty_warning(runs_root):
    for passed in (True, True, False, False, True):
        _write_run(runs_root, passed=passed)

    (group,) = report.aggregate(report.load_runs(runs_root))
    warnings = group.warnings()
    assert not any("too easy" in w or "task fault" in w for w in warnings)


def test_missing_cost_is_absent_not_zero(runs_root):
    # Subscription auth often reports no cost. Averaging it as zero would
    # understate what a benchmark run actually costs.
    _write_run(runs_root, cost_usd=None)
    _write_run(runs_root, cost_usd=None)

    (group,) = report.aggregate(report.load_runs(runs_root))
    assert group.mean_cost is None
    assert group.total_cost is None


def test_cost_averages_over_the_runs_that_reported_one(runs_root):
    _write_run(runs_root, cost_usd=0.10)
    _write_run(runs_root, cost_usd=0.30)
    _write_run(runs_root, cost_usd=None)

    (group,) = report.aggregate(report.load_runs(runs_root))
    assert group.mean_cost == pytest.approx(0.20)
    assert group.total_cost == pytest.approx(0.40)


def test_timeouts_are_reported(runs_root):
    _write_run(runs_root, timed_out=True, passed=False)
    _write_run(runs_root, timed_out=False, passed=True)

    (group,) = report.aggregate(report.load_runs(runs_root))
    assert group.timed_out == 1
    assert any("time limit" in w for w in group.warnings())


def test_an_unreadable_record_is_not_silently_counted(runs_root):
    _write_run(runs_root, passed=True)
    _write_run(runs_root, schema_version=99, run_id="future")

    runs = report.load_runs(runs_root)
    assert len(runs) == 2
    (group,) = report.aggregate([r for r in runs if r.status != "unreadable"])
    assert group.n == 1


def test_corrupt_json_is_skipped(runs_root):
    _write_run(runs_root, passed=True)
    broken = runs_root / "sample-task" / "broken"
    broken.mkdir(parents=True)
    (broken / "run.json").write_text("{not json", encoding="utf-8")

    assert len(report.load_runs(runs_root)) == 1


def test_report_always_shows_the_trial_count(runs_root):
    for passed in (True, True, False):
        _write_run(runs_root, passed=passed)

    text = report.format_report(report.aggregate(report.load_runs(runs_root)))
    assert "2/3" in text
    assert "n is the number of usable trials" in text


def test_manifest_version_mismatch_is_flagged(runs_root):
    _write_run(runs_root, task_version="1.1", passed=True)
    groups = report.aggregate(report.load_runs(runs_root))

    text = report.format_report(
        groups, benchmark={"sample-task": "1.0"}, benchmark_name="v0.1"
    )
    assert "manifest pins v1.0" in text


def test_task_absent_from_the_manifest_is_flagged(runs_root):
    _write_run(runs_root, passed=True)
    groups = report.aggregate(report.load_runs(runs_root))

    text = report.format_report(groups, benchmark={"other": "1.0"})
    assert "not listed in the benchmark manifest" in text


def test_json_output_carries_the_warnings(runs_root):
    for _ in range(5):
        _write_run(runs_root, passed=True)

    payload = json.loads(report.to_json(report.aggregate(report.load_runs(runs_root))))
    assert payload[0]["trials"] == 5
    assert payload[0]["pass_rate"] == 1.0
    assert any("too easy" in w for w in payload[0]["warnings"])


def test_load_benchmark_reads_the_manifest(tmp_path):
    path = tmp_path / "v0.1.toml"
    path.write_text(
        """
version = "0.1"
[[tasks]]
id = "httpx-auth-flow"
version = "1.0"

[[tasks]]
id = "second-task"
version = "2.0"
""",
        encoding="utf-8",
    )
    assert report.load_benchmark(path) == {
        "httpx-auth-flow": "1.0",
        "second-task": "2.0",
    }
