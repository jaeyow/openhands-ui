# The agent sandbox: the official OpenHands agent server plus what the factory's agents need.
#
# UNVERIFIED: the development sandbox cannot build images, so this file has not been built or run.
# Ticket 16 must prove it on ARM64 and x86 (docs/ci/ci.yml builds it on both).
#
# Things the image must provide, beyond the base image (confirm against the base image first):
#   - git                        (agents commit in their workspace)
#   - a headless browser         (the Verifier takes screenshots; Chromium or Playwright with a browser)
#   - the toolchain of the Product (for example node and npm, or python)
#   - the `omp` command          (agent profile "Oh-My-Pi", run as `omp acp --approval-mode yolo`)
#   - the Claude Code ACP adapter (agent profile "Claude-code")
# Agent and LLM profiles (default / Claude-code / Oh-My-Pi, and the Qwen4 endpoint) live in the agent-config
# volume mounted at the agent server's config directory; see the README.
ARG AGENT_SERVER_TAG=latest-python
FROM ghcr.io/openhands/agent-server:${AGENT_SERVER_TAG}
USER root
RUN apt-get update && apt-get install -y --no-install-recommends git chromium \
    && rm -rf /var/lib/apt/lists/*
