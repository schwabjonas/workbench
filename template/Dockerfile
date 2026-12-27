# What the agent sees: the pinned codebase, its dependencies, and nothing else.
#
# Build args come from task.toml via `bench build`, so the commit lives in one
# place. Most tasks only need to change the dependency-install step.
ARG AGENT_IMAGE=workbench/agent:0.1
FROM ${AGENT_IMAGE}

ARG SOURCE_REPO
ARG SOURCE_COMMIT
ARG WORKDIR=/workspace

USER root
WORKDIR ${WORKDIR}

# Fetch exactly the pinned commit - no branch, no history we did not ask for.
RUN git init -q . \
    && git remote add origin "${SOURCE_REPO}" \
    && git fetch -q --depth 1 origin "${SOURCE_COMMIT}" \
    && git checkout -q FETCH_HEAD \
    && git switch -q -c task

# ---------------------------------------------------------------------------
# Dependencies. Install from a lockfile so the image is reproducible; generate
# one with:  bench build <task> && docker run --rm <tag> pip freeze
# ---------------------------------------------------------------------------
# COPY requirements.lock /tmp/requirements.lock
# RUN pip install --no-cache-dir -r /tmp/requirements.lock

# Build artifacts must not show up in the agent's diff. info/exclude is
# untracked, so adding to it leaves no trace in the working tree.
RUN printf '%s\n' 'venv/' '*.egg-info/' '.pytest_cache/' '.coverage' \
        '__pycache__/' '.mypy_cache/' >> .git/info/exclude \
    && git add -A \
    && git commit -q --allow-empty -m "workbench: pinned environment" \
    && git status --porcelain | tee /tmp/dirty && [ ! -s /tmp/dirty ]

RUN chown -R agent:agent ${WORKDIR}

USER agent
WORKDIR ${WORKDIR}
