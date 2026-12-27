"""The shared JUnit scorer.

Every test-graded task routes its score through this, so a wrong answer here
is wrong for the whole benchmark. The cases that matter are the ones where a
naive reading would report success: no report, a collection error, or a suite
where everything was skipped.
"""

from __future__ import annotations

import score_from_junit


def _report(tmp_path, body: str):
    path = tmp_path / "report.xml"
    path.write_text(body, encoding="utf-8")
    return path


def test_all_passing_scores_full_marks(tmp_path):
    report = _report(
        tmp_path,
        '<testsuite tests="4" failures="0" errors="0" skipped="0">'
        "<testcase classname=\"t\" name=\"a\"/><testcase classname='t' name='b'/>"
        "<testcase classname='t' name='c'/><testcase classname='t' name='d'/>"
        "</testsuite>",
    )
    result = score_from_junit.summarise(report)
    assert result["score"] == 1.0
    assert result["details"]["passed"] == 4


def test_partial_failures_score_proportionally(tmp_path):
    report = _report(
        tmp_path,
        '<testsuite tests="4" failures="1" errors="0" skipped="0">'
        "<testcase classname='t' name='a'/>"
        "<testcase classname='t' name='b'><failure>boom</failure></testcase>"
        "<testcase classname='t' name='c'/><testcase classname='t' name='d'/>"
        "</testsuite>",
    )
    result = score_from_junit.summarise(report)
    assert result["score"] == 0.75
    assert result["details"]["failed_tests"] == ["t::b"]


def test_errors_count_against_the_score(tmp_path):
    report = _report(
        tmp_path,
        '<testsuite tests="2" failures="0" errors="1" skipped="0">'
        "<testcase classname='t' name='a'/>"
        "<testcase classname='t' name='b'><error>setup failed</error></testcase>"
        "</testsuite>",
    )
    assert score_from_junit.summarise(report)["score"] == 0.5


def test_a_missing_report_scores_zero(tmp_path):
    result = score_from_junit.summarise(tmp_path / "absent.xml")
    assert result["score"] == 0.0
    assert "no JUnit report" in result["details"]["error"]


def test_an_unparseable_report_scores_zero(tmp_path):
    report = _report(tmp_path, "<testsuite><not-closed>")
    result = score_from_junit.summarise(report)
    assert result["score"] == 0.0
    assert "unparseable" in result["details"]["error"]


def test_a_suite_where_nothing_ran_scores_zero(tmp_path):
    # A collection error reports zero tests. Dividing would be undefined and
    # treating it as "no failures" would hand out full marks for a grader that
    # never ran.
    report = _report(tmp_path, '<testsuite tests="0" failures="0" errors="0"/>')
    result = score_from_junit.summarise(report)
    assert result["score"] == 0.0
    assert "no tests ran" in result["details"]["error"]


def test_an_entirely_skipped_suite_scores_zero(tmp_path):
    report = _report(
        tmp_path,
        '<testsuite tests="2" failures="0" errors="0" skipped="2">'
        "<testcase classname='t' name='a'/><testcase classname='t' name='b'/>"
        "</testsuite>",
    )
    result = score_from_junit.summarise(report)
    assert result["score"] == 0.0


def test_skipped_tests_are_excluded_from_the_denominator(tmp_path):
    # One of three skipped, the other two passed: that is full marks, not 2/3.
    report = _report(
        tmp_path,
        '<testsuite tests="3" failures="0" errors="0" skipped="1">'
        "<testcase classname='t' name='a'/><testcase classname='t' name='b'/>"
        "<testcase classname='t' name='c'/>"
        "</testsuite>",
    )
    assert score_from_junit.summarise(report)["score"] == 1.0


def test_multiple_suites_are_combined(tmp_path):
    report = _report(
        tmp_path,
        "<testsuites>"
        '<testsuite tests="2" failures="0" errors="0" skipped="0">'
        "<testcase classname='t' name='a'/><testcase classname='t' name='b'/>"
        "</testsuite>"
        '<testsuite tests="2" failures="1" errors="0" skipped="0">'
        "<testcase classname='u' name='c'/>"
        "<testcase classname='u' name='d'><failure>boom</failure></testcase>"
        "</testsuite>"
        "</testsuites>",
    )
    result = score_from_junit.summarise(report)
    assert result["score"] == 0.75
    assert result["details"]["tests"] == 4
