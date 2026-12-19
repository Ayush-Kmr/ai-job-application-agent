#!/bin/zsh
# Keeps the JobRadar page's local helper running, started by launchd (see README). Uses private/local.env.
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
cd "${0:A:h}/.." || exit 1
exec uv run --env-file private/local.env python -m agent.serve
