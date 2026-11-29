# 批量机会池交付记录

2026-11-29（Asia/Shanghai）。工作分支为 `codex/amazon-us-opportunities-20261109`，起点是 `df151a8`。启动时 `127.0.0.1:8000/health` 返回 ProductScout API 1.3.6，`127.0.0.1:3000` 是同仓库已有的前端进程。交接文档和 `design-qa.md` 保留在本地工作区。正式发布沿用 ProductScout 的授权流程。

## 各批交付

| 批次 | 实现 | 验证 |
| --- | --- | --- |
| A · `90e08bf` | 默认入口接入现有 Amazon 目录后台任务。用户提交完整关键词即可查找，页面支持刷新恢复、取消及可操作的失败提示。首批目录结果按可证实的变体关系展示，卡片包含参考 ASIN、观察时间、证据编号及待验证项。旧版研究和竞品导入可从 `/niche-finder/legacy` 打开。 | 后端 84 项、前端流程 44 项通过，类型检查及生产构建通过。桌面浏览器覆盖双击去重、刷新续读、取消、授权拒绝和目录无结果。 |
| B · `1e89105` | 用户显式发起同批 ASIN 报价核对，复用请求队列、额度和 15 分钟报价时效。按实际观察点筛选，分别展示尚未查询、无可比较报价、历史价格与查询失败。复购作为待验证偏好。整词需求从同站点同词的具名报告和当前范围观察取数，显示周期、截止日期、来源声明和标识。 | 后端 86 项、前端流程 46 项通过，类型检查及生产构建通过。390 px 浏览器覆盖报价部分成功、清除范围、刷新恢复及无模型主流程。 |
| C · 本次交付提交 | 用户勾选参考后，可在匹配机会中加入，或显式保存为新机会。加入当前机会通过 `If-Match` 校验，在同一事务归档目录快照和更新所选参考。已有参考沿用角色、备注和标识，旧观察保留在历史。复用账本校验过期、越范围、并发与重复提交。 | 相关后端 140 项通过。全量后端 781 项通过，1 项因缺真实 BigQuery 凭据跳过。前端流程 46 项、类型检查及生产构建通过。 |

目录查询按首批最多 20 个 ASIN 抽样，页面标注是否存在后续页。方向理由使用本地规则，由官方目录、明确的变体关系及商品类型支撑。报价是美国站新品消费者商品报价，运费和套装件数另核。整词观察用于确定后续调研优先级，每张卡仍保留方向需求、复购与风险成本的验证项。可选 AI 解读本次未启用，Amazon 研究事实在本地处理。保存动作归档目录证据，报价可在机会的官方研究区核对。 [Amazon Catalog Items](https://developer-docs.amazon.com/sp-api/reference/searchcatalogitems) · [Amazon Competitive Summary](https://developer-docs.amazon.com/sp-api/reference/getcompetitivesummary)

## 隔离验收

使用隔离登录、独立 SQLite、真实 ProductScout 后端队列及 FastAPI 路由、生产前端构建和 Amazon 官方响应结构的合成 HTTP 样本。两组测试均使用 `bathroom counter organizer set`。

- **仅关键词**。一次目录请求返回 4 个样本 ASIN，整理出 3 张方向卡。浏览器刷新接回同一个作业，查看结果时机会数量仍为 0。另测取消、403 和成功空回包。 [桌面结果](/Users/will/ProductScout/_artifacts/opportunity-pool-20261129/A-keyword-desktop.png) · [浏览器记录](/Users/will/ProductScout/_artifacts/opportunity-pool-20261129/A-browser.log)
- **$20–$30 和复购偏好**。一次目录请求、一次报价批次。一个 ASIN 的 $25 报价命中，另一个只有 $15 与 $35 因而被排除。两个分别因无报价和 403 待核验。清除筛选后 4 个参考均可查看，Amazon 调用计数保持为一次目录、一次报价。 [窄屏结果](/Users/will/ProductScout/_artifacts/opportunity-pool-20261129/B-price-preference-mobile.png) · [浏览器记录](/Users/will/ProductScout/_artifacts/opportunity-pool-20261129/B-browser.log)
- **加入当前机会及另建机会**。从机会参考区进入，完整关键词自动带入。一次并发编辑引发 409，用户显式刷新后重试。模拟保存成功但客户端未收到确认，以相同请求重试后仍为一份新目录快照、两个精选参考，并保留原对标角色和备注。在无机会上下文的流程中，手动输入同词并显式保存，得到只含所选 ASIN 的独立机会。 [保存前](/Users/will/ProductScout/_artifacts/opportunity-pool-20261129/C-current-selection.png) · [返回参考区](/Users/will/ProductScout/_artifacts/opportunity-pool-20261129/C-current-saved.png) · [浏览器记录](/Users/will/ProductScout/_artifacts/opportunity-pool-20261129/C-browser.log)
- 后端用例覆盖目录账户切换、同词报告标识冲突、当前范围变更、空结果与故障、报价观测过期、写入前过期、伪造 ASIN、错误关键词、归档状态、独立并发事务、重复提交、历史引用和备份读取。 [定向测试](/Users/will/ProductScout/_artifacts/opportunity-pool-20261129/C-targeted-backend.log) · [全量测试](/Users/will/ProductScout/_artifacts/opportunity-pool-20261129/C-full-backend.log)
- 三批均运行 `npm run test:journey`、`tsc --noEmit --incremental false` 与 `npm run build`。生产构建在独立目录完成。 [A 前端](/Users/will/ProductScout/_artifacts/opportunity-pool-20261129/A-frontend.log) · [B 前端](/Users/will/ProductScout/_artifacts/opportunity-pool-20261129/B-frontend.log) · [C 前端](/Users/will/ProductScout/_artifacts/opportunity-pool-20261129/C-frontend.log)

## 真实 Amazon 验收

本轮真实实例的研究 API 返回 `401 AUTHENTICATION_REQUIRED`，Chrome 打开机会区后跳转登录页。本次交付为本地提交。Catalog、Pricing 和 Customer Feedback 的真实业务响应及卖家角色均待有授权的 ProductScout 会话验证。Customer Feedback 可在现有官方研究区按其评价或退货范围继续验证。 [Amazon Customer Feedback](https://developer-docs.amazon.com/sp-api/docs/customer-feedback-api)

## 回退

- 入口可先切回 `/niche-finder/legacy`，保留可访问的旧研究和竞品导入流程。
- 需完整撤销代码时，按 C → B → A 的顺序在发布分支逐批 `git revert`，A 之前的基线是 `df151a8`。
- 若目标实例已用 C 保存过参考，先用 C 版工具验证备份，回退时保留支持 `catalog_selection` 的备份校验器。目录快照、参考历史和事务索引随现有机会账本保存，应用入口回退可直接沿用这份数据。
