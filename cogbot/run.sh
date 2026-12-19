#!/usr/bin/env bash
set -eu
root="$(cd "$(dirname "$0")/.." && pwd)"
export HERMES_HOME="$HOME/.cogbot/hermes"
# Preserve the caller's working directory as the default project.
project="$PWD"
cd "$root"
exec "$root/scripts/run-in-hermes-env" python -m cogbot --runtime hermes --repo "$project" "$@"
