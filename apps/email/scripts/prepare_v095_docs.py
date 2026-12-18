"""Finalize v0.9.5 documentation, retaining historical feature notes."""
from pathlib import Path
import re
root=Path(__file__).resolve().parents[1]
status='Windows Server 2022 (Python 3.12、3.13) 原生启动器、Linux Docker 实际构建与部署、Linux 后端及真实 Chromium 回归均通过。真实 Gmail、Outlook 及 AI 服务仍未联调；Windows 10/11 桌面环境未单独实测。详见 TEST-REPORT.txt。'
intro='以下为 v0.9.5 实际程序运行截图，采用 Chromium、FastAPI 和临时 SQLite 测试数据库。邮件、账号与附件均为测试数据，不是系统安装过程截图，未连接真实邮箱。'
images=[('recipient-chips','收件人地址色块'),('appearance-dark-settings','暗黑模式设置'),('dark-compose','暗黑模式编辑邮件'),('appearance-custom','自定义外观'),('mobile-compose','移动端编辑')]
def gallery(items,prefix='docs/screenshots/'):
    return '\n'.join('**'+label+'**\n\n!['+label+']('+prefix+name+'.png)\n' for name,label in items)
def replace_line(s,pattern,value):return re.sub(pattern,value,s,flags=re.M)
for p in [*root.glob('README*.md'),root/'docs/README.md']:
    s=p.read_text(encoding='utf-8')
    s=re.sub(r'^(# [^\n]*?)v0\.9\.4',r'\g<1>v0.9.5',s,count=1,flags=re.M)
    s=replace_line(s,r'^以下为实际程序浏览器截图，使用测试邮件和临时数据库。.*$',intro)
    s=s.replace('开发版新增收件人地址色块、暗黑模式、定时切换及自定义外观，详见 [收件人和外观设置](README-Appearance.md)。此前的截图和部署包仍为上一发布版本。','v0.9.5 新增收件人地址色块、暗黑模式、定时切换及自定义外观，详见 [收件人和外观设置](README-Appearance.md)。')
    n=p.name
    if p.parent==root/'docs':
        s=replace_line(s,r'^各说明文档的图片.*$','29 张实际运行截图采用相对路径，可离线阅读。图片均为 v0.9.5 实际程序使用测试数据拍摄；上传速度采用测试限速，真实浏览器中断及续传测试已通过。')
        s=s.replace('## 截图总览','- [README-Appearance.md](../README-Appearance.md)：收件人色块、暗黑模式及外观设置。\n\n## 截图总览')
        s+='\n'+gallery(images,'screenshots/')
    elif n=='README.md':
        s=s.replace('可自行部署的开发预览版。','可自行部署的 v0.9.5 版本。').replace('v0.9.4 新增个人','v0.9.5 新增收件人智能地址色块、暗黑模式与自定义外观，并修复 Windows 安装初始化问题。详见 [外观设置](README-Appearance.md)。\n\nv0.9.4 新增个人')
        s=s.replace('Windows 10/11 64 位需','Windows Server 2022 64 位（已验证）或 Windows 10/11 64 位（未单独实测）需').replace('v0.9.4 保留 v0.9.3 的配色和栏目布局。','保留默认浅色布局及透明图标，支持暗黑、跟随设备、定时切换及自定义外观。')
        s=s.replace('本版是开发预览，不是生产版本。','本版已通过自动化回归，尚未完成生产安全审计及真实邮箱联调。').replace('真实 OAuth、服务商接口和 Docker 构建尚未在本次环境中实测；没有向任何账户发送邮件。','OAuth 和服务商接口为模拟测试；Docker 构建及 Windows Server 2022 启动器已通过验证，没有向真实邮箱发送邮件。')
        s=s.replace('## 当前限制','## 验证结果\n\n'+status+'\n\n## 当前限制').replace('GitHub 仓库中的 packages 目录提供两个平台 ZIP；','GitHub [v0.9.5 Release](https://github.com/SkyskiTown/Skyski-Shared-Email/releases/tag/v0.9.5) 和 packages 目录提供两个平台 ZIP；')
        s+='\n'+gallery(images[:4])
    elif n=='README.en.md':
        s=s.replace('Development preview; not a verified production release.','Version 0.9.5 passed automated regression; production security audit and live mailbox integration remain pending.').replace('Validate live Gmail and Outlook integration and real Windows/Docker deployments.','Validate live Gmail, Outlook and AI integration and long-running operation.').replace('64-bit Windows 10/11 and','64-bit Windows Server 2022 (tested) or Windows 10/11 (not separately tested) and')
        s=s.replace('Native Windows and Docker deployment and live mailbox integration remain unverified.','Windows Server 2022 native launcher (Python 3.12/3.13), Docker build and deployment, and real Chromium scenarios passed. Live mail and AI integrations remain unverified.').replace('All screenshots were recaptured after removing circular logo clipping, using the actual backend;','All screenshots were captured from v0.9.5 using the actual backend;')
        s=s.replace('- v0.9.4: Personal/shared templates, HTML stationery and auto-growing header fields.','- v0.9.4: Personal/shared templates, HTML stationery and auto-growing header fields.\n- v0.9.5: Recipient chips, dark/system/scheduled appearance, custom palettes and Windows initialization fixes.')
        s=replace_line(s,r'^Development: recipient address chips.*$','Version 0.9.5 adds recipient address chips and per-browser appearance controls. See README-Appearance.md.')
        s+='\n'+gallery([(a,b) for (a,_),b in zip(images,['Recipient chips','Dark appearance settings','Dark compose view','Custom appearance','Mobile compose'])])
    elif n=='README-Appearance.md':
        s=s.replace('（开发版）','（v0.9.5）')
        s=replace_line(s,r'^本次是 develop 开发提交.*$',status)
        s+='\n## 实际运行截图\n\n'+intro+'\n\n'+gallery(images)
    elif n=='README-Windows.md':
        s=s.replace('Windows 10 / 11（64 位）。','Windows Server 2022（64 位，已验证）；Windows 10 / 11（64 位，未单独实测）。').replace('Windows 原生部署预览版','Windows 原生部署版')
        s=replace_line(s,r'^测试说明见 TEST-Windows.*$','Windows Server 2022 的 Python 3.12、3.13 源码及解压部署包启动器测试均通过。尚未逐项人工双击 CMD，真实邮箱授权收发未联调。详见 TEST-Windows.txt。')
    elif n=='README-Docker.md':
        s=replace_line(s,r'^使用原 .*?命名数据卷.*$','保留原 inbox-data 命名数据卷及 .env，容器内数据路径 /data。应一起备份数据库及加密密钥。Docker 实际构建、管理员初始化、启动、登录、非 root 运行、LibreOffice 可执行文件及重建后草稿数据保留均通过验证。截图不是 Docker 安装过程。')
    elif n=='README-Requirements.md':
        s=s.replace('Windows 10/11 64 位（建议使用仍获安全更新的版本）','Windows Server 2022 64 位（已验证）；Windows 10/11 64 位（未单独实测）')
        s=replace_line(s,r'^验证边界：.*$','验证边界：'+status+' 硬件值为建议，不是实测最低要求。')
    elif n=='README-Interface.md':
        s=replace_line(s,r'^本说明采用 Chromium.*$',intro+'\n\n'+status+' 收件正文继续采用安全的纯文本显示。')
        s+='\n'+gallery(images)
    elif n=='README-Attachments.md':
        s=replace_line(s,r'^本版本为开发预览版.*$',status)
    elif n=='README-Cache-Upload.md':
        s=replace_line(s,r'^测试采用临时数据库、模拟邮件服务.*$',status+' 实际浏览器上传中断与恢复已通过。')
    elif n=='README-Large-Preview.md':
        s=replace_line(s,r'^本版在 Linux 环境执行自动化测试.*$',status+' Outlook 大附件及远端传输使用模拟服务。')
    elif n=='README-Resume-Office.md':
        s=replace_line(s,r'^实际 LibreOffice 转换在 Linux.*$','Linux 实际 LibreOffice 转换及真实浏览器断点续传均通过。Outlook 远端续传和发件采用模拟接口，实际会话兼容性仍需验证。'+status)
    elif n=='README-Rules.md':
        s=s.replace('当前容器的 Chromium 拒绝访问本机测试地址，完整浏览器端到端测试未完成。','真实 Chromium 已直接访问本地 HTTP 测试服务，分类规则、自动保存、导航保存及附件中断恢复均通过。')
    elif n=='README-Templates.md':
        s=s.replace('开发预览)','正式版)').replace('v0.9.4 已发布至 GitHub，尚未进行真实邮箱或 Windows、Docker 实机部署测试。',status).replace('41 项 Python 测试','58 项 Python 测试').replace('通过测试桥接验证','通过直接 HTTP 访问验证')
    elif n=='README-Stationery.md':
        s=s.replace('# HTML 邮件信纸预览版','# HTML 邮件信纸（v0.9.5）').replace('该功能已包含在 GitHub v0.9.4 中。','该功能已包含在 v0.9.5 中。')
    elif n=='README-Upload-Speed.md':
        s=replace_line(s,r'^已执行 Python 回归及 JavaScript 模拟测试.*$','Python、JavaScript 及真实 Chromium 上传速率测试通过。测试限速不代表真实远端传输性能。'+status)
    elif n=='README-Workflow.md':
        s=replace_line(s,r'^v0\.9\.4 的 Python 回归测试.*$','Python 58/58、JavaScript 10/10 通过。'+status)
    p.write_text(s.rstrip()+'\n',encoding='utf-8')
    t=re.sub(r'^#{1,6} ','',s,flags=re.M)
    t=re.sub(r'!\[([^]]*)\]\(([^)]+)\)',r'图片: \1 (\2)',t)
    t=re.sub(r'\[([^]]+)\]\(([^)]+)\)',r'\1 (\2)',t)
    t=re.sub(r'^'+chr(96)*3+r'[^\n]*$','',t,flags=re.M).replace('**','').replace(chr(96),'')
    t=t.translate(str.maketrans({'，':', ','。':'. ','；':'; ','：':': ','（':' (','）':')','！':'!','？':'?','、':', '}))
    p.with_suffix('.txt').write_text(t.rstrip()+'\n',encoding='utf-8')
(root/'TEST-REPORT.txt').write_text('''Skyski v0.9.5 完整回归验证
已验证功能基线: 17a3fbbd2092ef29b3207bc19ab2981c0a663b9f
通过记录: https://github.com/SkyskiTown/Skyski-Shared-Email/actions/runs/46786147635
Linux Python: 58/58; JavaScript: 10/10.
6 组真实 Chromium 端到端测试全部通过, 直接 HTTP 访问实际后端.
Windows Server 2022 Python 3.12: 19 项源码及 3 项解压包测试通过.
Windows Server 2022 Python 3.13: 19 项源码及 3 项解压包测试通过.
Linux Docker: 实际构建、初始化、登录、非 root 运行、LibreOffice、重建容器后保留草稿.
模拟 OAuth: 权限、state、凭据加密、令牌刷新、分页、去重与退出.
实际浏览器: 邮件列表、预览缓存、Office 版式、规则、草稿、上传中断续传、模板、信纸、地址色块、外观设置、定时切换、用户隔离及移动端.
未验证真实 Gmail/Outlook 收发、真实 AI 服务、Windows 10/11 桌面、人工逐项双击 CMD、生产安全审计.
发布流程再次运行回归、生成 29 张截图并校验部署包.
''',encoding='utf-8')
(root/'TEST-Windows.txt').write_text('''Skyski v0.9.5 Windows 原生部署验证
Windows Server 2022 64 位, Python 3.12 与 3.13.
两种 Python 分别通过 19 项源码及 3 项解压包测试.
UTF-8 配置、管理员初始化、密码确认、重复安装保留数据、启动、状态、重复启动保护、登录及停止均已验证.
未单独实测 Windows 10/11 桌面, 未人工逐项双击 CMD 或真实邮箱联调.
记录: https://github.com/SkyskiTown/Skyski-Shared-Email/actions/runs/46786147635
''',encoding='utf-8')
