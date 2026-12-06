# ProductScout — 个人跨境选品工作台

默认从 **Amazon 美国站机会研究 → 多 ASIN 参考 → 产品方案 → 1688 找货 → 候选决策与执行** 推进；也可从已有1688货源反向建立市场机会。首页进入“市场机会”，“待办与复盘”保留已有候选的后续工作。

1.3新增不可变产品方案版本、多货源与报价数量档、官方研究后台任务，以及方案到候选的原子转换。目录、竞争价格、费用估算、上架限制及 Customer Feedback 各自显示来源和适用范围；官方接口接通不会自动补齐市场需求或放行采购。手工和具名 CSV/XLSX 仍可提供需求资料，其他工具在对应任务中辅助使用。

设计与本轮证据见[完整实施方案](docs/AMAZON_US_SOURCING_PLAN_20261109.md)和[实施台账](docs/MARKET_OPPORTUNITY_IMPLEMENTATION_20261109.md)。既有候选操作见[个人工作台说明](docs/PERSONAL_WORKBENCH_GUIDE.md)，数据恢复见[完整工作区恢复](docs/WORKSPACE_RECOVERY.md)。

本版本的正式决策遵循“真实数据优先、未知明确显示、模拟数据不参与评分”：

- `/opportunities` 保存研究范围、多 ASIN、方案版本、找货与原始研究结果；
- `/candidates` 将市场、1688 供应链、成本、风险、证据与复盘归入同一候选产品；
- 核心证据不足时返回 `INSUFFICIENT_DATA`，不会输出伪精确推荐；
- 证据统一为 `OBSERVED / DERIVED / INFERRED / SIMULATED / UNKNOWN`；
- 利润计算提供乐观、基准、悲观三情景、费用版本和首单预算模拟；
- 影响评估的资料变更会归档评估版本与数据快照；读取、比较和查看变化不会写入新事实。
- 候选使用 SQLite 事务、版本冲突保护与不可变历史，支持决策单和30/60/90天上架复盘。
- 本地证据摘要无需AI；可选AI仅提出可追溯的待核验假设，SP-API、1688委派及摘要调用默认关闭。

## 工作区数据用途

1.3.45 起，既有工作区及默认安装的全部资料均为测试数据。原始提供方（如 Amazon 或 1688）只表示来源。当前工作区后续新增的记录继续用于测试。查看或下载旧商品请在“工具 → 数据导出”选择“测试数据”，再勾选商品。正式导出在测试工作区返回空集，查询失败单独报错。文件仅包含商品原字段，避免把估计成本、风险和利润误当成事实。

仅对全新独立安装，可在首次初始化前设置 `PRODUCTSCOUT_NEW_WORKSPACE=production`。使用独立的空数据目录、账户库、选品库、报表收件箱、采集器与缓存，禁止复用测试凭据目录或旧资料。账户库已登记为测试时不会因环境变量切换用途。正式库和选品目录绑定，恢复时需要一起保留 workspace.binding 和两库。未提供一键转正操作。

发布前在 frontend 使用 Node 22 和 npm ci，然后在仓库根执行 `python3 scripts/verify_local.py`。脚本覆盖后端、采集器、恢复、前端旅程和生产构建。实际业务库仍需按恢复手册单独演练。

## 当前运行策略

当前阶段只使用网页端，不启动 Electron，不做 macOS/Android/iOS 打包。

唯一访问入口：

```bash
http://127.0.0.1:3000
```

后端 API：

```bash
http://127.0.0.1:8000
```

不要再使用 `3001`。如果浏览器还停在 `localhost:3001`，看到的可能是旧服务、旧窗口或缓存页面。

## 启动

```bash
cd /Users/will/ProductScout/product-scout
./run.sh
```

开发模式：

```bash
./run.sh --dev
```

后台模式：

```bash
./run.sh --daemon
```

需要同时启动 1688 本地数据服务时：

```bash
./run.sh --with-scraper
```

1688 爬虫默认端口为 `8002`，与 `backend/.env` 中的 `S1688_SCRAPER_URL=http://127.0.0.1:8002` 保持一致。

也可以直接在1688搜索页或连接设置中点击“启动本地采集服务”。此动作不要求采集许可、不打开Chrome、不改变额度。服务健康与浏览器已连接是两种状态；`--with-scraper`只等待HTTP服务健康。

实际采集前，在设置中启用ProductScout采集许可和采集器导航许可，并填写每日页面上限，然后点击“准备采集浏览器”。该按钮会准备固定Chrome会话并连接；需要登录或平台验证时，再点击“打开/恢复1688登录”由使用者完成。关闭许可、额度不足和冷却会显示对应原因，不能靠反复启动清除。

默认Web重启保留独立运行的采集服务；显式`./run.sh --stop`才停止全部本地服务。固定Chrome会话不会因读取状态或启动HTTP服务自动打开。

停止服务：

```bash
./run.sh --stop
```

查看端口状态：

```bash
./run.sh --status
```

兼容入口 `start.sh`、`restart.sh`、`start-productscout.sh` 会转发到 `run.sh`。桌面版和打包入口当前暂时停用。

## 验收地址

```bash
http://127.0.0.1:3000/risk
http://127.0.0.1:3000/niche-finder
http://127.0.0.1:8000/docs
```

风险品类验收重点：

- 下拉类目应出现 `Pet Supplies › Pet Food`
- 下拉类目应出现 `Clothing, Shoes & Jewelry › Jewelry`
- 下拉类目应出现 `Automotive`
- 下拉类目应出现 `Tools & Home Improvement`
- 扫描 `Pet Food Treat` 后，结果应显示归一化风险品类 `pet_food`
- 结果页应出现 `AI 分析` 标签

机会发现验收重点：

- 进入 `niche-finder`
- 打开机会详情
- `真实竞品数据` 区块应支持 CSV 上传、下载模板、字段校验反馈

## 日志

```bash
tail -f backend.log
tail -f frontend.log
tail -f scraper.log
```

## 配置

后端配置文件：

```bash
backend/.env
```

常用配置：

- `CLAUDE_API_KEY`: 启用 AI 分析；不填则使用离线兜底
- `OPENAI_API_KEY`: 启用 OpenAI 相关能力
- `SP_API_*`: Amazon SP-API；身份验证未通过前会降级为模拟/辅助数据
- `S1688_SCRAPER_URL`: 默认 `http://127.0.0.1:8002`
