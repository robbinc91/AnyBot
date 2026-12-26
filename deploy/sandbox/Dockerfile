# syntax=docker/dockerfile:1
# AnyBot M2 sandbox image (anybot-sandbox): non-root, per-user command/file execution.
# Built with: make sandbox-build   (docker build -t anybot-sandbox:latest deploy/sandbox)
#
# The backend starts sibling containers from this image through the restricted
# docker-socket proxy with (see README "Sandbox (Milestone 2)"):
#   --read-only --tmpfs /tmp:rw,nosuid,nodev,size=128m --network none
#   --cap-drop ALL --security-opt no-new-privileges:true
#   --pids-limit / --memory / --cpus limits
#   volume anybot_workspaces, subpath <user_id> -> /workspace   (the only writable mount)

FROM node:22-bookworm-slim AS node

FROM python:3.12-slim-bookworm

# Node.js 22 runtime (node, npm, npx) copied from the official Node image.
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
    && ln -s ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        bash \
        ca-certificates \
        coreutils \
        curl \
        findutils \
        git \
        grep \
        gzip \
        jq \
        ripgrep \
        sed \
        tar \
        unzip \
        zip \
    && rm -rf /var/lib/apt/lists/*

# Non-root sandbox user `sandbox`: UID 10002, shared GID 10001 (`anybot`), the same
# primary group as the backend container (architecture §14.1). Per-user workspace
# directories are 2770 (setgid, group anybot), so backend and sandbox can both
# read/write them without world-writable permissions.
RUN groupadd --gid 10001 anybot \
    && useradd --uid 10002 --gid 10001 --home-dir /tmp --no-create-home --shell /bin/bash sandbox \
    && mkdir -p /workspace \
    && chown 10002:10001 /workspace \
    && chmod 2770 /workspace

# Read-only root filesystem friendly defaults: everything that writes goes to /tmp or /workspace.
ENV HOME=/tmp \
    TMPDIR=/tmp \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    npm_config_cache=/tmp/.npm \
    npm_config_update_notifier=false \
    XDG_CACHE_HOME=/tmp/.cache \
    XDG_CONFIG_HOME=/tmp/.config \
    GIT_CONFIG_NOSYSTEM=1 \
    LANG=C.UTF-8

WORKDIR /workspace
USER sandbox

# Keeps the per-user container alive; the backend runs commands with exec.
CMD ["sleep", "infinity"]
