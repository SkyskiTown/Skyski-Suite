import sys,time,sqlite3
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import pytest
from fastapi.testclient import TestClient
from console import Store,create_app,totp,CENTRAL,CHALLENGE,SERVICE,STATE,digest,TRUSTED,TRUST_COOKIE_TTL,SESSION_TTL
from deploy.render_nginx import render
C='https://console.suite.example'; E='https://email.suite.example'; N='https://nas.suite.example'; KEY='test-proxy-key-1234567890123456789012345'; PW='local-test-password-12345'
@pytest.fixture
def env(tmp_path):
    s=Store(tmp_path,'suite.example',KEY);secret,codes=s.provision('admin',PW,'admin');member,mcode=s.provision('member',PW)
    with s.db() as c:
        c.execute("INSERT INTO services VALUES('email.suite.example','邮件中心','测试',1,0)");c.execute("INSERT INTO services VALUES('nas.suite.example','NAS','测试',1,1)");c.execute("INSERT INTO grants SELECT id,'email.suite.example' FROM users WHERE name='member'")
    app=create_app(s)
    with TestClient(app,base_url=C,headers={'X-Skyski-Proxy-Key':KEY,'X-Skyski-Client':'192.0.2.10'},follow_redirects=False) as client:
        yield s,client,secret,codes,member,mcode

def post(c,path,body,host=C,**headers):return c.post(host+path,json=body,headers={'Origin':host,'X-Skyski-Request':'1',**headers})
def login(c,name,code):
    assert post(c,'/api/login',{'name':name,'password':PW}).status_code==200
    assert post(c,'/api/verify',{'code':code}).status_code==200

def start(c,host=E):
    r=c.get(host+'/_skyski/start');assert r.status_code==303;return r.headers['location']
def enter(c,url):
    r=c.get(url);assert r.status_code==303;return r.headers['location']
def launch(c,host=E):
    url=start(c,host);callback=enter(c,url);r=c.get(callback);assert r.status_code==303 and r.headers['location']==host+'/';return callback

def test_totp_vector():assert totp('GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ',1)=='287082'
def test_password_not_enough_and_recovery_single_use(env):
    s,c,key,codes,*_=env
    assert c.get('/api/me').status_code==401
    r=post(c,'/api/login',{'name':'admin','password':PW});assert r.status_code==200 and r.json()['requires_totp']
    assert CHALLENGE in c.cookies and CENTRAL not in c.cookies
    assert c.get('/api/me').status_code==401 and c.get(E+'/internal/check').status_code==401
    assert post(c,'/api/verify',{'code':'invalid'}).status_code==401
    assert post(c,'/api/verify',{'code':codes[0]}).status_code==200
    assert c.get('/api/me').json()['role']=='admin'
    assert post(c,'/api/logout',{}).status_code==200
    assert post(c,'/api/login',{'name':'admin','password':PW}).status_code==200
    assert post(c,'/api/verify',{'code':codes[0]}).status_code==401
    assert post(c,'/api/verify',{'code':codes[1]}).status_code==200

def test_totp_replay(env):
    s,c,key,codes,*_=env;code=totp(key,int(time.time())//30);login(c,'admin',code);post(c,'/api/logout',{})
    assert post(c,'/api/login',{'name':'admin','password':PW}).status_code==200
    assert post(c,'/api/verify',{'code':code}).status_code==401

def test_ticket_cookie_domain_replay_and_cross_service(env):
    s,c,key,codes,*_=env;login(c,'admin',codes[0]);url=start(c);callback=enter(c,url)
    with TestClient(c.app,base_url=E,headers={'X-Skyski-Proxy-Key':KEY},follow_redirects=False) as other:
        assert other.get(callback).status_code==400
    assert c.get(callback.replace(E,N)).status_code in (400,403)
    r=c.get(callback);assert r.status_code==303
    cookie=r.headers.get_list('set-cookie')[-1];assert '__Host-skyski_service=' in cookie and 'Secure' in cookie and 'HttpOnly' in cookie and 'Domain=' not in cookie
    assert c.get(callback).status_code in (400,403)
    assert c.get(E+'/internal/check').status_code==204 and c.get(N+'/internal/check').status_code==401
    raw=c.cookies.get(SERVICE,domain='email.suite.example');assert c.get(N+'/internal/check',headers={'Cookie':SERVICE+'='+raw}).status_code==401
    assert c.get('/api/me').status_code==200
    launch(c,N);assert c.get(N+'/internal/check').status_code==204
    post(c,'/api/logout',{});assert c.get(E+'/internal/check').status_code==401 and c.get(N+'/internal/check').status_code==401

def test_direct_entry_member_acl_and_revoke(env):
    s,c,key,codes,member,mcodes=env
    url=start(c);assert c.get(url).status_code==200;login(c,'member',mcodes[0]);callback=enter(c,url);assert c.get(callback).status_code==303
    assert [x['host'] for x in c.get('/api/me').json()['services']]==['email.suite.example']
    assert c.get(start(c,N)).status_code==403
    assert c.get('/api/admin/catalog').status_code==403
    with TestClient(c.app,base_url=C,headers={'X-Skyski-Proxy-Key':KEY},follow_redirects=False) as admin:
        login(admin,'admin',codes[0]);uid=next(u['id'] for u in admin.get('/api/admin/catalog').json()['users'] if u['name']=='member')
        assert post(admin,f'/api/admin/access/{uid}/email.suite.example',{'allowed':False}).status_code==200
        assert c.get(E+'/internal/check').status_code==401 and c.get(start(c)).status_code==403
        assert post(admin,f'/api/admin/access/{uid}/nas.suite.example',{'allowed':True}).status_code==200
        launch(c,N);assert c.get(N+'/internal/check').status_code==204
        assert post(admin,'/api/admin/services',{'host':'nas.suite.example','title':'NAS','active':False}).status_code==200
        assert c.get(N+'/internal/check').status_code==401 and c.get(N+'/_skyski/start').status_code==403

def test_expiry_reset_disable_and_rate_limit(env):
    s,c,key,codes,*_=env;login(c,'admin',codes[0]);url=start(c);cb=enter(c,url)
    with s.db() as db:db.execute('UPDATE tickets SET expires=?',(time.time()-1,))
    assert c.get(cb).status_code==403
    launch(c)
    s.provision('admin','new-test-password-123456',reset=True)
    assert c.get('/api/me').status_code==401 and c.get(E+'/internal/check').status_code==401
    for _ in range(8):assert post(c,'/api/login',{'name':'admin','password':'wrong'}).status_code==401
    assert post(c,'/api/login',{'name':'admin','password':'wrong'}).status_code==429

def test_origin_host_and_proxy_checks(env):
    s,c,key,codes,*_=env
    assert c.get('/',headers={'X-Skyski-Proxy-Key':'wrong'}).status_code==403
    assert c.get('https://outside.example/').status_code==403
    assert c.get(C+'/internal/check').status_code==404 and c.get(E+'/api/me').status_code==404
    assert post(c,'/api/login',{'name':'admin','password':PW},Origin='https://email.suite.example').status_code==403
    assert c.post('/api/login',json={'name':'admin','password':PW}).status_code==403
    login(c,'admin',codes[0]);assert post(c,'/api/admin/services',{'host':'other.example','title':'Invalid'}).status_code==400
    assert post(c,'/api/admin/services',{'host':'console.suite.example','title':'Invalid'}).status_code==400
    assert post(c,'/api/admin/services',{'host':'a.b.suite.example','title':'Invalid'}).status_code==400
    assert c.get('/enter?state=https://evil.example').status_code==400

def test_challenge_attempts_and_expiry(env):
    s,c,key,codes,*_=env;assert post(c,'/api/login',{'name':'admin','password':PW}).status_code==200
    for _ in range(5):assert post(c,'/api/verify',{'code':'invalid'}).status_code==401
    assert post(c,'/api/verify',{'code':codes[0]}).status_code==401
    assert post(c,'/api/login',{'name':'admin','password':PW}).status_code==200
    with s.db() as db:db.execute('UPDATE challenges SET expires=?',(time.time()-1,))
    assert post(c,'/api/verify',{'code':codes[0]}).status_code==401

def test_nginx_render_rejects_invalid_targets():
    result=render('suite.example',KEY,'/etc/ssl/cert.pem','/etc/ssl/key.pem',{'email.suite.example':'127.0.0.1:8080'})
    assert 'auth_request /_skyski/check;' in result and 'proxy_set_header Cookie $skyski_app_cookie' in result
    for services in ({'evil.example':'127.0.0.1:8080'},{'email.suite.example':'1.1.1.1:80'},{'email.suite.example':'127.0.0.1:0'}):
        with pytest.raises(ValueError):render('suite.example',KEY,'/etc/ssl/cert.pem','/etc/ssl/key.pem',services)

def test_persistence_and_key_loss_fail_closed(env):
    s,c,key,codes,*_=env;login(c,'admin',codes[0]);launch(c)
    restarted=Store(s.path,s.domain,s.proxy_key)
    with restarted.db() as db:
        encrypted=db.execute("SELECT secret FROM users WHERE name='admin'").fetchone()[0]
        assert restarted.fernet.decrypt(encrypted).decode()==key
    (s.path/'token.key').unlink()
    with pytest.raises(ValueError,match='no token.key'):Store(s.path,s.domain,s.proxy_key)

def test_only_one_administrator_even_if_inactive(env):
    s,c,key,codes,*_=env
    with pytest.raises(ValueError,match='Only one administrator'):
        s.provision('second-admin',PW,'admin')
    with s.db() as db:
        db.execute("UPDATE users SET active=0 WHERE name='admin'")
    with pytest.raises(ValueError,match='Only one administrator'):
        s.provision('second-admin',PW,'admin')
    with pytest.raises(sqlite3.IntegrityError):
        with s.db() as db:db.execute("UPDATE users SET role='admin' WHERE name='member'")
    with s.db() as db:
        assert db.execute("SELECT count(*) FROM users WHERE role='admin'").fetchone()[0]==1

def test_ordinary_user_cannot_change_settings(env):
    s,c,key,codes,member,mcodes=env;login(c,'member',mcodes[0])
    with s.db() as db:
        uid=db.execute("SELECT id FROM users WHERE name='member'").fetchone()[0]
    assert c.get('/api/admin/catalog').status_code==403
    assert post(c,'/api/admin/services',{'host':'nas.suite.example','title':'tampered','active':False},**{'X-Forwarded-User':'admin'}).status_code==403
    assert post(c,f'/api/admin/access/{uid}/nas.suite.example',{'allowed':True}).status_code==403
    assert c.get(start(c,N)).status_code==403
    with s.db() as db:
        assert db.execute("SELECT title FROM services WHERE host='nas.suite.example'").fetchone()[0]=='NAS'
        assert db.execute("SELECT count(*) FROM users WHERE role='admin'").fetchone()[0]==1

@pytest.mark.parametrize('remember',[False,True])
def test_trusted_device_requires_password_and_never_persists_session(env,remember):
    s,c,key,codes,*_=env
    assert post(c,'/api/login',{'name':'admin','password':PW}).json()['requires_totp']
    assert c.get('/api/me').status_code==401
    r=post(c,'/api/verify',{'code':totp(key,int(time.time())//30),'remember':remember})
    assert r.status_code==200 and r.json()['device_trusted']==remember
    value=next(v for v in r.headers.get_list('set-cookie') if v.startswith(CENTRAL+'='))
    assert 'Max-Age=' not in value and 'Secure' in value and 'HttpOnly' in value and 'Domain=' not in value
    assert (TRUSTED in c.cookies)==remember
    if remember:
        trust=next(v for v in r.headers.get_list('set-cookie') if v.startswith(TRUSTED+'='))
        assert 'Max-Age=34560000' in trust and 'Secure' in trust and 'HttpOnly' in trust and 'Domain=' not in trust
        old=c.cookies.get(TRUSTED,domain='console.suite.example')
        with s.db() as db:expiry=db.execute('SELECT expires FROM trusted_devices').fetchone()[0]
        assert expiry==0
    with s.db() as db:
        assert abs(db.execute('SELECT expires FROM sessions').fetchone()[0]-time.time()-SESSION_TTL)<5
    r=c.get(enter(c,start(c)))
    assert 'Max-Age=' not in next(v for v in r.headers.get_list('set-cookie') if v.startswith(SERVICE+'='))
    post(c,'/api/logout',{})
    assert c.get('/api/me').status_code==401 and c.get(E+'/internal/check').status_code==401
    assert post(c,'/api/login',{'name':'admin','password':'wrong'}).status_code==401
    assert c.get('/api/me').status_code==401
    r=post(c,'/api/login',{'name':'admin','password':PW})
    assert r.json()['requires_totp']==(not remember)
    if remember:
        assert c.get('/api/me').status_code==200
        assert c.cookies.get(TRUSTED,domain='console.suite.example')!=old
        with s.db() as db:
            assert db.execute('SELECT expires FROM trusted_devices').fetchone()[0]==expiry
        with TestClient(c.app,base_url=C,headers={'X-Skyski-Proxy-Key':KEY},follow_redirects=False) as other:
            assert other.get('/api/me',headers={'Cookie':TRUSTED+'='+old}).status_code==401
            assert post(other,'/api/login',{'name':'admin','password':PW},Cookie=TRUSTED+'='+old).json()['requires_totp']
    else:assert c.get('/api/me').status_code==401

def test_device_is_account_bound_and_revocable(env):
    s,c,key,codes,member,mcodes=env
    post(c,'/api/login',{'name':'admin','password':PW})
    assert post(c,'/api/verify',{'code':totp(key,int(time.time())//30),'remember':True}).json()['device_trusted']
    post(c,'/api/logout',{})
    assert post(c,'/api/login',{'name':'member','password':PW}).json()['requires_totp']
    assert post(c,'/api/verify',{'code':mcodes[0],'remember':True}).json()['device_trusted'] is False
    post(c,'/api/logout',{})
    assert post(c,'/api/login',{'name':'admin','password':PW}).json()['requires_totp'] is False
    post(c,'/api/logout',{})
    assert post(c,'/api/login',{'name':'admin','password':PW},**{'X-Skyski-Client':'198.51.100.20'}).json()['requires_totp']
    assert post(c,'/api/verify',{'code':codes[0],'remember':True}).json()['device_trusted'] is False
    post(c,'/api/logout',{})
    with s.db() as db:
        uid=db.execute("SELECT id FROM users WHERE name='admin'").fetchone()[0]
        raw='fixture-device-token';context=digest('192.0.2.10\n'+c.headers['user-agent']);db.execute('INSERT INTO trusted_devices VALUES(?,?,0,?)',(digest(raw),uid,context))
    c.cookies.set(TRUSTED,raw,domain='console.suite.example',path='/')
    assert c.get('/api/device').json()['trusted']
    assert post(c,'/api/device/forget',{},Origin='https://evil.example').status_code==403
    assert post(c,'/api/device/forget',{}).status_code==200
    assert not c.get('/api/device').json()['trusted']
    assert post(c,'/api/login',{'name':'admin','password':PW},Cookie=TRUSTED+'='+raw).json()['requires_totp']

def test_reset_and_revoke_delete_device_credentials(env):
    s,c,key,codes,*_=env
    post(c,'/api/login',{'name':'admin','password':PW})
    assert post(c,'/api/verify',{'code':totp(key,int(time.time())//30),'remember':True}).json()['device_trusted']
    launch(c)
    raw=c.cookies.get(TRUSTED,domain='console.suite.example')
    s.provision('admin','replacement-password-123456',reset=True)
    assert c.get('/api/me').status_code==401 and c.get(E+'/internal/check').status_code==401
    assert not c.get('/api/device').json()['trusted']
    assert post(c,'/api/login',{'name':'admin','password':'replacement-password-123456'},Cookie=TRUSTED+'='+raw).json()['requires_totp']

def test_upgrade_from_legacy_schema_and_fail_closed_on_multiple_owners(tmp_path):
    s=Store(tmp_path,'suite.example',KEY);s.provision('admin',PW,'admin');s.provision('member',PW)
    with s.db() as db:
        db.execute('DROP INDEX single_console_owner')
        db.execute('ALTER TABLE challenges DROP COLUMN remember')
        db.execute('ALTER TABLE sessions DROP COLUMN remember')
    upgraded=Store(tmp_path,'suite.example',KEY)
    with upgraded.db() as db:
        for table in ('challenges','sessions'):
            assert 'remember' in {row['name'] for row in db.execute('PRAGMA table_info('+table+')')}
        db.execute('DROP INDEX single_console_owner')
        db.execute("UPDATE users SET role='admin' WHERE name='member'")
    with pytest.raises(ValueError,match='Multiple administrator accounts'):
        Store(tmp_path,'suite.example',KEY)

def test_legacy_persistent_login_invalidated(env):
    s,c,key,codes,*_=env
    login(c,'admin',codes[0]);launch(c)
    with s.db() as db:db.execute('UPDATE sessions SET remember=1,expires=?',(time.time()+TRUST_COOKIE_TTL,))
    Store(s.path,s.domain,s.proxy_key)
    assert c.get('/api/me').status_code==401 and c.get(E+'/internal/check').status_code==401
    assert post(c,'/api/login',{'name':'admin','password':PW}).json()['requires_totp']

@pytest.mark.parametrize('changed',[{'X-Skyski-Client':'198.51.100.20'},{'User-Agent':'different-browser'},{'X-Skyski-Client':'unknown'}])
def test_changed_network_or_browser_requires_totp(env,changed):
    s,c,key,codes,*_=env
    post(c,'/api/login',{'name':'admin','password':PW})
    assert post(c,'/api/verify',{'code':totp(key,int(time.time())//30),'remember':True}).json()['device_trusted']
    post(c,'/api/logout',{})
    assert not c.get('/api/device',headers=changed).json()['trusted']
    assert post(c,'/api/login',{'name':'admin','password':PW},**changed).json()['requires_totp']
    assert c.get('/api/me').status_code==401
    with s.db() as db:assert db.execute('SELECT count(*) FROM trusted_devices').fetchone()[0]==0

def test_trust_survives_long_time_and_server_restart(env,monkeypatch):
    s,c,key,codes,*_=env
    post(c,'/api/login',{'name':'admin','password':PW})
    assert post(c,'/api/verify',{'code':totp(key,int(time.time())//30),'remember':True}).json()['device_trusted']
    raw=c.cookies.get(TRUSTED,domain='console.suite.example')
    post(c,'/api/logout',{})
    now=time.time();monkeypatch.setattr(time,'time',lambda:now+500*86400)
    restarted=Store(s.path,s.domain,s.proxy_key)
    with TestClient(create_app(restarted),base_url=C,headers={'X-Skyski-Proxy-Key':KEY,'X-Skyski-Client':'192.0.2.10','User-Agent':c.headers['user-agent']},follow_redirects=False) as other:
        assert other.get('/api/me',headers={'Cookie':TRUSTED+'='+raw}).status_code==401
        r=post(other,'/api/login',{'name':'admin','password':PW},Cookie=TRUSTED+'='+raw)
        assert r.json()['requires_totp'] is False
        assert 'Max-Age=34560000' in next(v for v in r.headers.get_list('set-cookie') if v.startswith(TRUSTED+'='))
    with restarted.db() as db:assert db.execute('SELECT expires FROM trusted_devices').fetchone()[0]==0

def test_missing_network_never_enrolls_trust(env):
    s,c,key,codes,*_=env
    post(c,'/api/login',{'name':'admin','password':PW})
    r=post(c,'/api/verify',{'code':totp(key,int(time.time())//30),'remember':True},**{'X-Skyski-Client':'unknown'})
    assert r.status_code==200 and not r.json()['device_trusted']
    assert TRUSTED not in c.cookies

def test_legacy_unbound_device_is_revoked_on_upgrade(env):
    s,c,key,codes,*_=env
    with s.db() as db:
        uid=db.execute("SELECT id FROM users WHERE name='admin'").fetchone()[0]
        db.execute('INSERT INTO trusted_devices VALUES(?,?,?,?)',(digest('legacy'),uid,time.time()+604800,''))
    Store(s.path,s.domain,s.proxy_key)
    with s.db() as db:assert db.execute('SELECT count(*) FROM trusted_devices').fetchone()[0]==0


def test_original_skyski_server_icon(env):
    import hashlib
    s,c,*_=env
    r=c.get('/static/skyski.png')
    assert r.status_code==200 and r.headers['content-type']=='image/png'
    assert r.content.startswith(b'\x89PNG\r\n\x1a\n')
    assert hashlib.sha1(('blob '+str(len(r.content))+'\0').encode()+r.content).hexdigest()=='0388da588b03e1e0c0734518eb1041963ff5788f'
    html=c.get('/').text
    assert html.count('src="/static/skyski.png"')==1
    assert 'href="/static/skyski.png"' in html
    assert '/static/server.svg' not in html


def test_service_delete_revokes_sessions_grants_and_pending_tickets(env):
    s,c,key,codes,member,mcodes=env
    login(c,'member',mcodes[0]);launch(c);pending=enter(c,start(c))
    assert post(c,'/api/admin/services/email.suite.example/delete',{}).status_code==403
    with TestClient(c.app,base_url=C,headers={'X-Skyski-Proxy-Key':KEY},follow_redirects=False) as admin:
        login(admin,'admin',codes[0])
        assert post(admin,'/api/admin/services/create',{'host':'email.suite.example','title':'Duplicate'}).status_code==409
        assert post(admin,'/api/admin/services/email.suite.example/delete',{},Origin='https://evil.example').status_code==403
        assert post(admin,'/api/admin/services/email.suite.example/delete',{}).status_code==200
        assert post(admin,'/api/admin/services/email.suite.example/delete',{}).status_code==404
        assert c.get(E+'/internal/check').status_code==401
        assert c.get(E+'/_skyski/start').status_code==403
        assert c.get(pending).status_code in (400,403)
        assert c.get('/api/me').json()['services']==[]
        with s.db() as db:
            for table in ('services','grants','tickets','states','service_sessions'):
                assert db.execute('SELECT count(*) FROM '+table+' WHERE host=?',('email.suite.example',)).fetchone()[0]==0
            assert db.execute("SELECT count(*) FROM audit WHERE action='service_delete'").fetchone()[0]==1
        assert post(admin,'/api/admin/services/create',{'host':'email.suite.example','title':'Re-added'}).status_code==200
        assert c.get(E+'/internal/check').status_code==401 and c.get('/api/me').json()['services']==[]

def test_email_gateway_proof_is_separate_and_host_scoped():
    proof='email-only-test-key-12345678901234567890'
    args=('suite.example',KEY,'/etc/cert.pem','/etc/key.pem',{'email.suite.example':'127.0.0.1:8080','nas.suite.example':'127.0.0.1:5000'})
    config=render(*args,email_gateway_key=proof)
    assert config.count(proof)==1
    assert 'proxy_set_header X-Skyski-Email-Gateway "'+proof+'";' in config
    assert 'proxy_set_header X-Skyski-Email-Gateway "";' in config
    with pytest.raises(ValueError):render(*args,email_gateway_key=KEY)
    with pytest.raises(ValueError):render(*args,email_gateway_key='short')


def test_web_user_lifecycle_and_permanent_identity_retirement(env):
    s,c,key,codes,member,mcodes=env
    login(c,'admin',codes[0]);owner_id=next(u['id'] for u in c.get('/api/admin/catalog').json()['users'] if u['role']=='admin')
    body={'name':'new-user','password':PW,'owner_password':PW}
    assert post(c,'/api/admin/users/create',{**body,'owner_password':'wrong'}).status_code==403
    assert post(c,'/api/admin/users/create',body,Origin='https://evil.example').status_code==403
    r=post(c,'/api/admin/users/create',{**body,'role':'admin'});assert r.status_code==200
    setup=r.json();assert len(setup['recovery_codes'])==8
    target=next(u for u in c.get('/api/admin/catalog').json()['users'] if u['name']=='new-user');uid=target['id']
    assert target['role']=='member'
    assert post(c,'/api/admin/users/create',body).status_code==409
    assert post(c,'/api/admin/access/'+str(uid)+'/email.suite.example',{'allowed':True}).status_code==200
    for action in ('disable','enable','delete','revoke'):
        assert post(c,f'/api/admin/users/{owner_id}/action',{'action':action,'owner_password':PW}).status_code==403
    with TestClient(c.app,base_url=C,headers={'X-Skyski-Proxy-Key':KEY,'X-Skyski-Client':'192.0.2.10'},follow_redirects=False) as other:
        login(other,'new-user',setup['recovery_codes'][0]);launch(other)
        assert post(other,'/api/admin/users/create',body).status_code==403
        assert post(other,f'/api/admin/users/{uid}/action',{'action':'delete','owner_password':PW}).status_code==403
        assert post(c,f'/api/admin/users/{uid}/action',{'action':'disable','owner_password':PW}).status_code==200
        assert other.get('/api/me').status_code==401 and other.get(E+'/internal/check').status_code==401
        assert post(other,'/api/login',{'name':'new-user','password':PW}).status_code==401
        assert post(c,f'/api/admin/users/{uid}/action',{'action':'enable','owner_password':PW}).status_code==200
        login(other,'new-user',setup['recovery_codes'][1]);launch(other)
        assert post(c,f'/api/admin/users/{uid}/action',{'action':'revoke','owner_password':PW}).status_code==200
        assert other.get('/api/me').status_code==401
        login(other,'new-user',setup['recovery_codes'][2]);launch(other)
        assert post(c,f'/api/admin/users/{uid}/action',{'action':'delete','owner_password':PW}).status_code==200
        assert other.get('/api/me').status_code==401 and other.get(E+'/internal/check').status_code==401
        assert post(other,'/api/login',{'name':'new-user','password':PW}).status_code==401
    assert all(u['id']!=uid for u in c.get('/api/admin/catalog').json()['users'])
    assert post(c,f'/api/admin/users/{uid}/action',{'action':'enable','owner_password':PW}).status_code==404
    assert post(c,'/api/admin/users/create',body).status_code==409
    assert post(c,'/api/admin/access/'+str(uid)+'/email.suite.example',{'allowed':True}).status_code==400
    with pytest.raises(ValueError):s.provision('new-user',PW,reset=True)
    with pytest.raises(sqlite3.IntegrityError):
        with s.db() as db:db.execute('UPDATE users SET active=1 WHERE id=?',(uid,))
    with s.db() as db:
        for table in ('grants','recovery','sessions','challenges','trusted_devices'):
            assert db.execute('SELECT count(*) FROM '+table+' WHERE uid=?',(uid,)).fetchone()[0]==0
        assert db.execute("SELECT count(*) FROM audit WHERE action='user_delete' AND detail='new-user'").fetchone()[0]==1


def test_service_identity_is_stable_scoped_and_revocable(env):
    s,c,key,codes,member,mcodes=env
    assert c.get(E+'/internal/check').headers.get('X-Skyski-Subject') is None
    login(c,'member',mcodes[0]);launch(c)
    first=c.get(E+'/internal/check');subject=first.headers['X-Skyski-Subject'];assert len(subject)==43
    assert c.get(N+'/internal/check',headers={'X-Skyski-Subject':subject}).headers.get('X-Skyski-Subject') is None
    post(c,'/api/logout',{})
    assert c.get(E+'/internal/check').headers.get('X-Skyski-Subject') is None
    login(c,'member',mcodes[1]);launch(c)
    assert c.get(E+'/internal/check').headers['X-Skyski-Subject']==subject
    with s.db() as db:
        assert db.execute('SELECT count(DISTINCT subject) FROM user_subjects').fetchone()[0]==2
    Store(s.path,s.domain,s.proxy_key)
    assert c.get(E+'/internal/check').headers['X-Skyski-Subject']==subject

def test_oidc_confidential_code_flow_and_revocation(env,monkeypatch):
    import base64,hashlib,json
    from urllib.parse import parse_qs,urlsplit
    from cryptography.hazmat.primitives.asymmetric import rsa,padding
    from cryptography.hazmat.primitives import hashes
    from oidc_provider import b64
    s,old,key,codes,member,mcodes=env
    secret='test-oidc-client-secret-0123456789abcdef'
    uri=N+'/api/auth/sso/callback'
    monkeypatch.setenv('CONSOLE_OIDC_CLIENTS',json.dumps({'mcsm':{'host':'nas.suite.example','redirect_uri':uri,'secret':secret}}))
    with TestClient(create_app(s),base_url=C,headers={'X-Skyski-Proxy-Key':KEY,'X-Skyski-Client':'192.0.2.10'},follow_redirects=False) as c:
        verifier='a'*64
        p={'client_id':'mcsm','redirect_uri':uri,'response_type':'code','scope':'openid profile','state':'test-state','nonce':'test-nonce','code_challenge':b64(hashlib.sha256(verifier.encode()).digest()),'code_challenge_method':'S256'}
        assert c.get('/.well-known/openid-configuration').json()['issuer']==C
        assert c.get('/oidc/authorize',params={**p,'redirect_uri':'https://evil.example/callback'}).status_code==400
        assert c.get('/oidc/authorize',params=p).status_code==200
        assert 'login_required' in c.get('/oidc/authorize',params={**p,'prompt':'none'}).headers['location']
        login(c,'member',mcodes[0])
        assert 'access_denied' in c.get('/oidc/authorize',params=p).headers['location']
        post(c,'/api/logout',{})
        login(c,'admin',codes[0])
        q=parse_qs(urlsplit(c.get('/oidc/authorize',params=p).headers['location']).query)
        assert q['state']==['test-state']
        data={'client_id':'mcsm','client_secret':secret,'grant_type':'authorization_code','redirect_uri':uri,'code':q['code'][0],'code_verifier':verifier}
        assert c.post('/oidc/token',data={**data,'client_secret':'wrong'}).status_code==401
        assert c.post('/oidc/token',data={**data,'code_verifier':'b'*64}).status_code==400
        r=c.post('/oidc/token',data=data);assert r.status_code==200,r.text
        t=r.json();assert c.post('/oidc/token',data=data).status_code==400
        def un64(v):return base64.urlsafe_b64decode(v+'='*((-len(v))%4))
        a,b,sig=t['id_token'].split('.');j=c.get('/oidc/jwks').json()['keys'][0]
        pub=rsa.RSAPublicNumbers(int.from_bytes(un64(j['e']),'big'),int.from_bytes(un64(j['n']),'big')).public_key()
        pub.verify(un64(sig),(a+'.'+b).encode(),padding.PKCS1v15(),hashes.SHA256())
        payload=json.loads(un64(b));assert payload['iss']==C and payload['aud']=='mcsm' and payload['nonce']=='test-nonce'
        h={'Authorization':'Bearer '+t['access_token']}
        assert c.get('/oidc/userinfo',headers=h).json()['sub']==payload['sub']
        post(c,'/api/logout',{})
        assert c.get('/oidc/userinfo',headers=h).status_code==401

def test_oidc_disabled_by_default(env,monkeypatch):
    monkeypatch.delenv('CONSOLE_OIDC_CLIENTS',raising=False)
    s,*_=env
    with TestClient(create_app(s),base_url=C,headers={'X-Skyski-Proxy-Key':KEY}) as c:
        assert c.get('/.well-known/openid-configuration').status_code==404

def test_foxel_adapter_binding_and_header_proof():
    from fastapi import FastAPI,Request
    from integrations.foxel_identity import FoxelIdentity
    proof='foxel-test-secret-0123456789abcdef0123';subject='a'*43;other='b'*43
    adapter=FoxelIdentity(proof,{subject:17,other:23})
    a=FastAPI()
    @a.get('/')
    def read(req:Request):return {'uid':adapter.local_id(req)}
    with TestClient(a) as c:
        assert c.get('/',headers={'X-Skyski-Subject':subject}).status_code==403
        assert c.get('/',headers={'X-Skyski-Foxel-Gateway':'forged','X-Skyski-Subject':subject}).status_code==403
        h={'X-Skyski-Foxel-Gateway':proof,'X-Skyski-Subject':subject}
        assert c.get('/',headers=h).json()=={'uid':17}
        assert c.get('/',headers={**h,'X-Skyski-Subject':other}).json()=={'uid':23}
        assert c.get('/',headers={**h,'X-Skyski-Subject':'c'*43}).status_code==403
        assert c.get('/',headers=[*h.items(),('X-Skyski-Subject',other)]).status_code==403
    with pytest.raises(ValueError):FoxelIdentity(proof,{subject:1,other:1})
    with pytest.raises(ValueError):FoxelIdentity.from_json(proof,'{"'+subject+'":1,"'+subject+'":2}')

def test_staging_profiles():
    from deploy.service_profiles import settings
    h='halo.suite.example';m='mcsm.suite.example';hs='h'*43;ms='m'*43
    v=settings(C,h,m,hs,ms)
    assert v['console']['halo']['redirect_uri']=='https://'+h+'/login/oauth2/code/sso'
    assert v['halo']['userNameAttribute']=='sub' and v['console']['halo']['halo_profile']
    assert v['mcsm']['ssoOnlyMode'] and v['mcsm']['ssoAutoRedirect'] and v['console']['mcsm']['require_pkce']
    assert v['mcsm']['ssoCallbackUrl']==v['console']['mcsm']['redirect_uri']
    with pytest.raises(ValueError):settings(C,h,m,hs,hs)
    with pytest.raises(ValueError):settings(C,'evil.test',m,hs,ms)

def test_halo_profile_login_claim_is_opt_in(env,monkeypatch):
    import json
    from urllib.parse import parse_qs,urlsplit
    s,old,key,codes,member,mcodes=env
    secret='halo-test-secret-0123456789abcdef'
    uri=E+'/login/oauth2/code/sso'
    monkeypatch.setenv('CONSOLE_OIDC_CLIENTS',json.dumps({'halo':{'host':'email.suite.example','redirect_uri':uri,'secret':secret,'require_pkce':False,'halo_profile':True}}))
    with TestClient(create_app(s),base_url=C,headers={'X-Skyski-Proxy-Key':KEY,'X-Skyski-Client':'192.0.2.10'},follow_redirects=False) as c:
        login(c,'member',mcodes[0])
        p={'client_id':'halo','redirect_uri':uri,'response_type':'code','scope':'openid profile','state':'s'}
        code=parse_qs(urlsplit(c.get('/oidc/authorize',params=p).headers['location']).query)['code'][0]
        t=c.post('/oidc/token',data={'client_id':'halo','client_secret':secret,'grant_type':'authorization_code','redirect_uri':uri,'code':code}).json()
        claims=c.get('/oidc/userinfo',headers={'Authorization':'Bearer '+t['access_token']}).json()
        assert claims['login']==claims['sub'] and claims['preferred_username']=='member' and len(claims['sub'])==43


@pytest.mark.parametrize('revoke',['logout','grant','service','account','expiry','replace','force'])
def test_mcsm_live_lease(tmp_path,monkeypatch,revoke):
    host='mcsm.suite.example';url='https://'+host;gateway='test-mcsm-gateway-key-123456789012345678'
    monkeypatch.setenv('SKYSKI_MCSM_GATEWAY_KEY',gateway);monkeypatch.setenv('SKYSKI_MCSM_GATEWAY_HOST',host)
    s=Store(tmp_path,'suite.example',KEY);_,codes=s.provision('member',PW)
    with s.db() as db:
        db.execute("INSERT INTO services VALUES(?,?,?,1,0)",(host,'Panel','test'))
        db.execute("INSERT INTO services VALUES('nas.suite.example','NAS','test',1,1)")
        db.execute("INSERT INTO grants SELECT id,? FROM users",(host,))
        db.execute("INSERT INTO grants SELECT id,'nas.suite.example' FROM users")
    app=create_app(s)
    with TestClient(app,base_url=C,headers={'X-Skyski-Proxy-Key':KEY},follow_redirects=False) as browser, TestClient(app,base_url=url,follow_redirects=False) as panel:
        login(browser,'member',codes[0]);launch(browser,url);launch(browser,N)
        check=browser.get(url+'/internal/check');assert check.status_code==204
        assert 'x-skyski-mcsm-lease' not in browser.get(N+'/internal/check').headers
        headers={k:check.headers[k] for k in ('X-Skyski-Mcsm-Lease','X-Skyski-Subject','X-Skyski-Session')};headers['X-Skyski-Mcsm-Gateway']=gateway
        endpoint='/internal/mcsm/revalidate'
        def live(**overrides):return panel.get(endpoint,headers={**headers,**overrides})
        assert live().status_code==204 and live().headers['cache-control']=='no-store'
        assert panel.get(endpoint).status_code==403 and panel.post(endpoint,headers=headers).status_code==403
        assert live(**{'X-Skyski-Mcsm-Gateway':KEY}).status_code==403
        assert live(**{'X-Skyski-Mcsm-Lease':'a'*64+'.'+'b'*64}).status_code==403
        assert live(**{'X-Skyski-Subject':'a'*43}).status_code==403
        assert live(**{'X-Skyski-Session':'b'*64}).status_code==403
        assert live(Host='nas.suite.example').status_code==403
        if revoke=='logout':assert post(browser,'/api/logout',{}).status_code==200
        elif revoke=='replace':launch(browser,url);assert browser.get(url+'/internal/check').headers['x-skyski-mcsm-lease']!=headers['X-Skyski-Mcsm-Lease']
        else:
            with s.db() as db:
                if revoke=='grant':db.execute('DELETE FROM grants WHERE host=?',(host,))
                elif revoke=='service':db.execute('UPDATE services SET active=0 WHERE host=?',(host,))
                elif revoke=='account':db.execute('UPDATE users SET active=0')
                elif revoke=='expiry':db.execute('UPDATE sessions SET expires=?',(time.time()-1,))
                elif revoke=='force':s.revoke(db,db.execute('SELECT id FROM users').fetchone()[0])
        assert live().status_code==403

def test_mcsm_lease_disabled_and_configuration(tmp_path,monkeypatch):
    monkeypatch.delenv('SKYSKI_MCSM_GATEWAY_KEY',raising=False);monkeypatch.delenv('SKYSKI_MCSM_GATEWAY_HOST',raising=False)
    s=Store(tmp_path,'suite.example',KEY)
    with TestClient(create_app(s),base_url='https://mcsm.suite.example') as c:
        assert c.get('/internal/mcsm/revalidate').status_code==403
    monkeypatch.setenv('SKYSKI_MCSM_GATEWAY_KEY',KEY);monkeypatch.setenv('SKYSKI_MCSM_GATEWAY_HOST','mcsm.suite.example')
    with pytest.raises(ValueError):create_app(s)

def test_mcsm_lease_header_is_host_scoped():
    gateway='test-mcsm-gateway-key-123456789012345678';host='mcsm.suite.example'
    output=render('suite.example',KEY,'/etc/ssl/cert.pem','/etc/ssl/key.pem',{host:'127.0.0.1:8080','nas.suite.example':'127.0.0.1:8081'},mcsm_gateway_key=gateway,mcsm_gateway_host=host)
    assert output.count('proxy_set_header X-Skyski-Mcsm-Lease "$skyski_mcsm_lease";')==1
    assert output.count('proxy_set_header X-Skyski-Mcsm-Lease "";')==1
    assert output.count('proxy_hide_header X-Skyski-Mcsm-Lease;')==2
    assert output.count('location = /internal/mcsm/revalidate { return 404; }')==2


def test_mcsm_socket_opt_in():
    host='mcsm.suite.example';gateway='test-mcsm-gateway-key-123456789012345678';args=('suite.example',KEY,'/etc/ssl/cert.pem','/etc/ssl/key.pem',{host:'127.0.0.1:8080'})
    with pytest.raises(ValueError):render(*args,mcsm_socket_enabled=True)
    closed=render(*args,mcsm_gateway_key=gateway,mcsm_gateway_host=host)
    opened=render(*args,mcsm_gateway_key=gateway,mcsm_gateway_host=host,mcsm_socket_enabled=True)
    assert 'location ^~ /socket.io/ { return 403; }' in closed
    assert 'location ^~ /socket.io/ { return 403; }' not in opened
    assert 'auth_request /_skyski/check;' in opened


def test_mcsm_file_transfer_opt_in():
    host='mcsm.suite.example';gateway='test-mcsm-gateway-key-123456789012345678';args=('suite.example',KEY,'/etc/ssl/cert.pem','/etc/ssl/key.pem',{host:'127.0.0.1:8080','nas.suite.example':'127.0.0.1:8081'})
    with pytest.raises(ValueError):render(*args,mcsm_files_enabled=True)
    closed=render(*args,mcsm_gateway_key=gateway,mcsm_gateway_host=host)
    opened=render(*args,mcsm_gateway_key=gateway,mcsm_gateway_host=host,mcsm_files_enabled=True)
    assert 'proxy_request_buffering off;' not in closed
    assert opened.count('proxy_request_buffering off;')==2
    assert 'client_max_body_size' not in closed
    assert opened.count('client_max_body_size 3m;')==2
    check=opened.split('server_name '+host+';',1)[1].split('location = /_skyski/check {',1)[1].split('\n    }',1)[0]
    assert 'internal;' in check and 'client_max_body_size 3m;' in check
    assert 'proxy_pass_request_body off;' in check
    assert 'proxy_set_header Content-Length "";' in check
    nas=opened.split('server_name nas.suite.example;',1)[1]
    assert 'client_max_body_size' not in nas
    chunk=opened.split('location ^~ /upload-piece/ {',1)[1].split('\n    }',1)[0]
    assert 'client_max_body_size 3m;' in chunk
    assert 'auth_request /_skyski/check;' in chunk
    assert 'proxy_set_header X-Skyski-Mcsm-Lease "$skyski_mcsm_lease";' in chunk
    assert 'proxy_set_header X-Skyski-Mcsm-Gateway "'+gateway+'";' in chunk
    assert 'proxy_pass http://127.0.0.1:8080;' in chunk
    assert 'location ^~ /socket.io/ { return 403; }' in opened
