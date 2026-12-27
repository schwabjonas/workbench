"""Turn a pytest JUnit report into a score file.

Shared by every test-graded task, so the score means the same thing across
tasks: the fraction of behaviour tests that passed. A report that is missing or
unparseable scores zero and says why, rather than crashing the grader.
"""

from __future__ import annotations

import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path


def summarise(report: Path) -> dict[str, object]:
    if not report.is_file():
        return {
            "score": 0.0,
            "details": {"error": f"no JUnit report at {report}"},
        }

    try:
        root = ET.parse(report).getroot()
    except ET.ParseError as exc:
        return {"score": 0.0, "details": {"error": f"unparseable report: {exc}"}}

    suites = [root] if root.tag == "testsuite" else list(root.iter("testsuite"))
    total = errors = failures = skipped = 0
    failed_names: list[str] = []

    for suite in suites:
        total += int(suite.get("tests", 0))
        errors += int(suite.get("errors", 0))
        failures += int(suite.get("failures", 0))
        skipped += int(suite.get("skipped", 0))
        for case in suite.iter("testcase"):
            if case.find("failure") is not None or case.find("error") is not None:
                failed_names.append(f"{case.get('classname', '')}::{case.get('name')}")

    considered = total - skipped
    if considered <= 0:
        # Collection errors land here: zero tests ran. That is a failure, not a
        # perfect score.
        return {
            "score": 0.0,
            "details": {
                "error": "no tests ran (collection error or empty suite)",
                "tests": total,
                "skipped": skipped,
                "errors": errors,
            },
        }

    passed = considered - failures - errors
    score = max(0.0, min(1.0, passed / considered))
    return {
        "score": round(score, 6),
        "details": {
            "tests": total,
            "passed": passed,
            "failed": failures,
            "errors": errors,
            "skipped": skipped,
            "failed_tests": sorted(failed_names),
        },
    }


def gate(report: Path) -> dict[str, object] | None:
    """Check a regression report. Returns a zero result if it did not hold.

    Used for the project's own suite: a submission that adds the wanted
    behaviour by breaking something else has not solved the task, so the
    behaviour score is irrelevant and the result is zero.
    """
    summary = summarise(report)
    details = summary["details"]
    assert isinstance(details, dict)

    if summary["score"] == 1.0:
        return None
    return {
        "score": 0.0,
        "details": {
            "error": "the project's own test suite does not pass",
            "gate": details,
        },
    }


def main() -> int:
    args = sys.argv[1:]
    gate_report: Path | None = None
    if "--gate" in args:
        index = args.index("--gate")
        try:
            gate_report = Path(args[index + 1])
        except IndexError:
            print("--gate needs a report path", file=sys.stderr)
            return 2
        del args[index : index + 2]

    if len(args) != 2:
        print(
            "usage: score_from_junit.py <report.xml> <score.json> "
            "[--gate <regression.xml>]",
            file=sys.stderr,
        )
        return 2

    report, out = Path(args[0]), Path(args[1])
    payload = gate(gate_report) if gate_report is not None else None
    if payload is None:
        payload = summarise(report)

    out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
