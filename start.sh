#!/usr/bin/env bash
# 兼容入口：当前统一转发到网页端启动脚本。
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
exec "$SCRIPT_DIR/run.sh" "$@"
