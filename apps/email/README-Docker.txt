Skyski 协作邮件中心 v0.9.7 - Linux (Docker) 部署版

部署前准备

需要安装 Docker 和 Docker Compose 的 Linux/飞牛 OS 服务器. 确保服务器可以访问 Google 和 Microsoft 的授权及邮件 API. Gmail 不通时, Outlook 的同步线程独立运行; 这不是网络代理服务.

建议先使用专门的测试邮箱, 不要直接绑定正式邮箱. 应用默认仅在服务器本机的 127.0.0.1:8080 监听, 远程用户应通过已配置的 HTTPS 反向代理访问. 请勿直接将 HTTP 端口开放到公网.

系统与依赖检查

使用能够运行 Linux 容器的 64 位 Linux, 优先 x86-64. 安装受维护的 Docker Engine 及 Docker Compose v2 (docker compose), 确认 docker version, docker compose version, docker info 正常. Docker 构建需能访问 Docker Hub, Debian 软件源及 PyPI 或可信镜像. 主机无需另装 Python, LibreOffice 或数据库; 容器使用 Python 3.12, 自动安装 requirements.txt, LibreOffice 及中日韩字体. 建议 2 核 CPU, 4 GB RAM, 10 GB 可用空间 (非实测最低值), Office 预览或多人使用建议 8 GB RAM. 预留镜像, 数据卷及构建缓存空间. 确认主机 TCP 8080 未被占用. 完整依赖版本, OAuth, AI, HTTPS 条件见 安装前提与环境依赖 (README-Requirements.md).

安装步骤

1. 解压项目, 进入解压后的程序目录.
2. 初次部署执行 test -e .env || cp .env.example .env, 使用文本编辑器修改 .env. PUBLIC_URL 必须是浏览器实际访问的完整站点地址, 不带尾部斜杠. 例如本机测试为 http://localhost:8080; 正式部署应使用 https://你的邮件系统域名.
3. 执行以下命令:

docker compose build
docker compose run --rm inbox python app.py init-admin admin
docker compose up -d

按提示设置至少 12 个字符的管理员密码. 不要在命令参数中写密码.

4. 在浏览器访问 PUBLIC_URL. 使用管理员账户登录. 若使用远程服务器, 需要先设置 HTTPS 反向代理, 或从电脑运行 ssh -L 8080:127.0.0.1:8080 你的服务器用户名@你的服务器地址, 保持 SSH 连接, 然后访问 http://localhost:8080. SSH 隧道示例要求 PUBLIC_URL 为 http://localhost:8080.
5. 可在用户管理页面为处理人员创建账户. 授权邮箱前可以先验证登录, 用户和权限.

启动, 停止与升级

- 查看状态: docker compose ps.
- 查看日志: docker compose logs -f inbox.
- 停止服务: docker compose stop.
- 升级前应停止服务并备份原 Docker 数据卷与 .env, 保留原 Compose 项目名, 避免更换数据卷. 更新文件后运行 docker compose up -d --build. 不要运行 docker compose down -v.

Dockerfile 包含 LibreOffice Writer, Calc, Impress 和字体. 需要版式预览时按 Office 预览说明 (README-Resume-Office.md) 配置. Docker 构建需要联网获取基础镜像, Debian 软件包与 Python 依赖.

邮箱授权请参阅 README.md (README.md) 的 Gmail 和 Outlook 授权章节. 默认只监听主机回环地址; 多人访问应配置 HTTPS 反向代理, 不应将 HTTP 端口直接开放到公网.

v0.9.7 升级及账户安全

升级前应停止服务, 并完整备份原 data 目录 (Docker 为原数据卷), 其中的 token.key 及 .env. 新版本启动时自动新增账户安全字段及通知表, 保留已有用户, 邮件, 草稿与记录; 原有账号默认不启用二步验证. 没有新增生产依赖或邮箱授权范围. 不得直接使用旧版继续操作已升级数据库, 以免绕过新版账户安全限制; 如需回退, 应恢复升级前的完整备份.

登录后打开"系统设置", 点击"启用浏览器通知", 在浏览器权限提示中选择允许. 收到新邮件后, 已登录网页自动调用浏览器原生通知, 不需要独立的网页通知中心; 点击通知可打开邮件. 需 HTTPS (本机 localhost 除外), 并保留至少一个已登录网页; 尚未实现关闭全部网页后的 Web Push. 实际通知延迟取决于邮箱同步周期及浏览器, 系统设置.

反向代理应禁用 SSE 响应缓冲并允许长连接. 具体账户操作见 账户安全说明 (README-Security.md).

数据保存与验证范围

保留原 inbox-data 命名数据卷及 .env, 容器内数据路径 /data. 应一起备份数据库及加密密钥. Docker 实际构建, 管理员初始化, 启动, 登录, 非 root 运行, LibreOffice 可执行文件及重建后草稿数据保留均通过验证. 截图不是 Docker 安装过程.

实际运行截图

以下为 v0.9.7 实际程序运行截图, 采用 Chromium, FastAPI 和临时 SQLite 测试数据库. 邮件, 账号与附件均为测试数据, 不是系统安装过程截图, 未连接真实邮箱.

登录页面 (两种部署共用的网页界面)

图片: 登录页面 (两种部署共用的网页界面) (docs/screenshots/login.png)

登录后的收件箱

图片: 登录后的收件箱 (docs/screenshots/inbox.png)

启用 LibreOffice 后的实际文档预览

图片: 启用 LibreOffice 后的实际文档预览 (docs/screenshots/office-preview.png)

当前版本验证

本说明适用于 v0.9.7. 完整自动化回归: 64 项 Python 测试, 11 项 JavaScript 测试, 8 个真实 Chromium 浏览器场景 (包含旧版正文测量回退)及 4 个跨平台任务均通过. Windows Server 2022 Python 3.12/3.13 各通过 25 项源码测试及 3 项解压包启动器测试; Linux Docker 实际构建, 初始化, 登录, 非 root 运行, LibreOffice 及重建后草稿保留均通过. Gmail/Outlook OAuth, 收发及 AI 使用模拟接口; 未连接真实邮箱或 AI 服务, 未进行真实 Windows 桌面系统通知弹窗验证, Windows 10/11 单独实测或生产安全审计. 详见 TEST-REPORT.txt.


开发分支新增可选 Web Push 后台通知及 PWA 安装支持 (通过浏览器自身的安装入口, 不在网页内另设按钮), 正式版 v0.9.7 暂不包含此功能. 详见 README-PWA.txt.

Skyski Console 接管二步验证: 完成受保护代理配置后, 在邮件中心 .env 设置 PUBLIC_URL=https://email.suite.example, INBOX_MFA_MODE=console, SKYSKI_EMAIL_GATEWAY_KEY=独立随机密钥 (至少 32 个 URL 安全字符), 与 Nginx 邮件专用密钥一致. 重启后仍须输入邮件中心账号密码, 本地 TOTP 设置停用. 不开放原端口. 默认 local 保留原验证, 恢复 local 并重启可回退, 原 TOTP 数据不删除. 实际 OAuth、Web Push、SSE 和附件上传须联调验证.
