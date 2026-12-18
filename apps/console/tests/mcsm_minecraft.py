"""Opt-in one-shot acceptance for the official Minecraft Java server.
Never installs or starts Minecraft unless the operator explicitly opted in.
The approval is scoped to the selected workflow run, not ordinary future pushes.
All data and the game listener remain in the disposable CI instance.
"""
import hashlib,json,os,shutil,socket,struct,subprocess,time
from pathlib import Path

VERSION='1.21.1'
SERVER_SHA1='59353fb40c36d304f2035d51e7d6e6baa98dc05c'

def prepare_minecraft(workspace):
    if os.environ.get('SKYSKI_MC_EULA_ACCEPTED')!='1':
        raise RuntimeError('Minecraft EULA acceptance is required for this optional test')
    jar=Path(os.environ['SKYSKI_MC_SERVER_JAR']).resolve()
    assert jar.is_file() and hashlib.sha1(jar.read_bytes()).hexdigest()==SERVER_SHA1,'Incorrect official server jar'
    shutil.copyfile(jar,workspace/'server.jar')
    # The explicit workflow opt-in is the only authority for this file.
    (workspace/'eula.txt').write_text('eula=true\n')
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    (workspace/'server.properties').write_text('\n'.join([
        'server-ip=127.0.0.1',f'server-port={port}','online-mode=true','enable-status=true',
        'enable-query=false','enable-rcon=false','enable-command-block=false',
        'level-name=world','level-type=minecraft:flat','generate-structures=false',
        'view-distance=3','simulation-distance=3','max-players=2',
        'motd=Skyski isolated acceptance','white-list=true','enforce-whitelist=true',
        'allow-nether=false','spawn-protection=0','sync-chunk-writes=true',''
    ]))
    return port

def varint(n):
    out=bytearray()
    while n>127:out.append((n&127)|128);n>>=7
    out.append(n)
    return bytes(out)

def read_exact(sock,n):
    data=bytearray()
    while len(data)<n:
        part=sock.recv(n-len(data))
        if not part:raise EOFError('Minecraft status connection closed')
        data.extend(part)
    return bytes(data)

def read_varint(sock):
    result=0
    for i in range(5):
        b=read_exact(sock,1)[0];result|=(b&127)<<(7*i)
        if not b&128:return result
    raise ValueError('Invalid Minecraft status packet')

def status(port):
    # Real Java server-list status protocol, no client account or game login.
    with socket.create_connection(('127.0.0.1',port),timeout=1.5) as sock:
        host=b'127.0.0.1'
        hello=b'\x00'+varint(767)+varint(len(host))+host+struct.pack('>H',port)+b'\x01'
        sock.sendall(varint(len(hello))+hello+b'\x01\x00')
        size=read_varint(sock)
        if not 0<size<=65536 or read_varint(sock)!=0:raise ValueError('Invalid status response')
        n=read_varint(sock)
        if not 0<n<=size:raise ValueError('Invalid status JSON size')
        return json.loads(read_exact(sock,n))

def java_pids(workspace,docker_container=None):
    if docker_container:
        # Query the same PID namespace as the actual daemon; no host PID guess.
        code=r"""const fs=require('node:fs'), path=require('node:path'); const out=[];
        for (const pid of fs.readdirSync('/proc').filter(n=>/^\d+$/.test(n))) {
          try {
            if(fs.readlinkSync('/proc/'+pid+'/cwd')!==process.argv[1])continue;
            const argv=fs.readFileSync('/proc/'+pid+'/cmdline','utf8').split('\0');
            if(path.basename(argv[0])==='java'&&argv.includes('-jar')&&argv.includes('server.jar'))out.push(Number(pid));
          }catch(e){}
        }
        console.log(JSON.stringify(out.sort((a,b)=>a-b)));"""
        return json.loads(subprocess.check_output(['docker','exec',docker_container,'node','-e',code,str(workspace.resolve())],text=True,timeout=10))
    result=[]
    for proc in Path('/proc').iterdir():
        if not proc.name.isdigit():continue
        try:
            if (proc/'cwd').resolve()!=workspace.resolve():continue
            args=(proc/'cmdline').read_bytes().split(b'\0')
            if args and Path(os.fsdecode(args[0])).name=='java' and b'-jar' in args and b'server.jar' in args:
                result.append(int(proc.name))
        except (OSError,ValueError):continue
    return sorted(result)

def accept_minecraft(page,workspace,frames,command,lifecycle,expect_control,docker_container=None):
    from playwright.sync_api import expect
    port=int(next(line.split('=',1)[1] for line in (workspace/'server.properties').read_text().splitlines() if line.startswith('server-port=')))
    def until(predicate,label,timeout=120):
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            value=predicate()
            if value:return value
            page.wait_for_timeout(250)
        log=workspace/'logs/latest.log'
        if log.exists():print('Minecraft log tail:\n'+'\n'.join(log.read_text(errors='replace').splitlines()[-20:]),flush=True)
        raise AssertionError(label)
    def ready(start,previous=()):
        def check():
            pids=java_pids(workspace,docker_container)
            if len(pids)!=1 or any(pid in previous for pid in pids):return None
            if not any('Done (' in frame and 'For help' in frame for frame in frames[start:]):return None
            try:reply=status(port)
            except (OSError,EOFError,ValueError):return None
            assert reply['version']['name']==VERSION and reply['version']['protocol']==767,reply['version']
            assert reply['players']['online']==0
            return pids[0]
        return until(check,'Minecraft did not reach ready state with matching server-list status')
    def send_and_verify(marker):
        start=len(frames)
        command.fill('say '+marker);command.press('Enter')
        until(lambda:any(marker in frame for frame in frames[start:]),'Minecraft terminal command output missing',25)
        # Ensure the actual Java server processed the command, not just local echo.
        log=workspace/'logs/latest.log'
        until(lambda:log.exists() and marker in log.read_text(errors='replace'),'Minecraft command missing from actual server log',25)
    expect_control(page,'Start')
    start=len(frames)
    lifecycle(page,'Start','/api/protected_instance/open')
    pid1=ready(start)
    expect_control(page,'Stop')
    send_and_verify('SKYSKI_MINECRAFT_START_ACCEPTANCE')
    print(f'PASS official Minecraft {VERSION} ready, Java PID {pid1}, server-list status and native browser command',flush=True)

    start=len(frames)
    lifecycle(page,'Restart','/api/protected_instance/restart')
    pid2=ready(start,(pid1,))
    if docker_container:
        old_gone=subprocess.check_output(['docker','exec',docker_container,'node','-e',"console.log(require('node:fs').existsSync('/proc/'+process.argv[1])?'alive':'gone')",str(pid1)],text=True,timeout=10).strip()=='gone'
    else:old_gone=not Path(f'/proc/{pid1}').exists()
    assert pid2!=pid1 and old_gone,'old Java process survived restart'
    expect_control(page,'Stop')
    expect(page.locator('.ant-modal-wrap:visible')).to_have_count(0,timeout=5000)
    send_and_verify('SKYSKI_MINECRAFT_RESTART_ACCEPTANCE')
    print(f'PASS official Minecraft restart, Java PID {pid1} -> {pid2}, same world, native terminal',flush=True)

    lifecycle(page,'Stop','/api/protected_instance/stop')
    expect_control(page,'Start')
    def stopped():
        if java_pids(workspace,docker_container):return False
        try:
            with socket.create_connection(('127.0.0.1',port),timeout=.5):return False
        except OSError:return True
    until(stopped,'Minecraft listener or Java process still running',45)
    assert (workspace/'world/level.dat').is_file() and (workspace/'world/level.dat').stat().st_size>0
    log=(workspace/'logs/latest.log').read_text(errors='replace')
    assert 'Saving worlds' in log and ('All dimensions are saved' in log or 'All chunks are saved' in log),'graceful world save not recorded'
    print('PASS official Minecraft graceful Stop, saved world, Java process and listener closed',flush=True)
