"""Native MCSManager sso_service.ts against real Console, verified HTTPS and Nginx.

Only the service module is exercised; the panel router, account database and frontend
are NOT started. Upstream source is pinned in the CI workflow.
"""
import json,os,shutil,subprocess,sys,tempfile,time,ssl
from pathlib import Path
import httpx
from test_proxy_integration import free_port,start
from console import Store,create_app
from deploy.render_nginx import render
from deploy.service_profiles import settings

C='https://console.skyski.test';H='halo.skyski.test';M='mcsm.skyski.test'
PW='local-native-test-password-12345'
KEY='local-only-native-proxy-key-1234567890'
def main():
    source=Path(sys.argv[1]).resolve();assert source.is_file()
    with tempfile.TemporaryDirectory(prefix='skyski-native-') as temp:
        d=Path(temp);clientdir=d/'client';clientdir.mkdir()
        shutil.copy(Path(__file__).with_name('mcsm_native.mjs'),clientdir/'runner.mjs')
        subprocess.run(['npm','install','--prefix',str(clientdir),'--no-save','--ignore-scripts','--no-audit','--no-fund','openid-client@6.8.2','typescript@5.9.3'],check=True,timeout=180)
        profiles=settings(C,H,M,'h'*43,'m'*43)
        os.environ['CONSOLE_OIDC_CLIENTS']=json.dumps(profiles['console'])
        store=Store(d/'data','skyski.test',KEY)
        _,owner_codes=store.provision('owner01',PW,'admin')
        _,member_codes=store.provision('member01',PW)
        with store.db() as db:
            db.execute('INSERT INTO services VALUES(?,?,?,?,?)',(M,'MCSManager','native test',1,0))
            db.execute('INSERT INTO services VALUES(?,?,?,?,?)',(H,'Halo','profile test',1,1))
            subject=db.execute("SELECT s.subject FROM user_subjects s JOIN users u ON u.id=s.uid WHERE u.name='owner01'").fetchone()[0]
        cp=free_port();server,thread=start(create_app(store),cp)
        crt=d/'tls.crt';priv=d/'tls.key'
        subprocess.run(['openssl','req','-x509','-nodes','-newkey','rsa:2048','-days','1','-subj','/CN=console.skyski.test','-addext','subjectAltName=DNS:console.skyski.test','-keyout',str(priv),'-out',str(crt)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        conf=d/'nginx.conf'
        generated=render('skyski.test',KEY,str(crt),str(priv),{},cp,listen='127.0.0.1:443 ssl')
        conf.write_text(f'pid {d}/nginx.pid; error_log {d}/error.log; events {{ worker_connections 128; }} http {{ access_log off; {generated} }}')
        env={**os.environ,'NODE_EXTRA_CA_CERTS':str(crt),'MCSM_SSO_SOURCE':str(source),'MCSM_TEST_CONFIG':json.dumps(profiles['mcsm']),'NO_PROXY':'console.skyski.test,127.0.0.1'}
        def native(action,value=None,check=True):
            command=['node',str(clientdir/'runner.mjs'),action]
            if value is not None:command.append(json.dumps(value))
            r=subprocess.run(command,env=env,capture_output=True,text=True,timeout=40)
            if not check:return r.returncode
            assert r.returncode==0,r.stderr
            return json.loads(r.stdout)
        subprocess.run(['nginx','-t','-c',str(conf),'-p',str(d)],check=True)
        proc=subprocess.Popen(['nginx','-c',str(conf),'-p',str(d),'-g','daemon off;'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            time.sleep(.4);assert proc.poll() is None
            tls=ssl.create_default_context(cafile=str(crt));headers={'Origin':C,'X-Skyski-Request':'1'}
            with httpx.Client(verify=tls,trust_env=False,follow_redirects=False,timeout=10) as c:
                v=native('authorize');assert v['callback']=='https://'+M+'/api/auth/sso/callback'
                assert c.get(v['url']).status_code==200
                assert c.post(C+'/api/login',headers=headers,json={'name':'member01','password':PW}).status_code==200
                assert c.post(C+'/api/verify',headers=headers,json={'code':member_codes[0]}).status_code==200
                assert 'access_denied' in c.get(v['url']).headers['location']
                assert c.post(C+'/api/logout',headers=headers,json={}).status_code==200
                assert c.post(C+'/api/login',headers=headers,json={'name':'owner01','password':PW}).status_code==200
                assert c.post(C+'/api/verify',headers=headers,json={'code':owner_codes[0]}).status_code==200
                r=c.get(v['url']);assert r.status_code==303,r.text
                callback={**v,'url':r.headers['location']}
                identity=native('callback',callback)
                assert identity['sub']==subject and identity['claims']['preferred_username']=='owner01'
                assert native('callback',callback,check=False)!=0
                v=native('authorize');callback={**v,'url':c.get(v['url']).headers['location']}
                assert c.post(C+'/api/logout',headers=headers,json={}).status_code==200
                assert native('callback',callback,check=False)!=0
                print('PASS native MCSManager OIDC service: discovery, verified TLS, PKCE, nonce, state, subject, ACL, replay and logout revocation. Panel UI/account lifecycle not exercised.')
        finally:
            proc.terminate();proc.wait(timeout=10);server.should_exit=True;thread.join(timeout=5)
if __name__=='__main__':main()
