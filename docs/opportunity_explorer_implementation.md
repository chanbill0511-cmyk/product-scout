# Opportunity Explorer 闭环实施说明

## 数据主线

候选项目 `/candidates/{project_id}` 是唯一业务主线。Opportunity Explorer、
Amazon SP-API、1688、利润、风险、执行与复盘都写回候选项目，不要求用户到独立工具页重复录入。

独立工具仍保留在“独立分析工具”菜单，供专项排查使用，但不再是标准选品流程的必经入口。

## 已实现能力

### 官方报告

- 支持 CSV/XLSX；
- 导入前预览表头、样例行和自动字段映射；
- 支持手动覆盖关键字段映射；
- 可识别报告中的参考 ASIN 与 Browse Node；单一目标自动带入官方补充，
  多个目标在项目内点击选择；
- 保存原文件、SHA-256、解析版本、站点、报告日期、niche 和标准化数据；
- 同一项目相同文件哈希只保留一份；
- Amazon AI 摘要和原始指标分离，AI 文本不参与数值评分；
- 退货主题不进入正向机会分；存在时自动生成 QC 任务并阻断验证，直至验货闭环完成；
- 缺失字段保持未知，不补零、不生成模拟数据。

### Amazon 官方 API

- Catalog Items：24 小时缓存；
- Customer Feedback：
  - 按 Amazon 卖家账号别名隔离；
  - `seller account + marketplace + ASIN` 独立缓存；
  - `seller account + marketplace + Browse Node` 独立缓存；
  - 支持仅用 ASIN、仅用 Browse Node，或同时使用二者查询；
  - SQLite 持久化；
  - 首次查询后每 7 天更新；
  - 后台每 6 小时扫描到期项目；
  - 页面打开不会触发请求；
  - 手动刷新 Catalog / Product Type 也不会绕过 Customer Feedback 的 7 天缓存；
  - 周更新以 SQLite 中 Customer Feedback 自身的到期时间为准，刷新 Catalog
    不会重置周更新计时；
- Product Type Definitions：7 天缓存；
- Customer Feedback 请求串行限速为 1 request/s；
- API 失败时只记录错误和证据缺口，不回退到 mock。
- SP-API 按站点自动路由北美、欧洲和远东区域端点，并按站点语言请求
  Product Type Definitions。

### SP-API 配置与权限诊断

- 设置页可填写 LWA Client ID、Client Secret 和 Refresh Token；
- 凭证以本机后端 `api_keys.json` 保存，文件权限强制为 `0600`，前端只读取脱敏值；
- 保存或清除凭证后 SP-API 客户端立即热重载，不需要重启电脑或重刷脚本；
- 普通“测试”只验证 LWA 身份认证；
- “Selling Partner Insights 权限诊断”使用用户提供的 ASIN 或 Browse Node，
  只调用一个 Customer Feedback 只读端点，明确区分“已登录”和“角色已授权”。

### 连贯操作与窄屏体验

- 手机端使用抽屉导航，主内容区自动收紧边距；
- 候选项目的阶段条和七个工作区标签可在窄屏连续操作；
- 项目名称、账号和配置状态在小屏下自动换行或截断，避免挤压操作按钮；
- 证据账本保留完整字段列，在小屏下改为可横向滚动，原始证据链接不丢失。

### 决策门禁

进入 `VALIDATE` / `SAMPLE` 必须同时满足：

1. 当前站点、未过期的 Amazon 官方需求证据；
2. 官方需求缺口或竞争可进入性证据；
3. 至少一个人工确认规格匹配的 1688 供应商；
4. 悲观场景利润率大于 0；
5. 无风险或负利润硬阻断。

Customer Feedback 是增强证据，不因目标站点/API 角色暂不可用而伪造通过。

### 复盘校准

- 30/60/90 天复盘把实际销量、退货率和利润率与决策快照对比；
- 分别计算官方机会分、需求强度、竞争可进入性、趋势稳定性与真实结果的相关性；
- 少于 10 个已复盘项目时只提示继续积累样本；
- 达到样本门槛后只生成权重建议，不静默自动修改生产评分版本。
人工覆盖不能绕过上述门禁或硬阻断；`WATCH`、`REJECT` 和实际 `LAUNCHED` 记录仍可人工归档。

### 自动任务与复盘

- 未满足需求自动生成产品规格验证任务；
- 评价痛点自动生成供应商改良确认任务；
- 退货主题自动生成 QC/验货任务；
- Product Type Definitions 自动生成上架属性核对任务；
- 任务以来源快照去重；
- 评价痛点和未满足需求分别生成产品规格、供应商询盘问题与样品验收项；
- 上架后自动计算 30/60/90 天到期复盘；
- 复盘保存预测/实际偏差、失败标签和经验；
- 工作台展示利润率 MAE 与样本量，不在样本少于 10 时自动调整权重。

## 运行数据

- 官方报告：`data/opportunity_explorer/{project_id}/`
- Amazon API 缓存：`data/amazon_official_cache.db`
- 候选项目：`data/candidate_projects.json`

以上运行数据均不进入 Git。SP-API 密钥继续使用既有后端配置，前端不可读取明文。

## 首次启用

1. 在“连接与配置”填写 SP-API LWA 凭证；
2. Seller 账号为应用授权 `Selling Partner Insights` 角色；
3. 在候选项目绑定 ASIN；
4. 点击“首次查询 / 读取周缓存”；
5. 以后由后台周更新，无需打开页面触发。

如果候选项目已绑定 ASIN 且 SP-API 已配置，导入 Opportunity Explorer
报告后会自动执行第 4 步。若项目未绑定 ASIN，但报告中只有一个参考 ASIN
或 Browse Node，也会自动带入；报告中存在多个目标时在同一页面点击选择。
未配置或报告未提供目标时，报告归档仍会成功并明确提示缺口。

若 SP-API 尚未配置，官方报告、1688、利润、风险和复盘流程仍可使用；
Customer Feedback 区会明确显示缺失，不会出现模拟数据。
