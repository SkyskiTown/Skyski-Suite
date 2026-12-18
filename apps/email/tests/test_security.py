"""Isolated account-security regression; no external mailbox or identity service."""
import hashlib, os, sys, tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
_tmp=tempfile.TemporaryDirectory()
os.environ.setdefault('DATA_DIR',_tmp.name)
import app as a
import account_security as sec
from fastapi.testclient import TestClient
from cryptography.fernet import Fernet
from email.message import EmailMessage
import pytest

H={'X-Inbox-Request':'1'}
PW='account-test-12345'
NEW='temporary-123456'
FINAL='replacement-123456'
def post(c,path,body):return c.post(path,json=body,headers=H)
def signin(c,name,pw=PW):return post(c,'/api/login',{'name':name,'password':pw})
@pytest.fixture
def env(tmp_path,monkeypatch):
    monkeypatch.setattr(a,'DATA',tmp_path)
    monkeypatch.setattr(a,'FERNET',Fernet(Fernet.generate_key()))
    monkeypatch.setattr(sec,'ATTEMPTS',{})
    a.init()
    with a.db() as c:
        for name,role in [('root-admin','admin'),('agent-one','agent'),('agent-two','agent'),('supervisor-one','supervisor')]:a.add_user(c,name,PW,role)
    clients=[TestClient(a.app) for _ in range(4)]
    for cl,name in zip(clients,['root-admin','agent-one','agent-two','supervisor-one']):assert signin(cl,name).status_code==200
    yield clients
    for cl in clients:cl.close()
def uid(c):return c.get('/api/me').json()['id']
def newmail(rid):
    m=EmailMessage();m['From']='source@example.org';m['To']='team@example.org';m['Subject']=rid;m['Message-ID']='<'+rid+'@example.org>';m.set_content(rid)
    return a.ingest('gmail',rid,m.as_bytes())
def test_totp_rfc_vector():
    assert sec.totp('GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ',1)=='287082'
def test_account_state_and_password_reset(env):
    admin,agent,other,supervisor=env;id=uid(agent);path='/api/admin/users/'+str(id)
    assert agent.get('/api/admin/users').status_code==403
    assert supervisor.get('/api/admin/users').status_code==403
    assert not any('password'==k or 'totp_secret'==k for row in admin.get('/api/admin/users').json() for k in row)
    assert post(admin,'/api/admin/users/'+str(uid(admin))+'/state',{'active':False,'current_password':PW}).status_code==400
    assert post(other,path+'/state',{'active':False,'current_password':PW}).status_code==403
    mid=newmail('state-test')
    assert post(admin,f'/api/messages/{mid}/action',{'action':'assign','target':id}).status_code==200
    old=TestClient(a.app);assert signin(old,'agent-one').status_code==200
    assert post(admin,path+'/state',{'active':False,'current_password':'wrong-password'}).status_code==403
    assert post(admin,path+'/state',{'active':False,'current_password':PW}).status_code==200
    assert agent.get('/api/me').status_code==401 and old.get('/api/messages').status_code==401
    assert signin(agent,'agent-one').status_code==401
    assert all(row['id']!=id for row in admin.get('/api/users').json())
    assert next(row for row in admin.get('/api/admin/users').json() if row['id']==id)['active']==0
    assert admin.get(f'/api/messages/{mid}').json()['owner']==id
    assert post(admin,f'/api/messages/{mid}/action',{'action':'assign','target':id}).status_code==400
    assert post(admin,f'/api/messages/{mid}/action',{'action':'assign','target':uid(other)}).status_code==200
    assert post(admin,path+'/state',{'active':True,'current_password':PW}).status_code==200
    assert old.get('/api/me').status_code==401
    assert signin(agent,'agent-one').status_code==200
    assert post(admin,path+'/password',{'new_password':'short','current_password':PW}).status_code==400
    assert post(admin,path+'/password',{'new_password':PW,'current_password':PW}).status_code==400
    assert post(admin,path+'/password',{'new_password':NEW,'current_password':PW}).status_code==200
    assert agent.get('/api/me').status_code==401
    assert signin(agent,'agent-one',PW).status_code==401
    assert signin(agent,'agent-one',NEW).json()['must_change_password']
    assert agent.get('/api/messages').status_code==403 and agent.get('/api/notifications').status_code==403
    assert post(agent,'/api/security/password',{'current_password':NEW,'new_password':FINAL}).status_code==200
    assert agent.get('/api/me').status_code==401
    # reset the IP throttle between independent successful authentication scenarios.
    # Advance the test client's IP window without clearing per-account or MFA buckets.
    # Tests use an isolated temporary database; this is not a production reset.
    with a.db() as db:
        db.execute('UPDATE auth_rate_limits SET expires=0 WHERE bucket=?',
                   (hashlib.sha256(b'ip\0testclient').hexdigest(),))
    assert signin(agent,'agent-one',FINAL).status_code==200
    assert agent.get('/api/messages').status_code==200 and not agent.get('/api/me').json()['must_change_password']
    logs=admin.get('/api/audit').json()
    assert {'user_disable','user_enable','user_password_reset','password_change'}<={r['action'] for r in logs}
    assert all(PW not in r['detail'] and NEW not in r['detail'] and FINAL not in r['detail'] for r in logs)
def test_totp_login_replay_recovery_and_reset(env,monkeypatch):
    admin,agent,other,_=env;id=uid(agent);step=[60000000];monkeypatch.setattr(sec,'totp_step',lambda:step[0])
    second=TestClient(a.app);assert signin(second,'agent-one').status_code==200
    assert post(agent,'/api/security/totp/start',{'current_password':'wrong'}).status_code==403
    setup=post(agent,'/api/security/totp/start',{'current_password':PW}).json();key=setup['secret']
    assert setup['uri'].startswith('otpauth://totp/') and key in setup['uri']
    with a.db() as c:
        r=c.execute('SELECT totp_pending,totp_secret FROM users WHERE id=?',(id,)).fetchone()
        assert key.encode() not in r['totp_pending'] and r['totp_secret'] is None
    assert post(agent,'/api/security/totp/confirm',{'current_password':PW,'code':'not-a-code'}).status_code==400
    code=sec.totp(key,step[0]);response=post(agent,'/api/security/totp/confirm',{'current_password':PW,'code':code})
    assert response.status_code==200,response.text
    codes=response.json()['recovery_codes'];assert len(set(codes))==8
    assert agent.get('/api/me').json()['totp_enabled'] and second.get('/api/me').status_code==401
    with a.db() as c:
        row=c.execute('SELECT totp_secret FROM users WHERE id=?',(id,)).fetchone()
        assert key.encode() not in row[0]
        hashes={r[0] for r in c.execute('SELECT digest FROM recovery_codes WHERE user_id=?',(id,))}
        assert hashes=={sec.digest(x) for x in codes}
    login=TestClient(a.app);res=signin(login,'agent-one');assert res.json()['requires_totp'];challenge=res.json()['challenge']
    assert login.get('/api/messages').status_code==401
    assert post(login,'/api/login/verify',{'challenge':challenge,'code':code}).status_code==401
    step[0]+=1;code=sec.totp(key,step[0])
    assert post(login,'/api/login/verify',{'challenge':challenge,'code':code}).status_code==200
    assert login.get('/api/messages').status_code==200
    assert post(login,'/api/login/verify',{'challenge':challenge,'code':code}).status_code==401
    another=TestClient(a.app);challenge=signin(another,'agent-one').json()['challenge']
    assert post(another,'/api/login/verify',{'challenge':challenge,'code':code}).status_code==401
    assert post(another,'/api/login/verify',{'challenge':challenge,'code':codes[0]}).status_code==200
    replay=TestClient(a.app);challenge=signin(replay,'agent-one').json()['challenge']
    assert post(replay,'/api/login/verify',{'challenge':challenge,'code':codes[0]}).status_code==401
    assert post(admin,f'/api/admin/users/{id}/password',{'current_password':PW,'new_password':NEW}).status_code==200
    assert login.get('/api/me').status_code==401 and another.get('/api/me').status_code==401
    assert post(replay,'/api/login/verify',{'challenge':challenge,'code':codes[1]}).status_code==401
    # Advance the test client's IP window without clearing per-account or MFA buckets.
    # Tests use an isolated temporary database; this is not a production reset.
    with a.db() as db:
        db.execute('UPDATE auth_rate_limits SET expires=0 WHERE bucket=?',
                   (hashlib.sha256(b'ip\0testclient').hexdigest(),))
    challenge=signin(replay,'agent-one',NEW).json()['challenge']
    assert post(replay,'/api/login/verify',{'challenge':challenge,'code':codes[1]}).json()['must_change_password']
    assert replay.get('/api/messages').status_code==403
    assert post(replay,'/api/security/password',{'current_password':NEW,'new_password':FINAL}).status_code==200
    challenge=signin(replay,'agent-one',FINAL).json()['challenge']
    assert post(replay,'/api/login/verify',{'challenge':challenge,'code':codes[2]}).status_code==200
    assert post(replay,'/api/security/totp/disable',{'current_password':FINAL,'code':'invalid'}).status_code==403
    new=post(replay,'/api/security/totp/recovery',{'current_password':FINAL,'code':codes[3]})
    assert new.status_code==200,new.text
    assert post(replay,'/api/security/totp/disable',{'current_password':FINAL,'code':codes[4]}).status_code==403
    assert post(replay,'/api/security/totp/disable',{'current_password':FINAL,'code':new.json()['recovery_codes'][0]}).status_code==200
    assert replay.get('/api/me').status_code==401
    assert signin(replay,'agent-one',FINAL).json()['ok']
    assert not replay.get('/api/me').json()['totp_enabled']
def test_challenge_expiry_attempts_and_pending_expiry(env,monkeypatch):
    _,agent,_,_=env;step=[60000000];monkeypatch.setattr(sec,'totp_step',lambda:step[0])
    key=post(agent,'/api/security/totp/start',{'current_password':PW}).json()['secret']
    with a.db() as c:c.execute('UPDATE users SET totp_pending_until=0 WHERE id=?',(uid(agent),))
    assert post(agent,'/api/security/totp/confirm',{'current_password':PW,'code':sec.totp(key,step[0])}).status_code==409
    key=post(agent,'/api/security/totp/start',{'current_password':PW}).json()['secret']
    assert post(agent,'/api/security/totp/confirm',{'current_password':PW,'code':sec.totp(key,step[0])}).status_code==200
    login=TestClient(a.app);challenge=signin(login,'agent-one').json()['challenge'];step[0]+=1
    with a.db() as c:c.execute('UPDATE login_challenges SET expires=0 WHERE token=?',(sec.digest(challenge),))
    assert post(login,'/api/login/verify',{'challenge':challenge,'code':sec.totp(key,step[0])}).status_code==401
    challenge=signin(login,'agent-one').json()['challenge']
    for _ in range(5):assert post(login,'/api/login/verify',{'challenge':challenge,'code':'invalid'}).status_code==401
    assert post(login,'/api/login/verify',{'challenge':challenge,'code':sec.totp(key,step[0])}).status_code==401
    assert login.get('/api/me').status_code==401
def test_notifications_audience_read_state_and_dedup(env):
    admin,agent,other,supervisor=env;id=uid(agent)
    mid=newmail('notice-test')
    for c in env:
        n=c.get('/api/notifications').json();assert n['unread']==1 and n['items'][0]['kind']=='receive'
        assert 'detail' not in n['items'][0] and n['items'][0]['message_id']==mid
    assert post(admin,f'/api/messages/{mid}/action',{'action':'assign','target':id}).status_code==200
    n=agent.get('/api/notifications').json();assign=next(x for x in n['items'] if x['kind']=='assign')
    assert other.get('/api/notifications').json()['unread']==1
    assert post(other,'/api/notifications/read',{'ids':[assign['id']]}).status_code==200
    assert agent.get('/api/notifications').json()['unread']==2
    assert post(agent,'/api/notifications/read',{'ids':[assign['id']]}).json()['unread']==1
    assert post(admin,f'/api/messages/{mid}/action',{'action':'note','note':'private note'}).status_code==200
    payload={'message_id':mid,'recipient':'source@example.org','subject':'Review','body':'body','reply':True}
    r=post(agent,'/api/drafts',payload);assert r.status_code==200,r.text
    did=r.json()['id'];assert post(agent,f'/api/drafts/{did}/action',{'action':'submit','revision':1}).status_code==200
    for c in (admin,supervisor):assert any(i['kind']=='draft_submit' and i['draft_id']==did for i in c.get('/api/notifications').json()['items'])
    assert not any(i['kind']=='draft_submit' for i in other.get('/api/notifications').json()['items'])
    assert post(admin,f'/api/drafts/{did}/action',{'action':'approve','revision':1}).status_code==200
    n=agent.get('/api/notifications').json();assert any(i['kind']=='draft_approve' and i['draft_id']==did for i in n['items'])
    assert post(agent,'/api/notifications/read',{'through':n['latest']}).json()['unread']==0
    assert agent.get('/api/notifications').json()['unread']==0
    assert other.get('/api/notifications').json()['unread']==1
    assert TestClient(a.app).get('/api/notifications').status_code==401
    assert TestClient(a.app).get('/api/events').status_code==401

def test_native_mail_feed_is_account_scoped_and_excludes_other_events(env):
    admin,agent,other,_=env
    mid=newmail('native-first')
    first=agent.get('/api/notifications/state').json()['mail_latest']
    assert first>0
    assert post(admin,f'/api/messages/{mid}/action',{'action':'assign','target':uid(agent)}).status_code==200
    state=agent.get('/api/notifications/state').json()
    assert state['mail_latest']==first and state['latest']>first
    newer=newmail('native-second')
    latest=agent.get('/api/notifications/state').json()['mail_latest']
    items=agent.get('/api/notifications/new-mail',params={'after':first,'through':latest}).json()['items']
    assert items==[{'id':latest,'message_id':newer}]
    assert other.get('/api/notifications/new-mail',params={'after':latest-1,'through':latest}).json()['items']==[]
    assert agent.get('/api/notifications/new-mail',params={'after':latest,'through':latest}).json()['items']==[]
    assert TestClient(a.app).get('/api/notifications/new-mail',params={'after':0,'through':latest}).status_code==401
    assert admin.get('/notification-worker.js').headers['content-type'].startswith('application/javascript')
    assert admin.get('/notification-worker.js').headers['service-worker-allowed']=='/'


def test_console_mfa_configuration():
    key='local-email-gateway-test-secret-123456789'
    assert a.mfa_config('local','','http://localhost:8080')==('local','')
    assert a.mfa_config('console',key,'https://email.suite.example')==('console',key)
    for mode,k,url in [('console','','https://email.suite.example'),('console',key,'http://localhost:8080'),('unknown',key,'https://email.suite.example')]:
        with pytest.raises(ValueError):a.mfa_config(mode,k,url)

def test_console_mfa_requires_gateway_and_password_retains_local_totp(env,monkeypatch):
    admin,agent,_,_=env
    step=60000000;monkeypatch.setattr(sec,'totp_step',lambda:step)
    key=post(agent,'/api/security/totp/start',{'current_password':PW}).json()['secret']
    assert post(agent,'/api/security/totp/confirm',{'current_password':PW,'code':sec.totp(key,step)}).status_code==200
    identity=uid(agent)
    with a.db() as c:
        original=c.execute('SELECT totp_secret FROM users WHERE id=?',(identity,)).fetchone()[0]
    with TestClient(a.app) as legacy:
        challenge=signin(legacy,'agent-one').json()['challenge']
    proof='local-email-gateway-test-secret-123456789'
    monkeypatch.setattr(a,'MFA_MODE','console');monkeypatch.setattr(a,'EMAIL_GATEWAY_KEY',proof)
    with TestClient(a.app) as direct:
        for path in ('/','/static/index.html','/api/me','/notification-worker.js'):
            assert direct.get(path).status_code==403
        assert signin(direct,'agent-one').status_code==403
        assert direct.post('/api/login',json={'name':'agent-one','password':PW},headers={**H,'X-Skyski-Email-Gateway':'forged'}).status_code==403
    with TestClient(a.app,headers={'X-Skyski-Email-Gateway':proof}) as proxied:
        assert proxied.get('/').status_code==200
        assert proxied.get('/api/me').status_code==401
        assert signin(proxied,'agent-one','wrong-password').status_code==401
        assert post(proxied,'/api/login/verify',{'challenge':challenge,'code':sec.totp(key,step+1)}).status_code==403
        result=signin(proxied,'agent-one')
        assert result.status_code==200 and result.json()['ok'] and not result.json().get('requires_totp')
        info=proxied.get('/api/me').json()
        assert info['id']==identity and info['mfa_mode']=='console' and not info['totp_enabled']
        for endpoint in ('start','confirm','disable','recovery'):
            assert post(proxied,'/api/security/totp/'+endpoint,{'current_password':PW,'code':'123456'}).status_code==403
        assert proxied.get('/api/admin/users').status_code==403
        assert proxied.get('/api/me',headers={'X-Skyski-Email-Gateway':'wrong'}).status_code==403
    with TestClient(a.app,headers={'X-Skyski-Email-Gateway':proof}) as owner:
        assert signin(owner,'root-admin').status_code==200
        assert all(r['mfa_mode']=='console' and not r['totp_enabled'] for r in owner.get('/api/admin/users').json())
    with a.db() as c:assert c.execute('SELECT totp_secret FROM users WHERE id=?',(identity,)).fetchone()[0]==original
    monkeypatch.setattr(a,'MFA_MODE','local')
    with TestClient(a.app) as restored:
        assert signin(restored,'agent-one').json()['requires_totp']


def test_sso_binding_config_validation():
    one='a'*43;two='b'*43
    assert a.parse_sso_bindings('{"'+one+'":1,"'+two+'":2}')=={one:1,two:2}
    for raw in ['{}','[]','{"short":1}','{"'+one+'":true}','{"'+one+'":1,"'+two+'":1}','{"'+one+'":1,"'+one+'":2}']:
        with pytest.raises(ValueError):a.parse_sso_bindings(raw)

def test_sso_only_bound_account_without_second_password(env,monkeypatch):
    admin,agent,other,_=env
    aid=uid(admin);uid1=uid(agent);uid2=uid(other)
    old=agent.cookies.get('sid')
    one='a'*43;two='b'*43;owner='c'*43;proof='local-test-gateway-key-123456789012345'
    monkeypatch.setattr(a,'MFA_MODE','sso');monkeypatch.setattr(a,'EMAIL_GATEWAY_KEY',proof)
    monkeypatch.setattr(a,'SSO_BINDINGS',{one:uid1,two:uid2,owner:aid})
    monkeypatch.setattr(a,'PUBLIC','https://email.suite.example');monkeypatch.setattr(a,'SECURE',True)
    with a.db() as c:c.execute('UPDATE users SET must_change_password=1 WHERE id=?',(uid1,))
    H1={'X-Skyski-Email-Gateway':proof,'X-Skyski-Subject':one}
    H2={'X-Skyski-Email-Gateway':proof,'X-Skyski-Subject':two}
    with TestClient(a.app,base_url=a.PUBLIC,headers=H1) as cl:
        assert cl.get('/api/auth-mode').json()=={'mode':'sso','console_url':'https://console.suite.example'}
        assert cl.get('/api/me',headers={'Cookie':'sid='+old}).status_code==401
        assert signin(cl,'agent-one').status_code==403
        assert post(cl,'/api/login/verify',{'challenge':'x'*43,'code':'123456'}).status_code==403
        result=post(cl,'/api/sso',{});assert result.status_code==200 and not result.json()['must_change_password']
        sid=cl.cookies.get('sid');info=cl.get('/api/me').json()
        assert info['id']==uid1 and info['mfa_mode']=='sso' and not info['must_change_password']
        assert 'Max-Age=' not in result.headers['set-cookie']
        assert cl.get('/api/me',headers=H2).status_code==401
        assert cl.get('/api/me',headers={'X-Skyski-Subject':'d'*43}).status_code==403
        assert cl.get('/api/me',headers={'X-Skyski-Email-Gateway':'forged'}).status_code==403
        assert cl.get('/api/admin/users').status_code==403
        assert post(cl,'/api/security/password',{'current_password':PW,'new_password':FINAL}).status_code==403
        assert post(cl,'/api/security/totp/start',{'current_password':PW}).status_code==403
        with a.db() as c:c.execute('UPDATE users SET active=0 WHERE id=?',(uid1,))
        assert cl.get('/api/me').status_code==403
        with a.db() as c:c.execute('UPDATE users SET active=1 WHERE id=?',(uid1,))
    with TestClient(a.app,base_url=a.PUBLIC,headers=H2) as cl:
        assert post(cl,'/api/sso',{}).status_code==200
        assert cl.get('/api/me').json()['id']==uid2
    with TestClient(a.app,base_url=a.PUBLIC,headers={'X-Skyski-Email-Gateway':proof,'X-Skyski-Subject':owner}) as cl:
        assert post(cl,'/api/sso',{}).status_code==200
        assert post(cl,'/api/users',{'name':'rogue','password':PW,'role':'agent'}).status_code==403
        assert post(cl,f'/api/admin/users/{uid1}/state',{'active':False,'current_password':PW}).status_code==403
    with TestClient(a.app,base_url=a.PUBLIC) as cl:
        assert post(cl,'/api/sso',{}).status_code==403
        assert cl.get('/').status_code==403
    monkeypatch.setattr(a,'MFA_MODE','local')
    with TestClient(a.app,base_url=a.PUBLIC) as cl:
        assert cl.get('/api/me',headers={'Cookie':'sid='+sid}).status_code==401
        assert post(cl,'/api/sso',{}).status_code==404


def test_sole_mailbox_owner(env):
    import sqlite3
    admin,agent,_,supervisor=env
    for cl in (admin,agent,supervisor):
        assert post(cl,'/api/users',{'name':'extra-admin','password':PW,'role':'admin'}).status_code==403
    with pytest.raises(sqlite3.IntegrityError):
        with a.db() as c:a.add_user(c,'extra-admin',PW,'admin')
    with pytest.raises(sqlite3.IntegrityError):
        with a.db() as c:c.execute("UPDATE users SET role='admin' WHERE name='agent-one'")
    with a.db() as c:assert c.execute("SELECT count(*) FROM users WHERE role='admin'").fetchone()[0]==1

def test_legacy_wrong_mailbox_fails_closed(env):
    import json
    assert a.FIXED_MAILBOXES=={'gmail':'skyskitown@gmail.com','outlook':'skyskitown@outlook.com'}
    assert a.fixed_mailbox('gmail','SKYSKITOWN@GMAIL.COM')
    assert not a.fixed_mailbox('gmail','skyskitown@outlook.com')
    assert not a.fixed_mailbox('other','skyskitown@gmail.com')
    token=a.FERNET.encrypt(json.dumps({'access_token':'dummy','refresh_token':'dummy'}).encode())
    with a.db() as c:c.execute('INSERT INTO accounts VALUES(?,?,?)',('gmail','wrong@example.org',token))
    with pytest.raises(ValueError):a.client('gmail')
    with pytest.raises(ValueError):a.save_token('gmail',{'access_token':'new'})
    with pytest.raises(RuntimeError,match='Unexpected stored mailbox'):a.init()
    with a.db() as c:assert c.execute('SELECT address,token FROM accounts').fetchone()[:]==('wrong@example.org',token)


def test_im_deactivation_recovers_and_requires_new_grant(env,monkeypatch):
    import instant_messaging as im
    from fastapi import HTTPException
    admin,agent,other,_=env
    target=uid(agent)
    path='/api/admin/users/'+str(target)+'/state'
    monkeypatch.setenv("BRIDGE_IM_ENABLED","true")
    monkeypatch.setenv("BRIDGE_IM_ADMIN_KEY","a"*48)
    monkeypatch.setenv("BRIDGE_IM_GATEWAY_KEY","g"*48)
    calls=[]
    offline=True
    revision=0
    def bridge(path,body,owner=False):
        nonlocal revision
        calls.append((path,body,owner))
        if path.endswith("revoke-actor"):
            if offline: raise HTTPException(503,"offline")
            revision+=1
            return {"revoked":2,"cancelled":1}
        if path=="/v1/admin/grant-version":
            return {"version":1}
        if path=="/v1/admin/grant-snapshot":
            return {"contacts":[],"revision":revision}
        if path=="/v1/admin/grant" and body["expected_revision"]!=revision:
            raise HTTPException(409,"stale grant revision")
        return {"contacts":[]}
    monkeypatch.setattr(im,"call",bridge)
    assert post(admin,path,{"active":False,"current_password":PW}).status_code==200
    assert calls[-1]==("/v1/admin/revoke-actor",{"actor":"email:"+str(target)},True)
    assert agent.get("/api/im/contacts").status_code==401
    with a.db() as c:
        assert c.execute("SELECT 1 FROM im_revocations WHERE user_id=?",(target,)).fetchone()
    assert post(admin,path,{"active":True,"current_password":PW}).status_code==200
    assert signin(agent,"agent-one").status_code==200
    assert agent.get("/api/im/contacts").status_code==409
    grant={"platform":"escargot","address":"peer@example.invalid","user_id":target,"allowed":True,"expected_revision":0}
    assert post(admin,"/api/im/admin/grant",grant).status_code==409
    assert other.get("/api/im/contacts").status_code==200
    # Durable recovery on the next attempt; no replay of a grant or send.
    offline=False
    assert im.reconcile_one(a,target)
    with a.db() as c:
        assert not c.execute("SELECT 1 FROM im_revocations WHERE user_id=?",(target,)).fetchone()
        assert c.execute("SELECT 1 FROM audit WHERE action='im_revoke_all' AND detail=?",("email:"+str(target),)).fetchone()
    assert agent.get("/api/im/contacts").status_code==200
    assert post(admin,"/api/im/admin/grant",grant).status_code==409
    fresh=admin.get("/api/im/admin/contacts").json()["revision"]
    assert post(admin,"/api/im/admin/grant",dict(grant,expected_revision=fresh)).status_code==200
    assert not im.reconcile_one(a,target)

def test_im_disabled_deactivation_still_records_revocation(env,monkeypatch):
    import instant_messaging as im
    admin,agent,_,_=env
    monkeypatch.setenv("BRIDGE_IM_ENABLED","false")
    target=uid(agent)
    assert post(admin,'/api/admin/users/'+str(target)+'/state',{"active":False,"current_password":PW}).status_code==200
    with a.db() as c:
        assert c.execute("SELECT 1 FROM im_revocations WHERE user_id=?",(target,)).fetchone()
    assert not im.reconcile_one(a,target)


def test_im_grant_conflict_never_retries_or_falls_back(env,monkeypatch):
    import instant_messaging as im
    from fastapi import HTTPException
    admin,agent,_,_=env
    target=uid(agent)
    monkeypatch.setenv("BRIDGE_IM_ENABLED","true")
    monkeypatch.setenv("BRIDGE_IM_ADMIN_KEY","a"*48)
    monkeypatch.setenv("BRIDGE_IM_GATEWAY_KEY","g"*48)
    calls=[]
    def bridge(path,body,owner=False):
        calls.append((path,body,owner))
        if path=="/v1/admin/grant-version":
            return {"version":2}
        if path=="/v1/admin/grant":
            raise HTTPException(409,"stale grant")
        raise AssertionError(path)
    monkeypatch.setattr(im,"call",bridge)
    grant={"platform":"escargot","address":"peer@example.invalid","user_id":target,"allowed":True,"expected_revision":0}
    assert post(admin,"/api/im/admin/grant",grant).status_code==409
    assert calls==[
        ("/v1/admin/grant-version",{"actor":"email:"+str(target)},True),
        ("/v1/admin/grant",{"actor":"email:"+str(target),"platform":"escargot","address":"peer@example.invalid","allowed":True,"expected_version":2,"expected_revision":0},True)]
    with a.db() as c:
        assert c.execute("SELECT count(*) FROM audit WHERE action='im_grant'").fetchone()[0]==0

def test_im_invalid_version_fails_closed(env,monkeypatch):
    import instant_messaging as im
    admin,agent,_,_=env
    target=uid(agent)
    monkeypatch.setenv("BRIDGE_IM_ENABLED","true")
    monkeypatch.setenv("BRIDGE_IM_ADMIN_KEY","a"*48)
    monkeypatch.setenv("BRIDGE_IM_GATEWAY_KEY","g"*48)
    grant={"platform":"escargot","address":"peer@example.invalid","user_id":target,"allowed":True,"expected_revision":0}
    for value in (None,True,-1,"1"):
        calls=[]
        def bridge(path,body,owner=False):
            calls.append(path)
            return {"version":value}
        monkeypatch.setattr(im,"call",bridge)
        assert post(admin,"/api/im/admin/grant",grant).status_code==503
        assert calls==["/v1/admin/grant-version"]


def test_im_snapshot_invalid_or_legacy_bridge_fails_closed(env,monkeypatch):
    import instant_messaging as im
    admin,agent,_,_=env
    monkeypatch.setenv("BRIDGE_IM_ENABLED","true")
    monkeypatch.setenv("BRIDGE_IM_ADMIN_KEY","a"*48)
    monkeypatch.setenv("BRIDGE_IM_GATEWAY_KEY","g"*48)
    assert agent.get("/api/im/admin/contacts").status_code==403
    for snapshot in ({"contacts":[]}, {"revision":True,"contacts":[]},
                     {"revision":-1,"contacts":[]}, {"revision":"1","contacts":[]},
                     {"revision":9007199254740992,"contacts":[]}, {"revision":0,"contacts":None}):
        def bridge(path,body,owner=False):
            assert (path,body,owner)==("/v1/admin/grant-snapshot",{},True)
            return snapshot
        monkeypatch.setattr(im,"call",bridge)
        assert admin.get("/api/im/admin/contacts").status_code==503


@pytest.mark.parametrize("change",["disable","reset","unchanged"])
def test_login_does_not_hold_writer_lock_during_password_hash(env,monkeypatch,change):
    # Exercise the exact production login function with two separate connections.
    # The hash deliberately blocks; a concurrent writer must complete before it
    # is released. No sleep-based ordering and no relaxed password verification.
    import threading
    from concurrent.futures import ThreadPoolExecutor
    from fastapi import Response,HTTPException
    _,agent,_,_=env
    target=uid(agent)
    original=a.pw
    replacement=original(NEW)
    hashing=threading.Event()
    release=threading.Event()
    def slow_hash(password,salt=None):
        hashing.set()
        if not release.wait(5):
            raise AssertionError("Concurrent writer did not complete during hash")
        return original(password,salt)
    monkeypatch.setattr(a,"pw",slow_hash)
    def login():
        response=Response()
        try:
            result=sec.login(a,"agent-one",PW,response)
        except HTTPException as exc:
            return exc.status_code,response.headers.get("set-cookie")
        assert result["ok"]
        return 200,response.headers.get("set-cookie")
    def mutate():
        with a.db() as c:
            c.execute("PRAGMA busy_timeout=1000")
            c.execute("BEGIN IMMEDIATE")
            if change=="disable":
                c.execute("UPDATE users SET active=0 WHERE id=?",(target,))
                sec.revoke(c,target)
            elif change=="reset":
                c.execute("UPDATE users SET password=? WHERE id=?",(replacement,target))
                sec.revoke(c,target)
            else:
                # An unrelated writer must also be able to make progress.
                c.execute("UPDATE users SET name=name WHERE id=?",(target,))
    with ThreadPoolExecutor(max_workers=2) as pool:
        future=pool.submit(login)
        try:
            assert hashing.wait(3)
            pool.submit(mutate).result(timeout=3)
        finally:
            release.set()
        status,cookie=future.result(timeout=5)
    if change=="unchanged":
        assert status==200 and cookie and "sid=" in cookie
    else:
        assert (status,cookie)==(401,None)
        with a.db() as c:
            assert c.execute("SELECT count(*) FROM sessions WHERE user_id=?",(target,)).fetchone()[0]==0


def test_password_throttle_across_client_addresses(env):
    # Reset the fixture's four initial successful sign-ins' rate buckets,
    # then exercise the real HTTP endpoint and persistent per-account limit.
    with a.db() as db:
        db.execute("DELETE FROM auth_rate_limits")
    for i in range(10):
        with TestClient(a.app, client=(f"192.0.2.{i+1}", 5000)) as client:
            assert signin(client, "agent-one", "incorrect-password").status_code == 401
    with TestClient(a.app, client=("192.0.2.100", 5000)) as client:
        assert signin(client, "agent-one", PW).status_code == 429
        assert signin(client, "agent-two", PW).status_code == 200
