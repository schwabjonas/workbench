"""task.toml validation.

A task.toml that loads but is wrong costs a whole run to discover, so the
cheap checks happen here.
"""

from __future__ import annotations

import pytest

from bench import config

from .conftest import COMMIT, VALID_TASK_TOML


def test_loads_a_valid_task(task_factory):
    directory = task_factory("sample-task")
    cfg = config.load_path(directory / "task.toml")

    assert cfg.id == "sample-task"
    assert cfg.source_commit == COMMIT
    assert cfg.image_tag == "workbench-task/sample-task:1.0"
    # Defaults apply when the optional tables are absent.
    assert cfg.user == "agent"
    assert cfg.workdir == "/workspace"
    assert cfg.grading.entrypoint == "run.sh"


def test_image_tag_is_pinned_to_the_version(task_factory):
    directory = task_factory(
        "sample-task",
        toml=VALID_TASK_TOML.format(task_id="sample-task", commit=COMMIT).replace(
            'version = "1.0"', 'version = "2.3"'
        ),
    )
    cfg = config.load_path(directory / "task.toml")
    # A frozen version must keep pointing at its own image.
    assert cfg.image_tag.endswith(":2.3")


def test_rejects_a_short_commit(task_factory):
    directory = task_factory(
        "sample-task",
        toml=VALID_TASK_TOML.format(task_id="sample-task", commit="26d48e06"),
    )
    with pytest.raises(config.ConfigError, match="40-character"):
        config.load_path(directory / "task.toml")


def test_rejects_a_branch_name_as_commit(task_factory):
    directory = task_factory(
        "sample-task",
        toml=VALID_TASK_TOML.format(task_id="sample-task", commit="master"),
    )
    with pytest.raises(config.ConfigError, match="40-character"):
        config.load_path(directory / "task.toml")


def test_rejects_id_that_does_not_match_the_folder(task_factory):
    directory = task_factory(
        "sample-task",
        toml=VALID_TASK_TOML.format(task_id="other-name", commit=COMMIT),
    )
    with pytest.raises(config.ConfigError, match="does not match folder"):
        config.load_path(directory / "task.toml")


def test_rejects_a_missing_required_key(task_factory):
    body = VALID_TASK_TOML.format(task_id="sample-task", commit=COMMIT)
    body = "\n".join(
        line for line in body.splitlines() if not line.startswith("skill_tested")
    )
    directory = task_factory("sample-task", toml=body)
    with pytest.raises(config.ConfigError, match="skill_tested"):
        config.load_path(directory / "task.toml")


@pytest.mark.parametrize("value", ["-1.0", "1.5"])
def test_rejects_pass_score_outside_range(task_factory, value):
    body = VALID_TASK_TOML.format(task_id="sample-task", commit=COMMIT).replace(
        "pass_score = 1.0", f"pass_score = {value}"
    )
    directory = task_factory("sample-task", toml=body)
    with pytest.raises(config.ConfigError, match="between 0.0 and 1.0"):
        config.load_path(directory / "task.toml")


def test_accepts_an_integer_pass_score(task_factory):
    # TOML `1` is an int; requiring a float would be a pointless trap.
    body = VALID_TASK_TOML.format(task_id="sample-task", commit=COMMIT).replace(
        "pass_score = 1.0", "pass_score = 1"
    )
    directory = task_factory("sample-task", toml=body)
    assert config.load_path(directory / "task.toml").pass_score == 1.0


def test_rejects_a_non_positive_time_limit(task_factory):
    body = VALID_TASK_TOML.format(task_id="sample-task", commit=COMMIT).replace(
        "time_limit_minutes = 30", "time_limit_minutes = 0"
    )
    directory = task_factory("sample-task", toml=body)
    with pytest.raises(config.ConfigError, match="must be positive"):
        config.load_path(directory / "task.toml")


def test_identity_records_what_a_score_needs_to_stay_comparable(task_factory):
    directory = task_factory("sample-task")
    identity = config.load_path(directory / "task.toml").identity()

    for key in (
        "task_id",
        "task_version",
        "source_commit",
        "image_tag",
        "time_limit_minutes",
        "pass_score",
    ):
        assert key in identity, f"{key} must be recorded with every run"
