#!/bin/sh
# JetBrains Air runs this in a cloud task before the agent starts, and again whenever the task is resumed.
# The licensed match data isn't in the cloud, so the agent works with the public record.
set -e
export PATH="$HOME/.local/bin:$PATH"
command -v uv >/dev/null || curl -LsSf https://astral.sh/uv/0.13.5/install.sh | sh
uv sync --locked  # fetches the right Python too
if command -v npm >/dev/null && [ ! -d web/node_modules ]; then
  npm ci --prefix web
fi
