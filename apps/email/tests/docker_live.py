"""Exercise built Compose service using synthetic mail; no external accounts."""
import json, os, subprocess, time, urllib.request, urllib.error, http.cookiejar, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = 'http://localhost:8080'
password = 'container-test-password-123'
def compose(*args, **kwargs):
    return subprocess.run(['docker','compose',*args], cwd=ROOT, check=True, text=True, **kwargs)
def call(path, data=None, status=200):
    req=urllib.request.Request(BASE+path,data=None if data is None else json.dumps(data).encode(),
        headers={'Content-Type':'application/json','X-Inbox-Request':'1','Origin':BASE})
    try:
        with opener.open(req,timeout=10) as r:
            assert r.status==status,(path,r.status)
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        assert e.code==status,(path,e.code,e.read())
def wait():
    for i in range(90):
        try:
            with urllib.request.urlopen(BASE,timeout=2) as r:
                if r.status==200:return
        except OSError:time.sleep(1)
    raise RuntimeError('Docker service did not become ready')

if (ROOT/'.env').exists():raise RuntimeError('Run only in an isolated clean package directory')
(ROOT/'.env').write_text((ROOT/'.env.example').read_text(encoding='utf-8'),encoding='utf-8')
os.environ['COMPOSE_PROJECT_NAME']='skyski-full-regression'
opener=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
try:
    compose('config','--quiet')
    compose('build')
    compose('run','--rm','-T','inbox','python','app.py','init-admin','admin',input=password+'\n'+password+'\n')
    compose('up','-d')
    wait()
    call('/api/me',status=401)
    call('/api/login',{'name':'admin','password':password})
    assert call('/api/me')['role']=='admin'
    draft=call('/api/drafts',{'recipient':'test@example.org','subject':'Docker persistence','body':'isolated test','reply':False})
    assert call('/api/drafts/'+str(draft['id']))['body']=='isolated test'
    compose('exec','-T','inbox','python','-c','import os; assert os.getuid()==10001; import sqlite3, fastapi, pypdfium2, PIL')
    compose('exec','-T','inbox','soffice','--version')
    compose('down')
    compose('up','-d')
    wait()
    call('/api/login',{'name':'admin','password':password})
    assert call('/api/drafts/'+str(draft['id']))['subject']=='Docker persistence'
    print('PASS: Docker image build, init-admin, start, login, nonroot, Office executable, draft persistence after container replacement')
finally:
    subprocess.run(['docker','compose','logs','--no-color'],cwd=ROOT,check=False)
    # Unique isolated Compose project; never run this on a real deployment.
    subprocess.run(['docker','compose','down','-v','--remove-orphans'],cwd=ROOT,check=False)
