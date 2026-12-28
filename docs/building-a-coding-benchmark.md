# Grading the grader

## Notes from building a coding benchmark for frontier models

Frontier models are now good enough at writing code that the interesting
question has moved. It is no longer *can it write the function* — it is *can I
trust the number that says it can*. Published coding benchmarks disagree with
each other, saturate within months, and leak into training data. If you want to
know whether a model can do the kind of work you actually care about, sooner or
later you have to build the measurement yourself.

This repository is me doing that, deliberately slowly, to learn where the
measurement breaks. It is a toolkit for authoring coding tasks and running them
against an agent in a container: a pinned open-source codebase, a prompt, a
reference solution, and a grader that scores a submission out of the project's
own test suite. The goal was never a leaderboard. The goal was to find out
which parts of an evaluation quietly lie to you.

Two findings so far, and both of them are about the grader rather than the
model.

## The hard part is not writing tasks

My initial assumption was that task authoring was the bottleneck — that the
work would be in finding problems hard enough to be interesting. That turned
out to be the easy half. Pick a real library, read its issue tracker, find a
feature that requires understanding the codebase rather than just typing into
it. An afternoon's work.

The bottleneck is that **a grader is a program, and programs have bugs, and a
buggy grader produces a number that looks exactly like a real one.** A score of
0.73 carries no indication of whether it measured the model or measured your
own mistake. Nothing in the output tells you which.

So the toolkit's central idea is that every task must declare submissions whose
correct grade is already known, and the grader must be able to tell them apart
before any of its scores count:

| Submission | Expected |
| --- | --- |
| the untouched codebase | fails |
| the reference solution | full marks |
| a correct solution written a different way | full marks |
| a shortcut, such as hard-coded answers | fails |
| one submission graded five times | the same score each time |

These live with the task, in a `checks/expectations.toml`, and `bench check`
grades every one of them in a fresh container and compares the result with what
was declared. A task whose grader cannot pass this is not yet measuring
anything, and the benchmark manifest stays marked `draft` until every listed
task clears it.

That table is not hypothetical rigour. Each row has already earned its place.

## What the checks actually caught

**The prompt specified behaviour the library cannot produce.** The first task
asks for a `RefreshTokenAuth` scheme: on a `401`, exchange a refresh token for
a new access token and retry. My first draft of the prompt said that when the
refresh itself fails, the caller receives the original `401`. It cannot. The
library's `Auth` base class is explicit that returning from the flow yields
"the last response obtained from the server", which after a failed refresh is
the refresh response, not the `401`.

Six behaviour tests failed against a reference solution that was correct. The
prompt was wrong. Had I only ever graded agent submissions, I would have read
those six failures as the model falling short, and the task would have shipped
with a built-in floor that no correct answer could clear. It was caught because
the reference solution gets graded too — the `reference → full marks` row.

**A broken grader still reported success on the reference.** To test the
checker, I introduced a plausible copy-paste bug: point the scorer at the
regression report instead of the behaviour report. The result is worth staring
at:

```
untouched    fail       1.000     1  FAIL
shortcut     fail       1.000     1  FAIL
reference    full       1.000     5  ok
alternative  full       1.000     1  ok
```

The broken grader gave full marks to a codebase with no implementation in it at
all. And it looked completely healthy from the reference solution's point of
view — that row still said `ok`, and so did the alternative. A validation
strategy that only checks "does the correct answer score well" would have
passed this grader through. The rows that caught it are the ones that are easy
to dismiss as paranoid: grading an untouched repository, and grading a
deliberate cheat.

This is the finding I would keep if I could only keep one. **Validating a
grader against correct solutions is close to worthless. The information is in
the submissions that must fail.**

## The environment lies too

Two smaller discoveries, both in the category of "things that contaminate every
score equally and therefore never look like errors".

The task's test suite sets `SSLKEYLOGFILE` to the relative path `test`, so
OpenSSL drops a file named `test` into the repository root whenever the suite
runs. The prompt tells the agent to run the project's checks before finishing —
so without intervention, *every* submission arrives carrying a stray file in
its diff. Not a failure, just permanent noise in the artifact you are supposed
to be reading.

And one upstream test fails at the pinned dependency versions for reasons that
have nothing to do with the task: a `trio` async-generator finalizer raises a
`ResourceWarning`, and the project runs with `filterwarnings = ["error"]`. It
fails in isolation, before any change. A regression gate that counts it would
mark every submission as having broken something.

Both are handled in the container rather than by editing the project, so every
upstream file stays byte-identical to the pinned commit. The agent reads the
real codebase, and a graded diff contains only the agent's own work. The
general lesson is that **your environment has a baseline, and you have to
measure it before you measure anything else.**

## Making the report refuse to flatter you

A pass rate is a ratio, and most of the dishonesty available to a benchmark
lives in its denominator. The reporting here is built to make the tempting
simplifications impossible:

- Runs are grouped by task version **and** model. A rate that silently pooled
  two models, or two versions of a task, would be worse than no number.
- Three kinds of run are excluded from the denominator and then *shown anyway*,
  with counts: experiments where the prompt was not the task's own, setup
  failures where the container or grader broke rather than the agent, and
  ungraded runs. The excluding is defensible; the hiding would not be.
- Cost that was never reported prints as `-`, never `$0.00`. Subscription
  authentication usually reports no cost at all, and averaging absent as zero
  understates what a benchmark run costs by an unbounded factor.
- The report flags both difficulty signals: all trials passing means the task
  is probably too easy, all trials failing means to look for a task fault
  before blaming the model.

That last one matters more than it sounds. The default reading of a hard task
is "the model failed". The first finding above is the counterexample — the
reference solution failed too, and the fault was mine.

## What this does not yet show

Honesty requires a clear statement of what has not happened.

**No agent trials have been run.** Not one. Everything above is about the
measuring instrument, validated against reference solutions and deliberate
cheats. The difficulty of these tasks is argued from reading the codebase, not
measured by watching a model fail. Until five trials are run and every
transcript read, the claim "this task is hard" is a hypothesis.

**Two tasks cannot rank models.** They demonstrate the toolkit runs. Treat any
score from them as a pilot. Ten varied tasks is the point at which the numbers
start to mean something, and `skill_tested` exists in each task's metadata
precisely to reveal when too many tasks are measuring the same thing.

**Publishing these tasks partly destroys them.** This is the uncomfortable one.
The toolkit's own guidance says to keep some tasks private, because published
tasks and solutions end up in training data and inflate later scores. By putting
this repository out in public I am burning these two tasks as long-term
measurement instruments. That is a deliberate trade: the method is worth more
reviewed than the instances are worth preserved. The next tasks stay private,
and anyone using this seriously should author their own rather than running
mine.

## Current state

The toolkit is complete: task template, container images, runner, grading,
checker and report, with its own test suite over the parts that fail silently.
One task — `httpx-auth-flow` — is finished and passes all five checks. A second
— `httpx-crc-decoder`, on correct stateful streaming across chunk boundaries —
has its environment, prompt and behaviour tests, and still needs its reference
solution before it can be graded at all.

The next milestone is not a bigger number. It is the first five trials, and
reading every transcript.

---

See the [README](../README.md) for the layout and commands.
