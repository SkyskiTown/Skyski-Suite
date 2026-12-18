"""Real TLS Nginx + Chromium integration against local dummy services only."""
import os,sys,subprocess,tempfile,time,socket,threading,shutil
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from console import Store,create_app,totp
from deploy.render_nginx import render
from fastapi import FastAPI,Request
from fastapi.responses import JSONResponse
import uvicorn
from playwright.sync_api import sync_playwright,expect

def free_port():
    with socket.socket() as s:s.bind(('127.0.0.1',0));return s.getsockname()[1]
def start(app,port):
    server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=port,log_level='error',access_log=False))
    t=threading.Thread(target=server.run,daemon=True);t.start()
    for _ in range(100):
        if server.started:return server,t
        time.sleep(.05)
    raise RuntimeError('Server failed to start')
def main():
    out=Path(sys.argv[1] if len(sys.argv)>1 else 'test-artifacts');out.mkdir(parents=True,exist_ok=True)
    nginx=shutil.which('nginx');chromium=os.getenv('CHROMIUM_PATH') or shutil.which('chromium') or shutil.which('chromium-browser')
    if not nginx:raise RuntimeError('nginx required')
    with tempfile.TemporaryDirectory(prefix='skyski-proxy-') as tmp:
        d=Path(tmp);d.chmod(0o755);domain='skyski.test';key='local-only-test-proxy-key-1234567890';pw='local-only-test-password-12345';store=Store(d/'data',domain,key)
        admin,acodes=store.provision('owner01',pw,'admin');member,mcodes=store.provision('user01',pw)
        with store.db() as c:
            c.execute("INSERT INTO services VALUES('email.skyski.test','协作邮件中心','本地测试服务',1,0)");c.execute("INSERT INTO services VALUES('nas.skyski.test','NAS 管理','本地测试服务',1,1)");c.execute("INSERT INTO grants SELECT id,'email.skyski.test' FROM users WHERE name='user01'")
        mock=FastAPI()
        @mock.get('/')
        @mock.get('/private')
        def protected(req:Request):
            return {'protected':True,'host':req.headers.get('host'),'cookie':req.headers.get('cookie',''),'proxy_key_leaked':bool(req.headers.get('x-skyski-proxy-key'))}
        cp,mp,np=free_port(),free_port(),free_port();servers=[start(create_app(store),cp),start(mock,mp)]
        subprocess.run(['openssl','req','-x509','-nodes','-newkey','rsa:2048','-days','1','-subj','/CN=console.skyski.test','-addext','subjectAltName=DNS:console.skyski.test,DNS:email.skyski.test,DNS:nas.skyski.test','-keyout',str(d/'tls.key'),'-out',str(d/'tls.crt')],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        conf=d/'nginx.conf';generated=render(domain,key,str(d/'tls.crt'),str(d/'tls.key'),{'email.skyski.test':f'127.0.0.1:{mp}','nas.skyski.test':f'127.0.0.1:{mp}'},cp,listen=f'127.0.0.1:{np} ssl')
        conf.write_text(f'pid {d}/nginx.pid; error_log {d}/error.log; events {{ worker_connections 128; }} http {{ access_log off; {generated} }}',encoding='utf-8')
        subprocess.run([nginx,'-t','-c',str(conf),'-p',str(d)],check=True)
        proc=subprocess.Popen([nginx,'-c',str(conf),'-p',str(d),'-g','daemon off;'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            time.sleep(.3);assert proc.poll() is None
            with sync_playwright() as p:
                args=['--no-sandbox','--no-proxy-server',f'--host-resolver-rules=MAP *.skyski.test 127.0.0.1:{np}'];b=p.chromium.launch(executable_path=chromium,args=args)
                ctx=b.new_context(ignore_https_errors=True,viewport={'width':1440,'height':900});page=ctx.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                central='https://console.skyski.test';email='https://email.skyski.test';nas='https://nas.skyski.test'
                # Direct service request must send the browser through the central MFA gate.
                page.goto(email+'/private');expect(page.locator('#login')).to_be_visible();assert page.url.startswith(central+'/enter?state=');expect(page.locator('.logo')).to_be_visible();assert page.locator('.logo').evaluate('(img)=>img.complete && img.naturalWidth>0');expect(page.locator('header img.logo')).to_have_count(1);expect(page.locator('header img.logo')).to_have_attribute('src','/static/skyski.png');expect(page.locator('link[rel=icon]')).to_have_attribute('href','/static/skyski.png');expect(page.locator('#remember')).to_be_hidden();page.screenshot(path=str(out/'01-login.png'))
                page.locator('#username').fill('user01');page.locator('#password').fill(pw);page.get_by_role('button',name='继续').click();expect(page.locator('#factor-form')).to_be_visible();expect(page.locator('#remember')).not_to_be_checked();page.locator('#remember').check();page.screenshot(path=str(out/'02-mfa.png'))
                # A different tab still cannot access the protected backend before MFA.
                assert page.evaluate("async()=> (await fetch('/api/me')).status")==401
                page.locator('#code').fill(totp(member,int(time.time())//30));page.get_by_role('button',name='验证并登录').click();page.wait_for_url(email+'/');expect(page.locator('body')).to_contain_text('protected')
                info=page.evaluate('()=>JSON.parse(document.body.innerText)');assert info['protected'] and info['host']=='email.skyski.test' and not info['proxy_key_leaked'] and '__Host-skyski_service' not in info['cookie']
                # Direct service access works after MFA. Other service remains forbidden.
                page.goto(email+'/private');expect(page.locator('body')).to_contain_text('protected')
                page.goto(nas);expect(page.locator('body')).to_contain_text('没有访问该服务的权限')
                page.goto(central);expect(page.locator('#dashboard')).to_be_visible();expect(page.locator('#services a')).to_have_count(1);expect(page.locator('#admin')).to_have_count(0);expect(page.locator('#account')).to_have_text('普通用户');assert page.evaluate("async()=> (await fetch('/api/admin/catalog')).status")==403
                assert page.evaluate("async()=> (await fetch('/api/admin/services',{method:'POST',headers:{'Content-Type':'application/json','X-Skyski-Request':'1'},body:JSON.stringify({host:'nas.skyski.test',title:'Unauthorized'})})).status")==403
                page.screenshot(path=str(out/'03-member-console.png'))
                saved=ctx.storage_state()
                # Short-lived cross-domain state from a denied NAS entry may also persist.
                cookies=saved['cookies']
                assert any(v['name']=='__Host-skyski_trusted_device' and v['expires']>0 for v in cookies)
                assert all(v['expires']==-1 for v in cookies if v['name'] in ('__Host-skyski_console','__Host-skyski_service'))
                saved['cookies']=[v for v in cookies if v['name']=='__Host-skyski_trusted_device']
                ctx.close()
                b.close()
                b=p.chromium.launch(executable_path=chromium,args=args)
                ctx=b.new_context(ignore_https_errors=True,viewport={'width':1440,'height':900});page=ctx.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
                restored=b.new_context(ignore_https_errors=True,storage_state=saved,viewport={'width':390,'height':844});mobile=restored.new_page();mobile.goto(central);expect(mobile.locator('#login')).to_be_visible();expect(mobile.locator('#trusted-hint')).to_be_visible();mobile.screenshot(path=str(out/'09-reopened-password-required.png'));mobile.locator('#username').fill('user01');mobile.locator('#password').fill(pw);mobile.get_by_role('button',name='继续').click();expect(mobile.locator('#dashboard')).to_be_visible();expect(mobile.locator('#factor-form')).to_be_hidden();expect(mobile.locator('#admin')).to_have_count(0);mobile.screenshot(path=str(out/'06-member-mobile.png'),full_page=True)
                mobile.get_by_role('button',name='外观：跟随系统').click();mobile.get_by_role('button',name='外观：浅色').click();mobile.screenshot(path=str(out/'07-member-mobile-dark.png'),full_page=True)
                mobile.get_by_role('button',name='退出登录').click();expect(mobile.locator('#login')).to_be_visible();mobile.locator('#username').fill('user01');mobile.locator('#password').fill(pw);mobile.get_by_role('button',name='继续').click();expect(mobile.locator('#dashboard')).to_be_visible();mobile.get_by_role('button',name='忘记此设备').click();expect(mobile.locator('#forget-device')).to_be_hidden();mobile.get_by_role('button',name='退出登录').click();expect(mobile.locator('#login')).to_be_visible();mobile.locator('#username').fill('user01');mobile.locator('#password').fill(pw);mobile.get_by_role('button',name='继续').click();expect(mobile.locator('#factor-form')).to_be_visible();restored.close()
                page.goto(central);expect(page.locator('#login')).to_be_visible()
                page.goto(email);expect(page.locator('#login')).to_be_visible();assert page.url.startswith(central+'/enter?state=')
                page.goto(central);page.locator('#username').fill('owner01');page.locator('#password').fill(pw);page.get_by_role('button',name='继续').click();expect(page.locator('#factor-form')).to_be_visible();page.locator('#code').fill(totp(admin,int(time.time())//30));page.get_by_role('button',name='验证并登录').click();expect(page.locator('#dashboard')).to_be_visible();expect(page.locator('#admin')).to_be_visible();expect(page.locator('#services a')).to_have_count(2)
                assert all(v['expires']==-1 for v in ctx.cookies() if v['name']=='__Host-skyski_console')
                expect(page.locator('#account')).to_have_text('管理员');expect(page.locator('#grants .grant-row')).to_have_count(1);expect(page.locator('#grants')).not_to_contain_text('owner01');expect(page.locator('#audit')).not_to_contain_text('owner01');expect(page.locator('#logout')).to_have_text('退出登录');page.screenshot(path=str(out/'04-admin-console.png'),full_page=True)
                page.locator('#add-user').click();expect(page.locator('#new-user-form')).to_be_visible();page.screenshot(path=str(out/'12-new-user.png'),full_page=True)
                page.locator('#new-user-name').fill('user02');page.locator('#new-user-password').fill(pw);page.locator('#new-user-confirm').fill(pw);page.locator('#new-user-owner').fill(pw);page.get_by_role('button',name='创建用户',exact=True).click();expect(page.locator('#enrollment')).to_be_visible();expect(page.locator('#enrollment-secret')).not_to_be_empty();page.locator('#close-enrollment').click();expect(page.locator('#enrollment')).to_be_hidden();expect(page.locator('#enrollment-secret')).to_be_empty()
                account_row=page.locator('#grants .grant-row').filter(has=page.get_by_text('user02',exact=True));expect(account_row).to_be_visible();page.screenshot(path=str(out/'13-user-management.png'),full_page=True)
                for action in ('禁用','启用','强制下线','删除用户'):
                    account_row.get_by_role('button',name=action,exact=True).click();expect(page.locator('#user-action-form')).to_be_visible();page.locator('#action-owner').fill(pw);page.locator('#confirm-user-action').click();expect(page.locator('#user-action-form')).to_be_hidden()
                    if action=='删除用户':expect(account_row).to_have_count(0)
                    else:expect(account_row.get_by_role('button',name='启用' if action=='禁用' else '禁用',exact=True)).to_be_visible()
                expect(page.locator('#service-form')).to_be_hidden()
                assert page.locator('#service-form').evaluate("(form)=>typeof form.reset==='function'")
                page.locator('#add-service').click();expect(page.locator('#service-form')).to_be_visible()
                page.locator('#host').fill('cancelled.skyski.test');page.locator('#title').fill('Cancelled')
                page.locator('#cancel-service').click();expect(page.locator('#service-form')).to_be_hidden();expect(page.locator('#services a')).to_have_count(2)
                page.locator('#add-service').click();expect(page.locator('#service-form')).to_be_visible();expect(page.locator('#host')).to_have_value('');expect(page.locator('#title')).to_have_value('');expect(page.locator('#host')).to_be_editable();expect(page.locator('#active')).to_be_checked();expect(page.locator('#order')).to_have_value('0')
                assert not errors,errors
                page.screenshot(path=str(out/'10-add-service.png'),full_page=True)
                page.locator('#host').fill('server.skyski.test');page.locator('#title').fill('服务器管理');page.locator('#description').fill('示例后台');page.locator('#order').fill('2');page.get_by_role('button',name='保存',exact=True).click();expect(page.locator('#services a')).to_have_count(3)
                page.locator('#grants .grant-row').filter(has=page.get_by_text('user01',exact=True)).get_by_text('服务器管理 (server.skyski.test)',exact=True).click();expect(page.locator('#notice')).to_contain_text('访问权限已更新')
                row=page.locator('#catalog .catalog-row').filter(has_text='server.skyski.test');row.get_by_role('button',name='编辑',exact=True).click();expect(page.locator('#host')).not_to_be_editable();page.locator('#title').fill('服务器管理（编辑）');page.get_by_role('button',name='保存',exact=True).click();expect(row).to_contain_text('服务器管理（编辑）');expect(page.locator('#service-form')).to_be_hidden();assert not errors,errors;page.screenshot(path=str(out/'11-service-catalog.png'),full_page=True)
                page.once('dialog',lambda d:d.dismiss());row.get_by_role('button',name='删除',exact=True).click();expect(row).to_have_count(1)
                page.once('dialog',lambda d:d.accept());row.get_by_role('button',name='删除',exact=True).click();expect(row).to_have_count(0);expect(page.locator('#services a')).to_have_count(2);expect(page.locator('#grants')).not_to_contain_text('server.skyski.test')
                page.get_by_role('button',name='外观：跟随系统').click();page.get_by_role('button',name='外观：浅色').click();page.screenshot(path=str(out/'05-dark-console.png'),full_page=True)
                page.locator('#services a').filter(has_text='NAS 管理').click();page.wait_for_url(nas+'/');assert page.evaluate('()=>JSON.parse(document.body.innerText).protected')
                page.goto(central);grant=page.locator('#grants .grant-row').filter(has=page.get_by_text('user01',exact=True)).get_by_role('checkbox',name='协作邮件中心 (email.skyski.test)');expect(grant).to_be_checked();grant.uncheck();expect(page.locator('#notice')).to_contain_text('访问权限已更新');page.get_by_role('button',name='退出登录').click();expect(page.locator('#login')).to_be_visible();page.goto(nas);expect(page.locator('#login')).to_be_visible()
                other=b.new_context(ignore_https_errors=True,viewport={'width':1440,'height':900});no_grants=other.new_page();no_grants.goto(central);no_grants.locator('#username').fill('user01');no_grants.locator('#password').fill(pw);no_grants.get_by_role('button',name='继续').click();expect(no_grants.locator('#factor-form')).to_be_visible();no_grants.locator('#code').fill(mcodes[0]);no_grants.get_by_role('button',name='验证并登录').click();expect(no_grants.locator('#empty')).to_be_visible();expect(no_grants.locator('#account')).to_have_text('普通用户');expect(no_grants.locator('#admin')).to_have_count(0);expect(no_grants.locator('#services a')).to_have_count(0);no_grants.screenshot(path=str(out/'08-member-no-services.png'),full_page=True);other.close()
                assert not errors,errors
                print('PASS: real HTTPS Nginx auth_request, direct URL MFA, host-only session cookies, upstream cookie stripping, service ACL, dashboard/CRUD/grants, dark mode, global logout and reauthentication; password-required long-term trusted-device login after browser process restart, session-only cookies, device revocation, member API rejection and mobile/no-grant views',flush=True)
                b.close()
        finally:
            proc.terminate();proc.wait(timeout=10)
            for server,t in servers:server.should_exit=True;t.join(timeout=5)
if __name__=='__main__':main()
