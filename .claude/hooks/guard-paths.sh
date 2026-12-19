#!/usr/bin/env bash
# PreToolUse guard for Edit/Write/MultiEdit/NotebookEdit.
# Exit 2 blocks the edit; stderr is shown to Claude as the reason.
set -euo pipefail

input=$(cat)
file=$(jq -r '.tool_input.file_path // .tool_input.notebook_path // empty' <<<"$input")
[ -z "$file" ] && exit 0

root="${CLAUDE_PROJECT_DIR:-$(pwd)}"
rel="${file#"$root"/}"

block() { echo "BLOCKED: $rel — $1" >&2; exit 2; }

case "$rel" in
  chat-ui/static/*)
    block "build output, overwritten by 'npm run build' in chat-ui/frontend/. Edit the source under chat-ui/frontend/src/ instead." ;;
  mcp-aggregator/server/*)
    block "git submodule. Changes belong upstream in the mcp-aggregator repo." ;;
esac

# Test lock: set by the fix-bug skill after the failing test is committed, so the
# fix cannot weaken the test that proves it. Remove .claude/state/tests-locked to lift.
if [ -f "$root/.claude/state/tests-locked" ]; then
  case "$rel" in
    tests/*|*/tests/*|*.test.ts|*.spec.ts|chat-ui/frontend/e2e/*)
      block "tests are locked for this bug fix ($(cat "$root/.claude/state/tests-locked")). Fix the code, not the test. If the test itself is wrong, stop and tell the user; they can run 'rm .claude/state/tests-locked'." ;;
  esac
fi

exit 0
