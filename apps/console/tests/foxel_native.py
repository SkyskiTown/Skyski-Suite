"""Pinned native Foxel auth router and ORM, with real Console and Nginx HTTPS.

No fake Foxel users or auth service. Full storage/UI, write operations, account
provisioning and WebSocket endpoints are outside this intentionally read-only test.
"""
import sys,os,json,ssl,subprocess,tempfile,time
from pathlib import Path
from contextlib import asynccontextmanager

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
UPSTREAM=Path(sys.argv[1]).resolve()
sys.path.insert(0,str(UPSTREAM))
from console import Store,create_app
from deploy.render_nginx import render
from integrations.foxel_identity import FoxelIdentity
from integrations.foxel_gateway import install_readonly_gateway
from test_proxy_integration import free_port,start
from fastapi import FastAPI,Request
from tortoise import Tortoise
from domain.auth.api import router
from domain.auth.service import AuthService
from models.database import UserAccount
import httpx

C='https://console.skyski.test'
F='https://foxel.skyski.test'
E='https://email.skyski.test'
KEY='local-test-console-proxy-secret-123456789'
FOX='local-test-foxel-gateway-secret-123456789'
EMAIL='local-test-email-gateway-secret-123456789'
PW='local-test-password-123456789'
H={'Origin':C,'X-Skyski-Request':'1'}

def main():
    with tempfile.TemporaryDirectory(prefix='skyski-foxel-') as tmp:
        d=Path(tmp)
        s=Store(d/'console','skyski.test',KEY)
        _,owner_codes=s.provision('owner01',PW,'admin')
        _,member_codes=s.provision('member01',PW)
        _,unbound_codes=s.provision('unbound01',PW)
        _,disabled_codes=s.provision('disabled01',PW)
        with s.db() as db:
            db.execute("INSERT INTO services VALUES('foxel.skyski.test','Foxel','native auth test',1,0)")
            db.execute("INSERT INTO services VALUES('email.skyski.test','Email','isolation test',1,1)")
            for n in ('member01','unbound01','disabled01'):
                db.execute("INSERT INTO grants SELECT id,'foxel.skyski.test' FROM users WHERE name=?",(n,))
            identities={r['name']:(r['id'],r['subject']) for r in db.execute('SELECT u.id,u.name,i.subject FROM users u JOIN user_subjects i ON i.uid=u.id')}
        @asynccontextmanager
        async def life(app):
            await Tortoise.init(config={'connections':{'default':'sqlite://'+str(d/'foxel.db')},'apps':{'models':{'models':['models.database'],'default_connection':'default'}}},_enable_global_fallback=True)
            await Tortoise.generate_schemas()
            for uid,name,admin,disabled in [(101,'local-owner',True,False),(102,'local-member',False,False),(103,'local-disabled',False,True)]:
                await UserAccount.create(id=uid,username=name,hashed_password=AuthService.get_password_hash(PW),is_admin=admin,disabled=disabled)
            # A real, valid legacy business JWT must not select a different identity.
            from domain.config import ConfigService
            await ConfigService.set('SECRET_KEY','local-foxel-legacy-secret-for-isolated-tests')
            app.state.old_token=await AuthService.create_access_token({'sub':'local-owner'})
            try:yield
            finally:await Tortoise.close_connections()
        f=FastAPI(lifespan=life)
        f.include_router(router)
        install_readonly_gateway(f,FoxelIdentity(FOX,{identities['owner01'][1]:101,identities['member01'][1]:102,identities['disabled01'][1]:103}))
        other=FastAPI()
        @other.get('/')
        def headers(request: Request):
            return {'foxel_proof':bool(request.headers.get('x-skyski-foxel-gateway')),'email_proof':request.headers.get('x-skyski-email-gateway')==EMAIL}
        cp,fp,ep=free_port(),free_port(),free_port()
        servers=[start(create_app(s),cp),start(f,fp),start(other,ep)]
        cert=d/'tls.crt';key=d/'tls.key'
        subprocess.run(['openssl','req','-x509','-nodes','-newkey','rsa:2048','-days','1','-subj','/CN=console.skyski.test','-addext','subjectAltName=DNS:console.skyski.test,DNS:foxel.skyski.test,DNS:email.skyski.test','-keyout',str(key),'-out',str(cert)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        config=render('skyski.test',KEY,str(cert),str(key),{'foxel.skyski.test':f'127.0.0.1:{fp}','email.skyski.test':f'127.0.0.1:{ep}'},cp,listen='127.0.0.1:443 ssl',email_gateway_key=EMAIL,foxel_gateway_key=FOX,foxel_gateway_host='foxel.skyski.test')
        conf=d/'nginx.conf';conf.write_text(f'pid {d}/nginx.pid; error_log {d}/error.log; events {{ worker_connections 128; }} http {{ access_log off; {config} }}')
        subprocess.run(['nginx','-t','-c',str(conf),'-p',str(d)],check=True)
        proc=subprocess.Popen(['nginx','-c',str(conf),'-p',str(d),'-g','daemon off;'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            time.sleep(.4);assert proc.poll() is None
            tls=ssl.create_default_context(cafile=str(cert))
            def client():return httpx.Client(verify=tls,trust_env=False,follow_redirects=False,timeout=15)
            def login(c,name,code):
                assert c.post(C+'/api/login',headers=H,json={'name':name,'password':PW}).status_code==200
                assert c.get(C+'/api/me').status_code==401
                assert c.post(C+'/api/verify',headers=H,json={'code':code}).status_code==200
            def open_service(c,base):
                r=c.get(base+'/_skyski/start',follow_redirects=True)
                assert str(r.url)==base+'/' and r.status_code in (200,403,404),r.text
            def me(c,**kwargs):return c.get(F+'/api/auth/me',**kwargs)
            # Direct upstream calls and client-provided proof cannot establish an identity.
            url=f'http://127.0.0.1:{fp}/api/auth/me'
            assert httpx.get(url,trust_env=False,headers={'Authorization':'Bearer '+f.state.old_token,'X-Skyski-Subject':identities['owner01'][1]}).status_code==403
            with client() as member,client() as owner,client() as unbound,client() as disabled:
                assert me(member,headers={'X-Skyski-Foxel-Gateway':FOX,'X-Skyski-Subject':identities['owner01'][1]}).status_code==302
                login(member,'member01',member_codes[0]);open_service(member,F)
                r=me(member,headers={'Authorization':'Bearer '+f.state.old_token,'X-Skyski-Subject':identities['owner01'][1],'X-Skyski-Foxel-Gateway':'forged'})
                assert r.status_code==200,r.text
                assert r.json()['data']['id']==102 and not r.json()['data']['is_admin']
                for path in ('/api/auth/login','/api/auth/register','/api/auth/password-reset/request','/api/auth/password-reset/confirm'):
                    assert member.post(F+path,data={'username':'local-owner','password':PW}).status_code==403
                assert member.put(F+'/api/auth/me',json={'new_password':'not-allowed'}).status_code==403
                login(owner,'owner01',owner_codes[0]);open_service(owner,F)
                r=me(owner);assert r.status_code==200 and r.json()['data']['id']==101 and r.json()['data']['is_admin']
                open_service(owner,E)
                assert owner.get(E+'/',headers={'X-Skyski-Foxel-Gateway':FOX}).json()=={'foxel_proof':False,'email_proof':True}
                login(unbound,'unbound01',unbound_codes[0]);open_service(unbound,F)
                assert me(unbound).status_code==403
                login(disabled,'disabled01',disabled_codes[0]);open_service(disabled,F)
                assert me(disabled).status_code==403
                # Console permission revocation must block a previously working session.
                uid=identities['member01'][0]
                assert owner.post(C+f'/api/admin/access/{uid}/foxel.skyski.test',headers=H,json={'allowed':False}).status_code==200
                assert me(member).status_code in (302,403)
                assert owner.post(C+f'/api/admin/access/{uid}/foxel.skyski.test',headers=H,json={'allowed':True}).status_code==200
                open_service(member,F);assert me(member).status_code==200
                assert owner.post(C+f'/api/admin/users/{uid}/action',headers=H,json={'action':'disable','owner_password':PW}).status_code==200
                assert me(member).status_code in (302,403)
                assert owner.post(C+'/api/logout',headers=H,json={}).status_code==200
                assert me(owner).status_code==302
            print('PASS pinned Foxel native auth router and SQLite users through real verified HTTPS: explicit IDs, no legacy JWT impersonation, blocked local auth, role isolation, account disable, service revoke, logout, separate Email gateway. Read-only, no full app/UI.')
        finally:
            proc.terminate();proc.wait(timeout=10)
            for server,t in servers:server.should_exit=True;t.join(timeout=10)

if __name__=='__main__':main()
