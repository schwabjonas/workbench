# workbench

A toolkit for authoring AI coding tasks and running them as a benchmark.

Each task is a pinned open-source codebase, a prompt, a reference solution and
a grader. The shared code in `bench/` runs any task without modification:
everything task-specific lives in that task's `task.toml`.

The write-up on why this exists and what building it revealed is
**[Grading the grader](docs/building-a-coding-benchmark.md)**.

> **Status:** the shared toolkit is complete — template, images, runner,
> grading, checker and report. `tasks/httpx-auth-flow` is finished and passes
> all five checks. `tasks/httpx-crc-decoder` has its environment, prompt and
> behaviour tests but no reference solution yet, so it cannot be graded and is
> not in the benchmark manifest.
>
> What is missing is the evidence. No agent trials have been run — the
> agent-execution half of the runner has not been exercised against a real
> credential, and no transcripts have been read. Every score here comes from
> grading reference solutions and deliberate cheats, which validates the
> grader, not the model. **Nothing here is a measurement of an agent yet.**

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
bench check <task-id>            # grade every declared submission, compare
bench check <task-id> --jobs 4   # ...in parallel, one container each
bench report                     # pass rate, trials, cost and time per task
bench report --benchmark v0.1    # ...and flag runs outside that manifest
```

### Reading a report

Runs are grouped by task version **and** model. A score from one task version
is not comparable with a score from another, and a rate that silently pooled
two models would be worse than no number at all.

Three kinds of run are excluded from the denominator, and each is counted and
shown rather than quietly dropped:

* **experiments**, where the prompt did not come from the task,
* **setup failures**, where the container or grader broke rather than the
  agent — the plan says to fix those and discard the run,
* **ungraded** runs from `--no-grade`.

The report also flags what the trial count alone will not tell you: trials that
span more than one agent version, trials that hit the time limit, and the two
difficulty signals — all trials passing means the task is probably too easy,
all failing means to look for a task fault before blaming the agent.

Cost that was never reported shows as `-`, not `$0.00`. Subscription auth
usually reports no cost, and averaging absent as zero would understate what a
benchmark run actually costs.

### Checking a grader

A grader is only trustworthy if it can tell apart submissions whose correct
grade is already known. Each task declares those in
`checks/expectations.toml`, and `bench check` grades every one in a fresh
container:

| Submission | Expected |
| --- | --- |
| untouched codebase | fails |
| reference solution | full marks |
| a correct solution written a different way | full marks |
| a shortcut, such as hard-coded answers | fails |
| one submission graded 5 times | same score each time |

The expectations live with the task, not in `bench/`, so a task can add its own
cases without touching the shared code. `repeat = 5` on a submission is the
determinism check.

## Tests

The toolkit's own tests cover the parts that fail silently — `task.toml`
validation, the expectations file, the judging rules and the JUnit scorer:

```sh
uv pip install -e '.[dev]' && pytest
```

Anything needing a container is exercised by `bench check` against a real task
instead.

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

The toolkit is this repository's own work, under the MIT license in
[LICENSE](LICENSE). No upstream source is vendored here: each task's
`Dockerfile` fetches the codebase at a pinned commit at build time and records
its license in `task.toml`. Both current tasks use
[encode/httpx](https://github.com/encode/httpx) under BSD-3-Clause.
