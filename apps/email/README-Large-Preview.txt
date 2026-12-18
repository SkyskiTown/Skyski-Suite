协作邮件中心 v0.9.7 - Outlook 大附件与在线预览

部署前请先阅读 安装前提与环境依赖 (README-Requirements.md).

下一步计划

进行真实 Gmail, Outlook 和 AI 接口联调, Windows 实机及 Docker 部署测试; 完善备份及恢复功能; 实时上传进度和浏览器断点恢复已实现, 详见 README-Cache-Upload.md.

Outlook 大附件

Gmail 仍为默认发件邮箱. Gmail 附件合计上限为 20 MiB, Outlook 为 25 MiB, 每封邮件最多 20 个附件. 这是程序的限制, 不代表邮箱或收件服务器一定接受该大小. 1 MiB = 1,048,576 字节. 附件编码后会增大, 实际发件限制也受邮箱账号类型和服务商设置影响.

使用方法: 新建邮件或回复, 选择 Outlook, 添加附件, 保存并提交审核. 主管审核通过后, 由负责人确认发送. 无需另行启用分片上传.

程序对编码后不超过 4,000,000 字节的 Outlook 邮件使用原有 MIME 单次发件方式. 超过该值时, 先通过 Graph 创建 MIME 远端草稿, 保留正文和回复相关头字段; 再逐个添加附件. 小于 3,000,000 字节的文件直接添加, 大于等于该值的文件通过 createUploadSession 按最多 3 MiB 的顺序分片上传. 程序检查下一段偏移量和最终上传确认, 全部附件上传完成后才请求发送. 已有 Mail.ReadWrite 和 Mail.Send 权限, 无需新增权限.

大附件发送开始前保存原始已审核 MIME 和加密上传检查点. 分片成功时记录确认的偏移量; 中断后在发件记录中继续上传. 会话过期或位置无法核实, 可重新开始上传 (先确认并删除未发送远端草稿). 最终发送请求开始后禁止再次发送. 详细限制与操作见 续传教程 (README-Resume-Office.md).

Microsoft Graph 的附件上传接口支持单文件最高 150 MB, 但本项目仍采用 25 MiB 总量限制. Microsoft 也记录了共享或委派邮箱的大附件已知问题. 本项目连接一个实际授权的 Outlook 账户, 所有团队用户在本地协作, 未验证委派邮箱场景. 服务端必须能够访问 graph.microsoft.com 和 Outlook 上传会话地址. 上传会话地址仅允许指定的 Microsoft Outlook HTTPS 主机, 不转发 Graph 的 bearer token, 不跟随重定向, 不记录上传会话 URL.

参考: https://learn.microsoft.com/en-us/graph/outlook-large-attachments

在线预览

登录后打开收件, 草稿, 待审核, 历史版本或发件记录, 在附件旁点击"在线预览". 原文件链接仍可下载. 预览不修改附件及审核版本; 预览请求会记入操作审计.

- PDF: 在本地服务器转换为 PNG, 支持翻页, 最多预览前 100 页.
- PNG, JPEG, GIF, WebP, BMP, TIFF: 转换为静态 PNG, 最长边最多 1600 像素; GIF/TIFF 仅显示首帧/首图.
- TXT, CSV, TSV, LOG, JSON, XML, Markdown, HTML, SVG 等: 纯文本显示, 最多前 256 KiB, HTML 和 SVG 不作为活动网页执行.
- DOCX, XLSX, PPTX: 可启用 LibreOffice 原版式 PDF 转换及逐页预览; 未启用或未安装时使用简化文本预览. 不保证与 Microsoft Office 完全一致. 详见 配置说明 (README-Resume-Office.md).
- ZIP, EXE, 旧版 DOC/XLS/PPT, 音视频, 加密或损坏的文件等: 不支持在线预览, 可下载原文件.

单个预览文件上限 25 MiB, 服务器同时最多处理 2 个图像/PDF/Office 渲染任务, 非 Office 单次渲染超时为 18 秒, Office 外层超时为 55 秒. Office ZIP/XML 解析设有展开体积及条目数限制, 禁止外部 XML 实体. 预览使用独立子进程和受限输出; Linux 附加 CPU 和内存上限. 这不是完整的操作系统级沙箱或杀毒方案, Windows 没有上述 Linux 进程资源上限. 应及时更新依赖, 仅向可信团队开放服务. 原附件不会发送给第三方预览服务或 AI.

升级方法

1. 停止旧版程序, 完整备份数据库, data 目录或 Docker 数据卷, 加密密钥及 .env 配置文件.
2. 解压新版程序, 保留旧数据和配置. Windows 应重新运行 Install.cmd 以安装新增依赖, 然后运行 Start.cmd. Docker 应使用相同 Compose 项目名及原数据卷重新构建启动.
3. 启动时会在 outgoing 表中自动增加 remote_draft_id 字段. 原有邮件, 草稿, 用户和附件不需要重新导入. 降级前应恢复升级前备份.
4. 如果使用反向代理, 允许至少 32 MiB 请求体并配置足够的发送请求超时 (分片上传可能需要较长时间). 不要因浏览器超时而反复点击发送, 应先核对发件状态.

验证状态

Windows Server 2022 (Python 3.12, 3.13) 原生启动器, Linux Docker 实际构建与部署, Linux 后端及真实 Chromium 回归均通过. 真实 Gmail, Outlook 及 AI 服务仍未联调; Windows 10/11 桌面环境未单独实测. 详见 TEST-REPORT.txt.  Outlook 大附件及远端传输使用模拟服务.

实际运行截图

以下为 v0.9.7 实际程序运行截图, 采用 Chromium, FastAPI 和临时 SQLite 测试数据库. 邮件, 账号与附件均为测试数据, 不是系统安装过程截图, 未连接真实邮箱.

文本附件在线预览

图片: 文本附件在线预览 (docs/screenshots/text-preview.png)

LibreOffice 版式预览

图片: LibreOffice 版式预览 (docs/screenshots/office-preview.png)

浏览器至服务器的附件上传示例 (非 Outlook 远端传输)

图片: 浏览器至服务器的附件上传示例 (非 Outlook 远端传输) (docs/screenshots/upload-speed.png)

当前版本验证

本说明适用于 v0.9.7. 完整自动化回归: 64 项 Python 测试, 11 项 JavaScript 测试, 8 个真实 Chromium 浏览器场景 (包含旧版正文测量回退)及 4 个跨平台任务均通过. Windows Server 2022 Python 3.12/3.13 各通过 25 项源码测试及 3 项解压包启动器测试; Linux Docker 实际构建, 初始化, 登录, 非 root 运行, LibreOffice 及重建后草稿保留均通过. Gmail/Outlook OAuth, 收发及 AI 使用模拟接口; 未连接真实邮箱或 AI 服务, 未进行真实 Windows 桌面系统通知弹窗验证, Windows 10/11 单独实测或生产安全审计. 详见 TEST-REPORT.txt.
