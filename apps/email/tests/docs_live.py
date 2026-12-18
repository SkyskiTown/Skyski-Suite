"""Regenerate documentation screenshots from real frontend and isolated backend."""
import io, os, sys, tempfile, time, threading
from email.message import EmailMessage
from email.utils import formatdate
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
from docx import Document
import uvicorn
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
OUT=Path(sys.argv[1]);OUT.mkdir(parents=True,exist_ok=True)
with tempfile.TemporaryDirectory() as data:
    base='http://localhost:8765'
    os.environ.update(DATA_DIR=data,PUBLIC_URL=base,AI_MODE='off',OFFICE_LAYOUT_ENABLED='true')
    import app as a
    a.init()
    with a.db() as c:a.add_user(c,'管理员','demo-password-12345','admin')
    doc=Document();doc.add_heading('项目需求文档',0);doc.add_paragraph('项目资料及进度更新');table=doc.add_table(rows=2,cols=2);table.cell(0,0).text='任务';table.cell(0,1).text='进度';table.cell(1,0).text='需求整理';table.cell(1,1).text='已完成';doc.add_paragraph('示例文档，仅供测试。');buf=io.BytesIO();doc.save(buf)
    subjects=['项目资料及进度更新','账户信息变更申请','服务反馈与建议','发票与报销咨询','文件提交确认','补充资料说明','合同附件更新通知','系统维护通知']
    for i,subject in enumerate(subjects):
        m=EmailMessage();m['From']=f'{["李明","王丽","陈强","李娜","张伟","刘洋","周敏","系统通知"][i]} <demo{i}@example.org>';m['To']='team@example.org';m['Date']=formatdate(1796091960-i*5400);m['Subject']=subject;m['Message-ID']=f'<preview{i}@example.org>';m.set_content('各位同事：\n\n以下是本项目的最新资料及进度更新，请查收确认：\n\n• 项目资料包（包含需求文档及方案说明）\n• 本周进度汇报\n• 下一阶段的工作计划\n\n如有问题，请在本邮件下回复。\n\n谢谢！\n\n李明\n产品部' if i==0 else '您好，请查收相关信息，谢谢。')
        if i==0:
            m.add_attachment(buf.getvalue(),maintype='application',subtype='vnd.openxmlformats-officedocument.wordprocessingml.document',filename='项目需求文档.docx');m.add_attachment('项目方案说明\n一、项目范围\n二、实施计划\n三、后续维护安排'.encode(),maintype='text',subtype='plain',filename='项目方案说明.txt');m.add_attachment('项目,进度\n任务一,完成'.encode(),maintype='text',subtype='csv',filename='本周进度汇报.csv')
        raw=m.as_bytes();mid=a.ingest('outlook' if i%3==1 else 'gmail',f'demo{i}',raw)
        if i%3==0:assert a.ingest('outlook',f'duplicate{i}',raw)==mid
        with a.db() as c:
            if i==5:c.execute("UPDATE messages SET status='done' WHERE id=?",(mid,))
            if i>=6:c.execute("UPDATE messages SET status='archived' WHERE id=?",(mid,))
            if i==0:c.execute('UPDATE messages SET owner=1 WHERE id=?',(mid,))
    server=uvicorn.Server(uvicorn.Config(a.app,host='127.0.0.1',port=8765,log_level='error'));th=threading.Thread(target=server.run,daemon=True);th.start()
    for _ in range(100):
        if server.started:break
        time.sleep(.05)
    assert server.started
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH','/usr/bin/chromium'),args=['--no-sandbox','--no-proxy-server']);page=browser.new_page(viewport={'width':1440,'height':900},device_scale_factor=1,locale='zh-CN',timezone_id='Asia/Shanghai')
            page.goto(base,timeout=10000);expect(page.locator('#username')).to_be_visible();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
            def snap(name):
                assert page.locator('.brand-logo').evaluate('e=>getComputedStyle(e).borderRadius')=='0px';page.screenshot(path=str(OUT/(name+'.png')));print('PASS screenshot',name,flush=True)
            def click(name):page.get_by_role('button',name=name,exact=True).click()
            snap('login');page.locator('#username').fill('管理员');page.locator('#password').fill('demo-password-12345');click('登录');expect(page.locator('#list .mailrow')).to_have_count(5);snap('inbox');click('项目资料及进度更新');expect(page.locator('.assist-section')).to_be_visible();snap('reading');page.locator('#attachment-toggle').click();expect(page.locator('#attachment-pane')).to_be_visible();snap('attachments')
            buttons=page.locator('#attachment-pane').get_by_role('button',name='在线预览');buttons.nth(1).click();expect(page.locator('dialog')).to_contain_text('项目方案说明');snap('text-preview');click('关闭');buttons.nth(1).click();expect(page.locator('dialog')).to_contain_text('已使用服务器预览缓存');snap('cached-preview');click('关闭');buttons.nth(0).click();expect(page.locator('dialog')).to_contain_text('LibreOffice 版式预览',timeout=60000);expect(page.locator('dialog img')).to_be_visible();snap('office-preview');click('关闭')
            page.locator('.account-menu summary').click();click('AI 分类规则');expect(page.get_by_role('heading',name='自定义 AI 分类规则')).to_be_visible();snap('ai-policy');page.locator('.account-menu summary').click();click('邮件自动处理规则');expect(page.get_by_role('heading',name='新建邮件处理规则')).to_be_visible();page.get_by_label('规则名称').fill('项目资料分类');page.get_by_label('匹配文字').fill('项目资料');snap('rules')
            page.locator('#compose').click();page.get_by_label('收件人',exact=True).fill('team@example.org');page.get_by_label('主题',exact=True).fill('项目进度确认');page.get_by_label('正文',exact=True).fill('您好，已收到项目资料，将尽快核实并回复。');expect(page.locator('#detail [role=status]')).to_contain_text('已保存',timeout=10000);snap('autosave')
            def slow(route):time.sleep(.6);route.continue_()
            page.route('**/uploads/*/chunk?*',slow)
            page.get_by_label('添加附件（可选择多个文件）').set_input_files({'name':'测试附件.bin','mimeType':'application/octet-stream','buffer':b'A'*(5*1024*1024)})
            expect(page.locator('.upload-rate')).to_contain_text('/s',timeout=30000);page.locator('.reading-column').evaluate('e=>e.scrollTop=e.scrollHeight');snap('upload-speed');expect(page.locator('#detail [role=status]')).to_contain_text('附件已保存',timeout=40000);click('保存并提交审核');expect(page.locator('#detail')).to_contain_text('待审核');snap('pending-review');assert not errors,errors
            browser.close();print('PASS: real backend, direct localhost, limited upload speed; no live mail',flush=True)
    finally:server.should_exit=True;th.join(timeout=5)
