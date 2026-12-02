#!/usr/bin/env bash
# 本地维护门禁：后端测试、依赖一致性、前端类型/构建、OCR 纯函数测试。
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
    python3 -m venv backend/.venv
    backend/.venv/bin/pip install -r backend/requirements.txt
    backend/.venv/bin/pip install -r backend/requirements-dev.txt"

[ -d "$FRONTEND/node_modules" ] || fail "缺少前端依赖：$FRONTEND/node_modules
  先运行：
    cd frontend && npm ci   # 没有 lock 文件时改用 npm install"

[ -d "$ROOT/backend/tests" ] || fail "缺少后端测试目录：$ROOT/backend/tests
  需要 pytest 用例与 backend/tests/fixtures/reader-smoke.pdf。"

printf '\n==> [1/5] 后端测试（pytest）\n'
(cd "$ROOT/backend" && .venv/bin/python -m pytest tests -q)

printf '\n==> [2/5] 后端依赖一致性（pip check）\n'
(cd "$ROOT/backend" && .venv/bin/python -m pip check)

printf '\n==> [3/5] 前端类型检查（npm run typecheck）\n'
(cd "$FRONTEND" && npm run typecheck)

printf '\n==> [4/5] 前端生产构建（npm run build）\n'
(cd "$FRONTEND" && npm run build)

if [ -d "$ROOT/tools/ocr/tests" ]; then
  printf '\n==> [5/5] OCR 预处理纯函数测试（pytest，无需 Paddle 模型）\n'
  (cd "$ROOT" && "$PYTHON" -m pytest tools/ocr/tests -q)
fi

printf '\ncheck.sh: 全部检查通过。\n'
