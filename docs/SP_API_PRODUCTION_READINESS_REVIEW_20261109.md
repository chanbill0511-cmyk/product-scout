# Amazon SP-API 生产就绪复核与设计改进建议

> 本文保留实施前基线判断。A/B/C改造与真实验收已经完成，当前状态见 [实施后验收报告](SP_API_ACCEPTANCE_20261109.md)。

日期：2026-11-09（Asia/Shanghai）。审查基线：`1573b95175afd5b8f8e44d900c01933943582174`，分支 `codex/sp-api-settings-review-20261109`。本轮只读审查代码、运行状态及少量真实 API 响应，增加诊断证据和报告，没有修改业务实现、候选数据、凭据或调用策略。

## 1. 裁决

**Amazon 连接和指定业务操作已真实验通；当前整条选品证据与正式判断链路尚未达到生产就绪。**

| 使用范围 | 当前判断 | 边界 |
| --- | --- | --- |
| 本机、低频、人工复核的 API 数据研究 | 有条件可用 | 只对已验证的操作和对象作结论；原件与解析结果应并看，不能只看绿灯 |
| 自动生成可靠的改良／验货任务 | 需先修复 | 情绪、指标范围及真实 Schema 解析存在已证缺口 |
| 依赖系统门槛作正式选品／打样判断 | 暂不放行 | P0：失败刷新能解除已有退货核验阻断 |
| 定时刷新、无人值守运行 | 暂不建议启用 | 组件恢复、任务幂等、冲突结果保存和执行状态尚未闭合 |
| 暴露到局域网／公网或多人使用 | 暂不放行 | 业务与配置 API 缺少服务端统一认证；当前实际仅监听本机 |

这不是 Amazon API 本身是否适合生产的评价，而是当前账户与 ProductScout 实现能否可靠承接它。现有结构可增量改进，适合保留模块化单体与 SQLite，无需先引入大型分布式平台。

## 2. 实际验收与结论边界

### 2.1 从“角色测试成功”到真实载荷

用户在18:10用美国站 `B07X8T57VN` 完成 Customer Feedback 评价主题诊断，运行账本记录 HTTP200。随后宿主用当前凭据、新进程和同一持久调用账本执行以下单次请求，未使用模拟数据或自动重试：

| 操作 | 对象／范围 | 本次结果 |
| --- | --- | --- |
| LWA | 当前自用应用凭据 | HTTP200 |
| Catalog Items | US / B07X8T57VN | HTTP200，取得目录原始响应 |
| Item review topics | 同ASIN，sortBy=MENTIONS | HTTP200，返回6个positiveTopics |
| Item review trends | 同ASIN | HTTP200，返回reviewTrends |
| Product Type Definitions | VEHICLE_LIGHT_ASSEMBLY / US | HTTP200，schema含link和checksum |
| Browse-node return topics | US / 2425149011 | HTTP200，返回10个退货主题 |

这六次调用在北京时间18:16:53前完成。每个业务请求约0.4–1.1秒，本次全部成功。日账本由25到31，日限额500、剩余469、定时刷新关闭，策略未改。

原始响应落在本地受限权限文件中；不将带临时 Schema 下载链接或评论原文的整份响应提交到 Git。可公开审阅的结构化结果：[live-summary.json](/Users/will/ProductScout/upgrade-backups/20261109-sp-api-production-review/live-summary.json)。

### 2.2 不能扩大的结论

- 只证明这些对象、站点、操作在本次请求中成功；不是所有ASIN、全部端点或长期稳定性验收。
- 原来的 `B004RCP534` 在换对象成功后复测仍出现超时；没有得到可用于确定原因的新HTTP响应。
- 先前 `2425149011` 的评价主题接口403，与本次退货主题接口200是不同操作，不能相互覆盖。
- 因此仍不能断言早先403必然由ASIN、权限传播延迟或某一控制台状态单独造成。
- 当前真实候选数量为0，尚未完成实际业务候选从来源、官方证据、供应商报价到决策单的全链路试用。
- Pricing业务、全部Browse Node反馈操作、Schema链接内容下载和长期调度没有在本轮做在线验收。
- 既有Amazon支持Case `23153548131`没有被自动回复或关闭。本轮成功信息可作为后续补充证据。

## 3. 已有设计中值得保留的部分

- 正式官方证据调用不会在失败时生成模拟官方数据；历史研究工具的演示路径应继续与正式候选隔离。
- UTC日额度、HTTP尝试预占、失败／取消不返还额度、进程中断状态均有SQLite账本。
- 单次请求有超时；显式角色诊断有75秒总时限、单次业务尝试及取消回归。
- 设置测试已区分本地阻止、认证拒绝、请求未完成和缓存成功，避免把网络问题当成密钥错误。
- 单请求和官方聚合末尾有凭据范围检查；缓存键包含凭据范围、站点、账户别名和实体，防止简单跨凭据缓存复用。
- 候选更新使用revision与If-Match，调度路径已具备冲突结果保留能力。
- 手工和具名文件研究仍可独立进行。正式需求判断主要依据OE／已复核手工或CSV证据，不是CF一旦200就自动成为需求依据。
- 当前3000和8000端口只监听127.0.0.1，凭据文件权限为0600。

这些保护应在改进时保留，并成为回归验收项。

## 4. 必须先解决的问题

证据等级：**真实**＝本机真实API／状态观察；**隔离复现**＝从当前源码抽取逻辑、合成数据／内存HTTP替身；**静态**＝代码调用路径确认，尚未复现完整浏览器交错场景。P0指阻断正式判断正确性，不表示本机已发生采购损失。

### R1 · P0：失败刷新会解除已有退货核验阻断

[candidate_project_service.py:1285](/Users/will/ProductScout/product-scout/backend/app/services/candidate_project_service.py:1285)只按当前范围选择最新API快照。若新快照没有return_topics，逻辑得到空的return_source_ids，并将return_risk_status判为passed。

隔离反例已经复现：

1. 旧快照有退货主题，相关QC任务仍为PENDING，退货风险检查为failed。
2. 新增同一商品范围的partial快照，其退货组件因请求失败未取得。
3. 退货风险检查变为passed，旧QC不再参与这项检查。

旧任务记录没有被删除；错误在于最新失败覆盖了风险判定依据。该实验不证明整个候选一定进入SAMPLE，其他门槛仍可能阻挡，但这一道风险检查本身已经不可靠。

**验收要求：** 未查询、失败、无权限、成功但为空必须分开。失败不得清除既有风险或未完成核验；只有有效新证据或带来源和审计的明确人工处理才能解除。保留人工／CSV独立路径，不要求所有候选必须拥有CF数据。

### R2 · P1：真实评论结构被错误简化，正向优势被当作痛点

[主题提取:368](/Users/will/ProductScout/product-scout/backend/app/services/amazon_official_evidence_service.py:368)只从扁平字段读取mentions／impact，并按主题文字去重；递归时没有保留正负情绪、item／browse节点层级以及指标归属。

真实样本：6个主题全部来自positiveTopics，均有嵌套的`asinMetrics.numberOfMentions`，而归一化结果6个mentions全部为null。实际载荷的`starRatingImpact`出现在Browse Node指标中，不能补成ASIN自己的指标。

[任务生成:459](/Users/will/ProductScout/product-scout/backend/app/services/amazon_official_evidence_service.py:459)把所有review_topics都作为“痛点”创建改良、询价、验货任务。当前真实样本全为正向主题，因此这条路径会把优势错误表达成问题。另有合成反例证明正负同名主题会相互覆盖，不能把该反例冒称本次真实样本中已有负向主题。

**验收要求：** 保存kind、sentiment、endpoint、实体范围、报告周期和指标层级；读出实际存在的字段，缺失字段保持未知。正向优势与负向问题分别解释；类目退货原因只作为该类目研究线索，不直接认定目标商品已有缺陷。默认先展示洞察，再按用户研究需要生成核验动作，避免无差别扩充待办。

### R3 · P1：上架要求没有真正解析 Product Type Schema

真实PTD响应的`schema`只有`link`、`checksum`；[extract_listing_requirements:443](/Users/will/ProductScout/product-scout/backend/app/services/amazon_official_evidence_service.py:443)却直接读取`schema.required`与`schema.properties`，本次提取结果为0项。

这不能被展示或解释为“没有必填要求”。

**验收要求：** 安全取得链接指向的Schema，按官方规则校验内容，缓存Schema版本与校验和，并处理引用和条件必填规则。未解析、下载失败、条件未确定、成功解析后无该项要求分别表示。临时签名链接不能作为长期重放依据，也不应进入普通日志。

### R4 · P1：组件覆盖与缓存语义不一致，失败缺口可能被保留七天

隔离复现与路径：

- [CF批量请求:451](/Users/will/ProductScout/product-scout/backend/app/integrations/sp_api.py:451)在取得部分结果后遇预算阻断会停止，但剩余未执行端点没有进入results或errors。
- [聚合:135](/Users/will/ProductScout/product-scout/backend/app/services/amazon_official_evidence_service.py:135)把内部错误放进feedback_errors；[顶层状态:232](/Users/will/ProductScout/product-scout/backend/app/services/amazon_official_evidence_service.py:232)只看snapshot.errors，可出现顶层complete而CF.complete=false。
- [缓存:240](/Users/will/ProductScout/product-scout/backend/app/services/amazon_official_evidence_service.py:240)保存部分响应，CF固定不强制刷新；即使外部失败原因已消失，当前操作仍可能在七天内复用有缺口的包。
- [任务保存:927](/Users/will/ProductScout/product-scout/backend/app/services/candidate_project_service.py:927)按新snapshot_id参与去重。同一缓存原件再次组装为新snapshot，可重复生成相同PENDING任务。

**验收要求：** 显式记录expected、available、failed、not_attempted。成功组件按自身周期缓存，失败组件按受限退避／明确手工恢复处理，不重新抓取已成功组件。以真实证据身份、内容版本及交付项去重；同一原件重读不能新增任务或刷新观察日期。

### R5 · P1：候选刷新仍缺少统一的执行与冲突恢复记录

[候选写入:172](/Users/will/ProductScout/product-scout/frontend/src/app/(dashboard)/candidates/[id]/page.tsx:172)仍使用[20秒默认等待](/Users/will/ProductScout/product-scout/frontend/src/lib/api.ts:15)。普通官方聚合顺序执行目录、多个反馈接口和类型定义，且可能限流重试；不能用本次几秒内成功证明该等待时限长期足够。

[手动刷新:1088](/Users/will/ProductScout/product-scout/backend/app/api/v1/candidates.py:1088)在请求完成后直接绑定候选，末尾revision冲突只返回409；[调度路径:81](/Users/will/ProductScout/product-scout/backend/app/core/scheduler.py:81)才保存独立冲突结果。组件缓存可能仍存在，不能说数据全部删除，但手动和导入路径没有相同的完整结果恢复入口。

**验收要求：** 三种入口共用持久任务记录与幂等键，按组件保存结果后再绑定候选。前端读取进度，不用重复外呼恢复结果。超过20秒、浏览器停止等待、服务重启、末端CAS冲突和重复点击均有确定行为。此项的完整浏览器断连场景仍需新增隔离慢响应验收。

### R6 · P1：整批凭据切换可污染新凭据的角色验证状态

单请求scope检查有效，但[整批反馈请求:451](/Users/will/ProductScout/product-scout/backend/app/integrations/sp_api.py:451)会吞掉中途换凭据异常，随后根据旧批次的部分成功重新写`insights_verified`。

隔离反例：A凭据取得topics → 切B并清除验证 → 第二端点失败 → B的角色验证又变为true。聚合层末尾scope检查会拒绝旧bundle归档，**没有证明候选证据发生跨账户串写**；已证问题是验证状态污染。

**验收要求：** 整批固定凭据代际，变化立即中止；验证与错误状态写入须属于同一代际。能力记录至少包含凭据范围、站点、操作、对象和验证时间，不以一次成功代表全部接口永久有效。

### R7 · P1：运行设置草稿可能使用别处刷新的版本覆盖并发修改

[RuntimeControls.tsx:30](/Users/will/ProductScout/product-scout/frontend/src/components/runtime/RuntimeControls.tsx:30)在一个provider出现冲突后刷新所有provider的revision，但保留其他provider的旧草稿；后续保存会使用刷新后的revision提交旧值，可能绕过预期冲突提示。

这是已确认的静态交错路径，尚未通过隔离浏览器完整复现。

**验收要求：** 每个草稿绑定它开始编辑时的provider revision；读取其他配置不得静默推进该草稿的提交基准。两标签页、两个provider交错更新时，应409或显式合并，不得静默覆盖。

### R8 · 本机生产P1／对外部署阻断：登录界面不是 API 访问控制

实际无Authorization请求：`/settings/runtime`和`/candidates`返回200，`/auth/me`返回401。[路由聚合:18](/Users/will/ProductScout/product-scout/backend/app/api/v1/router.py:18)未统一绑定认证依赖；配置与正式业务路由也没有独立用户依赖。没有对真实配置执行未登录写入测试，写入缺少认证的判断来自路由代码。

当前服务只监听127.0.0.1，因此不能宣称已经公网暴露。但它不适合原样部署到可被其他用户或设备访问的环境。

凭据文件当前为0600，原子替换方式保存；同时它仍被Git跟踪。当前HEAD的SP三字段为空，**没有证明真实SP密钥已经进入提交历史**，但真实配置继续写入被跟踪文件会增加误提交风险。[加载与保存:59](/Users/will/ProductScout/product-scout/backend/app/api/v1/settings.py:59)与[凭据加载:95](/Users/will/ProductScout/product-scout/backend/app/integrations/sp_api.py:95)还有逐字段环境回退与设置状态不一致的问题。

**验收要求：** 服务端验证登录，配置管理限明确所有者；生产启动不使用默认测试管理员和默认JWT密钥。实际凭据从Git跟踪中移出，保留无秘密模板；个人macOS部署可采用Keychain等受控凭据存储。三字段按同一明确来源及版本加载，清除／替换语义可验证。备份覆盖所有必要原件、索引及运行账本，并做恢复演练。

## 5. 次优先级与未充分验证项目

- 合法204当前被无条件JSON解析当成异常。应区分“访问成功但无内容”和“有业务证据”；不能将204当成明确0条风险而自动放行。
- 多端点全失败后包装为普通异常，可能丢失已知403等安全错误码。聚合错误应保留端点级原因。
- Catalog／PTD缓存的原观察时间被丢弃，新包装captured_at容易被误认成新数据。真实反馈的统计范围为2026-04-30至2026-10-30，取得时间并不等于报告截止日期。
- 候选页直接取最后一份历史快照，与后端按当前商品范围筛选不一致，可能把旧范围资料展示在当前候选中。
- 缓存到期不等于已安排后台刷新；前端应依据实际scheduled_enabled与项目范围展示。保存凭据／完成诊断后应同步刷新运行状态和余额。
- 普通多端点聚合缺整批deadline、cache miss缺同请求合并；现有provider级串行锁可以阻止部分并发，但会返回busy，不能代替持久任务与幂等。完整端到端压力行为尚未验收。
- 历史独立搜索、价格、评分工具还存在模拟降级和旧解析方法。本轮没有充分追踪它们是否越过核心候选门槛，不能据此断言正式评分已被模拟数据污染；应列为单独的隔离验收范围。
- 现有selection数据库备份明确不包含所有外部原件、账户库和官方缓存。不能把它称作完整工作区灾备；新原始响应存储设计应一并进入清单和恢复测试。

## 6. 适合个人工具的目标设计

保留现有应用和数据库，先收紧数据、执行与判断边界：

```mermaid
flowchart LR
    A[手动查询或明确启用的调度] --> B[持久任务与重复请求复用]
    B --> C[SP-API适配器和有界请求]
    C --> D[带校验和的原始响应]
    D --> E[按接口版本解析字段]
    E --> F[候选证据和核验任务]
    F --> G[正式选品门槛]
    C --> H[失败和未查询状态]
    H --> B
    H --> F
```

### 6.1 组件事实模型

每个组件记录：账户／凭据范围、站点、operation、entity_type/id、请求参数、状态、HTTP/error/request_id、取得时间、源报告周期、缓存到期、payload_hash、parser_version、原件引用。

推荐状态至少包括：not_requested、running、available、empty、unsupported、forbidden、rate_limited、failed。empty必须来自可解释的成功响应，不能由缺键或异常推导。

候选的“当前可用组件”可以指向最后一份仍适用的成功原件；最新尝试另行展示。它不抹掉失败，也不把旧数据刷新为新观察。对正式需求、竞争、上架规则和退货核验分别定义资格，不使用一个宽泛的is_scoring_eligible布尔值覆盖全部用途。

### 6.2 评论／退货洞察模型

分开kind(review/return)、sentiment(positive/negative/不适用)、ASIN/父体/类目范围、主主题/子主题、number_of_mentions、occurrence_percentage、star_rating_impact以及每个指标的归属。

同名主题并不代表同一事实。所有任务应能回到具体端点、报告周期和原始字段。相同原件重读复用任务；新报告或实质变化产生新的证据版本，再决定是否重新核验。

### 6.3 任务与恢复

个人单机可先使用SQLite任务表和一个受控worker：冻结输入范围与凭据代际，给出最大请求数和总期限，每完成一个组件就保存；GET读取进度，取消停止后续请求，重启后如实标记中断，不自动重放未知结果。

原始结果独立于候选绑定保存。候选revision冲突只影响绑定，不影响结果保留；用户读取或重新绑定同一结果不应再次消耗外部额度。未来确有吞吐需求时再考虑多worker，不能仅增加并发而失去限流与账户边界。

### 6.4 能力与健康展示

分别展示凭据完整性、LWA认证、操作/对象验证、数据覆盖、业务证据资格及最近故障。一次ASIN主题请求200，可以显示该项成功；不能同时宣称所有类目退货、趋势、价格与长期调度已就绪。

## 7. 建议实施批次与退出条件

| 批次 | 范围 | 必须通过的验收 |
| --- | --- | --- |
| A：判断与字段正确性 | R1风险保留；R2情绪和指标；R3真实Schema解析；组件资格最小约定 | 失败刷新不解除已知风险；6个真实正向主题保留情绪和实际提及数；指标不跨范围串用；Schema未解析显示未知；同名正负主题分别保留 |
| B：稳定执行与复用 | R4组件覆盖、补缺、缓存时间及任务幂等；R5手动/导入/调度共用任务与结果归档 | 预期端点全有终态；只补失败组件；20秒以上任务可恢复读取；CAS冲突可找回完整结果；重启与取消不重放外呼 |
| C：凭据、配置与部署 | R6代际保护；R7设置CAS；R8服务端认证与凭据存储；准确能力状态和备份 | 换凭据在途结果不污染新状态；跨provider并发不丢更新；未登录受保护操作401；真实凭据不进入提交；恢复原件及账本后可重放展示 |

三批通过后，用一个实际研究候选完成“来源 → 官方原件 → 洞察 → 供应商资料／报价 → 成本假设 → 风险与下一步 → 决策单”的受控试运行。缺少报价或需求证据时，正确结果可以是待补充，不能为了验收而制造正式通过。

扩大自动化前补齐操作矩阵：200有内容、204无内容、400参数、403拒绝、404对象不可用、429限流、网络超时、取消、服务重启、凭据切换、并发冲突。每项同时检查计数、数据保留、状态和下一步行为，不用反复请求凑“稳定成功”。

## 8. 证据与复现

- [审查源码清单及哈希](/Users/will/ProductScout/upgrade-backups/20261109-sp-api-production-review/audit-manifest.json)
- [真实载荷摘要](/Users/will/ProductScout/upgrade-backups/20261109-sp-api-production-review/live-summary.json)
- [门槛／字段／任务反例脚本](/Users/will/ProductScout/upgrade-backups/20261109-sp-api-production-review/spapi_contract_audit.py)及[结果](/Users/will/ProductScout/upgrade-backups/20261109-sp-api-production-review/spapi_contract_audit.json)
- [批量调用／缓存／凭据反例脚本](/Users/will/ProductScout/upgrade-backups/20261109-sp-api-production-review/spapi_runtime_audit.py)及[结果](/Users/will/ProductScout/upgrade-backups/20261109-sp-api-production-review/spapi_runtime_audit.json)
- [先前403与已成功ASIN的时间对照](/Users/will/ProductScout/upgrade-backups/20261109-sp-api-new-token/successful-asin-comparison.json)

两份反例脚本只读取当前源码并构造内存替身，不导入应用、不读取凭据、不使用业务库、不访问网络。它们验证的是所列分支，不冒充真实候选生产事故或完整浏览器并发实证。

最近完整回归基线为601 passed / 1 skipped（`productscout-verify-ziu0o8bx`），本轮没有业务代码变更。通过现有测试不能排除本报告发现的真实载荷与失败语义问题；后续应把这些原件形状和反例纳入正式回归。

本次分工：Astra总体契约与判断门槛，Sol客户端／运行账本／缓存，Terra前端与候选交互；宿主完成真实载荷、当前运行边界和证据整合。没有对外发送新的支持消息，没有关闭Case，没有创建候选或开启调度。
