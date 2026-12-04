# 本地选品数据库、并发修改与恢复

## 数据位置

选品工作台使用 SQLite，默认路径为 `backend/data/selection.sqlite3`，可通过 `SELECTION_DB_PATH` 指定其他路径。`documents` 表按以下命名空间保存资料：

| 命名空间 | 内容 |
|---|---|
| `candidates` | 候选聚合及其评估、任务、决定 |
| `fee_versions` | 不可变费用版本及启用状态 |
| `candidate_source_index` | 站点、1688商品、规格与销售单位到候选的唯一索引 |
| `candidate_research_index` | 来源工具与稳定研究方向身份到候选的唯一索引 |
| `market_imports` | 具名市场报告、来源方法声明、解析结果和原件引用 |
| `market_import_contents` | 相同文件、范围及字段映射的首次数据截止日期 |
| `integration_policies` | 外部调用许可、UTC日额度和明确的候选调度范围 |
| `integration_attempts` | 尝试、日用量、能力状态及因版本冲突未绑定的完整结果 |
| `candidate_summary_requests` | 摘要幂等请求、冻结输入、终态及并发冲突保留结果 |
| `amazon_refresh_jobs` | 官方刷新任务、逐组件结果、取消／中断／绑定状态 |
| `amazon_refresh_job_requests` | 官方刷新幂等请求、冻结输入及对应任务 |
| `market_opportunities` | 美国市场机会、参考 ASIN、不可变方案、供货匹配／报价、需求及研究原件 |
| `market_opportunity_requests` | 机会创建与追加资料的幂等索引 |
| `opportunity_research_jobs` | 有界官方研究任务、逐组件结果和绑定状态 |
| `opportunity_research_requests` | 原研究请求、签名及活跃任务别名 |
| `opportunity_research_cache` | 账户与凭据范围内的观察缓存、分操作能力记录 |
| `opportunity_candidate_requests` | 方案转候选的请求、冻结选择与双向转换索引 |


候选的报价、任务、执行记录、评估快照及人工决定在同一候选文档内事务保存。数据库行持有唯一 ID 和递增 revision，响应中的 project_id/revision/时间来自该行，不是可由前端写入的评估事实。

最初升级阶段采用新数据库初始化；当前已存在用户账户、配置和真实采集记录，不能再据早期“无个人数据”假设重置。旧开发 JSON 文件不再作为候选或费用的写入事实源，不自动导入或推断其可信性。旧文件本身不会被启动过程删除。

市场报告原件默认保存在主仓根 `data/market_imports/`，可通过 `MARKET_IMPORT_ARCHIVE_DIR` 指定目录。原件按SHA-256命名；目录记录不会因重复上传刷新数据日期。修改来源说明/观察方法会形成新的不可变声明版本，候选需要显式重新绑定才采用；重新声明不能把同一原件变成更新的市场观察。

完整应用数据（含账户、官方缓存、私有凭据/JWT及原件）使用新的[完整备份与隔离恢复流程](WORKSPACE_RECOVERY.md)。下面保留的`workbench_backup.py`命令仍仅针对selection数据库，不能替代完整流程。

## 冲突处理

读取候选会返回 `revision`。修改已有候选时，HTTP 请求必须携带 `If-Match` 指向所编辑的修订，例如 `If-Match: "3"`。创建候选不需要已有 revision。

- 缺少修订条件返回 428。
- 已被另一请求修改则返回 409，并携带当前修订；不会自动重放请求覆盖新记录。
- 分析、导入等包含异步外部步骤的操作，在真正写入事务中再次比较版本。
- 页面发生冲突时保留输入，加载最新候选事实并要求重新核对；用户再次提交才产生新修改。

SQLite 事务同时保存业务事件、系统评估快照、人工决定及其对应快照引用。任一步失败回滚整个变更。费用版本内容不可通过复用版本 ID 覆盖，启用一个版本和取消其他版本的启用状态在同一事务内完成。

## 数据库备份

在主仓目录执行：

```bash
python3 scripts/workbench_backup.py create \
  --source backend/data/selection.sqlite3 \
  --output /tmp/productscout-selection-backup.sqlite3

python3 scripts/workbench_backup.py verify \
  --backup /tmp/productscout-selection-backup.sqlite3
```

工具使用 SQLite 在线备份接口，包含 WAL 中已提交的数据。不要用只复制运行中 `.sqlite3` 主文件的方法替代。

输出是独立数据库文件及同名 `.manifest.json`：记录校验和、数据库版本、结构摘要、记录数量、人工决定对完整评估快照的引用检查。同时核验1688索引的候选归属、市场报告的内容日期索引、候选绑定与原报告的范围/来源/时间一致性。源数据库不存在、数据库损坏、版本不受支持或内部引用断裂时明确失败，不创建一个看似成功的空库备份。

**范围仅为选品数据库。** 原始 CSV/XLSX 报告、EvidenceHub 账本、账户数据库和外部 API 缓存不在这个备份内。清单记录库内发现的原件路径/证据引用，并报告可识别原件当前存在或缺失；证据 ID 本身不等于外部账本已经打包。这不能称作完整工作区备份。

具名报告目录、内容日期索引和候选报告绑定均已包含在数据库中，不会被误报为外部EvidenceHub引用；它们指向的CSV/XLSX文件仍须另行保管。恢复到不同电脑或目录时，将原件复制到配置的 `MARKET_IMPORT_ARCHIVE_DIR`，原件下载会核对文件哈希。原件缺失或损坏可重新上传完全相同的文件修复，不会改变旧报告日期。

研究方向索引与候选中的规范化research_identity一并校验，研究笔记也是候选文档内的数据。相同方向复用已有候选；修改商品或研究范围导致索引释放时，历史笔记仍保留。

上架批次、当时评估快照、固定预测和复盘修订也在候选文档内。备份检查LAUNCH→快照→历史商品范围/销售单位/登记时间、review→LAUNCH固定预测，以及同批次同周期的追加修订链。还会核对日历成熟时间、实测来源和完成/学习资格；不重新运行新版本预测算法来替换历史值。没有固定关联的早期开发记录只保留历史，不推断为可回测批次。

外部调用账本中的日用量必须与实际预留尝试一致，状态引用必须指向同一来源的真实尝试；恢复不能丢掉失败/中断尝试而重新获得额度。版本冲突保留的完整结果也包含在selection备份内。

候选的证据摘要保存在顶层evidence_summaries，冻结生成时revision、范围、评估ID、事实及引用。摘要请求账本与成功归档或冲突结果一起校验；事实ID、报告/报价/核验/快照引用、AI假设引用和幂等签名必须完整。验证不重新运行当前摘要或预测算法来改写旧结果。恢复后同一请求仍返回已有终态，不因重启重新调用模型。

1688采集器的导航额度、冷却、任务和商品快照位于独立的S1688_CRAWL_DB_PATH数据库，**不在selection备份内**。应另用SQLite在线backup保管该库，不能只复制WAL运行中的主文件；详细边界见采集器docs/RUNTIME_CONTROL.md。已完成两库独立复制、恢复到新路径并重启的隔离验证。

## 恢复到独立副本

```bash
python3 scripts/workbench_backup.py restore \
  --backup /tmp/productscout-selection-backup.sqlite3 \
  --destination /tmp/productscout-selection-restored.sqlite3
```

恢复会验证清单和数据库完整性，只写入一个不存在的新目标，不覆盖当前运行库。恢复得到的数据库内容与备份一致；后续应用打开该副本会恢复运行所需的 WAL 模式，因此打开后的文件字节不必继续与只读备份完全相同。

实际切换时，停止当前本地应用，在启动环境中将 `SELECTION_DB_PATH` 指向已验证副本，再重新启动；随后核对候选数量、revision、决定及其历史快照。原始报告和其他库外证据仍须保留在原位置，或另行恢复并核验引用。单独恢复数据库不会重建这些文件。

## 自动验收

```bash
python3 scripts/verify_local.py --suite backend
python3 -m unittest discover -s scripts/tests -v
```

验收覆盖同修订冲突、不同候选互不覆盖、事务中途异常回滚、完整决定快照关联、费用版本原子激活、WAL 备份、恢复副本一致性、损坏/缺失源文件和库外原件边界。实际测试结果以当次实施台账和验证输出为准。

## 1.3 机会研究与转换恢复

机会和候选转换在同一 SQLite 事务中提交。备份验证机会／引用／不可变版本／报价／候选来源的双向关系，并复算请求、研究原件、缓存身份与执行输入的哈希；复用活跃任务的别名仍须指向同一冻结范围和原修订。未知或断裂的引用阻止备份，不能靠重新查询 Amazon 修补原件。

恢复副本默认携带 `PRODUCTSCOUT_DISABLE_EXTERNAL_CALLS=1`：不会启动新旧 Amazon 任务，也不会靠重放恢复额度。运行中任务的已观察结果保留；绑定阶段中断保留最终原件字节，显式核对后可恢复归档。原报价与时间不刷新，费用估算仍保持估算身份。

Seller ID 作为账户元数据与三项 Amazon 凭据采用相同权威来源。文件配置可在设置中单独保存 Seller ID；环境配置使用 `SP_API_SELLER_ID`，不能由一个不完整文件覆盖环境凭据。该标识不是 LWA Client ID，也不代替应用和卖家授权。
