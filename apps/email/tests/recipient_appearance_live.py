from pathlib import Path
import os,sys,tempfile,time,threading
from datetime import datetime, timezone, timedelta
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
    with a.db() as c:
        a.add_user(c,'管理员','demo-password-12345','admin')
        a.add_user(c,'第二位用户','demo-password-12345','agent')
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
        def check_buttons():
            bad=page.evaluate("""()=>{
                const root=getComputedStyle(document.documentElement);
                const color=s=>s.match(/[\\d.]+/g).map(Number);
                const hex=s=>[1,3,5].map(i=>parseInt(s.slice(i,i+2),16));
                const eq=(a,b)=>a.slice(0,3).every((v,i)=>Math.abs(v-b[i])<=1);
                const lum=a=>a.slice(0,3).map(v=>v/255).map(v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4).reduce((a,v,i)=>a+v*[.2126,.7152,.0722][i],0);
                const ratio=(a,b)=>(Math.max(lum(a),lum(b))+.05)/(Math.min(lum(a),lum(b))+.05);
                const result=[];
                for(const e of document.querySelectorAll('button,.attachment-download')){
                    if(!e.getClientRects().length||e.closest('.recipient-chip')||e.disabled)continue;
                    const st=getComputedStyle(e);
                    if(st.visibility!=='visible')continue;
                    let bg=color(st.backgroundColor);
                    if(bg.length>3&&bg[3]===0){
                        let p=e.parentElement;
                        while(p&&bg.length>3&&bg[3]===0){bg=color(getComputedStyle(p).backgroundColor);p=p.parentElement}
                    }
                    if(ratio(color(st.color),bg)<4.5)result.push([e.textContent.trim(),'contrast',st.color,st.backgroundColor]);
                    if(e.classList.contains('primary')){
                        const want=hex(root.getPropertyValue('--ui-accent').trim());
                        if(!eq(color(st.color),[255,255,255])||!eq(bg,want))result.push([e.textContent.trim(),'primary',st.color,st.backgroundColor]);
                    }else if(e.matches('.active,.selected,[aria-pressed=true]')){
                        const want=hex(root.getPropertyValue('--ui-button-active').trim());
                        if(!eq(bg,want))result.push([e.textContent.trim(),'selected',st.backgroundColor,want]);
                    }
                }
                return result;
            }""")
            assert not bad,bad
        def check_hover(locator,token):
            locator.hover()
            page.wait_for_timeout(200)
            actual=locator.evaluate("(e)=>getComputedStyle(e).backgroundColor")
            wanted=page.locator('html').evaluate("(e,t)=>getComputedStyle(e).getPropertyValue(t).trim()",token)
            expected='rgb('+', '.join(str(int(wanted[i:i+2],16)) for i in (1,3,5))+')'
            assert actual==expected,(actual,expected)
            page.mouse.move(1,1);page.wait_for_timeout(200)
        page.locator('#compose').click()
        to=page.get_by_label('收件人',exact=True)
        to.fill('first.last+tag@example.co.uk')
        expect(page.locator('.recipient-chip')).to_have_count(0)
        to.press('Space')
        expect(page.locator('.recipient-chip.valid')).to_have_count(1)
        to.fill('wrong-address')
        to.press('Enter')
        expect(page.locator('.recipient-chip.invalid')).to_have_count(1)
        to.fill('team@example.org、support@example.net；staff@example.com。')
        page.get_by_label('主题',exact=True).fill('收件人标签与外观设置测试')
        expect(page.locator('.recipient-chip.valid')).to_have_count(4)
        expect(page.locator('.recipient-chip.invalid')).to_have_count(1)
        page.get_by_label('正文',exact=True).fill('测试草稿，不发送。')
        expect(page.locator('#detail [role=status]')).to_contain_text('已保存',timeout=10000)
        page.screenshot(path=str(OUT/'recipient-chips.png'))
        page.get_by_role('button',name='保存并提交审核',exact=True).click()
        expect(page.locator('.recipient-hint')).to_contain_text('请修正')
        page.get_by_role('button',name='编辑无效地址 wrong-address',exact=True).click()
        to.fill('corrected@example.org')
        to.press('Enter')
        expect(page.locator('.recipient-chip.invalid')).to_have_count(0)
        expect(page.locator('.recipient-chip.valid')).to_have_count(5)
        page.locator('.account-menu summary').evaluate("(e)=>{e.parentElement.open=true}")
        page.get_by_role('button',name='外观设置',exact=True).click()
        expect(page.get_by_role('dialog',name='外观设置')).to_be_visible()
        page.get_by_label('显示模式',exact=True).select_option('dark')
        expect(page.locator('html')).to_have_attribute('data-skyski-theme','dark')
        page.mouse.move(1,1);page.wait_for_timeout(200)
        check_buttons()
        check_hover(page.get_by_role('button',name='保存设置',exact=True),'--ui-button-primary-hover')
        check_hover(page.get_by_role('button',name='取消',exact=True),'--ui-button-hover')
        page.screenshot(path=str(OUT/'appearance-dark-settings.png'))
        page.get_by_role('button',name='保存设置',exact=True).click()
        page.locator('.account-menu summary').click()
        page.mouse.move(1,1);page.wait_for_timeout(200)
        check_buttons()
        check_hover(page.locator('#compose'),'--ui-button-primary-hover')
        page.screenshot(path=str(OUT/'dark-compose.png'))
        page.get_by_role('button',name='邮件模板 ▾',exact=True).click()
        expect(page.locator('.template-dialog')).to_be_visible()
        page.mouse.move(1,1);page.wait_for_timeout(200)
        check_buttons()
        page.get_by_role('button',name='关闭',exact=True).click()
        page.locator('.account-menu summary').evaluate("(e)=>{e.parentElement.open=true}")
        page.get_by_role('button',name='外观设置',exact=True).click()
        page.get_by_label('显示模式',exact=True).select_option('system')
        page.emulate_media(color_scheme='light')
        expect(page.locator('html')).to_have_attribute('data-skyski-theme','light')
        page.emulate_media(color_scheme='dark')
        expect(page.locator('html')).to_have_attribute('data-skyski-theme','dark')
        page.get_by_label('显示模式',exact=True).select_option('schedule')
        expect(page.get_by_label('进入暗黑模式',exact=True)).to_be_visible()
        page.get_by_label('显示模式',exact=True).select_option('light')
        page.get_by_label('编辑配色方案',exact=True).select_option('light')
        page.get_by_label('顶栏',exact=True).evaluate("(e)=>{e.value='#e7edf3';e.dispatchEvent(new Event('input',{bubbles:true}))}")
        expect(page.locator('html')).to_have_attribute('data-skyski-custom','true')
        page.get_by_label('界面字号',exact=True).select_option('16')
        page.get_by_label('显示密度',exact=True).select_option('compact')
        page.mouse.move(1,1);page.wait_for_timeout(200)
        check_buttons()
        page.screenshot(path=str(OUT/'appearance-custom.png'))
        page.get_by_role('button',name='保存设置',exact=True).click()
        assert page.locator('html').evaluate("(e)=>e.style.getPropertyValue('--ui-font')")=='16px'
        page.locator('.account-menu summary').evaluate("(e)=>{e.parentElement.open=true}")
        page.get_by_role('button',name='外观设置',exact=True).click()
        page.get_by_label('显示模式',exact=True).select_option('dark')
        expect(page.locator('html')).to_have_attribute('data-skyski-theme','dark')
        page.get_by_role('button',name='取消',exact=True).click()
        expect(page.locator('html')).to_have_attribute('data-skyski-theme','light')
        page.locator('.account-menu summary').evaluate("(e)=>{e.parentElement.open=false}")
        # Verify the actual browser clock and persistence (direct HTTP required).
        assert mode=='HTTP real server', 'Full integration requires direct HTTP'
        page.get_by_label('正文',exact=True).fill('保留草稿并测试外观')
        expect(page.locator('#detail [role=status]')).to_contain_text('已保存',timeout=10000)
        page.locator('.account-menu summary').evaluate("(e)=>{e.parentElement.open=true}")
        page.get_by_role('button',name='外观设置',exact=True).click()
        page.get_by_label('显示模式',exact=True).select_option('schedule')
        page.get_by_label('进入暗黑模式',exact=True).fill('20:00')
        page.get_by_label('进入浅色模式',exact=True).fill('07:00')
        page.get_by_role('button',name='保存设置',exact=True).click()
        # Playwright controls Date without needing to change the runner's system time.
        tz=timezone(timedelta(hours=8))
        for hour,minute,want in [(19,59,'light'),(20,0,'dark'),(23,59,'dark'),(0,0,'dark'),(6,59,'dark'),(7,0,'light')]:
            page.clock.set_fixed_time(datetime(2026,12,2,hour,minute,tzinfo=tz))
            page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
            expect(page.locator('html')).to_have_attribute('data-skyski-theme',want)
        # Validate actual save/reload, then verify settings are not shared with a second account.
        page.reload()
        expect(page.locator('#compose')).to_be_visible()
        expect(page.locator('html')).to_have_attribute('data-skyski-density','compact')
        page.locator('.account-menu summary').evaluate("(e)=>{e.parentElement.open=true}")
        page.get_by_role('button',name='外观设置',exact=True).click()
        expect(page.get_by_label('显示模式',exact=True)).to_have_value('schedule')
        expect(page.get_by_label('进入暗黑模式',exact=True)).to_have_value('20:00')
        expect(page.get_by_label('进入浅色模式',exact=True)).to_have_value('07:00')
        page.get_by_role('button',name='取消',exact=True).click()
        page.locator('#logout').click()
        expect(page.locator('#username')).to_be_visible()
        page.locator('#username').fill('第二位用户')
        page.locator('#password').fill('demo-password-12345')
        page.get_by_role('button',name='登录',exact=True).click()
        expect(page.locator('#compose')).to_be_visible()
        expect(page.locator('html')).to_have_attribute('data-skyski-theme','light')
        expect(page.locator('html')).to_have_attribute('data-skyski-density','normal')
        # Verify dark navigation, selected filters and attachment controls on the real inbox.
        page.locator('.account-menu summary').evaluate("(e)=>{e.parentElement.open=true}")
        page.get_by_role('button',name='外观设置',exact=True).click()
        page.get_by_label('显示模式',exact=True).select_option('dark')
        page.get_by_role('button',name='保存设置',exact=True).click()
        page.locator('.account-menu summary').evaluate("(e)=>{e.parentElement.open=false}")
        page.mouse.move(1,1);page.wait_for_timeout(200)
        check_buttons()
        selected=page.locator('#inbox-filters button.active')
        expect(selected).to_have_count(1)
        check_hover(selected,'--ui-button-active-hover')
        # Mobile layout is exercised on the real app, not on a static mock.
        page.set_viewport_size({'width':390,'height':844})
        page.get_by_role('button',name='项目资料及进度更新',exact=True).click()
        expect(page.locator('.message-body')).to_be_visible()
        expect(page.locator('#listpane')).to_be_hidden()
        page.locator('#attachment-toggle').click()
        expect(page.locator('#attachment-pane')).to_be_visible()
        page.mouse.move(1,1);page.wait_for_timeout(200)
        check_buttons()
        page.locator('#attachment-toggle').click()
        page.locator('#list-toggle').click()
        expect(page.locator('#listpane')).to_be_visible()
        expect(page.locator('.reading-column')).to_be_hidden()
        page.locator('#compose').click()
        to=page.get_by_label('收件人',exact=True)
        to.fill('mobile@example.org')
        to.press('Enter')
        expect(page.locator('.recipient-chip.valid')).to_have_count(1)
        page.get_by_label('主题',exact=True).fill('移动端草稿')
        page.get_by_label('正文',exact=True).fill('移动端输入与保存测试')
        expect(page.locator('#detail [role=status]')).to_contain_text('已保存',timeout=10000)
        page.mouse.move(1,1);page.wait_for_timeout(200)
        check_buttons()
        page.screenshot(path=str(OUT/'mobile-compose.png'))
        print('PASS: computed dark/custom button states, hover, selected filters and attachment readability',flush=True)
        assert not errors,errors
        print('PASS: actual scheduled midnight boundaries, persistence across reload, user isolation and mobile compose',flush=True)
        print('PASS: actual recipient chips, rejection, edit, appearance mode, device following, custom palette and density; '+mode,flush=True)
        browser.close()
    server.should_exit=True;th.join(timeout=5)
