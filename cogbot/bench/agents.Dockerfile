FROM node:22-bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends git ripgrep ca-certificates && rm -rf /var/lib/apt/lists/* && \
    npm install -g opencode-ai@1.14.48 @openai/codex@0.179.0 @anthropic-ai/claude-code@2.1.353 && \
    opencode --version && codex --version && claude --version
USER node
WORKDIR /task
ENV HOME=/tmp/home ANTHROPIC_AUTH_TOKEN=ollama ANTHROPIC_BASE_URL=http://127.0.0.1:11434 \
    CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1 CLAUDE_CODE_DISABLE_AUTO_MEMORY=1 DISABLE_AUTOUPDATER=1 \
    NO_COLOR=1 CODEX_HOME=/tmp/home/.codex
