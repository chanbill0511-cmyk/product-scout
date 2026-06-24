#!/bin/bash
# ============================================
# ProductScout 一键重启脚本 v2.0
# 用法:
#   ./restart.sh              网页版 (浏览器访问)
#   ./restart.sh desktop       桌面版 (Electron 窗口)
#   ./restart.sh build         打包桌面应用 (arm64)
#   ./restart.sh build:x64     打包桌面应用 (x64)
#   ./restart.sh build:all     打包所有架构
#   ./restart.sh clean         清理旧版本
# ============================================
set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
BACKEND_DIR="$SCRIPT_DIR/backend"
FRONTEND_DIR="$SCRIPT_DIR/frontend"
BACKEND_LOG="$SCRIPT_DIR/backend.log"
FRONTEND_LOG="$SCRIPT_DIR/frontend.log"

# 读取版本号
VERSION_FILE="$SCRIPT_DIR/VERSION"
if [ -f "$VERSION_FILE" ]; then
    APP_VERSION=$(cat "$VERSION_FILE")
else
    APP_VERSION="1.0.0"
fi

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

# 仅在 Ctrl+C / kill 时清理，关闭终端不影响服务
cleanup() {
    echo -e "\n${YELLOW}正在停止服务...${NC}"
    kill $BACKEND_PID 2>/dev/null || true
    kill $FRONTEND_PID 2>/dev/null || true
    echo -e "${GREEN}服务已停止${NC}"
}
trap cleanup INT TERM

echo -e "${BLUE}========================================${NC}"
echo -e "${BLUE}   ProductScout v${APP_VERSION}${NC}"
echo -e "${BLUE}   亚马逊智能选品平台${NC}"
echo -e "${BLUE}========================================${NC}"
echo ""

MODE="${1:-web}"

if [ "$MODE" = "desktop" ]; then
    echo -e "${GREEN}  模式: 桌面版 (Electron)${NC}"
elif [ "$MODE" = "build" ]; then
    echo -e "${GREEN}  模式: 打包桌面应用 (arm64)${NC}"
elif [ "$MODE" = "build:x64" ]; then
    echo -e "${GREEN}  模式: 打包桌面应用 (x64)${NC}"
elif [ "$MODE" = "build:all" ]; then
    echo -e "${GREEN}  模式: 打包所有架构${NC}"
elif [ "$MODE" = "clean" ]; then
    echo -e "${GREEN}  模式: 清理旧版本${NC}"
else
    echo -e "${GREEN}  模式: 网页版${NC}"
fi
echo ""

# ─── 清理旧版本 ─────────────────────────────────────
if [ "$MODE" = "clean" ]; then
    echo -e "${YELLOW}清理旧版本...${NC}"

    # 卸载旧版本 DMG 挂载
    for dmg in /Volumes/ProductScout*; do
        if [ -d "$dmg" ]; then
            echo -e "  卸载: $dmg"
            hdiutil detach "$dmg" -quiet -force 2>/dev/null || true
        fi
    done

    # 删除旧版本应用
    if [ -d "/Applications/ProductScout.app" ]; then
        echo -e "  删除旧版本: /Applications/ProductScout.app"
        rm -rf "/Applications/ProductScout.app"
    fi

    # 清理 release 目录
    if [ -d "$SCRIPT_DIR/release" ]; then
        echo -e "  清理构建缓存: release/"
        rm -rf "$SCRIPT_DIR/release/mac" "$SCRIPT_DIR/release/mac-arm64" 2>/dev/null || true
        echo -e "  保留 DMG 文件"
    fi

    echo -e "${GREEN}清理完成${NC}"
    exit 0
fi

# 0. 检查 Redis (可选，没有也能跑)
echo -e "${YELLOW}[0/5] 检查 Redis...${NC}"
if redis-cli ping > /dev/null 2>&1; then
    echo -e "${GREEN}  Redis 已运行${NC}"
elif command -v redis-server &> /dev/null; then
    echo -e "${YELLOW}  启动 Redis...${NC}"
    redis-server --daemonize yes 2>/dev/null && echo -e "${GREEN}  Redis 已启动${NC}" || echo -e "${YELLOW}  Redis 启动失败，跳过（不影响基本功能）${NC}"
else
    echo -e "${YELLOW}  未安装 Redis，跳过（缓存功能不可用，不影响基本功能）${NC}"
fi

# 1. 停止已有进程
echo -e "${YELLOW}[1/5] 停止已有服务...${NC}"
pkill -f "uvicorn app.main:app" 2>/dev/null || true
pkill -f "next dev" 2>/dev/null || true
sleep 1

# 2. 启动后端
echo -e "${YELLOW}[2/5] 启动后端 (FastAPI)...${NC}"
cd "$BACKEND_DIR"

# 检查虚拟环境
if [ ! -d "venv" ]; then
    echo -e "${YELLOW}  虚拟环境不存在，正在创建...${NC}"
    python3 -m venv venv
fi
source venv/bin/activate

# 安装依赖（每次启动检查，确保关机后依赖齐全）
pip install -r requirements.txt -q 2>&1 | tail -1
pip install pytrends openai -q 2>&1 | tail -1

nohup uvicorn app.main:app --reload --host 0.0.0.0 --port 8000 > "$BACKEND_LOG" 2>&1 &
BACKEND_PID=$!
echo -e "${GREEN}  后端启动中 (PID: $BACKEND_PID) → http://localhost:8000${NC}"
echo -e "  API 文档: http://localhost:8000/docs"

# 3. 等待后端就绪
echo -e "${YELLOW}[3/5] 等待后端就绪...${NC}"
for i in $(seq 1 30); do
    if curl -s http://localhost:8000/health > /dev/null 2>&1; then
        echo -e "${GREEN}  后端已就绪!${NC}"
        break
    fi
    if [ $i -eq 30 ]; then
        echo -e "${RED}  后端启动超时，请查看日志: tail -f $BACKEND_LOG${NC}"
    fi
    sleep 1
done

# 4. 启动前端
echo -e "${YELLOW}[4/5] 启动前端...${NC}"
cd "$FRONTEND_DIR"
npm install --silent 2>/dev/null || true

if [ "$MODE" = "desktop" ] || [ "$MODE" = "build" ] || [ "$MODE" = "build:x64" ] || [ "$MODE" = "build:all" ]; then
    # 桌面模式：构建前端 (next build)，由 Electron 用 next start 启动
    echo -e "${YELLOW}  构建前端生产版本...${NC}"
    npm run build 2>&1 | tail -3
    echo -e "${GREEN}  前端构建完成${NC}"
else
    # 网页模式：dev server
    nohup npm run dev > "$FRONTEND_LOG" 2>&1 &
    FRONTEND_PID=$!
    echo -e "${GREEN}  前端启动中 (PID: $FRONTEND_PID) → http://localhost:3000${NC}"
fi

# 5. 等待前端就绪
if [ "$MODE" = "web" ]; then
    echo -e "${YELLOW}[5/5] 等待前端编译...${NC}"
    for i in $(seq 1 30); do
        if curl -s http://localhost:3000 > /dev/null 2>&1; then
            echo -e "${GREEN}  前端已就绪!${NC}"
            break
        fi
        sleep 2
    done
fi

echo ""
echo -e "${GREEN}========================================${NC}"
echo -e "${GREEN}   ProductScout v${APP_VERSION} 启动完成!${NC}"
echo -e "${GREEN}========================================${NC}"
echo ""

if [ "$MODE" = "build" ]; then
    # 打包 arm64
    echo -e "${YELLOW}  正在打包桌面应用 (arm64)...${NC}"
    cd "$SCRIPT_DIR"
    npm run build:mac-arm 2>&1
    echo ""
    echo -e "${GREEN}  打包完成!${NC}"
    ls -lh "$SCRIPT_DIR/release/"*.dmg 2>/dev/null
    echo ""
    echo -e "${YELLOW}  提示: 安装前请先关闭正在运行的 ProductScout${NC}"
    echo -e "  ${YELLOW}  如需清理旧版本: ./restart.sh clean${NC}"
    exit 0
elif [ "$MODE" = "build:x64" ]; then
    # 打包 x64
    echo -e "${YELLOW}  正在打包桌面应用 (x64)...${NC}"
    cd "$SCRIPT_DIR"
    npm run build:mac -- --x64 2>&1
    echo ""
    echo -e "${GREEN}  打包完成!${NC}"
    ls -lh "$SCRIPT_DIR/release/"*.dmg 2>/dev/null
    exit 0
elif [ "$MODE" = "build:all" ]; then
    # 打包所有架构
    echo -e "${YELLOW}  正在打包所有架构...${NC}"
    cd "$SCRIPT_DIR"
    npm run build:all 2>&1
    echo ""
    echo -e "${GREEN}  打包完成!${NC}"
    ls -lh "$SCRIPT_DIR/release/"*.dmg 2>/dev/null
    exit 0
elif [ "$MODE" = "desktop" ]; then
    # 桌面模式：启动 Electron
    echo -e "${YELLOW}  启动桌面应用...${NC}"
    cd "$SCRIPT_DIR"
    npm run dev &
    ELECTRON_PID=$!
    echo -e "${GREEN}  桌面应用已启动 (PID: $ELECTRON_PID)${NC}"
    echo ""
    echo -e "  按 ${RED}Ctrl+C${NC} 停止所有服务"
    echo ""
    wait
else
    # 网页模式
    echo -e "  前端页面: ${BLUE}http://localhost:3000${NC}"
    echo -e "  后端 API: ${BLUE}http://localhost:8000${NC}"
    echo -e "  API 文档: ${BLUE}http://localhost:8000/docs${NC}"
    echo ""
    echo -e "  测试账号: ${YELLOW}admin@productscout.com / admin123${NC}"
    echo ""
    echo -e "  查看日志: ${YELLOW}tail -f $BACKEND_LOG${NC}"
    echo -e "  查看前端: ${YELLOW}tail -f $FRONTEND_LOG${NC}"
    echo ""
    echo -e "  按 ${RED}Ctrl+C${NC} 停止所有服务"
    echo -e "  直接关闭终端不会影响服务运行${NC}"
    echo ""
    wait
fi