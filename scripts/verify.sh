#!/usr/bin/env bash
# One command to check work before calling it done. Mirrors .github/workflows/test.yml.
#
#   scripts/verify.sh            Python checks always; frontend checks only if
#                                chat-ui/frontend/ differs from main
#   scripts/verify.sh --all      Python + frontend, regardless of what changed
#   scripts/verify.sh --setup    (Re)create the root .venv that matches CI's install
#
# Exits non-zero on the first failing check. A healthy run ends with "VERIFY OK".
set -euo pipefail
cd "$(dirname "$0")/.."

VENV=.venv
PY="$VENV/bin/python"

setup() {
  echo "==> creating $VENV (matches CI's pip install list)"
  uv venv "$VENV" --python 3.12 -q
  uv pip install -q --python "$PY" black bandit pytest pyyaml \
    -r topology-builder/requirements.txt -r chat-ui/requirements.txt \
    -r simulator/requirements.txt -r audit-mcp/requirements.txt \
    -r control-mcp/requirements.txt -r influxdb-mcp/requirements.txt
}

case "${1:-}" in
  --setup) setup; exit 0 ;;
  --all) FRONTEND=1 ;;
  "") if git diff --quiet main -- chat-ui/frontend && \
         [ -z "$(git ls-files --others --exclude-standard chat-ui/frontend)" ]; then
        FRONTEND=0
      else
        FRONTEND=1
      fi ;;
  *) echo "usage: $0 [--all|--setup]" >&2; exit 64 ;;
esac

[ -x "$PY" ] || setup

echo "==> black"
"$PY" -m black --check -q --exclude "/(mcp-servers|mcp-aggregator|\.venv|node_modules)/" .

echo "==> bandit"
# Globs, not paths: each service dir has its own .venv that CI never sees.
# stderr is dropped only to hide the "nosec encountered" noise; findings go to stdout.
"$PY" -m bandit -q -r . -ll -x '*/.venv/*,*/node_modules/*,./mcp-servers/*,./mcp-aggregator/*,./.git/*' 2>/dev/null

echo "==> pytest"
"$PY" -m pytest tests/ -q

if [ "$FRONTEND" = 1 ]; then
  echo "==> frontend: type-check, lint, unit"
  (cd chat-ui/frontend && npx vue-tsc --build && npx oxlint . && npx eslint . && npx vitest run)
else
  echo "==> frontend: skipped (no changes under chat-ui/frontend; use --all to force)"
fi

echo "VERIFY OK"
