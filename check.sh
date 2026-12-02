#!/usr/bin/env bash
# 本地维护门禁：后端测试、依赖一致性、前端类型/构建/纯函数测试、OCR 测试。
# 不启动服务、不打开浏览器、不读写 backend/data。
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
PYTHON="$ROOT/backend/.venv/bin/python"
FRONTEND="$ROOT/frontend"

fail() {
  printf 'check.sh: %s\n' "$*" >&2
  exit 1
}

[ -x "$PYTHON" ] || fail "缺少后端虚拟环境：$PYTHON
  先运行：
    cd backend && uv sync"

[ -d "$FRONTEND/node_modules" ] || fail "缺少前端依赖：$FRONTEND/node_modules
  先运行：
    cd frontend && npm ci   # 没有 lock 文件时改用 npm install"

printf '\n==> [1/6] 后端测试（pytest）\n'
(cd "$ROOT/backend" && .venv/bin/python -m pytest tests -q)

printf '\n==> [2/6] 后端依赖一致性（uv pip check）\n'
if command -v uv >/dev/null 2>&1; then
  (cd "$ROOT/backend" && uv pip check --python .venv/bin/python)
else
  printf '  未安装 uv，跳过依赖一致性检查。\n'
fi

printf '\n==> [3/6] 前端类型检查（npm run typecheck）\n'
(cd "$FRONTEND" && npm run typecheck)

printf '\n==> [4/6] 前端生产构建（npm run build）\n'
(cd "$FRONTEND" && npm run build)

printf '\n==> [5/6] 前端纯函数测试（vitest）\n'
(cd "$FRONTEND" && npm run test)

if [ -d "$ROOT/tools/ocr/tests" ]; then
  printf '\n==> [6/6] OCR 预处理纯函数测试（pytest，无需 Paddle 模型）\n'
  (cd "$ROOT" && "$PYTHON" -m pytest tools/ocr/tests -q)
fi

printf '\ncheck.sh: 全部检查通过。\n'
