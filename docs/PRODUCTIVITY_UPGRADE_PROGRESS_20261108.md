# ProductScout 升级实施台账

用户已授权完整推进升级计划的全部整改批次，并允许按难度调配 GPT-6.1 Terra。目标持续有效；计划文档中“本轮只规划”和“下一轮只实施 1A”属于规划阶段的历史范围，现由本次实施授权取代。

固定范围：1688 → Amazon US；其他站点后续扩展；SP-API 获取中，手工/文件路径独立可用。部署、真实采集、账户权限验证和业务数据迁移须分别记录实际证据，不以离线通过冒充线上通过。

实施中用户补充：项目尚未投入生产、暂无个人数据，可以放开实施。允许直接调整schema、测试数据、重建和重启本地服务。2A以可靠的新事务模型为目标，不为不存在的个人数据增加复杂兼容或长时间双写；旧开发数据若需保留，采用简单、显式、可验证的导入。隔离验证继续用于可重复验收，而非限制本地升级。

| 批次 | 状态 | 当前证据/下一步 |
|---|---|---|
| 0 基线与契约 | 已建立实施基础 | 隔离验证脚本已复验 backend 309 passed/1 skipped、scraper 312 passed、frontend build通过；Astra已冻结1A nullable标量+字段证据契约；业务批次另行验收 |
| 1A 可信数据流 | 已验收 | backend 313 passed/1 skipped、scraper 312 passed、frontend build通过；离线Chrome交互通过；Astra实际diff审阅及宿主快照一致性检查通过 |
| 1B 金额与决策 | 已验收 | backend 375 passed/1 skipped、金额与现金42项、frontend build、真实隔离HTTP+浏览器保存/重载/门禁验收通过 |
| 2A 持久化 | 已验收 | backend 393 passed/1 skipped、备份恢复11项、SQLite真实双页冲突与恢复副本重启通过；原始报告等库外材料不在数据库备份内 |
| 2B 候选闭环 | 已验收 | backend 434 passed/1 skipped、备份15项、5候选真实HTTP/SQLite恢复、CSV/XLSX真实交互及PDF打印通过 |
| 3A 每日工作台 | 已验收 | backend 458 passed/1 skipped、备份16项、真实今日队列/比较/研究与任务幂等/时区深链/恢复通过 |
| 3B 执行复盘 | 已验收 | backend 496 passed/1 skipped、纯模型35项、备份21项、真实批次/固定预测/修订/恢复与页面通过 |
| 4A 外部调用与采集控制 | 已验收 | backend 503 passed/1 skipped、scraper 330 passed、备份23项；双服务真实HTTP与两库恢复通过 |
| 4B 变化与证据摘要 | 已验收 | 后端525 passed/1 skipped、备份31项、真实HTTP/SQLite摘要及恢复通过；前端真实冲突/刷新恢复通过 |
| 本地交付与整体验收 | 已完成 | 运行代码3ee00e3，实际3000/8000真登录与浏览器业务保存、重载、打印通过；三provider关闭、0尝试，合成数据已清理 |

## 仓库基线

- 主应用原 HEAD：`555f3941961325419ce8bc111fc117c6299a45f5`。
- 采集器原 HEAD：`b435bf2ba00aaaa40b44ab9feeea621267dde228`。
- 两仓实施分支：`codex/productivity-upgrade-20261108`。
- 开工时仅上一轮规划文档未跟踪，未发现用户业务代码改动。

## 验证方式

从主仓运行 `python3 scripts/verify_local.py`；可用 `--suite backend`、`--suite scraper` 或 `--suite frontend` 单独验证。

脚本复制源码到临时目录，保留原测试夹具，不复制个人 `.env`、数据库和业务档案；Python测试禁网络，前端构建不覆盖运行中服务。生成每套件日志、源码摘要、HEAD与执行结果。现有虚拟环境和node_modules被复用，因此此结果不等同于全新环境安装验收。

## 批次交付记录

已提交：实施基础 `32dc78a`；1A `4d283f49a23fdc3a77eed26489d510791d14f8ae`；1B `7f56af5c8bbd835b9153e7c26f53da5da0a6533a`；2A `0bfff720f99f1aa77483a254d9e2abaf79e9096b`；2B `4ae0553`；3A `08a3706`；3B `9b1d97d`；4A主仓 `e8c874d`、采集器 `e14cc7f`；4B `4f22dc5`；最终入口/成本引用修正 `3ee00e3`。均在本地实施分支，未推送远端。

### 实施基础（2026-11-08）

- 新增 `scripts/verify_local.py`：源码副本、Python禁网、独立日志、源码SHA-256及结构化结果；复用当前依赖，不修改运行中的构建产物。
- 新增 `backend/requirements-dev.txt`，CI显式安装pytest与pytest-asyncio，再用同一隔离脚本验收。
- 脚本首次验证：backend **309 passed、1 skipped、1 warning**；scraper **312 passed**。本次复制时业务代码尚未进入1A变更，结果作为实施前基线。
- 原始结果：`/var/folders/_3/394fpbwd2qs2tjk_4y7x_d400000gn/T/productscout-verify-loane38c/summary.json`。
- 前端隔离构建脚本验证通过，结果在 `productscout-verify-y3ookfzm/summary.json`（同一临时目录父路径）。此时前端正在并行实施1A，最终批次将对冻结后的源码重新集成验证。
- 此基础批次验收时业务整改尚未通过，后续结果逐批记录如下。

### 批次 1A：可信数据流（已验收）

- 修复供应商模拟回退、旧缓存、采集快照和响应封装的来源传播；质量不足或无报价不再代入默认采购价。自动估价明确为不具正式评分资格的初筛情景，不写候选正式成本，也不送入正式AI证据输入。
- 规格列表可正常处理；成交数据保留原始口径，未验证的月销量保持未知；平台报告总量与本次商品条数分开。
- 正式雷达删除按字符生成的搜索量/CPC；字段分别记录来源、证据ID和资格。竞品/流量证据按platform+marketplace+keyword隔离，保留各组件采集时间，旧无站点记录不自动视为US。
- CSV关键数值缺失或非法时逐行明确告警；明确的评论数0仍有效。真实parser→证据持久化/恢复→雷达→候选快照链路保留平均评论数和证据ID。
- 候选评估的最终来源边界拒绝UNKNOWN即便调用方错误设置资格；跨站字段不计完整度；旧自动估价不制造硬阻断。
- 候选/供应页面区别null与0、模拟禁选、换商品清空人工确认、无默认核验理由；竞品导入显式选择US。
- 统一验证：`python3 scripts/verify_local.py`，backend **313 passed、1 skipped、1 warning**；scraper **312 passed**；frontend生产构建通过。
- 验证原始结果：`/var/folders/_3/394fpbwd2qs2tjk_4y7x_d400000gn/T/productscout-verify-m0tcfj7v/summary.json`。验证后逐文件SHA-256比较backend/app、backend/tests、frontend/src与快照，差异为空。
- 浏览器：系统Chrome + Playwright，在13000临时前端、拦截所有API的固定夹具下验证未知/零、未知来源、mock/low_quality禁选、显式勾选和换商品重置、null成本页面、US导入请求；无pageerror。脚本 `/tmp/productscout_1a_browser.py`，截图 `/tmp/productscout-1a-browser/`；宿主已独立查看3张关键截图；临时服务已停止。
- 限制：浏览器验收使用固定夹具，不等于真实SP-API/在线采集或真实后端写入。旧niche/keyword独立探索路径仍可显示估算，未宣称全站所有探索算法已清除估算；正式radar/candidate链已隔离。1B金额/状态和2A存储尚未实施。
- 1B预研现金模块存放在独立临时目录，未纳入本批源码/提交；12项纯函数边界测试通过，待1B正式接入后另验收。

### 批次 1B：金额与决策（已验收）

- 1A 已提交为 `4d283f49a23fdc3a77eed26489d510791d14f8ae` 后才开始本批。
- 写入分工：宿主负责费用版本、利润请求模型、纯计算与现金模型；Sol 负责候选归档、三轴状态和证据门禁；Terra 负责两个利润入口共用的表单/结果、核验和三轴展示；Astra 负责契约裁决、实际 diff 审阅及本节架构规则记录。
- **规则裁决**：资料完整度和平均来源置信度不再作为额外的 0.6/0.8 隐性门槛。系统仅在需求、竞争、报价、正式费用、利润、完整预算、风险复核和适用的退货检查逐项具备可追溯依据且全部通过时输出 `SAMPLE`；任一缺失/失败不能通过，`BLOCKED` 仍优先。该变更已同步到 `self_use_v1_1_architecture.md`，不能描述为放弃证据质量要求。
- 允许归档定性人工资料继续研究；正式人工/CSV 路径不依赖尚未取得的 SP-API。CSV 证据须匹配真实记录及范围，不以用户重填日期刷新其时效。
- 费用资格须同时满足 `mode=confirmed_inputs` 与服务端 `is_scoring_eligible=true`，候选层另核对当前报价、范围和 FX。用户确认假设不把预测值升级为观察事实。
- 现金保留原请求数量；按单费用一次计入，样品总额不重复按数量追加，储备不计利润；预算未知与零分开。缺口为零仍须检查原方案和 MOQ 的完整需求是否均在预算内。
- 系统评估、执行阶段、人工决定独立；公开 PATCH 不得伪造系统资格或执行事实，所有人工决定须理由审计，已上架不能遮住风险。
- 金额计算独立为请求契约、情景服务和Decimal现金模块；未核验旧费率、缺失最低佣金、未来/过期费用、未知品类或跨实际类目版本不能获得正式资格。显式0与未知分开；不按历史费率桶判断两个不同品类可通用。
- 改为从Decimal开始应用情景倍率；ROI使用百分数并处理无法定义的比率；不可达目标利润的采购/头程上限为null。累计利润覆盖启动资金与真实盈亏平衡/现金回款分开命名，避免输出误导性“回本销量”。
- 最新零需求反证不被旧正向记录覆盖；范围变化和真正阻断冲突会使门禁失效。新增真实端点正例和逐项缺证据/失效/风险反例。
- 统一验证：`python3 scripts/verify_local.py --backend-url http://127.0.0.1:18000`；backend **375 passed、1 skipped、1 warning**；scraper **312 passed**；frontend生产构建通过。金额/现金的42项也已单独通过。
- 验证结果：`/var/folders/_3/394fpbwd2qs2tjk_4y7x_d400000gn/T/productscout-verify-cedvmhtw/summary.json`；完成后比较backend/app、tests、frontend/src与快照，差异为空。
- 浏览器夹具验收：`/tmp/productscout-1b-browser/`，两入口共用表单，使用真实隔离金额服务生成响应验证单位、null/0、输入修改取消核对、最低佣金、汇率及三轴。上海凌晨日期边界已验证，不再把本地当天转换为未来UTC零点。
- **真实本地全栈验收**：独立18000后端和13002前端、真实HTTP登录与Next转发；浏览器填写需求证据并保存，刷新页面后从真实后端重载摘要；补充合成报价/费用/核验数据后达到SAMPLE；再记录阻断、LAUNCH和WATCH，系统仍BLOCKED，执行阶段LAUNCHED，人工决定WATCH。无pageerror，后台及浏览器外部网络禁用，临时服务均已停止。
- 全栈脚本 `/tmp/productscout_fullstack_1b.py`；结果及截图 `/var/folders/_3/394fpbwd2qs2tjk_4y7x_d400000gn/T/productscout-fullstack-1b-q9c1_l0j/`。宿主已查看实际后端响应页面截图。
- 限制：以上业务输入为明确标注的合成验收数据，不是对真实商品需求、费用或合规的认证；尚未验证真实SP-API。人工决定关联完整不可变评估快照的原子保存、并发事务与恢复属于紧接的2A验收范围。

### 批次 2A：SQLite事务与恢复（已验收）

- 新建共享 `SelectionDB`，默认 `backend/data/selection.sqlite3` / `SELECTION_DB_PATH`；候选和费用分别使用 `candidates` / `fee_versions` 命名空间，单文档revision、BEGIN IMMEDIATE、CAS、严格JSON及schema校验。未知版本、错误结构和损坏数据不当作空库覆盖。
- 所有已有候选的公开修改要求If-Match，缺失428、过期409；长分析/官方补充/后台刷新在实际事务写入前再次比较。事实、费用计算归档、评估快照、人工决定审计、执行事件与阶段一起提交，注入中途异常能完整回滚。
- 人工决定同时引用assessment_id与assessment_snapshot_id；决定上下文包含实际参与QC的任务状态/核验内容、候选范围及官方不可变快照的ID/内容哈希。核验依据变化即使判断仍相同也产生新上下文；旧快照保持不变。
- 前端冲突保留草稿、读取最新事实、提示复核后由用户手动重试；不会自动重放过期写入。真实双页SQLite API和慢分析CAS断言通过，截图 `/tmp/productscout-2a-browser/real-conflict-preserved.png`、`real-analysis-conflict.png` 已由宿主独立查看。
- 费用版本改为同一SQLite库；版本ID不可覆盖，激活/取消旧激活同事务，失败回滚。原件归档用同目录临时文件原子发布，失败无半文件；与候选CAS冲突的完整未引用原件可以重试复用。
- `workbench_backup.py` 使用SQLite backup包含WAL已提交数据；清单核对schema、SHA-256、namespace数量、决定快照及官方快照引用。恢复只写新副本路径；应用打开恢复副本会恢复WAL。
- 数据库备份不含原始CSV/XLSX、EvidenceHub账本、账号库及API缓存；manifest列出库外引用、已发现原件存在/缺失状态。本地嵌入的需求/核验记录不会误报为外部依赖。具体操作见 `LOCAL_STORAGE_AND_BACKUP.md`。
- 最终后端 **393 passed、1 skipped、1 warning**，日志 `/var/folders/_3/394fpbwd2qs2tjk_4y7x_d400000gn/T/productscout-verify-v54d3h5d/summary.json`；采集器 **312 passed**、前端构建通过，日志 `productscout-verify-gzf4772d/summary.json`（同一临时目录父路径）。最后只新增后端evaluation_context，后端已重验；frontend源码与已构建快照一致。
- 备份/恢复 **11项stdlib测试通过**，覆盖WAL、自有schema/结构、缺源/损坏/拒覆盖、决定上下文、官方引用内容改变、库外材料边界。费用与金额相关 **46项**已单独通过。
- 真实全栈最终复验：`/tmp/productscout_fullstack_2a.py`；证据 `/var/folders/_3/394fpbwd2qs2tjk_4y7x_d400000gn/T/productscout-fullstack-2a-tqj8da84/`。真实HTTP创建候选/报价/费用/人工决定，备份后修改CONTINUE，再从恢复库启动后端；原revision与WATCH保留、BLOCKED不变、WAL恢复、决定引用可解析。输入均为合成验收数据，外网禁用，临时服务已停止。
- 验收后逐文件比较当前backend/app、tests及frontend/src与各自最终验证快照，差异为空。未自动导入旧开发JSON，未触发真实API或在线采集。


### 批次 2B：1688候选、市场资料与决策单（已验收）

- 1688商品链接或已保存采集记录可建立候选；不自动启动网络采集。明确美国市场关键词、品类、规格与销售单位，同一站点/商品/规格/销售单位原子去重并打开既有候选。
- 来源更新同步维护SQLite唯一索引，冲突不占用新身份；增加source_generation，A→B→A不会复活旧报价或旧证据。报价必须与当前商品、变体和销售包装匹配；不猜单件或组合包装倍率。
- 具名市场导入支持CSV/XLSX、静态预览、显式字段映射、工作表选择、原件归档与下载；空白或说明首sheet不阻止选择其他sheet。保留原物理行号、真实周期、0与未知，美元金额不能被误当搜索量。
- 竞品摘要采用同一组有售价/评分/评论数的完整样本；分散在不同ASIN上的局部指标不能拼成完整竞品。显式0评论有效，非USD价格不自动换算。
- 文件及人工需求均区分observed/estimated/unknown，默认unknown。实际观察与估算需来源说明，属于用户声明而非独立认证；明确估算/预测列强制INFERRED。派生竞争摘要保留输入来源资格，UNKNOWN/INFERRED可作研究但不能通过正式门禁。
- 旧EvidenceHub CSV缺少来源方法时按UNKNOWN处理，不能通过旧接口手填日期/observed绕过。更新的未知或零需求记录不会被旧有利记录静默覆盖；同时间保存用revision确定最新选择。
- 同文件/范围/工作表/映射固定首次数据截止日期。来源声明或parser变化生成不可变新目录版本，但不刷新同内容日期；候选显式重绑才采用新版本。原件缺失可上传同一内容修复，日期保留。
- 候选中按报告名称、日期和来源选择具体指标，再复核绑定；无需复制证据ID。市场报告和绑定、报价、费用、现金、风险与人工决定汇总为可打印决策单，标出当前/历史依据及原件链接。
- 只以当前显式必过门禁生成readiness_gaps和可执行下一步；已核对的成本假设仍是ASSUMPTION，不为填满观测完整度而升级。完整度诊断不再重复催补已完成事项；已上架候选不再提示重新打样。
- 备份工具增加市场目录/内容日期/候选绑定一致性及来源索引归属检查。库内绑定不误报为外部EvidenceHub；原始报告仍在数据库备份范围之外。新增 [个人工作台使用说明](PERSONAL_WORKBENCH_GUIDE.md)，更新 [存储和恢复说明](LOCAL_STORAGE_AND_BACKUP.md)。
- 最终统一验证命令：python3 scripts/verify_local.py --backend-url http://127.0.0.1:18000。backend **434 passed、1 skipped、1 warning**；scraper **312 passed**；frontend生产构建通过。备份工具 **15项测试通过**，git diff --check通过。
- 统一结果：/var/folders/_3/394fpbwd2qs2tjk_4y7x_d400000gn/T/productscout-verify-i44oplta/summary.json。完成后逐文件比较backend/app、backend/tests、frontend/src与快照，差异为空。
- **真实HTTP/SQLite五候选验收**：完整证据→SAMPLE；缺需求→INSUFFICIENT_DATA；报价销售单位不匹配→VALIDATE；现金不足→VALIDATE且显示缺口；基准盈利但悲观亏损→WATCH且悲观门禁失败。每例可保存人工决定、决策单保持系统判断；同来源重复创建复用原候选。
- 五候选备份包含5个候选、5个来源索引、2个市场目录及2个内容日期索引。备份后修改人工决定，再恢复新库并重启服务，全部原revision、原人工决定及不同系统结论恢复，WAL模式正常。脚本 /tmp/productscout_fullstack_2b.py；最终报告与真实页面截图在 /var/folders/_3/394fpbwd2qs2tjk_4y7x_d400000gn/T/productscout-fullstack-2b-e6jt3i5s/。
- **真实浏览器交互**：创建/复用source、observed CSV流量及竞品绑定后达到SAMPLE；estimated文件/人工estimated不通过；人工默认unknown与显式observed；XLSX首sheet失败后切有效sheet、手工映射重预览、0及未知周期；歧义列明确选择；实际原件下载。证据 /tmp/productscout-2b-browser/，脚本 /tmp/productscout_2b_real.py、_xlsx.py、_download.py、_manual.py。
- 决策单打印生成真实2页PDF，PDFKit渲染检查A4边距、去导航、风险/现金/页尾与无裁切；PDF decision-sheet-manual.pdf，渲染 manual-print-page-1.png、manual-print-page-2.png（均在上述浏览器证据目录）。宿主独立查看关键截图及PDF第2页。
- 所有验收均用明确标注的合成资料，浏览器与后端外网禁用，临时服务已停止。此结果证明本地流程和门禁，不证明真实商品需求/报价/费用/合规；SP-API授权和采集器真实在线验收仍独立待办。Astra实际diff复核后确认2B无剩余阻断。下一批继续3A，完整升级目标尚未完成。


### 批次 3A：每天可继续的选品工作（已验收）

- 首页改为读取真实候选的今日队列、具体缺口和最近项目。GET不创建任务、刷新事实或启动网络采集；市场/供应/经济/风险/验货分别归组，显式action_key任务吸收相应缺口，不能只凭标题猜测已有关联。
- 任务创建支持request_id幂等、活跃action_key去重，同request不同内容冲突；完成任务不代表正式证据门禁已满足。旧或不同范围的官方生成任务不混进当前队列。
- WATCH/REJECT不催普通研究，但已采购/上架风险、到期任务和复盘仍提醒。纯负利润阻断定位利润表单；风险定位风险核验。队列点击进入真实工作区、锚点或任务，复盘链接选中对应周期。
- 明确IANA时区，默认Asia/Shanghai，首页采用设备时区并显示。今天按本地日期判断，逾期比较绝对时间；任务新建/编辑要求含时区ISO，可明确清除。日期控件保存本地23:59:59；旧无时区值保留原值并提示确认，不默当UTC、不误报逾期。
- 候选列表选择2–5项进入现有比较页。一次SQLite读视图，缺失ID明确404；不重算费用、不写快照、不调网络。列明当前/情景/过期/旧范围/缺测算、费用来源与核验日、销售包装、原请求数量、预算和假设。0与未知分开，旧范围灰显为历史方案。
- 对齐口径包括US/USD、销售单位、原数量、费用方法、算法及UTC测算日；同一天不同毫秒不构造虚假差异，不要求每商品费用版本hash相同。输入有效不等于候选可打样，风险和人工决定并列保留，无最佳总分排名。
- 机会雷达、细分方向、关键词与竞品工具可保存研究方向或关联已有候选。稳定身份包含工具、方向、关键词、品类及相关商品信息；同方向原子复用，与不同1688商品不因同关键词误合并。笔记保存为INFERRED、不可正式评分，不覆盖市场事实。
- 研究笔记追加须If-Match，重复内容不增修订；冲突保留草稿，核对后手动重试。研究索引随范围变更事务释放，历史笔记保留；备份检查索引身份与候选归属。
- 统一单价、数量、MOQ、月销量和现金的文案为销售单位（一套/一盒等），包装与重量含该销售单位实际包装；只改标签、描述和说明，没有更改金额公式或字段键名。
- 最终后端 **458 passed、1 skipped**，报告 /var/folders/_3/394fpbwd2qs2tjk_4y7x_d400000gn/T/productscout-verify-8lihtwo4/summary.json；当前backend/app与tests逐文件哈希一致。前端生产构建通过，报告 productscout-verify-2qr6ybns/summary.json（同一父目录），当前frontend/src哈希一致。备份CLI **16项通过**。采集器源码未变，沿用2B的312项通过证据。
- 宿主真实HTTP/SQLite/浏览器验收：原5种经济分支，加研究候选；today/compare重复读不写，已上架阻断与到期复盘保留，任务重放/活跃动作去重，关闭任务后市场缺口仍在，研究创建/笔记重放不重复。备份包含6候选、5商品索引、1研究索引、2目录及2日期锚点，恢复新库重启后保持revision和三轴判断。
- 宿主脚本 /tmp/productscout_fullstack_3a.py；最终产物 /var/folders/_3/394fpbwd2qs2tjk_4y7x_d400000gn/T/productscout-fullstack-3a-ovemqnbi/，含today.json/comparison.json/result.json与真实首页、比较、风险深链、决策单截图。已独立查看并验证风险锚点焦点。
- Terra真实浏览器补验：空首页、5候选首页、四类门禁锚点、任务深链、60日复盘选中、截止日修改/清除、旧无时区提示、研究409草稿与幂等，及过期/旧范围/阻断比较。边界仅在隔离SQLite中构造；关键词工具结果是fixture，持久化与页面调用真实后端。
- 前端产物 /tmp/productscout-3a-browser/，脚本 /tmp/productscout_3a_real.py、_extra.py、_final.py；宿主独立查看comparison-five-status、legacy-deadline、research-conflict。后端及浏览器外网禁用，临时服务已停止。Astra实际diff与验收复核通过。
- 3B继续处理LAUNCH历史预测、实际执行和复盘。顶部“执行复盘”步骤不能将已有上架事件等同复盘完成，已纳入3B；完整升级目标仍未完成。


### 批次 3B：执行事实、固定预测与实际复盘（已验收）

- LAUNCH与完整评估快照同事务保存，固定scope、销售单位、IANA时区、登记时间及predicted。后续复盘直接读取不可变launch.predicted，不重新从最新成本或新算法提取。事后补录明确retrospective，不混入事前预测学习。
- 执行记录与复盘request_id幂等，重复不同内容冲突；BLOCKED也允许如实记录已经发生的执行，但系统判断不因此变绿。换源后当前workflow不继承旧上架，旧批次仍可访问。
- 各LAUNCH独立管理30/60/90日历期限，共用schedule投影到候选、提醒接口与今日队列，避免新批次遮蔽旧提醒。顶部执行复盘步骤不再因任意事件或任务完成而变绿。
- 复盘绑定launch_id+horizon；修订必须追加到当前head，原实际值/预测/时间保留。同周期只取最新修订，估算修订不能继承旧实测完成状态。
- 新ActualObservation明确[start,end)带时区观察期、USD、销售包装、来源方法与依据。区间结束不得未来、开始不得早于上架；允许提前观察归档，但不完成未成熟周期。
- 有效同单位observed实际值可完成成熟复盘，独立于是否存在预测；unknown/estimated/空表不能消除正式提醒。没有原预测或事后基线仍可如实归档观察，学习资格另判。
- 实际采购、头程、平台费、收入均值与结算核对净利润均按销售单位录入。平台费仅展示对照，不从用户净利润重复扣除；不凭部分成本拼实际净利润。
- 累计sold_units按实际elapsed秒折算30日销量，标DERIVED；支持DST不同日长。0销量保留0，但每售出单位收入、净利润、利润率和销售相关比率不可定义；其他未填值保持null。
- 纯模型解包DataPoint，独立计算绝对差、相对偏差及百分点差；预测0时相对偏差未知。修复细小比率差先舍入丢失百分点的问题，极端差值超出支持范围不授予学习资格。
- 只有同口径实测成对值提供比较；学习另需前瞻基线及周期成熟，利润指标还需原正式成本有效。回测按horizon与批次当前有效修订统计distinct projects，不靠重复周期/编辑凑样本，不自动调权重或宣称10例可靠。
- UI提供批次选择、固定基线、观察期、实际值与修订载入。切换批次清除旧草稿并带入该批单位；修订载入原actual；409保留草稿并核对后重试。询价、样品和实际结果可记录，放弃理由保留在人工决定中。
- 备份验证LAUNCH→snapshot/scope/time及review→launch.predicted、supersedes链、成熟/observed/prospective/完成资格，不执行新版本算法改历史预测。
- 最终后端 **496 passed、1 skipped**，报告 /var/folders/_3/394fpbwd2qs2tjk_4y7x_d400000gn/T/productscout-verify-rcdwtyb4/summary.json。纯模型 **35项**独立通过，目录 productscout-review-pure-gakbru4g（同一父目录）；备份CLI **21项通过**。
- 前端生产构建通过，报告 /var/folders/_3/394fpbwd2qs2tjk_4y7x_d400000gn/T/productscout-verify-vfe_hpl_/summary.json。当前backend/app、tests及frontend/src逐文件哈希与上述最终快照一致；git diff --check通过。采集器未改，沿用2B的312项证据。
- 宿主真实HTTP/SQLite/浏览器：A→历史及当前两个LAUNCH→后续B，旧批次复盘仍使用A；成熟0销量可完成、事后基线不学习，当前批次提前0销量不完成；估算修订重开提醒，原版保留；换源当前stage为COLLECTED而六个历史期限仍可解析。备份恢复新库重启后reviews、固定预测、三轴及引用保持一致。
- 最终脚本 /tmp/productscout_fullstack_3b.py；产物 /var/folders/_3/394fpbwd2qs2tjk_4y7x_d400000gn/T/productscout-fullstack-3b-2w_lc5x7/，宿主独立查看实际历史预测/实际值/偏差页面。真实前瞻成熟比较的时钟推进与事务回滚在后端隔离回归中验证，没有声称等待真实30天。
- Terra浏览器：/tmp/productscout-3b-browser/ 的early-zero、revision-history、conflict-draft、execution-launch截图；脚本 /tmp/productscout_3b.py、_conflict.py、_execution.py。覆盖批次切换、早期0、原actual修订、launch_id深链、409保留8个销售单位及来源、真实补录上架。Astra独立检查代码与页面，确认无剩余阻断。
- 所有验收为合成资料，外网禁用，临时服务停止。下一步4A负责默认关闭外部调度、持久预算、能力状态与受控采集运行时；4B负责变化记录与证据摘要。真实SP-API授权和在线采集验证仍独立标识，完整目标继续。


### 批次 4A：外部能力与有限采集（已验收）

- 主仓SP-API与1688许可默认off，SP额度0，浏览器打开设置/供应页不再自动探测或启动。移除启动后固定热门词外呼，定时官方刷新只处理明确启用、当前scope/站点/账户匹配且到期的候选。
- SP-API每次认证、业务HTTP和重试都在短SQLite事务中预留UTC日额度；缓存命中不收费，失败/取消不返还，重启不清零。请求40秒上限短于90秒租约，避免占用过期后仍无限执行。
- 配置存在与真实业务验证分开；认证或CDN成功不标业务verified，后续失败显示degraded。缓存与能力验证按加载凭据代际隔离，复用别名不能串账户。
- 1688上游仅控制委派许可并审计，导航页额度以采集器独立SQLite为唯一权威；两份revision/部分保存不假称一个事务。GET本地已知状态不外探测，显式读取采集控制也不启动服务/Chrome。
- 官方请求成功后按候选CAS归档，冲突完整结果保留在integration_attempts的result记录并可只读查看。off/额度不足/unavailable不写空active snapshot或改候选revision；CSV自身仍可保存。
- 采集器启动仅初始化本地存储，不启动浏览器；默认disabled/0页。搜索、搜索提交、详情与店铺共用运行时守卫、导航预算和Throttle，计时来自实际导航回调，不把XHR/资源声称计入页面数。
- 独立限制列表页数、任务全部导航、等待队列和任务尝试次数。失败/超时/取消不退已尝试额度；401/403/429及登录验证进入持久冷却，无自动认证重试，重启不清除冷却。
- 取消等待任务立即释放容量；取消运行任务等待实际业务及数据库写入收尾。修复初次upsert期间取消仍发导航、SQLite预留取消留下运行锁、同数据库第二实例误恢复活跃任务等边界，单实例文件锁保护恢复。
- 同步四类GET监测HTTP断连并取消业务协程、停止下一导航，同时清理监测任务；异步提交返回后正常继续，使用显式取消接口。同步路径也有总时限。
- 页面按实际所有权释放，避免并发补全后完成的页面关闭其他页面；HTTP状态未返回保留null，5xx明确失败，非成功节流只慢不快。
- SearchResponse与历史run提供原captured_at，缓存/重复任务保持日期；旧未知不回退finished_at或现在。原观察日期也已由主仓适配，避免“缓存重用变新数据”。
- 主仓备份增加integration policy、attempt/budget/state/result一致性验证，日用量与预留记录一致；采集器独立库另用SQLite在线backup。两库恢复后预算与原观察时间保持，未伪称selection备份包含整个工作区。
- 统一验证最初503 passed/1 skipped、scraper328、frontend build通过，报告 /var/folders/_3/394fpbwd2qs2tjk_4y7x_d400000gn/T/productscout-verify-kfij1wat/summary.json。随后仅采集器追加两个同步断连回归，最终 **330 passed**，报告 productscout-verify-qusnhovg/summary.json（同一父目录）；主仓/前端无行为变更。备份CLI **23项通过**。
- 宿主双服务真实HTTP：默认两层off、独立revision、主仓off仍阻止委派、唯一导航计数、原capture日期、HTTP未知null、耗尽拒绝新任务、SP失败预留与重启保留；selection及采集库分别复制并恢复新路径后重新启动，原用量1次HTTP/2次导航保持。
- 联测脚本 /tmp/productscout_fullstack_4a.py；证据 /var/folders/_3/394fpbwd2qs2tjk_4y7x_d400000gn/T/productscout-fullstack-4a-_pfwt_ph/result.json。使用明确命名的离线导航/超时回调，**未启动Chrome、无凭据、无真实1688或SP-API HTTP**；只允许两个本地服务互通，外部网络禁用。两服务已停止。
- Terra真实双服务浏览器验证了两份策略独立保存、SP及采集策略409保留草稿与复核重试、离线不启动、无页面自动探测和失败尝试可见；截图 /tmp/productscout-4a-browser/，宿主独立查看scraper-control、scraper-attempt、conflict-real。Astra复核代码、取消边界及UI通过。
- 在本批中核对并停止了仍运行旧调度逻辑的本地8000后端（进程cwd属于本项目），3000旧前端暂留。最终4B后统一构建/启动本地新服务并整体验收；当前不能宣称本地运行版本已全部切换。
- 采集器S3连续在线、S5定位兜底及S6详情HTTP验证仍保持外部待验；本次接线和离线回归不能冒充线上成功。下一批4B继续，整个目标尚未完成。
- 采集器4A已本地提交为 `e14cc7f`。主仓backend/app、tests、frontend/src与kfij1wat、采集器app/tests与qusnhovg逐文件源哈希一致（排除生成的pytest/bytecode缓存）；两仓diff-check通过。


### 批次 4B：变化解释与可追溯摘要（已验收）

- 新增纯函数证据白名单与变化投影；仅使用当前选品范围的活跃需求、竞品绑定、规格匹配报价、计划成本和人工风险记录。同source_generation的历史评估按自身范围/门禁还原，不用当前事实重算旧评估。
- 明确observed_change、plan_change、research_change、not_comparable；零值保留、未知不补数。来源方法、供应商、单位、算法或周期不匹配时不给误导差值。明确月份可比较报告值但不推断趋势；竞品无固定样本身份时不认定市场涨跌。计划始终INFERRED，风险复核属于判断。
- 默认本地证据摘要，无需模型或API；归档当时revision、assessment_id、scope、facts、来源引用和缺口。顶层evidence_summaries不进入评估输入，不导致摘要自我引用或更改系统判断。
- AI模式只允许假设/问题及已发送fact_id引用，严格验证结构、截断/拒绝/未知引用均失败。输入按实际UTF-8最多8192字节、输出上限600 tokens、无自动重试或降级；本地ollama-qwen默认，云gpt-6-luna需明确选择及已有凭据。仅摘要专用映射采用新模型，全站旧模型列表未改。未调用真实模型。
- 摘要AI独立许可默认off/0，最大日20次模型HTTP尝试，不冒充金额预算。SQLite先声明request_id，同一请求跨重复提交/重启固定终态；失败/取消不返还已经尝试额度。长调用CAS冲突保留完整结果，列表和详情只读，刷新后可找回。
- 备份校验candidate_summary_requests与候选摘要/冲突结果双向关系、签名、冻结输入、事实/依据及假设引用；不重跑当前算法重写历史。CLI最终31项通过。
- 主后端524 passed、1 skipped、1 warning与前端生产构建通过：/var/folders/_3/394fpbwd2qs2tjk_4y7x_d400000gn/T/productscout-verify-puj1lmky/summary.json。后端app/tests逐文件对快照一致；前端随后增加刷新找回结果入口，Terra已另完成最新构建，最终统一快照另记。
- 宿主真实HTTP验收：合成需求120→0保留真实差值、GET不增加revision、428/409、摘要固定、请求重放、AI关闭零尝试、变更范围后历史仍在、SQLite备份恢复新路径重启后摘要及幂等终态保持。脚本/tmp/productscout_fullstack_4b.py；最终证据/var/folders/_3/394fpbwd2qs2tjk_4y7x_d400000gn/T/productscout-fullstack-4b-ttyclx89/result.json。仅允许loopback互通，未继承应用凭据，临时服务停止。
- Terra实际隔离浏览器验证证据0、旧范围摘要、AI关闭、显式云选择，以及延迟fake模型期间真实CAS冲突与刷新找回，尝试数保持1；截图/tmp/productscout-4b-browser/。宿主独立查看evidence-real和recovered。fake模型仅为明确的离线回调，不是真实AI/平台验证。Terra13006/13007已停止。
- 本机现有LaunchAgent在主服务停止后重新拉起8000/3000；实测运行4A接口、两provider均off/用量0，不是4B完整版本。最终通过现有服务统一停止、重建、重启并记录新PID与浏览器证据。

- 最终统一快照ks8ebup3通过后端524项、采集330项和前端构建；总指挥随后指出起订量改变的价格不能同条件比较，根代理将MOQ纳入报价价格basis，MOQ本身继续显示条件变化，并加入对应回归。仅后端重新验证，最终 **525 passed、1 skipped、1 warning**，报告/var/folders/_3/394fpbwd2qs2tjk_4y7x_d400000gn/T/productscout-verify-923g8tea/summary.json。前端与采集无后续变化。备份新增同scope引用反例后 **31项通过**，并重新检查已生成4B源库/备份库/恢复库及manifest通过。


### 最终本地交付（2026-11-08 16:52 Asia/Shanghai）

- Astra总指挥终审确认约定范围内无剩余功能阻断。原计划的全部代码批次已实现并验收，当前可以使用手工/文件资料完整推进个人选品；真实经营效果尚待使用真实候选积累，不承诺销量或利润。
- 最终登录验收发现旧登录成功跳转仍去/dashboard历史统计面板；Terra将已有会话、普通登录、注册后登录三处统一到个人首页/。根代理还补齐“时效重评产生新assessment_id但没有新快照”的成本引用：仅从相同范围（含generation）且完整cost相等的既有快照取真实出处，仍使用当前评估/缺口，计划保持INFERRED。不同成本/范围反例通过。
- 最终相关验证：backend **525 passed、1 skipped、1 warning**，frontend build通过；报告/var/folders/_3/394fpbwd2qs2tjk_4y7x_d400000gn/T/productscout-verify-fczic7u9/summary.json。采集器最终 **330 passed**（ks8ebup3，之后源码未变）；备份CLI **31 passed**。跳过项为需要外部条件的BigQuery脚本，未调用外部付费服务；依赖复用现有虚拟环境/node_modules，不冒充全新机器安装验收。
- 实际selection数据库切换前为0文档，先用SQLite backup保存到/Users/will/ProductScout/upgrade-backups/20261108-4f22dc5/selection-before.sqlite3并生成校验清单。没有重写或删除个人资料。
- 核对现有LaunchAgent确实运行本项目run.sh后，bootout既有服务、确认端口释放、在真实frontend目录执行npm run build、bootstrap原plist。最终运行代码 **3ee00e3db3f20e71d3f97e34977af5376ac469bb**；主守护PID26681，后端8000 PID26704，前端3000 PID26732；均仅监听127.0.0.1，8002采集服务未启动。登录自启保持已加载。
- **真实日常端口浏览器验收**：已有本地账号实际登录后进入“今天的选品工作”，真实空队列可见；通过页面从1688链接建立明确合成候选，核对2件/套，手工保存搜索量0，生成不调用模型的证据摘要，记录WATCH理由；刷新后0、包装、冻结摘要均保留，系统仍INSUFFICIENT_DATA。真实决策单可打开并打印PDF，页面0个pageerror。
- 三项运行许可amazon_sp、scraper_1688、candidate_summary_ai均默认off；SP/摘要HTTP已用0，1688没有导航任务。浏览器拦截外部请求，实际没有外部请求目标；没有使用真实SP授权、真实平台导航或真实模型响应。设置页面读取没有启动采集器。
- 验收后只清理本次精确创建的合成candidate及其所属source index/summary request记录，清理前验证专用名称，其他行不匹配不处理；文档键集合恢复验收前状态，selection文档数为0。合成材料另保存在验收目录，不混入正式候选。
- 实际验收脚本/tmp/productscout_live_acceptance.py；持久证据/Users/will/ProductScout/upgrade-backups/20261108-4f22dc5/local-acceptance.json，同目录有live-dashboard.png、live-candidate.png、live-settings.png、live-decision-sheet.pdf及明确标注合成的项目归档。宿主独立查看最终首页真实空态、候选摘要与默认关闭设置截图。
- README、个人使用指南、架构入口、升级规划状态和本台账已同步。源码改动和文档均在本地codex/productivity-upgrade-20261108分支提交，未推送远端。
- 外部待验仍明确保留：SP-API授权/实际角色与响应、采集器真实会话连续在线/定位兜底/详情HTTP、真实模型请求。它们不阻塞已交付的手工/文件流程；当前不将离线回归、合成案例或本地联测表述为上述线上能力已验证。


### 1688启动与慢任务故障修复（2026-11-08）

- 用户实际截图显示许可关闭、服务未启动，点击旧“启动爬虫”后泛化报错。复现得到INTEGRATION_DISABLED；8002和9222无监听。根因是升级后分离了HTTP服务、浏览器和运行许可，但旧按钮/脚本仍按原流程处理：许可拒绝被误报启动失败，browser_ready=false被当HTTP未就绪，固定Chrome未先准备，默认Web重启还会停止独立8002。
- 主仓修复提交9b012d6：新增显式service-only POST /api/v1/supply-chain/scraper-service/start，不受采集许可前置限制、不打开Chrome/不改策略；冷启锁内二次探测防重复进程。显式浏览器准备先核两层许可/额度/冷却，冷启固定Chrome空白会话后attach。顶层success/error/message和连接状态一致，政策拒绝不再假报服务离线；页面显示具体原因和直达配置入口。
- run.sh仅用HTTP健康判断采集服务启动，允许browser_ready=false；--with-scraper不先启动Chrome。默认Web启动、TERM、monitor和LaunchAgent维护只处理Web及其自有子进程，保留独立或复用的采集服务；显式--stop仍可全停。
- 采集器修复提交2a70b10：CDP连接10秒上限、整体初始化15秒上限，失败/取消清除半连接，明确重试可恢复。取消回归和新旧Playwright兼容参数均覆盖。
- 实际首次在线验证启动已恢复，并获得40条真实商品；同时暴露UI固定45轮约67秒提前结束，而后台含详情补充约92秒才成功。提交473198c将等待改为180秒实际时间窗口，窗口结束保留后台任务，继续按钮只GET原task；cancelled/interrupted正常收尾，迟到响应不覆盖新状态，历史查看不改变当前取消目标。没有通过再次提交任务来“重试等结果”，并移除使用模拟数据判断的遗留文案。
- 验证：后端539 passed/1 skipped（3ipqp18t/summary.json），采集器332 passed（_yyq6zoq/summary.json），shell生命周期10项通过；最终frontend构建通过（z9ygqpml/summary.json）。上述目录父路径为/var/folders/_3/394fpbwd2qs2tjk_4y7x_d400000gn/T/productscout-verify-。既有后端跳过项仍是外部BigQuery脚本。
- 浏览器回归使用加速时钟与冻结响应：第60次、96秒才成功仍显示40条；180秒暂停后只GET原任务，提交始终1次；取消、中断与停止等待后迟到回包均通过。脚本/tmp/productscout_poll_ui.py、productscout_poll_terminal.py、productscout_poll_stale.py，截图/tmp/productscout-poll-ui/。这些为离线回归，不冒充第二次平台采集。
- **实际日常端口验收**：真实登录后，从两许可off、8002/9222全停状态点击服务启动，8002健康、Chrome仍关闭、额度仍0。依据用户恢复功能请求，仅本机1688两许可启用、日导航50，保留列表3/任务12/有界重试；SP/AI仍关闭，代码新安装默认仍off/0。
- 点击“准备采集浏览器”成功冷启固定Chrome并attach。随后从页面搜索保温杯，真实task crawl_1794129015396_91b877cf65_664ed633成功，返回40条、本次使用7次导航、剩余43。观察时间保留2026-11-08T09:11:47.123561+00:00。MOQ和供应商年限缺失使资料质量门禁未通过；保留low_quality及警告，未放宽正式推荐资格，40是本次条数而不是平台总量。
- 修正轮询后使用原成功任务做实际页面展示，复用不重新采集；最终实屏显示40条和具体供应商，页面无运行错误。原先误超时截图另存search-before-poll-fix.png，最终图search-real.png/search-results-real.png，不混用。
- 实际bootout/重建/bootstrap Web后，8002仍为原PID35666、Chrome9222仍为原PID35687，browser_ready=true、导航仍7次；证明重启Web不再关掉独立采集器，也未清零预算。
- 持久验收目录：/Users/will/ProductScout/upgrade-backups/20261108-scraper-repair/，包含修改前后两数据库SQLite backup、online-result.json、display-result.json、web-restart-result.json及截图。脚本/tmp/productscout_scraper_live.py及productscout_scraper_display.py；未删除已有历史记录。现有主流程仍支持手工/文件，不依赖1688在线状态。
