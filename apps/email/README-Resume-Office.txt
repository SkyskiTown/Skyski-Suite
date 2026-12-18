协作邮件中心 v0.9.7 - Office 版式, 转发附件及断点续传

部署前请先阅读 安装前提与环境依赖 (README-Requirements.md).

一, Office 版式预览

支持 DOCX, XLSX, PPTX. 程序在服务器本地使用 LibreOffice 将文件转换为 PDF, 再将对应页面渲染为 PNG. 可查看文字, 表格, 图表, 图片及分页. Excel 按文档打印设置分页, PowerPoint 按幻灯片分页, 不是可编辑的 Office 网页. 缺少原字体, 复杂公式, 特殊动画, 页面设置等可能导致与 Microsoft Office 不一致. 最多转换前 100 页, 单文件 25 MiB. 每页预览可使用服务器缓存, 详见 预览缓存说明 (README-Cache-Upload.md).

Windows:

1. 从 https://www.libreoffice.org/download/download-libreoffice/ 安装 Windows 版 LibreOffice.
2. 停止程序, 双击 Configure.cmd 打开 .env, 添加以下配置:

OFFICE_LAYOUT_ENABLED=true
SOFFICE_PATH=

3. 如果程序未找到 LibreOffice, 将 SOFFICE_PATH 设置为实际可执行文件的完整路径, 例如:

SOFFICE_PATH=C:\Program Files\LibreOffice\program\soffice.com

4. 双击 Start.cmd, 再打开附件的"在线预览".

Docker: 新版 Dockerfile 已加入 LibreOffice Writer, Calc, Impress 与中日韩字体. 保留旧 .env 及数据卷, 在 .env 中添加 OFFICE_LAYOUT_ENABLED=true, 执行 docker compose up -d --build. 默认关闭完整版式转换; 不启用时仍使用原先的简化文本预览. 如果 LibreOffice 未找到, 同样使用简化预览. Docker 构建需能访问 Debian 软件源.

安全: 该功能处理不可信附件, 启用前应确认服务器环境适合运行文档解析器. 程序为每次转换创建独立临时目录和用户配置, 限制输入, 展开体积, XML, 并发及超时, 拒绝外部关系 (包括部分带超链接的文件), 宏, 嵌入对象及部分外部公式. 预览失败应下载原文件, 在受保护的 Office 环境查看. 独立子进程不是操作系统级沙箱; 应及时更新 LibreOffice, 使用低权限运行账户和网络隔离措施. 未实现杀毒或完整的网络隔离. 文件不会被程序主动上传至第三方预览服务. 旧 DOC/XLS/PPT, 加密文件, 宏格式暂不支持.

二, 转发时继承附件

领取邮件并点击"转发", 程序立即创建草稿并从优先显示的原始 MIME 邮件中复制可识别的附件. Gmail 优先; 如果原附件总大小超过 Gmail 的 20 MiB 且不超过 Outlook 的 25 MiB, 界面会询问是否切换 Outlook. 如果超过 25 MiB 或 20 个文件, 则拒绝创建, 不能静默省略文件. 回复邮件不自动继承原附件.

附件保存至草稿版本 1, 记录文件名, SHA-256 和操作者. 可以手动移除或补充附件; 变更后原审核失效. 重复创建请求使用原有幂等键, 不会重复复制附件. 直接调用发件接口转发原邮件时也必须先有草稿.

转发正文仍是纯文本. 内嵌图片可作为普通附件复制, 不恢复原 HTML 排版. 原 MIME 解析器对嵌套邮件和复杂 multipart 容器的识别仍有限, 不保证完整保留邮件内部结构. 原邮件保持不变.

三, Outlook 大附件断点续传

适用于服务端向 Outlook 上传附件的路径 (编码后的 Outlook 邮件大于 4,000,000 字节时); 不适用于浏览器向本地协作邮件服务器上传附件的路径. 程序持久化原已审核的 MIME, 远端草稿 ID, 附件序号, 已确认偏移量, 待确认分片, 上传会话及到期时间. 原 MIME 和上传会话数据使用原数据库密钥加密, 客户端及审计日志不返回会话 URL. 整个上传过程中保持原邮件处理锁, 不允许更换负责人或重复提交另一封邮件.

1. 如果发件记录显示 upload_paused, 原发件用户应打开该记录, 点击"继续上传". 服务端会检查 Outlook 账户, 远端草稿状态及已有检查点, 从已确认位置继续.
2. 已提交但未确认的分片须通过 Outlook 会话返回的确切位置核实; 最后一段或小附件的结果不明时, 也可通过远端附件清单及原始内容 SHA-256 核对完整附件. 若 Outlook 不支持查询会话, 会话过期, 返回位置不一致或无法核实附件, 则不会盲目跳过或重复追加.
3. 此时可选择"重新开始上传". 程序先确认原远端记录仍是草稿, 删除该草稿并得到成功响应后, 再按原审核版本重新创建和上传. 若无法确认删除结果, 则转为 unknown, 必须由主管核实. 请勿在 Outlook 网页或其他客户端修改, 发送或删除程序创建的远端草稿.
4. 全部附件确认完成后才进入最终发件. 最终请求开始后, 无论网络超时还是程序退出, 系统都不会自动重发; unknown 状态需要主管核对真实邮箱. accepted 仅表示服务商受理请求, 不代表邮件最终送达.

重启后不会自动发送, 原用户需手动点击继续上传. 当前提供已确认字节数, 百分比, 实时速度及预计剩余时间; 详见 实时上传速度 (README-Upload-Speed.md). 跨进程恢复依赖数据库和密钥均完整. 旧版本中已处于 unknown 的发件记录没有检查点, 不能追溯为可续传任务.

四, 升级

停止旧服务, 完整备份 data 目录 (Docker 为原数据卷)和 .env, 包括 token.key 与 SQLite 数据库. 解压新版程序, 保留旧数据与原配置. Windows 重新运行 Install.cmd 再启动; Docker 使用原 Compose 项目及数据卷重新构建. 新表 outlook_upload_jobs 会自动创建, 不要求重新绑定邮箱. Office 功能按上述步骤显式启用. 降级须恢复旧备份, 不能直接用旧程序处理新版续传任务.

五, 参考与验证限制

Microsoft Graph 大附件: https://learn.microsoft.com/en-us/graph/outlook-large-attachments

LibreOffice 命令行: https://help.libreoffice.org/latest/zh-CN/text/shared/guide/start_parameters.html

Linux 实际 LibreOffice 转换及真实浏览器断点续传均通过. Outlook 远端续传和发件采用模拟接口, 实际会话兼容性仍需验证. Windows Server 2022 (Python 3.12, 3.13) 原生启动器, Linux Docker 实际构建与部署, Linux 后端及真实 Chromium 回归均通过. 真实 Gmail, Outlook 及 AI 服务仍未联调; Windows 10/11 桌面环境未单独实测. 详见 TEST-REPORT.txt.

实际运行截图

以下为 v0.9.7 实际程序运行截图, 采用 Chromium, FastAPI 和临时 SQLite 测试数据库. 邮件, 账号与附件均为测试数据, 不是系统安装过程截图, 未连接真实邮箱.

本地 LibreOffice 实际渲染的 DOCX 测试附件

图片: 本地 LibreOffice 实际渲染的 DOCX 测试附件 (docs/screenshots/office-preview.png)

邮件附件栏

图片: 邮件附件栏 (docs/screenshots/attachments.png)

当前版本验证

本说明适用于 v0.9.7. 完整自动化回归: 64 项 Python 测试, 11 项 JavaScript 测试, 8 个真实 Chromium 浏览器场景 (包含旧版正文测量回退)及 4 个跨平台任务均通过. Windows Server 2022 Python 3.12/3.13 各通过 25 项源码测试及 3 项解压包启动器测试; Linux Docker 实际构建, 初始化, 登录, 非 root 运行, LibreOffice 及重建后草稿保留均通过. Gmail/Outlook OAuth, 收发及 AI 使用模拟接口; 未连接真实邮箱或 AI 服务, 未进行真实 Windows 桌面系统通知弹窗验证, Windows 10/11 单独实测或生产安全审计. 详见 TEST-REPORT.txt.
