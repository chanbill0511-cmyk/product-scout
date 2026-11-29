# ProductScout 美国站选品研究流程

基线为正式版 1.3.9。沿用美国站、当前关键词和当前机会的研究范围，以及已有归档、预算与后台任务。

| 批次 | 实施 | 验收 |
| --- | --- | --- |
| A · 筛选和目录初筛 | 更多筛选中英双显。已知译名采用本地词表，原始目录值及筛选键保留。发现商品使用列表与概况联动，窄屏在当前行展开。 | 翻译后筛选仍匹配原值；同页切换概况不请求 Amazon，不改变勾选。 |
| B · 关键词官方观察 | 搜索量趋势读取同站点、同完整关键词、同口径的多期官方报告。头部产品读取 Amazon Search Terms 的原始点击份额名次。卖家可上传授权取得的官方文件，原件留档。 | 验证站点、词、周期、零值、缺期、同周期冲突和 ASIN 排名。无报告时显示导入入口与证据缺口。 |
| C · 当前商品评论分析 | 在发现商品和市场与竞品直接打开所选 ASIN 的评论研究。已入机会使用现有可归档队列。可对已取得的官方主题执行显式本地 AI 整理。 | 验证带入准确 ASIN、只在点击后发起查询、权限／失败／历史提示、已有证据复用与本地 AI 不可用回退。 |

Brand Analytics 的报告访问依赖账号资格。首版提供官方文件接入，自动申请和下载报表需要针对真实账号另行验收。Amazon Customer Feedback 提供主题与趋势，改进建议应可追溯到主题和观察时间。

- [Amazon Brand Analytics 报表口径](https://developer-docs.amazon.com/sp-api/docs/report-type-values-analytics)
- [Amazon Customer Feedback 数据范围](https://developer-docs.amazon.com/sp-api/docs/customer-feedback-api)
