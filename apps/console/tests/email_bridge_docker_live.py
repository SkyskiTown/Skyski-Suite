"""Private Linux Docker acceptance: actual three images, shared dedicated
namespace, independent container lifecycles/state and real HTTPS browser SSO.
No external credentials or provider transports. Only test project volumes deleted.
"""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time

import httpx
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from deploy.render_nginx import render
from email_bridge_revocation_live import (
    DOMAIN,C,E,HOST,PW,EP,exact_checkout,listener,
    wait_until,login_email,owner_email,workspace,mail_status,console_page,
    console_action,revision,grant,send,denied_send,
)

def private_env(path,values):
    # Test values are URL safe or literal JSON/paths; use single-quoted dotenv
    # strings so Compose never interpolates a secret or subject mapping.
    assert all("'" not in str(v) and "\n" not in str(v) for v in values.values())
    fd=os.open(path,os.O_CREAT|os.O_WRONLY|os.O_TRUNC,0o600)
    with os.fdopen(fd,"w",encoding="utf-8") as f:
        f.write("".join(f"{key}='{value}'\n" for key,value in values.items()))

class Compose:
    def __init__(self,profile,override,project):
        self.prefix=["docker","compose","--project-name",project,"--env-file",str(profile),
                     "-f",str(ROOT/"deploy/compose.email-bridge.yaml"),"-f",str(override)]
    def run(self,*args,timeout=120,capture=False):
        if capture:
            # Never dump output from private env files, setup recovery codes,
            # docker inspect or Docker Compose's interpolated configuration.
            proc=subprocess.run(self.prefix+list(args),stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,text=True,timeout=timeout)
            if proc.returncode:
                raise RuntimeError("Docker Compose command failed: "+str(args[0]))
            return proc.stdout.strip()
        subprocess.run(self.prefix+list(args),check=True,timeout=timeout)
    def once(self,service,code,entrypoint=False):
        opts=["run","--rm","--no-deps","-T"]
        if entrypoint:opts+=["--entrypoint","python"]
        return self.run(*opts,service,*([] if entrypoint else ["python"]),"-c",code,
                        timeout=90,capture=True)
    def exec_python(self,service,code,*args):
        return self.run("exec","-T",service,"python","-c",code,*args,timeout=30,capture=True)
    def query(self,service,path,sql,params=()):
        code="""import json,sqlite3,sys
with sqlite3.connect(sys.argv[1],timeout=5) as conn:
    print(json.dumps(conn.execute(sys.argv[2],json.loads(sys.argv[3])).fetchall()))
"""
        return json.loads(self.exec_python(service,code,path,sql,json.dumps(params)))
    def cid(self,service):
        raw=self.run("ps","-q",service,capture=True)
        assert raw and "\n" not in raw
        return inspect(raw,"{{.Id}}")
    def port(self,port):
        value=self.run("port","imnet",str(port),capture=True)
        host,actual=value.rsplit(":",1)
        assert host=="127.0.0.1" and 1<=int(actual)<=65535
        return int(actual)

def inspect(cid,fmt):
    return subprocess.check_output(["docker","inspect","--format",fmt,cid],text=True,timeout=30).strip()

def assert_namespace(compose):
    ids={name:compose.cid(name) for name in ("imnet","console","inbox","bridge")}
    assert len(set(ids.values()))==4
    anchor=ids["imnet"]
    mode=inspect(anchor,"{{.HostConfig.NetworkMode}}")
    assert mode!="host" and not mode.startswith("container:")
    ports=json.loads(inspect(anchor,"{{json .NetworkSettings.Ports}}"))
    assert set(ports)=={"8080/tcp","8090/tcp"}
    for binds in ports.values():
        assert len(binds)==1 and binds[0]["HostIp"]=="127.0.0.1"
    for name in ("console","inbox","bridge"):
        cid=ids[name]
        shared=inspect(cid,"{{.HostConfig.NetworkMode}}")
        assert shared.startswith("container:") and inspect(shared.split(":",1)[1],"{{.Id}}")==anchor
        assert not json.loads(inspect(cid,"{{json .HostConfig.PortBindings}}"))
        assert compose.exec_python(name,"import os;print(os.geteuid())")=="10001"
        # Never print docker inspect's full Config.Env.
        assert inspect(cid,"{{.HostConfig.Privileged}}")=="false"
        mounts=json.loads(inspect(cid,"{{json .Mounts}}"))
        assert all(x["Destination"]!="/var/run/docker.sock" for x in mounts)
    destinations={}
    for name in ("console","inbox","bridge"):
        mounts=json.loads(inspect(ids[name],"{{json .Mounts}}"))
        destinations[name]={x["Source"] for x in mounts if x["Destination"] in ("/data","/state/data")}
    assert all(len(v)==1 for v in destinations.values())
    assert len(set.union(*destinations.values()))==3
    ip=inspect(anchor,"{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}")
    # Even the namespace's own non-loopback Docker IP cannot reach Bridge;
    # both API and owner UI listen on 127.0.0.1 only.
    result=compose.exec_python("imnet","""import socket,sys,json
def probe(host,port):
    try:
        with socket.create_connection((host,port),timeout=1):return True
    except OSError:return False
print(json.dumps([probe("127.0.0.1",8765),probe("127.0.0.1",8766),
                  probe(sys.argv[1],8765),probe(sys.argv[1],8766)]))
""",ip)
    assert json.loads(result)==[True,True,False,False]
    for port in (8765,8766):
        try:
            conn=socket.create_connection((ip,port),timeout=1)
        except OSError:
            pass
        else:
            conn.close()
            raise AssertionError("Bridge management listener reachable via Docker IP")
    print("PASS actual four containers, non-root separate app filesystems, dedicated namespace, host-loopback-only published ports",flush=True)
    return ids

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--email",type=Path,required=True)
    parser.add_argument("--bridge",type=Path,required=True)
    args=parser.parse_args()
    email=args.email.resolve();bridge=args.bridge.resolve()
    exact_checkout(email,"email");exact_checkout(bridge,"bridge")
    project="skyski-im-ci-"+secrets.token_hex(4)
    with tempfile.TemporaryDirectory(prefix="skyski-im-docker-") as tmp,listener() as ns:
        d=Path(tmp);d.chmod(0o755)
        cenv=d/"console.env";eenv=d/"email.env";benv=d/"bridge.env"
        profile=d/"profile.env";override=ROOT/"deploy/compose.email-bridge.management.yaml"
        state=d/"bridge-state";state.mkdir(mode=0o755)
        proxy,gateway,revoke,admin,bgateway,owner=(secrets.token_urlsafe(48) for _ in range(6))
        private_env(cenv,{"CONSOLE_DOMAIN":DOMAIN,"CONSOLE_PROXY_KEY":proxy,
            "CONSOLE_DATA_DIR":"/data","SKYSKI_EMAIL_REVOCATION_KEY":revoke,
            "SKYSKI_EMAIL_GATEWAY_KEY":gateway})
        ev={"DATA_DIR":"/data","PUBLIC_URL":E,"INBOX_MFA_MODE":"sso","SKYSKI_EMAIL_GATEWAY_KEY":gateway,
            "SKYSKI_EMAIL_REVOCATION_KEY":revoke,"SKYSKI_CONSOLE_REVOCATION_PORT":"8090",
            "SKYSKI_SSO_BINDINGS":"{}","BRIDGE_IM_ENABLED":"true","BRIDGE_IM_PORT":"8765",
            "BRIDGE_IM_ADMIN_KEY":admin,"BRIDGE_IM_GATEWAY_KEY":bgateway,"SYNC_INTERVAL":"3600",
            "WEB_PUSH_ENABLED":"false","AI_MODE":"off","GMAIL_CLIENT_ID":"","GMAIL_CLIENT_SECRET":"",
            "OUTLOOK_CLIENT_ID":"","OUTLOOK_CLIENT_SECRET":""}
        private_env(eenv,ev)
        private_env(benv,{"BRIDGE_ADMIN_KEY":admin,"BRIDGE_GATEWAY_KEY":bgateway,"BRIDGE_OWNER_PASSWORD":owner})
        private_env(profile,{"JOINT_CONSOLE_SOURCE":ROOT,"JOINT_EMAIL_SOURCE":email,
            "JOINT_BRIDGE_SOURCE":bridge,"JOINT_CONSOLE_ENV_FILE":cenv,
            "JOINT_EMAIL_ENV_FILE":eenv,"JOINT_BRIDGE_ENV_FILE":benv,
            "JOINT_BRIDGE_STATE_DIR":state,"JOINT_EMAIL_HOST_PORT":"0","JOINT_CONSOLE_HOST_PORT":"0"})
        # Actual production image and non-root bind ownership, not a root
        # process or permissions bypass. Management-only is CI-only override.
        conf=d/"bridge-config.json";conf.write_text("{}\n",encoding="utf-8")
        subprocess.run(["sudo","install","-d","-m","700","-o","10001","-g","10001",str(state/"data")],check=True)
        subprocess.run(["sudo","install","-m","600","-o","10001","-g","10001",str(conf),str(state/"config.json")],check=True)
        compose=Compose(profile,override,project)
        nginx=None
        try:
            compose.run("config","--quiet")
            compose.run("up","-d","imnet",timeout=150)
            compose.run("build","console","inbox","bridge",timeout=1000)
            setup="""import json,os
from console import Store
s=Store("/data",os.environ["CONSOLE_DOMAIN"],os.environ["CONSOLE_PROXY_KEY"])
codes={}
for name,role in (("owner01","admin"),("user01","member"),("user02","member")):
    _,codes[name]=s.provision(name,"joint-test-password-12345",role)
with s.db() as c:
    c.execute("INSERT INTO services VALUES(?,?,?,1,0)",("email.skyski.test","协作邮件中心","joint Docker test"))
    c.execute("INSERT INTO grants SELECT id,? FROM users WHERE role='member'",("email.skyski.test",))
    users={r["name"]:[r["id"],r["subject"]] for r in c.execute("SELECT u.id,u.name,i.subject FROM users u JOIN user_subjects i ON i.uid=u.id")}
print(json.dumps({"users":users,"codes":codes}))
"""
            identity=json.loads(compose.once("console",setup))
            users=identity["users"];codes=identity["codes"]
            target=users["user01"][0]
            ev["SKYSKI_SSO_BINDINGS"]=json.dumps({users[n][1]:i for i,n in enumerate(("owner01","user01","user02"),1)})
            private_env(eenv,ev)
            compose.once("inbox","""import app,secrets
app.init()
with app.db() as c:
    for i,role in enumerate(("admin","agent","agent","agent"),1):
        app.add_user(c,"mail-ci-"+str(i),secrets.token_urlsafe(32),role)
""")
            compose.once("bridge","""from bridge_core import Bridge,Endpoint
b=Bridge("/state/data/bridge.db")
ep=Endpoint("escargot","revocation-peer@example.invalid")
b.register(ep,"ci",True)
for i in range(1,5):
    actor="email:"+str(i)
    b.grant(actor,ep,True)
    b.send_as(actor,ep,"legacy Docker message")
""",entrypoint=True)
            compose.run("up","-d","console","inbox","bridge",timeout=180)
            cp=compose.port(8090);mp=compose.port(8080);np=ns.getsockname()[1]
            def healthy():
                try:
                    with httpx.Client(trust_env=False,timeout=1) as client:
                        c=client.get(f"http://127.0.0.1:{cp}/",headers={"Host":"console."+DOMAIN,"X-Skyski-Proxy-Key":proxy})
                        e=client.get(f"http://127.0.0.1:{mp}/")
                    return c.status_code==200 and e.status_code==403
                except httpx.RequestError:return False
            wait_until("actual Docker Console and Email HTTP startup",healthy,90)
            def bquery(sql,params=()):return compose.query("bridge","/state/data/bridge.db",sql,params)
            def equery(sql,params=()):return compose.query("inbox","/data/inbox.db",sql,params)
            def pending(uid=None):
                return equery("SELECT user_id FROM im_revocations"+("" if uid is None else " WHERE user_id=?"),
                              () if uid is None else (uid,))
            def grants():return [r[0] for r in bquery("SELECT actor FROM grants ORDER BY actor")]
            def status(job):return bquery("SELECT status FROM outbox WHERE id=?",(job,))[0][0]
            def settled(uid,job):
                return not pending(uid) and "email:"+str(uid) not in grants() and status(job)=="cancelled"
            def initial_done():
                return (equery("SELECT count(*) FROM im_console_observations")==[[4]] and not pending()
                        and not grants() and bquery("SELECT count(*) FROM outbox WHERE status='cancelled'")==[[4]])
            wait_until("first synchronization in real Docker images",initial_done,100)
            ids=assert_namespace(compose)
            # Real browser uses host Nginx with published loopback ports,
            # same topology as the Console's Linux host deployment.
            subprocess.run(["openssl","req","-x509","-nodes","-newkey","rsa:2048","-days","1",
                "-subj","/CN=console."+DOMAIN,"-addext","subjectAltName=DNS:console."+DOMAIN+",DNS:"+HOST,
                "-keyout",str(d/"tls.key"),"-out",str(d/"tls.crt")],
                check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            cert=x509.load_pem_x509_certificate((d/"tls.crt").read_bytes())
            spki=base64.b64encode(hashlib.sha256(cert.public_key().public_bytes(
                serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo)).digest()).decode()
            cfg=render(DOMAIN,proxy,str(d/"tls.crt"),str(d/"tls.key"),{HOST:f"127.0.0.1:{mp}"},
                       cp,listen=f"127.0.0.1:{np} ssl",email_gateway_key=gateway)
            nconf=d/"nginx.conf"
            nconf.write_text(f"pid {d}/nginx.pid; error_log {d}/error.log; events {{ worker_connections 128; }} "
                    f"http {{ access_log off; {cfg} }}",encoding="utf-8")
            ns.close()
            subprocess.run(["nginx","-t","-c",str(nconf),"-p",str(d)],check=True)
            nginx=subprocess.Popen(["nginx","-c",str(nconf),"-p",str(d),"-g","daemon off;"],
                                   stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            def nginx_ready():
                if nginx.poll() is not None:raise RuntimeError("Nginx startup failed")
                try:
                    with httpx.Client(verify=False,trust_env=False,timeout=1) as client:
                        return client.get(f"https://127.0.0.1:{np}/",headers={"Host":"console."+DOMAIN}).status_code==200
                except httpx.RequestError:return False
            wait_until("Nginx TLS startup",nginx_ready,20)
            with httpx.Client(verify=False,trust_env=False) as client:
                for host in ("console."+DOMAIN,HOST):
                    assert client.post(f"https://127.0.0.1:{np}/internal/email/revocation-state",
                        headers={"Host":host,"X-Skyski-Email-Revocation-Key":revoke},
                        json={"subjects":[users["user01"][1]]}).status_code==404
                assert client.post(f"http://127.0.0.1:{mp}/api/im/send",
                    headers={"X-Inbox-Request":"1","X-Skyski-Subject":users["owner01"][1]},
                    json=dict(EP,body="forged request")).status_code==403
            with sync_playwright() as pw:
                browser=pw.chromium.launch(args=["--no-sandbox","--no-proxy-server",
                    f"--host-resolver-rules=MAP *.{DOMAIN} 127.0.0.1:{np}",
                    f"--ignore-certificate-errors-spki-list={spki}"])
                octx=browser.new_context(ignore_https_errors=True)
                mctx=browser.new_context(ignore_https_errors=True)
                xctx=browser.new_context(ignore_https_errors=True)
                op=octx.new_page();member=mctx.new_page();other=xctx.new_page()
                try:
                    login_email(op,"owner01",codes["owner01"][0],1,"admin")
                    login_email(member,"user01",codes["user01"][0],2,"agent")
                    login_email(other,"user02",codes["user02"][0],3,"agent")
                    assert mail_status(member,"/api/im/contacts")=={"status":200,"data":{"contacts":[]}}
                    denied_send(member,403)
                    assert grant(op,4,revision(op))==403
                    assert grant(op,2,revision(op))==200
                    assert grant(op,3,revision(op))==200
                    job=send(member,"before Email container recreation")
                    other_job=send(other,"unaffected Docker user")
                    stale=revision(op)
                    console_page(op);member.goto("about:blank");other.goto("about:blank")
                    # The namespace belongs to imnet, not to inbox. Recreating
                    # only inbox must retain both other running containers.
                    compose.run("stop","inbox",timeout=65)
                    console_action(op,target,"disable");console_action(op,target,"enable")
                    assert "email:2" in grants() and status(job)=="pending"
                    compose.run("up","-d","--no-deps","--force-recreate","inbox",timeout=120)
                    wait_until("recreated Email container",healthy,70)
                    wait_until("retained DB and revoked job after Email replacement",lambda:settled(2,job),90)
                    new_ids=assert_namespace(compose)
                    assert new_ids["inbox"]!=ids["inbox"]
                    assert all(new_ids[n]==ids[n] for n in ("imnet","console","bridge"))
                    assert compose.port(8080)==mp and compose.port(8090)==cp
                    assert grants()==["email:3"] and status(other_job)=="pending"
                    other.goto(E);workspace(other,3,"agent")
                    assert mail_status(other,"/api/im/contacts")["data"]=={"contacts":[EP]}
                    login_email(member,"user01",codes["user01"][1],2,"agent")
                    denied_send(member,403)
                    owner_email(op)
                    assert grant(op,2,stale)==409
                    assert grant(op,2,revision(op))==200
                    job2=send(member,"before Bridge container outage")
                    old=revision(op)
                    print("PASS inbox container replaced independently, other containers/ports/volumes retained, stale grant revoked",flush=True)
                    # Bridge outage with real process stopped, while Email's
                    # background synchronization and Console remain running.
                    console_page(op)
                    compose.run("stop","bridge",timeout=100)
                    console_action(op,target,"disable");console_action(op,target,"enable")
                    wait_until("persistent revoke during stopped Bridge container",lambda:bool(pending(2)),65)
                    login_email(member,"user01",codes["user01"][2],2,"agent")
                    denied_send(member,409)
                    owner_email(op);assert grant(op,2,old)==409
                    assert pending(2)
                    compose.run("start","bridge",timeout=100)
                    wait_until("real Bridge container retry and cancellation",lambda:settled(2,job2),100)
                    assert grants()==["email:3"] and status(other_job)=="pending"
                    denied_send(member,403)
                    assert grant(op,2,old)==409
                    assert grant(op,2,revision(op))==200
                    job3=send(member,"before deleted Console user")
                    console_page(op);console_action(op,target,"delete")
                    wait_until("deleted central user cancelled in Docker",lambda:settled(2,job3),90)
                    assert grants()==["email:3"] and status(other_job)=="pending"
                    assert bquery("SELECT count(*) FROM outbox WHERE body='must not enqueue'")==[[0]]
                    assert equery("SELECT count(*) FROM users")==[[4]]
                    print("PASS stopped/restarted Bridge container, durable retry, deletion, explicit regrant, unaffected user",flush=True)
                finally:
                    xctx.close();mctx.close();octx.close();browser.close()
        except BaseException:
            # Only isolated synthetic CI data; avoid inspect/config dumps.
            subprocess.run(compose.prefix+["ps"],check=False,timeout=30)
            subprocess.run(compose.prefix+["logs","--tail","80"],check=False,timeout=60)
            raise
        finally:
            try:
                if nginx is not None:nginx.terminate();nginx.wait(timeout=12)
            finally:
                try:compose.run("down","-v","--remove-orphans",timeout=200)
                finally:
                    # Test-only external bind directory is owned by UID 10001.
                    subprocess.run(["sudo","chown","-R",f"{os.getuid()}:{os.getgid()}",str(state)],check=True)
    print("PASS real Linux Docker joint deployment with private shared namespace, real HTTPS browser SSO and revocation",flush=True)

if __name__=="__main__":main()
