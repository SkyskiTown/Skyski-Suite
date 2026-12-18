"""Real Chromium PWA resources, offline shell and worker push handling.
Browser-vendor subscription/transport is simulated; no external FCM credentials.
"""
import os,sys,tempfile,threading,time,socket,json
from pathlib import Path
from email.message import EmailMessage
from playwright.sync_api import sync_playwright,expect
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
OUT=Path(sys.argv[1]);OUT.mkdir(parents=True,exist_ok=True)
with tempfile.TemporaryDirectory() as data:
    with socket.socket() as s:
        s.bind(('127.0.0.1',0));port=s.getsockname()[1]
    base='http://localhost:'+str(port)
    os.environ.update(DATA_DIR=data,PUBLIC_URL=base,AI_MODE='off',WEB_PUSH_ENABLED='true',WEB_PUSH_CONTACT='mailto:admin@example.org')
    import app as a
    import web_push as push
    import uvicorn
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives import serialization
    # Never send to an external service in CI. The queue itself is tested separately.
    push.worker=lambda a:None
    a.init()
    with a.db() as c:a.add_user(c,'管理员','pwa-test-password-123','admin')
    server=uvicorn.Server(uvicorn.Config(a.app,host='127.0.0.1',port=port,log_level='error'))
    t=threading.Thread(target=server.run,daemon=True);t.start()
    for _ in range(100):
        if server.started:break
        time.sleep(.05)
    assert server.started
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH','/usr/bin/chromium'),args=['--no-sandbox','--no-proxy-server'])
            ctx=browser.new_context(permissions=['notifications'])
            page=ctx.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
            # The site uses the genuine PushManager interface; replace only the remote
            # browser-vendor subscription step to exercise all local code deterministically.
            point=ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(serialization.Encoding.X962,serialization.PublicFormat.UncompressedPoint)
            sub={'endpoint':'https://fcm.googleapis.com/fcm/send/ci-test','keys':{'p256dh':push.b64(point),'auth':push.b64(os.urandom(16))}}
            ctx.add_init_script("""(()=>{const data="""+json.dumps(sub)+""";const key='ci-push-subscription';const create=()=>({endpoint:data.endpoint,options:{applicationServerKey:null},toJSON:()=>data,unsubscribe:async()=>{localStorage.removeItem(key);return true}});PushManager.prototype.getSubscription=async function(){return localStorage.getItem(key)?create():null};PushManager.prototype.subscribe=async function(opts){localStorage.setItem(key,'1');return create()}})()""")
            page.goto(base);expect(page.locator('#loginform')).to_be_visible()
            # Check event cancellation, not actual OS/browser-chrome prompt display.
            expect(page.locator('#login-install-app, #install-app')).to_have_count(0)
            assert page.evaluate("()=>window.dispatchEvent(new Event('beforeinstallprompt',{cancelable:true}))")
            expect(page.locator('link[rel=manifest]')).to_have_attribute('href','/manifest.webmanifest')
            page.screenshot(path=str(OUT/'pwa-login-native-install.png'))
            manifest=page.evaluate("fetch('/manifest.webmanifest').then(r=>r.json())")
            assert manifest['display']=='standalone' and len(manifest['icons'])==3
            page.wait_for_function("()=>navigator.serviceWorker.ready.then(r=>!!r.active)")
            page.locator('#username').fill('管理员');page.locator('#password').fill('pwa-test-password-123');page.get_by_role('button',name='登录',exact=True).click()
            expect(page.locator('#compose')).to_be_visible()
            page.wait_for_function('()=>lastEvent !== null && mailCursor !== null')
            page.wait_for_function('()=>!!navigator.serviceWorker.controller')
            page.locator('.account-menu summary').evaluate('(e)=>{e.parentElement.open=true}')
            expect(page.locator('#browser-notification-settings')).to_be_visible()
            expect(page.locator('#background-push-settings')).to_be_visible()
            expect(page.locator('#login-install-app, #install-app')).to_have_count(0)
            assert page.evaluate("()=>window.dispatchEvent(new Event('beforeinstallprompt',{cancelable:true}))")
            expect(page.locator('link[rel=manifest]')).to_have_attribute('href','/manifest.webmanifest')
            page.get_by_role('button',name='启用后台推送',exact=True).click()
            expect(page.get_by_role('button',name='关闭后台推送',exact=True)).to_be_visible()
            page.screenshot(path=str(OUT/'pwa-push-settings.png'))
            with a.db() as c:
                row=c.execute('SELECT encrypted FROM push_subscriptions').fetchone()
                proof=json.loads(a.FERNET.decrypt(row[0]))['proof']
            # A genuine worker-generated notification is already verified by account_security_live.
            # Deliver a synthetic DevTools Push event, using the real worker and Notification API.
            control=ctx.new_page()
            cdp=ctx.new_cdp_session(control)
            registrations=[]
            cdp.on('ServiceWorker.workerRegistrationUpdated',lambda e:registrations.extend(e['registrations']))
            cdp.send('ServiceWorker.enable')
            for _ in range(100):
                if any(r['scopeURL']==base+'/' and not r['isDeleted'] for r in registrations):break
                page.wait_for_timeout(100)
            reg=next(r for r in registrations if r['scopeURL']==base+'/' and not r['isDeleted'])
            payload={'kind':'mail','uid':1,'mid':999,'proof':proof,'nid':999}
            cdp.send('ServiceWorker.deliverPushMessage',{'origin':base,'registrationId':reg['registrationId'],'data':json.dumps(payload)})
            page.wait_for_function("async()=> (await (await navigator.serviceWorker.ready).getNotifications()).some(n=>n.data.mid===999)",timeout=10000)
            # SSE and Web Push share the exact same notification identity.
            assert page.evaluate("async()=>workerNotice(await navigator.serviceWorker.ready,{message_id:999},1)")
            assert page.evaluate("async()=> (await (await navigator.serviceWorker.ready).getNotifications()).filter(n=>n.data.mid===999).length")==1
            # All application tabs are closed when a second push is delivered.
            page.close()
            payload['mid']=1000;payload['nid']=1000
            cdp.send('ServiceWorker.deliverPushMessage',{'origin':base,'registrationId':reg['registrationId'],'data':json.dumps(payload)})
            page=ctx.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
            page.goto(base)
            page.wait_for_function("async()=> (await (await navigator.serviceWorker.ready).getNotifications()).some(n=>n.data.mid===1000)",timeout=10000)
            # Simulated PushManager subscription survives tab closure through localStorage.
            page.locator('.account-menu summary').evaluate('(e)=>{e.parentElement.open=true}')
            expect(page.get_by_role('button',name='关闭后台推送',exact=True)).to_be_visible(timeout=10000)
            page.get_by_role('button',name='关闭后台推送',exact=True).click()
            expect(page.get_by_role('button',name='启用后台推送',exact=True)).to_be_visible()
            with a.db() as c:assert c.execute('SELECT count(*) FROM push_subscriptions').fetchone()[0]==0
            # No authenticated response is cached. Navigate an offline installed app.
            ctx.set_offline(True)
            page.goto(base,wait_until='domcontentloaded')
            expect(page.get_by_text('无法连接服务器。请检查网络连接后重新打开或刷新应用。',exact=True)).to_be_visible()
            assert page.locator('#workspace').count()==0 and page.locator('#password').count()==0
            page.screenshot(path=str(OUT/'pwa-offline.png'))
            ctx.set_offline(False);page.goto(base)
            expect(page.locator('#compose')).to_be_visible()
            assert not errors,errors
            print('PASS: actual Chromium PWA manifest, native installation event not canceled, no custom installation buttons, service worker, native notification, simulated remote subscription and push event, deduplication, unsubscribe, offline shell and reconnection',flush=True)
            browser.close()
    finally:
        server.should_exit=True;t.join(timeout=5)
