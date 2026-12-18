# 用户管理、账户安全与实时通知（v0.9.7）

## 管理员停用和重置账户

登录管理员账户，打开左侧的“用户管理”，选择目标账户。输入管理员当前密码后，可停用或重新启用该账户，也可设置临时密码。停用后所有会话及未完成的登录验证失效，不能再登录或被分配新邮件；原邮件、草稿、操作记录和历史负责人均保留。管理员可重新分配待处理邮件，关联草稿可由新负责人按原有流程接管。没有关联邮件的草稿仍保留原负责人，尚无转移独立草稿的入口。已经进入服务器执行的请求可能完成，尤其是已提交的发件操作，不会尝试强制撤回。管理员不能停用自身或重置自身密码；至少保留一个启用的管理员。

重置密码时应设置至少 12 个字符的临时密码，通过安全渠道交给用户。用户下次登录必须设置不同的新密码，再重新登录；修改之前无法访问邮件、附件及管理接口。重置不会关闭已启用的二步验证，且会撤销所有旧会话。每个用户也可在系统设置的“账户安全”中修改自己的密码。

## 二步验证

在“账户安全”中输入当前密码并开始设置。使用支持 TOTP 的身份验证器（例如 Microsoft Authenticator 或 Google Authenticator）手动输入服务器生成的密钥，选择基于时间、SHA-1、6位、30秒。输入当前验证码确认，服务器会生成 8 个一次性恢复码。请立即安全保存，关闭窗口后无法再次查看；重新生成会使旧恢复码失效。密钥在服务器中加密保存，恢复码仅保存摘要。登录时先验证密码，再输入动态码或一次性恢复码；在二步验证完成前不建立新登录会话。动态码允许相邻一个30秒时段的时钟误差且不可重用，登录验证请求5分钟有效，最多5次错误尝试；重复尝试还受账户和IP限速。启用会撤销其他已有会话，关闭需当前密码及有效第二因素并撤销所有会话。

请保持服务器及身份验证器时钟准确。若设备丢失，请使用保存的恢复码。管理员重置密码不能绕过二步验证；目前未提供在线管理员强制解除二步验证功能，若设备与全部恢复码均遗失，需由可信服务器管理员进行离线恢复。请勿将密钥、密码或恢复码写入邮件、截图或日志。

## 浏览器原生新邮件通知

登录后，打开左侧“系统设置”，点击“启用浏览器通知”，在浏览器自身的权限弹窗中选择允许。若网站已被阻止，请通过地址栏的网站权限设置改为允许；网站不能绕过拒绝授权。授权后无需再操作，新邮件会自动触发浏览器原生系统通知，切换至其他标签页或应用时也可收到（取决于浏览器和系统通知设置）。系统通知只提示收到新邮件，不显示发件人、主题或正文，点击可打开相关邮件；不再提供独立的网页通知中心。每个浏览器单独授权。

使用浏览器 Notifications API 与 Service Worker 的 showNotification；支持时通过 Web Locks 和本地通知游标减少多标签重复通知，同一封去重邮件只触发一次。首次登录建立当前邮件基线，不弹出全部历史邮件；拒绝权限时正常收件。收到邮件后，通过 SSE 自动触发，服务器仍按原有 Gmail/Outlook 周期同步，故通知延迟还取决于邮件同步周期。HTTPS 反向代理应关闭 SSE 响应缓冲并允许长连接。必须使用 HTTPS 或本机 localhost；普通局域网 HTTP 站点通常无法使用浏览器通知。至少保留一个已登录网页，当前未实现 Web Push，因此关闭所有标签页或浏览器后不保证继续收到通知。手机端是否可用取决于浏览器对 Service Worker 通知的支持；iOS 通常还需要主屏幕 Web App 和相应的系统权限。系统勿扰或关闭通知也可能阻止弹出。

## 实际运行截图

以下截图来自实际 Chromium 与本地测试服务。浏览器设置项显示真实授权状态，不是操作系统通知弹窗截图。恢复码及密钥未拍摄。

**管理员用户管理**

![管理员用户管理](docs/screenshots/user-management.png)

**账户安全与二步验证**

![账户安全与二步验证](docs/screenshots/account-security.png)

**浏览器通知权限设置**

![浏览器通知权限设置](docs/screenshots/browser-notifications.png)

## 升级与验证

升级前停止服务，完整备份 data（或 Docker 数据卷）、token.key 和 .env。新表及列自动创建，现有账号默认保持原启用状态，二步验证默认关闭；无新增生产依赖。服务器端仍需保护数据及加密密钥，使用 HTTPS，未完成独立生产安全审计。完整自动化回归：64 项 Python 测试、11 项 JavaScript 测试、8 个真实 Chromium 浏览器场景（包含旧版正文测量回退）及 4 个跨平台任务均通过。Windows Server 2022 Python 3.12/3.13 各通过 25 项源码测试及 3 项解压包启动器测试；Linux Docker 实际构建、初始化、登录、非 root 运行、LibreOffice 及重建后草稿保留均通过。Gmail/Outlook OAuth、收发及 AI 使用模拟接口；未连接真实邮箱或 AI 服务，未进行真实 Windows 桌面系统通知弹窗验证、Windows 10/11 单独实测或生产安全审计。详见 TEST-REPORT.txt。

升级前应停止服务，并完整备份原 data 目录（Docker 为原数据卷）、其中的 token.key 及 .env。新版本启动时自动新增账户安全字段及通知表，保留已有用户、邮件、草稿与记录；原有账号默认不启用二步验证。没有新增生产依赖或邮箱授权范围。不得直接使用旧版继续操作已升级数据库，以免绕过新版账户安全限制；如需回退，应恢复升级前的完整备份。


开发分支新增可选 Web Push 后台通知及 PWA 安装支持, 正式版 v0.9.7 暂不包含此功能. 详见 [Web Push 与 PWA 使用说明](README-PWA.md).

## Skyski Console 统一二步验证

默认 `INBOX_MFA_MODE=local` 保留原有邮件中心二步验证。完成 Console 受保护反向代理部署后, 在邮件中心 `.env` 设置 `PUBLIC_URL=https://email.suite.example`、`INBOX_MFA_MODE=console` 和独立的 `SKYSKI_EMAIL_GATEWAY_KEY` (至少 32 个 URL 安全字符), 并在 Console 的 Nginx 配置生成环境使用同一密钥。不要复用 Console 内部代理密钥。重启邮件中心并安全重载 Nginx。该模式在所有 HTTP 请求检查代理专用凭证; 仅允许经过 Console 鉴权的代理访问, 保留邮件中心自身账号密码及角色。账户安全页面不再提供本地 TOTP 设置, 相关 API 拒绝请求; 已有 TOTP 密钥和恢复码保留, 将模式恢复为 local 并重启可重新启用原验证。防火墙仍禁止公网直连原服务端口, 上游仅使用回环或可信隔离网络。不要把密钥提交至仓库或记录到访问日志。接入后须实际验证 OAuth 回调、Web Push、SSE 和附件上传, 不为恢复这些功能而公开整个后台。

## Console 完整单点登录（开发版）

在 Console 最新身份标识代理部署完成后，可设置 INBOX_MFA_MODE=sso、PUBLIC_URL=https://email.suite.example、独立 SKYSKI_EMAIL_GATEWAY_KEY 及 SKYSKI_SSO_BINDINGS JSON（例如 {"<Console 用户的43字符身份标识>":1}，1 为已存在的邮件中心用户 ID）。绑定必须一对一；不要根据相同用户名自动匹配。原邮件账号与业务角色保留。切换后邮件中心自动建立本地业务会话，禁用手动登录、密码、二步验证及本地账号修改接口。每个请求均检查受信代理凭证和身份标识，不能以另一用户的旧 Cookie 冒用身份。独立的邮件账户自动新建和角色同步尚未实现；需要先创建并确认本地账户及绑定。返回管理中心可在 Console 执行全局退出。已打开的长连接不能保证立即终止，生产 OAuth、推送与附件等尚须联合测试。可切回 local 恢复原登录，旧 SSO 会话不能作为本地密码登录会话。

## 固定双邮箱与唯一所有者 (开发版)

仅允许授权 skyskitown@gmail.com (默认发件) 和 skyskitown@outlook.com. 首次授权及重新授权均核对服务商返回的真实邮箱地址, 不允许绑定个人邮箱或其他邮箱. 唯一管理员是邮箱所有者; 主管和处理人员可按原业务流程处理及审核邮件, 但不能启动 OAuth、完成回调或创建第二个管理员. OAuth 密码仅应由所有者在 Google/Microsoft 官方页面输入, 不交给工作人员或本系统. OAuth 令牌使用服务器 token.key 加密, API 不返回令牌或 OAuth 客户端密钥. OAuth 状态与发起的登录会话绑定, 旧会话和其他账号不能使用. 现有错误邮箱或多管理员数据库会拒绝启动; 升级前必须完整备份, 由可信服务器所有者核对迁移, 不自动删除邮件或账户. Console 模式应将唯一邮件管理员 ID 显式绑定到唯一 Console 管理员的身份标识. 普通人员不得持有服务器、数据库、token.key、.env 或邮箱服务商的管理权限. 当前无网页解绑入口; 所有者可在服务商账户设置撤销授权. 不应将真实密码或令牌提交到仓库或 CI. 真实服务商授权、实际发送、外部推送以及已经开始执行的请求的撤销边界需生产环境验证.

## Login lock audit (2026-12-18)
Password verification now runs outside the SQLite write transaction. The final transaction re-reads the same active account and compares the unchanged credential hash before creating a session or TOTP challenge. Concurrent disable/reset cannot issue a session from a stale credential; a concurrent unrelated writer can progress during hashing. Three deterministic concurrent regression cases added. This reduces write-lock contention but is not yet a confirmed diagnosis of Windows packaged login timeout in run 50194242392. No password-hash parameters, rate limits or login test deadlines weakened.

## 即时通信授权页面版本 (开发版)
Email 所有者管理页必须从 MSN Bridge 读取授权快照版本, 并在授权或撤权时提交同一版本. 旧版表单、缺少版本及版本冲突均拒绝, 不会自动重试或重新授权; 每次提交后须主动刷新页面重新核对. 即使其他用户的授权变更也可能使当前页面失效. 升级时先停止两端并备份数据, 更新 MSN Bridge 至支持 /v1/admin/grant-snapshot 的版本, 然后更新 Email; 旧 Bridge 或旧页面不能完成新授权. 不修改邮件角色或普通用户收发权限. Console 停用账户后的主动撤权现有可选同步消费者, 见 README-IM.md 的 Console 撤权同步章节. 首次启用保守撤销全部旧 IM 授权, 需重新显式授权; 同步中断时 IM 请求拒绝. 生产部署和独立容器联动仍待验收.
