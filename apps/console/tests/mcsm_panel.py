"""Real pinned MCSManager panel and built UI behind Console/Nginx.
Test-only seeded accounts; no unsafe upstream integration-test bypass.
Strict acceptance checks expose remaining local-login/session isolation gaps.
"""
import json,os,shutil,socket,ssl,subprocess,sys,tempfile,time,uuid
from pathlib import Path
import bcrypt,httpx,websocket
from test_proxy_integration import free_port,start
from console import Store,create_app
from deploy.render_nginx import render
from deploy.service_profiles import settings
from mcsm_real_daemon import start_daemon,stop_daemon,accept_disk

C='https://console.skyski.test';M='https://mcsm.skyski.test'
PW='Local-Console-Password-123'
LOCAL='Local-Panel-Password-123'
PROXY='local-mcsm-panel-proxy-key-123456789'
GATEWAY='local-mcsm-identity-gateway-key-123456789'
H={'Origin':C,'X-Skyski-Request':'1'}
AJAX={'X-Requested-With':'XMLHttpRequest'}

def main():
    upstream=Path(sys.argv[1]).resolve()
    sockets='--sockets' in sys.argv[2:]
    files='--files' in sys.argv[2:]
    chunks='--chunks' in sys.argv[2:]
    real_daemon='--real-daemon' in sys.argv[2:]
    browser_mode='--browser' in sys.argv[2:]
    aio_mode='--all-in-one' in sys.argv[2:]
    docker_mode='--docker' in sys.argv[2:] or aio_mode
    assert not docker_mode or real_daemon
    # Optional Minecraft requires explicit run-scoped EULA consent below.
    minecraft_mode='--minecraft' in sys.argv[2:]
    assert not minecraft_mode or (browser_mode and os.environ.get('SKYSKI_MC_EULA_ACCEPTED')=='1')
    assert not browser_mode or real_daemon
    assert not real_daemon or (sockets and files and chunks)
    assert not chunks or files
    assert not files or sockets,'File fixture requires sockets mode'
    app=upstream/'panel/production/app.js'
    if not docker_mode:
        assert app.is_file()
        assert (upstream/'frontend/dist/index.html').is_file()
    failures=[]
    def acceptance(ok,message):
        print(('PASS ' if ok else 'FAIL ')+message,flush=True)
        if not ok:failures.append(message)
    with tempfile.TemporaryDirectory(prefix='skyski-mcsm-panel-') as tmp:
        d=Path(tmp)
        panel=d/'aio-data/web' if aio_mode else d/'panel'
        panel.mkdir(parents=True)
        if aio_mode:
            # The shipped launcher has fixed private service ports. Refuse any
            # unrelated listener rather than stopping other CI services.
            for service_port in (23333,24444):
                # TIME_WAIT from the previous disposable run is not a listener.
                # Reuse closed addresses, but never stop or bypass a live service.
                deadline=time.monotonic()+30
                while True:
                    with socket.socket() as check:
                        check.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
                        try:
                            check.bind(('127.0.0.1',service_port))
                            break
                        except OSError:
                            if time.monotonic()>=deadline:raise
                    time.sleep(.5)
        if not docker_mode:
            shutil.copy(upstream/'panel/package.json',panel/'package.json')
            shutil.copytree(upstream/'frontend/dist',panel/'public')
        profiles=settings(C,'halo.skyski.test','mcsm.skyski.test','h'*43,'m'*43)
        os.environ['CONSOLE_OIDC_CLIENTS']=json.dumps(profiles['console'])
        os.environ['SKYSKI_MCSM_GATEWAY_KEY']=GATEWAY;os.environ['SKYSKI_MCSM_GATEWAY_HOST']='mcsm.skyski.test'
        store=Store(d/'data','skyski.test',PROXY)
        codes={}
        for name,role in [('owner01','admin'),('member01','member'),('unbound01','member'),('denied01','member')]:
            _,codes[name]=store.provision(name,PW,role)
        with store.db() as db:
            db.execute("INSERT INTO services VALUES('mcsm.skyski.test','MCSManager','panel test',1,0)")
            db.execute("INSERT INTO grants SELECT id,'mcsm.skyski.test' FROM users WHERE name IN ('member01','unbound01')")
            identities={r['name']:(r['id'],r['subject']) for r in db.execute('SELECT u.id,u.name,i.subject FROM users u JOIN user_subjects i ON i.uid=u.id')}
        port=23333 if aio_mode else free_port()
        configdir=panel/'data/SystemConfig';configdir.mkdir(parents=True)
        (configdir/'config.json').write_text(json.dumps({**profiles['mcsm'],'httpIp':'127.0.0.1','httpPort':port,'reverseProxyMode':True,'reverseProxyHeader':'X-Real-IP','enableApiKey':False,'loginCheckIp':False,'redisUrl':'','prefix':'','language':'en_us','ssl':False,'gzip':False,'businessMode':False,'dataPlane':'proxy',**({'updateSourceUrl':'http://127.0.0.1:1/never-fetch-in-docker','updateSourceUrlFallback':'http://127.0.0.1:1/never-fetch-in-docker'} if docker_mode else {})}))
        ud=panel/'data/User';ud.mkdir()
        fixture=None
        if sockets:
            dp=24444 if aio_mode else free_port();rd=panel/'data/RemoteServiceConfig';rd.mkdir()
            daemon_key='local-fixture-daemon-key-0000000000000000' if aio_mode else 'local-fixture-daemon-key'
            (rd/'fixture-daemon.json').write_text(json.dumps({'ip':'127.0.0.1','port':dp,'prefix':'','apiKey':daemon_key,'remarks':'test fixture'}))
        hashed=bcrypt.hashpw(LOCAL.encode(),bcrypt.gensalt()).decode()
        for console_name,local_name,role in [('owner01','local-owner',10),('member01','local-member',1),('unbound01','local-unbound',1)]:
            uid=uuid.uuid4().hex
            bound=console_name!='unbound01'
            (ud/(uid+'.json')).write_text(json.dumps({'uuid':uid,'userName':local_name,'passWord':hashed,'passWordType':1,'permission':role,'isInit':True,'instances':[{'daemonId':'fixture-daemon','instanceUuid':'fixture-instance'}] if sockets and console_name=='member01' else [],'apiKey':'','open2FA':False,'ssoBound':bound,'ssoSub':identities[console_name][1] if bound else ''}))
        cp=free_port();server,thread=start(create_app(store),cp)
        cert=d/'tls.crt';priv=d/'tls.key'
        subprocess.run(['openssl','req','-x509','-nodes','-newkey','rsa:2048','-days','1','-subj','/CN=console.skyski.test','-addext','subjectAltName=DNS:console.skyski.test,DNS:mcsm.skyski.test','-keyout',str(priv),'-out',str(cert)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        conf=d/'nginx.conf'
        generated=render('skyski.test',PROXY,str(cert),str(priv),{'mcsm.skyski.test':f'127.0.0.1:{port}'},cp,listen='127.0.0.1:443 ssl',mcsm_gateway_key=GATEWAY,mcsm_gateway_host='mcsm.skyski.test',mcsm_socket_enabled=sockets,mcsm_files_enabled=files)
        conf.write_text(f'pid {d}/nginx.pid; error_log {d}/error.log; events {{ worker_connections 128; }} http {{ access_log off; {generated} }}')
        subprocess.run(['nginx','-t','-c',str(conf),'-p',str(d)],check=True)
        nginx=subprocess.Popen(['nginx','-c',str(conf),'-p',str(d),'-g','daemon off;'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        log=d/'panel.log'
        env={**os.environ,'SKYSKI_MCSM_GATEWAY_KEY':GATEWAY,'NODE_EXTRA_CA_CERTS':str(cert),'NO_PROXY':'console.skyski.test,mcsm.skyski.test,127.0.0.1'}
        env['SKYSKI_MCSM_SOCKET_ENABLED']='1' if sockets else '0';env['SKYSKI_MCSM_FILES_ENABLED']='1' if files else '0';env['SKYSKI_MCSM_CONSOLE_PORT']=str(cp)
        env['SKYSKI_MCSM_CHUNKS_ENABLED']='1' if chunks else '0'
        env['SKYSKI_MCSM_CHUNK_KEY']='local-fixture-chunk-key-12345678901234567890'
        if real_daemon:
            fixture,workspace,daemon_log=start_daemon(upstream,d,dp,env,browser_mode=browser_mode,minecraft_mode=minecraft_mode,docker_mode=docker_mode,aio_mode=aio_mode)
        elif sockets:
            fixture=subprocess.Popen(['node',str(Path(__file__).with_name('mcsm_daemon_fixture.cjs')),str(upstream/'panel/package.json'),str(dp)],stdout=subprocess.DEVNULL,stderr=subprocess.STDOUT)
            for _ in range(100):
                if fixture.poll() is not None:raise RuntimeError('Fixture exited')
                try:
                    httpx.get(f'http://127.0.0.1:{dp}/',trust_env=False,timeout=.2);break
                except httpx.HTTPError:time.sleep(.1)
            else:raise RuntimeError('Fixture not listening')
        with log.open('w') as fp:
            if aio_mode:
                from mcsm_docker_runtime import start_image
                proc=start_image('all-in-one',panel.parent,env,fp,extra_mounts=((workspace,workspace),(workspace.parent/'sibling',workspace.parent/'sibling')))
                fixture=proc
            elif docker_mode:
                from mcsm_docker_runtime import start_image
                proc=start_image('web',panel,env,fp)
            else:
                proc=subprocess.Popen(['node',str(app)],cwd=panel,env=env,stdout=fp,stderr=subprocess.STDOUT,stdin=subprocess.DEVNULL)
            try:
                for _ in range(120):
                    if proc.poll() is not None:raise RuntimeError('Panel exited during startup')
                    try:
                        if httpx.get(f'http://127.0.0.1:{port}/api/auth/status',trust_env=False,timeout=1).status_code==403:break
                    except httpx.HTTPError:pass
                    time.sleep(.5)
                else:raise RuntimeError('Panel did not start')
                tls=ssl.create_default_context(cafile=str(cert))
                def client():return httpx.Client(verify=tls,trust_env=False,follow_redirects=False,timeout=20)
                def login(c,name,index=0):
                    assert c.post(C+'/api/login',headers=H,json={'name':name,'password':PW}).status_code==200
                    assert c.post(C+'/api/verify',headers=H,json={'code':codes[name][index]}).status_code==200
                def enter(c):
                    r=c.get(M+'/_skyski/start',follow_redirects=True)
                    assert r.status_code==200 and str(r.url)==M+'/',r.text[:300]
                    assert '<html' in r.text.lower() or '<!doctype html' in r.text.lower()
                def sso(c):
                    r=c.get(M+'/api/auth/sso/authorize',follow_redirects=True)
                    assert r.status_code==200,r.text[:300]
                    return str(r.url)
                def me(c):return c.get(M+'/api/auth/',headers=AJAX)
                def lease(c):
                    check=httpx.get(f'http://127.0.0.1:{cp}/internal/check',headers={'Host':'mcsm.skyski.test','X-Skyski-Proxy-Key':PROXY,'Cookie':'__Host-skyski_service='+c.cookies.get('__Host-skyski_service',domain='mcsm.skyski.test')},trust_env=False)
                    assert check.status_code==204
                    return {'Host':'mcsm.skyski.test','X-Skyski-Mcsm-Gateway':GATEWAY,**{k:check.headers[k] for k in ('X-Skyski-Mcsm-Lease','X-Skyski-Subject','X-Skyski-Session')}}
                def live(headers):return httpx.get(f'http://127.0.0.1:{cp}/internal/mcsm/revalidate',headers=headers,trust_env=False).status_code
                def open_socket(c,extra=None):
                    cookie='; '.join(f'{x.name}={x.value}' for x in c.cookies.jar if x.domain.lstrip('.')=='mcsm.skyski.test')
                    ws=websocket.create_connection('wss://mcsm.skyski.test/socket.io/?EIO=4&transport=websocket',cookie=cookie,origin=M,header=extra or {},sslopt={'ca_certs':str(cert)},http_no_proxy=['mcsm.skyski.test'],timeout=8)
                    assert ws.recv().startswith('0');ws.send('40');assert ws.recv().startswith('40');return ws
                def send_event(ws,event,data):ws.send('42'+json.dumps([event,data]))
                def receive(ws,event):
                    deadline=time.monotonic()+8
                    while time.monotonic()<deadline:
                        msg=ws.recv()
                        if msg=='2':ws.send('3');continue
                        if msg.startswith('42'):
                            packet=json.loads(msg[2:]);assert packet[0]==event,packet;return packet[1]
                        raise AssertionError('Unexpected socket packet '+str(msg))
                    raise AssertionError('Event missing '+event)
                def disconnected(ws):
                    try:
                        msg=ws.recv();assert msg in ('','41'),msg
                    except websocket.WebSocketConnectionClosedException:pass
                    finally:ws.close()
                def stream_token(c):
                    token=c.get(M+'/api/auth/token',headers=AJAX).json()['data']
                    r=c.post(M+'/api/protected_instance/stream_channel',headers=AJAX,params={'token':token,'daemonId':'fixture-daemon','uuid':'fixture-instance'})
                    assert r.status_code==200 and r.json()['data']['addr']=='mcsm.skyski.test',r.text[:250]
                    return r.json()['data']['password']
                def file_token(c,op,target):
                    token=c.get(M+'/api/auth/token',headers=AJAX).json()['data']
                    r=c.get(M+'/api/files/'+op,headers=AJAX,params={'token':token,'daemonId':'fixture-daemon','uuid':'fixture-instance',('file_name' if op=='download' else 'upload_dir'):target})
                    assert r.status_code==200 and r.json()['data']['addr']=='mcsm.skyski.test',r.text[:250]
                    return r.json()['data']['password']
                def name(r):
                    if r.status_code!=200:return None
                    try:return r.json().get('data',{}).get('userName')
                    except (ValueError,AttributeError):return None
                if browser_mode:
                    from mcsm_browser import accept_browser
                    accept_browser(C,M,PW,codes,cert,workspace,minecraft_mode=minecraft_mode,docker_container=fixture.name if docker_mode else None)
                    print('ACTUAL MINECRAFT INSTANCE ACCEPTANCE PASSED' if minecraft_mode else 'ACTUAL CHROMIUM BUSINESS ACCEPTANCE PASSED',flush=True)
                    return
                with client() as owner,client() as member,client() as unbound,client() as denied:
                    assert owner.get(M+'/api/auth/').status_code==302
                    login(owner,'owner01');enter(owner)
                    config=owner.get(M+'/api/auth/sso/config').json()['data']
                    assert config['enabled'] and config['onlyMode'] and config['autoRedirect']
                    sso(owner);assert name(me(owner))=='local-owner'
                    owner_lease=lease(owner);assert live(owner_lease)==204
                    assert 'x-skyski-mcsm-lease' not in me(owner).headers
                    assert owner.get(M+'/internal/mcsm/revalidate',headers=owner_lease).status_code==404
                    assert owner.get(C+'/internal/mcsm/revalidate',headers={k:v for k,v in owner_lease.items() if k!='Host'}).status_code==404
                    token=owner.get(M+'/api/auth/token',headers=AJAX).json()['data']
                    assert owner.get(M+'/api/auth/overview',headers=AJAX,params={'token':token}).status_code==200
                    print('PASS real panel owner login, built frontend served and administrator API',flush=True)
                    if docker_mode:
                        # Keep the native request limit intact; exercise both authenticated
                        # upgrade RPCs against the real containers, not a mocked service.
                        time.sleep(1.1)
                        for side,version in [('panel','10.22.2'),('daemon','4.19.4')]:
                            params={'token':token,**({'uuid':'fixture-daemon'} if side=='daemon' else {})}
                            info=owner.get(M+'/api/upgrade/'+side+'_info',headers=AJAX,params=params)
                            assert info.status_code==200,(side,info.status_code,info.text[:200])
                            data=info.json()['data']
                            assert data['configured'] is False and data['updateAvailable'] is False and data['currentVersion'].lstrip('v')==version,data
                            attempt=owner.post(M+'/api/upgrade/'+side,headers=AJAX,params=params)
                            assert attempt.status_code==200,(side,attempt.status_code,attempt.text[:200])
                            result=attempt.json()['data']
                            assert result['started'] is False and result['message']=='Skyski Docker images must be upgraded together by replacing the images.',result
                        time.sleep(1.1)
                        print('PASS actual Docker Web and Daemon reject in-place upgrades despite configured update sources',flush=True)
                    login(member,'member01');enter(member);sso(member)
                    member_lease=lease(member);assert live(member_lease)==204
                    assert name(me(member))=='local-member'
                    token=member.get(M+'/api/auth/token',headers=AJAX).json()['data']
                    assert member.get(M+'/api/auth/overview',headers=AJAX,params={'token':token}).status_code==403
                    print('PASS real member login and admin API isolation',flush=True)
                    r=member.post(M+'/api/auth/login',headers=AJAX,json={'username':'local-owner','password':LOCAL})
                    acceptance(r.status_code!=200 and 'disabled' in r.text.lower(),'native password login rejected')
                    login(denied,'denied01')
                    assert denied.get(M+'/_skyski/start',follow_redirects=True).status_code==403
                    print('PASS Console service ACL rejects ungranted account',flush=True)
                    # Test the actual native first-binding path: no manual passwords are permitted by the requested policy.
                    login(unbound,'unbound01');enter(unbound);dest=sso(unbound)
                    assert 'console_account_unbound' in dest,dest
                    r=unbound.post(M+'/api/auth/sso/bind',headers=AJAX,json={'username':'local-unbound','password':LOCAL})
                    acceptance(r.status_code==403 and name(me(unbound)) is None,'native first-binding password must not log in')
                    if real_daemon:
                        assert not failures,'; '.join(failures)
                        # Check both permitted and forbidden instance details using real daemon data.
                        time.sleep(1.1)
                        token=member.get(M+'/api/auth/token',headers=AJAX).json()['data']
                        def detail(instance):
                            return member.get(M+'/api/instance',headers=AJAX,params={'token':token,'daemonId':'fixture-daemon','uuid':instance})
                        allowed=detail('fixture-instance')
                        assert allowed.status_code==200 and allowed.json()['data']['instanceUuid']=='fixture-instance',allowed.text[:200]
                        rejected=detail('ungranted-instance')
                        assert rejected.status_code==403 and rejected.json()['status']==403 and rejected.json()['data']=='Insufficient Permissions',rejected.text[:200]
                        print('PASS explicit instance detail ACL denial, authorized detail remains accessible',flush=True)
                        accept_disk(owner,member,C,M,H,file_token,dp,workspace,lease,live,owner_lease,member_lease)
                        print('ACTUAL DAEMON DISK ACCEPTANCE PASSED',flush=True)
                        return
                    if sockets:
                        owner_token=stream_token(owner);member_token=stream_token(member)
                        cross=open_socket(member)
                        send_event(cross,'stream/auth',{'data':{'password':owner_token}});disconnected(cross)
                        premature=open_socket(owner)
                        send_event(premature,'stream/resize',{'data':{'w':80,'h':24}});disconnected(premature)
                        owner_ws=open_socket(owner);member_ws=open_socket(member)
                        send_event(owner_ws,'stream/auth',{'data':{'password':owner_token}});assert receive(owner_ws,'stream/auth')['data'] is True
                        send_event(member_ws,'stream/auth',{'data':{'password':member_token}});assert receive(member_ws,'stream/auth')['data'] is True
                        send_event(owner_ws,'stream/input',{'data':{'command':'owner-fixture-echo'}});assert receive(owner_ws,'instance/stdout')['data']['text']=='owner-fixture-echo'
                        send_event(member_ws,'stream/input',{'data':{'command':'member-fixture-echo'}});assert receive(member_ws,'instance/stdout')['data']['text']=='member-fixture-echo'
                        replay=open_socket(owner)
                        send_event(replay,'stream/auth',{'data':{'password':owner_token}});disconnected(replay)
                        print('PASS native terminal socket token binding, replay rejection and fixture command round trip',flush=True)
                    if files:
                        download=file_token(owner,'download','fixture.txt');url=M+'/download/'+download+'/fixture.txt'
                        assert member.get(url).status_code==403
                        result=owner.get(url);assert result.status_code==200 and result.content==b'fixture-download-bytes'
                        assert result.headers['content-disposition'].startswith('attachment;') and result.headers['x-content-type-options']=='nosniff'
                        assert owner.get(url).status_code==403
                        ranged=file_token(owner,'download','fixture.txt');result=owner.get(M+'/download/'+ranged+'/fixture.txt',headers={'Range':'bytes=0-6'});assert result.status_code==206 and result.content==b'fixture'
                        upload=file_token(owner,'upload','.')
                        post_url=M+'/upload/'+upload;body={'file':('probe.txt',b'fixture-upload-bytes')}
                        assert member.post(post_url,headers={'Origin':M},files=body).status_code==403
                        assert owner.post(post_url,headers={'Origin':'https://wrong.example'},files=body).status_code==403
                        assert owner.post(M+'/upload-new/'+upload,headers={'Origin':M},params={'filename':'probe.txt','size':20}).status_code==403
                        assert owner.post(post_url,headers={'Origin':M},files=body).text=='OK'
                        assert owner.post(post_url,headers={'Origin':M},files=body).status_code==403
                        print('PASS real proxy download, byte range, multipart upload, replay and cross-account denial',flush=True)
                    if chunks:
                        def init_chunk(c,name,size):
                            # Native permission middleware allows 8 requests per rolling second,
                            # even for administrators on user-level routes. Exercise the normal
                            # API at a paced rate; never bypass or weaken production limits.
                            time.sleep(1.1)
                            token=file_token(c,'upload','.')
                            return c.post(M+'/upload-new/'+token,headers={'Origin':M},params={'filename':name,'size':size,'overwrite':'false','sum':''})
                        def piece(c,task,offset,data):
                            return c.post(M+'/upload-piece/'+task,headers={'Origin':M},params={'offset':offset},files={'file':('blob',data)})
                        def state():
                            return httpx.get(f'http://127.0.0.1:{dp}/_fixture',trust_env=False).json()
                        # Keep native session-wide rate limiting active throughout acceptance.
                        # Unknown query fields remain forbidden even for an otherwise valid grant.
                        time.sleep(1.1)
                        probe=file_token(owner,'upload','.')
                        assert owner.post(M+'/upload-new/'+probe,headers={'Origin':M},params={'filename':'unexpected-query.bin','size':6,'overwrite':'false','sum':'','token':'unexpected-api-token'}).status_code==403
                        r=init_chunk(owner,'resume.bin',6);assert r.status_code==200,r.text[:300]
                        task=r.json()['data']['id'];assert len(task)==64
                        assert piece(member,task,0,b'bad').status_code==403
                        assert piece(owner,task,0,b'abc').text=='OK'
                        r=init_chunk(owner,'resume.bin',6);assert r.status_code==200 and r.json()['data']=={'id':task,'received':[{'start':0,'end':3}]},r.text[:300]
                        assert piece(owner,task,3,b'def').text=='OK'
                        assert state()['completed']['resume.bin']==b'abcdef'.hex()
                        assert piece(owner,task,0,b'bad').status_code==403
                        print('PASS chunk resume, exact completed bytes and completed handle rejection',flush=True)
                        r=init_chunk(owner,'cancel.bin',6);assert r.status_code==200,r.text[:300]
                        cancel_task=r.json()['data']['id']
                        assert piece(owner,cancel_task,0,b'abc').text=='OK'
                        assert member.post(M+'/upload-new/'+cancel_task,headers={'Origin':M},params={'stop':'true'}).status_code==403
                        assert init_chunk(member,'cancel.bin',6).status_code==409
                        assert any(x['name']=='cancel.bin' for x in state()['writers'])
                        print('PASS chunk resume, bytes, external handle isolation and collision rejection',flush=True)
                    # Existing application cookies must never switch an account in a shared browser.
                    if files:
                        slow=file_token(owner,'download','slow.bin')
                        with owner.stream('GET',M+'/download/'+slow+'/slow.bin') as response:
                            assert response.status_code==200
                            download_chunks=response.iter_bytes();assert next(download_chunks)
                            assert owner.post(C+'/api/logout',headers=H,json={}).status_code==200
                            try:
                                for _ in download_chunks:pass
                            except httpx.RemoteProtocolError:pass
                            else:raise AssertionError('Revoked download completed instead of disconnecting')
                        print('PASS active download is interrupted after Console logout',flush=True)
                        if chunks:
                            deadline=time.monotonic()+10
                            while time.monotonic()<deadline and any(x['name']=='cancel.bin' for x in state()['writers']):time.sleep(.2)
                            assert not any(x['name']=='cancel.bin' for x in state()['writers']),state()
                            assert state()['canceled']>=1
                            print('PASS revoked chunk task is canceled at daemon protocol fixture',flush=True)
                    else:
                        assert owner.post(C+'/api/logout',headers=H,json={}).status_code==200
                    assert live(owner_lease)==403
                    assert live(member_lease)==204
                    if sockets:
                        disconnected(owner_ws)
                        send_event(member_ws,'stream/detail',{});assert receive(member_ws,'stream/detail')['data']['fixture'] is True
                        print('PASS real owner socket disconnected on Console logout; independent member socket remains live',flush=True)
                    assert me(owner).status_code in (302,403)
                    login(owner,'member01',1);enter(owner)
                    acceptance(name(me(owner)) is None,'previous administrator application session cannot survive Console account switch')
                    sso(owner);assert name(me(owner))=='local-member'
                    switched_lease=lease(owner);assert live(switched_lease)==204 and live(owner_lease)==403
                    assert owner.get(M+'/api/auth/overview',headers=AJAX,params={'token':owner.get(M+'/api/auth/token',headers=AJAX).json()['data']}).status_code==403
                    # Engine.IO bypasses Koa. Test both the generated proxy and the actual upstream.
                    upstream_url=f'http://127.0.0.1:{port}'
                    socket_params={'EIO':4,'transport':'polling'}
                    if not sockets:
                        assert owner.get(M+'/socket.io/',params=socket_params).status_code==403
                        polling=httpx.get(upstream_url+'/socket.io/',params=socket_params,trust_env=False)
                        assert polling.status_code==403 and polling.json()=={'code':4,'message':'Forbidden'},(polling.status_code,polling.text[:200])
                        ws_headers={'Connection':'Upgrade','Upgrade':'websocket','Sec-WebSocket-Version':'13','Sec-WebSocket-Key':'dGhlIHNhbXBsZSBub25jZQ=='}
                        ws_params={'EIO':4,'transport':'websocket'}
                        # Engine.IO 6.6.11 abortUpgrade always writes HTTP 400, even for FORBIDDEN.
                        # Require the precise refusal body, not just any non-101 status.
                        ws=httpx.get(upstream_url+'/socket.io/',params=ws_params,headers=ws_headers,trust_env=False)
                        assert ws.status_code==400 and ws.text=='Forbidden',(ws.status_code,ws.text[:200])
                        ws_proxy=owner.get(M+'/socket.io/',params=ws_params,headers=ws_headers)
                        assert ws_proxy.status_code==403,(ws_proxy.status_code,ws_proxy.text[:200])
                        print('PASS Engine.IO polling and WebSocket handshake explicitly forbidden',flush=True)
                    else:
                        assert owner.get(M+'/socket.io/',params=socket_params).status_code==400
                        ws_headers={'Connection':'Upgrade','Upgrade':'websocket','Sec-WebSocket-Version':'13','Sec-WebSocket-Key':'dGhlIHNhbXBsZSBub25jZQ==','Origin':M}
                        ws_params={'EIO':4,'transport':'websocket'}
                        direct=httpx.get(upstream_url+'/socket.io/',params=ws_params,headers=ws_headers,trust_env=False)
                        assert direct.status_code==400 and direct.text=='Forbidden',(direct.status_code,direct.text[:200])
                        with client() as anonymous:
                            assert anonymous.get(M+'/socket.io/',params=ws_params,headers={**ws_headers,'X-Skyski-Mcsm-Gateway':GATEWAY,'X-Skyski-Subject':identities['owner01'][1]}).status_code==302
                        wrong=owner.get(M+'/socket.io/',params=ws_params,headers={**ws_headers,'Origin':'https://wrong.example'})
                        assert wrong.status_code==400 and wrong.text=='Forbidden',(wrong.status_code,wrong.text[:200])
                        switched_ws=open_socket(owner);send_event(switched_ws,'stream/auth',{'data':{'password':stream_token(owner)}});assert receive(switched_ws,'stream/auth')['data'] is True
                        print('PASS actual WebSocket handshake blocks direct upstream, forged anonymous identity and cross-origin request',flush=True)
                    # Native file transfer routes run before the normal Koa gateway middleware.
                    # The unique rejection body proves the new guard ran, rather than a bad token failing later.
                    for method,path in [('GET','/download/invalid-token/probe.txt'),('POST','/upload/invalid-token'),('POST','/upload-new/invalid-token'),('POST','/upload-piece/invalid-id')]:
                        for r in (httpx.request(method,upstream_url+path,trust_env=False),owner.request(method,M+path)):
                            assert r.status_code==403,(method,path,r.status_code,r.text[:200])
                            if not files:assert 'Console data-plane access is not enabled' in r.text
                            else:assert 'Console file authorization required' in r.text or 'Console chunk transfers are not enabled' in r.text
                    print('PASS native proxy-mode file and Engine.IO endpoints fail closed',flush=True)
                    assert httpx.get(f'http://127.0.0.1:{port}/api/auth/',trust_env=False,headers=AJAX).status_code==403
                    assert owner.get(M+'/api/auth/',headers={**AJAX,'X-Skyski-Subject':identities['owner01'][1],'X-Skyski-Mcsm-Gateway':'forged','X-Skyski-Session':'a'*64}).json()['data']['userName']=='local-member'
                    print('PASS switched account reauthenticates as member; spoofed headers and direct upstream rejected',flush=True)
                    # Separate browser, service permission revocation & disable at gateway.
                    with store.db() as db:
                        db.execute('DELETE FROM grants WHERE uid=? AND host=?',(identities['member01'][0],'mcsm.skyski.test'))
                    assert me(member).status_code==403
                    assert me(owner).status_code==403
                    assert live(member_lease)==403 and live(switched_lease)==403
                    if sockets:
                        disconnected(member_ws);disconnected(switched_ws)
                        print('PASS both real terminal connections disconnected after service grant revocation',flush=True)
                    print('PASS private session lease is rejected after logout, account switch and service revocation',flush=True)
                    print('PASS service grant revocation blocks both active member sessions',flush=True)
                    assert member.post(C+'/api/logout',headers=H,json={}).status_code==200
                    assert me(member).status_code in (302,403)
                print('PANEL STRICT ACCEPTANCE FAILURES: '+json.dumps(failures),flush=True)
                assert not failures,'; '.join(failures)
            except Exception:
                # nginx may include capability URLs and query tokens in error logs.
                # Keep only the diagnostic class/message before client/request context.
                if (d/'error.log').exists():
                    for line in (d/'error.log').read_text(errors='replace').splitlines()[-30:]:
                        if ', client:' in line:
                            prefix=line.split(', client:',1)[0]
                            if any(x in prefix for x in ('client intended to send too large body','auth request unexpected status','Permission denied','upstream prematurely closed connection','connect() failed')):
                                print('Nginx diagnostic: '+prefix,flush=True)
                raise
            finally:
                proc.terminate();proc.wait(timeout=15);nginx.terminate();nginx.wait(timeout=10)
                if fixture and not aio_mode:
                    if real_daemon:stop_daemon(fixture,daemon_log)
                    else:fixture.terminate();fixture.wait(timeout=10)
                server.should_exit=True;thread.join(timeout=10)
                # Do not print application login tokens from native logs.
                for line in log.read_text(errors='replace').splitlines()[-40:]:
                    if not any(word in line.lower() for word in ('token','password','key:','apikey','secret','密钥','密码')):print(line)
if __name__=='__main__':main()
