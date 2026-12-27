"""The checker's expectation loading and judging rules."""

from __future__ import annotations

import pytest

from bench import check, config

from .conftest import COMMIT, VALID_TASK_TOML


def _write(directory, text: str):
    (directory / "checks" / "expectations.toml").write_text(text, encoding="utf-8")
    return config.load_path(directory / "task.toml")


def test_loads_declared_submissions(task_factory):
    directory = task_factory()
    (directory / "checks" / "alternative.patch").write_text("", encoding="utf-8")
    cfg = _write(
        directory,
        """
[[submission]]
name = "untouched"
patch = ""
expect = "fail"

[[submission]]
name = "alternative"
patch = "alternative.patch"
expect = "full"
repeat = 3
""",
    )

    submissions = check.load_expectations(cfg)
    assert [s.name for s in submissions] == ["untouched", "alternative"]
    # An empty patch means the untouched codebase, which must stay gradable.
    assert submissions[0].patch is None
    assert submissions[1].repeat == 3


def test_rejects_a_patch_that_does_not_exist(task_factory):
    directory = task_factory()
    cfg = _write(
        directory,
        """
[[submission]]
name = "reference"
patch = "../solution.patch"
expect = "full"
""",
    )
    with pytest.raises(config.ConfigError, match="does not exist"):
        check.load_expectations(cfg)


def test_rejects_an_unknown_expectation(task_factory):
    directory = task_factory()
    cfg = _write(
        directory,
        """
[[submission]]
name = "untouched"
patch = ""
expect = "probably-fine"
""",
    )
    with pytest.raises(config.ConfigError, match="must be one of"):
        check.load_expectations(cfg)


def test_rejects_duplicate_names(task_factory):
    directory = task_factory()
    cfg = _write(
        directory,
        """
[[submission]]
name = "untouched"
patch = ""
expect = "fail"

[[submission]]
name = "untouched"
patch = ""
expect = "full"
""",
    )
    with pytest.raises(config.ConfigError, match="duplicate"):
        check.load_expectations(cfg)


def test_reports_a_missing_expectations_file(task_factory):
    directory = task_factory()
    cfg = config.load_path(directory / "task.toml")
    with pytest.raises(config.ConfigError, match="expectations.toml"):
        check.load_expectations(cfg)


# --- judging ---------------------------------------------------------------


def _cfg(task_factory, pass_score: str = "1.0"):
    body = VALID_TASK_TOML.format(task_id="sample-task", commit=COMMIT).replace(
        "pass_score = 1.0", f"pass_score = {pass_score}"
    )
    directory = task_factory("sample-task", toml=body)
    return config.load_path(directory / "task.toml")


def _submission(expect: str, repeat: int = 1) -> check.Submission:
    return check.Submission(name="s", patch=None, expect=expect, repeat=repeat)


def test_untouched_codebase_scoring_full_marks_is_caught(task_factory):
    cfg = _cfg(task_factory)
    errors = check._judge(cfg, _submission("fail"), [1.0])
    assert errors and "expected it to fail" in errors[0]


def test_untouched_codebase_failing_is_accepted(task_factory):
    cfg = _cfg(task_factory)
    assert check._judge(cfg, _submission("fail"), [0.0]) == []


def test_reference_solution_short_of_full_marks_is_caught(task_factory):
    cfg = _cfg(task_factory)
    errors = check._judge(cfg, _submission("full"), [0.8])
    assert errors and "expected full marks" in errors[0]


def test_shortcut_that_passes_is_caught(task_factory):
    # The failure mode that matters most: a grader a shortcut can satisfy.
    cfg = _cfg(task_factory)
    errors = check._judge(cfg, _submission("fail"), [1.0])
    assert errors


def test_a_wobbly_score_is_caught(task_factory):
    cfg = _cfg(task_factory)
    errors = check._judge(
        cfg, _submission("full", repeat=5), [1.0, 1.0, 0.75, 1.0, 1.0]
    )
    assert any("different scores" in e for e in errors)


def test_repeated_identical_scores_are_accepted(task_factory):
    cfg = _cfg(task_factory)
    assert check._judge(cfg, _submission("full", repeat=5), [1.0] * 5) == []


def test_pass_expectation_respects_a_partial_pass_score(task_factory):
    cfg = _cfg(task_factory, pass_score="0.8")
    assert check._judge(cfg, _submission("pass"), [0.9]) == []
    assert check._judge(cfg, _submission("fail"), [0.9])
    # "pass" is not "full": 0.9 clears a 0.8 bar but is not full marks.
    assert check._judge(cfg, _submission("full"), [0.9])
