#!/usr/bin/env bash
# 兼容入口：当前阶段只允许启动网页端，不再从这里打包或启动 Electron。
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

case "${1:-}" in
    desktop|build|build:x64|build:all|clean)
        echo "当前阶段已统一为网页端使用，桌面版/打包入口暂时停用。"
        echo "请使用: $SCRIPT_DIR/run.sh"
        exit 1
        ;;
esac

exec "$SCRIPT_DIR/run.sh" "$@"
