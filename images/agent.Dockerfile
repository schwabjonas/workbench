# Base image for every task: Python, git, and the coding agent, with a
# non-root user. Task Dockerfiles add the codebase on top of this.
#
# Pinned on purpose. Bumping any version here changes what the agent sees, so
# it needs a new tag in bench/paths.py and a new benchmark version.
FROM python:3.12.8-slim-bookworm

ARG TARGETARCH
ARG NODE_VERSION=22.12.0
ARG CLAUDE_CODE_VERSION=2.1.220

ENV DEBIAN_FRONTEND=noninteractive \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONDONTWRITEBYTECODE=1

RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates \
        curl \
        git \
        xz-utils \
        procps \
    && rm -rf /var/lib/apt/lists/*

# Node from the official tarball rather than an apt repo, so the version is
# exactly what we asked for on both amd64 and arm64.
RUN set -eux; \
    case "${TARGETARCH}" in \
        amd64) NODE_ARCH=x64 ;; \
        arm64) NODE_ARCH=arm64 ;; \
        *) echo "unsupported architecture: ${TARGETARCH}" >&2; exit 1 ;; \
    esac; \
    curl -fsSL "https://nodejs.org/dist/v${NODE_VERSION}/node-v${NODE_VERSION}-linux-${NODE_ARCH}.tar.xz" \
        -o /tmp/node.tar.xz; \
    tar -xJf /tmp/node.tar.xz -C /usr/local --strip-components=1 \
        --exclude CHANGELOG.md --exclude LICENSE --exclude README.md; \
    rm /tmp/node.tar.xz; \
    node --version

RUN npm install -g "@anthropic-ai/claude-code@${CLAUDE_CODE_VERSION}" \
    && npm cache clean --force

# The agent never runs as root.
RUN useradd --create-home --shell /bin/bash --uid 1000 agent

# Claude Code writes config and history under HOME; it must be writable.
ENV HOME=/home/agent \
    CLAUDE_CONFIG_DIR=/home/agent/.claude

# Identity for the diff we take at the end of a run. Without this, git refuses
# to create the commit the runner uses to capture untracked files.
RUN git config --system user.email "agent@workbench.local" \
    && git config --system user.name "workbench agent" \
    && git config --system --add safe.directory '*'

USER agent
WORKDIR /home/agent
