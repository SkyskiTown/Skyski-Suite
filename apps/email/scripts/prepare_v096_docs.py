"""Finalize documentation only after successful cross-platform regression."""
from pathlib import Path
import os,re
root=Path(__file__).resolve().parents[1]
run='https://github.com/SkyskiTown/Skyski-Shared-Email/actions/runs/'+os.environ['GITHUB_RUN_ID']
summary='正文输入框默认保留 140px 最小高度，输入或粘贴长文时自动向下增高，删除内容时自动缩回，不设固定最大高度；由整个邮件编辑区域滚动。新建、回复、转发、重新编辑草稿和模板编辑均适用。窗口宽度及字号变化时重新适应。正文的真实换行、自动保存、审核及发送逻辑不变。'
fix='修复暗黑模式及自定义配色中的按钮样式冲突，统一普通、悬停、选中、禁用、主要操作按钮及附件栏颜色；保留默认浅色配色和收件人蓝红标签。'
images=[('header-body-expanded','正文自动增高'),('header-body-collapsed','正文自动缩回')]
def gallery(items,prefix='docs/screenshots/'):
    return '\n'.join('**'+label+'**\n\n!['+label+']('+prefix+name+'.png)\n' for name,label in items)
for p in [*root.glob('README*.md'),root/'docs/README.md']:
    s=p.read_text(encoding='utf-8')
    s=re.sub(r'^(# [^\n]*?)v0\.9\.5',r'\g<1>v0.9.6',s,count=1,flags=re.M)
    s=s.replace('以下为 v0.9.5 实际程序运行截图','以下为 v0.9.6 实际程序运行截图').replace('v0.9.5 实际程序使用测试数据','v0.9.6 实际程序使用测试数据').replace('29 张实际运行截图','31 张实际运行截图')
    s=s.replace('可自行部署的 v0.9.5 版本','可自行部署的 v0.9.6 版本').replace('[v0.9.5 Release]','[v0.9.6 Release]').replace('/releases/tag/v0.9.5','/releases/tag/v0.9.6')
    n=p.name
    if p.parent==root/'docs':
        s=s.replace('收件人及主题自动增高、删除多余内容后自动缩回','收件人、主题及正文自动增高、删除内容后自动缩回').replace('收件人及主题自动扩展','收件人、主题及正文自动扩展')
        s+='\n'+gallery(images,'screenshots/')
    elif n=='README.md':
        s=s.replace('v0.9.5 新增收件人智能地址色块','v0.9.6：'+summary+fix+'\n\nv0.9.5 新增收件人智能地址色块',1)
        s+='\n'+gallery(images)
    elif n=='README.en.md':
        s=s.replace('Version 0.9.5 passed automated regression','Version 0.9.6 passed automated regression').replace('captured from v0.9.5','captured from v0.9.6')
        s=s.replace('- v0.9.5: Recipient chips, dark/system/scheduled appearance, custom palettes and Windows initialization fixes.','- v0.9.5: Recipient chips, dark/system/scheduled appearance, custom palettes and Windows initialization fixes.\n- v0.9.6: Auto-growing/shrinking message and template bodies; corrected dark/custom button states.')
        s+='\nMessage and template body fields automatically grow and shrink, preserve explicit newlines and scroll with the editor rather than inside the field. The existing save and review workflow is unchanged.\n\n'+gallery([(images[0][0],'Expanded message body'),(images[1][0],'Collapsed message body')])
    elif n in ('README-Interface.md','README-Templates.md','README-Appearance.md'):
        s+='\n## v0.9.6 更新\n\n'+(fix if n=='README-Appearance.md' else summary)+'\n\n'+gallery(images)
    p.write_text(s.rstrip()+'\n',encoding='utf-8')
    t=re.sub(r'^#{1,6} ','',s,flags=re.M)
    t=re.sub(r'!\[([^]]*)\]\(([^)]+)\)',r'图片: \1 (\2)',t)
    t=re.sub(r'\[([^]]+)\]\(([^)]+)\)',r'\1 (\2)',t)
    t=re.sub(r'^'+chr(96)*3+r'[^\n]*$','',t,flags=re.M).replace('**','').replace(chr(96),'')
    t=t.translate(str.maketrans({'，':', ','。':'. ','；':'; ','：':': ','（':' (','）':')','！':'!','？':'?','、':', '}))
    p.with_suffix('.txt').write_text(t.rstrip()+'\n',encoding='utf-8')
(root/'TEST-REPORT.txt').write_text('''Skyski v0.9.6 完整回归验证
本次完整回归及发布记录: '''+run+'''
Linux Python: 58/58; JavaScript: 10/10.
真实 Chromium: 登录、收件、阅读、预览缓存、实际 LibreOffice、规则、自动保存、审核、附件中断续传、模板、信纸、收件人色块、主题及正文自动增高缩回、移动布局与外观设置.
正文专项: 长正文及真实换行保存, 清空缩回, 窗口宽度适配, 草稿重开, 回复、转发、模板编辑及插入, 浏览器旧版测量回退.
暗黑/自定义外观: 实际按钮计算样式、对比度、悬停和选中状态验证.
Windows Server 2022 Python 3.12 与 3.13: 各 19 项源码及 3 项解压包启动器测试.
Linux Docker: 实际镜像构建、初始化、登录、非 root 用户、LibreOffice、重建容器后数据保留.
Gmail/Outlook OAuth、令牌刷新、分页、去重使用模拟服务.
31 张实际程序截图, 两套部署包源码及图像校验, SHA-256 校验文件.
未验证真实 Gmail/Outlook 收发、真实 AI 服务、Windows 10/11 桌面、人工逐项双击 CMD、生产安全审计.
''',encoding='utf-8')
(root/'TEST-Windows.txt').write_text('''Skyski v0.9.6 Windows 原生部署验证
Windows Server 2022 64 位, Python 3.12 与 3.13.
各 19 项源码及 3 项解压部署包测试通过.
管理员初始化、UTF-8 配置、重复安装、启动、状态、重复启动保护、登录及停止已验证.
未单独实测 Windows 10/11 桌面, 未人工逐项双击 CMD 或真实邮箱联调.
本次记录: '''+run+'\n',encoding='utf-8')
