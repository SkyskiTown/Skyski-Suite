"""Web Push crypto, authorization, revocation, queue and PWA public resources."""
import base64, io, json, os, sys, tempfile, time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
_tmp=tempfile.TemporaryDirectory()
os.environ.setdefault('DATA_DIR',_tmp.name)
import app as a
import web_push as p
import account_security as sec
from fastapi.testclient import TestClient
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives import serialization
from email.message import EmailMessage
from PIL import Image
import pytest
import requests

H={'X-Inbox-Request':'1'};PW='push-test-password-123'
def post(c,path,body):return c.post(path,json=body,headers=H)
def login(c,name,pw=PW):return post(c,'/api/login',{'name':name,'password':pw})
def make_sub(endpoint='https://fcm.googleapis.com/fcm/send/test-token'):
    key=ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(serialization.Encoding.X962,serialization.PublicFormat.UncompressedPoint)
    return {'endpoint':endpoint,'keys':{'p256dh':p.b64(key),'auth':p.b64(os.urandom(16))}}
def ingest(name):
    m=EmailMessage();m['From']='sender@example.org';m['To']='team@example.org';m['Subject']=name;m['Message-ID']='<'+name+'@example.org>';m.set_content(name)
    return a.ingest('gmail',name,m.as_bytes())
@pytest.fixture
def env(tmp_path,monkeypatch):
    monkeypatch.setattr(a,'DATA',tmp_path);monkeypatch.setattr(a,'FERNET',Fernet(Fernet.generate_key()))
    monkeypatch.setattr(sec,'ATTEMPTS',{})
    monkeypatch.setenv('WEB_PUSH_ENABLED','true');monkeypatch.setenv('WEB_PUSH_CONTACT','mailto:admin@example.org')
    a.init()
    with a.db() as c:
        for name,role in [('push-admin','admin'),('push-agent','agent'),('push-other','agent')]:a.add_user(c,name,PW,role)
    clients=[TestClient(a.app) for _ in range(3)]
    for c,name in zip(clients,['push-admin','push-agent','push-other']):assert login(c,name).status_code==200
    yield clients
    for c in clients:c.close()
def test_manifest_and_logo(env):
    c=TestClient(a.app)
    m=c.get('/manifest.webmanifest');assert m.status_code==200 and m.headers['content-type'].startswith('application/manifest+json')
    data=m.json();assert data['display']=='standalone' and data['scope']=='/' and data['start_url']=='/'
    for item in data['icons']:
        r=c.get(item['src']);size=int(item['sizes'].split('x')[0]);im=Image.open(io.BytesIO(r.content));assert im.size==(size,size)
    assert Image.open(io.BytesIO(c.get('/pwa-icon/180.png').content)).size==(180,180)
    assert c.get('/pwa-icon/no.png').status_code==404
    html=c.get('/').text
    assert 'manifest.webmanifest' in html
    assert 'apple-touch-icon' in html
    assert 'id="install-app"' not in html and 'id="login-install-app"' not in html
    assert 'id="browser-notification-settings"' in html and 'id="background-push-settings"' in html
    script=(Path(__file__).resolve().parents[1]/'static/app.js').read_text(encoding='utf-8')
    assert all(name not in script for name in ('beforeinstallprompt','installPrompt','refreshInstallSetting','login-install-app'))
    assert c.get('/notification-worker.js').headers['service-worker-allowed']=='/'
def test_endpoint_allowlist_and_config(env,monkeypatch):
    _,agent,_=env
    for ep in ['https://fcm.googleapis.com/wp/a','https://updates.push.services.mozilla.com/wpush/v2/a','https://web.push.apple.com/a','https://wns2-am3p.notify.windows.com/a']:
        assert p.endpoint_valid(ep)
    for ep in ['http://fcm.googleapis.com/a','https://127.0.0.1/a','https://fcm.googleapis.com.evil.test/a','https://fakepush.apple.com/a','https://fcm.googleapis.com@evil.test/a','https://fcm.googleapis.com:8443/a','https://fcm.googleapis.com/a#x','https://fcm.googleapis.com\\@evil.test/a']:
        assert not p.endpoint_valid(ep)
        assert post(agent,'/api/push/subscribe',make_sub(ep)).status_code==400
    bad=make_sub();bad['keys']['auth']='broken';assert post(agent,'/api/push/subscribe',bad).status_code==400
    x=agent.get('/api/push/config').json();assert x['enabled'] and len(p.unb64(x['public_key']))==65
    a.init();assert agent.get('/api/push/config').json()==x
    with a.db() as c:
        encrypted=c.execute('SELECT private FROM push_identity').fetchone()[0]
        assert encrypted!=a.FERNET.decrypt(encrypted)
    assert TestClient(a.app).get('/api/push/config').status_code==401
    monkeypatch.setenv('WEB_PUSH_ENABLED','false')
    assert not agent.get('/api/push/config').json()['enabled']
    assert post(agent,'/api/push/subscribe',make_sub()).status_code==503
def test_delivery_no_history_dedup_isolation_and_revocation(env):
    admin,agent,other=env
    old=ingest('old-before-opt-in')
    sub=make_sub();assert post(agent,'/api/push/subscribe',sub).status_code==200
    assert post(other,'/api/push/subscribe',sub).status_code==409
    assert not post(other,'/api/push/status',{'endpoint':sub['endpoint']}).json()['registered']
    assert post(other,'/api/push/unsubscribe',{'endpoint':sub['endpoint']}).status_code==200
    assert post(agent,'/api/push/status',{'endpoint':sub['endpoint']}).json()['registered']
    calls=[]
    def sender(s,d,k,subject,ttl):
        calls.append((s,d,k,subject,ttl));return 201
    assert p.drain(a,send=sender)==0
    mid=ingest('new-after-opt-in')
    assert p.drain(a,send=sender)==1
    assert len(calls)==1
    s,d,k,subject,ttl=calls[0]
    assert s==sub and d['mid']==mid and d['uid']==agent.get('/api/me').json()['id'] and set(d)=={'kind','uid','mid','proof','nid'}
    assert subject=='mailto:admin@example.org' and 0<ttl<=p.TTL and k
    assert post(TestClient(a.app),'/api/push/verify-delivery',{'proof':d['proof']}).json()['valid']
    assert p.drain(a,send=sender)==0
    assert post(agent,'/api/push/subscribe',sub).status_code==200
    assert p.drain(a,send=sender)==0
    with a.db() as c:
        r=c.execute('SELECT encrypted,proof FROM push_subscriptions').fetchone()
        assert sub['endpoint'].encode() not in r['encrypted'] and r['proof']==p.digest(d['proof'])
    id=agent.get('/api/me').json()['id']
    assert post(admin,f'/api/admin/users/{id}/state',{'active':False,'current_password':PW}).status_code==200
    assert not post(TestClient(a.app),'/api/push/verify-delivery',{'proof':d['proof']}).json()['valid']
    ingest('after-disable');assert p.drain(a,send=sender)==0
def test_retry_expiry_logout_and_password_reset(env):
    admin,agent,_=env;sub=make_sub()
    assert post(agent,'/api/push/subscribe',sub).status_code==200
    ingest('push-retry');now=time.time()
    assert p.drain(a,now,send=lambda *args:503)==1
    assert p.drain(a,now+1,send=lambda *args:201)==0
    assert p.drain(a,now+16,send=lambda *args:410)==1
    assert not post(agent,'/api/push/status',{'endpoint':sub['endpoint']}).json()['registered']
    assert post(agent,'/api/push/subscribe',sub).status_code==200
    assert post(agent,'/api/logout',{}).status_code==200
    with a.db() as c:assert c.execute('SELECT count(*) FROM push_subscriptions').fetchone()[0]==0
    assert login(agent,'push-agent').status_code==200
    assert post(agent,'/api/push/subscribe',sub).status_code==200
    id=agent.get('/api/me').json()['id']
    assert post(admin,f'/api/admin/users/{id}/password',{'current_password':PW,'new_password':'temporary-test-123456'}).status_code==200
    with a.db() as c:assert c.execute('SELECT count(*) FROM push_subscriptions').fetchone()[0]==0
def test_real_encrypted_webpush_request_without_external_network(env,monkeypatch):
    _,agent,_=env
    sub=make_sub();key=agent.get('/api/push/config').json()['public_key']
    with a.db() as c:_,private=p.identity(c,a)
    sent={}
    def request(self,method,url,**kwargs):
        sent.update(method=method,url=url,**kwargs)
        r=requests.Response();r.status_code=201;r._content=b'';return r
    monkeypatch.setattr(requests.Session,'request',request)
    payload={'kind':'mail','uid':1,'mid':2,'proof':'test-proof'}
    assert p.transmit(sub,payload,private,'mailto:admin@example.org',60)==201
    assert sent['url']==sub['endpoint'] and sent['allow_redirects'] is False
    assert b'test-proof' not in sent['data']
    headers={str(k).lower():v for k,v in sent['headers'].items()}
    assert headers['content-encoding']=='aes128gcm'
    assert 'vapid' in headers['authorization'].lower() and key in headers['authorization']
