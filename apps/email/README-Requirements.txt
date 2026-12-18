Skyski v0.9.7 安装前提与环境依赖

本说明适用于 Windows 原生版和 Linux Docker 版. 两版共用同一套核心程序; 无需同时安装两版. 安装包不包含 Python, Docker 安装程序或离线依赖包.

一, 运行环境

项目 | Windows 原生版 | Linux Docker 版
操作系统 | Windows Server 2022 64 位 (已验证); Windows 10/11 64 位 (未单独实测) | 能运行 Linux 容器的 Linux 64 位系统, 例如 Debian, Ubuntu 或飞牛 OS; 优先 x86-64, 其他架构尚未验证
必需运行环境 | Python 3.12 或 3.13 64 位, 含 pip 与 venv | Docker Engine 与 Docker Compose v2 (命令为 docker compose); 容器使用 python:3.12-slim, 主机无需另装 Python
权限 | 普通用户对安装及数据目录有读写权限; 安装系统级软件时可能需要管理员权限 | 有权操作 Docker 的账号 (或 sudo); Docker 权限等同于高权限访问
浏览器 | 当前受支持的 Edge, Chrome 或 Firefox; 推荐 Chromium 系浏览器 | 同左, 客户端无需安装 Python 或 Docker
端口 | 默认 TCP 8080, 仅绑定 127.0.0.1 | 主机 TCP 8080 默认仅绑定 127.0.0.1, 容器内部 8080
建议硬件 (非实测最低值) | 2 核 CPU, 4 GB RAM, 至少 10 GB 可用空间; Office 预览或多人使用建议 8 GB RAM 及更大数据盘 | 同左; 额外预留容器镜像, 构建缓存及 Docker 数据卷空间

不支持 Windows 7/8.1 作为本版本的部署目标. 未测得严格最低 CPU/RAM, Docker Engine 小版本或浏览器最低版本; 请使用受维护的 Docker Engine 与 Compose v2, 不将建议值误作兼容性认证. SQLite 邮件原文, 附件, 草稿历史及缓存可能持续增长, 空间须按邮件量规划. 不要同时运行多个实例或多个 Uvicorn worker.

二, Windows 安装前检查

从 Python 官方网站 (https://www.python.org/downloads/windows/) 安装 64 位 Python 3.12 (推荐)或 3.13, 保留 pip, venv, Python Launcher (若安装器提供)并建议加入 PATH. 命令提示符执行 (选择实际安装的版本):

py -3.12 --version
py -3.12 -m pip --version
py -3.12 -c "import struct,venv,sqlite3; print(struct.calcsize('P')*8, sqlite3.sqlite_version)"

若使用 3.13, 将 -3.12 换为 -3.13. 若没有 py, 脚本也可使用 PATH 中符合版本的 python, 检查时相应替换命令. 输出位数应为 64. 安装包内的 Install.cmd 会自动创建 .venv 并安装 requirements.txt; 无需手动安装每个 Python 包. 须能访问配置的 Python 包索引及下载站 (默认 PyPI). 若没有兼容的预编译 wheel, 安装可能要求额外编译工具; 本项目不承诺离线或源码编译部署. 无需安装 Docker, WSL, Node.js, PostgreSQL, MySQL, IIS 或 Git 即可运行基础服务. 详见 Windows 部署教程 (README-Windows.md).

三, Linux Docker 安装前检查

按 Docker 官方安装文档 (https://docs.docker.com/engine/install/) 为发行版安装 Docker Engine, 并安装 Compose v2 插件 (https://docs.docker.com/compose/install/linux/). 飞牛 OS 可使用系统提供的 Docker 功能, 但仍需确认可执行 Compose v2 命令. 执行:

docker version
docker compose version
docker info

需要 Docker daemon 正常运行, 能拉取 Docker Hub 的 python:3.12-slim 镜像, 能访问镜像内配置的 Debian 软件源, Python 包索引及下载站. 构建时自动安装 LibreOffice Writer, Calc, Impress, fonts-noto-cjk, fonts-liberation 和 Python 依赖. 无需在主机另装 Python, pip, LibreOffice, 数据库或 Node.js. 运行前检查 .env (先复制示例且不得覆盖旧配置), docker compose config --quiet; 确保 8080 不被占用. 详见 Docker 部署教程 (README-Docker.md).

四, 必需 Python 依赖 (以 requirements.txt 为准)

包 | 版本范围 | 用途
fastapi | >=0.115,<1 | Web API
uvicorn | >=0.34,<1 | ASGI 服务
requests | >=2.32,<3 | 邮箱及 AI HTTP API
cryptography | >=50.0.2,<51 | 凭据加密、VAPID 密钥
pywebpush | >=2.5.0,<2.6 | Web Push 加密及发送
Pillow | >=11.3,<13 | 图像处理
pypdfium2 | >=4.30,<6 | PDF 页面渲染
defusedxml | >=0.7.1,<1 | XML 安全解析

SQLite 随 Python 提供, 无需独立安装. 传递依赖由 pip 自动解析; 上述为源码声明的兼容范围, 不是逐个版本均通过实机测试的锁定清单. 测试专用 requirements-test.txt 另含 pytest, httpx, python-docx, openpyxl, python-pptx; Node.js 仅用于 JavaScript 测试, 浏览器自动化另需 Playwright 和 Chromium. 普通使用不需要这些测试工具.

五, 可选功能及网络条件

- Office 原版式预览: Windows 需安装 LibreOffice (https://www.libreoffice.org/download/download-libreoffice/), Docker 构建已包含组件及字体. 两版默认关闭 OFFICE_LAYOUT_ENABLED; 确有需要时设置 true, Windows 可按实际路径填写 SOFFICE_PATH. 未启用时保留简化预览. 字体差异会影响版式; 详见 Office 预览说明 (README-Resume-Office.md).
- Gmail: 需要 Google Cloud 项目, 已启用 Gmail API, OAuth Web 客户端 ID/密钥及对应邮箱授权, 服务器和浏览器须可访问 Google OAuth/Gmail API. 大陆网络环境不能保证直连, 程序不提供网络代理.
- Outlook: 需要 Microsoft Entra 注册的 Web 应用, 客户端 ID/密钥及 Graph 委托权限和邮箱授权; 服务器和浏览器须可访问 Microsoft 登录及 Graph API. 两种邮箱分别配置, 单独测试网页登录不要求先绑定邮箱; 未授权的邮箱不能收发.
- AI: 默认关闭, 只有启用时才需要可用的兼容 API 地址, 模型和 API 密钥, 以及服务端联网权限. API 费用和隐私政策由服务商决定.
- 多人远程访问: 配置可信 HTTPS 反向代理, 可达域名或合适的证书, 准确的 PUBLIC_URL 及相同 OAuth 回调 URI; 防火墙允许所需入口, 不直接暴露明文 8080. 浏览器的附件 SHA-256/断点续传需要 HTTPS 或 localhost 安全上下文. 反向代理应允许应用附件请求及合理超时. 正式运行需要专用低权限账号, 访问控制, 可靠备份及足够空间.

- 浏览器通知: 需要 HTTPS 或 localhost, 浏览器支持 Notifications API 与 Service Worker, 并由用户授权; 代理应关闭 SSE 缓冲并允许长连接. 至少保留一个已登录网页; 普通 HTTP 服务器地址不能保证支持通知. TOTP 需要服务器及身份验证器时钟准确. 详见 账户安全 (README-Security.md).

六, 安装及验证清单

1. 确认操作系统和架构, 运行环境, 磁盘空间及 8080 端口.
2. 完整解压对应平台 ZIP, 保留目录结构; 如为升级, 先停止旧服务并备份 .env, 数据库及 token.key 等全部数据, Docker 保留原项目名和数据卷, 禁止 docker compose down -v.
3. Windows 双击 Install.cmd, Configure.cmd, Start.cmd; Docker 参照 README-Docker.md 构建, 初始化管理员, 启动. 初次设置管理员密码至少 12 个字符.
4. 浏览器打开 http://localhost:8080, 或已配置的 HTTPS PUBLIC_URL. 先验证登录及用户权限, 再用测试邮箱分别完成 OAuth, 收发和审核测试.
5. 如需要 Office 或 AI, 显式配置并单独验证. 保留安装和运行日志.

验证边界: Windows Server 2022 (Python 3.12, 3.13) 原生启动器, Linux Docker 实际构建与部署, Linux 后端及真实 Chromium 回归均通过. 真实 Gmail, Outlook 及 AI 服务仍未联调; Windows 10/11 桌面环境未单独实测. 详见 TEST-REPORT.txt.  硬件值为建议, 不是实测最低要求.

实际运行截图

以下为实际应用浏览器截图 (测试数据), 不是 Windows 或 Docker 安装过程截图.

图片: 登录页面 (docs/screenshots/login.png)

图片: 统一收件箱 (docs/screenshots/inbox.png)

图片: LibreOffice 版式预览 (docs/screenshots/office-preview.png)

当前版本验证

本说明适用于 v0.9.7. 完整自动化回归: 64 项 Python 测试, 11 项 JavaScript 测试, 8 个真实 Chromium 浏览器场景 (包含旧版正文测量回退)及 4 个跨平台任务均通过. Windows Server 2022 Python 3.12/3.13 各通过 25 项源码测试及 3 项解压包启动器测试; Linux Docker 实际构建, 初始化, 登录, 非 root 运行, LibreOffice 及重建后草稿保留均通过. Gmail/Outlook OAuth, 收发及 AI 使用模拟接口; 未连接真实邮箱或 AI 服务, 未进行真实 Windows 桌面系统通知弹窗验证, Windows 10/11 单独实测或生产安全审计. 详见 TEST-REPORT.txt.


开发分支新增可选 Web Push 后台通知及 PWA 安装支持, 正式版 v0.9.7 暂不包含此功能. 详见 README-PWA.txt.
