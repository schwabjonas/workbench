# What the agent sees: httpx at the pinned commit, with its dev dependencies.
ARG AGENT_IMAGE=workbench/agent:0.1
FROM ${AGENT_IMAGE}

ARG SOURCE_REPO
ARG SOURCE_COMMIT
ARG WORKDIR=/workspace

USER root
WORKDIR ${WORKDIR}

RUN git init -q . \
    && git remote add origin "${SOURCE_REPO}" \
    && git fetch -q --depth 1 origin "${SOURCE_COMMIT}" \
    && git checkout -q FETCH_HEAD \
    && git switch -q -c task

# httpx pins its tooling but deliberately leaves its runtime dependencies
# unpinned, so we resolve them once and install from the lock. Generating the
# lock needs an image built without it; see this task's README.
COPY requirements.loc[k] /tmp/
RUN set -eux; \
    if [ -f /tmp/requirements.lock ]; then \
        pip install --no-cache-dir -r /tmp/requirements.lock; \
        pip install --no-cache-dir --no-deps -e '.[brotli,cli,http2,socks,zstd]'; \
    else \
        echo "no requirements.lock yet: resolving from requirements.txt" >&2; \
        pip install --no-cache-dir -r requirements.txt; \
    fi

# One upstream test fails for a reason that has nothing to do with this task:
# trio 0.27.0's async-generator finalizer raises a ResourceWarning on Python
# 3.12.8, and httpx sets filterwarnings = ["error"]. It fails in isolation, at
# the pinned dependency versions, before any change.
#
# Deselecting it through the environment rather than by editing pyproject.toml
# keeps every upstream file byte-identical to the pinned commit, so the agent
# reads the real codebase and a graded diff contains only its own work.
ENV PYTEST_ADDOPTS="--deselect tests/test_timeouts.py::test_write_timeout[trio]"

# Build artifacts must not show up in the agent's diff. info/exclude is
# untracked, so adding to it leaves no trace in the working tree.
#
# "/test" is not ours: tests/test_config.py sets SSLKEYLOGFILE to the relative
# path "test", so OpenSSL drops a keylog file of that name in the repo root
# whenever the suite runs. The prompt tells the agent to run the suite, so
# without this every submission would carry that file. Anchored with a leading
# slash so it only covers the repo root, never a nested path.
RUN printf '%s\n' 'venv/' '*.egg-info/' '.pytest_cache/' '.coverage' \
        '__pycache__/' '.mypy_cache/' '/test' >> .git/info/exclude \
    && git add -A \
    && git commit -q --allow-empty -m "workbench: pinned environment" \
    && git status --porcelain | tee /tmp/dirty && [ ! -s /tmp/dirty ]

RUN chown -R agent:agent ${WORKDIR}

USER agent
WORKDIR ${WORKDIR}
