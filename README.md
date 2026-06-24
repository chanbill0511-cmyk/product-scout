# ProductScout - 亚马逊智能选品平台
# 本地开发启动指南

## 快速启动

### 方式一：直接启动（无 Docker）

```bash
# 1. 启动后端
cd backend
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000

# 2. 新终端，启动前端
cd frontend
npm install
npm run dev

# 3. 访问
# 前端: http://localhost:3000
# 后端 API 文档: http://localhost:8000/docs
```

### 方式二：Docker Compose

```bash
# 启动所有服务
docker compose up -d

# 查看日志
docker compose logs -f backend

# 停止
docker compose down
```

## 项目结构

```
product-scout/
├── backend/           # Python FastAPI 后端
│   ├── app/
│   │   ├── api/v1/    # API 路由
│   │   ├── models/    # ORM 模型
│   │   ├── schemas/   # Pydantic 模型
│   │   ├── services/  # 业务逻辑
│   │   ├── utils/     # 工具函数
│   │   └── core/      # 基础设施
│   └── requirements.txt
├── frontend/          # Next.js 前端
│   └── src/
│       ├── app/       # 页面
│       ├── components/# 组件
│       └── stores/    # 状态管理
└── knowledge-base/    # 合规认证知识库
```

## 配置

复制 `backend/.env.example` 为 `backend/.env`，填入 API Key：

- `CLAUDE_API_KEY`: 启用 AI 分析（不填则使用离线模式）
- `SP_API_*`: 接入 Amazon 真实数据（不填则使用模拟数据）