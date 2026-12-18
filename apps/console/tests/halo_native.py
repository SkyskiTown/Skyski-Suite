"""Use actual pinned Halo plugin Java authentication filter in its Gradle test suite."""
import os,sys,json,shutil,subprocess,tempfile,time
from pathlib import Path
from test_proxy_integration import free_port,start
from console import Store,create_app
from deploy.render_nginx import render
from deploy.service_profiles import settings

def main():
    upstream=Path(sys.argv[1]).resolve()
    assert (upstream/'gradlew').is_file()
    target=upstream/'src/test/java/run/halo/oauth/SkyskiConsoleLiveTest.java'
    shutil.copyfile(Path(__file__).with_name('SkyskiConsoleLiveTest.java'),target)
    pw='local-halo-test-password-123456789'
    secret='h'*43
    key='local-halo-console-proxy-key-123456789'
    with tempfile.TemporaryDirectory(prefix='skyski-halo-') as tmp:
        d=Path(tmp)
        os.environ['CONSOLE_OIDC_CLIENTS']=json.dumps(settings('https://console.skyski.test','halo.skyski.test','mcsm.skyski.test',secret,'m'*43)['console'])
        store=Store(d/'data','skyski.test',key)
        _,owner_codes=store.provision('owner01',pw,'admin')
        _,member_codes=store.provision('member01',pw)
        with store.db() as db:
            db.execute("INSERT INTO services VALUES('halo.skyski.test','Halo','native test',1,0)")
            subject=db.execute("SELECT i.subject FROM user_subjects i JOIN users u ON u.id=i.uid WHERE u.name='owner01'").fetchone()[0]
        cp=free_port();server,thread=start(create_app(store),cp)
        crt=d/'tls.crt';priv=d/'tls.key'
        subprocess.run(['openssl','req','-x509','-nodes','-newkey','rsa:2048','-days','1','-subj','/CN=console.skyski.test','-addext','subjectAltName=DNS:console.skyski.test','-keyout',str(priv),'-out',str(crt)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        trust=d/'cacerts'
        shutil.copyfile(Path(os.environ['JAVA_HOME'])/'lib/security/cacerts',trust)
        subprocess.run(['keytool','-importcert','-noprompt','-alias','skyski-test','-file',str(crt),'-keystore',str(trust),'-storepass','changeit'],check=True)
        conf=d/'nginx.conf'
        generated=render('skyski.test',key,str(crt),str(priv),{},cp,listen='127.0.0.1:443 ssl')
        conf.write_text(f'pid {d}/nginx.pid; error_log {d}/error.log; events {{ worker_connections 128; }} http {{ access_log off; {generated} }}')
        subprocess.run(['nginx','-t','-c',str(conf),'-p',str(d)],check=True)
        proc=subprocess.Popen(['nginx','-c',str(conf),'-p',str(d),'-g','daemon off;'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        env={**os.environ,'JAVA_TOOL_OPTIONS':os.getenv('JAVA_TOOL_OPTIONS','')+f' -Djavax.net.ssl.trustStore={trust} -Djavax.net.ssl.trustStorePassword=changeit',
             'HALO_TEST_PASSWORD':pw,'HALO_TEST_SECRET':secret,'HALO_OWNER_CODE':owner_codes[0],
             'HALO_MEMBER_CODE':member_codes[0],'HALO_OWNER_SUBJECT':subject}
        try:
            time.sleep(.4);assert proc.poll() is None
            subprocess.run(['bash','gradlew','--no-daemon','test','--tests','run.halo.oauth.SkyskiConsoleLiveTest'],cwd=upstream,env=env,timeout=1500,check=True)
        finally:
            proc.terminate();proc.wait(timeout=10);server.should_exit=True;thread.join(timeout=10)
if __name__=='__main__':main()
