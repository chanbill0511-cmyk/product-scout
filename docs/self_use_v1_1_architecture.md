# ProductScout 自用版架构与验收基线

2026-11-08 更新：以下决策规则是已实施升级的架构基线。全部代码批次、提交和实际本地验收结果见 `PRODUCTIVITY_UPGRADE_PROGRESS_20261108.md`。首期范围为 1688 → Amazon US，SP-API 获取中，人工和文件证据路径不以官方接口授权为前提。

## 核心工作流

```text
候选产品
  ├─ 市场证据：竞品 CSV、流量词、趋势、评论
  ├─ 供应链证据：1688 搜索、供应商质量、MOQ、报价
  ├─ 成本证据：费用版本、三情景、首单资金
  ├─ 风险证据：专利、商标、合规、平台限制
  ├─ 决策：逐项证据门禁、硬阻断、资料完整度提示
  └─ 执行与复盘：询价、打样、下单、上架、30/60/90 天结果
```

## 六个业务域映射

| 业务域 | 当前入口 | 核心服务 |
|---|---|---|
| market_intelligence | `/candidates`、`/competitors`、`/data-import` | opportunity_radar、competition、evidence |
| supply_intelligence | `/supply-chain` | supply_chain_v2、supplier_scoring、1688 client |
| economics | `/profit-calc` | profit_scenarios、cash_plan、fee_version_service；旧成本工具逐步收敛 |
| risk_compliance | `/risk` | risk_service、design_patent_service、risk_package |
| decision_engine | `/candidates`、`/compare` | candidate_project_service、opportunity_scoring |
| workflow_evidence | `/`、`/candidates`、`/watchlist` | EvidenceStore、DecisionRunStore、candidate workflow |

服务暂不为追求目录形式机械搬迁；新代码必须归入以上边界，旧服务按实际调用逐步收敛。

## 页面到 API

| 主页面 | API | 用途 |
|---|---|---|
| 个人工作台 `/` | `/api/v1/dashboard/today` | 真实候选、阻断、待补资料、到期任务和复盘；登录默认入口 |
| 候选产品 | `/api/v1/candidates/*` | 单产品完整工作流 |
| 供应链 | `/api/v1/supply-chain/*` | 1688 采集与供应商比较 |
| 风险与成本 | `/api/v1/risk/*`、`/api/v1/profit-calc/*` | 风险初筛和费用测算 |
| 关注与复盘 | `/api/v1/watchlist/*`、`/api/v1/candidates/*/reviews` | 快照与实际结果 |
| 数据与设置 | `/api/v1/import/*`、`/api/v1/settings/*` | 真实数据导入和连接配置 |

旧工具页继续保留，但不再作为候选产品主流程。

候选项目的人工核验入口：

- `/api/v1/candidates/{id}/supplier-confirmations`：保存主供应商/备选供应商、匹配结论、报价、MOQ、交期和确认依据；
- `/api/v1/candidates/{id}/risk-relevance`：保存专利/商标相关性、复核理由和时间，确认相关时进入硬阻断；
- `/api/v1/candidates/{id}/demand-evidence`：批次 1B 的结构化人工/CSV 需求资料入口，保留站点、来源、统计期、观察值、限制和复核理由；定性资料也可归档，但不自动满足定量需求门槛；
- `/api/v1/candidates/{id}/risk-review`：批次 1B 的专利、商标、合规及平台限制人工复核记录，保留依据、结论和时间；记录复核行为不代表系统作出权威风险保证；
- `/api/v1/candidates/reminders/due`：列出已到期且尚未完成的 30/60/90 天复盘。

前端内部请求统一经 `frontend/src/lib/api.ts` 发出。公共客户端负责请求 ID、GET 重试、超时、FormData、统一错误解析和调用方取消信号；页面不得再写死后端端口。

## 数据与决策不变量

1. 来源类型与决策资格分别核验。允许的来源类型不代表自动具备正式资格；派生值必须保留输入引用，不能提升未知、模拟或未经确认输入的可信性。
2. `SIMULATED` 与 `UNKNOWN` 永不参与正式评分；未知为 `null`，明确观察到的零值仍为零。调用方提供 `is_scoring_eligible=true` 不能绕过服务端来源规则。
3. `INFERRED` 单字段置信度最高 0.55。售价、销量、广告、退货和其他未来情景假设不因用户核对而变成 `OBSERVED`。
4. 存在硬阻断时系统结论必须为 `BLOCKED`。执行阶段及人工决定都不能覆盖它。
5. `SAMPLE` 由下表全部实质门禁决定。任一项为 `missing` 或 `failed` 均不得输出 `SAMPLE`；主观置信度或总分不能代替缺失证据。
6. 资料完整度和来源置信度仅用于解释缺口。批次 1B 以明确门禁替换旧的完整度 0.6/0.8、平均置信度 0.6 再次卡住流程的规则，避免正确区分假设后反而无法满足机械填充比例。这是规则替换，不是默认视缺失数据为通过。
7. 系统评估、执行事实、人工决定分为三个轴。人工决定必须有理由、时间及关联评估 ID，并追加审计；公开 PATCH 不能直接写系统评估、费用资格或执行事实。
8. 每次重新评估保存评分版本、站点分区、证据引用、费用/汇率及计算输入。评估 ID 由实质输入和结论确定，不因读取时间改变；新决定不重写历史评估快照。
9. 供应商匹配、风险复核及需求资料必须保留来源与时点，并匹配当前候选范围。改变商品、站点或类目不能让旧核验继续无条件通过。

### 条件打样门禁

| 门禁 | 必需输入与判定 |
|---|---|
| 需求依据 | 同站点、同关键词、有效期内的官方报告或已核验人工/CSV 资料。CSV 引用必须匹配实际导入指标与证据 ID，不能通过重填日期刷新旧证据。只有定性资料时仍可调研，但不凭空补需求量。 |
| 竞争结构或需求缺口 | 有来源的竞争样本与观察，或官方报告中的对应证据；单个泛化分数不能替代。 |
| 供应商与报价 | 当前商品的人工匹配记录、报价 ID、币种、MOQ、依据及有效报价时间。挂牌初筛结果不等于确认报价。 |
| 正式成本资格 | 计算结果须同时满足 `data_policy.mode == "confirmed_inputs"` 与 `is_scoring_eligible == true`；候选层再核对报价归属、原价、币种及必要汇率。历史参考费率只能试算，不能靠勾选变为已核验费用。 |
| 利润与时效 | 有效的正式三情景计算；基准负利润进入硬阻断，悲观利润不满足条件时不得建议打样。 |
| 首单现金 | 数量明确且不低于 MOQ、预算已知、`budget_status == "within_budget"`、原请求数量的完整资金需求及最低起订资金均不超预算、预算缺口为零。不能静默缩小数量后声称原方案通过。 |
| 风险复核 | 专利、商标、合规和平台限制有当前范围内的人工复核依据，未调查或待复核不能等同无风险；仍保留原有风险命中的独立硬阻断。 |
| 退货主题检查 | 有退货主题时，关联的验货任务须完成；没有此类主题需明确为不适用，而非伪造已完成。 |

没有 SP-API/POE 权限不阻止研究、询价、试算或记录实际发生的事件；证据不全时系统继续显示缺口。`SAMPLE` 表示满足已列条件的打样建议，不表示销量、收益或风险保证。

### 三个状态轴

- `system_assessment`：唯一系统计算结果。`assessment`、`status` 以及 `amazon_official_gate` 如保留，仅为响应兼容别名，不是另一套可写事实。
- `workflow_stage`：由执行记录和复盘事实确定；`LAUNCH` 只推进执行阶段。
- `user_decision`：用户的继续、观察、放弃或打样决定，关联当时的系统评估，独立保留理由审计。

### 费用与现金单位

首期计算明确为 US/USD。按件费用与按单费用分别建模，样品总额只计一次，现金储备仅影响资金计划、不计利润。固定费用按明确订单数量分摊，不用隐藏默认 MOQ 替代已确认数量。未知预算与零预算分别保存。

人民币报价使用明确的 `fx_context`：`from_currency`、`to_currency`、`rate`、`source_reference`、`captured_at`，含义为 1 单位原币等于 `rate` 单位目标币；不用固定 7.2 自动换算。费用与汇率过期、缺失或不适用时仍可试算，但不具正式资格。用户核对假设的字段由计算响应的 `required_review_fields` 给出；修改输入后应重新核对。

## 本地运行

- 轻量模式：`./run.sh`，SQLite + Backend + Frontend。
- 带供应链：`./run.sh --with-scraper`。
- 后台部署：`./run.sh --daemon`。
- 状态检查：`./run.sh --status`。
- 停止：`./run.sh --stop`。

默认访问地址为 `http://127.0.0.1:3000`，后端健康检查为 `http://127.0.0.1:8000/health`。

## 本地验收

```bash
python3 scripts/verify_local.py
./run.sh --daemon
./run.sh --status
curl -fsS http://127.0.0.1:8000/health
curl -fsS http://127.0.0.1:3000/api/v1/candidates
```

隔离脚本的测试与构建、浏览器固定夹具、真实本地端到端操作和外部服务验证分别记录；不以其中一种通过冒充另一种。批次 1B 需有人工/CSV 满足全部门禁的正例，以及逐项移除证据、未确认假设、负利润、现金不足、未复核风险均不得 `SAMPLE` 的反例。
