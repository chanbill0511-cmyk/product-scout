#!/usr/bin/env bash
# =============================================================================
# ProductScout Web 启动入口
#
# 当前只支持网页端，不启动 Electron，不执行桌面打包。
#
# 用法:
#   ./run.sh                 启动网页端生产预览: 后端 8000 + 前端 3000
#   ./run.sh --dev           启动网页端开发模式: 后端 reload + Next dev
#   ./run.sh --with-scraper  同时启动 1688 本地服务；浏览器与采集仍须在页面显式准备
#   ./run.sh --light         轻量模式（默认）：SQLite + Backend + Frontend
#   ./run.sh --full          完整模式：PostgreSQL + Redis + Celery + Scraper + Web
#   ./run.sh --daemon        后台启动网页端，关闭终端后继续运行
#   ./run.sh --stop          停止 3000/8000/8002 上的 ProductScout 服务
#   ./run.sh --status        查看当前端口状态
#   ./run.sh --install-service    安装 macOS 登录自启服务
#   ./run.sh --uninstall-service  卸载 macOS 登录自启服务
#   ./run.sh --restart-service    重载 macOS 登录自启服务
# =============================================================================
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND_DIR="$PROJECT_DIR/backend"
FRONTEND_DIR="$PROJECT_DIR/frontend"
SCRAPER_DIR="$PROJECT_DIR/../1688-scraper"

BACKEND_HOST="127.0.0.1"
FRONTEND_HOST="127.0.0.1"
SCRAPER_HOST="127.0.0.1"
BACKEND_PORT=8000
FRONTEND_PORT=3000
SCRAPER_PORT=8002

WEB_URL="http://${FRONTEND_HOST}:${FRONTEND_PORT}"
LOGIN_URL="${WEB_URL}/login"
HEALTH_URL="http://${BACKEND_HOST}:${BACKEND_PORT}/health"
API_PROXY_URL="${WEB_URL}/api/v1/auth/status"
RISK_CATEGORIES_URL="${WEB_URL}/api/v1/risk/categories"
SCRAPER_HEALTH_URL="http://${SCRAPER_HOST}:${SCRAPER_PORT}/api/v1/health"
CDP_PORT=9222
CDP_URL="http://127.0.0.1:${CDP_PORT}"

BACKEND_LOG="$PROJECT_DIR/backend.log"
FRONTEND_LOG="$PROJECT_DIR/frontend.log"
SCRAPER_LOG="$PROJECT_DIR/scraper.log"
LOG_DIR="$PROJECT_DIR/logs"
DAEMON_LOG="$PROJECT_DIR/productscout-web.log"
DAEMON_ERR_LOG="$PROJECT_DIR/productscout-web.err.log"
LAUNCHD_OUT_LOG="$LOG_DIR/launchd.out.log"
LAUNCHD_ERR_LOG="$LOG_DIR/launchd.err.log"
LAUNCH_LABEL="com.productscout.web"
LAUNCH_AGENT_DIR="$HOME/Library/LaunchAgents"
LAUNCH_PLIST="$LAUNCH_AGENT_DIR/${LAUNCH_LABEL}.plist"

DEV_MODE=false
WITH_SCRAPER=false
SCRAPER_OWNED=false
COMMAND="start"

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

usage() {
    sed -n '2,17p' "$0" | sed 's/^# \{0,1\}//'
}

for arg in "$@"; do
    case "$arg" in
        --dev|-d)
            DEV_MODE=true
            ;;
        --with-scraper)
            WITH_SCRAPER=true
            ;;
        --light)
            ;;
        --full)
            COMMAND="full"
            ;;
        --daemon|daemon)
            COMMAND="daemon"
            ;;
        --stop|stop)
            COMMAND="stop"
            ;;
        --status|status)
            COMMAND="status"
            ;;
        --install-service|install-service)
            COMMAND="install-service"
            ;;
        --uninstall-service|uninstall-service)
            COMMAND="uninstall-service"
            ;;
        --restart-service|restart-service)
            COMMAND="restart-service"
            ;;
        --help|-h)
            usage
            exit 0
            ;;
        *)
            echo -e "${RED}未知参数: $arg${NC}"
            usage
            exit 1
            ;;
    esac
done

port_pids() {
    lsof -tiTCP:"$1" -sTCP:LISTEN 2>/dev/null || true
}

show_port() {
    local port=$1
    local name=$2
    local pids
    pids="$(port_pids "$port")"
    if [ -n "$pids" ]; then
        echo -e "  ${name} :${port} ${GREEN}RUNNING${NC}"
        lsof -nP -iTCP:"$port" -sTCP:LISTEN 2>/dev/null | sed -n '2,4p'
    else
        echo -e "  ${name} :${port} ${YELLOW}STOPPED${NC}"
    fi
}

stop_port() {
    local port=$1
    local name=$2
    local pids
    pids="$(port_pids "$port")"
    if [ -z "$pids" ]; then
        echo -e "  ${name} :${port} 未运行"
        return
    fi

    echo -e "  停止 ${name} :${port} (PID: $(echo "$pids" | tr '\n' ' '))"
    echo "$pids" | xargs kill 2>/dev/null || true
    sleep 1
    pids="$(port_pids "$port")"
    if [ -n "$pids" ]; then
        echo "$pids" | xargs kill -9 2>/dev/null || true
    fi
}

stop_web_services() {
    stop_port "$FRONTEND_PORT" "前端 Web"
    stop_port "$BACKEND_PORT" "后端 API"
}

stop_owned_services() {
    stop_web_services
    # An on-demand or reused scraper is independent of this Web launcher.
    # Only the uvicorn child started here belongs to this launcher's cleanup.
    if $SCRAPER_OWNED && pid_alive "${SCRAPER_PID:-}" && \
       [ "$(ps -p "$SCRAPER_PID" -o ppid= | tr -d '[:space:]')" = "$$" ]; then
        echo "  停止本次启动的 1688 服务 (PID: $SCRAPER_PID)"
        kill "$SCRAPER_PID" 2>/dev/null || true
        for _ in 1 2 3 4 5; do
            pid_alive "$SCRAPER_PID" || break
            sleep 1
        done
        if pid_alive "$SCRAPER_PID" && \
           [ "$(ps -p "$SCRAPER_PID" -o ppid= | tr -d '[:space:]')" = "$$" ]; then
            kill -9 "$SCRAPER_PID" 2>/dev/null || true
        fi
    fi
    SCRAPER_OWNED=false
}

stop_all() {
    echo -e "${YELLOW}停止 ProductScout 全部本地服务...${NC}"
    stop_web_services
    stop_port "$SCRAPER_PORT" "1688 爬虫"
    echo -e "${GREEN}完成${NC}"
}

status() {
    echo -e "${BLUE}ProductScout 当前端口状态${NC}"
    show_port "$FRONTEND_PORT" "前端 Web"
    show_port "$BACKEND_PORT" "后端 API"
    show_port "$SCRAPER_PORT" "1688 爬虫"
    echo ""
    if [ -f "$LAUNCH_PLIST" ]; then
        echo -e "  macOS 自启服务 ${GREEN}INSTALLED${NC}"
        if command -v launchctl >/dev/null 2>&1 && launchctl print "gui/$(id -u)/${LAUNCH_LABEL}" >/dev/null 2>&1; then
            echo -e "  LaunchAgent ${GREEN}LOADED${NC}"
        else
            echo -e "  LaunchAgent ${YELLOW}NOT LOADED${NC}"
        fi
        echo "  plist: $LAUNCH_PLIST"
    else
        echo -e "  macOS 自启服务 ${YELLOW}NOT INSTALLED${NC}"
    fi
}

project_in_macos_privacy_dir() {
    case "$PROJECT_DIR/" in
        "$HOME/Documents/"*|"$HOME/Desktop/"*|"$HOME/Downloads/"*)
            return 0
            ;;
        *)
            return 1
            ;;
    esac
}

guard_launchd_privacy_access() {
    if [ "${PRODUCTSCOUT_ALLOW_PROTECTED_LAUNCHD:-0}" = "1" ]; then
        return 0
    fi
    if project_in_macos_privacy_dir; then
        echo -e "${RED}当前项目位于 macOS 隐私保护目录，LaunchAgent 很可能无法访问:${NC}"
        echo "  $PROJECT_DIR"
        echo ""
        echo -e "${YELLOW}请先选择一个方案:${NC}"
        echo "  1. 推荐: 将运行目录迁到非隐私目录，例如 $HOME/ProductScout/product-scout"
        echo "  2. 或在 系统设置 > 隐私与安全性 > 完全磁盘访问权限 中授权 /bin/bash 与 launchctl"
        echo "  3. 已完成授权后，再执行:"
        echo "     PRODUCTSCOUT_ALLOW_PROTECTED_LAUNCHD=1 ./run.sh --install-service"
        return 1
    fi
}

xml_escape() {
    sed \
        -e 's/&/\&amp;/g' \
        -e 's/</\&lt;/g' \
        -e 's/>/\&gt;/g' \
        -e 's/"/\&quot;/g' \
        -e "s/'/\&apos;/g"
}

write_launch_agent() {
    mkdir -p "$LAUNCH_AGENT_DIR" "$LOG_DIR"
    local project_dir_escaped
    local run_sh_escaped
    local out_log_escaped
    local err_log_escaped
    project_dir_escaped="$(printf '%s' "$PROJECT_DIR" | xml_escape)"
    run_sh_escaped="$(printf '%s' "$PROJECT_DIR/run.sh" | xml_escape)"
    out_log_escaped="$(printf '%s' "$LAUNCHD_OUT_LOG" | xml_escape)"
    err_log_escaped="$(printf '%s' "$LAUNCHD_ERR_LOG" | xml_escape)"

    cat > "$LAUNCH_PLIST" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>${LAUNCH_LABEL}</string>

  <key>ProgramArguments</key>
  <array>
    <string>/bin/bash</string>
    <string>${run_sh_escaped}</string>
  </array>

  <key>WorkingDirectory</key>
  <string>${project_dir_escaped}</string>

  <key>RunAtLoad</key>
  <true/>

  <key>KeepAlive</key>
  <dict>
    <key>SuccessfulExit</key>
    <false/>
  </dict>

  <key>ThrottleInterval</key>
  <integer>10</integer>

  <key>StandardOutPath</key>
  <string>${out_log_escaped}</string>

  <key>StandardErrorPath</key>
  <string>${err_log_escaped}</string>

  <key>EnvironmentVariables</key>
  <dict>
    <key>PRODUCTSCOUT_LAUNCHD</key>
    <string>1</string>
    <key>PATH</key>
    <string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin</string>
  </dict>
</dict>
</plist>
PLIST
}

load_launch_agent() {
    if ! command -v launchctl >/dev/null 2>&1; then
        echo -e "${RED}launchctl 不可用，无法安装 macOS 自启服务。${NC}"
        return 1
    fi
    launchctl bootout "gui/$(id -u)" "$LAUNCH_PLIST" >/dev/null 2>&1 || true
    launchctl bootstrap "gui/$(id -u)" "$LAUNCH_PLIST"
    launchctl enable "gui/$(id -u)/${LAUNCH_LABEL}" >/dev/null 2>&1 || true
    launchctl kickstart -k "gui/$(id -u)/${LAUNCH_LABEL}" >/dev/null 2>&1 || true
}

install_service() {
    echo -e "${BLUE}安装 ProductScout macOS 登录自启服务...${NC}"
    guard_launchd_privacy_access
    write_launch_agent
    stop_web_services
    load_launch_agent

    echo -e "${YELLOW}验证自启服务启动结果...${NC}"
    if ! verify_service_urls false; then
        print_launchd_diagnostics
        return 1
    fi

    echo ""
    echo -e "${GREEN}ProductScout 登录自启服务已安装并加载${NC}"
    echo "访问: $WEB_URL"
    echo "plist: $LAUNCH_PLIST"
    echo "launchd 日志: $LAUNCHD_OUT_LOG"
    echo "launchd 错误日志: $LAUNCHD_ERR_LOG"
    echo "后台启动日志: $DAEMON_LOG"
    echo "后台错误日志: $DAEMON_ERR_LOG"
}

uninstall_service() {
    echo -e "${YELLOW}卸载 ProductScout macOS 登录自启服务...${NC}"
    if command -v launchctl >/dev/null 2>&1 && [ -f "$LAUNCH_PLIST" ]; then
        launchctl bootout "gui/$(id -u)" "$LAUNCH_PLIST" >/dev/null 2>&1 || true
    fi
    rm -f "$LAUNCH_PLIST"
    stop_web_services
    echo -e "${GREEN}ProductScout 登录自启服务已卸载${NC}"
}

restart_service() {
    echo -e "${BLUE}重载 ProductScout macOS 登录自启服务...${NC}"
    guard_launchd_privacy_access
    write_launch_agent
    stop_web_services
    load_launch_agent
    if ! verify_service_urls false; then
        print_launchd_diagnostics
        return 1
    fi
    echo -e "${GREEN}ProductScout 登录自启服务已重载${NC}"
}

wait_for_url() {
    local label=$1
    local url=$2
    local timeout=${3:-45}
    local expected=${4:-}
    local elapsed=0
    local code

    echo -n "  等待 ${label}"
    while [ "$elapsed" -lt "$timeout" ]; do
        code="$(curl -s -o /dev/null -w "%{http_code}" --max-time 8 "$url" 2>/dev/null || echo "000")"
        if [ -z "$expected" ] || [ "$code" = "$expected" ]; then
          case "$code" in
            200|204|301|302|307|308|401|403)
                echo -e " ${GREEN}OK (${code})${NC}"
                return 0
                ;;
          esac
        fi
        sleep 1
        elapsed=$((elapsed + 1))
        printf "."
    done
    echo -e " ${RED}TIMEOUT${NC}"
    return 1
}

verify_service_urls() {
    local include_scraper=${1:-false}
    local ok=true

    wait_for_url "后端健康检查" "$HEALTH_URL" 90 || ok=false
    wait_for_url "前端页面" "$LOGIN_URL" 90 || ok=false
    wait_for_url "API 代理" "$API_PROXY_URL" 45 || ok=false
    wait_for_url "未登录业务访问控制" "$RISK_CATEGORIES_URL" 45 401 || ok=false
    if $include_scraper; then
        wait_for_scraper_service "采集 HTTP 服务健康" 90 || ok=false
    fi

    $ok
}

print_launchd_diagnostics() {
    echo ""
    echo -e "${RED}LaunchAgent 启动验证失败。关键诊断如下:${NC}"
    if command -v launchctl >/dev/null 2>&1; then
        launchctl print "gui/$(id -u)/${LAUNCH_LABEL}" 2>/dev/null | sed -n '1,80p' || true
    fi
    echo ""
    echo "launchd stdout: $LAUNCHD_OUT_LOG"
    tail -n 40 "$LAUNCHD_OUT_LOG" 2>/dev/null || true
    echo ""
    echo "launchd stderr: $LAUNCHD_ERR_LOG"
    tail -n 40 "$LAUNCHD_ERR_LOG" 2>/dev/null || true
    echo ""
    echo -e "${YELLOW}如果错误包含 Operation not permitted，说明 macOS 阻止后台服务访问 Documents/Desktop/Downloads 等隐私目录。${NC}"
    echo -e "${YELLOW}解决办法: 将项目运行目录迁到非隐私目录，或在 系统设置 > 隐私与安全性 > 完全磁盘访问权限 中授权 bash/launchctl。${NC}"
}

ensure_backend_env() {
    cd "$BACKEND_DIR"
    if [ ! -d "venv" ]; then
        echo -e "${YELLOW}  创建后端虚拟环境...${NC}"
        python3 -m venv venv
    fi
    if [ ! -f "venv/.deps_installed" ] || [ requirements.txt -nt "venv/.deps_installed" ]; then
        echo -e "${YELLOW}  安装/更新后端依赖...${NC}"
        venv/bin/python -m pip install -r requirements.txt -q
        venv/bin/python -m pip install pytrends openai -q
        touch "venv/.deps_installed"
    fi
}

ensure_frontend_env() {
    cd "$FRONTEND_DIR"
    if [ ! -d "node_modules" ]; then
        echo -e "${YELLOW}  安装前端依赖...${NC}"
        npm install --silent
    fi
}

ensure_scraper_env() {
    cd "$SCRAPER_DIR"
    if [ ! -d "venv" ]; then
        echo -e "${YELLOW}  创建 1688 爬虫虚拟环境...${NC}"
        python3 -m venv venv
    fi
    if [ ! -f "venv/.deps_installed" ] || [ requirements.txt -nt "venv/.deps_installed" ]; then
        echo -e "${YELLOW}  安装/更新 1688 爬虫依赖...${NC}"
        venv/bin/python -m pip install -r requirements.txt -q
        touch "venv/.deps_installed"
    fi
}

frontend_build_required() {
    cd "$FRONTEND_DIR"
    if [ ! -d ".next" ]; then
        return 0
    fi
    if find src package.json package-lock.json next.config.js tsconfig.json tailwind.config.js postcss.config.js -newer .next -print -quit 2>/dev/null | grep -q .; then
        return 0
    fi
    return 1
}

start_backend() {
    echo -e "${YELLOW}[1/4] 启动后端 API (${BACKEND_HOST}:${BACKEND_PORT})...${NC}"
    ensure_backend_env
    local backend_python="$BACKEND_DIR/venv/bin/python"
    local reload_args=()
    if $DEV_MODE; then
        reload_args=(--reload --reload-dir app/)
    fi
    if $DEV_MODE; then
        DEBUG=false "$backend_python" -m uvicorn app.main:app \
            --host "$BACKEND_HOST" \
            --port "$BACKEND_PORT" \
            "${reload_args[@]}" \
            --no-access-log > "$BACKEND_LOG" 2>&1 &
    else
        DEBUG=false "$backend_python" -m uvicorn app.main:app \
            --host "$BACKEND_HOST" \
            --port "$BACKEND_PORT" \
            --no-access-log > "$BACKEND_LOG" 2>&1 &
    fi
    BACKEND_PID=$!
    echo "  后端 PID: $BACKEND_PID"
    echo "  后端日志: $BACKEND_LOG"
    wait_for_url "后端健康检查" "$HEALTH_URL" 45
}

start_frontend() {
    echo -e "${YELLOW}[2/4] 启动前端 Web (${FRONTEND_HOST}:${FRONTEND_PORT})...${NC}"
    ensure_frontend_env
    if $DEV_MODE; then
        npm run dev -- --hostname "$FRONTEND_HOST" --port "$FRONTEND_PORT" > "$FRONTEND_LOG" 2>&1 &
    else
        if frontend_build_required; then
            echo -e "${YELLOW}  前端构建产物缺失或已过期，先构建...${NC}"
            npm run build
        fi
        npm run start -- --hostname "$FRONTEND_HOST" --port "$FRONTEND_PORT" > "$FRONTEND_LOG" 2>&1 &
    fi
    FRONTEND_PID=$!
    echo "  前端 PID: $FRONTEND_PID"
    echo "  前端日志: $FRONTEND_LOG"
    wait_for_url "前端页面" "$LOGIN_URL" 60
}

start_scraper() {
    if ! $WITH_SCRAPER; then
        return
    fi

    echo -e "${YELLOW}[3/4] 启动 1688 爬虫 (${SCRAPER_HOST}:${SCRAPER_PORT})...${NC}"
    if scraper_service_ready; then
        echo -e "  ${GREEN}复用已健康的 1688 本地服务；浏览器未连接也不影响服务就绪${NC}"
        SCRAPER_OWNED=false
        return
    fi
    if [ -n "$(port_pids "$SCRAPER_PORT")" ]; then
        echo -e "  ${RED}端口 ${SCRAPER_PORT} 已被占用且未返回采集器健康状态，不启动第二实例${NC}"
        return 1
    fi
    if [ ! -d "$SCRAPER_DIR" ]; then
        echo -e "  ${YELLOW}跳过: 未找到 $SCRAPER_DIR${NC}"
        return
    fi

    cd "$SCRAPER_DIR"
    ensure_scraper_env

    local scraper_python="$SCRAPER_DIR/venv/bin/python"
    local reload_args=()
    if $DEV_MODE; then
        reload_args=(--reload --reload-dir app/)
    fi
    if $DEV_MODE; then
        S1688_PORT="$SCRAPER_PORT" \
        S1688_HEADLESS=true \
        S1688_REDIS_URL="${S1688_REDIS_URL:-redis://localhost:6379/2}" \
        S1688_CDP_URL="$CDP_URL" \
        "$scraper_python" -m uvicorn app.main:app \
            --host "$SCRAPER_HOST" \
            --port "$SCRAPER_PORT" \
            "${reload_args[@]}" \
            --no-access-log > "$SCRAPER_LOG" 2>&1 &
    else
        S1688_PORT="$SCRAPER_PORT" \
        S1688_HEADLESS=true \
        S1688_REDIS_URL="${S1688_REDIS_URL:-redis://localhost:6379/2}" \
        S1688_CDP_URL="$CDP_URL" \
        "$scraper_python" -m uvicorn app.main:app \
            --host "$SCRAPER_HOST" \
            --port "$SCRAPER_PORT" \
            --no-access-log > "$SCRAPER_LOG" 2>&1 &
    fi
    SCRAPER_PID=$!
    SCRAPER_OWNED=true
    echo "  爬虫 PID: $SCRAPER_PID"
    echo "  爬虫日志: $SCRAPER_LOG"
    wait_for_scraper_service "采集 HTTP 服务健康" 30
}

verify_stack() {
    echo -e "${YELLOW}[4/4] 验证网页端入口...${NC}"
    wait_for_url "API 代理" "$API_PROXY_URL" 30
    wait_for_url "未登录业务访问控制" "$RISK_CATEGORIES_URL" 30 401
    if $WITH_SCRAPER; then
        wait_for_scraper_service "采集 HTTP 服务健康" 60
    fi
}

pid_alive() {
    local pid=${1:-}
    [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null
}

url_ready() {
    local url=$1
    local code
    code="$(curl -s -o /dev/null -w "%{http_code}" --max-time 8 "$url" 2>/dev/null || echo "000")"
    case "$code" in
        200|204|301|302|307|308|401|403)
            return 0
            ;;
        *)
            return 1
            ;;
    esac
}

scraper_service_ready() {
    local body
    body="$(curl -fsS --max-time 5 "$SCRAPER_HEALTH_URL" 2>/dev/null)" || return 1
    printf '%s' "$body" | python3 -c 'import json,sys; data=json.load(sys.stdin); sys.exit(0 if isinstance(data,dict) and data.get("status")=="ok" and isinstance(data.get("browser_ready"),bool) else 1)' 2>/dev/null
}

wait_for_scraper_service() {
    local label=$1
    local timeout=${2:-60}
    local elapsed=0

    echo -n "  等待 ${label}"
    while [ "$elapsed" -lt "$timeout" ]; do
        if scraper_service_ready; then
            echo -e " ${GREEN}OK${NC}"
            return 0
        fi
        sleep 2
        elapsed=$((elapsed + 2))
        printf "."
    done
    echo -e " ${RED}TIMEOUT${NC}"
    return 1
}

monitor_stack() {
    echo ""
    echo "健康巡检已启用：核心 Web 服务连续 3 次异常才交给 launchd/后台入口重启。"
    local core_failures=0
    while true; do
        sleep 30
        local failure_reason=""
        if ! url_ready "$HEALTH_URL"; then
            failure_reason="后端健康检查失败"
        elif ! pid_alive "${BACKEND_PID:-}"; then
            BACKEND_PID="$(port_pids "$BACKEND_PORT" | head -n 1)"
        fi
        if [ -z "$failure_reason" ] && ! url_ready "$LOGIN_URL"; then
            failure_reason="前端页面健康检查失败"
        elif ! pid_alive "${FRONTEND_PID:-}"; then
            FRONTEND_PID="$(port_pids "$FRONTEND_PORT" | head -n 1)"
        fi
        if [ -z "$failure_reason" ] && ! url_ready "$API_PROXY_URL"; then
            failure_reason="前端 API 代理健康检查失败"
        fi

        if [ -n "$failure_reason" ]; then
            core_failures=$((core_failures + 1))
            echo -e "${YELLOW}${failure_reason}（${core_failures}/3），暂不重启。${NC}"
        else
            core_failures=0
        fi
        if [ "$core_failures" -ge 3 ]; then
            echo -e "${RED}核心 Web 服务连续 3 次异常，触发整栈重启。${NC}"
            stop_owned_services
            exit 1
        fi

        # 1688 是按需能力。健康巡检不得调用 browser/start，也不能因爬虫
        # 或浏览器异常拖垮 Web 主服务。
        # Do not adopt an independently started scraper PID into our ownership.
    done
}

start_web() {
    echo -e "${BLUE}========================================${NC}"
    echo -e "${BLUE}  ProductScout Web${NC}"
    echo -e "${BLUE}  唯一访问入口: ${WEB_URL}${NC}"
    echo -e "${BLUE}  后端 API: http://${BACKEND_HOST}:${BACKEND_PORT}${NC}"
    echo -e "${BLUE}  模式: $($DEV_MODE && echo '开发' || echo '生产预览')${NC}"
    echo -e "${BLUE}========================================${NC}"
    echo ""

    stop_web_services
    trap 'stop_owned_services; exit 0' INT TERM
    echo ""
    start_backend
    start_frontend
    start_scraper
    verify_stack

    echo ""
    echo -e "${GREEN}========================================${NC}"
    echo -e "${GREEN}  ProductScout Web 已就绪${NC}"
    echo -e "${GREEN}  打开: ${WEB_URL}${NC}"
    echo -e "${GREEN}  风险扫描: ${WEB_URL}/risk${NC}"
    echo -e "${GREEN}  机会发现: ${WEB_URL}/niche-finder${NC}"
    echo -e "${GREEN}  后端文档: http://${BACKEND_HOST}:${BACKEND_PORT}/docs${NC}"
    echo -e "${GREEN}========================================${NC}"
    echo ""
    echo "日志:"
    echo "  后端: tail -f $BACKEND_LOG"
    echo "  前端: tail -f $FRONTEND_LOG"
    if $WITH_SCRAPER; then
        echo "  爬虫: tail -f $SCRAPER_LOG"
    fi
    echo ""
    echo "按 Ctrl+C 停止本次启动的服务；也可运行 ./run.sh --stop"

    monitor_stack
}

start_web_daemon() {
    echo -e "${BLUE}========================================${NC}"
    echo -e "${BLUE}  ProductScout Web 后台模式${NC}"
    echo -e "${BLUE}  唯一访问入口: ${WEB_URL}${NC}"
    echo -e "${BLUE}========================================${NC}"
    echo ""

    stop_web_services

    echo -e "${YELLOW}[1/2] 后台启动 Web 服务...${NC}"
    local daemon_args=()
    if $WITH_SCRAPER; then
        daemon_args=(--with-scraper)
    fi

    python3 - "$PROJECT_DIR" ${daemon_args[@]+"${daemon_args[@]}"} <<'PY'
import os
import subprocess
import sys

project_dir = sys.argv[1]
extra_args = sys.argv[2:]
log_path = os.path.join(project_dir, "productscout-web.log")
err_path = os.path.join(project_dir, "productscout-web.err.log")
stdout = open(log_path, "ab", buffering=0)
stderr = open(err_path, "ab", buffering=0)
proc = subprocess.Popen(
    ["/bin/bash", os.path.join(project_dir, "run.sh"), *extra_args],
    cwd=project_dir,
    stdout=stdout,
    stderr=stderr,
    stdin=subprocess.DEVNULL,
    start_new_session=True,
)
print(proc.pid)
PY

    echo -e "${YELLOW}[2/2] 验证网页端入口...${NC}"
    wait_for_url "后端健康检查" "$HEALTH_URL" 60
    wait_for_url "前端页面" "$LOGIN_URL" 60
    wait_for_url "API 代理" "$API_PROXY_URL" 30
    wait_for_url "未登录业务访问控制" "$RISK_CATEGORIES_URL" 30 401
    if $WITH_SCRAPER; then
        wait_for_scraper_service "采集 HTTP 服务健康" 60
    fi

    echo ""
    echo -e "${GREEN}ProductScout Web 后台服务已就绪${NC}"
    echo -e "${GREEN}打开: ${WEB_URL}${NC}"
    echo "停止: ./run.sh --stop"
    echo "状态: ./run.sh --status"
}

start_full_stack() {
    if ! command -v docker >/dev/null 2>&1 || ! docker compose version >/dev/null 2>&1; then
        echo -e "${RED}完整模式需要 Docker Desktop 和 docker compose。${NC}"
        return 1
    fi
    echo -e "${BLUE}启动 ProductScout 完整模式...${NC}"
    stop_all
    docker compose up -d --build
    wait_for_url "后端健康检查" "$HEALTH_URL" 120
    wait_for_url "前端页面" "$LOGIN_URL" 120
    wait_for_url "1688 爬虫" "$SCRAPER_HEALTH_URL" 120
    echo ""
    docker compose ps
    echo -e "${GREEN}完整模式已就绪: ${WEB_URL}${NC}"
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
# A managed gateway owns both public ports. Never kill it to open the desktop app.
if [[ -f "$HOME/Library/LaunchAgents/com.productscout.gateway.plist" ]]; then
    case "$COMMAND" in
        start|daemon)
            if ! $DEV_MODE; then
                wait_for_url "双版本入口" "http://127.0.0.1:8000/ready" 45
                wait_for_url "前端 API" "$API_PROXY_URL" 30
                if $WITH_SCRAPER; then
                    export S1688_REDIS_URL="${S1688_REDIS_URL:-unix://$HOME/.productscout-cache/cache.sock?db=2}"
                    start_scraper
                fi
                echo "ProductScout 双版本服务已运行 $WEB_URL"
                exit 0
            fi
            echo "本机端口已由双版本入口托管，请在独立端口启动开发服务。" >&2
            exit 1 ;;
        status) ;;
        *) echo "双版本入口正在托管，请按 docs/operations-1.3.50.md 管理服务，避免中断访问。" >&2
           exit 1 ;;
    esac
fi
case "$COMMAND" in
    stop)
        stop_all
        ;;
    status)
        status
        ;;
    daemon)
        start_web_daemon
        ;;
    full)
        start_full_stack
        ;;
    install-service)
        install_service
        ;;
    uninstall-service)
        uninstall_service
        ;;
    restart-service)
        restart_service
        ;;
    start)
        start_web
        ;;
esac
fi
