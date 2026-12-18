"""Real Nginx TLS proxy test using local HTTP requests; no external DNS/network."""
import os,sys,subprocess,tempfile,time,socket,threading,shutil
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from console import Store,create_app,totp
from deploy.render_nginx import render
from fastapi import FastAPI,Request
import uvicorn,httpx,pytest

def free_port():
    with socket.socket() as s:s.bind(('127.0.0.1',0));return s.getsockname()[1]
def start(app,port):
    server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=port,log_level='error',access_log=False))
    t=threading.Thread(target=server.run,daemon=True);t.start()
    for _ in range(100):
        if server.started:return server,t
        time.sleep(.05)
    raise RuntimeError('Server failed to start')
class LoopbackTLS(httpx.HTTPTransport):
    def __init__(self,port):super().__init__(verify=False,trust_env=False);self.port=port
    def handle_request(self,request):
        assert request.url.host.endswith('.skyski.test') and request.url.scheme=='https'
        # Route only the test transport to the local TLS listener. Host, cookies and
        # request origin retain the original virtual-host value.
        local=httpx.Request(request.method,request.url.copy_with(host='127.0.0.1',port=self.port),headers=request.headers,stream=request.stream,extensions=request.extensions)
        return super().handle_request(local)

@pytest.mark.skipif(not shutil.which('nginx') or not shutil.which('openssl'),reason='Nginx and OpenSSL required')
def test_real_https_gateway(tmp_path):
    domain='skyski.test';key='local-only-test-proxy-key-1234567890';pw='local-only-test-password-12345';store=Store(tmp_path/'data',domain,key)
    _,acodes=store.provision('admin',pw,'admin');secret,mcodes=store.provision('member',pw)
    with store.db() as c:
        c.execute("INSERT INTO services VALUES('email.skyski.test','协作邮件中心','本地测试服务',1,0)");c.execute("INSERT INTO services VALUES('nas.skyski.test','NAS 管理','本地测试服务',1,1)");c.execute("INSERT INTO grants SELECT id,'email.skyski.test' FROM users WHERE name='member'")
    proof='local-email-gateway-proof-123456789012345'; foxproof='local-foxel-gateway-proof-123456789012345'
    mock=FastAPI()
    @mock.api_route('/',methods=['GET','POST'])
    @mock.api_route('/private',methods=['GET','POST'])
    def protected(req:Request):return {'foxel_gateway':req.headers.get('x-skyski-foxel-gateway'),'email_gateway_verified':req.headers.get('x-skyski-email-gateway')==proof,'email_gateway_present':bool(req.headers.get('x-skyski-email-gateway')),'subject':req.headers.get('x-skyski-subject'),'protected':True,'host':req.headers.get('host'),'cookie':req.headers.get('cookie',''),'proxy_key_leaked':bool(req.headers.get('x-skyski-proxy-key'))}
    cp,mp,np=free_port(),free_port(),free_port();servers=[start(create_app(store),cp),start(mock,mp)]
    d=tmp_path;subprocess.run(['openssl','req','-x509','-nodes','-newkey','rsa:2048','-days','1','-subj','/CN=console.skyski.test','-keyout',str(d/'tls.key'),'-out',str(d/'tls.crt')],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    conf=d/'nginx.conf';generated=render(domain,key,str(d/'tls.crt'),str(d/'tls.key'),{'email.skyski.test':f'127.0.0.1:{mp}','nas.skyski.test':f'127.0.0.1:{mp}'},cp,listen=f'127.0.0.1:{np} ssl',email_gateway_key=proof,foxel_gateway_key=foxproof,foxel_gateway_host='nas.skyski.test')
    conf.write_text(f'pid {d}/nginx.pid; error_log {d}/error.log; events {{ worker_connections 128; }} http {{ access_log off; {generated} }}',encoding='utf-8')
    nginx=shutil.which('nginx');subprocess.run([nginx,'-t','-c',str(conf),'-p',str(d)],check=True)
    proc=subprocess.Popen([nginx,'-c',str(conf),'-p',str(d),'-g','daemon off;'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    C='https://console.skyski.test';E='https://email.skyski.test';N='https://nas.skyski.test';H={'Origin':C,'X-Skyski-Request':'1'}
    try:
        time.sleep(.3);assert proc.poll() is None
        with httpx.Client(transport=LoopbackTLS(np),follow_redirects=True,timeout=10) as client:
            assert httpx.get(f'http://127.0.0.1:{cp}/',trust_env=False).status_code==403
            r=client.get(E+'/private');assert r.status_code==200 and str(r.url).startswith(C+'/enter?state=') and '登录管理中心' in r.text
            entry=str(r.url)
            r=client.post(C+'/api/login',headers=H,json={'name':'member','password':pw});assert r.status_code==200,r.text
            assert client.get(C+'/api/me').status_code==401
            assert client.post(C+'/api/verify',headers=H,json={'code':totp(secret,int(time.time())//30)}).status_code==200
            r=client.get(entry);assert str(r.url)==E+'/' and r.json()['protected'],r.text
            assert r.json()['email_gateway_verified']
            member_subject=r.json()['subject'];assert len(member_subject)==43
            assert not r.json()['proxy_key_leaked'] and '__Host-skyski_service' not in r.json()['cookie']
            client.cookies.set('app_session','retained',domain='email.skyski.test',path='/')
            r=client.post(E+'/private',json={'test':True},headers={'X-Skyski-Subject':'forged'});assert r.status_code==200 and r.json()['cookie']=='app_session=retained' and r.json()['subject']==member_subject,r.text
            assert client.get(N).status_code==403
            assert client.get(E+'/_skyski/check').status_code==404
            assert client.get(C+'/internal/check').status_code==404
            assert client.post(C+'/api/logout',headers=H,json={}).status_code==200
            r=client.get(E);assert str(r.url).startswith(C+'/enter?state=')
            assert client.get(C+'/api/me').status_code==401
            assert client.post(C+'/api/login',headers=H,json={'name':'admin','password':pw}).status_code==200
            assert client.post(C+'/api/verify',headers=H,json={'code':acodes[0]}).status_code==200
            assert len(client.get(C+'/api/me').json()['services'])==2
            nas_result=client.get(N,headers={'X-Skyski-Email-Gateway':proof,'X-Skyski-Foxel-Gateway':'forged','X-Skyski-Subject':member_subject}).json();assert nas_result['email_gateway_present'] is False and nas_result['subject']!=member_subject and nas_result['foxel_gateway']==foxproof
            email_result=client.get(E,headers={'X-Skyski-Email-Gateway':'forged','X-Skyski-Foxel-Gateway':foxproof,'X-Skyski-Subject':member_subject}).json();assert email_result['email_gateway_verified'] is True and len(email_result['subject'])==43 and email_result['subject']!=member_subject and email_result['foxel_gateway'] is None
            assert client.post(C+'/api/logout',headers=H,json={}).status_code==200
            assert str(client.get(N).url).startswith(C+'/enter?state=')
            print('PASS real TLS Nginx: MFA, direct URL protection, two hosts, cookie stripping, POST proxy, ACL, global logout')
    finally:
        proc.terminate();proc.wait(timeout=10)
        for server,t in servers:server.should_exit=True;t.join(timeout=5)
