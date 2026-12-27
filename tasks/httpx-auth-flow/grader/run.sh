#!/usr/bin/env bash
# Grader entrypoint.
#
# Contract with the shared code:
#   cwd          /grader
#   $WORKSPACE   the submitted codebase
#   $SCORE_PATH  where to write {"score": 0.0-1.0, "details": {...}}
#
# This script's own exit code is advisory. The score file is the result.
set -uo pipefail

: "${WORKSPACE:?WORKSPACE is not set}"
: "${SCORE_PATH:?SCORE_PATH is not set}"

REPORT=/tmp/behavior.xml

# Behaviour tests live beside this script and are copied into the submitted
# codebase, so they can use the project's own fixtures and conftest.
cp tests/*.py "$WORKSPACE/tests/"

cd "$WORKSPACE"
python -m pytest tests/test_behavior.py \
    -p no:cacheprovider \
    --junitxml="$REPORT" \
    -q
echo "pytest exit: $?"

cd "$GRADER_DIR"
python score_from_junit.py "$REPORT" "$SCORE_PATH"
