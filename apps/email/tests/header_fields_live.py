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
        if '--fallback' in sys.argv:
            page.add_init_script("""const original=CSS.supports.bind(CSS); CSS.supports=(...args)=>args[0]==='field-sizing'&&args[1]==='content'?false:original(...args);""")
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
        assert mode=='HTTP real server'
        page.locator('#compose').click()
        to=page.get_by_label('收件人',exact=True);subject=page.get_by_label('主题',exact=True);body=page.get_by_label('正文',exact=True)
        def height(el):return el.evaluate('(e)=>e.getBoundingClientRect().height')
        box=page.locator('.recipient-box');normal=(height(box),height(subject))
        # Long multiline text must expand without an inner scrollbar and keep true line breaks.
        def fits(el):
            assert el.evaluate("(e)=>e.scrollHeight<=e.clientHeight+2 && getComputedStyle(e).overflowY==='hidden'")
        initial_body=height(body)
        if '--fallback' in sys.argv:assert body.evaluate('(e)=>e.style.fieldSizing')=='fixed'
        long_body='\n'.join('第'+str(i)+'行：项目资料及进度更新。' for i in range(1,36))+'\n\n结尾'
        body.fill(long_body);assert height(body)>initial_body+400;fits(body)
        expect(page.locator('#detail [role=status]')).to_contain_text('已保存',timeout=10000)
        assert page.evaluate('async()=>{let rows=await api("/drafts");return (await api("/drafts/"+rows[0].id)).body}')==long_body
        body.press('Control+End');body.scroll_into_view_if_needed()
        page.screenshot(path=str(OUT/'body-expanded.png'))
        body.fill('短正文');assert abs(height(body)-initial_body)<3;fits(body)
        page.screenshot(path=str(OUT/'body-collapsed.png'))
        # A continuous line wraps more at a narrower viewport, then shrinks when widened.
        wrapping='连续文字测试用于检查窗口宽度变化。'*30
        body.fill(wrapping);wide=height(body)
        page.set_viewport_size({'width':850,'height':900})
        page.wait_for_timeout(200)
        assert height(body)>wide+20,(wide,height(body));fits(body)
        page.set_viewport_size({'width':1440,'height':900});page.wait_for_timeout(200)
        assert abs(height(body)-wide)<3,(wide,height(body))
        body.fill('');assert abs(height(body)-initial_body)<3
        # Reopening a saved draft must restore its measured height and exact line breaks.
        subject.fill('正文自动扩展回归')
        body.fill(long_body)
        expect(page.locator('#detail [role=status]')).to_contain_text('已保存',timeout=10000)
        page.get_by_role('button',name='草稿箱',exact=True).click()
        page.get_by_role('button',name='正文自动扩展回归',exact=False).click()
        page.get_by_role('button',name='编辑',exact=True).click()
        expect(body).to_have_value(long_body);assert height(body)>initial_body+400;fits(body)
        body.fill('');assert abs(height(body)-initial_body)<3
        page.get_by_role('button',name='收件箱',exact=True).click()
        # The navigation must finish saving and close the previous editor first.
        expect(page.get_by_role('heading',name='请选择邮件',exact=True)).to_be_visible(timeout=10000)
        expect(page.get_by_role('button',name='项目资料及进度更新',exact=True)).to_be_visible()
        expect(page.locator('#compose')).to_be_enabled()
        page.locator('#compose').click()
        expect(page.get_by_role('heading',name='新建邮件',exact=True)).to_be_visible()
        expect(body).to_have_value('')
        recipients=', '.join(f'project-team-member-{i}@example.org' for i in range(1,13))
        long_subject='关于项目资料提交、工作进度、后续维护与协作安排的相关通知（请各部门核对并回复）'*7
        to.fill(recipients);subject.fill(long_subject);body.fill('您好，请查收本次项目资料。')
        expect(page.locator('#detail [role=status]')).to_contain_text('已保存',timeout=10000)
        assert height(box)>normal[0]+15 and height(subject)>normal[1]+15,(normal,height(to),height(subject))
        expect(page.locator('.recipient-chip.valid')).to_have_count(len(recipients.split(', ')))
        assert page.locator('.recipient-chip.valid .recipient-edit').all_text_contents()==recipients.split(', ')
        assert subject.input_value()==long_subject
        saved=page.evaluate('async()=>{let rows=await api("/drafts");return await api("/drafts/"+rows[0].id)}')
        assert saved['recipient']==recipients and saved['subject']==long_subject
        page.screenshot(path=str(OUT/'expanded.png'))
        subject.fill('测试\n换行');expect(subject).to_have_value('测试 换行');subject.press('End');subject.press('Enter');expect(subject).to_have_value('测试 换行')
        while page.locator('.recipient-remove').count():page.locator('.recipient-remove').first.click()
        to.fill('one@example.org');subject.fill('短主题');expect(page.locator('#detail [role=status]')).to_contain_text('已保存',timeout=10000)
        assert abs(height(box)-normal[0])<8 and abs(height(subject)-normal[1])<2,(normal,height(to),height(subject))
        page.screenshot(path=str(OUT/'collapsed.png'))
        page.get_by_role('button',name='‹ 返回列表',exact=True).click();page.get_by_role('button',name='项目资料及进度更新',exact=True).click();page.get_by_role('button',name='回复',exact=True).click()
        reply=page.get_by_label('主题',exact=True);expect(reply).to_have_value('Re: 项目资料及进度更新');h=height(reply);reply.fill(long_subject);assert height(reply)>h+15;reply.fill('Re: 项目资料及进度更新');assert abs(height(reply)-h)<2
        body.fill(long_body);assert height(body)>initial_body+400;fits(body)
        body.fill('回复\n保留换行');expect(body).to_have_value('回复\n保留换行');assert abs(height(body)-initial_body)<3
        page.get_by_role('button',name='‹ 返回列表',exact=True).click()
        page.get_by_role('button',name='项目资料及进度更新',exact=True).click()
        page.get_by_role('button',name='转发',exact=True).click()
        assert '转发邮件' in body.input_value()
        body.fill(long_body);assert height(body)>initial_body+400;fits(body)
        body.fill('转发正文');assert abs(height(body)-initial_body)<3
        expect(page.locator('#detail [role=status]')).to_contain_text('已保存',timeout=10000)
        assert not errors,errors
        print('PASS: body grows/shrinks, no inner scrollbar, exact multiline storage, saved draft, narrow/wide layout, reply and forward',flush=True)
        print('PASS: actual browser wrapping, shrinking, single-line draft storage, Enter handling and reply fields; '+mode,flush=True)
        browser.close()
    server.should_exit=True;th.join(timeout=5)
