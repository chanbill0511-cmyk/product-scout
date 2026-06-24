#!/bin/bash
# ==============================================
# ProductScout 一键启动脚本
# 自动启动后端 (FastAPI) + 前端 (Next.js)
# 自动处理端口占用、虚拟环境、依赖安装
# ==============================================

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
BACKEND_DIR="$SCRIPT_DIR/backend"
FRONTEND_DIR="$SCRIPT_DIR/frontend"
BACKEND_PORT=8000
FRONTEND_PORT=3000
VERSION_FILE="$SCRIPT_DIR/VERSION"

# 颜色输出
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
NC='\033[0m' # No Color

echo -e "${CYAN}========================================${NC}"
echo -e "${CYAN}   ProductScout 亚马逊智能选品平台${NC}"
if [ -f "$VERSION_FILE" ]; then
    echo -e "${CYAN}   Version: $(cat $VERSION_FILE)${NC}"
fi
echo -e "${CYAN}========================================${NC}"
echo ""

# 清理端口
cleanup_port() {
    local port=$1
    local name=$2
    local pids=$(lsof -ti:$port 2>/dev/null)
    if [ -n "$pids" ]; then
        echo -e "${YELLOW}端口 $port ($name) 被占用，正在清理...${NC}"
        echo "$pids" | xargs kill -9 2>/dev/null
        sleep 1
        echo -e "${GREEN}端口 $port 已释放${NC}"
    fi
}

cleanup_port $BACKEND_PORT "后端"
cleanup_port $FRONTEND_PORT "前端"

echo ""

# 启动后端
echo -e "${GREEN}>>> 启动后端服务 (端口 $BACKEND_PORT)...${NC}"
cd "$BACKEND_DIR"

# 检查/创建虚拟环境
if [ ! -d "venv" ]; then
    echo -e "${YELLOW}  创建虚拟环境...${NC}"
    python3 -m venv venv
fi
source venv/bin/activate

# 安装依赖
echo -e "${YELLOW}  检查依赖...${NC}"
pip install -r requirements.txt -q 2>&1 | tail -1
pip install pytrends openai -q 2>&1 | tail -1

# 启动后端（不等待，后台运行）
python3 -m uvicorn app.main:app --host 0.0.0.0 --port $BACKEND_PORT --reload &
BACKEND_PID=$!
echo -e "  后端 PID: $BACKEND_PID"

# 等待后端启动
echo -n "  等待后端就绪..."
for i in $(seq 1 20); do
    if curl -s http://localhost:$BACKEND_PORT/health > /dev/null 2>&1; then
        echo -e " ${GREEN}OK${NC}"
        break
    fi
    sleep 1
    echo -n "."
done
echo ""

# 启动前端
echo -e "${GREEN}>>> 启动前端服务 (端口 $FRONTEND_PORT)...${NC}"
cd "$FRONTEND_DIR"
npm install --silent 2>/dev/null || true
npx next dev --port $FRONTEND_PORT &
FRONTEND_PID=$!
echo -e "  前端 PID: $FRONTEND_PID"

# 等待前端启动
echo -n "  等待前端就绪..."
for i in $(seq 1 30); do
    if curl -s http://localhost:$FRONTEND_PORT > /dev/null 2>&1; then
        echo -e " ${GREEN}OK${NC}"
        break
    fi
    sleep 1
    echo -n "."
done
echo ""

echo ""
echo -e "${GREEN}========================================${NC}"
echo -e "${GREEN}   服务启动成功！${NC}"
echo -e "${GREEN}   前端: http://localhost:$FRONTEND_PORT${NC}"
echo -e "${GREEN}   后端: http://localhost:$BACKEND_PORT${NC}"
echo -e "${GREEN}   API文档: http://localhost:$BACKEND_PORT/docs${NC}"
echo -e "${GREEN}========================================${NC}"
echo ""
echo -e "${YELLOW}按 Ctrl+C 停止所有服务${NC}"
echo ""

# 注册清理函数
cleanup() {
    echo ""
    echo -e "${YELLOW}正在停止服务...${NC}"
    kill $BACKEND_PID 2>/dev/null
    kill $FRONTEND_PID 2>/dev/null
    wait $BACKEND_PID 2>/dev/null
    wait $FRONTEND_PID 2>/dev/null
    echo -e "${GREEN}服务已停止${NC}"
    exit 0
}

trap cleanup SIGINT SIGTERM

# 等待子进程
wait