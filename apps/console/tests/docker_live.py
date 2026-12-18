"""Build and test the actual Docker Compose deployment with temporary test data."""
import http.client
import json
import os
import secrets
import subprocess
import time
from http.cookies import SimpleCookie
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
def main():
    env_file=ROOT/'.env'
    if env_file.exists():
        raise RuntimeError('Docker regression requires a clean checkout without an existing .env')
    key=secrets.token_urlsafe(32)
    password=secrets.token_urlsafe(24)
    project='skyski-console-test-'+secrets.token_hex(6)
    host='console.skyski.test'
    def compose(*args,capture=False):
        return subprocess.run(['docker','compose','-p',project,*args],cwd=ROOT,check=True,
                              text=True,capture_output=capture,timeout=1800)
    def request(path,body=None,cookie=None,trusted=True):
        headers={'Host':host}
        if trusted:
            headers['X-Skyski-Proxy-Key']=key
            headers['X-Skyski-Client']='local-ci'
        if cookie:headers['Cookie']=cookie
        if body is not None:
            headers.update({'Content-Type':'application/json','Origin':'https://'+host,'X-Skyski-Request':'1'})
        c=http.client.HTTPConnection('127.0.0.1',8090,timeout=5)
        try:
            c.request('GET' if body is None else 'POST',path,
                      body=None if body is None else json.dumps(body),headers=headers)
            response=c.getresponse()
            return response.status,response.getheaders(),response.read()
        finally:c.close()
    def ready():
        for _ in range(100):
            try:
                if request('/')[0]==200:return
            except OSError:pass
            time.sleep(.2)
        raise RuntimeError('Console did not start')
    def cookie(headers,name):
        for k,v in headers:
            if k.lower()=='set-cookie':
                jar=SimpleCookie();jar.load(v)
                if name in jar and jar[name].value:return name+'='+jar[name].value
        raise AssertionError('Expected session cookie missing')
    env_file.write_text('CONSOLE_DOMAIN=skyski.test\nCONSOLE_PROXY_KEY='+key+'\nCONSOLE_DATA_DIR=/data\n',encoding='utf-8')
    try:
        compose('up','-d','--build')
        ready()
        assert request('/',trusted=False)[0]==403
        assert request('/api/me')[0]==401
        code="""import json,os,hashlib
from console import from_env
s=from_env()
assert os.getuid()!=0
secret,codes=s.provision('ci-admin',os.environ['CI_PASSWORD'],'admin')
print(json.dumps({'code':codes[0],'key_hash':hashlib.sha256((s.path/'token.key').read_bytes()).hexdigest()}))
"""
        fixture=json.loads(compose('exec','-T','-e','CI_PASSWORD='+password,'console','python','-c',code,capture=True).stdout)
        status,headers,_=request('/api/login',{'name':'ci-admin','password':password})
        assert status==200
        challenge=cookie(headers,'__Host-skyski_challenge')
        assert request('/api/me',cookie=challenge)[0]==401
        status,headers,_=request('/api/verify',{'code':fixture['code']},challenge)
        assert status==200
        session=cookie(headers,'__Host-skyski_console')
        status,_,body=request('/api/me',cookie=session)
        assert status==200 and json.loads(body)['name']=='ci-admin'
        compose('up','-d','--force-recreate')
        ready()
        status,_,body=request('/api/me',cookie=session)
        assert status==200 and json.loads(body)['role']=='admin'
        actual=compose('exec','-T','console','python','-c',
                       "from console import from_env;import hashlib;print(hashlib.sha256((from_env().path/'token.key').read_bytes()).hexdigest())",capture=True).stdout.strip()
        assert actual==fixture['key_hash']
        assert request('/api/logout',{},session)[0]==200
        assert request('/api/me',cookie=session)[0]==401
        print('PASS: Docker image build, non-root service, proxy authentication, mandatory MFA, session/key persistence after container recreation and logout')
    finally:
        try:compose('down','-v','--remove-orphans')
        finally:env_file.unlink(missing_ok=True)
if __name__=='__main__':main()
