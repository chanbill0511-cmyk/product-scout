# ProductScout 对标卖家精灵补强方案

## 对标结论

卖家精灵的核心能力集中在需求端和竞品端：大数据选品、关键词选品、ABA 数据、关键词反查、市场分析、产品监控、趋势追踪、外观专利、评论分析、Listing 优化、API/插件能力。ProductScout 当前在供应链、成本、风险、机会评分和 AI 解释上更完整，但需求侧关键词数据、竞品流量词、市场容量追踪和运营监控还偏弱。

## 缺口矩阵

| 模块 | 卖家精灵能力 | 当前状态 | 补强价值 | 优先级 |
| --- | --- | --- | --- | --- |
| 关键词选品 | 搜索量、竞争度、ABA/热词、长尾词机会 | 有关键词研究，但偏单词静态分析，相关词未形成决策矩阵 | 直接决定是否值得选品 | P0 |
| 关键词反查 | 通过 ASIN/竞品反查流量词 | 暂无真实反查；已有竞品 CSV 可作为标题词证据 | 补齐竞品进入路径 | P1 |
| 市场分析 | 市场容量、垄断度、价格带、评论门槛 | 竞品导入后可分析，但未和关键词页打通 | 提高机会判断可信度 | P1 |
| 产品监控 | BSR/价格/评论变化监控 | 有关注列表，无变化监控 | 支持持续验证 | P2 |
| ABA 数据选品 | ABA 排名、点击份额、转化份额 | 无真实 ABA 数据源 | 价值高但依赖数据源 | P2 |
| 外观专利 | 图片/链接外观风险识别 | 已新增外观专利粗筛 | 已补齐早期风险排雷 | 已完成 |
| 评论分析 | 评论痛点、差评词、需求洞察 | 有评论分析页，和选品评分耦合较弱 | 可补差异化策略 | P2 |
| 插件/API | 浏览器插件、API 批量能力 | 有本地 Web API，暂无插件 | 后续效率增强 | P3 |

## P0 执行项：关键词机会矩阵

目标：在关键词研究页中，把主关键词和相关关键词统一评分，输出可排序的“选品关键词机会矩阵”。用户不再只看单个搜索量，而能看到哪些长尾词更适合切入。

### 后端方案

新增服务 `keyword_opportunity_service.py`：

- 输入主关键词、搜索量、竞争度、CPC、趋势点、相关关键词、已导入竞品证据。
- 计算每个关键词的维度：
  - demand_score：搜索量归一化。
  - competition_score：竞争越低分越高。
  - trend_score：趋势斜率和波动。
  - cpc_efficiency：CPC 越低越适合早期测试。
  - long_tail_score：长尾词优先，避免过泛词。
  - competitor_signal：如有真实竞品证据，结合低评论比例、品牌集中度、机会分。
- 输出：
  - keyword、opportunity_score、intent、priority、reason_codes、next_action、data_source。

新增/扩展接口：

- `POST /api/v1/keyword-research/opportunity-matrix`
- `POST /api/v1/keyword-research/search` 响应内附带 `opportunity_matrix`

### 前端方案

在关键词研究页新增“关键词机会矩阵”卡片：

- 展示 Top 12 关键词。
- 显示机会分、需求、竞争、趋势、CPC、意图、推荐动作。
- 支持点击关键词重新搜索。
- 数据源清楚标记：real / ai / mock / mixed。

### 验收标准

- 搜索关键词后必须显示机会矩阵。
- 主关键词和相关关键词都被纳入评分。
- 竞争度越高，机会分不能反而无脑更高。
- 长尾低竞争词应得到更明确的 TEST/PRIORITIZE 动作。
- 如果有竞品导入证据，矩阵必须体现 `competitor_signal`。
- 前端构建通过，后端测试覆盖评分排序、竞品证据、建议接口结构。

## 后续路线

P1：竞品关键词反查

- 先基于导入竞品标题、五点、类目词做“弱反查”。
- 后续接 Keepa/Jungle Scout/第三方关键词 API 做真实反查。

P1：市场容量卡

- 把竞品导入、关键词需求、供应链可用性、风险扫描合成市场容量卡。
- 输出：市场大小、进入门槛、价格带、评论门槛、差异化窗口。

P2：产品监控

- 关注列表新增快照。
- 监控价格、评分、评论、BSR、供应链价格变化。
- 形成“机会变好/变差”预警。

P2：评论痛点接入机会评分

- 评论分析输出痛点词、负面主题、差异化方向。
- 影响 Listing 优化和机会发现的差异化评分。

P3：浏览器插件/API 批量能力

- 从 Amazon 搜索页采集竞品 CSV。
- 从 1688/Alibaba 一键带图进入供应链和风险扫描。

## 本轮执行状态（2026-06-28）

P0 已完成：关键词研究页已接入关键词机会矩阵，后端服务为 `backend/app/services/keyword_opportunity_service.py`，接口为 `/api/v1/keyword-research/opportunity-matrix` 和 `/api/v1/keyword-research/search` 内嵌输出。验收重点是长尾低竞争词优先、竞品证据可影响评分、数据源标记清晰。

P1 已完成：竞品导入页已新增“竞品关键词反查”和“市场容量卡”。后端服务为 `backend/app/services/competition_insight_service.py`，接口为 `/api/v1/competition/reverse-keywords`、`/api/v1/competition/market-capacity`、`/api/v1/competition/insights`，CSV/粘贴导入响应内也直接返回反查词和容量卡。验收重点是真实导入证据驱动，不把标题词弱反查包装成真实 ABA/广告词数据。

P2 已完成：关注列表新增监控快照，总览追踪产品、已记录快照、变化提醒和高优先级提醒；单个产品支持手动记录快照，并展示价格、评分、评论、BSR 的变化摘要。后端服务为 `backend/app/services/watchlist_monitor_service.py`，接口为 `/api/v1/watchlist/monitor/summary`、`/api/v1/watchlist/{item_id}/snapshot`、`/api/v1/watchlist/{item_id}/snapshots`。

P2 已完成：评论分析新增“评论机会信号”，输出痛点强度、差异化机会、情绪风险、原因码和下一步动作。后端字段为 `opportunity_signals`，前端评论分析页已显示对应卡片。验收重点是把评论痛点转成可验证的打样/Listing 动作，不直接替代最终选品结论。

下一步仍需推进：接入真实 ABA/Keepa/SP-API 数据源、把评论机会信号写入机会发现综合评分、把关注列表快照从手动记录升级为定时刷新。
