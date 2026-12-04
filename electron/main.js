const { app, BrowserWindow, shell, dialog, nativeImage } = require('electron');
const path = require('path');
const { spawn, execSync } = require('child_process');
const http = require('http');
const fs = require('fs');

// ─── 版本号 ───────────────────────────────────────────
const APP_VERSION = (() => {
  try {
    // 打包模式：VERSION 在 Resources/ 下（app.isPackaged 在 ready 前也返回正确值）
    if (app.isPackaged) {
      const vPath = path.join(process.resourcesPath, 'VERSION');
      if (fs.existsSync(vPath)) return fs.readFileSync(vPath, 'utf-8').trim();
    }
    // 开发模式：从项目根目录读取
    const vPath = path.join(__dirname, '..', 'VERSION');
    if (fs.existsSync(vPath)) return fs.readFileSync(vPath, 'utf-8').trim();
    const pkg = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'package.json'), 'utf-8'));
    return pkg.version || '1.0.0';
  } catch {
    return '1.0.0';
  }
})();

console.log(`[ProductScout] v${APP_VERSION}`);

// ─── 配置 ───────────────────────────────────────────
const BACKEND_PORT = 8000;
const FRONTEND_PORT = 3000;
const SCRAPER_PORT = 8002;
const CDP_PORT = 9222;
const isPackaged = app.isPackaged;

// 打包后路径 vs 开发路径
// 注意：asar:false 时，files → Resources/app/，extraResources → Resources/
const BACKEND_DIR = isPackaged
  ? path.join(process.resourcesPath, 'backend')
  : path.join(__dirname, '..', 'backend');

const FRONTEND_DIR = isPackaged
  ? path.join(process.resourcesPath, 'frontend')
  : path.join(__dirname, '..', 'frontend');

const ICON_PATH = isPackaged
  ? path.join(process.resourcesPath, 'icon.icns')
  : path.join(__dirname, '..', 'assets', 'icon.png');

let backendProcess = null;
let frontendProcess = null;
let scraperProcess = null;
let mainWindow = null;
let splashWindow = null;

// 日志目录（打包模式写入 userData，避免子进程 dock 图标）
const LOG_DIR = isPackaged ? app.getPath('userData') : path.join(__dirname, '..');
const FRONTEND_LOG = path.join(LOG_DIR, 'frontend.log');
const BACKEND_LOG = path.join(LOG_DIR, 'backend.log');

// ─── 工具函数 ───────────────────────────────────────
function waitForPort(port, timeout = 120000) {
  return new Promise((resolve, reject) => {
    const start = Date.now();
    const check = () => {
      const req = http.get(`http://localhost:${port}/health`, (res) => {
        resolve(true);
      });
      req.on('error', () => {
        if (Date.now() - start > timeout) {
          reject(new Error(`端口 ${port} 启动超时`));
        } else {
          setTimeout(check, 500);
        }
      });
      req.end();
    };
    check();
  });
}

function getPythonPath() {
  // 候选路径：系统 Python、Homebrew、pyenv、Xcode
  const candidates = [
    path.join(BACKEND_DIR, 'venv', 'bin', 'python3'),
    path.join(BACKEND_DIR, 'venv', 'bin', 'python'),
    'python3',
    'python',
    '/usr/local/bin/python3',
    '/usr/bin/python3',
    '/opt/homebrew/bin/python3',
  ];

  for (const cmd of candidates) {
    try {
      const result = execSync(`"${cmd}" -c "import sys; print(sys.version)" 2>/dev/null`, {
        stdio: 'pipe',
        timeout: 5000,
      });
      const version = result.toString().trim();
      console.log(`[ProductScout] 找到 Python: ${cmd} (${version.split(' ')[0]})`);
      return cmd;
    } catch (e) {
      // 继续尝试下一个
    }
  }

  // 全部失败，返回默认值（后续会报友好错误）
  return 'python3';
}

// ─── 启动后端 ───────────────────────────────────────
function startBackend() {
  const pythonPath = getPythonPath();
  const venvDir = path.join(BACKEND_DIR, 'venv');
  const uvicornPath = path.join(venvDir, 'bin', 'uvicorn');
  const requirementsPath = path.join(BACKEND_DIR, 'requirements.txt');

  // 如果 venv 不存在，自动创建
  if (!fs.existsSync(venvDir)) {
    console.log('[ProductScout] 创建 Python 虚拟环境...');
    try {
      execSync(`"${pythonPath}" -m venv "${venvDir}"`, { cwd: BACKEND_DIR, stdio: 'pipe' });
      execSync(`"${venvDir}/bin/pip" install -r "${requirementsPath}" -q`, { cwd: BACKEND_DIR, stdio: 'pipe' });
      console.log('[ProductScout] 虚拟环境创建完成');
    } catch (err) {
      console.error('[ProductScout] 虚拟环境创建失败:', err.message);
    }
  }

  // 优先使用 venv 中的 uvicorn，否则用 python -m uvicorn
  let cmd, args;
  if (fs.existsSync(uvicornPath)) {
    cmd = uvicornPath;
    args = ['app.main:app', '--host', '0.0.0.0', '--port', String(BACKEND_PORT)];
  } else {
    cmd = pythonPath;
    args = ['-m', 'uvicorn', 'app.main:app', '--host', '0.0.0.0', '--port', String(BACKEND_PORT)];
  }

  console.log(`[ProductScout] 启动后端: ${cmd} ${args.join(' ')}`);
  console.log(`[ProductScout] 工作目录: ${BACKEND_DIR}`);

  backendProcess = spawn(cmd, args, {
    cwd: BACKEND_DIR,
    env: { ...process.env, PYTHONUNBUFFERED: '1' },
    stdio: ['ignore', 'pipe', 'pipe'],
  });

  backendProcess.stdout.on('data', (data) => {
    console.log(`[Backend] ${data.toString().trim()}`);
  });

  backendProcess.stderr.on('data', (data) => {
    console.error(`[Backend] ${data.toString().trim()}`);
  });

  backendProcess.on('error', (err) => {
    console.error('[Backend] 启动失败:', err.message);
  });

  backendProcess.on('exit', (code) => {
    console.log(`[Backend] 进程退出, 退出码: ${code}`);
    backendProcess = null;
  });
}

// ─── 启动前端 ───────────────────────────────────────
function startFrontend() {
  if (isPackaged) {
    // 打包模式：frontend 在 Resources/frontend/，直接使用 node 运行 next start
    const nextCli = path.join(FRONTEND_DIR, 'node_modules', 'next', 'dist', 'bin', 'next');

    console.log(`[ProductScout] 启动前端 (打包模式): ${nextCli} start`);
    console.log(`[ProductScout] 工作目录: ${FRONTEND_DIR}`);
    console.log(`[ProductScout] 日志: ${FRONTEND_LOG}`);

    const logFd = fs.openSync(FRONTEND_LOG, 'a');

    frontendProcess = spawn(process.execPath, [nextCli, 'start'], {
      cwd: FRONTEND_DIR,
      detached: true,
      env: {
        ...process.env,
        ELECTRON_RUN_AS_NODE: '1',
        NODE_ENV: 'production',
        NEXT_TELEMETRY_DISABLED: '1',
        PORT: String(FRONTEND_PORT),
      },
      stdio: ['ignore', logFd, logFd],
    });

    frontendProcess.on('exit', () => {
      try { fs.closeSync(logFd); } catch (e) {}
    });
  } else {
    // 开发模式：使用 npm run start
    const npm = process.platform === 'win32' ? 'npm.cmd' : 'npm';
    console.log(`[ProductScout] 启动前端 (开发模式): ${npm} run start`);

    frontendProcess = spawn(npm, ['run', 'start'], {
      cwd: FRONTEND_DIR,
      env: { ...process.env, BROWSER: 'none' },
      stdio: ['ignore', 'pipe', 'pipe'],
    });
  }

  if (!isPackaged) {
    frontendProcess.stdout.on('data', (data) => {
      console.log(`[Frontend] ${data.toString().trim()}`);
    });

    frontendProcess.stderr.on('data', (data) => {
      console.error(`[Frontend] ${data.toString().trim()}`);
    });
  }

  frontendProcess.on('error', (err) => {
    console.error('[Frontend] 启动失败:', err.message);
  });

  frontendProcess.on('exit', (code) => {
    console.log(`[Frontend] 进程退出, 退出码: ${code}`);
    frontendProcess = null;
  });
}

// ─── 1688 爬虫 (CDP 模式) ───────────────────────────
const SCRAPER_DIR = isPackaged
  ? path.join(process.resourcesPath, '1688-scraper')
  : path.join(__dirname, '..', '..', '1688-scraper');

function startScraper() {
  if (!fs.existsSync(SCRAPER_DIR)) {
    console.log('[ProductScout] 1688-scraper 目录未找到，跳过');
    return;
  }
  const startScript = path.join(SCRAPER_DIR, 'start_cdp.sh');
  if (!fs.existsSync(startScript)) {
    console.log('[ProductScout] start_cdp.sh 未找到，跳过');
    return;
  }
  console.log('[ProductScout] 启动 1688 爬虫...');
  scraperProcess = spawn('bash', [startScript], {
    cwd: SCRAPER_DIR,
    env: { ...process.env },
    stdio: ['ignore', 'pipe', 'pipe'],
    detached: true,
  });
  scraperProcess.unref(); // 避免 Electron 退出时阻塞
  scraperProcess.stdout.on('data', (d) => console.log(`[Scraper] ${d.toString().trim()}`));
  scraperProcess.stderr.on('data', (d) => console.error(`[Scraper] ${d.toString().trim()}`));
  scraperProcess.on('error', (e) => console.log('[Scraper] 启动失败(非致命):', e.message));
  scraperProcess.on('exit', (code) => { console.log(`[Scraper] 退出 code=${code}`); scraperProcess = null; });
}

function stopScraper() {
  if (scraperProcess) {
    try { process.kill(-scraperProcess.pid, 'SIGTERM'); } catch (e) {}
    scraperProcess = null;
  }
  try { execSync(`pkill -f "uvicorn.*app.main.*${SCRAPER_PORT}" 2>/dev/null || true`, { stdio: 'pipe' }); } catch (e) {}
}

// ─── 清理进程 ───────────────────────────────────────
function cleanup() {
  stopScraper();
  console.log('[ProductScout] 正在清理进程...');

  if (backendProcess) {
    backendProcess.kill('SIGTERM');
    try { process.kill(-backendProcess.pid, 'SIGTERM'); } catch (e) {}
  }
  if (frontendProcess) {
    frontendProcess.kill('SIGTERM');
    try { process.kill(-frontendProcess.pid, 'SIGTERM'); } catch (e) {}
  }

  backendProcess = null;
  frontendProcess = null;
}

// ─── 创建主窗口 ─────────────────────────────────────
function createMainWindow() {
  mainWindow = new BrowserWindow({
    width: 1400,
    height: 900,
    minWidth: 1024,
    minHeight: 700,
    title: `ProductScout v${APP_VERSION} - 亚马逊智能选品平台`,
    icon: ICON_PATH,
    backgroundColor: '#0F172A',
    show: false,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
    },
  });

  mainWindow.loadURL(`http://localhost:${FRONTEND_PORT}`);

  mainWindow.once('ready-to-show', () => {
    if (splashWindow) {
      splashWindow.close();
      splashWindow = null;
    }
    mainWindow.show();
  });

  mainWindow.on('closed', () => {
    mainWindow = null;
  });

  // 在外部浏览器打开链接
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    shell.openExternal(url);
    return { action: 'deny' };
  });
}

// ─── 启动画面 ───────────────────────────────────────
function createSplashWindow() {
  splashWindow = new BrowserWindow({
    width: 480,
    height: 360,
    frame: false,
    transparent: false,
    resizable: false,
    backgroundColor: '#0F172A',
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
    },
  });

  const splashHTML = `
  <!DOCTYPE html>
  <html>
  <head>
    <meta charset="UTF-8">
    <style>
      * { margin: 0; padding: 0; box-sizing: border-box; }
      body {
        background: #0F172A;
        color: #F8FAFC;
        font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
        display: flex;
        flex-direction: column;
        align-items: center;
        justify-content: center;
        height: 100vh;
        -webkit-app-region: drag;
        user-select: none;
      }
      .logo {
        width: 80px;
        height: 80px;
        border-radius: 20px;
        background: linear-gradient(135deg, #2563EB, #7C3AED);
        display: flex;
        align-items: center;
        justify-content: center;
        margin-bottom: 24px;
        box-shadow: 0 8px 32px rgba(37, 99, 235, 0.3);
      }
      .logo svg { width: 44px; height: 44px; }
      .title {
        font-size: 28px;
        font-weight: 700;
        letter-spacing: -0.5px;
        margin-bottom: 6px;
      }
      .subtitle {
        font-size: 14px;
        color: #94A3B8;
        margin-bottom: 32px;
      }
      .version {
        font-size: 11px;
        color: #475569;
        margin-bottom: 24px;
        font-family: 'SF Mono', 'Menlo', monospace;
      }
      .loader {
        width: 200px;
        height: 4px;
        background: #1E293B;
        border-radius: 2px;
        overflow: hidden;
      }
      .loader-bar {
        height: 100%;
        width: 30%;
        background: linear-gradient(90deg, #2563EB, #7C3AED);
        border-radius: 2px;
        animation: loading 1.5s ease-in-out infinite;
      }
      @keyframes loading {
        0% { transform: translateX(-100%); }
        100% { transform: translateX(400%); }
      }
      .status {
        margin-top: 16px;
        font-size: 12px;
        color: #64748B;
      }
    </style>
  </head>
  <body>
    <div class="logo">
      <svg viewBox="0 0 48 48" fill="none">
        <circle cx="24" cy="24" r="20" stroke="white" stroke-width="2.5" fill="none"/>
        <path d="M24 6 L30 18 L24 14 L18 18 Z" fill="white" opacity="0.9"/>
        <circle cx="24" cy="24" r="5" fill="white"/>
        <line x1="24" y1="29" x2="24" y2="42" stroke="white" stroke-width="2.5" stroke-linecap="round"/>
        <line x1="16" y1="38" x2="32" y2="38" stroke="white" stroke-width="2" stroke-linecap="round" opacity="0.6"/>
      </svg>
    </div>
    <div class="title">ProductScout</div>
    <div class="subtitle">亚马逊智能选品平台</div>
    <div class="version">v${APP_VERSION}</div>
    <div class="loader">
      <div class="loader-bar"></div>
    </div>
    <div class="status" id="status">正在启动服务...</div>
    <script>
      const { ipcRenderer } = require('electron');
      ipcRenderer.on('status', (_, msg) => {
        document.getElementById('status').textContent = msg;
      });
    </script>
  </body>
  </html>`;

  splashWindow.loadURL(`data:text/html;charset=utf-8,${encodeURIComponent(splashHTML)}`);
}

// ─── 检查端口是否被占用 ─────────────────────────────
function isPortInUse(port) {
  return new Promise((resolve) => {
    const server = require('net').createServer();
    server.once('error', () => resolve(true));
    server.once('listening', () => {
      server.close();
      resolve(false);
    });
    server.listen(port, '127.0.0.1');
  });
}

// ─── 应用生命周期 ───────────────────────────────────
app.whenReady().then(async () => {
  console.log(`[ProductScout] 应用启动中... v${APP_VERSION}`);
  console.log(`[ProductScout] 模式: ${isPackaged ? '打包' : '开发'}`);
  console.log(`[ProductScout] 后端目录: ${BACKEND_DIR}`);
  console.log(`[ProductScout] 前端目录: ${FRONTEND_DIR}`);

  // ─── 旧版本自动卸载检测 ─────────────────────────────
  if (isPackaged && app.getPath('exe').includes('/Applications/')) {
    // 检查是否有旧版本残留
    const oldDmgMounts = execSync('ls /Volumes/ 2>/dev/null || echo ""', { encoding: 'utf-8' }).trim();
    const oldProductScout = oldDmgMounts.split('\n').filter(m => m.startsWith('ProductScout'));
    if (oldProductScout.length > 0) {
      console.log('[ProductScout] 检测到旧版本 DMG 挂载，尝试自动卸载...');
      oldProductScout.forEach(m => {
        try {
          execSync(`hdiutil detach "/Volumes/${m}" -quiet 2>/dev/null || true`, { stdio: 'pipe' });
          console.log(`[ProductScout] 已卸载: /Volumes/${m}`);
        } catch (e) {}
      });
    }
  }

  // 显示启动画面
  createSplashWindow();

  try {
    // 检查端口占用
    const backendInUse = await isPortInUse(BACKEND_PORT);
    const frontendInUse = await isPortInUse(FRONTEND_PORT);

    if (backendInUse || frontendInUse) {
      const ports = [];
      if (backendInUse) ports.push(`${BACKEND_PORT} (后端)`);
      if (frontendInUse) ports.push(`${FRONTEND_PORT} (前端)`);
      const result = dialog.showMessageBoxSync({
        type: 'warning',
        title: '端口被占用',
        message: `端口 ${ports.join(', ')} 已被占用`,
        detail: '这可能是另一个 ProductScout 实例正在运行。\n\n点击"确定"尝试继续，点击"取消"退出。',
        buttons: ['确定', '取消'],
        defaultId: 0,
      });
      if (result === 1) {
        app.quit();
        return;
      }
    }

    // 启动后端
    if (splashWindow) splashWindow.webContents.send('status', '正在启动后端服务...');
    startBackend();
    await waitForPort(BACKEND_PORT);
    console.log('[ProductScout] 后端已就绪');

    // 启动 1688 爬虫（非阻塞，静默失败）
    if (splashWindow) splashWindow.webContents.send('status', '正在连接 1688 数据源...');
    startScraper();

    // 启动前端
    if (splashWindow) splashWindow.webContents.send('status', '正在启动前端界面...');
    startFrontend();
    await waitForPort(FRONTEND_PORT);
    console.log('[ProductScout] 前端已就绪');

    // 创建主窗口
    createMainWindow();
  } catch (err) {
    console.error('[ProductScout] 启动失败:', err.message);
    if (splashWindow) splashWindow.close();

    const errMsg = err.message || String(err);
    let hint = '';
    if (errMsg.includes('Python') || errMsg.includes('python') || errMsg.includes('uvicorn') || errMsg.includes('venv')) {
      hint = '\n\n请确保已安装 Python 3.9+:\n  brew install python@3.12\n 或 https://www.python.org/downloads/';
    } else if (errMsg.includes('端口') || errMsg.includes('port') || errMsg.includes('EADDRINUSE')) {
      hint = '\n\n请关闭占用端口 8000/3000 的程序后重试';
    } else {
      hint = '\n\n请查看日志: ~/Library/Application Support/productscout/frontend.log';
    }

    dialog.showErrorBox('启动失败', `无法启动 ProductScout:\n${errMsg}${hint}`);
    app.quit();
  }
});

app.on('window-all-closed', () => {
  cleanup();
  app.quit();
});

app.on('before-quit', () => {
  cleanup();
});

app.on('activate', () => {
  if (mainWindow === null) {
    createMainWindow();
  }
});