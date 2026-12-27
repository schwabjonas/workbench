# workbench

A toolkit for authoring AI coding tasks and running them as a benchmark.

Each task is a pinned open-source codebase, a prompt, a reference solution and
a grader. The shared code in `bench/` runs any task without modification:
everything task-specific lives in that task's `task.toml`.

> **Status:** day 1 of 3. The runner, template and first task image work.
> The automatic checker (`bench check`) and the report (`bench report`) are not
> written yet, and no trials have been read. Scores here are not yet meaningful.

## Layout

```
bench/                 shared code: new, validate, build, run, grade
images/agent.Dockerfile  base image: Python, git and the agent, non-root
template/              blank task, copied by `bench new`
tasks/<task-name>/
  task.toml            every setting the shared code reads
  Dockerfile           what the agent sees
  prompt.md
  requirements.lock    pinned dependencies
  solution.patch       never copied into the agent's image
  grader/              never copied into the agent's image
  checks/              alternative and shortcut submissions
benchmarks/v0.1.toml   fixed list of tasks and versions
runs/                  transcripts, code changes, scores
```

## Setup

Needs Docker, Python 3.12 and git.

```sh
uv venv --python 3.12 && uv pip install -e .
cp .env.example .env         # then fill in a credential, see below
```

The container is given exactly one credential and nothing else from the host:
no mounted home directory, no cloud config, no shell profile.

* **Subscription (Pro/Max):** run `claude setup-token` and put the result in
  `CLAUDE_CODE_OAUTH_TOKEN`.
* **API key:** use one with a spending cap, in `ANTHROPIC_API_KEY`.

A subscription token has no per-key spend cap, so cost is bounded by
`time_limit_minutes` and `max_turns` in `task.toml` rather than by the
credential.

## Commands

```sh
bench list                       # tasks and the skill each one tests
bench validate                   # check every task.toml and its required files
bench new <task-id>              # create a task folder from template/
bench build <task-id>            # build the agent's image, then check for leaks
bench run <task-id>              # one trial: agent, transcript, patch, score
bench run <task-id> --no-grade   # run the agent only, for exploring an idea
bench run <task-id> --prompt <file>   # try a different prompt; recorded as an
                                      # experiment, never as a trial
bench grade <task-id>            # grade the untouched codebase
bench grade <task-id> --patch tasks/<task-id>/solution.patch
```

`bench build` searches the built image for `solution.patch`, `grader/` and
`checks/` and fails if it finds them, rather than trusting `.dockerignore`.

## What a run records

`runs/<task-id>/<timestamp>-<id>/` holds the exact prompt, `transcript.jsonl`,
the agent's `submission.patch`, the grader log and `run.json`. `run.json`
records the task id and version, source commit, image tag, model, agent
version, credential kind, time limit, turns, cost, duration and score — the
conditions a score needs to stay comparable.

## Keeping scores comparable

* **Freeze each version.** If a prompt, grader, lockfile or image changes,
  raise the task's `version` and release a new benchmark version.
* **Use the same number of trials** for every model, and always show that
  number beside the pass rate.
* **Keep some tasks private.** Published tasks and solutions can end up in
  training data, which inflates later scores.
* **Cover different skills.** `skill_tested` shows when too many tasks measure
  the same thing.

Two tasks prove the toolkit works; they cannot rank models. Treat scores as a
pilot until there are at least ten varied tasks.

## Licensing

The toolkit is this repository's own work. Each task vendors an upstream
codebase at a pinned commit and records its license in `task.toml`;
`tasks/httpx-auth-flow` uses [encode/httpx](https://github.com/encode/httpx)
under BSD-3-Clause.
