# Skyski Console v0.1.1

Skyski Console 是独立于协作邮件中心的统一管理入口和反向代理鉴权服务。它默认使用 `console.suite.example`，通过密码及强制 TOTP 二步验证后显示当前账户有权访问的管理服务。初版是可部署的验证版本，尚未完成独立安全审计，不应在未检查防火墙及代理配置的情况下直接开放生产管理后台。

## 下一步计划

Console Docker 一键部署安装器及离线发行包正在验收: [部署说明](deploy/CONSOLE-INSTALLER.md)。原 Compose 和手动部署方式暂保留, 通过真实验收后再作为主安装方式。

在测试环境接入真实 `email.suite.example`，逐项验证 OAuth 回调、Web Push、SSE、长连接及后台自身登录；再考虑 OIDC 单点登录、WebAuthn、会话设备管理和更细粒度访问策略。

## 工作原理

访问 `console.suite.example` 并完成二步验证后，用户可以从服务目录进入已授权后台。直接访问受保护子域名也必须经过 Nginx `auth_request` 校验；未认证时跳转至统一入口。各服务使用自己的 Host-only 安全 Cookie，不设置 `.suite.example` 共享 Cookie。服务器签发绑定目标域名、发起浏览器状态及已认证会话的 45 秒一次性凭证，由目标域名的回调换取会话。凭证只能用一次。原后台仍需要原有登录，不自动代填密码，也不信任客户端身份头部。

默认登录会话最长 8 小时, 使用会话 Cookie, 每次重新登录仍须手动输入用户名和密码. 在二步验证页面勾选记住此设备并通过 TOTP 后, 当前浏览器在相同来源 IP 和浏览器标识下可长期免输动态验证码. 退出会撤销当前登录及其全部服务会话, 但保留可信设备资格; 忘记此设备、账户停用、密码或 TOTP 重置以及本地撤销命令可使相应可信设备凭证失效. 每次新 HTTP 请求由代理检查权限。已建立的 WebSocket/SSE 连接不会被 `auth_request` 主动切断，已有页面中的内容也不会被远程删除；原后台仍须自行管理自身会话与长连接。初版直接访问深层路径在登录后返回后台首页，不保存任意返回 URL，以避免开放重定向。

## 一、运行前准备

需要 Python 3.12 或 3.13（或 Linux Docker Compose）、独立的 HTTPS 反向代理 Nginx（包含 http_auth_request_module）、可信 TLS 证书和相应 DNS 记录。默认 Console 服务端口为 8090，仅绑定 `127.0.0.1`；生产 Docker 容器端口也只映射至回环地址。各实际管理后台必须限制在代理可访问的内网或回环端口，公网不得直连原服务端口，否则可以绕过统一鉴权。反向代理与后台位于不同主机时，应使用可信隔离网络或另行配置加密传输。生成器当前只接受 IPv4 回环或 RFC1918 私有地址、HTTP 上游；HTTPS 上游或现有复杂代理需手动适配和重新测试。

在服务器终端创建私密配置，生成随机代理密钥。不要把实际密钥、证书私钥、数据库或 `.env` 上传至 GitHub。

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python console.py generate-proxy-key
```

Linux Docker 方案：复制 `.env.example` 为 `.env`，将 `CONSOLE_PROXY_KEY` 替换为上一步输出的随机值。`CONSOLE_DOMAIN=suite.example` 保持不变，`CONSOLE_DATA_DIR=/data` 用于容器。限制 `.env` 访问权限，再构建：

```sh
chmod 600 .env
docker compose build
docker compose run --rm console python console.py init
docker compose run --rm console python console.py user-add admin --admin
docker compose up -d
```

本地创建管理员时输入至少 12 个字符的密码（不会回显）。终端会一次性显示身份验证器密钥及 8 个恢复码。请在 Microsoft Authenticator、Google Authenticator 或兼容 TOTP 的应用中手动添加账户：基于时间、SHA1、6 位、30 秒。务必安全保存恢复码，避免在共享屏幕或日志中展示密钥；清理终端滚动记录。首版不在网页上创建或重置身份验证器，避免仅凭密码接管二步验证。

## 二、配置 Nginx

将 `deploy/services.example.json` 复制为 `deploy/services.local.json`，修改其中上游地址为**你的真实后台内部地址及端口**。示例邮件服务为 `127.0.0.1:8080`，须确认实际端口；不存在的服务不要添加。仅列出需要统一鉴权的管理子域名，不要对公开博客首页等公开站点应用此配置。为每个域名配置正确 DNS 和可信证书（例如覆盖这些域名的通配符证书）。

在安装了项目 Python 依赖的服务器终端设置与 `.env` 相同的代理密钥（交互输入，避免将密钥写入 Shell 命令历史），然后生成配置：

```sh
read -rs CONSOLE_PROXY_KEY
export CONSOLE_PROXY_KEY
export CONSOLE_DOMAIN=suite.example
python deploy/render_nginx.py --services deploy/services.local.json \
  --cert /etc/letsencrypt/live/suite.example/fullchain.pem \
  --cert-key /etc/letsencrypt/live/suite.example/privkey.pem \
  --output skyski-console.conf
```

证书路径必须替换为实际位置。生成器不会覆盖已有文件，输出含私密代理密钥（权限 0600）。先检查配置内容和现有虚拟主机，避免同一域名重复定义；备份现有配置后，将生成文件以 root 可读方式放入 Nginx 的 `http` 上下文包含目录（例如 `/etc/nginx/conf.d/`）。不要删除原后台的特殊上传大小、OAuth、WebSocket、超时或 TLS 设置而不重新验证。配置一个拒绝未识别 Host 的默认虚拟主机，确保公网只能通过 HTTPS 访问。若已有 HTTP 入口，应安全地跳转至对应 HTTPS 域名。

```sh
sudo install -m 600 skyski-console.conf /etc/nginx/conf.d/skyski-console.conf
sudo nginx -t
sudo systemctl reload nginx
```

如果 `nginx -t` 失败，应恢复原配置后再检查，不要强制重载。控制台的内部 API `/internal/check` 只允许可信代理调用，公共虚拟主机不暴露它；代理对上游移除网关会话 Cookie 和私密代理头。后台必须继续使用自身 CSRF 防护和登录验证。生产端口、防火墙、容器网络以及实际第三方服务须逐项验证。

## 三、管理服务及账户

打开 `https://console.suite.example`，以刚创建的管理员账户登录并输入验证码。在服务目录中添加 `email.suite.example` 等已配置反向代理的域名，填写显示名称、描述及排序，并启用服务。目录注册不会自动修改 DNS 或 Nginx。管理员可以访问所有已启用服务；普通成员只有显式授权后才能进入。可在网页中勾选或撤销成员的服务权限，也可停用整个服务；新请求随即不再通过。界面支持浅色、深色和跟随系统。

本地账户管理命令（Docker 方案）：

```sh
docker compose run --rm console python console.py user-add member
docker compose run --rm console python console.py user-state member disable
docker compose run --rm console python console.py user-state member enable
docker compose run --rm console python console.py user-revoke member
docker compose run --rm console python console.py user-reset member
```

`user-reset` 会同时更换密码、TOTP 密钥及恢复码，并撤销已有会话，需要再次向本人安全交付新密钥。最后一个启用中的管理员不能被本地命令停用。请保持服务器时间与身份验证器时间同步。日志页面仅显示近期操作记录，不显示原始密码、密钥或恢复码。多次登录失败会被限制；管理员应监控异常尝试，必要时在网络层加强速率限制。

## 四、原生 Python 部署

非 Docker 环境使用同样的 Python 依赖。Linux 在当前终端交互设置 `CONSOLE_PROXY_KEY`、`CONSOLE_DOMAIN` 和 `CONSOLE_DATA_DIR`（例如 `data`）；Windows PowerShell 可使用环境变量 `$env:CONSOLE_DOMAIN` 等，代理推荐位于同一可信 Linux 主机或受限内网。原生 Python 不自动读取 `.env`。使用独立服务管理器持久化环境变量及启动命令。示例：

```sh
export CONSOLE_DOMAIN=suite.example
export CONSOLE_DATA_DIR=data
python console.py init
python console.py user-add admin --admin
python -m uvicorn console:app_factory --factory --host 127.0.0.1 --port 8090 --no-access-log --workers 1
```

请务必先设置私密代理密钥。不要通过未加密的公网地址打开认证服务。初版为单实例 SQLite 部署，不支持多节点集群。备份前停止服务，完整备份数据目录（含 `console.db`、可能存在的 WAL 文件及 `token.key`）和私密代理配置，确保密钥与数据库来自同一备份；恢复时不要重建丢失的密钥。密钥缺失时程序会拒绝启动现有数据库。

## 五、邮件中心与其他后台的接入限制

本项目与 Skyski-Shared-Email 各自独立运行，尚未修改或接入现有邮件中心；外层二步验证通过后，邮件中心自身账号仍需登录。邮件中心的 OAuth 回调、SSE、附件上传及 Web Push 的 Service Worker 请求均须重新验证。如果外部 OAuth 回调到达时网关会话已经过期，将需要重新开始授权流程；如果 Web Push 验证请求发生在网关会话失效后，可能不再收到通知。不得为恢复通知而直接公开整套后台 API。后续可为必要的机器间回调设计独立且严格限制范围的鉴权机制。所有真实服务应在私密测试环境通过后再切换生产代理。

## 六、测试

```sh
python -m pip install -r requirements-test.txt
python -m pytest -q tests
node --check static/app.js
```

真实 Nginx TLS 测试需要安装 nginx 和 openssl；缺少依赖时该项会明确显示 skipped。实际 Chromium 测试命令（额外安装 Playwright 与 Chromium）：

```sh
python -m pip install playwright
python -m playwright install --with-deps chromium
python tests/proxy_live.py test-artifacts
```

首轮 GitHub Actions 完整回归测试的 6 项任务全部通过. Ubuntu 24.04 和 Windows Server 2022 分别搭配 Python 3.12 与 3.13, 每种环境均通过 10 项后端测试, 共 40 次成功执行. 真实 Nginx HTTPS 集成测试 1/1 通过, Chromium 端到端测试通过, Docker Compose 实际构建、非 root 运行、容器重建及会话和加密密钥持久化测试通过. 依赖兼容性与 JavaScript 语法检查均通过. 尚未实测生产域名、邮件中心 OAuth/Web Push/SSE 联调、移动设备、Windows 原生服务注册及独立安全审计. 实际运行截图可在本次测试的 console-browser-screenshots 工件中下载. 测试记录: https://github.com/SkyskiTown/Skyski-Console/actions/runs/46908058962

唯一管理员与可信设备 (v0.1.1): 系统仅允许一个管理员, 普通成员不能读取或修改管理配置. 外观切换仅影响当前浏览器. 记住设备默认关闭, 仅在首次通过动态验证码后启用, 服务器不设可信资格固定到期日, 每次成功免输验证码登录都会轮换凭证并刷新浏览器保存期限 (400 天, 浏览器可提前清除). 来源 IP 或浏览器标识变化时, 正确密码也不能免除动态验证码, 旧凭证会撤销. 设备凭证不是登录会话, 不能代替用户名或密码, 不保存密码或验证码; 恢复码不能建立可信设备. 退出后必须再次输入账号密码, 可以选择忘记此设备以恢复完整二步验证. 旧版持久登录会话在升级后失效. 第三方后台自身登录不受影响. 新版测试及普通用户截图以对应提交的 Actions 为准.

浏览器关闭与网络变化: 登录 Cookie 不设持久有效期, 正常结束浏览器会话后必须重新输入用户名和密码; 浏览器的恢复上次会话功能可能还原会话 Cookie, 网站无法可靠检测所有浏览器退出情况. 服务器仍保留 8 小时登录上限. 长期可信资格绑定当前浏览器的随机凭证、账户、代理确认的完整来源 IP 和 User-Agent, 不读取 Wi-Fi 名称, 无法辨别具有相同出口 IP 的不同网络. 动态 IP、VPN、浏览器更新可能触发二步验证. Nginx 必须覆盖 X-Skyski-Client 为真实来源地址; 如有 CDN 或前级代理, 只信任经明确配置的代理地址, 不直接信任客户端转发头. 缺失有效 IP 或 User-Agent 时不建立可信资格. 旧版未绑定网络的可信凭证升级后失效.

服务器图标: 统一使用 Skyski 协作邮件中心原有的 static/skyski.png, 保持原图及透明背景, 页面顶部仅显示一次, 浏览器标签页使用同一图标.

服务目录: 点击“添加服务”打开表单, 已有服务使用独立的编辑和删除按钮. 删除需确认, 撤销所有成员授权、后台会话及待处理凭证, 不删除后台自身数据或自动修改 Nginx/DNS; 仍须保留原代理的鉴权或移除对应虚拟主机. 邮件中心接管模式: 另生成独立随机密钥, 在生成 Nginx 配置前设置 SKYSKI_EMAIL_GATEWAY_KEY 环境变量, 邮件中心设置 INBOX_MFA_MODE=console 和同一 SKYSKI_EMAIL_GATEWAY_KEY. 不复用 CONSOLE_PROXY_KEY. 生成器仅在 email 子域名通过 auth_request 后向后台注入私密请求头, 覆盖客户端头. 邮件中心仍要求自身账号密码, 拒绝未携带正确代理凭证的请求. 仅在可信隔离网络/回环中使用; 未完成接入验证前保持原本二步验证. 旧 TOTP 密钥保留用于回退. 详见邮件中心部署文档.

界面文字: 工作台仅显示“管理员”或“普通用户”, 用户访问授权仅列出普通用户的实际账号名称, 管理员默认拥有全部已启用服务权限. 系统不提供访客账户类型. “退出登录”会撤销当前 Console 及其派生后台访问会话, 不取消可信设备资格.

## v0.2.0 开发阶段：统一用户管理

管理员可通过网页新建普通用户、禁用、启用、强制下线和删除。每次操作须再次输入管理员密码；创建时一次性显示 TOTP 密钥和恢复码，须安全交给本人。删除永久撤销身份、授权及凭证，保留历史记录及不可复用的用户名；不删除第三方业务数据。唯一管理员不可通过此接口修改。禁用及强制下线撤销所有 Console 会话和可信设备。第三方单点登录仍待实现，不能将本阶段当作 OIDC 身份提供服务。

单点登录基础：为每个 Console 账户分配永久随机身份标识，管理员可在用户管理展开查看。仅配置独立邮件代理密钥的 email 子域名才通过 Nginx auth_request 传递已验证的 X-Skyski-Subject，覆盖浏览器提交的同名请求头；其他服务清除该头。它不是 OIDC 令牌，也不能独立作为登录凭证。邮件中心仍须验证代理密钥并明确绑定本地账号；旧账号不按同名自动绑定。身份标识及数据目录应一并备份。

## v0.2.0 开发实验：Halo、MCSManager 与 Foxel 联动

本提交新增默认关闭的 OIDC 授权码实验接口及自动测试，不代表三款实际应用已经接入。只有在私密测试环境设置 CONSOLE_OIDC_CLIENTS 后才启用。该变量为 JSON 对象，以 client_id 为键；每项包含 host、redirect_uri（准确的 HTTPS 回调）、secret（独立随机 32+ 字符密钥）、require_pkce（默认 true）。不要提交真实配置。服务须预先在 Console 注册且授予访问权限。Issuer 为 https://console.<域名>，发现地址为 /.well-known/openid-configuration；仅支持机密客户端、authorization_code、RS256、openid profile 和 S256（可针对经核实不支持 PKCE 的机密客户端显式关闭强制要求）。不提供 email 声明或刷新令牌。签名私钥 oidc-signing.pem 随数据目录备份。

- Halo：需验证官方 OAuth2 插件的自定义 OIDC、首次绑定及服务端禁止密码登录。https://github.com/halo-sigs/plugin-oauth2
- MCSManager：官方支持 OIDC、ssoOnlyMode、ssoAutoRedirect；需实际验证账户绑定、生命周期及原生登录 API 拒绝，不能仅隐藏表单。https://docs.mcsmanager.com/ops/sso.html
- Foxel：尚未确认原生身份提供方支持；需验证指定版本的服务端适配器、稳定身份绑定、禁用本地登录及撤销业务令牌。https://github.com/DrizzleTime/Foxel
- Email：已有独立网关密钥及显式账号绑定的联合测试，后续须与新版本一起回归。

当前仅完成 OIDC 协议基础与自动测试代码，尚未完成真实 Halo/MCSManager/Foxel 联合测试、自动建号及应用内权限同步、后台业务会话即时撤销、生产安全审查。不得用实验接口替代现有生产认证。

## 联动开发第二阶段（实验，不用于生产）

- MCSManager：固定上游源码版本 1316a5aff1d97d44f6187ed35af6f19a0b588089，CI 使用真实 sso_service.ts 和 openid-client 6.8.2，通过 Nginx HTTPS（Node 验证测试证书）与 Console 交互。仅替换上游配置及日志依赖，不模拟认证客户端；没有启动完整面板，尚未完成账户自动绑定、原生登录 API 禁止及业务权限生命周期。
- Halo：固定参考 plugin-oauth2 4e3443f2bf0711ea55a79f3327c9a0b173231a96；其通用映射器读取 login，因此新增按客户端显式启用的 halo_profile 兼容声明；仍以 sub 作为不可变身份，绝不按同名自动绑定。deploy/service_profiles.py 提供独立管理域名的候选配置，不写入生产。暂未运行实际 Halo Java 应用或验证关闭本地登录。
- Foxel：参考上游 453dbc6c222a8cad899e217707eb59682ca84c5f，现有服务使用本地密码与 JWT，没有 OIDC 回调。新增独立代理密钥 SKYSKI_FOXEL_GATEWAY_KEY 及显式目标域名 SKYSKI_FOXEL_GATEWAY_HOST，代理覆盖客户端同名头；integrations/foxel_identity.py 验证代理凭证及明确的 subject 到本地用户 ID 的一对一绑定。仍需修改实际 Foxel 认证依赖、登录及前端启动流程，并验证旧 JWT、业务权限和生命周期；未接入前不要启用此代理。
- Email：保留原有独立密钥及协议，不与 Foxel 共用。新 Console 提交仍需实际 Email 联合回归。

禁止将协议兼容或代理测试通过写成四个应用均接入。第三方实际账户权限、撤销、管理 API 与长连接仍需验证。

## Foxel 原生认证联合测试（仅只读实验）

新增 integrations/foxel_gateway.py、tests/foxel_native.py 与专用 CI。使用固定的 Foxel 上游源码 453dbc6c222a8cad899e217707eb59682ca84c5f、原生认证路由和 Tortoise SQLite 用户对象，不伪造应用用户模型；Console 与 Nginx 实际启动并验证本地测试 TLS。通过专用代理凭证和不可变 subject 显式映射本地 ID，清除原有 Authorization，拒绝本地登录、注册、重置密码以及所有非只读请求，拒绝 WebSocket。原生用户停用、Console 授权撤销、强制下线及退出必须阻断访问。独立 Email 代理凭证不得传给 Foxel 或反向泄漏。

本实验不修改上游项目或真实部署，不运行完整 Foxel 前端、文件读写、S3/WebDAV/MCP 等功能，也没有自动建号及账户同步；尚不能用于生产。测试结果以对应 Actions 为准。

## Halo 原生 OAuth2 过滤器联动实验

固定官方插件源码 4e3443f2bf0711ea55a79f3327c9a0b173231a96，Java 21/Gradle 使用真实 HaloOAuth2AuthenticationWebFilter、Spring Security OIDC、GenericUserProfileMapper 与实际 Console/Nginx HTTPS。测试配置与安全上下文仓库使用测试替身，未启动完整 Halo、未配置真实博客数据库或用户绑定。上游源码不修改，仅测试工作区加入 JUnit 测试。校验真实签名、JWKS、权限、重放、退出后撤销。Halo profile 的 login 修正为不可变 sub，显示名称继续使用 name / preferred_username，避免上游通用映射器把可读用户名当成外部唯一标识。尚未验证 Halo 完整应用、业务权限、禁止独立登录与自动建号。生产仍禁用实验接口。

## MCSManager 完整面板认证验收

新增独立 CI，固定上游 1316a5aff1d97d44f6187ed35af6f19a0b588089，实际构建 panel 后端及 frontend，启动原生 Koa 面板与 Console/Nginx，用仅存在于隔离测试环境的预绑定账号验证原生 SSO、管理员/普通用户业务 API 权限、本地密码入口、未绑定账号的密码绑定入口、同浏览器账户切换后的旧会话隔离、退出与服务访问 ACL。未使用上游的 unsafe integration-test bypass。严格验收失败应视为阻止发布的问题，不能改成预期失败以获得绿色 CI。没有启动 Minecraft daemon，未测试游戏实例、浏览器交互、自动创建/删除应用账号。没有修改上游或生产。

## MCSManager 严格验收修复

9bfaecd 实际面板测试暴露两个阻止发布的问题：原生首次绑定仍允许密码、Console 账号切换后旧管理员业务会话仍有效。新增固定上游版本的 integrations/mcsm_patch.py 和 mcsm_gateway.ts，启用独立 SKYSKI_MCSM_GATEWAY_KEY 与 SKYSKI_MCSM_GATEWAY_HOST（仅明确目标域名，禁止复用其他密钥）。代理向该应用注入已校验的 subject 及按 Console 登录会话派生的不可逆标识；覆盖浏览器同名请求头。Koa 适配器检查独立代理凭证，清除与当前身份/登录会话不一致的原生会话及待处理 OAuth 状态，阻止首次密码绑定及自助绑定，回调验证 subject 与当前代理身份一致。未绑定的账号必须由管理员显式预绑定；不自动提升权限。测试仍要求原两项通过，新增切换后重新 SSO、普通用户权限、直接上游及伪造头拒绝。此实验暂时通过代理关闭 Socket.IO，尚未实现终端长连接撤销；不应部署生产，未实现自动建号、账户同步及游戏实例功能测试。上游必须只允许可信代理访问；不能用此方案替代完整安全审查。

## MCSManager 数据通道安全前置检查

固定版本的原生文件传输代理在 Koa 会话中间件之前执行, Engine.IO 握手也不经过 Koa. 启用 Console 网关时, 额外在原生面板拒绝这些文件传输路径及 Socket.IO 握手, 不仅依赖 Nginx 的 Socket.IO 拦截. 真实面板验收配置显式使用 proxy 数据通道, 新增直接上游与代理路径拒绝, 以及撤销服务授权后两个已有会话均失效的检查. 此阶段仍不支持文件传输、终端长连接或 daemon 业务操作, 不能视为完整业务验收. 下一步须绑定业务令牌及上传任务到不可变身份和当前 Console 会话, 实时验证会话与实例权限, 撤销后关闭连接并清理任务. 未完成前保持拒绝, daemon 不得向浏览器直接暴露. 测试结果以对应 Actions 为准.

## MCSManager 长连接实时撤销基础

Console 新增默认关闭的内部 GET /internal/mcsm/revalidate 接口. 仅在 Console 进程配置 SKYSKI_MCSM_GATEWAY_KEY 和 SKYSKI_MCSM_GATEWAY_HOST 后启用, 复用该服务独立网关密钥而非主代理密钥. 内部鉴权返回绑定服务会话、subject 与会话标识的签名凭证, Nginx 仅向指定 MCSManager 上游传递并覆盖客户端头, 不返回浏览器. 内部查询逐次检查服务会话、中心会话、账户状态及服务授权, 不创建或延长会话, 不返回身份数据. 查询端口必须位于可信隔离网络, 公共 Nginx 域名禁止访问该内部接口. 已新增退出、账号切换、授权撤销、停用、过期、会话替换及伪造凭证的回归测试. 此阶段只完成实时撤销查询基础, 尚未接入 Socket.IO 事件或 daemon, 终端及文件传输仍保持关闭. 结果以对应 CI 为准.

## MCSManager 实验性终端连接验收

默认保持关闭. 在 Console 与面板进程配置独立网关密钥及明确 host, 面板另设 SKYSKI_MCSM_CONSOLE_PORT 为同主机 Console 内部端口, 面板和 Nginx 生成器显式设 SKYSKI_MCSM_SOCKET_ENABLED=1 才启用实验连接. 仅 proxy 模式与同源 WebSocket, 不开放直接 daemon 或文件传输. 原生一次性 stream 令牌额外绑定本地账号、Console subject、中心登录会话、服务会话及实例权限. 独立的每连接 daemon 通道不共享订阅; 每条输入及输出重新检查授权, 每秒检查闲置连接, 查询失败关闭连接. CI 使用真实面板和 Nginx, 另启动隔离的 daemon 协议测试端验证登录、令牌跨账号拒绝、重放、数据往返及撤销断开. 未测试真实 daemon 或游戏进程, 不视为生产验收; 文件传输保持关闭. 测试结果以对应 Actions 为准.

## MCSManager 实验性单文件传输

默认关闭, 需在面板及 Nginx 生成器显式配置 SKYSKI_MCSM_FILES_ENABLED=1, 以及现有独立网关密钥、明确 host、面板本地 Console 内部端口. 一次性下载和旧版 multipart 上传令牌绑定 Console subject、中心及服务会话、本地账号和实例权限. 文件通道转发前、返回首批响应前及传输期间每秒重新检查权限, 失效后关闭连接. 单文件上传不允许自动解压. 下载强制 attachment、nosniff、no-store. CI 使用真实面板及 Nginx 配合隔离 daemon 协议测试端检验字节往返、Range、跨账号、重放和下载中断. 原生分片初始化会按目标文件路径复用写入任务, 存在跨账号接管风险, 所以 /upload-new 和 /upload-piece 仍拒绝; 尚未实现 daemon 侧独立任务所有权及中止清理, 也不能保证已写入的字节回滚. 上游实际 daemon、浏览器文件管理和游戏实例未验收. 不得用于生产. 结果以 Actions 为准.

## MCSManager daemon 分片所有权前置修复

新增固定上游版本的 daemon 补丁与回归测试. 在实验性 SKYSKI_MCSM_CHUNK_KEY 配置下, 分片 HTTP 路由在 multipart 解析前验证独立内部凭证, 初始化使命与写入任务绑定同一 owner, 拒绝其他 owner 或旧任务接管, 串行化初始化, 拒绝大小不一致的复用, 校验非负整数范围. 管理模式仅允许非覆盖初始化, 使用独占文件打开方式防止误截断已有文件; 修复半开字节范围合并的一字节空洞错误. 此阶段不启用生产分片上传, 面板仍拒绝 /upload-new 和 /upload-piece. 尚未接入面板派生会话 owner、真实 daemon HTTP 验收、撤销取消及清理、跨进程恢复. 不得把单元测试及 daemon 构建视为完整业务验收. 测试结果以 Actions 为准.

## MCSManager 实验性分片传输联动

面板默认仍关闭分片上传. 显式设置 SKYSKI_MCSM_CHUNKS_ENABLED=1 与独立 SKYSKI_MCSM_CHUNK_KEY, 真实 daemon 也须应用固定版本补丁并设置相同 chunk key; daemon 必须位于私有隔离网络. 面板通过随机挑战确认 daemon 补丁, 使用随机外部任务 ID, 以 Console 服务会话及实例权限隔离, 同会话同目标可查询实际已收范围继续传输. 仅非覆盖、非解压模式; 每片请求及闲置任务重新验权, 撤销后取消 owner 并阻止迟到初始化; daemon 端串行化写入与取消. 面板状态仅在内存, 重启或跨会话不能续传. 清理失败会重试, 不保证已完成文件回滚. CI 增加真实面板及 Nginx 联动隔离协议测试端的分片续传、字节内容、跨账号碰撞和撤销清理测试. 实际 daemon HTTP/磁盘与浏览器验收仍未完成; 不用于生产. 结果以 Actions 为准.

## MCSManager 真实 daemon 磁盘验收

CI 新增独立真实 daemon 验收模式: 运行固定上游提交构建的 daemon 及面板, Nginx 与 Console, 使用回环地址和一次性临时实例目录. 通过上游发布的 Zip-Tools v1.0.2 与 PTY runtime helper 的 SHA-256 校验后启动, 不开启上游不安全测试模式. 验收实际文件字节、单文件上传下载、分片乱序及一字节空洞、同会话恢复、错误偏移拒绝、跨账号冲突、显式取消、退出登录清理及独立账号任务不受影响. 未启动 Minecraft 或其他游戏进程, 未做浏览器自动化或跨重启恢复. 原有协议测试端和单元回归仍保留. 新增验收结果以 Actions 为准, 未通过前不视为完成. 分片默认关闭, 不用于生产.

## MCSManager 浏览器业务验收

新增 Chromium 实际页面验收: Console 密码与二步验证、点击服务卡片及原生 SSO、普通用户权限、启动/停止/重启、实际通用进程终端输入与 WebSocket 输出、文件选择器多分片上传、浏览器下载保存、退出关闭终端及同浏览器切换账号. 采用仅监听本地的真实 daemon 和轻量 Node 测试进程, 不下载或运行 Minecraft, 不引入游戏专项测试. 保留原有真实磁盘与协议回归. 浏览器证书仅固定临时测试证书公钥, 阻断非测试站点请求. 此次新增验收尚待 CI 验证, 尚未证明全部业务可用, 也不代表正式生产安全审查通过.

### Email 即时通信撤权同步基础 (开发版)
Console 在停用/删除账户、撤销 Email 服务访问权、停用/删除 Email 服务时, 在相同数据库事务中增加对应身份的持久化撤权版本. 即使立即重新启用也不回退版本. 仅撤销登录会话、退出及密码重置不改变即时通信权限版本. 停用或删除 Email 服务保守地使所有用户版本失效. 不影响其他服务的授权机制.
内部 POST /internal/email/revocation-state 默认关闭. 如需启用, 在 Console 服务进程私有环境中设置独立的 SKYSKI_EMAIL_REVOCATION_KEY (32-128 个 URL 安全字符, 不复用主代理或任何服务网关密钥). 只能经受控内部通道请求, Host 为 email.<实际域名>, 请求头 X-Skyski-Email-Revocation-Key 为机器密钥, JSON 为 subjects 列表 (1-128 个不同的现有 43 字符身份标识). 不接受浏览器 Origin 或 Cookie; 公网 Nginx 不转发此路径. 返回对应 subject、generation、active、allowed; 未知身份的 generation 为 null, active/allowed 为 false. 无凭据、用户名或其他账号列表. 请勿对公网暴露 Console 内部端口.
Shared-Email develop fb3d96b 已实现可选的持久撤权消费者, MSN Bridge develop c1b1294 支持原子全 actor 撤权、待发送队列取消和授权版本检查. 首次启用必须保守撤销全部旧 IM 授权 (含所有者和未绑定本地账户), 因为升级前撤权历史不可还原; 待撤权确认后只能显式重新授权. 整套服务停止后完整备份数据库和密钥, 不得单独恢复撤权版本表. Email 中设置 INBOX_MFA_MODE=sso、与 Console 相同的独立 SKYSKI_EMAIL_REVOCATION_KEY 和 SKYSKI_CONSOLE_REVOCATION_PORT (Console 私有 IPv4 回环端口); 不向浏览器传递密钥, 不为解决网络问题开放内部接口. 同步不可用时新的 IM 请求拒绝, 未完成撤权持久重试. 已入队消息在轮询发现前或服务中断时仍可能被发送, 已开始发送的消息不能撤回. 需要立即停止时先停止 Bridge 传输.

私有 Console 工作流 Real Console Email MSN revocation joint acceptance 固定检出上述两个公开仓库版本, 运行真实 Nginx HTTPS、Chromium、Console、独立 Email 进程及 Bridge 管理 HTTP/SQLite, 无外部服务商连接. 验收首次升级清理、Email 进程停止期间停用/再启用、实际 Bridge 不可用及恢复重试、ACL 撤销/恢复、删除、其他用户隔离和旧授权版本拒绝. 不向公开仓库复制本私有 Console 源码. 新联合验收结果以 CI 为准; 分离容器网络、外部传输及生产安全验收尚未完成.


### 可选 Linux Docker 即时通信联合部署 (开发版)
新增 deploy/compose.email-bridge.yaml: Console、Email 和 Bridge 为独立非 root 容器，共用专用网络命名空间，保留 Bridge 内部 API/owner Web 的回环绑定，仅映射主机回环上的 Console 与 Email 两个端口。见 deploy/EMAIL-BRIDGE-DEPLOYMENT.md 和 deploy/email-bridge-profile.env.example，包含私密配置、状态目录、升级迁移、单容器维护和验收说明。未验证独立网络命名空间或真实外部服务商; 本轮实际镜像 Docker 浏览器联合验收以新 CI 结果为准。
