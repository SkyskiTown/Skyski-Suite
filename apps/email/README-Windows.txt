协作邮件中心 v0.9.7 - Windows 部署版

本版与原 Docker 版使用相同的邮件处理程序, 增加 Windows 原生安装, 启动, 停止和状态检查脚本. 不需要 Docker, WSL 或管理员权限, 也不会安装 Windows 系统服务.

新增: 附件预览缓存, 实时进度与浏览器上传断点续传 (README-Cache-Upload.md).

系统要求

- Windows Server 2022 (64 位, 已验证); Windows 10 / 11 (64 位, 未单独实测). 推荐 Python 3.12 (64 位), 也可使用 Python 3.13. 旧版 Windows (包括 Windows 7)不属于本版支持目标.
- 可用浏览器, 足够的本地磁盘空间, 以及安装依赖所需的网络连接. 邮箱授权及收发还需要服务器能够访问 Google 和 Microsoft 的接口.
- Python 官方下载: https://www.python.org/downloads/windows/ . 安装时建议勾选 Add Python to PATH, 并保留 Python Launcher (如安装程序提供该选项).

安装前检查及依赖

请先阅读 完整环境与依赖清单 (README-Requirements.md), 执行其中 Python 版本, pip, venv, SQLite 与 64 位检查命令. 推荐 Python 3.12, 3.13 为备选; Install.cmd 会自动安装 requirements.txt 的全部依赖. 安装时需要可访问 PyPI 或可信包镜像. 建议 2 核 CPU, 4 GB RAM, 10 GB 可用空间 (非实测最低值), Office 预览或多人使用建议 8 GB RAM. 确认 TCP 8080 未被占用. LibreOffice 为可选功能, 默认关闭; 详见 Office 预览说明 (README-Resume-Office.md). 远程用户须使用 HTTPS; 普通运行不需要 Node.js 或外部数据库.

安装和启动

1. 将 ZIP 完整解压至本地磁盘的普通用户专用目录, 例如 %LOCALAPPDATA%\Shared-Inbox. 不要直接在压缩包内运行, 也不要放入共享目录, 网盘同步目录或 Program Files. 整个项目目录含邮件及凭据, 应限制其他 Windows 用户读取.
2. 双击 Install.cmd. 程序将创建 .venv 虚拟环境, 在线安装 Python 依赖, 并提示创建管理员账号. 用户名默认 admin, 密码至少 12 个字符. 重复安装不会覆盖现有账号, 数据库或 .env. 若提示安装失败, 请检查窗口中的错误后再运行. 安装及升级前应先停止服务.
3. 双击 Configure.cmd, 在记事本中填写邮箱授权配置, 然后保存. 初次测试可保留默认值, 先验证网页登录. 配置方法见下方.
4. 双击 Start.cmd. 程序在当前窗口运行, 默认监听 127.0.0.1:8080, 启动成功后尝试自动打开浏览器. 若未自动打开, 请访问 http://localhost:8080 . 服务运行期间请保持窗口打开.
5. 使用创建的管理员账户登录, 通过用户管理为其他处理人员创建账号. 邮箱配置完成后, 在管理员页面分别连接 Gmail 和 Outlook.
6. 双击 Stop.cmd 可请求正常停止服务, 并等待当前请求完成. 也可在服务窗口按 Ctrl+C. Status.cmd 可检查运行状态. 关闭窗口或强制结束 Python 进程可能中断收发任务, 不建议这样停止.

文件 | 作用
Install.cmd | 安装依赖及初始化管理员
Configure.cmd | 编辑邮箱及服务配置
Start.cmd | 启动服务并打开浏览器
Stop.cmd | 正常停止服务
Status.cmd | 查看服务运行状态
README.md | 原版功能说明, OAuth 配置及现有限制

Gmail 和 Outlook 授权

授权仍需你自己的 Google Cloud 与 Microsoft Entra 应用. 两个邮箱分别授权, 不需要把邮箱密码交给程序.

默认本机地址的回调 URI:

- Gmail: http://localhost:8080/oauth/gmail/callback
- Outlook: http://localhost:8080/oauth/outlook/callback

按照 README.md 中的 Gmail 授权和 Outlook 授权章节创建 Web 应用, 设置权限和重定向 URI. 将客户端 ID 和密钥填入 .env 中相应的 GMAIL_CLIENT_ID, GMAIL_CLIENT_SECRET, OUTLOOK_CLIENT_ID, OUTLOOK_CLIENT_SECRET. 每行采用 名称=值, 不支持变量展开或行尾注释. 不要公开该文件.

修改 .env 后, 应先运行 Stop.cmd, 再运行 Start.cmd. 登录后完成授权. 如果 Gmail 无法连接, Outlook 仍可独立同步; Windows 部署本身不会解决大陆网络与 Google 之间的连通性问题. 发件默认始终为 Gmail, 不会未经允许自动切换 Outlook.

多用户通过其他电脑访问

默认只允许运行服务的 Windows 电脑访问, 以免明文 HTTP 暴露邮件和登录信息. 其他电脑不能直接通过服务器 IP 和 8080 端口访问.

正式的多人部署需要另外配置 HTTPS 反向代理 (例如 Caddy 或 IIS), 并准备可被各客户端访问且证书有效的域名. 代理应将请求转发到 http://127.0.0.1:8080, .env 中的 PUBLIC_URL 应设置为真实 HTTPS 地址 (例如 https://你的邮件系统域名), 同时修改两个邮箱应用的授权回调 URI. 重新启动后, 让用户通过统一 HTTPS 地址登录. 此模式下后端仍固定监听本机 8080. 不要直接将 8080 暴露到公网. 反向代理, 域名, 证书及防火墙配置不包含在本安装包中.

数据保存与备份

data 目录保存 SQLite 数据库, 邮件原文, OAuth 凭据和加密密钥; .env 保存应用密钥. 请定期停止服务后一起备份这两项, 恢复时也应在停止状态下操作. 不要只复制正在运行的 SQLite 主数据库, 也不要删除 token.key, 否则无法解密原有授权令牌. .venv 可以重新创建, 不需要备份. 不要同时启动 Docker 版和 Windows 版来访问同一份数据.

本版默认不设置开机自动运行, Windows 注销或重启后需要重新启动. 若以后使用任务计划程序, 应以同一专用 Windows 用户运行, 确保服务仅有一个实例, 不要在多个登录会话重复启动.

草稿审核, AI 和升级

请参阅 README-Workflow.md (README-Workflow.md). 使用 Configure.cmd 设置 AI_MODE, AI_BASE_URL, AI_MODEL 和 AI_API_KEY; AI 默认关闭. 升级前请先停止旧版并备份 data 与 .env. 新增规则与草稿自动保存见 README-Rules.md (README-Rules.md).

v0.9.7 升级及账户安全

升级前应停止服务, 并完整备份原 data 目录 (Docker 为原数据卷), 其中的 token.key 及 .env. 新版本启动时自动新增账户安全字段及通知表, 保留已有用户, 邮件, 草稿与记录; 原有账号默认不启用二步验证. 没有新增生产依赖或邮箱授权范围. 不得直接使用旧版继续操作已升级数据库, 以免绕过新版账户安全限制; 如需回退, 应恢复升级前的完整备份.

登录后打开"系统设置", 点击"启用浏览器通知", 在浏览器权限提示中选择允许. 收到新邮件后, 已登录网页自动调用浏览器原生通知, 不需要独立的网页通知中心; 点击通知可打开邮件. 需 HTTPS (本机 localhost 除外), 并保留至少一个已登录网页; 尚未实现关闭全部网页后的 Web Push. 实际通知延迟取决于邮箱同步周期及浏览器, 系统设置.

反向代理应禁用 SSE 响应缓冲并允许长连接. 具体账户操作见 账户安全说明 (README-Security.md).

版本和测试范围

本版是 Windows 原生部署版, 保留此前版本的 Gmail 优先, Outlook 双向收发, 统一去重, 多用户及操作记录功能. 原版的所有功能限制仍然适用, 包括本地归档不修改原邮箱, 不提供邮件删除等; 发件附件已支持, 详见 附件使用教程 (README-Attachments.md).

Windows Server 2022 的 Python 3.12, 3.13 各通过 25 项源码及 3 项解压部署包启动器测试. 尚未逐项人工双击 CMD, 真实邮箱授权收发未联调. 详见 TEST-Windows.txt.

实时上传速度及预计剩余时间无需额外配置, 详见 实时上传速度使用说明 (README-Upload-Speed.md).

实际运行截图

以下为 v0.9.7 实际程序运行截图, 采用 Chromium, FastAPI 和临时 SQLite 测试数据库. 邮件, 账号与附件均为测试数据, 不是系统安装过程截图, 未连接真实邮箱.

登录页面 (两种部署共用的网页界面)

图片: 登录页面 (两种部署共用的网页界面) (docs/screenshots/login.png)

登录后的收件箱

图片: 登录后的收件箱 (docs/screenshots/inbox.png)

编辑 HTML 信纸邮件

图片: 编辑 HTML 信纸邮件 (docs/screenshots/stationery-03-compose-stationery.png)

当前版本验证

本说明适用于 v0.9.7. 完整自动化回归: 64 项 Python 测试, 11 项 JavaScript 测试, 8 个真实 Chromium 浏览器场景 (包含旧版正文测量回退)及 4 个跨平台任务均通过. Windows Server 2022 Python 3.12/3.13 各通过 25 项源码测试及 3 项解压包启动器测试; Linux Docker 实际构建, 初始化, 登录, 非 root 运行, LibreOffice 及重建后草稿保留均通过. Gmail/Outlook OAuth, 收发及 AI 使用模拟接口; 未连接真实邮箱或 AI 服务, 未进行真实 Windows 桌面系统通知弹窗验证, Windows 10/11 单独实测或生产安全审计. 详见 TEST-REPORT.txt.


开发分支新增可选 Web Push 后台通知及 PWA 安装支持 (通过浏览器自身的安装入口, 不在网页内另设按钮), 正式版 v0.9.7 暂不包含此功能. 详见 README-PWA.txt.

Skyski Console 接管二步验证: 完成受保护代理配置后, 在邮件中心 .env 设置 PUBLIC_URL=https://email.suite.example, INBOX_MFA_MODE=console, SKYSKI_EMAIL_GATEWAY_KEY=独立随机密钥 (至少 32 个 URL 安全字符), 与 Nginx 邮件专用密钥一致. 重启后仍须输入邮件中心账号密码, 本地 TOTP 设置停用. 不开放原端口. 默认 local 保留原验证, 恢复 local 并重启可回退, 原 TOTP 数据不删除. 实际 OAuth、Web Push、SSE 和附件上传须联调验证.

Windows 原生启动器在 Python 3.12/3.13 上使用显式 Selector 网络事件循环, 以规避 Proactor 在连接重置时可能出现的停止超时. Stop.cmd 与 Ctrl+C 会先通知实时通知流及后台工作线程停止, 再由 Uvicorn 正常处理尚未完成的请求. 仍保留原有正常关闭时限, 不强制结束邮件发送操作. 回归测试保持空闲 SSE 下停止耗时少于 25 秒的要求, 并覆盖多个 SSE 连接及客户端断开. 修复后的实际结果以本次提交的 Actions 为准.
