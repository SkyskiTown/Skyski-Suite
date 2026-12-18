邮件模板 (v0.9.7 正式版)

部署前请先阅读 安装前提与环境依赖 (README-Requirements.md).

在新建或回复邮件时, 点击正文上方的"邮件模板"按钮, 即可选择, 预览或新建模板. 模板可设置适用于新建, 回复或两者; 也可将当前邮件正文另存为模板. 转发时可选用新建邮件模板, 原文仍会保留.

个人模板仅创建人可访问和管理; 管理员可创建和管理全员共享模板. 模板可以编辑或停用, 停用不会改变已有邮件. 模板管理和选用均记录操作者. 模板正文插入当前光标位置, 不覆盖现有正文; 仅新邮件主题为空时自动填入模板主题. 不会改变收件人, 邮箱或附件, 不会自动发送. 应用模板后沿用草稿自动保存和审核机制. 模板支持纯文本及固定结构的 HTML 信纸; 不支持动态变量或模板自带附件. 详见 HTML 邮件信纸 (README-Stationery.md). 共享前请检查模板中的客户或个人资料.

部署升级前备份 data 和 .env, 保留配置; 程序启动时自动创建 mail_templates 表. 没有新增依赖. Windows Server 2022 (Python 3.12, 3.13) 原生启动器, Linux Docker 实际构建与部署, Linux 后端及真实 Chromium 回归均通过. 真实 Gmail, Outlook 及 AI 服务仍未联调; Windows 10/11 桌面环境未单独实测. 详见 TEST-REPORT.txt.

测试: 64 项 Python 测试, 11 项 JavaScript 测试通过; Chromium 使用实际 FastAPI 后端和临时 SQLite 数据库, 通过直接 HTTP 访问验证模板新建, 选用, 正文保存及回复原主题保留. 示例模板是测试数据, 不会自动创建到生产数据库. 正文自动扩展与草稿切换保存保护适用于邮件编辑; 当前版本完整测试结果见 TEST-REPORT.txt.

实际运行截图

以下为 v0.9.7 实际程序运行截图, 采用 Chromium, FastAPI 和临时 SQLite 测试数据库. 邮件, 账号与附件均为测试数据, 不是系统安装过程截图, 未连接真实邮箱.

模板选择与预览

图片: 模板选择与预览 (docs/screenshots/template-02-select-template.png)

新建/编辑模板

图片: 新建/编辑模板 (docs/screenshots/template-04-template-edit.png)

回复邮件套用模板

图片: 回复邮件套用模板 (docs/screenshots/template-06-reply-applied.png)

v0.9.6 更新

正文输入框默认保留 140px 最小高度, 输入或粘贴长文时自动向下增高, 删除内容时自动缩回, 不设固定最大高度; 由整个邮件编辑区域滚动. 新建, 回复, 转发, 重新编辑草稿和模板编辑均适用. 窗口宽度及字号变化时重新适应. 正文的真实换行, 自动保存, 审核及发送逻辑不变.

正文自动增高

图片: 正文自动增高 (docs/screenshots/header-body-expanded.png)

正文自动缩回

图片: 正文自动缩回 (docs/screenshots/header-body-collapsed.png)

当前版本验证

本说明适用于 v0.9.7. 完整自动化回归: 64 项 Python 测试, 11 项 JavaScript 测试, 8 个真实 Chromium 浏览器场景 (包含旧版正文测量回退)及 4 个跨平台任务均通过. Windows Server 2022 Python 3.12/3.13 各通过 25 项源码测试及 3 项解压包启动器测试; Linux Docker 实际构建, 初始化, 登录, 非 root 运行, LibreOffice 及重建后草稿保留均通过. Gmail/Outlook OAuth, 收发及 AI 使用模拟接口; 未连接真实邮箱或 AI 服务, 未进行真实 Windows 桌面系统通知弹窗验证, Windows 10/11 单独实测或生产安全审计. 详见 TEST-REPORT.txt.
