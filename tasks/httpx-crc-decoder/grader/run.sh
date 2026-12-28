#!/usr/bin/env bash
# Grader entrypoint for httpx-crc-decoder.
#
# Contract with the shared code:
#   cwd          /grader
#   $WORKSPACE   the submitted codebase
#   $SCORE_PATH  where to write {"score": 0.0-1.0, "details": {...}}
#
# Two runs, in this order:
#
#   1. The project's own suite, as a regression gate. Adding the wanted
#      behaviour by breaking an existing auth scheme is not a solution, so a
#      regression scores zero whatever the behaviour tests say.
#   2. The behaviour tests for this task, which set the score.
#
# This script's exit code is advisory. The score file is the result.
set -uo pipefail

: "${WORKSPACE:?WORKSPACE is not set}"
: "${SCORE_PATH:?SCORE_PATH is not set}"
: "${GRADER_DIR:?GRADER_DIR is not set}"

REGRESSION_REPORT=/tmp/regression.xml
BEHAVIOUR_REPORT=/tmp/behaviour.xml

cp "$GRADER_DIR"/tests/*.py "$WORKSPACE/tests/"
cd "$WORKSPACE"

echo "=== regression: the project's own suite ==="
# The behaviour tests are excluded here; they are scored separately below.
python -m pytest \
    -m "not network" \
    --ignore=tests/test_behavior.py \
    -p no:cacheprovider \
    --junitxml="$REGRESSION_REPORT" \
    -q --no-header
echo "regression exit: $?"

echo
echo "=== behaviour: this task's tests ==="
python -m pytest tests/test_behavior.py \
    -p no:cacheprovider \
    --junitxml="$BEHAVIOUR_REPORT" \
    -q --no-header -rf
echo "behaviour exit: $?"

cd "$GRADER_DIR"
python score_from_junit.py "$BEHAVIOUR_REPORT" "$SCORE_PATH" \
    --gate "$REGRESSION_REPORT"
