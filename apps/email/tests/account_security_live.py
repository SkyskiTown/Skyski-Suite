"""Actual Chromium two-user account administration, TOTP and SSE notifications."""
import os,sys,tempfile,threading,time,socket
from pathlib import Path
from email.message import EmailMessage
from playwright.sync_api import sync_playwright,expect
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
OUT=Path(sys.argv[1]);OUT.mkdir(parents=True,exist_ok=True)
with tempfile.TemporaryDirectory() as data:
    with socket.socket() as s:
        s.bind(('127.0.0.1',0));port=s.getsockname()[1]
    base='http://localhost:'+str(port)
    os.environ.update(DATA_DIR=data,PUBLIC_URL=base,AI_MODE='off')
    import app as a
    import account_security as sec
    import uvicorn
    a.init()
    pw='browser-secure-12345';temp='browser-temporary-12345';final='browser-final-12345'
    with a.db() as c:
        a.add_user(c,'管理员',pw,'admin');a.add_user(c,'协作者',pw,'agent')
    server=uvicorn.Server(uvicorn.Config(a.app,host='127.0.0.1',port=port,log_level='error'))
    t=threading.Thread(target=server.run,daemon=True);t.start()
    for _ in range(100):
        if server.started:break
        time.sleep(.05)
    assert server.started
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH','/usr/bin/chromium'),args=['--no-sandbox','--no-proxy-server'])
            admin=browser.new_page(viewport={'width':1440,'height':900});agent=browser.new_page(viewport={'width':1440,'height':900})
            agent.context.grant_permissions(['notifications'],origin=base)
            errors=[]
            for page in (admin,agent):
                page.on('pageerror',lambda e:errors.append(str(e)))
                page.on('dialog',lambda d:d.accept())
            def login(page,name,password,second=None,forced=False):
                page.goto(base);page.locator('#username').fill(name);page.locator('#password').fill(password);page.get_by_role('button',name='登录',exact=True).click()
                if second:
                    expect(page.locator('#verifyform')).to_be_visible();expect(page.locator('#workspace')).to_be_hidden()
                    page.locator('#login-code').fill(second);page.get_by_role('button',name='验证并登录',exact=True).click()
                if forced:expect(page.locator('#forced-password')).to_be_visible()
                else:expect(page.locator('#compose')).to_be_visible()
            def security(page):
                page.locator('.account-menu summary').evaluate('(e)=>{e.parentElement.open=true}')
                page.get_by_role('button',name='账户安全',exact=True).click()
                expect(page.get_by_role('dialog',name='账户安全')).to_be_visible()
            login(admin,'管理员',pw);login(agent,'协作者',pw)
            # Native browser permission, real service worker and OS notification API.
            for page in (admin,agent):page.wait_for_function('()=>lastEvent !== null && mailCursor !== null')
            assert agent.evaluate("Notification.permission")=='granted'
            assert admin.evaluate("Notification.permission")!='granted'
            agent.locator('.account-menu summary').evaluate('(e)=>{e.parentElement.open=true}')
            agent.get_by_role('button',name='浏览器通知：已允许',exact=True).click()
            agent.screenshot(path=str(OUT/'browser-notifications.png'))
            agent.locator('.account-menu summary').evaluate('(e)=>{e.parentElement.open=false}')
            agent.wait_for_function("()=>navigator.serviceWorker.ready.then(r=>!!r.active)")
            agent.wait_for_function("()=>!!navigator.serviceWorker.controller")
            m=EmailMessage();m['From']='sender@example.org';m['To']='team@example.org';m['Subject']='实时通知验证';m['Message-ID']='<notify@sample.org>';m.set_content('测试通知')
            mid=a.ingest('gmail','live-notice',m.as_bytes())
            for page in (admin,agent):
                expect(page.get_by_role('button',name='实时通知验证',exact=True)).to_be_visible(timeout=7000)
            agent.wait_for_function("async mid=>{const r=await navigator.serviceWorker.ready;return (await r.getNotifications()).some(n=>n.data.mid===mid)}",arg=mid,timeout=10000)
            agent.wait_for_function('()=>mailCursor === lastEvent.mail_latest')
            notices=agent.evaluate("async()=>{const r=await navigator.serviceWorker.ready;return (await r.getNotifications()).map(n=>({title:n.title,body:n.body,data:n.data,tag:n.tag}))}")
            assert len(notices)==1 and notices[0]['data']['mid']==mid and notices[0]['title']=='Skyski 协作邮件中心',notices
            assert '测试通知' not in notices[0]['body']
            assert admin.evaluate("async()=>{const r=await navigator.serviceWorker.getRegistration('/');return r?(await r.getNotifications()).length:0}")==0
            assert agent.locator('#notifications-toggle').count()==0
            # Re-importing same message from another provider does not notify twice.
            assert a.ingest('outlook','duplicate-notice',m.as_bytes())==mid
            agent.wait_for_timeout(1800)
            assert agent.evaluate("async()=> (await (await navigator.serviceWorker.ready).getNotifications()).length")==1
            # Notification click routing is exercised through the same service-worker message handler.
            agent.evaluate("mid=>navigator.serviceWorker.dispatchEvent(new MessageEvent('message',{data:{kind:'open-mail',uid:me.id,mid}}))",mid)
            expect(agent.get_by_role('heading',name='实时通知验证',exact=True)).to_be_visible(timeout=7000)
            agent.locator('#compose').click();agent.get_by_label('正文',exact=True).fill('实时更新期间保留草稿内容')
            expect(agent.locator('#detail [role=status]')).to_contain_text('已保存',timeout=10000)
            m.replace_header('Subject','第二封实时邮件');m.replace_header('Message-ID','<notify2@sample.org>');m.set_content('第二封不同的邮件')
            mid2=a.ingest('gmail','live-notice2',m.as_bytes())
            agent.wait_for_function("async mid=> (await (await navigator.serviceWorker.ready).getNotifications()).some(n=>n.data.mid===mid)",arg=mid2,timeout=10000)
            expect(agent.get_by_label('正文',exact=True)).to_have_value('实时更新期间保留草稿内容')
            # Denied permission must not break mail-list updates or generate notices.
            # Browser.setPermission defaults to the browser's default context, not the
            # isolated context used by browser.new_page(). Target the real context ID.
            page_cdp=admin.context.new_cdp_session(admin)
            context_id=page_cdp.send('Target.getTargetInfo')['targetInfo']['browserContextId']
            cdp=browser.new_browser_cdp_session()
            cdp.send('Browser.setPermission',{'permission':{'name':'notifications'},'setting':'denied','origin':base,'browserContextId':context_id})
            admin.wait_for_function("()=>Notification.permission === 'denied'",timeout=10000)
            assert agent.evaluate('Notification.permission')=='granted'
            assert admin.evaluate("navigator.permissions.query({name:'notifications'}).then(p=>p.state)")=='denied'
            admin.locator('.account-menu summary').evaluate('(e)=>{e.parentElement.open=true}')
            expect(admin.get_by_role('button',name='浏览器通知：已阻止',exact=True)).to_be_visible(timeout=6000)
            admin.get_by_role('button',name='浏览器通知：已阻止',exact=True).click()
            expect(admin.locator('#notice')).to_contain_text('网站权限')
            admin.locator('.account-menu summary').evaluate('(e)=>{e.parentElement.open=false}')
            # Verify a new receipt after real denial: list updates in both contexts,
            # permitted browser receives notification; blocked browser receives none.
            m.replace_header('Subject','拒绝权限后的新邮件');m.replace_header('Message-ID','<notify3@sample.org>');m.set_content('第三封不同的邮件')
            mid3=a.ingest('gmail','live-notice3',m.as_bytes())
            expect(admin.get_by_role('button',name='拒绝权限后的新邮件',exact=True)).to_be_visible(timeout=7000)
            agent.wait_for_function("async mid=> (await (await navigator.serviceWorker.ready).getNotifications()).some(n=>n.data.mid===mid)",arg=mid3,timeout=10000)
            assert admin.evaluate("async()=>{const r=await navigator.serviceWorker.getRegistration('/');return r?(await r.getNotifications()).length:0}")==0
            assert admin.evaluate('Notification.permission')=='denied'
            expect(agent.get_by_label('正文',exact=True)).to_have_value('实时更新期间保留草稿内容')
            print('PASS: Chromium native notification permission, service worker notifications, deduplication, denied permission and draft preservation',flush=True)
            # Enable TOTP in actual settings, using the manually entered authenticator key.
            security(agent);agent.get_by_label('二步验证操作所需当前密码',exact=True).fill(pw)
            agent.get_by_role('button',name='开始设置二步验证').click()
            expect(agent.locator('.factor-panel .recovery-codes')).to_be_visible()
            key=agent.locator('.factor-panel .recovery-codes').text_content()
            agent.get_by_label('身份验证器六位验证码').fill(sec.totp(key,sec.totp_step()))
            agent.get_by_role('button',name='确认启用').click()
            expect(agent.get_by_role('heading',name='一次性恢复码')).to_be_visible()
            codes=agent.locator('.recovery-codes').text_content().splitlines();assert len(codes)==8
            # Do not capture recovery secrets in artifacts.
            agent.get_by_role('button',name='我已安全保存').click()
            agent.locator('#logout').click();expect(agent.locator('#username')).to_be_visible()
            login(agent,'协作者',pw,codes[0])
            security(agent);expect(agent.get_by_text('已启用。登录时需使用动态验证码或一次性恢复码。')).to_be_visible()
            agent.screenshot(path=str(OUT/'account-security.png'))
            agent.get_by_role('button',name='关闭',exact=True).click()
            # Admin state change disconnects the other browser without manual refreshing.
            admin.get_by_role('button',name='用户管理',exact=True).click()
            admin.get_by_role('button',name='协作者 · 处理人员 · 启用',exact=True).click()
            expect(admin.get_by_role('heading',name='协作者',exact=True)).to_be_visible()
            admin.screenshot(path=str(OUT/'user-management.png'))
            admin.get_by_label('管理员当前密码').fill(pw);admin.get_by_role('button',name='停用账户',exact=True).click()
            expect(admin.get_by_role('button',name='重新启用账户')).to_be_visible()
            expect(agent.locator('#username')).to_be_visible(timeout=7000)
            admin.get_by_label('管理员当前密码').fill(pw);admin.get_by_role('button',name='重新启用账户').click()
            expect(admin.get_by_role('button',name='停用账户')).to_be_visible()
            login(agent,'协作者',pw,codes[1])
            admin.get_by_label('管理员当前密码').fill(pw);admin.get_by_label('新临时密码',exact=True).fill(temp);admin.get_by_label('再次输入临时密码',exact=True).fill(temp)
            admin.get_by_role('button',name='重置密码',exact=True).click()
            expect(agent.locator('#username')).to_be_visible(timeout=7000)
            login(agent,'协作者',temp,codes[2],forced=True)
            expect(agent.locator('#workspace')).to_be_hidden()
            agent.locator('#forced-current').fill(temp);agent.locator('#forced-new').fill(final);agent.locator('#forced-confirm').fill(final)
            agent.get_by_role('button',name='修改密码并重新登录').click();expect(agent.locator('#username')).to_be_visible()
            login(agent,'协作者',final,codes[3]);security(agent)
            agent.get_by_label('二步验证操作所需当前密码',exact=True).fill(final);agent.get_by_role('dialog',name='账户安全').get_by_label('动态验证码或恢复码',exact=True).fill(codes[4]);agent.get_by_role('button',name='关闭二步验证').click()
            expect(agent.locator('#username')).to_be_visible();login(agent,'协作者',final)
            security(agent)
            expect(agent.get_by_text('未启用。使用身份验证器应用生成六位动态验证码，额外保护账户。',exact=True)).to_be_visible()
            agent.get_by_role('button',name='关闭',exact=True).click()
            assert not errors,errors
            print('PASS: actual browser native new-mail notifications and draft preservation, TOTP enrollment/login, recovery codes, disable/enable and forced password reset',flush=True)
            browser.close()
    finally:
        server.should_exit=True;t.join(timeout=5)
