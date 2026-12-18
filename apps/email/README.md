# Skyski 协作邮件中心 v0.9.7

v0.9.7 新增用户停用和恢复、管理员重置临时密码及强制修改、TOTP 二步验证与一次性恢复码，以及浏览器原生新邮件通知。修复草稿切换时序，保存未完成时暂时锁定旧编辑器，保存失败则恢复编辑并保留内容。

详见 [用户管理与账户安全](README-Security.md)。

v0.9.6：正文输入框默认保留 140px 最小高度，输入或粘贴长文时自动向下增高，删除内容时自动缩回，不设固定最大高度；由整个邮件编辑区域滚动。新建、回复、转发、重新编辑草稿和模板编辑均适用。窗口宽度及字号变化时重新适应。正文的真实换行、自动保存、审核及发送逻辑不变。修复暗黑模式及自定义配色中的按钮样式冲突，统一普通、悬停、选中、禁用、主要操作按钮及附件栏颜色；保留默认浅色配色和收件人蓝红标签。

v0.9.5 新增收件人智能地址色块、暗黑模式与自定义外观，并修复 Windows 安装初始化问题。详见 [外观设置](README-Appearance.md)。

v0.9.4 新增个人及共享邮件模板、HTML 邮件信纸（含内嵌背景图），以及收件人和主题输入框随内容自动增高及缩回功能。自动换行只影响界面显示，不会在发送的邮件头中加入换行符。草稿自动保存及审核机制保持不变。详见 README-Templates.md 和 README-Stationery.md。

可自行部署的 v0.9.7 版本。Gmail 为默认发件邮箱及重复邮件首选显示来源，Outlook 可独立收件和发件。所有处理人员使用各自的本地账号登录。

## 下一步计划

1. 完成真实 Gmail 与 Outlook OAuth 授权、收发和断网恢复测试。
2. 实现服务端增量同步、历史发件同步、归档双向同步、重试队列和手动拆分重复邮件。
3. 增加关闭全部网页后的 Web Push、分页、规则预览、历史邮件批量处理及更完整的分类筛选；完善账户恢复流程。
4. 进行生产安全评估、备份恢复及长期运行测试。

## 界面配色

采用已确认的明亮层级配色，保留顶栏分隔线及原有布局。保留默认浅色布局及透明图标，支持暗黑、跟随设备、定时切换及自定义外观。

## 已实现功能

- 主导航精简，收件箱内集中提供全部邮件、待处理、我的任务、待审核、已处理、归档筛选。AI 分类及处理规则移入管理员的系统设置，不影响原有规则。
- 新版 Skyski 界面，顶部仅显示品牌、搜索及登录用户。左侧邮件列表默认展开，选中邮件时自动折叠；右侧附件栏默认折叠，可独立展开或收起。详见 [界面使用说明](README-Interface.md)。

- Gmail API 与 Microsoft Graph 的 OAuth 2.0 授权、刷新令牌和独立收发接口。每种邮箱限绑定一个账号。
- 统一收件箱。默认每 120 秒独立轮询最近 30 天的收件箱邮件。保留原始 MIME 数据与来源；不删除邮箱中的原始邮件。
- 去重：同一来源的远端 ID 幂等；相同 Message-ID 且内容指纹一致则合并。不同 Message-ID 时，仅在两个不同邮箱之间比较发件人、回复地址、主题、正文、HTML 部分和附件指纹，并要求邮件 Date 相差不超过 10 分钟。相同邮箱中不同 Message-ID 的独立邮件保留，以免误合并周期性通知。转发后增加正文或改变发件人的邮件不会强行合并。Gmail 副本优先显示。时间窗口不是严格的投递身份凭证，仍存在误合并或漏合并可能。
- 用户登录、管理员创建和停用账户、重新启用、重置密码、强制修改密码及 TOTP 二步验证；保留处理人员、主管与管理员权限。各用户拥有独立已读状态，并支持领取、分配、留言、完成、本地归档及取消归档。
- 浏览器原生新邮件通知：用户授权后自动通知，去重邮件不会重复提醒，实时更新不会覆盖正在编辑的草稿。

- 发送新邮件、回复和携带附件的转发；默认 Gmail，可手动切换 Outlook。回复使用 In-Reply-To 和 References，跨邮箱回复的客户端会话归类由服务商决定。
- 发件操作预先写入数据库，防重复提交。邮件发送失败或状态不明确时，不自动重发或切换邮箱；主管核对真实邮箱后可确认是否已发出，或者允许后续回复。服务商接受请求不等于收件人已经收到。
- 操作记录包含身份、时间、动作和相关邮件。普通用户不能通过应用接口修改记录。管理员若直接访问数据库仍能修改，尚非防篡改审计。
- 草稿自动保存、历史版本与独立审核；AI 分类可自定义，邮件自动处理规则支持标签、优先级、分配及本地归档。
- 接收附件并下载，支持发件附件上传、移除、历史版本及审核、Outlook 分片上传及跨进程续传、本地 Office 版式预览（需启用），详见 [附件使用教程](README-Attachments.md)。收件正文以纯文本展示，不执行外部 HTML、不自动加载远程图片；发件可使用本地设计的 HTML 信纸。

新增功能及配置：[Office 版式、转发附件与断点续传](README-Resume-Office.md)。

新增：[附件预览缓存、实时进度与浏览器上传断点续传](README-Cache-Upload.md)。

新增：[实时上传速度及预计剩余时间](README-Upload-Speed.md)。

## 安装前提与环境依赖

请先阅读 [安装前提与环境依赖](README-Requirements.md)。Windows Server 2022 64 位（已验证）或 Windows 10/11 64 位（未单独实测）需 Python 3.12/3.13 64 位（含 pip、venv）；Linux/飞牛 OS 需 Docker Engine 与 Compose v2，容器自带 Python 3.12。两版均需现代浏览器及可用磁盘空间，建议 2 核、4 GB RAM、10 GB 可用空间（非实测最低值），多人或 Office 预览建议 8 GB RAM。默认监听 127.0.0.1:8080。安装依赖需要联网；邮箱 OAuth、AI、Office 预览和远程 HTTPS 的具体条件及完整依赖版本见上述文档。普通运行无需 Node.js 或外部数据库。

## 安装与部署

Windows 原生版与 Linux (Docker) 版共享核心代码及网页界面。请下载与你的运行环境对应的部署包。GitHub [v0.9.7 Release](https://github.com/SkyskiTown/Skyski-Shared-Email/releases/tag/v0.9.7) 和 packages 目录提供两个平台 ZIP；若从源码构建，可运行 `python scripts/build_packages.py`（需要 Git 和 Python）。

- [Windows 原生部署](README-Windows.md)：安装 Python 3.12/3.13 后运行 Install.cmd、Configure.cmd 与 Start.cmd。
- [Linux (Docker) 部署](README-Docker.md)：安装 Docker 与 Compose v2 后配置 `.env`、构建镜像、初始化管理员并启动。

以下两种邮箱授权步骤适用于两种部署。

## Gmail 授权

1. 打开 https://console.cloud.google.com/ ，创建项目并启用 Gmail API。
2. 配置 OAuth 同意屏幕；测试模式下将你的 Gmail 账号加入测试用户。Google 的受限权限、应用验证及测试模式刷新令牌有效期限制可能影响使用，正式部署需要按 Google 要求处理。
3. 创建 Web application 类型的 OAuth 客户端。添加授权重定向 URI：`PUBLIC_URL/oauth/gmail/callback`（将 PUBLIC_URL 替换为真实地址，例如 `http://localhost:8080/oauth/gmail/callback`）。
4. 将客户端 ID 和密钥填入 `.env` 的 GMAIL_CLIENT_ID 与 GMAIL_CLIENT_SECRET。应用请求 gmail.modify 权限。

## Outlook 授权

1. 打开 https://entra.microsoft.com/ ，进入应用注册，创建应用。若使用个人 Outlook.com 邮箱，选择支持个人 Microsoft 账号的账户类型。
2. 在 Authentication 中添加 Web 平台，重定向 URI 为 `PUBLIC_URL/oauth/outlook/callback`。
3. 在 Certificates & secrets 创建客户端密钥，并复制密钥 Value（不是 Secret ID）。将应用 ID 与密钥填入 `.env` 的 OUTLOOK_CLIENT_ID 与 OUTLOOK_CLIENT_SECRET。
4. 添加 Microsoft Graph 委托权限 Mail.ReadWrite、Mail.Send、User.Read、offline_access。组织账户可能需要管理员同意。注意密钥到期后需更新。

完成配置后，Windows 用户应运行 Stop.cmd 再运行 Start.cmd；Docker 用户应运行 `docker compose up -d --force-recreate`。登录管理员账户，点击左侧的“连接邮箱”，分别授权 Gmail 和 Outlook。授权过程中需要浏览器和服务器都能访问相应服务。

## 使用方法

在统一收件箱中选择邮件，查看来源和合并份数。点击“领取”后即可回复或转发，其他用户不能重复领取。默认发件邮箱为 Gmail，也可选 Outlook。先保存草稿，再提交给另一位主管或管理员审核，审核通过后由草稿负责人确认发送。发送成功受理后自动移入已处理。用户可添加内部留言；主管可分配任务、查看所有操作记录及核实未知发件状态。

## 用户管理与账户安全

登录后打开“系统设置”，点击“启用浏览器通知”，在浏览器权限提示中选择允许。收到新邮件后，已登录网页自动调用浏览器原生通知，不需要独立的网页通知中心；点击通知可打开邮件。需 HTTPS（本机 localhost 除外），并保留至少一个已登录网页；尚未实现关闭全部网页后的 Web Push。实际通知延迟取决于邮箱同步周期及浏览器、系统设置。

管理员可停用或恢复其他账户、设置临时密码并撤销旧会话；用户可自行修改密码、启用二步验证及保存恢复码。详见 [账户安全使用说明](README-Security.md)。

## 草稿审核与 AI 辅助处理

详见 [README-Workflow.md](README-Workflow.md)。默认启用发件审核，默认关闭 AI。Windows 与 Docker 版共用全部核心代码。自定义规则、草稿自动保存及 v0.2.0 升级方法详见 [README-Rules.md](README-Rules.md)。

## 从 v0.9.6 升级

升级前应停止服务，并完整备份原 data 目录（Docker 为原数据卷）、其中的 token.key 及 .env。新版本启动时自动新增账户安全字段及通知表，保留已有用户、邮件、草稿与记录；原有账号默认不启用二步验证。没有新增生产依赖或邮箱授权范围。不得直接使用旧版继续操作已升级数据库，以免绕过新版账户安全限制；如需回退，应恢复升级前的完整备份。

## 数据与安全

Windows 的 `data` 目录或 Docker 命名数据卷 `inbox-data` 保存数据库、原始邮件、加密的 OAuth 凭据以及加密密钥。请一起备份，并限制读取权限。密钥与数据库同盘，不防止拥有整个服务器/备份读取权限的人员解密。`.env` 含应用密钥，不要提交到 GitHub。应用没有默认密码。仅允许一份应用实例、一个 Uvicorn worker；多实例会破坏发件恢复和进程级锁的假设。建议仅在可信局域网或 HTTPS 反向代理后试用。没有完成生产安全审计、磁盘配额、附件杀毒或自动备份。用户具有共享邮箱内容访问权限，不适合互相隔离的多租户环境。

## 开发测试

```sh
python -m venv .venv
# Linux/macOS: source .venv/bin/activate
# Windows: .venv\Scripts\activate
pip install -r requirements-test.txt
python -m pytest -q
```

测试使用临时 SQLite 数据库、模拟邮件和模拟发件接口，不连接真实邮箱，也不会发送真实邮件。

## 验证结果

完整自动化回归：64 项 Python 测试、11 项 JavaScript 测试、8 个真实 Chromium 浏览器场景（包含旧版正文测量回退）及 4 个跨平台任务均通过。Windows Server 2022 Python 3.12/3.13 各通过 25 项源码测试及 3 项解压包启动器测试；Linux Docker 实际构建、初始化、登录、非 root 运行、LibreOffice 及重建后草稿保留均通过。Gmail/Outlook OAuth、收发及 AI 使用模拟接口；未连接真实邮箱或 AI 服务，未进行真实 Windows 桌面系统通知弹窗验证、Windows 10/11 单独实测或生产安全审计。详见 TEST-REPORT.txt。

## 当前限制

本版已通过自动化回归，尚未完成生产安全审计及真实邮箱联调。归档、已读及任务状态仅作用于统一收件箱，不会修改原邮箱；已发送列表只记录系统内发送的邮件。同步是有限时间范围的收件箱轮询，而非服务商历史增量同步；停机超过 SYNC_DAYS 可能漏掉邮件，已经离开原收件箱的邮件也不会自动导入。界面通过 SSE 更新列表，另保留每 12 秒刷新作为回退；列表最多显示 300 条，可搜索，尚未分页。浏览器通知要求 HTTPS 或 localhost，并需要至少一个已登录网页；尚未实现 Web Push、自动发送队列或手动拆分。当前使用 SQLite 替代原方案的 PostgreSQL，以减少试用部署步骤。OAuth 和服务商接口为模拟测试；Docker 构建及 Windows Server 2022 启动器已通过验证，没有向真实邮箱发送邮件。原邮箱直接发生的操作无法归因到本系统的用户。

官方接口参考：
- https://developers.google.com/workspace/gmail/api/reference/rest
- https://developers.google.com/workspace/gmail/api/auth/web-server
- https://learn.microsoft.com/en-us/graph/api/user-list-messages?view=graph-rest-1.0
- https://learn.microsoft.com/en-us/graph/api/user-sendmail?view=graph-rest-1.0

完整功能说明及配图索引见 [docs/README.md](docs/README.md)。

## 邮件保留策略

自 v0.9.2 起，系统不提供已收或已发邮件的删除功能，也不提供垃圾箱。归档仅改变本地处理状态，仍可在全部邮件或归档中查询、阅读及下载附件。取消归档后恢复为待处理。升级时旧版垃圾箱记录自动迁入归档，保留原邮件、附件、负责人及历史记录，并追加系统迁移审计。程序内部清理未发送的 Outlook 临时草稿、废弃草稿或缓存不属于邮件删除功能。

## 实际运行截图

以下为 v0.9.7 实际程序运行截图，采用 Chromium、FastAPI 和临时 SQLite 测试数据库。邮件、账号与附件均为测试数据，不是系统安装过程截图，未连接真实邮箱。

**统一收件箱**

![统一收件箱](docs/screenshots/inbox.png)

**邮件阅读界面**

![邮件阅读界面](docs/screenshots/reading.png)

**HTML 信纸设计器**

![HTML 信纸设计器](docs/screenshots/stationery-02-stationery-designer.png)

**收件人及主题自动扩展**

![收件人及主题自动扩展](docs/screenshots/header-expanded.png)

v0.9.5 新增收件人地址色块、暗黑模式、定时切换及自定义外观，详见 [收件人和外观设置](README-Appearance.md)。

**收件人地址色块**

![收件人地址色块](docs/screenshots/recipient-chips.png)

**暗黑模式设置**

![暗黑模式设置](docs/screenshots/appearance-dark-settings.png)

**暗黑模式编辑邮件**

![暗黑模式编辑邮件](docs/screenshots/dark-compose.png)

**自定义外观**

![自定义外观](docs/screenshots/appearance-custom.png)

**正文自动增高**

![正文自动增高](docs/screenshots/header-body-expanded.png)

**正文自动缩回**

![正文自动缩回](docs/screenshots/header-body-collapsed.png)

**管理员用户管理**

![管理员用户管理](docs/screenshots/user-management.png)

**账户安全与二步验证**

![账户安全与二步验证](docs/screenshots/account-security.png)

**浏览器通知权限设置**

![浏览器通知权限设置](docs/screenshots/browser-notifications.png)


开发分支新增可选 Web Push 后台通知及 PWA 安装支持 (通过浏览器自身的安装入口, 不在网页内另设按钮), 正式版 v0.9.7 暂不包含此功能. 详见 [Web Push 与 PWA 使用说明](README-PWA.md).

## Skyski Console 统一二步验证

默认 `INBOX_MFA_MODE=local` 保留原有邮件中心二步验证。完成 Console 受保护反向代理部署后, 在邮件中心 `.env` 设置 `PUBLIC_URL=https://email.suite.example`、`INBOX_MFA_MODE=console` 和独立的 `SKYSKI_EMAIL_GATEWAY_KEY` (至少 32 个 URL 安全字符), 并在 Console 的 Nginx 配置生成环境使用同一密钥。不要复用 Console 内部代理密钥。重启邮件中心并安全重载 Nginx。该模式在所有 HTTP 请求检查代理专用凭证; 仅允许经过 Console 鉴权的代理访问, 保留邮件中心自身账号密码及角色。账户安全页面不再提供本地 TOTP 设置, 相关 API 拒绝请求; 已有 TOTP 密钥和恢复码保留, 将模式恢复为 local 并重启可重新启用原验证。防火墙仍禁止公网直连原服务端口, 上游仅使用回环或可信隔离网络。不要把密钥提交至仓库或记录到访问日志。接入后须实际验证 OAuth 回调、Web Push、SSE 和附件上传, 不为恢复这些功能而公开整个后台。

## Console 完整单点登录（开发版）

在 Console 最新身份标识代理部署完成后，可设置 INBOX_MFA_MODE=sso、PUBLIC_URL=https://email.suite.example、独立 SKYSKI_EMAIL_GATEWAY_KEY 及 SKYSKI_SSO_BINDINGS JSON（例如 {"<Console 用户的43字符身份标识>":1}，1 为已存在的邮件中心用户 ID）。绑定必须一对一；不要根据相同用户名自动匹配。原邮件账号与业务角色保留。切换后邮件中心自动建立本地业务会话，禁用手动登录、密码、二步验证及本地账号修改接口。每个请求均检查受信代理凭证和身份标识，不能以另一用户的旧 Cookie 冒用身份。独立的邮件账户自动新建和角色同步尚未实现；需要先创建并确认本地账户及绑定。返回管理中心可在 Console 执行全局退出。已打开的长连接不能保证立即终止，生产 OAuth、推送与附件等尚须联合测试。可切回 local 恢复原登录，旧 SSO 会话不能作为本地密码登录会话。

联合测试: tests/console_email_live.py 使用两套真实程序、Nginx HTTPS 和 Chromium, 固定 Console 提交 58768a185f53a7e310e8c1f88298038b720d1e09 并核对文件哈希. 快照仅用于测试, 不纳入安装包; Console 更新后须同步刷新快照. 不使用生产账户、真实收发邮件或远程推送服务.

## 固定双邮箱与唯一所有者 (开发版)

仅允许授权 skyskitown@gmail.com (默认发件) 和 skyskitown@outlook.com. 首次授权及重新授权均核对服务商返回的真实邮箱地址, 不允许绑定个人邮箱或其他邮箱. 唯一管理员是邮箱所有者; 主管和处理人员可按原业务流程处理及审核邮件, 但不能启动 OAuth、完成回调或创建第二个管理员. OAuth 密码仅应由所有者在 Google/Microsoft 官方页面输入, 不交给工作人员或本系统. OAuth 令牌使用服务器 token.key 加密, API 不返回令牌或 OAuth 客户端密钥. OAuth 状态与发起的登录会话绑定, 旧会话和其他账号不能使用. 现有错误邮箱或多管理员数据库会拒绝启动; 升级前必须完整备份, 由可信服务器所有者核对迁移, 不自动删除邮件或账户. Console 模式应将唯一邮件管理员 ID 显式绑定到唯一 Console 管理员的身份标识. 普通人员不得持有服务器、数据库、token.key、.env 或邮箱服务商的管理权限. 当前无网页解绑入口; 所有者可在服务商账户设置撤销授权. 不应将真实密码或令牌提交到仓库或 CI. 真实服务商授权、实际发送、外部推送以及已经开始执行的请求的撤销边界需生产环境验证.

即时通信开发进度 (2026-12-17)：已加入本地账户停用与持久化撤权同步，待 CI 验证。要求 MSN Bridge develop 77c0f26 或更新版本。离线及 SSO 限制详见 README-IM.md。
