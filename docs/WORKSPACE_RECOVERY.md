# 完整应用数据备份与隔离恢复

`scripts/workspace_backup.py` 用于保管个人工作台的数据、账户和私有配置，并恢复到一个全新的目录。它不会导入应用、读取 `.env`、修改源数据库、重置密钥或覆盖现有恢复目录。备份包包含敏感配置，**未加密**；包目录为0700，文件为0600，应保存在使用者控制的位置，不提交Git。

## 范围与实际路径

| 资产 | 默认源路径（相对主仓根） | 处理 |
| --- | --- | --- |
| 候选、费用、评估、运行账本和持久jobs | `backend/data/selection.sqlite3` | SQLite在线备份，校验内部引用、冻结输入及job请求索引 |
| 账户和密码哈希、token version | `backend/product_scout.db` | SQLite在线备份，完整性、外键、表结构与数量校验 |
| 官方API组件缓存 | `data/amazon_official_cache.db` | SQLite在线备份，保留内容及观察／过期时间 |
| 所有provider私有配置 | `backend/data/private/api_keys.json` | 原字节复制，不输出内容、不拼接环境凭据 |
| 持久JWT签名秘密 | `backend/data/private/jwt_secret` | 原字节复制，保留既有令牌验证所需秘密 |
| 上传原件、附件、EvidenceHub与其他应用数据 | `data/`、`backend/data/` | 原件原字节；其中其他SQLite文件也使用在线备份 |

注意：市场报告、OE原件及官方缓存的默认位置是**主仓根 `data/`**，不是 `backend/data/`。选品数据库和新私有配置才在后者。

工具同时包含`amazon_refresh_jobs`与`amazon_refresh_job_requests`，校验任务与候选、结果与已绑定快照、幂等键及请求签名。不启动或重新执行任务，不用新算法重算历史评估。恢复后运行中的任务应由应用正常标为中断；不会因恢复而获得新的每日额度。

只有selection和账户数据库必须存在。官方缓存、私有配置或JWT文件尚未初始化时，清单明确记录`absent_roles`，恢复仍保持缺失，不制造空缓存或新秘密。私有文件缺失也可能意味着配置来自环境：工具不会读取`.env`来猜测，必须另外按原部署方式提供外部配置；这种备份不能承诺原JWT会话继续有效或环境密钥已被保管。

应用源码、依赖、未声明的外部数据目录、1688独立采集器数据库及浏览器登录资料不在默认包内。可用`--asset-root`明确加入额外的数据目录；独立浏览器会话仍应按浏览器自身方式保管。检测到库中原件引用未包含在包内时，工具明确失败，不把缺失文件伪装成完整备份。

## 创建与验证

在主仓根执行，输出必须是一个不存在的目录，并位于被收集的数据目录之外：

```bash
python3 scripts/workspace_backup.py create \
  --repo-root /Users/will/ProductScout/product-scout \
  --output /Users/will/ProductScout/upgrade-backups/workspace-backup-EXAMPLE

python3 scripts/workspace_backup.py verify \
  --backup /Users/will/ProductScout/upgrade-backups/workspace-backup-EXAMPLE
```

如运行配置使用其他路径，显式传入`--selection-db`、`--auth-db`、`--official-cache`、`--credentials`、`--jwt-secret`或可重复的`--asset-root`。不要把整个用户目录当成附件目录。

SQLite备份包含已提交的WAL内容，目标副本转换为不依赖WAL的独立文件。收集期间保留源数据库连接，检查`data_version`，并核对源文件清单和前后哈希；如果检测到数据库、凭据或原件发生变化，整个备份失败并删除未完成输出。先暂停新的写入再重试，工具不会自行停止用户服务。该机制不是跨数据库写事务，不声称多库拥有天然的原子提交。

清单记录每个文件的相对位置、原位置、哈希、大小、角色和数据库结构；原件引用另行核对。没有打包的环境配置会明确缺失。验证拒绝文件损坏、目录穿越、符号链接、缺少必要角色、断裂引用和不私密的包权限。

## 恢复到隔离目录

```bash
python3 scripts/workspace_backup.py restore \
  --backup /Users/will/ProductScout/upgrade-backups/workspace-backup-EXAMPLE \
  --destination /private/tmp/productscout-recovery-EXAMPLE
```

恢复只写入不存在的新目录；已有目标立即拒绝。不要将此命令指向正在使用的应用目录。恢复后所有原件和数据库内容保持原字节，**不递归替换冻结快照里的绝对路径**。

输出包含选品数据库、账户数据库、私有配置和JWT的环境路径，以及`PRODUCTSCOUT_RESTORE_MANIFEST`。将同一提交的应用代码和依赖另外准备到恢复目录后再启动验证，可使其他`data/`默认路径也指向恢复副本。不要只设置一个数据库路径就让其余服务继续读取原工作区。

恢复回执`.productscout-restore.json`绑定原备份清单的哈希。原件下载通过`resolve_archive_path`核对原路径映射、允许的归档目录及副本哈希，优先使用恢复副本，即使旧工作区已不存在也可读取；凭据、JWT及数据库不能通过此原件下载映射返回。市场原件和OE原件接口还会核对各自记录中的原件哈希。

恢复输出同时设置`PRODUCTSCOUT_DISABLE_EXTERNAL_CALLS=1`：受runtime控制的集成会在预占额度前拒绝，自动worker／调度不会启动，原queued任务、enabled、预算和定时策略保持原样。另输出`ENABLE_EXTERNAL_MARKET_SIGNALS=false`与`GOOGLE_PATENTS_BIGQUERY_ENABLED=false`。

这不是任意第三方HTTP的通用防火墙，不能保证未接runtime的旧工具也全部被拦截。隔离验证另行禁用网络；浏览器复原只读取已归档候选和原件，不操作旧独立搜索。正式切换由使用者明确执行，再按需要解除会话级禁止，并先核对owner登录、候选revision、历史决定、jobs、账本、缓存和原件下载，不能为了验收偷偷清账。

## 已有自动验收

```bash
python3 -B -m unittest discover -s scripts/tests -p 'test_*backup.py' -v
python3 -B -m unittest discover -s scripts/tests -p 'test_workspace_recovery_http.py' -v
```

第一组覆盖原有selection-only备份与完整包、WAL、账户内容、凭据/JWT原样保留、明确缺失、job索引和绑定原件、并发源变动、损坏、权限、路径与禁止覆盖。第二组复制当前应用代码到临时目录，创建合成owner和两类真实格式原件，执行完整备份／恢复后删除旧原件，以新进程从恢复目录启动实际ASGI路由，验证旧JWT及重新登录、官方缓存、市场原件200、OE原件200、匿名401。整个验收禁止网络，不使用用户凭据和业务数据库。

原有`workbench_backup.py`仍可用于单独选品数据库备份，其范围没有被重新命名为完整工作区备份。

## 1.3.45 历史测试记录隔离

备份工具会读取同一代码版本中的 backend/app/core/research_budget.py。请使用完整源码运行。机会内已经验证的需求记录由本地台账提供，外部证据仍须能在归档中找到。

历史测试库出现缺失归属的机会请求时，先保护原始一致快照，查证旧库，再在隔离副本运行 `python3 scripts/quarantine_test_requests.py <选品库路径>`。默认只读，返回数量、涉及机会数和指纹。仅对确认属于测试、无法恢复归属的整批记录，在副本上用 `--apply-test-inventory <本次指纹>` 演练。指纹变化会中止。原请求只改变命名空间，正文、ID、版本和时间不变，另存逐条摘要。没有声明的新异常仍会阻止备份。禁止把该脚本作为自动跳过校验的发布步骤。

完整恢复应逐项验证账户登录、机会和候选、正式与测试导出边界、加密报表原件解密及内容哈希。登录测试只对隔离副本使用临时测试凭据。保留恢复耗时、清单及核验结果，含凭据的备份目录应保持私有。
