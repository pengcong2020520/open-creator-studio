#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${ROOT}/../.." && pwd)"

if command -v python3 >/dev/null 2>&1; then
  PY="$(command -v python3)"
else
  echo "Error: python3 not found." >&2
  exit 127
fi

export PYTHONPATH="$ROOT:$REPO_ROOT${PYTHONPATH:+:$PYTHONPATH}"

if [[ $# -ge 1 && "$1" == "test" ]]; then
  shift
  cd "$ROOT"
  exec "$PY" -m unittest discover -s tests -p "test_*.py" -v "$@"
fi

exec "$PY" -m src.cli "$@"
