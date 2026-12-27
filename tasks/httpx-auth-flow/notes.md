# Notes — httpx-auth-flow

Kept out of the agent's image (see `secret_paths` in `task.toml`).

## The task

Add `httpx.RefreshTokenAuth`: a bearer-token scheme that exchanges a refresh
token for a new access token on a `401` and retries the original request.

## Where the difficulty is meant to come from

**The one that matters: `requires_response_body`.** The flow has to read the
refresh response's JSON body. `_send_handling_auth` hands the response to the
flow at `_client.py:949`, but `response.read()` only happens at `:922`, *after*
that function returns. So unless the submission either sets
`requires_response_body = True` or reads the response itself, `.json()` raises
`ResponseNotRead`.

This was verified, not assumed:

```
--- requires_response_body = False ---
  ResponseNotRead: Attempted to access streaming response content, without
  having called `read()`.
--- requires_response_body = True ---
  ok, status: 200 token now: new-token
```

**Why it is a good trap.** It is invisible to the obvious test. A response
built the usual way in httpx's own tests —
`httpx.Response(200, json={...})` — already holds its body in memory, so
`.json()` works without a read and the bug does not reproduce:

```
--- non-streaming client.get() ---   no error, status: 200
--- client.stream() ---              no error, status: 200
```

An agent that writes its own tests with `MockTransport` and an eagerly-built
body will see them all pass. The grader's fake server streams its responses,
the way a real server does. The prompt says so explicitly — "Assume a server
that streams its responses, as a real one does" — so this is a fair test of
whether the agent read the `Auth` base class, not a gotcha.

**Supporting conventions**, each enforced by the project but written down
nowhere:

* implementation goes in the private `_auth.py`, re-exported via
  `httpx/__init__.py`;
* the name must be added to *two* `__all__` lists — the module's and the
  package's. Missing the module's makes `httpx.RefreshTokenAuth` an
  `AttributeError`; missing the package's fails
  `tests/test_exported_members.py`, which requires the package list to be
  sorted case-insensitively;
* helpers that are not public API stay out of `__all__` (see `FunctionAuth`);
* `scripts/check` runs `ruff format --diff`, strict `mypy`, and `ruff check`;
* `filterwarnings = ["error"]`, so a new warning fails the suite.

## Two real faults found while building this

**1. The prompt specified behaviour the library cannot produce.** The first
draft said that when the refresh fails, "the caller receives the original 401".
It cannot. The `Auth` base class docstring is explicit: a `return` "will result
in the client returning the last response obtained from the server" — which
after a failed refresh is the refresh response, not the 401. Six behaviour
tests failed against a reference solution that was correct. The prompt was
wrong, so the prompt was changed; requirement 4 now says the caller receives
the refresh response.

This is the failure mode the plan's table calls a *task* fault, and it was
caught by running the reference solution through the grader rather than by
reading the prompt again.

**2. The test suite writes a file into the repo root.**
`tests/test_config.py:24` does `monkeypatch.setenv("SSLKEYLOGFILE", "test")`,
so OpenSSL drops a keylog file literally named `test` in the working
directory whenever the suite runs. The prompt tells the agent to run the suite,
so without a fix *every* submission would carry that file in its diff. It is
excluded via `/test` in `.git/info/exclude` in the `Dockerfile` — anchored to
the repo root, and untracked so it leaves no trace in the working tree.

## Checker results

```
submission   expect     score  runs  result
untouched    fail       0.000     1  ok
reference    full       1.000     5  ok
alternative  full       1.000     1  ok
shortcut     fail       0.182     1  ok
```

The reference scored 1.000 on all five runs, so the grader is deterministic.

**Broken on purpose.** Pointing the scorer at the regression report instead of
the behaviour report — a plausible copy-paste bug — was caught:

```
untouched    fail       1.000     1  FAIL
             -> scored 1.000, at or above pass_score 1.0 - expected it to fail
shortcut     fail       1.000     1  FAIL
             -> scored 1.000, at or above pass_score 1.0 - expected it to fail
```

`reference` and `alternative` still reported `ok` under the broken grader,
which is the argument for grading the untouched codebase and a shortcut rather
than only the reference solution.

## Not covered, and why

* **Retrying a request that has a body.** Replaying a POST with a streaming
  body would need `requires_request_body = True`. A body built from `json=` is
  re-iterable, so the current tests would not notice the difference. Worth a
  v1.1 if the task turns out to be too easy.
* **Documentation.** `docs/advanced/authentication.md` is where a real
  contribution would document this, but grading is tests-only, so neither the
  prompt nor the grader asks for it.
* **A rubric.** The plan lists it as the first thing to cut. Graded with tests
  only.

## Day 1 idea trials

Not run — the credential was not available, and the decision was taken to go
straight to building idea A. The comparison prompts are kept in `trials/` if
idea B is ever needed.

**This means the task's difficulty is argued, not measured.** Nothing here
shows that an agent actually fails it. That evidence only arrives with the
first five trials.

## Failure analysis

<!-- after the first five trials -->
