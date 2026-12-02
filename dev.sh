#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON="$ROOT/backend/.venv/bin/python"
API_PID=""
FRONTEND_PID=""
WORKER_PID=""

if [ ! -x "$PYTHON" ] || [ ! -d "$ROOT/frontend/node_modules" ]; then
  echo "依赖未安装完成。请先按 README 的「安装」步骤执行。" >&2
  exit 1
fi

cleanup() {
  trap - EXIT INT TERM
  if [ -n "$API_PID" ]; then kill "$API_PID" 2>/dev/null || true; fi
  if [ -n "$FRONTEND_PID" ]; then kill "$FRONTEND_PID" 2>/dev/null || true; fi
  if [ -n "$WORKER_PID" ]; then kill "$WORKER_PID" 2>/dev/null || true; fi
  wait "$API_PID" 2>/dev/null || true
  wait "$FRONTEND_PID" 2>/dev/null || true
  wait "$WORKER_PID" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

(cd "$ROOT/backend" && exec "$PYTHON" -m uvicorn app.main:app --reload --port 8000) &
API_PID=$!
# The worker does not auto-reload; restart dev.sh after changing worker code.
(cd "$ROOT/backend" && exec "$PYTHON" -m app.worker) &
WORKER_PID=$!
(cd "$ROOT/frontend" && node scripts/copy-pdf-assets.mjs && exec ./node_modules/.bin/vite) &
FRONTEND_PID=$!

echo "前端：http://127.0.0.1:5173"
echo "接口：http://127.0.0.1:8000"

while kill -0 "$API_PID" 2>/dev/null && kill -0 "$FRONTEND_PID" 2>/dev/null && kill -0 "$WORKER_PID" 2>/dev/null; do
  sleep 1
done

echo "有一个服务已退出，正在停止其他服务…" >&2
exit 1
