# 外观专利数据源接入状态

## 当前策略

外观专利粗筛坚持保守原则：AI 只提取外观特征、LOC 候选和英文检索词，不输出法律结论。未执行真实检索时必须保持 `NEEDS_REVIEW / 待确认`，不能放行。

## 数据源状态

| 数据源 | 当前接入方式 | 环境变量 | 判定角色 |
| --- | --- | --- | --- |
| USPTO / PatentsView | 已接入 Search API；无 key 时只做旧 endpoint 探测并明确失败 | `PATENTSVIEW_API_KEY` | 第一阶段主真实源 |
| Google Patents | 生成复核链接；可预留 BigQuery 配置状态 | `GOOGLE_PATENTS_BIGQUERY_ENABLED`, `GOOGLE_CLOUD_PROJECT` | 辅助复核，不做主判定 |
| EUIPO / DesignView | 生成复核链接；显示 API key 配置状态 | `EUIPO_API_KEY` | 欧洲市场人工复核入口 |
| WIPO PATENTSCOPE | 生成复核链接；显示账号配置状态 | `WIPO_API_USERNAME`, `WIPO_API_PASSWORD` | 国际补充复核入口 |
| 第三方专利服务 | 仅预留配置状态 | `THIRD_PARTY_PATENT_API_KEY` | 后续增强 |

## 验收口径

- `search_executed=false` 时，`risk_gate` 必须是 `NEEDS_REVIEW`。
- USPTO API 返回 HTML、401、403、超时或异常时，不能算真实检索完成。
- Google / EUIPO / WIPO 未配置 API 时，只能作为人工复核链接展示。
- 命中高相似 design patent 时，`risk_gate` 至少为 `HIGH_RISK` 或 `NEEDS_REVIEW`，不能 PASS。
- 即便 USPTO 真实检索无命中，也只能说“未发现明显候选，仍需正式 FTO”，不能说“无侵权风险”。

## 下一阶段

1. 申请并配置 `PATENTSVIEW_API_KEY`，验证 Search API 可稳定返回 JSON。
2. 调研 EUIPO API Portal 的具体 design search endpoint、认证方式和生产权限。
3. 调研 WIPO PATENTSCOPE Web Services 是否允许本地桌面应用低频查询，以及是否有费用/授权限制。
4. 如需要 Google Patents 自动化，优先走 BigQuery 公共数据或第三方服务，不直接抓 Google Patents 页面。
