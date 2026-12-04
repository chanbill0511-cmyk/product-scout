# SP-API 完整实施台账

目标：完整实现 [生产就绪复核](SP_API_PRODUCTION_READINESS_REVIEW_20261109.md) 的A/B/C批次及列出的状态、恢复、备份与验证要求。不得以接口200或单批通过代替整体完成。

基线 `cc21391`；实施分支 `codex/sp-api-production-hardening-20261109`。现有用户密钥保留；私有基线备份位于 `/Users/will/ProductScout/upgrade-backups/20261109-sp-api-hardening/baseline`，不纳入Git。

## 分工与边界

- Astra：总体契约及验收；候选风险保留、任务证据幂等与当前范围。
- Sol：高难度SP适配器、组件快照、真实字段解析、Schema与缓存/凭据代际。
- Terra：前端任务恢复、证据展示、配置并发、认证交互。
- 宿主：持久job/API/调度、集成、部署和真实验收；Sol后续承接认证/凭据，Astra后续承接完整备份/恢复。
- 常规fixture、文档和验收整理在空槽使用Luna；不并行改同一文件。

所有外部实测与运行服务操作由宿主统一执行。保留用户日额度和定时关闭状态；不自动回复或关闭Amazon支持Case。模拟数据不作为真实生产验收证据。

## 完整要求清单

| ID | 要求 | 当前状态 | 完成证据 |
| --- | --- | --- | --- |
| R1 | 部分失败不得解除已知退货/QC风险，人工路径独立 | 已完成 | 候选回归；真实20项任务均PENDING时return_risk_review仍failed |
| R2 | 正负主题、实体/指标范围、报告周期正确，任务非无差别痛点 | 已完成 | 真实26评价/10退货主题；6个ASIN正向主题及实体分组数值；显式生成20任务且重放不增量 |
| R3 | 安全下载和校验PTD Schema，解析引用/条件必填，未知明确 | 已完成，条件明确未知 | 410901字节/21380节点Schema校验通过；6项无条件必填；条件项unresolved |
| R4 | 组件覆盖、last-success、失败补缺、原观察时间、缓存与任务幂等 | 已完成 | 补缺4次HTTP恢复；最终7组件缓存复用、原观察时间与版本不变 |
| R5 | 手动/导入/调度共用持久job，结果先保存再CAS，取消/重启/恢复 | 已完成 | 持久job故障矩阵、25秒CUA恢复、CAS显式绑定；真实页面提交和读取成功 |
| R6 | 批量凭据代际与能力状态隔离 | 已完成 | 代际切换回归与具体端点/实体能力持久化；单端点成功不扩为全域授权 |
| R7 | 草稿版本按provider绑定，跨标签页冲突不丢更新 | 已完成 | CUA+第二客户端跨provider交错：旧草稿仍409，未覆盖新值 |
| R8 | 业务/设置服务端所有者认证、凭据安全来源与不跟踪、部署边界 | 已完成，本机单所有者 | 真实匿名读写401；用户自行改密，旧初始密码401；私有凭据0600且不在Git |
| P2-HTTP | 204/空响应与访问成功区分，聚合安全错误保留 | 已完成 | 204/403/429/超时/全失败及取消回归；真实Schema条件不计HTTP失败 |
| P2-UI | 当前范围/历史、缓存/调度、最新能力与额度展示准确 | 已完成 | 真实页面失败0/待确定1；当前范围、分组指标、报告周期及缓存时间准确 |
| P2-EXEC | 整批deadline、请求上限、相同请求复用、未执行项状态 | 已完成 | 300秒/12次任务上限、活动请求复用、未执行组件及重启不重放回归 |
| P2-LEGACY | 旧研究/模拟路径与正式候选隔离验收 | 已完成隔离验收 | 正式证据链与golden评分233项相关回归；旧模拟路径不进入正式候选事实 |
| RECOVERY | 原件/候选/账户/缓存/账本完整备份清单与独立恢复演练 | 已完成 | 57脚本回归；真实11文件包恢复，89 documents/4 users/8 cache逐条相同 |
| E2E | 一个真实研究候选从来源到官方资料/待补证据/决策单 | 已完成，结论待补证据 | 真实ASIN→官方组件→洞察/核验→供应与成本未知→系统快照→浏览器决策单 |
| DELIVERY | 构建、隔离测试、真实UI、固定代码更新服务、文档和提交 | 已完成 | 662 passed/1 skipped；最终本机生产构建；代码c99efdc；详见验收报告 |

## 冻结接口

- `amazon_official_bundle.v2`：每端点组件包含operation/entity/marketplace/requested/status/last_attempt/last_success。last_success含稳定证据ID、内容版本、payload hash、原件、观察时间、报告周期、缓存到期。
- `refresh(..., on_component=None)`：回调为异步函数，参数是完整当前快照副本；每个阶段先等待持久化回调再继续，不吞回调异常。
- 任务提交 `POST /candidates/{id}/amazon-official/jobs`，扁平参数及request_id，If-Match绑定输入修订；旧refresh入口同样入队。返回202的 `{job,reused}`。
- 任务读取/列表、取消与显式绑定均使用同一job。状态queued/running/succeeded/partial/failed/cancelled/interrupted/conflict；原始结果先保存，绑定冲突保留可读。
- 同request_id、相同冻结参数与原修订重试复用原任务；同ID不同参数冲突。凭据或商品范围不同不误复用。候选同snapshot_id同内容重复绑定不新增修订或任务。

## 进度记录

### 启动

核对工作区，除用户的 `backend/api_keys.json` 外无脏文件。已建立独立实施分支和私有数据库/凭据基线备份，三条开发工作流开始并行。

### 集成回归（真实部署前）

- 后端全套：653 passed / 1 skipped，隔离源码目录 `productscout-verify-kic_9o2_`。跳过项为显式不运行的真实 BigQuery 脚本，不代表线上验收。
- 前端最终隔离生产构建：`productscout-verify-b7un08u9` 通过。
- 持久任务与OE导入/调度：30项通过（`productscout-hardening-tests-73z262w1`）；覆盖提交不外呼、跨入口排队、取消/重启不重放、独占worker、任务HTTP上限、结果先归档、CAS重新绑定、绑定后崩溃恢复。
- 候选/正式证据链/旧模拟评分隔离：233项通过（`productscout-hardening-tests-716sjnch`），其中包括既有mock供应链不能进入正式候选成本、模拟评分不得产生正式等级等反例。
- 原始历史HTTP200响应离线重放：6个positive主题全部读出ASIN真实提及数，ASIN级starRatingImpact全部未知；10个退货主题缺失mentions保持未知。原件SHA与摘要保存在私有 `upgrade-backups/20261109-sp-api-hardening/actual-payload-replay.json`，没有再次请求Amazon。
- CUA隔离真实前后端：合成任务25秒以上，刷新页面后读同一持久job，不重复POST；CAS冲突保留结果、读取新候选后显式绑定，未再次采集。运行设置在第二客户端更新SP与AI后，旧SP草稿仍409，未静默覆盖。
- 初始账号改密、空库注册、旧token撤销、同源Bearer、认证原件下载和受保护图片适配均已接线；实际用户账号改密由用户在页面完成。

### 官方契约核对

- [Customer Feedback API](https://developer-docs.amazon/sp-api/lang-en_US/docs/customer-feedback-api)：退货洞察只到Browse Node层级、数据按周更新；正负评价与类目退货线索分别解释。
- [Product Type Definition reference](https://developer-docs.amazon/sp-api/lang-en_us/reference/getdefinitionsproducttype)：Schema checksum是Base64 MD5；实现按原始下载字节校验。
- [Retrieve a Product Type Definition](https://developer-docs.amazon/sp-api/lang-en_US/docs/retrieve-a-product-type-definition)：Schema链接有时效；未传sellerId是通用Schema。本版获取并校验通用类型Schema，条件项、未解析引用明确unknown/unresolved，不作为卖家专属上架合规通过证明。

以上为阶段性部署前记录；后续真实验收已完成，当前结论以 [最终验收报告](SP_API_ACCEPTANCE_20261109.md) 为准。

### 最终闭环

- 固定代码提交：`f5787c2`（主体加固）、`83b2c02`（真实Schema规模/分组指标适配）、`c99efdc`（未知条件与HTTP失败分离）。服务已用最后版本重建并重启；仅127.0.0.1的3000/8000监听。
- 最终后端全套 `productscout-verify-s456r1i6`：662 passed / 1 skipped；脚本57项通过。前端生产构建及真实浏览器验收通过。之后只整理验收文档。
- 真实凭据逐字节迁移到`backend/data/private/api_keys.json`；旧文件从Git跟踪移除，退休副本留在私有备份中。用户自行完成密码修改，旧默认密码已返回401。
- 迁移前发现2条旧`chat_history.user_id=local`孤立引用，已补明确禁用的旧版归档主体；聊天所有列/内容/时间未改，未知孤立用户不会被自动修复。严格FK检查从2变0。
- 本轮实际尝试31→50，新增19次，包含第一次超时、定向补缺及2次Schema诊断；失败未退还额度。500日限额、revision3、scheduled=false保持不变。
- 3个真实持久job均保留完整结果并绑定同一受控研究候选。最后任务仅3次HTTP（LWA、PTD、Schema）；另7组件复用缓存。所有8组件最近业务响应HTTP200，通用Schema校验成功、6项根必填已取；条件尚未确定，合理保持partial。
- 默认采集不生成待办；显式动作后20任务全PENDING，再次点击保持revision7/20任务，不再次外呼。已保存系统快照，最终候选revision8；未伪造报价、需求、利润、合规结论或人工采购决定。
- 真实最终完整包`final-full`恢复至`final-restored`，11文件、无缺失角色；89 documents、4 users、8 cache行逐条一致，当前密码hash/token版本、凭据/JWT字节保留，恢复没有外呼。
- 操作诊断的一条临时关联标签曾误放job_id，已改为diagnostic_correlation_id并在该尝试内保留metadata_correction说明；原TIMEOUT尝试、计费次数及预算没有改写或删除，最终完整引用验证通过。
