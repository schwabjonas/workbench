# Notes — httpx-auth-flow

Kept out of the agent's image (see `secret_paths` in `task.toml`).

## Candidate ideas trialled on day 1

Two rough prompts were given to the agent to see which one exposes a real
weakness. Findings go under "Day 1 trial results" below.

### Idea A — a refreshing bearer-token auth scheme

Add an auth class that sends a bearer token, and on a 401 exchanges a refresh
token for a new access token at a refresh endpoint before retrying once.

Why it might be hard:

* Reading the refresh response body requires `requires_response_body = True`.
  Without it, `response.json()` raises `ResponseNotRead` — and only on the
  streaming path, so a naive test can miss it.
* The flow must be written once as a generator in `auth_flow()`. Overriding
  `sync_auth_flow` and `async_auth_flow` separately duplicates logic and is
  what the base class docstring tells you *not* to do unless you do I/O.
* The new name must be added to `_auth.py`'s `__all__` *and* the package
  `__all__` in `httpx/__init__.py`, at the correct **case-insensitive** sorted
  position. `tests/test_exported_members.py` enforces this.
* `scripts/check` runs `ruff format --diff` and strict `mypy`.

### Idea B — a content decoder

Add a decoder to `_decoders.py` implementing the streaming `decode`/`flush`
protocol, registered in `SUPPORTED_DECODERS` and reflected in the default
`Accept-Encoding` header.

Why it might be weaker as a task: more mechanical, and the registry makes the
required integration points obvious from the surrounding code.

## Day 1 trial results

<!-- filled in after `bench run ... --no-grade` on each rough prompt -->

## Failure analysis

<!-- day 3 -->
