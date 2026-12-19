#!/usr/bin/env bash
# PreToolUse guard for Bash: block deleting anything under the repo's data/ directory.
# LadybugDB's dynamic layer (Incident/Observation/OperatorDecision) has no other
# source and does not come back. See "Smoke-testing services touches real data" in CLAUDE.md.
set -euo pipefail

cmd=$(jq -r '.tool_input.command // empty')
[ -z "$cmd" ] && exit 0

# rm / unlink / find -delete / shutil.rmtree touching a data/ path
if grep -Eq '(^|[;&|[:space:]])(rm|unlink)[[:space:]]|-delete|rmtree' <<<"$cmd" &&
   grep -Eq '(^|[[:space:]"'"'"'/=])data(/|[[:space:]"'"'"']|$)' <<<"$cmd"; then
  echo "BLOCKED: this command deletes something under data/, which holds real plant state (LadybugDB dynamic layer has no other source). Point the service at a scratch path instead, or ask the user to run the deletion themselves." >&2
  exit 2
fi
exit 0
