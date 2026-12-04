# ProductScout 用户旅程完整实施台账

开始日期：2026-11-10。基线：`add917448c454a14d90c6e2e3e53863650bdc654`，应用 1.3.0。用户已授权完整执行 [改进方案](/Users/will/ProductScout/product-scout/docs/USER_JOURNEY_IMPROVEMENT_PLAN_20261110.md) 的 A → B → C；不能以 A 完成代替完整目标。历史审计与方案保留原文，本文件记录实施、验收和未完成项。

## 当前状态

**A、B、C 全部完成并正式验收，本机运行 1.3.3。** A：7c22fd8 / 1.3.1；B：7abcf1b / 1.3.2，测试隔离补丁9014278；C：0b115a8 / 1.3.3，正式验收记录94885d8。原账号登录、正式页面只读与11份业务/凭据文件保护核对均通过，完整实施Goal已关闭。下文包含实施过程中的阶段记录，最终交付结论以本节及文末“C正式退出与完整目标闭合”为准。

## 职责和文件所有权

- Astra：合同、不变量及实现审查，跨代理协调，本台账逐项闭合。
- Sol High：A 的完整方案模型/保存语义，独占机会详情 `frontend/src/app/(dashboard)/opportunities/[id]/page.tsx` 和 `OpportunityConcept.tsx`；UJ02 实现后接手尚未开始的 `OpportunityResearch.tsx` 主题分组与范围语义；必要定向隔离回归。B 的转换事务、幂等、来源版本与依赖失效由 Sol 负责。
- Luna Medium：A 的 `OpportunityDemand.tsx`、`MarketImport.tsx`，集中实现具名导入闭环与异步错误恢复。原计划的 Research 在未编辑前明确交给 Sol，无并写。C 的普通 UI、文案、定位与空态；最新单代理约束下复杂草稿/导航状态由 Astra High 直接负责。
- 宿主：真实运行态、备份、集成验收、浏览器、运行版本更新与提交；真实账号/数据/外呼仅宿主按授权操作。

代理不改真实数据库、凭据或许可，不外呼、不重启、不提交。共享组件接口变更先经 Astra 协调，禁止双方同时修改同文件。前端沿用白灰、系统字体和克制蓝色的已审定产品风格，不扩大为换肤。

运行交付由宿主独占 `VERSION`、本机运行切换及本地 commit 检查点：计划 A 1.3.1、B 1.3.2、C 1.3.3，每批通过隔离写入验收后本机更新，并做正式页面只读复验。当前完整实施授权涵盖这些更新；未要求远程发布/PR，暂不 push。不改旧 Electron package 版本脚本，不扩展打包范围。

用户追加模型约束：后续启动或重新分配的 reasoning effort 最高 **high**，普通任务 **medium**，不使用 xhigh/max/ultra；正在运行的模型不打断。当前 Astra/Sol High、Luna Medium符合，已转达子代理，A→B→C完整目标不变。

**最新并发约束（覆盖此前同批并行安排）：剩余工作同时只启用 1 个子代理，最高 High，按难度选模型。** 当前 Sol/Luna 已完成，Astra 是唯一运行子代理；不再并行唤醒。C按串行交接：Astra High冻结合同并完成复杂状态实现/审查后结束该turn；宿主随后独占唤醒Luna Medium处理普通UI/文案；Luna结束后再由Astra High复核。总指挥职责保留，通过台账、文件所有权与串行交接执行，不打断在跑模型，不缩减完整目标。B正式退出前仍不实施C。

## A 冻结合同

### A1 / UJ-01：机会内具名导入

1. 机会需求区直接使用具名 `/import/market` 路径，复用现有 `MarketImport`，US 与当前机会关键词由上下文传入；保留手工资料路径。
2. 导入文件只是保存原件与解析结果；用户选择具体指标并显式保存后才绑定机会。不能自动制造观察方法、周期、数值、需求资格或采购通过。
3. 导入完成的新文件在当前工作区可选，选指标后可绑定；不再指向不能共享具名目录的旧导入中心。旧中心现存功能/记录保留。
4. 空目录、目录读取失败和缺文件/指标分别反馈；失败可重试，不能静默当空。未选指标不能提交成空请求。
5. `OpportunityDemand` 保持 `keyword/records/write` 当前接口；`MarketImport` 如需新增参数须可选，候选中的既有调用保持兼容。
6. 验收包含 CSV/XLSX、同文件复用、错误关键词/站点不能绑定、0/未知/估算区别、503目录错误恢复，以及候选原有导入入口回归。

导入类型裁决：当前 parser 只有 `traffic_keywords` 产生可绑定 metric，`competition` 只有 summary。因此机会 `requireMetric` 上下文只提供关键词流量导入/选择，并事先解释竞品文件用于候选市场资料；候选的默认 `MarketImport` 仍保留 competition 及无需 metric 的复核入口。

### A2 / UJ-02：完整方案与编辑意图

1. 方案编辑模型完整保留名称、差异化、参考 IDs、`variant.name/attributes`、销售单位与件数、`target_price_usd`。只修改无关字段不能把属性或目标价清空。
2. 明确区分空白新建、复制方案为新方案、给选中方案保存新版本；切新建不能不提示地沿用原方案。
3. 结构化规格以可核对的字段呈现；显式删除可见，未知目标价为空/null，不填默认推荐价格。
4. 继续使用原不可变版本、当前 scope、CAS 和请求幂等合同；不原地改历史版本，不自动继承货源或报价确认。
5. 保存前用户能辨认新建/复制/追加版本意图以及关键规格/单位。非法键值/价格/件数应就地提示。
6. 验收包含含属性/目标价的 v1 修改差异化后 v2 保值，旧版本不变；空白/复制明确；引用保留；目标价 null 与显式 0 按现有合法契约分别处理。

### A3 / UJ-06：正向、负向与退货完整呈现

1. 评价正向、评价负向、退货主题分别显示数量及代表项，并提供可达全量展开；未知倾向不能丢弃。
2. 参考 ASIN 和 Browse Node 类目范围清楚，不把类目退货归因于具体商品；同名主题不跨范围/正负合并。
3. 原文、来源、周期和指标只展示已有事实；缺失与空数组、partial 分别解释。无资料不伪装无风险。
4. 不改保存原件，不触发自动外呼；本批不顺便改变 ASIN 研究选择、跨页导航或报价转换。
5. 验收使用已有形状 fixture：26 条评价（16 正、10 负）和 10 条退货均可发现及展开；仅负向、仅退货、空/缺失、partial、同名多范围覆盖。

## 完整范围与闭合状态

| 项目 | 批次 | 责任 | 实现 | 定向检查 | 宿主实测 / 退出 |
| --- | --- | --- | --- | --- | --- |
| UJ-01 具名导入、显式绑定、字段错误/目录恢复 | A | Luna / Astra审查 | 已实现 | 最终tsc/diff通过；大小写/空格检查通过 | 隔离/正式只读通过，1.3.1 |
| UJ-02 完整字段、新建/复制/不可变版本 | A | Sol / Astra审查 | 已实现 | 属性序列化/diff/最终tsc通过 | 隔离/正式只读通过，1.3.1 |
| UJ-06 正负/退货完整呈现与范围 | A | Sol / Astra审查 | 呈现部分已实现；主题选择在B | 分组6项与实际SSR6组通过，36/36保留；tsc通过 | 隔离/正式只读通过，1.3.1 |
| UJ-03 同身份新报价/版本显式复核、事务/幂等/重评 | B | Sol / Luna交互 | 已实现、冻结 | 后端735+1skip，备份11；前端tsc/SSR通过 | 隔离/正式只读通过，1.3.2；测试隔离9014278 |
| UJ-04 候选内只读研究引用、输入/身份/适用边界 | B | Sol契约 / Luna显示 | 已实现、冻结 | legacy GET三类准确；真实SSR覆盖多ASIN/0/原件 | 隔离/正式只读通过，1.3.2；测试隔离9014278 |
| UJ-06 正/负主题显式选为方案研究依据，保存可追溯来源 | B，与UJ-04共享引用契约 | Sol契约 / Luna交互 | 已实现、冻结 | 原件/partial/旧版本兼容、前端选择SSR通过 | 隔离/正式只读通过，1.3.2；测试隔离9014278 |
| UJ-05 下一步与候选缺口定位、展开/焦点 | C | Luna / Astra补齐 | 已实现 | 定向检查与实际UI通过 | 隔离与正式只读通过，1.3.3 |
| UJ-05 研究对象显式选择、工具往返上下文 | C | Luna / Astra契约 / 宿主错误恢复 | 已实现 | 定向检查与实际UI通过 | 隔离与正式只读通过，1.3.3 |
| UJ-05 同候选利润草稿与跨身份失效 | C | Astra High | 已实现 | 定向检查与实际UI通过 | 隔离与正式只读通过，1.3.3 |
| UJ-05 历史采集任务/快照/质量资格一致表达 | C | Luna / Astra补齐 | 已实现 | 定向检查与实际UI通过 | 隔离与正式只读通过，1.3.3 |
| UJ-05 无上架复盘空态、窄屏/键盘 | C | Luna / Astra补齐 | 已实现 | 定向检查与实际UI通过 | 隔离与正式只读通过，1.3.3 |
| A验收非阻断跟进：候选competition无metric时的导入提示/选择按钮文案 | C | Luna | 已实现 | 定向检查与实际UI通过 | 隔离与正式只读通过，1.3.3 |
| A验收非阻断跟进：当前scope中相同import/metric已绑定提示与显式再次记录 | C | Luna / Astra范围审查 | 已实现 | 定向检查与实际UI通过 | 隔离与正式只读通过，1.3.3 |
| B验收非阻断跟进：既有候选按project_id去重，多货源目标的名称、offer/规格/版本辨识 | C | Luna / 宿主补齐 | 已实现 | 定向检查与实际UI通过 | 隔离与正式只读通过，1.3.3 |
| B呈现文案跟进：费用来源用用户语言；历史profit_margin_range明确%且缺失保持未知 | C | Luna | 已实现 | 定向检查与实际UI通过 | 隔离与正式只读通过，1.3.3 |
| B主题呈现跟进：按冻结snapshot/component/endpoint/source证据解析真实观察时间，中文范围与出处折叠 | C | Luna / Astra来源审查 | 已实现 | 定向检查与实际UI通过 | 隔离与正式只读通过，1.3.3 |
| 全旅程双入口、旧事实/来源/门槛保护 | 最终 | 宿主 / Astra | 已实现 | 定向检查与实际UI通过 | 隔离与正式只读通过，1.3.3 |

## 批次验证记录

### A

- 合同已冻结并分派；已读取 React/前端设计技能，未发现路径适用的 AGENTS.md。
- 宿主已准备前置备份及独立验收环境：`audit-artifacts/20261110-implementation/preview_control.py`，3101 → 8101；复制业务快照、测试 owner、真实认证流程，socket deny 与 `PRODUCTSCOUT_DISABLE_EXTERNAL_CALLS=1` 禁止外呼。fixture 含两个规格属性、19.9 目标价，以及不同数量档 qA/qB 和 qA 候选。仅在此隔离环境执行验收写入；正式 3000 升级后只读回归。
- UJ02 两文件已实现完整回填/保存、空目标价 null 与合法 0、新建空白/复制当前内容/追加版本、保存前核对。Astra审查后补齐无原型属性对象（保留 `__proto__` 合法键）、移除额外 NFKC 规范化、保存时禁用身份切换；定向 Node 序列化与两文件 diff 检查通过。
- 宿主完成后端隔离全套：721 passed、1 skipped，19.7s；证据 `audit-artifacts/20261110-implementation/batch-a-backend/{summary.json,backend.log}`。A 暂无后端源码变更，该结果是兼容基线，不替代前端和浏览器验收。隔离环境另备两工作表 XLSX、含 0 的 CSV 及可控 GET 目录 503 故障，供 UJ01 实测。
- UJ06 已分正向/负向/未知/退货，显示计数与3条代表项、其余全量可展开；默认只显示原文/对象/周期，来源与详细指标按需展开。Astra独立运行纯分组语义检查：6项通过，26评价+10退货36/36条保留，同名跨范围不去重、空与缺失分开；证据 `audit-artifacts/20261110-implementation/batch-a-topics/{check.cjs,result.json}`。此检查不代替浏览器 details、partial提示和窄屏验收。
- UJ01已完成具名导入、Promise绑定防重、字段焦点、目录503恢复与跨关键词状态清理；Astra最终补充按实际parser限制机会导入类型、保留候选competition、以同步ref防重、异步旧关键词结果不回填提示。最终 `tsc --noEmit --incremental false --pretty false`、`git diff --check`通过；删除本轮生成的未跟踪 tsbuildinfo，不纳入提交。
- A应用改动冻结为5个TSX文件（机会详情、Concept、Demand、Research、MarketImport）和新helper `officialTopicGroups.ts`；无后端代码改动。实际浏览器验收、运行更新和提交尚未完成。
- **完整范围提醒：** 原方案“将适用正/负主题作为可选择的方案研究依据”仍需实施，不被主题展示覆盖；为避免 A 临时扩域，明确移到 B 的研究引用合同一起实现，已单列未完成。必须由用户显式选取并保存 snapshot/topic/entity 范围及原文来源，不能自动认定需求/缺陷，最终验收不得遗漏。
- 宿主首轮隔离浏览器：CSV 导入→指标绑定→重载保留、同文件复用、缺日期聚焦、XLSX两工作表、错误关键词禁用与0保留均通过；503目录读取与重试恢复通过。发现 POST 成功/GET失败后的旧 notice 在恢复后仍留存，已小修 load 成功清 notice；已绑定指标/方法改共享中文 labels（新增 `marketMetricLabel`，复用 `dataModeLabel`），待宿主最终 build 后复验。
- 宿主后续隔离浏览器/数据核对：方案 v2 保留两个属性、19.9、引用及单位；v1 与原候选冻结来源逐字段一致；复制产生不同 concept，null 与显式0均保存正确。证据 `audit-artifacts/20261110-implementation/batch-a-browser-data-proof.json`、A01–A04截图。实际研究页显示16正/10负/0未知/10退货，展开准确36条（6 ASIN、30类目），partial提示可见。missing/仅负/仅退货的实际渲染支路正在补隔离 ReactDOMServer 验证；候选competition兼容、390px和notice修复待最终实测收口。
- 实际摘要组件补证完成：在内存临时导出冻结源码的 `ResearchSummary`，通过 ReactDOMServer 渲染6组fixture。missing为4组未提供/0处0条；empty为4组0条/无missing；仅负与仅退货原文/范围保留；partial+empty警示仍可见；完整36/36及计数/展开文案通过。证据 `audit-artifacts/20261110-implementation/batch-a-topics/{render-check.cjs,render-result.json}`；未修改运行源码，未触发默认Research hooks或外呼。
- 候选competition兼容实测通过：2行CSV、未知方法、无metric仍可选择→进入原MarketBinding→显式复核绑定，保持仅研究。其通用成功提示/按钮仍提“指标”，作为非阻断文案项明确记入 C，A 不再为此解冻。宿主正在用修复 notice/中文 labels 的新 build 复验目录恢复与390px。
- 目录与绑定故障补测通过：GET恢复后旧notice=0；绑定POST注入503保留选择且successNotice=0；1秒延迟时按钮disabled，失败+双击恢复区间请求记录仅+1。证据 `audit-artifacts/20261110-implementation/batch-a-error-recovery-proof.json`。成功后主动再次绑定同一import/metric仍按原后端合同追加记录，不冒称全局去重；C增加当前scope已绑定提示/查看入口及显式再次记录，不删除历史、不阻止新scope重新绑定。
- **A隔离退出：通过。** A05截图/宿主页面读数证明390px下展开来源技术details后scrollWidth仍390，36主题全量可达、6 ASIN+30类目准确；未完成项仅本机1.3.1更新后的只读复验及本地commit。当前发布期间应用源码冻结，B尚未开工。

A定向证据索引：后端兼容 `batch-a-backend/{summary.json,backend.log}`；主题纯分组 `batch-a-topics/{check.cjs,result.json}`；真实摘要SSR `batch-a-topics/{render-check.cjs,render-result.json}`；方案/绑定落库 `batch-a-browser-data-proof.json`；目录notice/失败选择保留/双击防重 `batch-a-error-recovery-proof.json`；A01–A05浏览器截图。以上均位于 `/Users/will/ProductScout/audit-artifacts/20261110-implementation/`，隔离fixture不当作真实供应事实。

**A正式退出记录：** 本地提交 `7c22fd8e5cbaedbe071ce60d84937db6c58ee32e`，VERSION 1.3.1，BUILD_ID `9W69_N0gC8069hdB77_04`；92个前端源文件与已验构建相同。原LaunchAgent更新后8000健康1.3.1，3000与proxy200；原owner登录保留，新导入及16/10/0/10主题在正式页面只读可见。11份业务/凭据文件按逻辑行或字节与前置备份一致。证据 `A06-live-1.3.1.png`、`batch-a-release/{release.json,state-protection.json,summary.json,frontend.log}`。未push，未执行真实外部研究/采集或采购。

### B 冻结合同与文件交接

Sol独占后端机会schema、机会/候选服务、API及定向tests，包括必要候选assessment/失效helper；Luna独占B前端（机会详情、Concept/Research、候选详情及新增呈现组件）。Sol已将A两前端页面所有权一次性交给Luna，禁止同文件并写。Astra审查接口、事务及证据语义；宿主只在8101/3101 fixture写入验收，正式3000继续只读。

1. **复用为显式预览+确认。** `POST /opportunities/{id}/candidates/reuse-preview` 输入原四选择ID与 `candidate_id`、If-Match机会revision，只读返回旧/新选择、差异、待失效项、`candidate_revision`、`preview_token`；`POST .../candidates/reuse` 额外提交两个字段与request_id，事务内重读并验证双revision、当前版本/scope、来源唯一owner、报价归属及同一实物身份。
2. **身份与并发边界。** 同机会同实物可显式复核，新实物规格/销售单位须正常转换独立候选，跨机会复用拒绝。陈旧预览必须重新读取再确认，同ID同参数重放不重复，不同参数冲突。选择曾在历史关联但当前origin已改变时，不能把当前候选静默当所选已生效；必须显式复核。当前完全同选择不产生额外失效。
3. **历史与当前分开。** 更新origin前冻结当前评估上下文，旧origin追加history；原decision_snapshots、overrides、execution_records、reviews、tasks不改。当前cost/人工决定失效为待复核；同实物仅换报价不粗暴改变source_generation令无关需求/风险全失效。关键词/类目/主ASIN变化按真实scope使旧依据不再适用。新报价可追加供应确认，不自动变为已确认利润成本。
4. **只读研究引用。** 候选 `opportunity_research_refs` 从归档的相应ASIN Pricing/Fees/Restrictions组件冻结出处、原文payload/哈希、状态、输入、观察时间和已有账号/站点边界；缺身份不得猜测。UI只读核对，不能自动写cost或risk cleared，也不能把参考商品审批限制认定为自己新产品同样受限/已放行。
5. **主题显式选择并冻结。** 方案输入 `topic_selections[]`：`{snapshot_id,component_key,collection:'review_topics'|'return_topics',index}`；topic_id可选而非依赖旧数据一定存在。服务端从当前scope的不可变已归档reference组件解析，验证引用而非信任自由文案。版本 `topic_evidence` 冻结selection与canonical主题、倾向、对象、来源/周期/指标/哈希。前端选择只加入方案草稿，保存才入版本；回填/复制/新版本须完整保留，明确移除。类目/未知主题仍为研究依据，不升级为产品缺陷或需求门槛。
6. **B硬退出矩阵。** 同身份qA→qB、同实物方案版本更改、新身份独立候选；跨机会/错quote/陈旧token/双revision并发/同请求replay；旧预测及执行快照逐字段不变；费用只读不写成本；限制适用边界；主题选择→保存→重载→复制/新版本保留、伪引用/过期scope拒绝。源码+定向隔离验证后交宿主浏览器，未获B退出不开C。

补充冻结边界：

- 新选择没有正式报价或报价未确认时，旧 supplier_confirmation 不能因实物scope相同而被默认报价/供应门禁继续采用；当前有效报价资格须随选择显式复核，同时不使无关需求/官方目录自动失效。无报价、未确认报价各有反例；历史确认保留。
- 历史保护测试必须使用非空利润输入、固定assessment及合法INQUIRY记录，不能用空数组“证明”历史不变。宿主B独立fixture使用offer22345、qA7.25/100–199、qB6.9/200–500，避免与A数据身份索引冲突。
- 旧候选只读引用路径：`GET /opportunities/{opportunity_id}/candidates/{candidate_id}/research-refs` 返回candidate/revision、origin_conversion_id、refs、missing_snapshot_ids、hydrated_legacy。验证当前origin同机会；旧记录仅从原冻结snapshot ID白名单与scope/主ASIN解析，禁止补入之后新增研究，不落库。新候选已冻结空refs不得当旧数据补读。缺原件、读取失败与明确空refs分开显示。
- root独占 `frontend/tests/user-journey.test.cjs` 和 `frontend/package.json` 的可重复实际渲染回归；代理不改这两文件。ResearchSummary保持默认可渲染接口，选择能力通过可选props接入。
- 复用后的备份/恢复也是B退出条件：验证每个conversion的current或historical origin、完整reuse请求索引及引用，不得因新namespace/history而使现有备份验证失败，亦不得通过跳过检查“兼容”。A→B→A数量档切换与原request replay分开测试；回放不重新应用旧选择，当前不同须明确说明并通过新的预览/确认再采用。

B实施审查记录：

- 后端已实现双CAS/预览令牌、报价选择代际、当前与历史origin、旧request精确回放语义、旧source独立漂移拒绝、旧候选refs只读还原和主题canonical原件验证。定向机会/转换46项、相邻候选35项、备份脚本11项通过；旧无主题版本省略字段及显式[]同内容均不增版本，非空主题清除才形成新版本。
- 审查纠正：新报价不能回落旧默认报价；已知人工BLOCKED不因concept/match ID变化消失；旧版本不能凭历史conversion复活资格；no-op仅允许全部changes为false；legacy首次reuse按旧白名单冻结历史refs；不添加未在合同预览的scope自动证据迁入。
- 前端只读价格/费用已抽共享formatter，支持真实嵌套segmentedFeaturedOffers/offers、referencePrices、shippingOptions.price，按ASIN筛摘要、完整原件不变、0金额保留；账号未归档时明确未知。reuse UI正在收口陈旧revision刷新、late响应身份guard和不确定结果的同request_id重试。
- 宿主首次全后端：733 passed、1 skipped、2 failed；两失败为新备份测试硬编码脚本路径不适配verify_local的support_scripts布局，尚不能宣称全套通过。已交Sol仅修测试路径，应用后端保持冻结，等待宿主重跑。
- 上述测试路径按既有support_scripts回退约定修复，指定2例通过；宿主再次全后端 **735 passed、1 skipped**，证据 `batch-b-backend/{summary.json,backend.log}`。后端随后冻结。root当前实际摘要/Refs SSR **12/12** 通过，包含嵌套报价、多ASIN摘要隔离、0金额与缺失/空/失败；完整原件不变与入口可达已测，lazy原件正文展开另由浏览器验证。
- 隔离legacy GET实测返回pricing/fees/restrictions各1、主ASIN与观察时间准确，hydrated_legacy=true、missing0，非成本事实/非风险放行标记均false；证据 `batch-b-legacy-refs.json`。费用原回包实际包含匹配ASIN的FeesEstimateIdentifier.SellerId，将在B只读UI明确标为“费用回包卖家标识”，区别于未归档的account_scope，不把Pricing报价卖家当调用账户；无需改变冻结后端。
- **B源码冻结。** 前端最终 `tsc --noEmit --incremental false`、`test:journey` 12/12、diff检查通过；Sol High只读交叉审reuse恢复无阻断。网络/5xx保留冻结body/token/request_id供明确重试，409读取最新/清旧预览，late响应与candidate/选择/revision核对；新增confirmInFlight保护，后台刷新不会提前解除在途确认busy。原始费用卖家标识、嵌套/平面报价及0运费、限制对象文案已收口。等待宿主snapshot build与B完整浏览器验收，尚未发布1.3.2。
- 测试隔离收口：本轮相邻候选测试在repo生成两份48字节traffic CSV；通过`test_candidate_decision_gate.py`固定fixture字符串的长度/SHA256证明来源一致（`dca1bfbf6aa8e50b9a868f4630534bbd98a6649f339f9316c163f56ed4691cca`）。仅修该test的IMPORT_ARCHIVE_DIR为tmp_path，相关2例通过且未再新增repo归档；应用逻辑不变，原两文件待宿主移入私有审计目录保留，不纳入提交。不得把此测试文件隔离修正描述成真实业务资料迁移。
- B浏览器非阻断跟进：多货源同方案下已有候选链接/目标select仅方案名+短ID，不易区分实际候选。C将补供应商或offer、规格/版本及合适候选名，短ID仅辅助；必须区分当前候选与历史来源记录，不能将历史报价标为当前。B功能/身份保护继续验收，不为此解冻。
- B浏览器核心恢复通过：qA→qB预览只读保持候选revision5；第一次确认实际提交到revision6但注入503，UI明确保留同编号重试；重试后候选raw字节/revision/reuse请求数均不变（1请求、1历史）。旧非空评估/INQUIRY/override按同一public表示逐字段不变，当前cost为空、user_decision=None，执行阶段仍询价中且待重评；来源历史/复用前原预测可见。证据B01/B02、`batch-b-retry-proof.json`。首次raw与public比较的兼容assessment alias差异已校正比较口径，不属于历史数据变化。
- B主题实际保存/重载通过：负向Quality、正向Brightness、退货Size共3条canonical依据冻结，partial有效来源可选。发现normalized topic自身无observed_at而原bundle子组件last_success有真实时间；C只读按冻结snapshot/component/endpoint及source_evidence_id匹配解析该时间，缺失才显示未知，不改canonical、不取当前/缓存时间。并收口中文scope与技术出处折叠，B不为此解冻。
- **B隔离退出：通过。** `batch-b-topic-evidence-proof.json`证明主题保存/重载/复制/清除、旧v1与原件不变；`batch-b-reference-and-conflict-proof.json`证明legacy候选无写、展开原件DOM严格等于归档payload、12.99/6.76/0与审批条件可见、390无整页溢出，以及candidate7→8/op12→13陈旧确认拒绝后可刷新/重预览；回A与旧请求无变更见`batch-b-return-to-a-proof.json`。CSV路径隔离修复后最终全后端735 passed/1 skipped保存在`batch-b-backend-final`。两份fixture原件已由宿主移入`isolated-test-archive-residue`保留，没有删除数据。当前等待1.3.2发布与正式只读复验；C未开工。
- C候选列表去重补充：qA/qB转换历史可能多行指向同一project，已有候选列表与目标select须按project_id去重，转换历史仍完整单列可查；与来源/规格辨识一起处理，不删除后端conversion。

### B正式退出与测试日志隔离

应用提交7abcf1b，运行1.3.2，正式复验通过；测试隔离补丁另提交9014278。收尾确认CSV两测试分支在两轮运行中向decision_runs.jsonl写入4条fixture日志。宿主备份完整原件后按ID+逐行hash精确移走，恢复315016字节baseline，最终11/11正式文件逻辑/字节一致（`batch-b-release/state-protection.json`）。原件保留于`isolated-test-decision-residue/`和`isolated-test-archive-residue/`，没有删除真实业务决定。Astra仅修测试共享decision_run_store的path/_memory隔离并加回归，独立源副本/禁网3项通过，各fixture只写自身1条临时日志，全局日志未创建（`batch-b-log-isolation/{summary.json,targeted.log}`）。最终完整后端736 passed、1 skipped。

### C复杂实现已完成，串行交接

Astra High是本阶段唯一运行子代理，未唤醒其他代理。以下应用改动已完成并冻结，待宿主结束本turn后唯一唤醒Luna Medium普通UI；Luna完成后再由High复核。没有改正式数据、凭据、服务或提交。

**已实现及必须保留的核心：**

- `frontend/src/lib/profitDraft.ts`：`profitDraftContext(project)`仅用对象scope/实物/销售单位/来源代际/报价选择代际/卖家上下文，不用总revision；`profitDraftKey`按owner/candidate分开；encode/decode白名单仅存输入，不存结果、核验确认或token；restore按当前quote/evidence资格失效旧选择，空值/0保留。
- `ProfitWorkbench.tsx`已接本机草稿、明确放弃、恢复时费用模式回到参考、假设确认/结果不恢复；scope变化保留输入但取消旧报价/费用/单位资格。迟到计算按owner、候选/依据身份、请求序号和输入编辑代际拦截。只在明确测算时POST；恢复和自动保存只用本地浏览器存储。
- 候选详情传`draftContext={profitDraftContext(project)}`并用hidden保留利润面板，同候选tab不卸载；setCurrentProject和candidateWrite先校验当前route project_id，不允许旧候选高revision覆盖新候选。旧load/冲突读取/测算返回有对象保护；切候选清掉旧供应确认与研究输入。
- `frontend/src/lib/journeyNavigation.ts`：`resolveOpportunityLocation(o,query)`验证当前scope/current版本→match→quote→primary链；`opportunityLocationHref`序列化；独立`concept_id`+`concept_version_id`恢复合法已保存编辑器，旧版/外来ID清除并说明。机会详情已接popstate、URL同步、后退/刷新恢复和跨机会迟到保护，初次load不会调用条件return之后尚未初始化的编辑函数。
- 同文件的`opportunityNextHref(o,sourceQuery)`供下一步入口、`candidateWorkspaceHref`供候选工作区深链、`journeyToolHref`供工具显式上下文、`safeJourneyReturnPath`仅允许本地机会/候选/找货回程，拒绝外部/API地址。这些恢复/预填不允许自动研究、外呼或保存。
- `officialTopicGroups.ts`新增`resolveOfficialTopicObservedAt(evidence,researchResults)`：只按冻结snapshot/component/collection/index及topic endpoint/source_evidence_id匹配原成功组件时间；无匹配返回null，绝不拿当前/缓存时间。`officialEntityLabel`提供中文对象范围。

**阶段性验证：**最终TypeScript、diff检查通过；root独立`test:journey`共35/35通过（草稿11、导航含编辑器11、主题/引用13）。root以早期冻结快照完成实际跨tab/刷新/跨候选隔离、普通task不误清、qB/单位/keyword变化取消旧确认、2秒迟到不盖后改21.2输入、显式放弃后不恢复；草稿本身零POST，只有明确测算1 POST。证据`batch-c-draft-initial-browser-proof.json`、`batch-c-draft-identity-browser-proof.json`。之后补的owner/资格/编辑器守卫仍需最终集成build复验，不能以早期快照覆盖新代码。

#### 给Luna Medium的普通UI文件合同

root独占`frontend/tests/*`、`frontend/package.json`、VERSION、服务/浏览器与验收。Luna可编辑机会列表/详情、候选详情、OpportunityResearch/Concept/Demand/Settings、MarketImport、找货页和相关工具页；**不要重写ProfitWorkbench或profitDraft.ts的核心，也不要删除导航/迟到/幂等守卫**。journeyNavigation与时间resolver的纯合同已经冻结，若需变动先报告root，再串行High处理。

1. 机会列表链接用`opportunityNextHref(o,sourceQuery)`，来源入口仍保留capture。详情的下一步用本页setTab到helper给出的workspace，按anchor展开并聚焦（同路由不要仅换Link query而不切state）；SCENARIO_UNKNOWN定位`opportunity-settings`，给Settings加对应id。窄屏tab提供可滚动提示、参考选择标签不挤成三行。
2. 候选待办定位具体表单并展开祖先details、聚焦：需求文件`market-binding`；手工需求添加独立id；其他缺口利润/风险/供货匹配/执行用现有id。不要只setTab或全量展开所有大面板。候选工作区URL与popstate恢复通过`candidateWorkspaceHref`，保持既有task/launch/horizon深链。
3. 官方研究显式选择已有ASIN并显示真实选中数量，placeholder不是选值；‘用于方案’和‘本次研究’不自动混用，Fees仍单ASIN。缺对象字段级反馈；预填/选择不自动发送研究任务。
4. 关键词/细分/竞品/评论/文案工具用`journeyToolHref`携带明确keyword/ASIN/机会/已保存方案版本及安全return_to；工具读取后只预填，提供返回当前机会。文案入口使用编辑器的`conceptBaseVersion`，不能拿不相干的供货version；刷新或离开只恢复已保存版本，未保存编辑必须明确提示或先保存，不冒称草稿已归档。
5. OpportunityDemand显示当前scope内相同import_id+metric_id已绑定；默认查看记录而非再次误追加。若保留再次记录，须独立显式动作说明追加，不能阻止历史scope在新scope重新绑定。可新增可选props并从父页传research_scope；候选competition原流程保持。
6. MarketImport的候选competition无metric场景改为‘选择文件并核对范围’等准确文案；机会requireMetric仍明确选指标。不同上下文不要复用‘请选择具体指标’造成死路。
7. 1688历史列表/详情以同一选定task的详情终态为准；历史snapshot不一律称‘最近成功’。任务终态、已有多少结果、报价/采购核验资格分开讲，保留partial数据和所有quality/确认门禁；不要更改后端任务状态或绕过许可/额度。
8. 无真实LAUNCH时复盘表单改简洁前置说明和执行入口，保留已有历史复盘可读；不诱导造上架记录，不自动写执行。已上架的原预测/实际对照保持。
9. 已有候选列表和复用target按project_id去重，转换历史另存可读；用真实候选名/供应商或offer/规格版本辨识目标，短ID辅助。来自历史conversion的描述须标历史，不把旧报价当当前，也不删除conversion。
10. 方案主题卡片通过`resolveOfficialTopicObservedAt`显示真实原观察时间，`officialEntityLabel`显示中文范围；技术端点/ID/哈希放details，canonical topic和保存selection不改。费用回包说明用用户语言，技术字段名留原件。
11. 历史评估profit_margin_range明确百分比，任一必要数值缺失/非有限时整个范围显示未知，不填0；不要改原预测数据。
12. root最终以双入口、工具往返、键盘/390px、失败恢复、草稿0自动POST、身份失效、不变历史/数据保护逐项复验。所有以上剩余UI及各台账行完成后才可结案，不能只以复杂部分通过宣布C完成。

**复杂部分追加宿主复验：** 最新 `xr0xlxi0` 构建通过；实际浏览器确认编辑方案还原、back/forward、方案/匹配/报价/主参考刷新恢复，以及跨机会选择与过期编辑版本清除均通过。证据 `batch-c-navigation-browser-proof.json`、C03。复杂部分可串行交接Luna；本条只记录已有验收，没有新增应用改动，普通UI与最终整体验收仍按上列清单完成。

### C普通UI交付后的最终实测收口（历史阶段记录，当时尚未结案）

Luna Medium完成普通12项后结束turn，Astra High作为唯一子代理复核；宿主以`hx8oxm2c`快照开展真实浏览器。审查未把35项绿测当作所有UI接线通过，发现以下遗漏并按单文件所有权修复：

- 1688列表旧`succeeded`覆盖详情`cancelled`，导致同屏冲突（`batch-c-sourcing-failure.txt`、`C04-initial-status-failure.png`）。Astra在找货页以详情`run.status`回投对应历史行和同身份snapshot；历史重开保留所读终态，独立active任务不被历史选择覆盖，enrichment及其parent分别保留身份/终态。完整/partial与结果数量/质量资格仍独立，不改后端和门禁。
- 有LAUNCH但未选有效批次时仍展示长表（`batch-c-review-selection-failure.txt`）。候选页改为只有真实selected launch才展开输入；无launch说明依赖并提供查看执行，不诱导为使用功能造上架。历史复盘仍可查看完整详情。
- Listing预填遗漏scope校验（`preview-fixtures-c-stale-editor.json`及对应failure）。当前版本之外同时要求`sameOpportunityScope`，旧范围明确提示返回重选，不预填旧版本。
- 候选`amazon_gap_or_competition`仍只切tab（`batch-c-candidate-gap-focus-failure.json`）。改为显式key映射，共用于待办及全部核验项：需求文件→market-binding，手工需求→demand-input，供应→supplier-confirmations，成本/利润/现金→profit-scenarios，风险→risk-review；退货检查优先当前真实task，无匹配则官方研究区。沿用祖先details展开/焦点逻辑。
- 宿主独占Research修复选择/操作变更后旧字段错误；独占机会详情补HTTP5xx输入保留提示，以及已有候选去重列表的真实历史来源辨识和独立全量conversion事件历史，不能把历史报价标为当前。Astra不并写这两文件。

Astra授权三页补丁已冻结：tsc非增量通过、`test:journey`35/35、diff检查通过；额外内存抽取实际ReviewPanel/Cockpit/状态函数进行SSR及事件检查，覆盖无批次/未选/外来ID/有效选择、10种待办与全部核验项一致映射、取消终态优先于snapshot/cache标签、其他task快照不被覆盖及原对象不变。此临时检查不改root测试文件，不替代新构建浏览器。

宿主已证明5工具预填/返回（keyword截图值正确，DOM mask不是产品问题）、合法Listing保存版本预填通过；重复绑定`batch-c-repeat-binding-proof.json`显示默认已绑定0POST、显式追加双击503仅1请求且原3条不变、恢复双击仅1成功并新增第4条。所有最新修复仍须新snapshot构建后复验，之后才可1.3.3发布、正式只读和数据保护闭合。

追加只读审查确认：保留checkpoint时原表达式仍把任务终态强制显示为partial。经宿主明确授权，只将结果`crawlStatus.status`改为同身份`crawlTask.status`，`incompleteResult`继续独立表达保留的部分结果，避免取消/失败被改称部分完成。直接执行实际源码表达式验证cancelled/failed/succeeded/running及不同active task/旧结果隔离通过，diff检查通过；应用再次冻结。宿主将以running有checkpoint→cancelled空结果的只读轮询fixture做最终新构建验证。

### C隔离验收最终退出

1.3.3候选源码已冻结。后端736 passed/1 skipped（BigQuery真实云凭据）；前端40/40，最终预览9ud7xh6d与本机发布构建qj4qg7_e均通过，源码逐文件一致。根代理完成草稿恢复/身份失效/迟到结果、5工具真实预填与安全回程、研究ASIN零/多选择阻止与错误恢复、当前/历史scope绑定、重复追加503与双击防重、完整转换历史和候选辨识、真实主题观察时间、复盘空态/选择门槛、待办聚焦、390px与键盘验收。1688覆盖取消但有结果、成功但质量不足、新任务配旧快照、独立补充及取消后保留checkpoint；任务终态与结果资格分开，门禁保持。

最终补齐：查看执行入口同步URL及焦点；详情下一步保留当前方案/匹配/报价/参考与源采集上下文，源入口不覆盖真实下一步目标；用于方案标签390px单行。所有实测写入仅发生在隔离副本，未发起真实Amazon/1688新研究、询价、采购或上架。1688入口实测验证原task/offer保留并直达找货，未提交新采集或未经核验的CAPTURE来源确认；后续转换事务由B浏览器及完整后端覆盖。

证据位于audit-artifacts/20261110-implementation：batch-c-final-fixes-proof.json、batch-c-mobile-keyboard-proof.json、batch-c-conversion-display-proof.json、batch-c-context-and-binding-proof.json、batch-c-repeat-binding-proof.json、batch-c-retained-checkpoint-ui.txt、batch-c-1688-entry-proof.json、C01至C11截图及batch-c-release/source-verification.json。当前仅剩本机切换、正式只读与11文件保护核对。

### C正式退出与完整目标闭合

2026-11-10：代码提交 `0b115a8ef74caf8e2bd69bebf13406c92e16a4af`，本机1.3.3，BUILD_ID `fBpnqH0T588GocbDkvvw0`。发布使用验证构建qj4qg7_e，101个前端文件及150个后端文件与对应验证快照一致。8000健康1.3.3、3000页面及代理接口200；原owner登录保留，正式机会下一步直达需求资料。11份业务/凭据文件按SQLite逻辑行或字节与前置备份相同；没有新建真实研究、采集、供应确认、采购或上架事实。私有验收服务8101/3101及临时测试页已关闭，正式服务保留。

最终定向回归40/40、后端736 passed/1 skipped（真实BigQuery云凭据）；预览9ud7xh6d及发布qj4qg7_e构建通过。最后的费用说明仅作用户语言调整，原始回包字段仍在原件；“下一步”保留有效方案/货源/报价/参考与采集上下文，390px下引用标签单行，文档及代码没有剩余待实施项。证据：`batch-c-release/release.json`、`batch-c-release/state-protection.json`、`batch-c-mobile-keyboard-proof.json`、`C12-live-1.3.3.png`。

六项UJ与C的12项合同已按上述证据闭合。真实外部服务新调用、实际采购/样品/上架及上市后30/60/90天经营复盘不属于本次已执行结果；其门槛与未知状态继续保留。测试日志隔离遗漏与精确清理已如实记录，未以测试数据充当真实业务事实。
