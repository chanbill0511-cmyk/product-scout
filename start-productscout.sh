#!/bin/bash
# ProductScout 启动脚本
# 用法: ./start-productscout.sh

set -e

PROJECT_DIR="$(cd "$(dirname "$0")" && pwd)"
BACKEND_DIR="$PROJECT_DIR/backend"
FRONTEND_DIR="$PROJECT_DIR/frontend"
VENV_DIR="$BACKEND_DIR/venv"
APP_PATH="/Applications/ProductScout.app"
LOG_DIR="$PROJECT_DIR/logs"

mkdir -p "$LOG_DIR"

echo "========================================="
echo "  ProductScout 启动中..."
echo "========================================="

# 1. 清理残留进程
echo "[1/4] 清理旧进程..."
pkill -9 -f "uvicorn app.main" 2>/dev/null || true
pkill -9 -f "next start" 2>/dev/null || true
pkill -9 -f "ProductScout.app/Contents/MacOS/ProductScout" 2>/dev/null || true
sleep 1

# 2. 启动后端 (Python FastAPI)
echo "[2/4] 启动后端服务..."
cd "$BACKEND_DIR"
if [ ! -f "$VENV_DIR/bin/uvicorn" ]; then
    echo "  → 首次运行，创建 Python 虚拟环境..."
    python3 -m venv "$VENV_DIR"
    "$VENV_DIR/bin/pip" install -r requirements.txt -q
    "$VENV_DIR/bin/pip" install openai pytrends -q
fi

"$VENV_DIR/bin/uvicorn" app.main:app --host 0.0.0.0 --port 8000 --log-level warning > "$LOG_DIR/backend.log" 2>&1 &
BACKEND_PID=$!
echo "  → 后端 PID: $BACKEND_PID"

# 等待后端就绪
for i in $(seq 1 30); do
    if curl -s http://localhost:8000/health > /dev/null 2>&1; then
        echo "  → 后端就绪"
        break
    fi
    sleep 1
done

# 3. 启动前端 (Next.js)
echo "[3/4] 启动前端界面..."
cd "$FRONTEND_DIR"
./node_modules/.bin/next start -p 3000 > "$LOG_DIR/frontend.log" 2>&1 &
FRONTEND_PID=$!
echo "  → 前端 PID: $FRONTEND_PID"

# 等待前端就绪
for i in $(seq 1 30); do
    if curl -s -o /dev/null -w "" http://localhost:3000 2>/dev/null; then
        echo "  → 前端就绪"
        break
    fi
    sleep 1
done

# 4. 启动 Electron
echo "[4/4] 启动桌面应用..."
if [ -d "$APP_PATH" ]; then
    open "$APP_PATH"
    echo "  → 已启动 ProductScout.app"
else
    echo "  → 未找到 /Applications/ProductScout.app，使用开发模式"
    cd "$PROJECT_DIR"
    npx electron . &
fi

echo ""
echo "========================================="
echo "  ProductScout 已启动！"
echo "  后端日志: $LOG_DIR/backend.log"
echo "  前端日志: $LOG_DIR/frontend.log"
echo "========================================="

# 等待进程
wait
