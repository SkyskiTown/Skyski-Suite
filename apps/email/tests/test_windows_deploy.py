"""Native launcher integration tests; on POSIX these do not execute CMD or msvcrt."""
import json
import contextlib
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
import urllib.error

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def project(tmp_path):
    target = tmp_path / 'project with spaces'
    shutil.copytree(ROOT, target, ignore=shutil.ignore_patterns('.venv', 'data', '.env', '__pycache__', '.pytest_cache', '.git', 'packages', 'full-regression'))
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0)); port = sock.getsockname()[1]
    (target / '.env').write_text((target / '.env.example').read_text(encoding='utf-8').replace('localhost:8080', f'localhost:{port}'),encoding='utf-8')
    return target, port


def command(root, action, **kwargs):
    kwargs.setdefault('env',{**__import__('os').environ,'PYTHONIOENCODING':'utf-8'})
    args = [sys.executable, 'windows_deploy.py', action, '--no-browser']
    if action == 'setup' and 'input' in kwargs: args.append('--password-stdin')
    # stop() deliberately waits up to 75 seconds for safe shutdown of active
    # requests. Test the real contract, including a separate process exit check.
    return subprocess.run(args, cwd=root,
                          capture_output=True, text=True, encoding='utf-8', timeout=85 if action=='stop' else 30, **kwargs)


def test_native_lifecycle(project):
    root, port = project
    config = (root / '.env').read_bytes()
    result = command(root, 'setup', input='\npassword-test-123\npassword-test-123\n')
    assert result.returncode == 0, result.stderr
    result = command(root, 'setup', input='')
    assert result.returncode == 0 and 'retained' in result.stdout
    assert (root / '.env').read_bytes() == config
    key = (root / 'data' / 'token.key').read_bytes()
    state = root / 'data' / 'server-state.json'
    log = root / 'test.log'
    with log.open('w') as output:
        # Retain fatal-crash diagnostics and a one-shot dump for a genuine hang.
        # Repeated 2-second native watchdog dumps overlapped normal shutdown on
        # Windows/Python 3.12.10 (access violation in the prior CI run).
        # The actual lifecycle assertions and timeouts remain unchanged.
        probe = (
            "import faulthandler,runpy\n"
            "faulthandler.enable(all_threads=True)\n"
            "faulthandler.dump_traceback_later(30,repeat=False)\n"
            "try:\n"
            "    runpy.run_path('windows_deploy.py',run_name='__main__')\n"
            "finally:\n"
            "    faulthandler.cancel_dump_traceback_later()\n"
        )
        server = subprocess.Popen([sys.executable, '-u', '-c', probe, 'start', '--no-browser'], cwd=root, stdout=output, stderr=output, env={**os.environ,'PYTHONIOENCODING':'utf-8'})
        try:
            for _ in range(100):
                if server.poll() is not None: pytest.fail(log.read_text(encoding='utf-8'))
                if state.exists() and json.loads(state.read_text(encoding='utf-8')).get('status') == 'ready': break
                time.sleep(.1)
            else: pytest.fail(log.read_text(encoding='utf-8'))
            assert command(root, 'status').stdout.startswith('Active: ready')
            duplicate = command(root, 'start')
            assert duplicate.returncode != 0 and 'Another instance' in duplicate.stderr
            base = f'http://localhost:{port}'
            # Loopback HTTP must not accidentally use a runner's proxy.
            opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(base, timeout=5) as r: assert r.status == 200
            request = urllib.request.Request(base+'/api/login', data=b'{"name":"admin","password":"password-test-123"}', headers={'Content-Type':'application/json','X-Inbox-Request':'1','Origin':base})
            with opener.open(request, timeout=5) as r:
                assert r.status == 200 and 'sid=' in r.headers['Set-Cookie']
                sid=r.headers['Set-Cookie'].split(';',1)[0]
                assert json.load(r)['ok'] is True
            with opener.open(urllib.request.Request(base+'/api/me',headers={'Cookie':sid}),timeout=5) as r:
                assert r.status==200 and json.load(r)['role']=='admin'
            # Keep a genuine SSE connection open during shutdown. The service must
            # close it gracefully instead of waiting for the 60-second drain limit.
            event_req=urllib.request.Request(base+'/api/events',headers={'Cookie':sid})
            with contextlib.ExitStack() as streams:
                # Exercise multiple real idle streams and an abruptly closed peer.
                abandoned=opener.open(event_req,timeout=5)
                try:assert b'event: change' in abandoned.readline()
                finally:abandoned.close()
                for _ in range(3):
                    stream=streams.enter_context(opener.open(event_req,timeout=5))
                    assert b'event: change' in stream.readline()
                started=time.monotonic()
                result=command(root, 'stop')
                assert result.returncode == 0, result.stdout+result.stderr+log.read_text(encoding='utf-8')
                assert time.monotonic()-started<25, 'Idle SSE prevented prompt shutdown: '+log.read_text(encoding='utf-8')
            assert server.wait(timeout=10) == 0, log.read_text(encoding='utf-8',errors='replace')
            assert 'timeout graceful shutdown exceeded' not in log.read_text(encoding='utf-8')
            assert 'not running' in command(root, 'status').stdout
            assert not state.exists()
            assert (root/'data'/'token.key').read_bytes() == key
        except BaseException:
            # pytest captures this on failure in both source and extracted ZIP runs.
            print("Native service diagnostic log (synthetic test account):")
            print(log.read_text(encoding='utf-8',errors='replace'))
            raise
        finally:
            if server.poll() is None:
                server.terminate(); server.wait(timeout=10)


def test_invalid_public_url(project):
    root, _ = project
    (root / '.env').write_text('PUBLIC_URL=http://192.168.1.2:8080\n')
    result = command(root, 'setup')
    assert result.returncode != 0 and 'HTTPS reverse proxy' in result.stderr


def test_redirected_password_requires_explicit_opt_in(project):
    root, _ = project
    result = subprocess.run([sys.executable, 'windows_deploy.py', 'setup', '--no-browser'], cwd=root,
                            input='\npassword-test-123\npassword-test-123\n', capture_output=True, text=True, timeout=15)
    assert result.returncode != 0 and '--password-stdin' in result.stderr
    result = command(root, 'setup', input='\npassword-test-123\nwrong-password-123\n')
    assert result.returncode != 0 and 'Passwords differ' in result.stderr
    result = command(root, 'setup', input='\npassword-test-123\n')
    assert result.returncode != 0 and 'Missing password' in result.stderr
    result = command(root, 'setup', input='\npassword-test-123\npassword-test-123\n')
    assert result.returncode == 0, result.stderr
    assert 'password-test-123' not in result.stdout + result.stderr


def test_web_push_config_whitelist_and_backward_compatibility(project):
    root, _ = project
    config = root / '.env'
    original = config.read_text(encoding='utf-8')
    # Verify all shipped settings are recognized by the actual native launcher.
    script = ("import json, os, windows_deploy as w; "
              "w.load_config(); "
              "print(json.dumps({k:os.environ.get(k) for k in "
              "('WEB_PUSH_ENABLED','WEB_PUSH_CONTACT')}))")
    def read_settings():
        return subprocess.run([sys.executable, '-c', script], cwd=root, text=True,
                              capture_output=True, encoding='utf-8', timeout=15,
                              env={**os.environ, 'WEB_PUSH_ENABLED':'false',
                                   'WEB_PUSH_CONTACT':'mailto:stale@example.org'})
    r = read_settings()
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == {'WEB_PUSH_ENABLED':'true','WEB_PUSH_CONTACT':''}
    custom = original.replace('WEB_PUSH_ENABLED=true','WEB_PUSH_ENABLED=false').replace(
        'WEB_PUSH_CONTACT=','WEB_PUSH_CONTACT=mailto:admin@example.org')
    config.write_text(custom, encoding='utf-8')
    r = read_settings()
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == {'WEB_PUSH_ENABLED':'false','WEB_PUSH_CONTACT':'mailto:admin@example.org'}
    # Upgrade without changing an existing v0.9.7 configuration.
    legacy = '\n'.join(line for line in original.splitlines()
                       if not line.startswith(('WEB_PUSH_ENABLED=','WEB_PUSH_CONTACT='))) + '\n'
    config.write_text(legacy, encoding='utf-8')
    r = read_settings()
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == {'WEB_PUSH_ENABLED':None,'WEB_PUSH_CONTACT':None}
    # Do not weaken the allowlist or duplicate detection.
    for invalid in ('WEB_PUSH_ENABLED=true\nWEB_PUSH_ENABLED=false\n','UNKNOWN_SETTING=1\n'):
        config.write_text(legacy+invalid, encoding='utf-8')
        r = read_settings()
        assert r.returncode != 0 and 'Invalid or duplicate setting' in r.stderr


def test_console_mfa_config_whitelist(project):
    root,port=project
    key='local-test-gateway-secret-123456789012345'
    (root/'.env').write_text('PUBLIC_URL=https://email.suite.example\nINBOX_MFA_MODE=console\nSKYSKI_EMAIL_GATEWAY_KEY='+key+'\n',encoding='utf-8')
    code="import windows_deploy as w, os; w.load_config(); assert os.environ['INBOX_MFA_MODE']=='console'; assert os.environ['SKYSKI_EMAIL_GATEWAY_KEY'].startswith('local-test-gateway-')"
    subprocess.run([sys.executable,'-c',code],cwd=root,check=True)


def test_native_server_event_loop(project):
    root,_=project
    script = """
import asyncio, os
import windows_deploy as w
class Probe:
    async def serve(self):
        assert os.name == 'nt'
        assert isinstance(asyncio.get_running_loop(), asyncio.SelectorEventLoop)
        self.called = True
    def run(self):
        assert os.name != 'nt'
        self.called = True
p = Probe()
w.run_native_server(p)
assert p.called
"""
    result=subprocess.run([sys.executable,'-c',script],cwd=root,capture_output=True,text=True,timeout=15)
    assert result.returncode==0,result.stdout+result.stderr


def test_im_config_whitelist_and_legacy_upgrade(project):
    root, _ = project
    config = root / '.env'
    original = config.read_text(encoding='utf-8')
    keys = ('BRIDGE_IM_ENABLED','BRIDGE_IM_PORT','BRIDGE_IM_GATEWAY_KEY','BRIDGE_IM_ADMIN_KEY',
            'SKYSKI_EMAIL_REVOCATION_KEY','SKYSKI_CONSOLE_REVOCATION_PORT')
    script = ("import json, os, windows_deploy as w; w.load_config(); "
              "print(json.dumps({k:os.environ.get(k) for k in "+repr(keys)+"}))")
    def read_settings():
        return subprocess.run([sys.executable,'-c',script],cwd=root,text=True,
                              capture_output=True,encoding='utf-8',timeout=15,
                              env={**os.environ, **dict.fromkeys(keys,'stale')})
    r=read_settings()
    assert r.returncode==0,r.stderr
    assert json.loads(r.stdout)==dict(zip(keys,('false','8765','','','','')))
    custom=original.replace('BRIDGE_IM_ENABLED=false','BRIDGE_IM_ENABLED=true').replace(
        'BRIDGE_IM_PORT=8765','BRIDGE_IM_PORT=9876').replace(
        'BRIDGE_IM_GATEWAY_KEY=','BRIDGE_IM_GATEWAY_KEY='+'g'*48).replace(
        'BRIDGE_IM_ADMIN_KEY=','BRIDGE_IM_ADMIN_KEY='+'a'*48).replace(
        'SKYSKI_EMAIL_REVOCATION_KEY=','SKYSKI_EMAIL_REVOCATION_KEY='+'r'*48).replace(
        'SKYSKI_CONSOLE_REVOCATION_PORT=','SKYSKI_CONSOLE_REVOCATION_PORT=8090')
    config.write_text(custom,encoding='utf-8')
    r=read_settings()
    assert r.returncode==0,r.stderr
    assert json.loads(r.stdout)==dict(zip(keys,('true','9876','g'*48,'a'*48,'r'*48,'8090')))
    legacy='\n'.join(line for line in original.splitlines() if not line.startswith(tuple(k+'=' for k in keys)))+'\n'
    config.write_text(legacy,encoding='utf-8')
    r=read_settings()
    assert r.returncode==0,r.stderr
    assert json.loads(r.stdout)==dict.fromkeys(keys)
    for invalid in ('BRIDGE_IM_ENABLED=true\nBRIDGE_IM_ENABLED=false\n','BRIDGE_IM_UNKNOWN=1\n'):
        config.write_text(legacy+invalid,encoding='utf-8')
        r=read_settings()
        assert r.returncode!=0 and 'Invalid or duplicate setting' in r.stderr
