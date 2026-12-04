#!/usr/bin/env bash
# Desktop build helper.
#   ./desktop.sh dev     launch the Tauri shell in development (repo backend)
#   ./desktop.sh build   build the macOS/Windows bundle (stages runtime first)
#   ./desktop.sh stage   only stage the runtime resources
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

case "${1:-build}" in
  stage)
    node src-tauri/stage.mjs
    ;;
  dev)
    node src-tauri/stage.mjs
    (cd src-tauri && exec cargo run)
    ;;
  build)
    (cd frontend && npm run build)
    node src-tauri/stage.mjs
    exec cargo tauri build
    ;;
  open)
    open "$ROOT/src-tauri/target/release/bundle/macos/ReCite.app"
    ;;
  *)
    echo "用法: ./desktop.sh [dev|build|stage|open]" >&2
    exit 2
    ;;
esac
