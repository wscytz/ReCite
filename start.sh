#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON="$ROOT/backend/.venv/bin/python"
PORT="${PORT:-8000}"

if [ ! -x "$PYTHON" ]; then
  echo "后端依赖未安装。请先运行：" >&2
  echo "  python3 -m venv backend/.venv" >&2
  echo "  backend/.venv/bin/pip install -r backend/requirements.txt" >&2
  exit 1
fi

if [ ! -d "$ROOT/frontend/node_modules" ]; then
  echo "前端依赖未安装。请先运行：" >&2
  echo "  cd frontend && npm install" >&2
  exit 1
fi

echo "构建前端…"
(cd "$ROOT/frontend" && npm run build)

cd "$ROOT/backend"
echo "服务已启动：http://127.0.0.1:$PORT"
exec "$PYTHON" -m uvicorn app.main:app --host 127.0.0.1 --port "$PORT"
