"""Finalize every current guide after the full v0.9.7 regression and screenshot run."""
from pathlib import Path
import os,re
root=Path(__file__).resolve().parents[1]
run='https://github.com/SkyskiTown/Skyski-Shared-Email/actions/runs/'+os.environ['GITHUB_RUN_ID']
security='v0.9.7 新增用户停用和恢复、管理员重置临时密码及强制修改、TOTP 二步验证与一次性恢复码，以及浏览器原生新邮件通知。修复草稿切换时序，保存未完成时暂时锁定旧编辑器，保存失败则恢复编辑并保留内容。'
notice='登录后打开“系统设置”，点击“启用浏览器通知”，在浏览器权限提示中选择允许。收到新邮件后，已登录网页自动调用浏览器原生通知，不需要独立的网页通知中心；点击通知可打开邮件。需 HTTPS（本机 localhost 除外），并保留至少一个已登录网页；尚未实现关闭全部网页后的 Web Push。实际通知延迟取决于邮箱同步周期及浏览器、系统设置。'
upgrade='升级前应停止服务，并完整备份原 data 目录（Docker 为原数据卷）、其中的 token.key 及 .env。新版本启动时自动新增账户安全字段及通知表，保留已有用户、邮件、草稿与记录；原有账号默认不启用二步验证。没有新增生产依赖或邮箱授权范围。不得直接使用旧版继续操作已升级数据库，以免绕过新版账户安全限制；如需回退，应恢复升级前的完整备份。'
coverage='完整自动化回归：64 项 Python 测试、11 项 JavaScript 测试、8 个真实 Chromium 浏览器场景（包含旧版正文测量回退）及 4 个跨平台任务均通过。Windows Server 2022 Python 3.12/3.13 各通过 25 项源码测试及 3 项解压包启动器测试；Linux Docker 实际构建、初始化、登录、非 root 运行、LibreOffice 及重建后草稿保留均通过。Gmail/Outlook OAuth、收发及 AI 使用模拟接口；未连接真实邮箱或 AI 服务，未进行真实 Windows 桌面系统通知弹窗验证、Windows 10/11 单独实测或生产安全审计。详见 TEST-REPORT.txt。'
imgs=[('user-management','管理员用户管理'),('account-security','账户安全与二步验证'),('browser-notifications','浏览器通知权限设置')]
def gallery(items,prefix='docs/screenshots/'):
    return '\n'.join('**'+label+'**\n\n!['+label+']('+prefix+name+'.png)\n' for name,label in items)
def insert_before(s,anchor,addition):
    assert anchor in s,anchor
    return s.replace(anchor,addition.rstrip()+'\n\n'+anchor,1)
def remove_dev(s):
    return '\n'.join(l for l in s.splitlines() if not l.startswith(('开发版新增账户停用','Development branch: account disable/reactivation')))
def plain(s):
    # Keep code exactly as written. Convert prose punctuation and Markdown links only outside code.
    out=[];fenced=False
    punctuation=str.maketrans({'，':', ','。':'. ','；':'; ','：':': ','（':' (','）':')','！':'!','？':'?','、':', ','“':'"','”':'"','‘':"'",'’':"'",'（':' (','）':')'})
    for l in s.splitlines():
        if l.lstrip().startswith(chr(96)*3):
            fenced=not fenced;continue
        if fenced:out.append(l);continue
        if re.fullmatch(r'\s*\|[\s:|\-]+\|\s*',l):continue
        if l.lstrip().startswith('|') and l.rstrip().endswith('|'):
            l=' | '.join(x.strip() for x in l.strip().strip('|').split('|'))
        l=re.sub(r'^#{1,6}\s+','',l)
        l=re.sub(r'!\[([^]]*)\]\(([^)]+)\)',r'图片: \1 (\2)',l)
        l=re.sub(r'\[([^]]+)\]\(([^)]+)\)',r'\1 (\2)',l)
        l=l.replace('**','')
        parts=l.split(chr(96))
        l=''.join(part.translate(punctuation) if i%2==0 else part for i,part in enumerate(parts))
        out.append(l.rstrip())
    return re.sub(r'\n{3,}','\n\n','\n'.join(out)).rstrip()+'\n'
guides=sorted(root.glob('README*.md'))+[root/'docs/README.md']
for p in guides:
    n=p.name;s=remove_dev(p.read_text(encoding='utf-8'))
    s=re.sub(r'^(# [^\n]*?)v0\.9\.6',r'\g<1>v0.9.7',s,count=1,flags=re.M)
    s=s.replace('以下为 v0.9.6 实际程序运行截图','以下为 v0.9.7 实际程序运行截图').replace('v0.9.6 实际程序使用测试数据','v0.9.7 实际程序使用测试数据').replace('31 张实际运行截图','34 张实际运行截图')
    s=s.replace('58 项 Python 测试、10 项 JavaScript 测试','64 项 Python 测试、11 项 JavaScript 测试').replace('58/58','64/64').replace('10/10','11/11')
    s=s.replace('可自行部署的 v0.9.6 版本','可自行部署的 v0.9.7 版本').replace('[v0.9.6 Release]','[v0.9.7 Release]').replace('/releases/tag/v0.9.6','/releases/tag/v0.9.7')
    if p.parent==root/'docs':
        s=insert_before(s,'## 截图总览','- [README-Security.md](../README-Security.md)：用户停用和恢复、密码重置、二步验证、浏览器原生通知的设置及验证。')
        s+='\n\n'+gallery(imgs,'screenshots/')
    elif n=='README.md':
        s=insert_before(s,'v0.9.6：',security+'\n\n详见 [用户管理与账户安全](README-Security.md)。')
        s=s.replace('3. 增加用户停用和密码重置、实时通知及分页；增加规则预览、历史邮件批量处理及更完整的分类筛选。','3. 增加关闭全部网页后的 Web Push、分页、规则预览、历史邮件批量处理及更完整的分类筛选；完善账户恢复流程。')
        s=s.replace('- 用户登录、管理员创建账户、普通用户/主管/管理员权限；各自的已读状态、领取锁定、分配任务、内部留言、完成及本地归档及取消归档。','- 用户登录、管理员创建和停用账户、重新启用、重置密码、强制修改密码及 TOTP 二步验证；保留处理人员、主管与管理员权限。各用户拥有独立已读状态，并支持领取、分配、留言、完成、本地归档及取消归档。')
        s=insert_before(s,'- 发送新邮件、回复','- 浏览器原生新邮件通知：用户授权后自动通知，去重邮件不会重复提醒，实时更新不会覆盖正在编辑的草稿。')
        s=s.replace('界面每 12 秒刷新列表，尚未实现 WebSocket；列表最多显示 300 条，可搜索。尚未提供自动发送队列、手动拆分或用户停用界面。','界面通过 SSE 更新列表，另保留每 12 秒刷新作为回退；列表最多显示 300 条，可搜索，尚未分页。浏览器通知要求 HTTPS 或 localhost，并需要至少一个已登录网页；尚未实现 Web Push、自动发送队列或手动拆分。')
        s=insert_before(s,'## 草稿审核与 AI 辅助处理','## 用户管理与账户安全\n\n'+notice+'\n\n管理员可停用或恢复其他账户、设置临时密码并撤销旧会话；用户可自行修改密码、启用二步验证及保存恢复码。详见 [账户安全使用说明](README-Security.md)。')
        s=insert_before(s,'## 数据与安全','## 从 v0.9.6 升级\n\n'+upgrade)
        s=s.replace('pip install -r requirements.txt\npip install pytest httpx','pip install -r requirements-test.txt')
        s=s.replace('Windows Server 2022 (Python 3.12、3.13) 原生启动器、Linux Docker 实际构建与部署、Linux 后端及真实 Chromium 回归均通过。真实 Gmail、Outlook 及 AI 服务仍未联调；Windows 10/11 桌面环境未单独实测。详见 TEST-REPORT.txt。',coverage)
        s+='\n\n'+gallery(imgs)
    elif n=='README.en.md':
        s=s.replace('Version 0.9.6 passed automated regression','Version 0.9.7 passed automated regression').replace('captured from v0.9.6','captured from v0.9.7')
        s=s.replace('- v0.9.6: Auto-growing/shrinking message and template bodies; corrected dark/custom button states.','- v0.9.6: Auto-growing/shrinking message and template bodies; corrected dark/custom button states.\n- v0.9.7: Account suspension/reactivation, administrator password reset with mandatory password change, TOTP and recovery codes, native browser new-mail notifications, and protected draft navigation.')
        s=s.replace('Validate live Gmail, Outlook and AI integration and long-running operation.','Validate live Gmail, Outlook and AI integration, long-running operation, production security, pagination and background Web Push.')
        s=s.replace('This English overview is an archival summary, not a complete translation of the Chinese manual.','This English overview summarizes the current release. The Chinese guides provide detailed deployment and feature instructions.')
        s=insert_before(s,'## Actual browser screenshots','## Account administration and security\n\nAdministrators can suspend/reactivate other accounts or reset their passwords. Existing sessions are revoked; users must change temporary passwords before accessing mail. Password resets do not disable TOTP. Every account can enable authenticator-based TOTP (six digits, 30 seconds), save eight single-use recovery codes, regenerate recovery codes, and disable TOTP with password and a valid second factor. Manual secret entry is supported; online administrative removal of TOTP is not provided.\n\n## Browser notifications\n\nOpen System Settings and select Enable browser notifications, then allow the browser’s native site permission prompt. Newly received deduplicated email triggers a native notification, with no separate in-page notification center. The notification contains no subject, sender or body; clicking opens the corresponding email. HTTPS or localhost and an open authenticated page are required; background Web Push after closing all pages is not implemented. Delivery also depends on the mail synchronization interval and operating system settings.\n\n## Upgrade and verification\n\nStop the service and back up the data directory or original Docker volume, token.key and .env. New account fields and notification tables are created automatically; existing users do not need to be recreated. Do not downgrade against a migrated database; restore the pre-upgrade backup instead. No new production dependencies or provider authorization scopes are required.\n\n64 Python tests, 11 JavaScript tests, eight real Chromium scenarios and four cross-platform jobs passed. Windows Server 2022 (Python 3.12 and 3.13) passed 25 source and three extracted-package tests per version. Docker build and container replacement were exercised. Live mail/AI, actual desktop notification display on Windows, manual CMD double-clicks and independent production security audit remain unverified. See TEST-REPORT.txt and [account security guide (Chinese)](README-Security.md).')
        s+='\n\n'+gallery([(imgs[0][0],'User management'),(imgs[1][0],'Account security'),(imgs[2][0],'Browser notification settings')])
    elif n=='README-Security.md':
        s=s.replace('（开发版）','（v0.9.7）').replace('至少12字符','至少 12 个字符').replace('生成8个','生成 8 个').replace('六位、30秒','六位、30 秒')
        s=s.replace('当前开发分支新增 API、实际双浏览器及跨平台回归测试，结果以 GitHub Actions 为准，尚未发布正式部署包。',coverage)
        s=insert_before(s,'## 升级与验证','## 实际运行截图\n\n以下截图来自实际 Chromium 与本地测试服务。浏览器设置项显示真实授权状态，不是操作系统通知弹窗截图。恢复码及密钥未拍摄。\n\n'+gallery(imgs))
        s+='\n\n'+upgrade+'\n'
    elif n=='README-Interface.md':
        s=s.replace('没有新增生产依赖、数据库表或邮箱授权权限。','从旧版升级到 v0.9.7 时会自动新增账户安全字段与通知表，但没有新增生产依赖或邮箱授权权限。')
        s=s.replace('从 v0.9.1 升级时','从旧版本升级时')
        s=insert_before(s,'## 升级','## 用户管理和通知\n\n'+notice+'\n\n管理员的用户管理页面可创建、停用、恢复用户及重置密码；所有用户可在系统设置中打开账户安全。草稿正在保存时暂时禁止切换编辑器，保存失败后保留内容。详见 [账户安全](README-Security.md)。')
        s+='\n\n'+gallery(imgs)
    elif n=='README-Requirements.md':
        s=insert_before(s,'## 六、安装及验证清单','- 浏览器通知：需要 HTTPS 或 localhost、浏览器支持 Notifications API 与 Service Worker，并由用户授权；代理应关闭 SSE 缓冲并允许长连接。至少保留一个已登录网页；普通 HTTP 服务器地址不能保证支持通知。TOTP 需要服务器及身份验证器时钟准确。详见 [账户安全](README-Security.md)。')
    elif n in ('README-Windows.md','README-Docker.md'):
        anchor='## 版本和测试范围' if n=='README-Windows.md' else '## 数据保存与验证范围'
        s=insert_before(s,anchor,'## v0.9.7 升级及账户安全\n\n'+upgrade+'\n\n'+notice+'\n\n反向代理应禁用 SSE 响应缓冲并允许长连接。具体账户操作见 [账户安全说明](README-Security.md)。')
        if n=='README-Windows.md':
            s=s.replace('Windows Server 2022 的 Python 3.12、3.13 源码及解压部署包启动器测试均通过。','Windows Server 2022 的 Python 3.12、3.13 各通过 25 项源码及 3 项解压部署包启动器测试。')
    elif n=='README-Workflow.md':
        s=s.replace('真实 Gmail、Outlook 与 AI 服务联调，Windows 实机及 Docker 部署测试，','真实 Gmail、Outlook 与 AI 服务联调，Windows 桌面通知显示及长期部署验证，')
        s=insert_before(s,'## AI 功能与配置','## 账户停用与草稿处理\n\n停用用户会撤销旧会话，但不会删除其邮件、草稿或历史记录。主管或管理员可重新分配待处理邮件，新负责人可按原流程接管关联草稿；没有关联邮件的草稿尚不支持转移。切换编辑器时应等待保存完成，若保存失败，可继续编辑或明确选择放弃。详见 [账户安全](README-Security.md)。')
    elif n=='README-Rules.md':
        s=insert_before(s,'## 从 v0.2.0 升级','账户停用后，自动规则不会把新邮件分配给该用户。草稿切换时，系统会暂时锁定旧编辑区以等待保存完成；保存失败时可恢复编辑，避免覆盖未保存内容。详见 [账户安全](README-Security.md)。')
    elif n=='README-Cache-Upload.md':
        s=s.replace('在“用户管理”中点击“清理附件预览缓存”','在“用户管理”中打开“新建用户”页面，再点击“清理附件预览缓存”')
    elif n=='README-Stationery.md':
        s=s.replace('该功能已包含在 v0.9.5 中。','该功能自 v0.9.4 起提供，在当前版本中继续保留。')
    elif n=='README-Templates.md':
        s=s.replace('示例模板是测试数据，不会自动创建到生产数据库。','示例模板是测试数据，不会自动创建到生产数据库。正文自动扩展与草稿切换保存保护适用于邮件编辑；当前版本完整测试结果见 TEST-REPORT.txt。')
    # Keep historic version headings and release history; annotate every current guide.
    if n not in ('README.md','README.en.md','README-Security.md') and p.parent!=root/'docs':
        s+='\n\n## 当前版本验证\n\n本说明适用于 v0.9.7。'+coverage+'\n'
    s=re.sub(r'\n{3,}','\n\n',s).rstrip()+'\n'
    p.write_text(s,encoding='utf-8')
    p.with_suffix('.txt').write_text(plain(s),encoding='utf-8')
# Reports record tests already run successfully by the required reusable workflow.
report='''Skyski v0.9.7 完整回归验证
本次完整回归及正式发布记录: '''+run+'''
Linux Python: 64/64; JavaScript: 11/11; 真实 Chromium 场景: 8/8; 跨平台任务: 4/4.
账户安全: 创建及角色权限, 停用/恢复, 会话撤销, 强制修改临时密码, TOTP 启用/登录/关闭, 恢复码一次性使用, 验证码防重放及过期限制.
原生浏览器通知: 真实 Chromium Notifications API 和 Service Worker 通知生成, 授权/拒绝, 去重, 点击消息路由及草稿保留. 未实测实际操作系统桌面弹窗.
邮件及界面: 收件去重, 领取/分配/归档, 草稿保存/审核/发件, 导航保存保护, 模板, 信纸, 收件人标签, 主题和正文自动增高缩回, 旧浏览器测量回退, 外观、定时切换、移动布局, 附件预览/缓存/分片续传, 自定义规则.
Windows Server 2022 Python 3.12 与 3.13: 各 25 项源码及 3 项解压包启动器测试.
Linux Docker: 实际镜像构建、初始化、登录、非 root、LibreOffice、重建容器后数据保留.
Gmail/Outlook OAuth、令牌刷新、分页、去重及 AI/发件使用模拟服务.
34 张实际运行截图, 3 张兼容路径副本, 1 张原始图标. 两套部署包源码、文档及图片一致性校验和 SHA-256.
未验证真实 Gmail/Outlook 收发、真实 AI 服务、Windows 10/11 桌面、Windows 原生系统通知显示、人工逐项双击 CMD、生产安全审计或关闭全部网页后的通知.
'''
(root/'TEST-REPORT.txt').write_text(report,encoding='utf-8')
(root/'TEST-Windows.txt').write_text('''Skyski v0.9.7 Windows 原生部署验证
Windows Server 2022 64 位, Python 3.12 与 3.13.
各 25 项源码及 3 项解压部署包启动器测试通过.
管理员初始化、UTF-8 配置、重复安装、启动、状态、重复启动保护、登录及停止已验证. 账户安全及收件人后端测试已验证.
未单独实测 Windows 10/11 桌面, 未人工逐项双击 CMD、真实邮箱联调或 Windows 原生通知显示.
本次记录: '''+run+'\n',encoding='utf-8')
# Validate all paired guides and image paths; fail publication if any referenced image is absent.
for p in guides:
    assert p.with_suffix('.txt').exists(),p
    content=p.read_text(encoding='utf-8')
    assert '开发版新增账户停用' not in content and 'Development branch: account disable/reactivation' not in content,p
    for name in re.findall(r'!\[[^]]*\]\(([^)]+)\)',content):
        assert (p.parent/name).is_file(),(p,name)
assert len(list((root/'docs/screenshots').glob('*.png')))==34
print('PASS: revised',len(guides),'Markdown/TXT guide pairs, reports, screenshot references and version consistency')
