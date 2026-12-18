"""Browser acceptance for Console-managed MCSManager; no mocked service responses."""
import base64,hashlib,json,os,subprocess,time
from pathlib import Path
from urllib.parse import urlsplit,parse_qs
from playwright.sync_api import sync_playwright,expect

def accept_browser(c,m,pw,codes,cert,workspace,minecraft_mode=False,docker_container=None):
    # Trust only the generated test certificate public key, not every certificate.
    public=subprocess.check_output(['openssl','x509','-in',str(cert),'-pubkey','-noout'])
    der=subprocess.check_output(['openssl','pkey','-pubin','-outform','DER'],input=public)
    pin=base64.b64encode(hashlib.sha256(der).digest()).decode()
    hosts={urlsplit(c).hostname,urlsplit(m).hostname}
    terminal=m+'/#/instances/terminal?daemonId=fixture-daemon&instanceId=fixture-instance'
    files=m+'/#/instances/terminal/files?daemonId=fixture-daemon&instanceId=fixture-instance'
    other=m+'/#/instances/terminal?daemonId=fixture-daemon&instanceId=ungranted-instance'
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True,args=['--ignore-certificate-errors-spki-list='+pin])
        def context():
            ctx=browser.new_context(locale='en-US',viewport={'width':1600,'height':1000},accept_downloads=True)
            # Isolate the browser from public update/marketplace URLs. All test
            # application requests use the real HTTPS Console and panel.
            ctx.route('**/*',lambda route:route.continue_() if urlsplit(route.request.url).hostname in hosts else route.abort())
            return ctx
        owner=context();member=context();denied=context()
        try:
            def login(ctx,name,index=0):
                page=ctx.new_page()
                page.set_default_timeout(20000)
                page.goto(c+'/')
                page.locator('#username').fill(name)
                page.locator('#password').fill(pw)
                page.locator('#login-form button.primary').click()
                expect(page.locator('#factor-form')).to_be_visible()
                page.locator('#code').fill(codes[name][index])
                page.locator('#factor-form button.primary').click()
                expect(page.locator('#dashboard')).to_be_visible()
                return page
            def enter(page):
                page.locator('#services a.service').filter(has_text='MCSManager').click()
                page.wait_for_url(m+'/**')
                # The native SPA must finish SSO, not just serve a static HTML shell.
                page.wait_for_function("location.hash.startsWith('#/instances') || location.hash.startsWith('#/customer')",timeout=30000)
            def wait_file(name,expected=None,timeout=25):
                target=workspace/name
                deadline=time.monotonic()+timeout
                while time.monotonic()<deadline:
                    if target.is_file():
                        data=target.read_bytes()
                        if expected is None or data==expected:return data
                    op.wait_for_timeout(150)
                raise AssertionError('Expected disk file/content not reached: '+name)
            def control(page,verb):
                # Pinned Terminal.vue has both text-button and IconBtn layouts.
                # Ant Design icons contribute their own accessible names.
                icons={'Start':'play-circle','Stop':'pause-circle','Restart':'redo'}
                icon=icons[verb]
                return page.locator(f'button:visible:has(> .anticon-{icon}), span.btn:visible:has(> .anticon-{icon})')
            def expect_control(page,verb):
                expect(control(page,verb)).to_be_visible(timeout=30000)
            def lifecycle(page,verb,path):
                # Select the actual native UI control; never call the lifecycle API directly.
                button=control(page,verb)
                if verb=='Restart' and not button.count():
                    terminal_card=page.locator('.containerWrapper').filter(has=page.locator('.command-input'))
                    trigger=terminal_card.locator('span.btn:has(> .anticon-down)')
                    expect(trigger).to_be_visible()
                    trigger.hover()
                    menu=page.locator('.ant-dropdown:visible [role="menuitem"]').filter(has=page.locator('.anticon-redo'))
                    expect(menu).to_be_visible()
                    button=menu
                is_text_button=button.evaluate("el=>el.tagName==='BUTTON'")
                with page.expect_response(lambda r:urlsplit(r.url).path==path,timeout=30000) as pending:
                    button.click()
                    # The text-button layout uses Popconfirm; the icon/menu layout
                    # invokes the native handler directly. Wait for the popup if needed.
                    if is_text_button:
                        confirmation=page.locator('.ant-popover:visible .ant-btn-primary')
                        expect(confirmation).to_be_visible(timeout=5000)
                        confirmation.click()
                r=pending.value
                assert r.status==200 and r.json().get('status')==200,(path,r.status,r.text()[:200])
                print('PASS native browser '+verb+' request accepted',flush=True)
            def browser_me(page):
                # Browser fetch uses Chromium's exact test-certificate pin.
                # Playwright APIRequestContext uses a separate TLS implementation.
                return page.evaluate("""async()=>{const r=await fetch('/api/auth/',{headers:{'X-Requested-With':'XMLHttpRequest'},redirect:'manual'});return {status:r.status,type:r.type,data:r.ok?(await r.json()).data:null}}""")
            op=login(owner,'owner01');enter(op)
            mp=login(member,'member01');enter(mp)
            dp=login(denied,'denied01')
            expect(dp.locator('#services a.service')).to_have_count(0)
            r=dp.goto(m+'/_skyski/start')
            assert r.status==403,(r.status,dp.url)
            print('PASS Chromium Console password + second factor, service link, native SSO and denied account',flush=True)

            # Use the native SPA's actual controls, not lifecycle HTTP calls.
            frames=[];sockets=[];outgoing=[];socket_events=[]
            def ws(w):
                if urlsplit(w.url).hostname==urlsplit(m).hostname:
                    sockets.append(w)
                    w.on('framereceived',lambda payload:frames.append(payload if isinstance(payload,str) else payload.decode(errors='replace')))
                    def sent(payload):
                        # Record event names only, never grant/password values.
                        if isinstance(payload,str) and payload.startswith('42'):
                            try:outgoing.append(json.loads(payload[2:])[0])
                            except (ValueError,IndexError,TypeError):pass
                    w.on('framesent',sent)
                    w.on('close',lambda _:socket_events.append('closed'))
                    w.on('socketerror',lambda _:socket_events.append('error'))
            op.on('websocket',ws)
            op.goto(terminal)
            command=op.locator('.command-input input')
            try:expect(command).to_be_enabled(timeout=30000)
            except AssertionError:
                print('Browser terminal diagnostic: outgoing events='+str(outgoing)+', socket events='+str(socket_events),flush=True)
                raise
            assert outgoing and outgoing[0]=='stream/auth',outgoing
            assert any('stream/auth' in f and 'true' in f for f in frames),'missing stream authorization'
            print('PASS Chromium terminal authenticated and command input enabled',flush=True)
            if minecraft_mode:
                from mcsm_minecraft import accept_minecraft
                accept_minecraft(op,workspace,frames,command,lifecycle,expect_control,docker_container=docker_container)
                return
            expect_control(op,'Start')
            lifecycle(op,'Start','/api/protected_instance/open')
            pid1=wait_file('browser-process.pid').strip()
            assert pid1.isdigit()
            expect_control(op,'Stop')
            command.fill('browser-echo-acceptance');command.press('Enter')
            wait_file('browser-command.txt',b'browser-echo-acceptance')
            deadline=time.monotonic()+15
            while time.monotonic()<deadline and not any('SKYSKI_ECHO:browser-echo-acceptance' in f for f in frames):op.wait_for_timeout(100)
            assert any('SKYSKI_ECHO:browser-echo-acceptance' in f for f in frames),'native terminal output absent from browser WebSocket'
            print('PASS Chromium instance Start and actual process terminal input/output',flush=True)

            lifecycle(op,'Restart','/api/protected_instance/restart')
            deadline=time.monotonic()+25
            pid2=pid1
            while time.monotonic()<deadline:
                pidfile=workspace/'browser-process.pid'
                if pidfile.exists():
                    pid2=pidfile.read_bytes().strip()
                    if pid2.isdigit() and pid2!=pid1:break
                op.wait_for_timeout(150)
            assert pid2.isdigit() and pid2!=pid1,'restart did not create a new process'
            print('PASS native restart changed PID '+pid1.decode()+' -> '+pid2.decode(),flush=True)
            expect_control(op,'Stop')
            expect(op.locator('.ant-modal-wrap:visible')).to_have_count(0,timeout=5000)
            lifecycle(op,'Stop','/api/protected_instance/stop')
            expect_control(op,'Start')
            deadline=time.monotonic()+10
            while time.monotonic()<deadline and (workspace/'browser-process.pid').exists():op.wait_for_timeout(100)
            assert not (workspace/'browser-process.pid').exists(),'process did not stop'
            print('PASS Chromium native Restart changes PID and Stop exits process with live status',flush=True)

            # Ordinary user can see granted instance, but native route/API must
            # deny access to an unrelated instance. Browser requests use its
            # real cookies; do not spoof identity or inject a token.
            mp.goto(terminal)
            expect(mp.locator('.command-input input')).to_be_enabled(timeout=30000)
            # Allow the initial SPA request burst to drain without bypassing rate limits.
            mp.wait_for_timeout(1100)
            result=mp.evaluate("""async()=>{const headers={'X-Requested-With':'XMLHttpRequest'};const token=(await (await fetch('/api/auth/token',{headers})).json()).data;if(typeof token!=='string'||!token)throw Error('No session token');const request=async(uuid)=>{const r=await fetch('/api/instance?'+new URLSearchParams({token,daemonId:'fixture-daemon',uuid}),{headers});return {http:r.status,body:await r.json()}};return {granted:await request('fixture-instance'),denied:await request('ungranted-instance')}}""")
            granted=result['granted'];denial=result['denied']
            assert granted['http']==200 and granted['body']['status']==200 and granted['body']['data']['instanceUuid']=='fixture-instance',(granted['http'],granted['body'].get('status'))
            assert denial['http']==403 and denial['body']['status']==403 and denial['body']['data']=='Insufficient Permissions',denial
            print('PASS Chromium member granted terminal and unrelated instance API denial',flush=True)

            transfer_requests=[];transfer_responses=[]
            def transfer_kind(url):
                path=urlsplit(url).path
                if path in ('/api/files/list','/api/files/upload','/api/files/download'):return path
                if path.startswith(('/upload-new/','/upload-piece/','/download/','/upload/')):return '/'+path.split('/')[1]
                return None
            def record_request(req):
                kind=transfer_kind(req.url)
                if kind:transfer_requests.append((kind,req.method,sorted(parse_qs(urlsplit(req.url).query,keep_blank_values=True).keys())))
            def record_response(res):
                kind=transfer_kind(res.url)
                if kind:transfer_responses.append((kind,res.status))
            owner.on('request',record_request);owner.on('response',record_response)
            op.goto(files)
            expect(op.locator('button.file-name').filter(has_text='download.txt')).to_be_visible(timeout=30000)
            # Avoid the initial page-load burst; retain native rate limits.
            op.wait_for_timeout(1100)
            # Select a file through the real upload menu's file input. This
            # exercises native frontend token issuance and chunk upload.
            payload=b'Browser upload through native UI\n'+bytes(range(256))*16384
            upload=op.locator('button:has(> .anticon-upload)').filter(has_text='Upload')
            expect(upload).to_be_visible();upload.hover()
            chooser=op.locator('.ant-dropdown:visible .ant-upload input[type=file]')
            chooser.set_input_files({'name':'browser-upload.bin','mimeType':'application/octet-stream','buffer':payload})
            try:
                wait_file('browser-upload.bin',payload,timeout=45)
                expect(op.locator('button.file-name').filter(has_text='browser-upload.bin')).to_be_visible(timeout=30000)
                assert any(k=='/api/files/upload' and 'token' in keys for k,_,keys in transfer_requests),'native API authentication token missing'
                data_requests=[(k,keys) for k,_,keys in transfer_requests if k in ('/upload-new','/upload-piece')]
                assert any(k=='/upload-new' for k,_ in data_requests) and sum(k=='/upload-piece' for k,_ in data_requests)>=3,data_requests
                assert all('token' not in keys for _,keys in data_requests),'native API token leaked to capability endpoint'
                assert all(status==200 for k,status in transfer_responses if k in ('/upload-new','/upload-piece')),transfer_responses
                assert sum(k=='/upload-piece' and status==200 for k,status in transfer_responses)>=3,transfer_responses
            except Exception:
                # Do not print capability URL, query values, cookies or payload.
                print('Browser file request diagnostics: '+str(transfer_requests),flush=True)
                print('Browser file response diagnostics: '+str(transfer_responses),flush=True)
                target=workspace/'browser-upload.bin'
                print('Disk file exists='+str(target.exists())+' size='+str(target.stat().st_size if target.exists() else 0),flush=True)
                raise
            print('PASS Chromium native file chooser and multi-piece actual disk upload',flush=True)
            downloaded=[]
            def listen_downloads(page):page.on('download',lambda dl:downloaded.append(dl))
            listen_downloads(op);owner.on('page',listen_downloads)
            row=op.locator('tr[data-row-key="download.txt"]')
            expect(row).to_be_visible()
            row.locator('button').filter(has=op.locator('.anticon-download')).click()
            deadline=time.monotonic()+20
            while time.monotonic()<deadline and not downloaded:op.wait_for_timeout(100)
            assert downloaded,'native browser download event not received'
            saved=workspace.parent/'browser-download-result'
            downloaded[0].save_as(str(saved))
            assert saved.read_bytes()==b'real-daemon-download'
            print('PASS Chromium native Download action and saved bytes',flush=True)

            # Logout from a different Console tab in the same browser profile.
            # A terminal must close without relying on a page refresh.
            op.goto(terminal)
            expect(op.locator('.command-input input')).to_be_enabled(timeout=30000)
            deadline=time.monotonic()+15
            while time.monotonic()<deadline and not any(not s.is_closed() for s in sockets):op.wait_for_timeout(100)
            assert any(not s.is_closed() for s in sockets),'no active browser terminal'
            active=[s for s in sockets if not s.is_closed()]
            logout=owner.new_page();logout.goto(c+'/');expect(logout.locator('#logout')).to_be_visible();logout.locator('#logout').click()
            expect(logout.locator('#login-form')).to_be_visible()
            deadline=time.monotonic()+15
            while time.monotonic()<deadline and any(not s.is_closed() for s in active):op.wait_for_timeout(100)
            assert all(s.is_closed() for s in active),'terminal remained open after logout'
            revoked=browser_me(op)
            assert revoked['status']==403 or revoked['type']=='opaqueredirect',revoked['status']
            assert browser_me(mp)['data']['userName']=='local-member'
            # Same browser profile, new account: no stale administrator access.
            logout.close()
            switched=login(owner,'member01',1);enter(switched)
            expect(switched).to_have_url(m+'/#/customer',timeout=30000)
            assert browser_me(switched)['data']['userName']=='local-member'
            print('PASS Chromium logout closes active terminal; independent session remains; same-profile account switch',flush=True)
        except Exception:
            # No force-click or unconditional dismissal: unexpected dialogs fail the
            # test, and their visible titles/body make the next failure actionable.
            for ctx in (owner,member,denied):
                for page in ctx.pages:
                    try:
                        dialogs=page.locator('.ant-modal-wrap:visible .ant-modal-content').all_inner_texts()
                        if dialogs:print('Browser unexpected dialog: '+str(dialogs)[:1000],flush=True)
                    except Exception:pass
            raise
        finally:
            owner.close();member.close();denied.close();browser.close()
