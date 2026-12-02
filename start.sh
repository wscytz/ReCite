#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON="$ROOT/backend/.venv/bin/python"
PORT="${PORT:-8000}"
API_PID=""
WORKER_PID=""

if [ ! -x "$PYTHON" ]; then
  echo "后端依赖未安装。请先运行：" >&2
  echo "  cd backend && uv sync" >&2
  exit 1
fi

if [ ! -d "$ROOT/frontend/node_modules" ]; then
  echo "前端依赖未安装。请先运行：" >&2
  echo "  cd frontend && npm install" >&2
  exit 1
fi

cleanup() {
  trap - EXIT INT TERM
  if [ -n "$WORKER_PID" ]; then kill "$WORKER_PID" 2>/dev/null || true; fi
  if [ -n "$API_PID" ]; then kill "$API_PID" 2>/dev/null || true; fi
  wait "$WORKER_PID" 2>/dev/null || true
  wait "$API_PID" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

echo "构建前端…"
(cd "$ROOT/frontend" && npm run build)

cd "$ROOT/backend"
# The worker parses documents and writes the search index; the API only serves.
"$PYTHON" -m app.worker &
WORKER_PID=$!
echo "解析 Worker 已启动（PID ${WORKER_PID}）"

echo "服务已启动：http://127.0.0.1:$PORT"
"$PYTHON" -m uvicorn app.main:app --host 127.0.0.1 --port "$PORT" &
API_PID=$!

while kill -0 "$API_PID" 2>/dev/null && kill -0 "$WORKER_PID" 2>/dev/null; do
  sleep 1
done

echo "有一个服务已退出，正在停止另一个…" >&2
exit 1
