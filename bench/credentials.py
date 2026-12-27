"""The one credential the container is given.

Nothing else from the host environment reaches the agent: no shell profile, no
mounted home directory, no cloud config.
"""

from __future__ import annotations

import os
from pathlib import Path

from .paths import ENV_FILE

# In precedence order. The first one found is the only one passed in.
CREDENTIAL_VARS = ("CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY")


class MissingCredential(Exception):
    """No agent credential is configured."""


def load_env_file(path: Path = ENV_FILE) -> dict[str, str]:
    """Parse a KEY=VALUE .env file. Absent file is not an error."""
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip().strip('"').strip("'")
        if value:
            values[key.strip()] = value
    return values


def agent_env(*, env_file: Path = ENV_FILE) -> dict[str, str]:
    """Return exactly the credential variables to inject into the container."""
    from_file = load_env_file(env_file)
    for var in CREDENTIAL_VARS:
        value = from_file.get(var) or os.environ.get(var)
        if value:
            return {var: value}
    raise MissingCredential(
        "no agent credential found. Set one of "
        f"{', '.join(CREDENTIAL_VARS)} in {env_file} or the environment.\n"
        "For a Pro/Max subscription, run `claude setup-token` and put the "
        "result in CLAUDE_CODE_OAUTH_TOKEN."
    )


def describe(env: dict[str, str]) -> str:
    """Name the credential kind for the run record, never its value."""
    if "CLAUDE_CODE_OAUTH_TOKEN" in env:
        return "subscription-oauth-token"
    if "ANTHROPIC_API_KEY" in env:
        return "api-key"
    return "none"
