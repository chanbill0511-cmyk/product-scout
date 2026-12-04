#!/usr/bin/env bash
set -u

PROJECT_DIR="/Users/will/ProductScout/product-scout"
WEB_URL="http://127.0.0.1:3000"
BACKEND_HEALTH_URL="http://127.0.0.1:8000/health"
FRONTEND_URL="http://127.0.0.1:3000/login"
SCRAPER_HEALTH_URL="http://127.0.0.1:8002/api/v1/health"

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

echo -e "${BLUE}========================================${NC}"
echo -e "${BLUE}  ProductScout 桌面入口${NC}"
echo -e "${BLUE}========================================${NC}"
echo ""

if [ ! -d "$PROJECT_DIR" ]; then
  echo -e "${RED}未找到项目目录:${NC}"
  echo "  $PROJECT_DIR"
  echo ""
  echo "请确认 ProductScout 是否仍位于 /Users/will/ProductScout/product-scout"
  echo ""
  read -r -p "按回车退出..."
  exit 1
fi

cd "$PROJECT_DIR" || exit 1

check_url() {
  local url=$1
  local code
  code="$(curl -s -o /dev/null -w "%{http_code}" "$url" 2>/dev/null || echo "000")"
  case "$code" in
    200|204|301|302|307|308|401|403)
      return 0
      ;;
    *)
      return 1
      ;;
  esac
}

stack_ready() {
  check_url "$BACKEND_HEALTH_URL" &&
  check_url "$FRONTEND_URL" &&
  check_url "$SCRAPER_HEALTH_URL"
}

echo "检查本地服务状态..."
if stack_ready; then
  echo -e "${GREEN}ProductScout 已在运行，直接打开网页。${NC}"
else
  echo -e "${YELLOW}服务未完整运行，正在启动 ProductScout...${NC}"
  if ! ./run.sh --daemon --with-scraper; then
    echo ""
    echo -e "${RED}启动失败，请查看日志:${NC}"
    echo "  $PROJECT_DIR/productscout-web.log"
    echo "  $PROJECT_DIR/productscout-web.err.log"
    echo "  $PROJECT_DIR/backend.log"
    echo "  $PROJECT_DIR/frontend.log"
    echo "  $PROJECT_DIR/scraper.log"
    echo ""
    read -r -p "按回车退出..."
    exit 1
  fi
fi

echo ""
echo -e "${GREEN}打开 ProductScout:${NC} $WEB_URL"
open "$WEB_URL"

echo ""
echo "这个窗口可以关闭，不会停止后台服务。"
sleep 2
