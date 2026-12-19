#!/usr/bin/env bash
# PostToolUse: run black on the single .py file just edited, so formatting never
# drifts and the CI black check never fails. Silent no-op if .venv is missing.
set -uo pipefail

file=$(jq -r '.tool_input.file_path // empty')
case "$file" in *.py) ;; *) exit 0 ;; esac

root="${CLAUDE_PROJECT_DIR:-$(pwd)}"
case "$file" in "$root"/mcp-aggregator/*|"$root"/mcp-servers/*|*/.venv/*|*/node_modules/*) exit 0 ;; esac

[ -x "$root/.venv/bin/black" ] && "$root/.venv/bin/black" -q "$file"
exit 0
