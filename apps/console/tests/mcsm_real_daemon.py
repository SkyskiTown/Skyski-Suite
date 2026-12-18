"""Actual built MCSManager daemon: isolated on loopback with disposable on-disk instances.
No protocol fixture, integration-test auth bypass, game server or production data.
"""
import hashlib,json,os,shutil,subprocess,time
from pathlib import Path
import httpx

def start_daemon(upstream,root,port,env,browser_mode=False,minecraft_mode=False,docker_mode=False,aio_mode=False):
    app=upstream/'daemon/production/app.js'
    daemon=root/'aio-data/daemon' if aio_mode else root/'real-daemon';daemon.mkdir(parents=True)
    if not docker_mode:
        assert app.is_file(),app
        shutil.copy(upstream/'daemon/package.json',daemon/'package.json')
        shutil.copytree(upstream/'daemon/lib',daemon/'lib')
    workspace=daemon/'workspace';workspace.mkdir()
    sibling=daemon/'sibling';sibling.mkdir()
    (sibling/'secret.txt').write_bytes(b'outside instance')
    (workspace/'original.txt').write_bytes(b'existing-file-must-survive')
    (workspace/'download.txt').write_bytes(b'real-daemon-download')
    (workspace/'outside-link').symlink_to(sibling,target_is_directory=True)
    if minecraft_mode:
        from mcsm_minecraft import prepare_minecraft
        game_port=prepare_minecraft(workspace)
        if aio_mode:
            java=Path(os.environ['SKYSKI_TEST_JAVA_HOME']).resolve()
            assert (java/'bin/java').is_file(), 'Expected a manually selected Linux Java runtime'
            shutil.copytree(java,root/'aio-data/java/jdk-21',symlinks=True)
    elif browser_mode:shutil.copy(Path(__file__).with_name('mcsm_test_process.cjs'),workspace/'mcsm_test_process.cjs')
    configs=daemon/'data/Config';configs.mkdir(parents=True)
    (configs/'global.json').write_text(json.dumps({
        'version':2,'ip':'127.0.0.1','port':port,'prefix':'','key':'local-fixture-daemon-key-0000000000000000' if aio_mode else 'local-fixture-daemon-key',
        'ssl':False,'language':'en_us','whiteListPanelIp':True,'whiteListPanelIps':['127.0.0.1','::1'],
        'enableSoftShutdown':False,'uploadSpeedRate':0,'downloadSpeedRate':0
    }))
    instances=daemon/'data/InstanceConfig';instances.mkdir()
    for name,folder in [('fixture-instance',workspace),('ungranted-instance',sibling)]:
        (instances/(name+'.json')).write_text(json.dumps({
            'nickname':name,'cwd':str(folder),'processType':'general',
            'startCommand':((('/data/java/jdk-21/bin/java' if aio_mode else 'java')+' -Xms512M -Xmx2G -jar server.jar nogui') if minecraft_mode else 'node mcsm_test_process.cjs') if browser_mode and name=='fixture-instance' else '',
            **({'type':'minecraft/java','pingConfig':{'ip':'127.0.0.1','port':game_port,'type':1}} if minecraft_mode and name=='fixture-instance' else {}),
            'stopCommand':'stop','stopTimeout':30 if minecraft_mode else 5,
            'eventTask':{'autoStart':False,'autoRestart':False},'terminalOption':{'pty':False}
        }))
    log=root/'daemon.log'
    if aio_mode:
        # Both sides will be started together by the actual image entrypoint.
        (daemon/'logs').mkdir()
        return None,workspace,log
    with log.open('w') as fp:
        if docker_mode:
            from mcsm_docker_runtime import start_image
            proc=start_image('daemon',daemon,env,fp,extra_mounts=((workspace,workspace),(sibling,sibling)))
        else:
            proc=subprocess.Popen(['node',str(app)],cwd=daemon,env=env,stdout=fp,stderr=subprocess.STDOUT,stdin=subprocess.DEVNULL)
    try:
        for _ in range(120):
            if proc.poll() is not None:raise RuntimeError('Actual daemon exited during startup')
            try:
                r=httpx.get(f'http://127.0.0.1:{port}/',trust_env=False,timeout=.5)
                if r.status_code==200:break
            except httpx.HTTPError:pass
            time.sleep(.25)
        else:raise RuntimeError('Actual daemon did not start')
    except BaseException:
        stop_daemon(proc,log)
        raise
    return proc,workspace,log

def stop_daemon(proc,log):
    if proc.poll() is None:
        proc.terminate()
        try:proc.wait(timeout=15)
        except subprocess.TimeoutExpired:proc.kill();proc.wait(timeout=5)
    for line in log.read_text(errors='replace').splitlines()[-50:]:
        if not any(word in line.lower() for word in ('token','password','key:','apikey')):print(line)

def accept_disk(owner,member,console_url,panel_url,logout_headers,file_token,port,workspace,lease,live,owner_lease,member_lease):
    m=panel_url;c=console_url;origin={'Origin':m}
    def init(browser,name,size,target='.'):
        # Preserve native per-session request limits.
        time.sleep(1.1)
        token=file_token(browser,'upload',target)
        return browser.post(m+'/upload-new/'+token,headers=origin,params={'filename':name,'size':size,'overwrite':'false','sum':''})
    def new(browser,name,size):
        r=init(browser,name,size)
        assert r.status_code==200,(r.status_code,r.text[:300])
        task=r.json()['data']['id'];assert len(task)==64
        return task
    def piece(browser,task,offset,data):
        return browser.post(m+'/upload-piece/'+task,headers=origin,params={'offset':offset},files={'file':('blob',data)})
    def stop(browser,task):
        return browser.post(m+'/upload-new/'+task,headers=origin,params={'stop':'true'})
    def assert_bytes(name,data):
        actual=(workspace/name).read_bytes()
        assert hashlib.sha256(actual).digest()==hashlib.sha256(data).digest(),(name,len(actual),len(data))
    def await_removed(name):
        deadline=time.monotonic()+15
        while time.monotonic()<deadline and (workspace/name).exists():time.sleep(.2)
        assert not (workspace/name).exists(),name+' not cleaned'
        assert not (workspace/(name+'.lock')).exists(),name+' lock not cleaned'

    # Public access to the daemon is not required. Even loopback requests without
    # the private machine credential must be denied by its native HTTP guard.
    for route in ['/upload-new/invalid','/upload-piece/invalid']:
        r=httpx.post(f'http://127.0.0.1:{port}'+route,trust_env=False)
        assert r.status_code==403 and 'Managed chunk authorization required' in r.text,r.text[:200]
    r=httpx.get(f'http://127.0.0.1:{port}/_skyski/chunk-probe/'+'a'*64,trust_env=False)
    assert r.status_code==403
    time.sleep(1.1)
    token=file_token(owner,'download','download.txt')
    url=m+'/download/'+token+'/download.txt'
    assert member.get(url).status_code==403
    r=owner.get(url)
    assert r.status_code==200 and r.content==b'real-daemon-download',r.text[:200]
    assert owner.get(url).status_code==403
    time.sleep(1.1)
    token=file_token(owner,'upload','.')
    r=owner.post(m+'/upload/'+token,headers=origin,files={'file':('single.bin',b'real-disk-upload')})
    assert r.status_code==200 and r.text=='OK',r.text[:200]
    assert_bytes('single.bin',b'real-disk-upload')
    print('PASS actual daemon single upload and download against disk, one-time handle and direct denial',flush=True)

    # Real browser-sized multipart pieces through the actual nginx gateway.
    first=bytes(range(256))*8192
    second=bytes(reversed(range(256)))*8192
    tail=b'last-piece'
    large=new(owner,'large-pieces.bin',len(first)+len(second)+len(tail))
    r=piece(owner,large,0,b'X'*(3*1024*1024))
    assert r.status_code==413,('oversize multipart must be rejected',r.status_code)
    assert (workspace/'large-pieces.bin').read_bytes()==b'\x00'*(len(first)+len(second)+len(tail))
    for offset,data in [(len(first),second),(0,first),(len(first)+len(second),tail)]:
        r=piece(owner,large,offset,data)
        assert r.status_code==200 and r.text=='OK',(offset,r.status_code,r.text[:200])
    assert_bytes('large-pieces.bin',first+second+tail)
    print('PASS actual nginx 2 MiB multipart pieces, 3 MiB body limit and SHA-256 integrity',flush=True)

    task=new(owner,'resume.bin',8)
    assert piece(member,task,0,b'BAD').status_code==403
    assert piece(owner,task,0,b'abc').text=='OK'
    assert piece(owner,task,4,b'efgh').text=='OK'
    r=init(owner,'resume.bin',8)
    assert r.status_code==200,r.text[:300]
    assert r.json()['data']=={'id':task,'received':[{'start':0,'end':3},{'start':4,'end':8}]},r.text[:300]
    # The single missing byte must remain a real gap until supplied.
    assert_bytes('resume.bin',b'abc\x00efgh')
    assert piece(owner,task,8,b'X').status_code==409
    assert piece(owner,task,3,b'd').text=='OK'
    assert_bytes('resume.bin',b'abcdefgh')
    assert piece(owner,task,0,b'BAD').status_code==403
    print('PASS actual disk out-of-order chunks, one-byte gap, resume, range and SHA-256 integrity',flush=True)

    explicit=new(owner,'explicit-cancel.bin',6)
    assert piece(owner,explicit,0,b'abc').text=='OK'
    assert stop(member,explicit).status_code==403
    assert stop(owner,explicit).text=='OK'
    await_removed('explicit-cancel.bin')
    assert piece(owner,explicit,3,b'def').status_code==403

    revoked=new(owner,'revoked.bin',6)
    assert piece(owner,revoked,0,b'abc').text=='OK'
    # A live lock on the same path must not be reused by a different owner.
    r=init(member,'revoked.bin',6)
    assert r.status_code==409,(r.status_code,r.text[:300])
    assert_bytes('revoked.bin',b'abc\x00\x00\x00')
    independent=new(member,'independent.bin',6)
    assert piece(member,independent,0,b'123').text=='OK'
    assert owner.post(c+'/api/logout',headers=logout_headers,json={}).status_code==200
    await_removed('revoked.bin')
    assert live(owner_lease)==403 and live(member_lease)==204
    assert piece(member,independent,3,b'456').text=='OK'
    assert_bytes('independent.bin',b'123456')
    assert_bytes('resume.bin',b'abcdefgh')
    assert_bytes('original.txt',b'existing-file-must-survive')
    assert (workspace.parent/'sibling/secret.txt').read_bytes()==b'outside instance'
    print('PASS actual disk cancellation, lock cleanup, account isolation and logout revocation; independent upload survives',flush=True)
