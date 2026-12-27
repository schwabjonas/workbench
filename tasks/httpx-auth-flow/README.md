# httpx-auth-flow

**Codebase:** [encode/httpx](https://github.com/encode/httpx) at
`26d48e0` (tag 0.28.1), BSD-3-Clause.
**Skill tested:** follows unwritten codebase conventions.

## Why this codebase

* Pure Python with a hermetic test suite — `MockTransport` means no network,
  so trials are fast and deterministic.
* Several conventions that are enforced by the project but written down
  nowhere:
  * implementation lives in `_`-prefixed private modules, re-exported through
    `httpx/__init__.py`;
  * both the module's `__all__` and the package's `__all__` must be updated,
    and `tests/test_exported_members.py` requires the package list to be sorted
    **case-insensitively** (`key=str.casefold`);
  * helpers that are not public API stay out of `__all__` (see `FunctionAuth`);
  * `scripts/check` runs `ruff format --diff`, `mypy` and `ruff check` over
    `httpx` and `tests`;
  * `pyproject.toml` sets `filterwarnings = ["error", ...]`, so a new warning
    fails the suite.

## Regenerating the dependency lock

httpx pins its tooling but deliberately leaves runtime dependencies unpinned,
so the lock is resolved once and committed:

```sh
bench build httpx-auth-flow                       # resolves from requirements.txt
docker run --rm workbench-task/httpx-auth-flow:1.0 pip freeze \
    > tasks/httpx-auth-flow/requirements.lock
bench build httpx-auth-flow --rebuild             # installs from the lock
```

Bump `version` in `task.toml` whenever the lock, Dockerfile, prompt or grader
changes.

## Baseline

The suite is green before any change:

```
1411 passed, 1 skipped, 6 deselected in ~12s
```

Reproduce it with:

```sh
docker run --rm workbench-task/httpx-auth-flow:1.0 \
    python -m pytest -q -m "not network"
```

Two things were needed to get there, both recorded in the `Dockerfile`:

1. **Date-correct dependency resolution.** With today's `click` and `rich`,
   `tests/test_main.py::test_download` fails on a `DeprecationWarning` that
   `filterwarnings = ["error"]` turns into an error. Resolving as of
   2024-12-06 fixes it.
2. **One deselected test.** `tests/test_timeouts.py::test_write_timeout[trio]`
   fails in isolation at the pinned `trio==0.27.0` on Python 3.12.8, because
   trio's async-generator finalizer raises a `ResourceWarning`. It is
   deselected through `PYTEST_ADDOPTS` in the image rather than by editing
   `pyproject.toml`, so every upstream file stays byte-identical to the pinned
   commit and a graded diff contains only the agent's own work.

Verified inside the image: `git status` is clean, `git diff` against
`26d48e0` is empty, the agent runs as uid 1000, and `import httpx` resolves to
`/workspace/httpx`.
