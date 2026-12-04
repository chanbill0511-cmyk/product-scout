# Amazon SP-API 设置复核

日期：2026-11-09（Asia/Shanghai）。用户已填写三项凭证，但设置页显示“登录验证失败／LWA 认证未完成”。

## 结论与实际证据

已确认本次直接原因是本地调用策略，不是 Amazon 对凭证的拒绝。复现时 `amazon_sp` 为 `enabled=false`、`daily_limit=0`、`scheduled_enabled=false`、当日已用 0、无尝试记录。原测试接口返回 `INTEGRATION_DISABLED`，但页面统一显示认证失败。

随后在严格限制一次请求的临时额度下，通过项目原有运行控制和测试接口做真实 LWA 验证。北京时间 16:47，Amazon 返回 HTTP 200，测试 `valid=true`、`authenticated=true`，预算增加 1 次，操作为 `lwa_auth`。测试后恢复原来的关闭／额度 0／定时关闭策略，保留已用 1 的账本；没有请求业务接口。

三项字段名与保存、加载路径一致；本机字段均有值，格式符合常见 LWA 格式且无前后或内部空白。实际换取令牌成功证明本次凭证组合可用。没有更换、重写或输出密钥，文件内容哈希前后一致。凭证文件是用户已有未提交改动，不纳入修复提交。

脱敏证据：[lwa-live-review.json](/Users/will/ProductScout/upgrade-backups/20261109-sp-api-review/lwa-live-review.json)。其中只保存状态、尝试账本与文件哈希，不包含凭证或访问令牌。

## 官方协议对照

客户端使用 `POST https://api.amazon.com/auth/o2/token`，表单提交 `grant_type=refresh_token`、`client_id`、`client_secret`、`refresh_token`，与 [Amazon 官方连接说明](https://developer-docs.amazon/sp-api/docs/connecting-to-the-selling-partner-api) 一致。

Refresh Token 必须属于相应客户端；不能使用另一应用取得的令牌，参见 [LWA Refresh Tokens](https://developer.amazon.com/docs/login-with-amazon/refresh-token.html)。本次真实认证通过，无需因原页面误报重新生成凭证。

## 修复范围

- 测试结果区分本地阻止、明确认证拒绝、请求未完成及成功，显示安全状态码与下一步操作。
- 只读取允许列表中的 OAuth 错误类别，不透传 Amazon 原始正文、错误描述、请求表单或异常字符串。
- 缓存令牌命中明确标注，不冒充本次新请求；本地关闭仍会阻止测试，缓存不绕过策略。
- 角色诊断的认证阶段复用同一结果语义。请求失败不能推断用户未授权。
- 新提交字段去除首尾空白，空字段保留旧值；保存或删除后清除旧测试与角色诊断，并阻止迟到响应恢复旧状态。

## 验证与边界

真实 LWA 验证已通过。修复代码提交 `03451eb`，分支 `codex/sp-api-settings-review-20261109`；后续只补文档，不改变运行代码。

- 完整后端隔离回归：588 passed / 1 skipped，报告 `productscout-verify-vppkpl68`；跳过的是原有真实 BigQuery 云连接脚本。实际源码与通过测试的快照一致。
- 前端生产构建、类型及 lint 检查通过。隔离界面覆盖四种结果、缓存说明、角色请求网络错误、保存／删除清除旧状态、HTTP 429 额度错误。
- 实际本地服务已更新。真实登录后点击测试，返回 `outcome=blocked`、`stage=local_policy`、`tested=false`、`error=INTEGRATION_DISABLED`；页面显示“未执行测试”，运行设置入口可定位到正确卡片，无页面错误。
- 页面复查新增 Amazon 请求为 0，当日账本仍只有本次已成功的 1 次认证，调用与定时配置保持关闭，凭证文件哈希不变。

页面与 API 证据：[ui-acceptance.json](/Users/will/ProductScout/upgrade-backups/20261109-sp-api-review/ui-acceptance.json)、[修复后的页面截图](/Users/will/ProductScout/upgrade-backups/20261109-sp-api-review/settings-blocked-corrected.png)。没有把隔离模拟响应当成真实 Amazon 成功证据。

LWA 成功不代表 Selling Partner Insights、Customer Feedback 或全部 SP-API 业务权限已经通过。本次没有选择 ASIN／Browse Node，也没有发起角色或业务数据测试。访问令牌仅在服务内存中缓存，重启后会重新认证；已有真实尝试账本继续保留。

正式手工使用前，在设置页“外部运行控制 → Amazon SP-API”启用调用并设置适当正数日额度后保存。日额度包含令牌刷新，必须高于当日已用次数；定时刷新保持关闭即可手工使用。

## 17:10 追加复核：美国站 ASIN B004RCP534

用户进一步确认这是自己卖家账号下创建的自用应用。此时用户已自行启用外部调用，设置日额度 500、定时关闭，策略版本 3；本轮保持该配置，没有恢复为先前的关闭状态。

新截图含两层历史状态：旧的 `INTEGRATION_DISABLED` 文案仍显示，最新真实尝试则是 16:59 发起 LWA、30 秒后 TIMEOUT。前端默认 20 秒停止等待，早于后端认证结束，因此只显示“诊断请求未完成”，不能据此判断凭据错误。

初始只读复测耗时 2.56 秒，LWA HTTP 200，而 Customer Feedback HTTP 403。对照 [Amazon 官方 OpenAPI](https://raw.githubusercontent.com/amzn/selling-partner-api-models/main/models/customer-feedback-api-model/customerFeedback_2024-06-01.json) 发现商品评价主题请求缺少必填 `sortBy`，已在诊断与正式采集两处补 `MENTIONS`。

最终修复代码 `334ddeb` 同时收紧显式角色诊断：一次业务请求、不自动重试429、总时限75秒覆盖认证／锁等待／业务请求；前端普通测试等待50秒、角色诊断90秒，按钮互斥，修改站点／ASIN／Browse Node 清除旧结论并拒绝迟到旧响应。参数、对象、限流、服务和网络错误分开解释，保留已经完成的 LWA 认证事实，不透传第三方原始错误正文。

更新本地服务后，在真实页面重新验证同一对象，结果：

| 检查 | 实际结果 |
| --- | --- |
| LWA | 新认证请求成功，非缓存，1.32秒 |
| 站点 | US / ATVPDKIKX0DER，北美生产端点 |
| Customer Feedback | 补齐sortBy后仍HTTP403，1.21秒 |
| 安全分类 | `SP_API_ACCESS_DENIED`，`authenticated=true`，业务权限未验证 |
| Amazon Request ID | `c79ba703-ea7a-4267-b5de-a937f978f9da` |
| 页面错误 | 0；同屏明确显示“登录验证通过”与“业务访问被拒绝” |

本轮前后两次复测各2次请求，日账本从2到6，剩余494；用户配置与凭证文件均保持不变。证据：[初始响应](/Users/will/ProductScout/upgrade-backups/20261109-sp-api-role-review/role-live-initial.json)、[最终真实页面与API验收](/Users/will/ProductScout/upgrade-backups/20261109-sp-api-role-review/role-final-ui.json)、[页面截图](/Users/will/ProductScout/upgrade-backups/20261109-sp-api-role-review/actual-lwa-and-role-result.png)。

最新完整后端隔离回归600 passed / 1 skipped，报告 `productscout-verify-zh3wo4l7`；部署目录前端生产构建通过。定向测试覆盖两处必填参数、单次429、三个阶段超时取消后没有后续请求及账本不残留running。前端21秒延迟的模拟响应验证不再被旧20秒阈值截断；该模拟不计作真实Amazon成功。

结论是凭证组合可用于LWA认证，但当前账户／应用对这个Customer Feedback请求未获准访问。403本身不能证明具体缺少哪项角色，也不能验证此ASIN是否是该站点适用的child ASIN。

自用卖家应用下一步核对：开发者资料已获批 Selling Partner Insights，且同一个应用的角色中已选择它；若补充或变更角色，通过对应卖家主账号对该应用重新自授权并更新Refresh Token。Amazon 的 [ASIN反馈前提说明](https://developer-docs.amazon/sp-api/lang-en_US/docs/get-feedback-insights-asin) 要求开发者角色获批、应用角色选中及卖家授权；[私有应用自授权说明](https://developer-docs.amazon/sp-api/lang-en_EN/docs/self-authorization) 列出了 Authorize app 与各区域账号的令牌获取路径。这里未登录用户Amazon后台，不能替用户断言哪个角色选项尚未勾选。

## 角色审批与新令牌后的继续排查

以上17:10记录是当时状态。随后用户登录内置浏览器，已实际核对到原开发者资料及应用只有Product Listing与Pricing；LWA Client ID与本地配置哈希匹配。按用户确认的安全控制与数据存储事实，补充SellerInsights和Customer Feedback自用用途。用户确认提交协议与申请后，控制台出现审核状态，新Case `23153051261`于2026-11-09 17:30（Asia/Shanghai）明确批准新增权限。

之后已在Product Scout应用中勾选SellerInsights、保存并重新打开验证。保留原ProductListing/Pricing，不授予其他开发者RDT权限。用户亲自在自授权页生成新Refresh Token并更新本地配置。新配置文件与原件不同，但Client ID保持匹配；真实LWA成功。此时不能再把403归为“尚未申请角色”或要求无证据地反复更换令牌。

### 同一新凭证的有界对照

| 检查 | 实际结果与边界 |
| --- | --- |
| 新进程、无访问令牌缓存的LWA | HTTP200 |
| Sellers `getMarketplaceParticipations` | HTTP200，US参与状态为真 |
| Catalog读取B004RCP534 | HTTP200；relationships为空，不能据此断言child；返回真实分类2425149011 |
| Customer Feedback同ASIN | HTTP403，安全错误枚举Unauthorized，details为空；请求ID `a262817c-8887-4e6a-90fd-4e62c3916107` |
| 标准化请求头后同ASIN | 请求超时，无HTTP状态，单独记录不算403 |
| 标准化请求头后真实分类2425149011 | HTTP403；请求ID `26fb870f-34b7-4914-88eb-8304f78e0516` |

由此可确认该配置能够读取美国站卖家参与信息和商品目录，Customer Feedback仍不可用。不能推断全部SP-API权限均失效，也不能仅凭403确定为角色传播、账号资格、对象范围或控制台“禁止显示”状态。需要Amazon按请求ID核对特定授权或服务限制。

协议复核只发现统一请求使用httpx默认User-Agent，不符合官方应用名／版本／语言格式要求。代码 `ffb9760` 已加ProductScout版本化User-Agent和UTC x-amz-date，保留大小写不敏感的请求头覆盖能力；日期头只作为标准化，不宣称其缺失必然导致403。601项后端回归通过、1项原有云连接测试跳过，已更新本地服务。此次未改变业务重试、角色判断或用户凭据。

本轮实际增加7次HTTP尝试：第一组4次、标准化对照3次；当日由14到21，日上限500、剩余479、定时关闭及策略版本3保持不变。目录与Sellers对照只保留所需的站点参与和分类结构，不把其他卖家业务明细写进排查报告。

证据目录：[新令牌对照](/Users/will/ProductScout/upgrade-backups/20261109-sp-api-new-token)。其中 `control-probe.json`、`standard-headers-probe.json`是实际调用结果，`amazon-support-draft.txt`是尚未发送的技术支持草稿，仅含应用ID、站点、审批Case、请求路径与Request ID，不含密钥或令牌。角色审批及应用保存证据位于 [角色申请记录](/Users/will/ProductScout/upgrade-backups/20261109-sp-api-role-application/application-status.json)。

## Amazon 技术支持工单已提交

用户明确批准发送上述草稿后，已通过已登录的 Amazon 销售伙伴开发者支持表单提交，并打开 Case 核对实际正文。

- Case：[23153548131](https://sellercentral.amazon.com/cu/case-dashboard/view-case?caseID=23153548131)。
- 当前观察状态：**正在处理**。Case 创建时间为2026-11-09 18:04，正文记录时间18:05（Asia/Shanghai）。
- 问题分类：SP-API / API Errors / Authorization。该表单未提供Customer Feedback分类，因此主题、正文与相关操作字段均明确写出Customer Feedback。
- 两个403 Request ID、审批Case、同凭据成功对照及标准请求头情况均已核对写入；未上传凭据文件，也未发送Client Secret、Refresh Token或Access Token。
- Amazon提交回执称1个工作日内回复；这是平台回执，不是本项目对解决时间的保证。

提交成功不代表403已经解决。卖家站点和目录访问已验证，Customer Feedback仍待Amazon针对请求ID回复。没有创建自动轮询或定时外部调用。

证据：[提交记录](/Users/will/ProductScout/upgrade-backups/20261109-sp-api-new-token/support-submission.json)、[Amazon提交回执截图](/Users/will/ProductScout/upgrade-backups/20261109-sp-api-new-token/amazon-support-submitted.png)。内置浏览器保留已创建的Case页面。

## 后续成功样本与生产就绪审查

2026-11-09 18:10（Asia/Shanghai），用户以US ASIN `B07X8T57VN`完成Customer Feedback评价主题诊断，真实HTTP200。18:16的进一步有界载荷验收中，LWA、Catalog、该ASIN评价主题与趋势、Product Type Definitions、指定类目退货主题共六次请求均成功。原ASIN后续对照超时；早先类目评价403与本次类目退货200属于不同操作，仍不能据此确定原403的唯一原因。

现可确认这些指定操作真实可用，无需把所有业务推进都挂在审批上。但真实载荷及隔离反例暴露了字段解析、部分失败处理和正式风险判断的设计问题，完整裁决与分批验收见 [SP-API生产就绪复核](SP_API_PRODUCTION_READINESS_REVIEW_20261109.md)。本次未自动更新或关闭支持Case，也未将单次成功泛化成长期稳定或全部权限通过。
