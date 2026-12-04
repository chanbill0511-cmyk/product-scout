#!/usr/bin/env bash
# 旧桌面启动入口已停用。当前统一使用网页端。
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

echo "当前阶段 ProductScout 只启动网页端。"
echo "统一入口: $SCRIPT_DIR/run.sh"
exec "$SCRIPT_DIR/run.sh" "$@"
