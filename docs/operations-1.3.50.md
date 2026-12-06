# 1.3.50　双版本发布与故障处理

## 当前结构

本机 Test 工作区使用 LaunchAgent 管理。控制目录为 `/Users/will/ProductScout/.rolling`，权限 0700。Nginx 只监听 127.0.0.1 的 3000 和 8000，蓝组为 13001 / 18001，绿组为 13002 / 18002。应用前端、API 和后台调度分开运行。后台进程使用独占文件锁，切换时等待当前 Amazon 采集和云端任务完成，报表工作线程在退出前完成当前处理。进程启动、退出和后台轮询可能造成短暂排队。两组共用同一测试数据库。

本机 1.3.49 为蓝组，1.3.50 为绿组。以后按 active 和 deployment.json 读取现状。用启动服务对应的 Python 运行脚本。保留 .rolling、两个版本的 source、共享 1.3.45 runtime、工作库、凭据和 Redis 服务。存活版本目录内的旧单进程启动脚本不能直接运行。

## 发布

1. 先备份并在独立目录恢复验证。只允许兼容两个版本的数据库升级。删列、覆盖性转换或无法兼容的任务格式需要另做迁移。准备全新独立 source 目录，安装锁定依赖并构建前端。backend/data、backend/.env 和 data 需要与当前路径指向相同目标。复制或链接兼容的服务依赖，检查独立 1688 目录位置。
2. 导出下列变量。先检查两组、当前入口及工作进程心跳。确认备用位已退出旧回滚保留期，再用 stage 替换备用位。禁止直接覆盖运行目录。stage 替换失败会尝试恢复原备用配置，主流量保持原路。

```bash
export SCOUT_CONTROL=/Users/will/ProductScout/.rolling
P=/Users/will/ProductScout/.release-backups/1.3.45-cHNErHHY/runtime/bin/python
"$P" "$SCOUT_CONTROL/rolling.py" check
cat "$SCOUT_CONTROL/worker.json"
"$P" "$SCOUT_CONTROL/rolling_stage.py" "$NEW_SOURCE"
```

3. 检查备用实例的健康、版本、工作区、登录保护和构建编号。运行下列切换命令，SLOT 为 stage 输出的 blue 或 green。检查 events.jsonl、active 和 worker.json，确认入口与后台版本一致。验收旧静态文件、已登录会话、当前版本以及业务写入幂等性。新版本验收通过后才可推送并清除缓存和临时副本。

```bash
"$P" "$SCOUT_CONTROL/rolling.py" activate "$SLOT"
"$P" "$SCOUT_CONTROL/rolling.py" check
"$P" scripts/observe_local.py --seconds 120 --interval 2
```

## 回退及限制

- 切换前连续三次直接检查。切换后要求连续三次入口及目标实例检查通过。失败时回装原配置。发布进程被中断，守护服务发现 transition 后恢复前一版本。
- 使用期间连续三次发现主实例异常时，守护进程再次检查异常并验证备用实例。备用也异常则保持现状，检查数据库、磁盘、凭据和服务日志。主动回退使用同一 activate 命令，目标为上一健康版本。恢复后不会擅自再次升级。
- GET 和 HEAD 在连接异常等情形下可切至备用。写操作只发送至目标实例。出现网络异常、502 或超时，先读取业务记录，再使用相同请求编号及最新修订号核对重试。不要用新编号重复操作。代码回退不会撤销已提交业务数据。
- 守护服务检查的是 Web 与 API。后台调度由 launchd 独立拉起，用 worker.json 的时间与进程号确认运行。如果心跳停止，应查看 jobs.err 及运行任务，先排除数据库锁与存储异常，再决定是否回退。Nginx 单机故障、断电、共享数据库故障、长连接超过退出期限不在无中断保障范围。
- 查看已加载服务可用 `launchctl print gui/$(id -u)/com.productscout.gateway`，其余后缀为 guard、jobs、blue.api、blue.web、green.api、green.web。维护停机先停止 guard，再依次卸载 gateway、jobs 和各组服务。开机先加载各组，再加载 gateway、jobs、guard。仅在完全退役双版本入口后恢复旧版自启配置。旧 launcher 按端口结束进程，不能与网关并用。
- 初次部署到另一测试机时，显式指定 SCOUT_CONTROL。rolling_install.py --legacy 原自启配置 --blue 蓝组源目录 --green 绿组源目录 生成私有配置。先将各组 plist 安装到登录用户的 Library/LaunchAgents 并 bootstrap，执行 rolling.py prepare，确认旧任务空闲后卸载原自启服务并退出原端口，再安装 gateway、jobs、guard。首次端口迁移需要独立安排维护窗口。主机灾备仍待验证。
