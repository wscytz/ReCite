#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON="$ROOT/backend/.venv/bin/python"

if [ ! -x "$PYTHON" ]; then
  echo "后端依赖未安装。请先运行：" >&2
  echo "  cd backend && uv sync" >&2
  exit 1
fi

cd "$ROOT/backend"
exec "$PYTHON" -m app.doctor "$@"
