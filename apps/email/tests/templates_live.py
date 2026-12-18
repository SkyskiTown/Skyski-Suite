from pathlib import Path
import os,sys,tempfile,time,threading
from email.message import EmailMessage
from email.utils import formatdate
from playwright.sync_api import sync_playwright, expect
from fastapi.testclient import TestClient
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
OUT=Path(sys.argv[1]);OUT.mkdir(exist_ok=True,parents=True)
with tempfile.TemporaryDirectory() as data:
    os.environ.update(DATA_DIR=data,PUBLIC_URL='http://localhost:8765',AI_MODE='off')
    import app as a
    a.init()
    with a.db() as c:a.add_user(c,'管理员','demo-password-12345','admin')
    subjects=['项目资料及进度更新','账户信息变更申请','服务反馈与建议','发票与报销咨询','文件提交确认','补充资料说明','合同附件更新通知','系统维护通知']
    people=['李明','王丽','陈强','李娜','张伟','刘洋','周敏','系统通知']
    body='各位同事：\n\n以下是本项目的最新资料及进度更新，请查收确认：\n\n• 项目资料包（包含需求文档、设计稿及方案说明）\n• 本周进度汇报（含任务完成情况与风险说明）\n• 下一阶段的工作计划\n\n如有问题或需要进一步讨论，请在本邮件下回复，我们将在今天的项目例会上统一沟通。\n\n谢谢！\n\n李明\n产品部'
    for i,(subject,name) in enumerate(zip(subjects,people)):
        m=EmailMessage();m['From']=f'{name} <demo{i}@example.org>';m['To']='team@example.org';m['Date']=formatdate(1796091960-i*5400);m['Subject']=subject;m['Message-ID']=f'<preview{i}@example.org>';m.set_content(body if i==0 else '您好，\n\n请查收相关信息，谢谢。')
        if i==0:
            for fname,txt in [('项目需求说明.txt','项目需求文档\n示例内容'),('项目方案说明.txt','项目方案\n示例内容'),('本周进度汇报.csv','项目,进度\n任务一,完成')]:m.add_attachment(txt.encode(),maintype='text',subtype='plain',filename=fname)
        raw=m.as_bytes();mid=a.ingest('gmail' if i%3!=1 else 'outlook',f'demo{i}',raw)
        if i%3==0:assert a.ingest('outlook',f'duplicate{i}',raw)==mid
        with a.db() as c:
            if i==5:c.execute("UPDATE messages SET status='done' WHERE id=?",(mid,))
            if i>=6:c.execute("UPDATE messages SET status='archived' WHERE id=?",(mid,))
            if i==0:c.execute('UPDATE messages SET owner=1 WHERE id=?',(mid,))
    import uvicorn
    server=uvicorn.Server(uvicorn.Config(a.app,host='127.0.0.1',port=8765,log_level='error'))
    th=threading.Thread(target=server.run,daemon=True);th.start()
    for _ in range(100):
        if server.started:break
        time.sleep(.05)
    assert server.started
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH','/usr/bin/chromium'),args=['--no-sandbox','--no-proxy-server']);page=browser.new_page(viewport={'width':1440,'height':900},device_scale_factor=1,locale='zh-CN',timezone_id='Asia/Shanghai');errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
        base='http://localhost:8765'; mode='HTTP real server';client=None
        try:
            page.goto(base,timeout=5000);expect(page.locator('#username')).to_be_visible(timeout=2000)
        except Exception as e:
            print('HTTP browser access blocked:',str(e)[:220],flush=True)
            mode='HTTP server via browser test bridge';import requests
            client=requests.Session();client.trust_env=False
            page.close();page=browser.new_page(viewport={'width':1440,'height':900},device_scale_factor=1,locale='zh-CN',timezone_id='Asia/Shanghai');page.on('pageerror',lambda e:errors.append(str(e)))
            import base64
            def serve(source,url,method,headers,body):
                r=client.request(method,base+url,headers=headers,data=body,timeout=5);print(method,url,r.status_code,flush=True)
                return {'status':r.status_code,'body':r.text,'type':r.headers.get('content-type','application/json')}
            page.expose_binding('backendRequest',serve)
            static=ROOT/'static';html=(static/'index.html').read_text()
            logo='data:image/png;base64,'+base64.b64encode((static/'skyski.png').read_bytes()).decode()
            html=html.replace('/static/skyski.png',logo).replace('<link rel="stylesheet" href="/static/style.css?v=0.9.7">','<style>'+ (static/'style.css').read_text()+'</style>')
            html=html.replace('<script src="/static/layout.js?v=0.9.4" defer></script><script src="/static/preferences.js?v=0.9.7" defer></script><script src="/static/app.js?v=0.9.7" defer></script>','')
            bridge="""window.fetch=async (url,opts={})=>{let r=await window.backendRequest(String(url),opts.method||'GET',opts.headers||{},opts.body||null);return new Response(r.body,{status:r.status,headers:{'Content-Type':r.type}})};"""
            html=html.replace('</body>','<script>'+bridge+'</script><script>'+(static/'layout.js').read_text()+'</script><script>'+(static/'preferences.js').read_text()+'</script><script>'+(static/'app.js').read_text()+'</script></body>')
            page.set_content(html);expect(page.locator('#username')).to_be_visible()
        page.locator('#username').fill('管理员');page.locator('#password').fill('demo-password-12345');page.get_by_role('button',name='登录',exact=True).click();expect(page.locator('#list .mailrow')).to_have_count(5)
        for data in [dict(name='资料提交',scope='shared',kind='new',subject='项目资料提交',body='您好，\n\n相关项目资料已整理完毕，请查收附件。\n如需补充信息，请随时与我们联系。\n\n谢谢！'),dict(name='收件确认',scope='shared',kind='reply',subject='',body='您好，\n\n感谢您的来信。我们已收到您提交的资料，将尽快核实并反馈处理结果。\n\n谢谢！'),dict(name='进度跟进',scope='personal',kind='both',subject='项目进度跟进',body='您好，\n\n想跟进一下目前的项目进度。如有新的信息，请告知。\n\n谢谢！')]:
            page.evaluate('async data=>await api("/templates","POST",data)',data)
        page.locator('#compose').click();expect(page.get_by_role('button',name='邮件模板 ▾')).to_be_visible();page.screenshot(path=str(OUT/'01-compose.png'))
        page.get_by_role('button',name='邮件模板 ▾').click();expect(page.locator('.template-dialog')).to_be_visible();page.locator('.template-item').filter(has_text='资料提交').click();expect(page.locator('.template-preview')).to_contain_text('请查收附件');page.screenshot(path=str(OUT/'02-select-template.png'))
        page.get_by_role('button',name='插入到邮件',exact=True).click();expect(page.get_by_label('正文',exact=True)).to_have_value('您好，\n\n相关项目资料已整理完毕，请查收附件。\n如需补充信息，请随时与我们联系。\n\n谢谢！');expect(page.get_by_label('主题',exact=True)).to_have_value('项目资料提交');page.wait_for_timeout(1200);expect(page.locator('#detail [role=status]')).to_contain_text('已保存');page.screenshot(path=str(OUT/'03-template-applied.png'))
        page.get_by_role('button',name='邮件模板 ▾').click();page.get_by_role('button',name='将当前邮件另存为模板').click();assert '相关项目资料' in page.get_by_label('模板正文',exact=True).input_value();page.get_by_label('模板名称',exact=True).fill('资料提交（个人版）');page.screenshot(path=str(OUT/'04-template-edit.png'));page.get_by_role('button',name='保存模板',exact=True).click();expect(page.locator('.template-content h3')).to_have_text('资料提交（个人版）');page.get_by_role('button',name='关闭',exact=True).click();
        page.get_by_role('button',name='‹ 返回列表',exact=True).click();page.get_by_role('button',name='项目资料及进度更新',exact=True).click();page.get_by_role('button',name='回复',exact=True).click();page.get_by_role('button',name='邮件模板 ▾').click();page.locator('.template-item').filter(has_text='收件确认').click();page.screenshot(path=str(OUT/'05-reply-template.png'));page.get_by_role('button',name='插入到邮件',exact=True).click();expect(page.get_by_label('主题',exact=True)).to_have_value('Re: 项目资料及进度更新');expect(page.get_by_label('正文',exact=True)).to_have_value('您好，\n\n感谢您的来信。我们已收到您提交的资料，将尽快核实并反馈处理结果。\n\n谢谢！');page.wait_for_timeout(1200);expect(page.locator('#detail [role=status]')).to_contain_text('已保存');page.screenshot(path=str(OUT/'06-reply-applied.png'));assert not errors,errors
        # Actual template editor and insertion use the same auto-sizing behavior.
        page.locator('#compose').click()
        target=page.get_by_label('正文',exact=True)
        min_h=target.evaluate('(e)=>e.clientHeight')
        text='\n'.join('模板第'+str(i)+'行：保留真实换行。' for i in range(1,34))
        page.get_by_role('button',name='邮件模板 ▾').click()
        page.get_by_role('button',name='＋ 新建模板',exact=True).click()
        field=page.get_by_label('模板正文',exact=True)
        template_min=field.evaluate('(e)=>e.clientHeight')
        field.fill(text)
        assert field.evaluate('(e)=>e.clientHeight')>template_min+300
        assert field.evaluate('(e)=>e.scrollHeight<=e.clientHeight+2')
        field.fill('短模板');assert abs(field.evaluate('(e)=>e.clientHeight')-template_min)<3
        page.get_by_label('模板名称',exact=True).fill('长正文自动扩展测试')
        field.fill(text)
        page.get_by_role('button',name='保存模板',exact=True).click()
        expect(page.locator('.template-content h3')).to_have_text('长正文自动扩展测试')
        page.get_by_role('button',name='插入到邮件',exact=True).click()
        expect(target).to_have_value(text)
        assert target.evaluate('(e)=>e.clientHeight')>min_h+300
        assert target.evaluate('(e)=>e.scrollHeight<=e.clientHeight+2')
        expect(page.locator('#detail [role=status]')).to_contain_text('已保存',timeout=10000)
        target.fill('短正文');assert abs(target.evaluate('(e)=>e.clientHeight')-min_h)<3
        assert not errors,errors
        print('PASS: template editing and inserted multiline body expand and shrink',flush=True)
        print('PASS: real login, template create/list preview/insert/save, reply subject preserved, automatic draft persistence; no mail sent',flush=True)
        browser.close();print('PASS:',mode,'; real backend and mail templates; no live email.',flush=True)
    server.should_exit=True;th.join(timeout=5)
