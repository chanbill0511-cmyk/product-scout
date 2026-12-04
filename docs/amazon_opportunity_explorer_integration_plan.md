# Amazon Opportunity Explorer AI 接入与选品利用方案

## 1. 结论

值得利用，但不能把 Opportunity Explorer 的结论直接当成“上架/采购指令”。

它最适合回答三类问题：

1. 亚马逊站内是否存在真实、持续的买家需求；
2. 现有商品在哪些评价、退货和功能点上没有满足需求；
3. 目标细分市场的竞争、转化和季节性是否允许新品切入。

ProductScout 应把它定位为“亚马逊官方市场证据层”，与 1688 供应匹配、完整成本、悲观利润和合规风险共同形成决策。任何硬性风险阻断仍然优先于 Opportunity Explorer 的高机会信号。

## 2. 官方能力与边界

Amazon 官方说明中，Product Opportunity Explorer 将买家浏览或购买的商品与搜索词聚合为细分市场（niche），提供：

- 搜索词、搜索量和买家需求；
- 产品、品牌、价格、竞争与饱和度；
- 购买行为和转化表现；
- 评论主题、评分影响、退货主题与趋势；
- 未满足需求集合、历史趋势、已保存机会及报告下载。

官方同时明确：这些数据只用于指导业务决策，并不保证销售结果。

当前可确认的公开 SP-API 自动化范围主要是 Customer Feedback API：

- `getItemReviewTopics` / `getItemReviewTrends`：ASIN 评价主题和趋势；
- `getBrowseNodeReviewTopics` / `getBrowseNodeReviewTrends`：类目评价主题和趋势；
- `getBrowseNodeReturnTopics` / `getBrowseNodeReturnTrends`：类目退货主题和近六个月趋势；
- 默认速率为每个相关操作 1 request/s、burst 10；
- Seller 需要 Selling Partner Insights 角色；Vendor 需要 Brand Analytics 角色。

没有足够官方依据证明完整的细分市场搜索量、转化、饱和度等 Opportunity Explorer 数据均可由一个公开 API 直接获取。因此首期不抓取 Seller Central 页面，也不把浏览器自动化当作正式数据管道；这些指标通过官方“下载报告”进入 ProductScout。

## 3. 数据接入架构

### A. Opportunity Explorer 报告导入

在 ProductScout 增加“亚马逊机会数据”导入入口，接受用户从 Seller Central 下载的 CSV/XLSX。

导入时保存：

- 原始文件、SHA-256、导入时间、站点、账号和报告日期；
- niche ID / niche 名称（报告存在时）；
- 搜索量、增长、转化、产品/品牌/卖家数量、均价和季节性等实际存在的列；
- 热门搜索词、未满足需求标签及 Amazon AI 摘要；
- 原始列映射版本和解析告警。

缺失字段保持 `unknown`，不能补零或推断成“无风险”。Amazon AI 摘要只作为文本证据保存，不直接参与数值评分。

建议来源标识：

```text
source_type = AMAZON_OPPORTUNITY_EXPLORER_EXPORT
source_mode = USER_OFFICIAL_EXPORT
marketplace = US | UK | DE | JP ...
snapshot_at = 报告日期
raw_file_hash = sha256:...
parser_version = oe-export-v1
```

### B. Customer Feedback API 自动补充

复用现有 SP-API 授权设施，增加 Customer Feedback API 适配器：

- 用户首次明确查询时按 ASIN 和 browse node 获取评价/退货主题；
- Customer Feedback 原始响应按卖家账号隔离，并分别以
  `seller account + marketplace + ASIN` 和
  `seller account + marketplace + browse node` 建立独立数据库缓存；
- Customer Feedback 官方数据每周更新，因此首次查询后只读本地快照，
  后台每 6 小时扫描到期项，满 7 天才刷新；打开页面不会实时请求，
  手动刷新其他官方数据也不会绕过周缓存；
- Catalog Items 使用 24 小时缓存，Product Type Definitions 使用 7 天缓存；
- 对 `429` 按官方速率限制退避，不并发轰炸；
- 保存原始主题、mentions、star rating impact、趋势和报告周期；
- 页面明确显示数据的站点、更新时间、语言和覆盖限制。

### C. 目录与上架约束补齐

通过 Catalog Items API 校验目标 ASIN、品牌、类目和目录归属；通过 Product Type Definitions API 获取上架属性要求。两者不替代 Opportunity Explorer，但能把“市场机会”转化为“可上架规格约束”。

## 4. ProductScout 决策模型

每个候选项目新增 Amazon 官方证据区：

| 维度 | 主要证据 | 用途 |
|---|---|---|
| 需求强度 | 搜索量、增长、购买行为 | 判断需求是否真实且持续 |
| 需求缺口 | 未满足需求、低转化集合、评价痛点 | 定义必须改善的产品特征 |
| 竞争压力 | 产品/品牌/卖家数量、饱和度、均价 | 判断进入难度和价格空间 |
| 质量机会 | 评价主题、评分影响、趋势 | 形成产品改良和验货清单 |
| 退货风险 | 退货主题、近六个月趋势 | 形成硬性设计/包装/说明要求 |
| 季节性 | 历史趋势 | 确定采购节奏和首单数量 |

建议评分仅在字段有官方证据时计算：

```text
Amazon 机会分 =
  需求强度 30%
  + 需求缺口 25%
  + 竞争可进入性 20%
  + 评价改良空间 15%
  + 趋势稳定性 10%
```

退货风险不作为“高风险就加分”的机会项，而是独立扣分或阻断项。评分仍不能单独升级候选状态。

候选从 `DISCOVERED` 升到 `VALIDATE` 至少同时满足：

1. 有当前站点的 Amazon 官方需求证据；
2. 有明确的需求缺口或可进入的竞争结构；
3. 1688 至少有一个规格可匹配的供应商；
4. 悲观情景利润为正且现金压力可接受；
5. 无专利、认证、危险品或平台政策硬阻断；
6. 官方证据、供应链证据和成本证据均未过期。

## 5. 产品工作流

1. 用户在 Seller Central 的 Opportunity Explorer 保存 niche 并下载报告；
2. 在 ProductScout 候选项目中导入报告；
3. 系统生成字段映射预览，用户确认站点、niche 和报告日期；
4. ProductScout 把报告绑定到候选项目，保存原文件与快照；
5. 若已授权 SP-API，系统自动拉取相关 ASIN / browse node 的评价与退货主题；
6. 系统把高影响痛点转成“产品规格要求、供应商询盘问题、验货项”；
7. 用户在 1688 搜索并绑定匹配供应商；
8. 只有跨证据门槛通过后，候选才进入验证。

推荐的页面呈现不是一个总分，而是三栏证据：

- Amazon 需求与痛点；
- 1688 可供性与规格匹配；
- 利润、现金和风险门槛。

每个结论可点击回到原始报告、API 快照或采集记录。

## 6. 分阶段实施

### Phase 1：官方报告导入（优先）

- 建立 OE 报告上传、列映射、原文件存档与候选绑定；
- 支持 US 首个报告模板，同时允许手动映射未知列；
- 展示需求、竞争、搜索词和历史趋势；
- Amazon AI 文本与原始指标分开保存；
- 验收：同一文件不可重复导入；报告可追溯；缺失字段不伪造。

### Phase 2：Customer Feedback API

- 完成角色/授权检查、接口适配、缓存与限流；
- 评价/退货主题可转为产品需求和验货任务；
- 验收：API 不可用时显示明确缺口，不降级成模拟数据。

### Phase 3：跨证据评分与候选门禁

- 将 Amazon、1688、利润和风险证据合并；
- 增加证据新鲜度、冲突提示和人工确认；
- 验收：任一硬阻断存在时不得输出“建议采购”。

### Phase 4：历史复盘

- 保存每次机会报告快照与决策版本；
- 对上架后 30/60/90 天结果进行回填；
- 分析哪些官方信号真正预测了销量、退货和利润，持续校准权重。

## 7. 合规与安全

- 不抓取或逆向 Seller Central 页面；
- 不保存 Amazon 登录 Cookie；
- SP-API 凭证只存后端密钥系统，前端不可见；
- 原始报告和 API 快照不可静默覆盖；
- 数据按卖家账号和 marketplace 隔离；
- 界面注明“Amazon 官方数据用于参考，不保证销售结果”。

## 8. 官方参考

- [Amazon Product Opportunity Explorer](https://sell.amazon.com/tools/product-opportunity-explorer/)
- [Customer Feedback API v2024-06-01 announcement](https://developer-docs.amazon.com/sp-api/lang-zh/changelog/new-introducing-the-customer-feedback-api-v2024-06-01)
- [Get feedback insights for a browse node](https://developer-docs.amazon.com/sp-api/lang-fr_FR/docs/get-feedback-insights-browse-node)
- [Customer Feedback API rate limits](https://developer-docs.amazon.com/sp-api/lang-US/docs/customer-feedback-api-rate-limits)
- [Product Opportunity Explorer saved opportunities and downloads](https://sellercentral.amazon.com/seller-forums/discussions/t/085932f9-2818-4bea-aa94-fd4c66442f79)
- [Manage product listings with SP-API](https://developer-docs.amazon.com/sp-api/lang-en_EN/docs/manage-product-listings-guide)
