"""Same-checkout three-application HTTPS acceptance. No providers or real data.

Use the current Console checkout, actual Email application in a
separate process, and the actual Bridge loopback API/database. The Bridge
transport is intentionally not running so pending/cancelled rows are observable.
"""
import argparse
import base64
import contextlib
import hashlib
import json
import os
from pathlib import Path
import secrets
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time

import httpx
import uvicorn
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from playwright.sync_api import expect, sync_playwright

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from console import Store,create_app
from deploy.render_nginx import render

DOMAIN="skyski.test"
C="https://console."+DOMAIN
E="https://email."+DOMAIN
HOST="email."+DOMAIN
PW="joint-test-password-12345"
EP={"platform":"escargot","address":"revocation-peer@example.invalid"}

def exact_checkout(path, component):
    expected = ROOT.parent / component
    actual = Path(path).resolve()
    if actual != expected.resolve():
        raise RuntimeError("Joint acceptance must use the current sibling application")
    repo = Path(subprocess.check_output(["git", "rev-parse", "--show-toplevel"], cwd=actual, text=True).strip()).resolve()
    if repo != ROOT.parent.parent.resolve():
        raise RuntimeError("Joint acceptance must use the same monorepo checkout")

def listener():
    s=socket.socket(socket.AF_INET,socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1",0))
        return s
    except BaseException:
        s.close()
        raise

def wait_until(description,predicate,timeout=50):
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        if predicate():
            return
        time.sleep(.2)
    raise AssertionError("Timed out: "+description)

def sqlite_rows(path,sql,args=()):
    with contextlib.closing(sqlite3.connect(path,timeout=5)) as conn:
        return conn.execute(sql,args).fetchall()

def start_console(store,sock):
    uv=uvicorn.Server(uvicorn.Config(create_app(store),log_level="error",access_log=False))
    t=threading.Thread(target=uv.run,kwargs={"sockets":[sock]},daemon=True)
    t.start()
    try:
        wait_until("private Console startup",lambda:uv.started,15)
    except BaseException:
        uv.should_exit=True
        t.join(8)
        raise
    return uv,t

class EmailProcess:
    """Retain the actual port across process restart; no close/rebind race."""
    def __init__(self,root,sock,env):
        self.root=root
        self.sock=sock
        self.sock.listen(128)
        self.port=sock.getsockname()[1]
        self.env=env
        self.proc=None
    def start(self):
        assert self.proc is None
        fd=self.sock.fileno()
        self.proc=subprocess.Popen([sys.executable,"-m","uvicorn","app:app","--fd",str(fd),
            "--log-level","error","--no-access-log"],cwd=self.root,env=self.env,pass_fds=(fd,))
        def ready():
            if self.proc.poll() is not None:
                raise RuntimeError("Email process exited at startup")
            with httpx.Client(trust_env=False,timeout=.6) as client:
                try:
                    return client.get(f"http://127.0.0.1:{self.port}/").status_code==403
                except httpx.RequestError:
                    return False
        wait_until("actual Email startup",ready,20)
    def stop(self):
        if self.proc is None:return
        proc=self.proc
        self.proc=None
        if proc.poll() is not None:
            raise RuntimeError("Email process exited unexpectedly")
        proc.terminate()
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            proc.kill();proc.wait()
            raise RuntimeError("Email did not stop gracefully")
        if proc.returncode not in (0,-signal.SIGTERM,128+signal.SIGTERM):
            raise RuntimeError("Email shutdown failed")

class BridgeProcess:
    """Actual HTTP server, intentionally no external delivery worker."""
    def __init__(self,api,server):
        self.api=api
        self.make_server=server
        self.http=None
        self.thread=None
        self.port=0
    def start(self):
        assert self.http is None
        self.http=self.make_server(self.api,self.port)
        self.port=self.http.server_port
        self.thread=threading.Thread(target=self.http.serve_forever,daemon=True)
        self.thread.start()
    def stop(self):
        if self.http is None:return
        self.http.shutdown()
        self.http.server_close()
        self.thread.join(8)
        if self.thread.is_alive():raise RuntimeError("Bridge HTTP thread did not stop")
        self.http=self.thread=None

def login(page,name,code):
    expect(page.locator("#login")).to_be_visible(timeout=15000)
    page.locator("#username").fill(name)
    page.locator("#password").fill(PW)
    page.get_by_role("button",name="继续",exact=True).click()
    expect(page.locator("#factor-form")).to_be_visible()
    page.locator("#code").fill(code)
    page.get_by_role("button",name="验证并登录",exact=True).click()

def mail_status(page,path,body=None,headers=None):
    return page.evaluate("""async ({path,body,headers})=>{
      const r=await fetch(path,{method:body===null?'GET':'POST',
        headers:{'Content-Type':'application/json','X-Inbox-Request':'1',...headers},
        body:body===null?undefined:JSON.stringify(body)});
      return {status:r.status,data:await r.json().catch(()=>null)};
    }""",{"path":path,"body":body,"headers":headers or {}})

def console_post(page,path,payload):
    result=page.evaluate("""async ({path,payload})=>{
      const r=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json',
        'X-Skyski-Request':'1'},body:JSON.stringify(payload)});
      return r.status;
    }""",{"path":path,"payload":payload})
    assert result==200,(path,result)

def console_action(page,uid,action):
    console_post(page,f"/api/admin/users/{uid}/action",{"action":action,"owner_password":PW})

def console_page(page):
    page.goto(C)
    expect(page.locator("#admin")).to_be_visible(timeout=15000)

def workspace(page,uid,role):
    page.wait_for_url(E+"/",timeout=15000)
    expect(page.locator("#workspace")).to_be_visible(timeout=15000)
    expect(page.locator("#compose")).to_be_visible()
    info=mail_status(page,"/api/me")
    assert info["status"]==200 and info["data"]["id"]==uid and info["data"]["role"]==role
    assert info["data"]["mfa_mode"]=="sso"

def login_email(page,name,code,uid,role):
    page.goto(E)
    assert page.url.startswith(C+"/enter?state="),page.url
    login(page,name,code)
    workspace(page,uid,role)

def owner_email(page):
    page.goto(E)
    workspace(page,1,"admin")

def revision(owner):
    result=mail_status(owner,"/api/im/admin/contacts")
    assert result["status"]==200,result
    value=result["data"]["revision"]
    assert type(value) is int and value>=0
    return value

def grant(owner,uid,version,allowed=True):
    return mail_status(owner,"/api/im/admin/grant",
        dict(EP,user_id=uid,allowed=allowed,expected_revision=version))["status"]

def send(page,body):
    result=mail_status(page,"/api/im/send",dict(EP,body=body))
    assert result["status"]==202,result
    assert result["data"]["status"]=="pending"
    job=result["data"]["job"]
    assert type(job) is int
    return job

def denied_send(page,expected):
    result=mail_status(page,"/api/im/send",dict(EP,body="must not enqueue"))
    assert result["status"]==expected,result

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--email",type=Path,required=True)
    p.add_argument("--bridge",type=Path,required=True)
    a=p.parse_args()
    email=a.email.resolve();bridge_root=a.bridge.resolve()
    exact_checkout(email,"email")
    exact_checkout(bridge_root,"bridge")
    sys.path.insert(0,str(bridge_root))
    from bridge_core import Bridge,Endpoint
    from bridge_api import API,server
    # All Console code in this process is from the current sibling checkout.
    with (tempfile.TemporaryDirectory(prefix="private-im-joint-") as tmp,
          listener() as cs,listener() as es,listener() as ns):
        d=Path(tmp)
        d.chmod(0o755)
        keys=[secrets.token_urlsafe(48) for _ in range(5)]
        proxy,gateway,revocation,bridge_admin,bridge_gateway=keys
        assert len(set(keys))==5
        os.environ.update(SKYSKI_EMAIL_REVOCATION_KEY=revocation,SKYSKI_EMAIL_GATEWAY_KEY=gateway,
            SKYSKI_MCSM_GATEWAY_KEY="",SKYSKI_MCSM_GATEWAY_HOST="",SKYSKI_FOXEL_GATEWAY_KEY="",
            CONSOLE_OIDC_CLIENTS="")
        store=Store(d/"console",DOMAIN,proxy)
        codes={}
        for name,role in (("owner01","admin"),("user01","member"),("user02","member")):
            _,codes[name]=store.provision(name,PW,role)
        with store.db() as conn:
            conn.execute("INSERT INTO services VALUES(?,?,?,1,0)",(HOST,"协作邮件中心","joint test"))
            conn.execute("INSERT INTO grants SELECT id,? FROM users WHERE role='member'",(HOST,))
            users={r["name"]:(r["id"],r["subject"]) for r in conn.execute(
                "SELECT u.id,u.name,i.subject FROM users u JOIN user_subjects i ON i.uid=u.id")}
        target=users["user01"][0]
        bd=d/"bridge.db"
        ed=d/"email"/"inbox.db"
        b=Bridge(bd)
        endpoint=Endpoint(EP["platform"],EP["address"])
        b.register(endpoint,"joint-test",True)
        for uid in range(1,5):
            b.grant("email:"+str(uid),endpoint,True)
            b.send_as("email:"+str(uid),endpoint,"legacy synthetic message")
        bp=BridgeProcess(API(b,bridge_admin,bridge_gateway),server)
        cp=cs.getsockname()[1]
        mp=es.getsockname()[1]
        np=ns.getsockname()[1]
        ep=None;uv=None;nginx=None
        try:
            bp.start()
            uv,ct=start_console(store,cs)
            env={**os.environ,"DATA_DIR":str(ed.parent),"PUBLIC_URL":E,"INBOX_MFA_MODE":"sso",
                "SKYSKI_EMAIL_GATEWAY_KEY":gateway,"SKYSKI_EMAIL_REVOCATION_KEY":revocation,
                "SKYSKI_CONSOLE_REVOCATION_PORT":str(cp),
                "SKYSKI_SSO_BINDINGS":json.dumps({users[name][1]:i for i,name in
                    enumerate(("owner01","user01","user02"),1)}),
                "BRIDGE_IM_ENABLED":"true","BRIDGE_IM_PORT":str(bp.port),
                "BRIDGE_IM_GATEWAY_KEY":bridge_gateway,"BRIDGE_IM_ADMIN_KEY":bridge_admin,
                "AI_MODE":"off","WEB_PUSH_ENABLED":"false","WEB_PUSH_CONTACT":"",
                "GMAIL_CLIENT_ID":"","GMAIL_CLIENT_SECRET":"","OUTLOOK_CLIENT_ID":"","OUTLOOK_CLIENT_SECRET":"",
                "SYNC_INTERVAL":"3600"}
            subprocess.run([sys.executable,"-c",'''import app,secrets
app.init()
with app.db() as c:
    for i,role in enumerate(("admin","agent","agent","agent"),1):
        app.add_user(c,"mail-test-"+str(i),secrets.token_urlsafe(32),role)
'''],cwd=email,env=env,check=True,timeout=40)
            ep=EmailProcess(email,es,env)
            ep.start()
            def pending(uid=None):
                where="" if uid is None else " WHERE user_id=?"
                args=() if uid is None else (uid,)
                return sqlite_rows(ed,"SELECT user_id FROM im_revocations"+where,args)
            def grants():
                return [r[0] for r in sqlite_rows(bd,"SELECT actor FROM grants ORDER BY actor")]
            def status(job):
                return sqlite_rows(bd,"SELECT status FROM outbox WHERE id=?",(job,))[0][0]
            def settled(uid,job):
                return not pending(uid) and "email:"+str(uid) not in grants() and status(job)=="cancelled"
            def initial_done():
                return (len(sqlite_rows(ed,"SELECT user_id FROM im_console_observations"))==4
                    and not pending() and not grants()
                    and sqlite_rows(bd,"SELECT COUNT(*) FROM outbox WHERE status='cancelled'")==[(4,)])
            wait_until("first activation revokes all four legacy actors, including unbound user",initial_done,70)
            print("PASS first activation: real worker removed four old grants and cancelled four old jobs",flush=True)
            subprocess.run(["openssl","req","-x509","-nodes","-newkey","rsa:2048","-days","1",
                "-subj","/CN=console."+DOMAIN,"-addext","subjectAltName=DNS:console."+DOMAIN+",DNS:"+HOST,
                "-keyout",str(d/"tls.key"),"-out",str(d/"tls.crt")],
                check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            cert=x509.load_pem_x509_certificate((d/"tls.crt").read_bytes())
            spki=base64.b64encode(hashlib.sha256(cert.public_key().public_bytes(
                serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo)).digest()).decode()
            config=render(DOMAIN,proxy,str(d/"tls.crt"),str(d/"tls.key"),{HOST:f"127.0.0.1:{mp}"},
                cp,listen=f"127.0.0.1:{np} ssl",email_gateway_key=gateway)
            conf=d/"nginx.conf"
            conf.write_text(f"pid {d}/nginx.pid; error_log {d}/error.log; events {{ worker_connections 128; }} "
                f"http {{ access_log off; {config} }}",encoding="utf-8")
            ns.close()
            subprocess.run(["nginx","-t","-c",str(conf),"-p",str(d)],check=True)
            nginx=subprocess.Popen(["nginx","-c",str(conf),"-p",str(d),"-g","daemon off;"],
                stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            def proxy_ready():
                if nginx.poll() is not None:raise RuntimeError("Nginx exited")
                with httpx.Client(trust_env=False,verify=False,timeout=1) as client:
                    try:return client.get(f"https://127.0.0.1:{np}/",headers={"Host":"console."+DOMAIN}).status_code==200
                    except httpx.RequestError:return False
            wait_until("HTTPS reverse proxy",proxy_ready,12)
            with httpx.Client(trust_env=False,verify=False) as client:
                for host in ("console."+DOMAIN,HOST):
                    response=client.post(f"https://127.0.0.1:{np}/internal/email/revocation-state",
                        headers={"Host":host,"X-Skyski-Email-Revocation-Key":revocation},
                        json={"subjects":[users["user01"][1]]})
                    assert response.status_code==404,(host,response.status_code)
                assert client.post(f"http://127.0.0.1:{mp}/api/im/send",
                    headers={"X-Skyski-Subject":users["owner01"][1],"X-Inbox-Request":"1"},
                    json=dict(EP,body="forged direct request")).status_code==403
            with sync_playwright() as pw:
                args=["--no-sandbox","--no-proxy-server",
                      f"--host-resolver-rules=MAP *.{DOMAIN} 127.0.0.1:{np}",
                      f"--ignore-certificate-errors-spki-list={spki}"]
                browser=pw.chromium.launch(args=args)
                owner_ctx=browser.new_context(ignore_https_errors=True)
                member_ctx=browser.new_context(ignore_https_errors=True)
                other_ctx=browser.new_context(ignore_https_errors=True)
                op=owner_ctx.new_page();member=member_ctx.new_page();other=other_ctx.new_page()
                try:
                    login_email(op,"owner01",codes["owner01"][0],1,"admin")
                    login_email(member,"user01",codes["user01"][0],2,"agent")
                    login_email(other,"user02",codes["user02"][0],3,"agent")
                    assert mail_status(member,"/api/im/contacts")=={"status":200,"data":{"contacts":[]}}
                    denied_send(member,403)
                    assert grant(op,4,revision(op))==403 # active local but unbound
                    assert grant(op,2,revision(op))==200
                    assert grant(op,3,revision(op))==200
                    first=send(member,"before Email downtime")
                    other_job=send(other,"unaffected member")
                    old_revision=revision(op)
                    assert mail_status(member,"/api/im/admin/contacts")["status"]==403
                    assert mail_status(member,"/api/me",headers={"X-Skyski-Subject":users["owner01"][1],
                        "X-Skyski-Email-Gateway":"forged"})["data"]["id"]==2
                    # No consumer can poll during the two real Console actions.
                    console_page(op)
                    # Close the two live EventSource streams before graceful
                    # process shutdown; keep the browser contexts/cookies.
                    member.goto("about:blank");other.goto("about:blank")
                    ep.stop()
                    console_action(op,target,"disable")
                    console_action(op,target,"enable")
                    assert "email:2" in grants() and status(first)=="pending"
                    ep.start()
                    # No owner/member IM request drives this: actual background
                    # reconciliation after restart must cancel the stale job.
                    wait_until("missed disable/enable detected on restart",lambda:settled(2,first),70)
                    assert grants()==["email:3"] and status(other_job)=="pending"
                    other.goto(E);workspace(other,3,"agent")
                    assert mail_status(other,"/api/im/contacts")=={"status":200,"data":{"contacts":[EP]}}
                    login_email(member,"user01",codes["user01"][1],2,"agent")
                    denied_send(member,403)
                    owner_email(op)
                    assert grant(op,2,old_revision)==409
                    assert grant(op,2,revision(op))==200
                    second=send(member,"before Bridge outage")
                    pre_outage_revision=revision(op)
                    print("PASS missed disable/enable during actual Email process downtime; stale grant denied",flush=True)
                    # The Console is healthy while the real Bridge HTTP API is
                    # deliberately unavailable. Pending work must survive outage.
                    console_page(op)
                    bp.stop()
                    console_action(op,target,"disable")
                    console_action(op,target,"enable")
                    wait_until("durable revoke while Bridge offline",lambda:bool(pending(2)),55)
                    login_email(member,"user01",codes["user01"][2],2,"agent")
                    denied_send(member,409)
                    owner_email(op)
                    assert grant(op,2,pre_outage_revision)==409
                    assert pending(2) and status(second)=="pending"
                    bp.start()
                    wait_until("real retry after Bridge recovery",lambda:settled(2,second),85)
                    assert grants()==["email:3"] and status(other_job)=="pending"
                    denied_send(member,403)
                    assert grant(op,2,pre_outage_revision)==409
                    assert grant(op,2,revision(op))==200
                    third=send(member,"before Console ACL loss")
                    print("PASS Bridge outage: durable queue, blocked sends/grants, real retry/cancellation",flush=True)
                    console_page(op)
                    console_post(op,f"/api/admin/access/{target}/{HOST}",{"allowed":False})
                    console_post(op,f"/api/admin/access/{target}/{HOST}",{"allowed":True})
                    wait_until("transient Console ACL removal",lambda:settled(2,third),70)
                    assert grants()==["email:3"] and status(other_job)=="pending"
                    owner_email(op)
                    assert grant(op,2,revision(op))==200
                    # ACL mutation need not invalidate the central session, so
                    # use affected user's existing Email page for this send.
                    member.goto(E)
                    if member.url.startswith(C+"/enter?state="):login(member,"user01",codes["user01"][3])
                    workspace(member,2,"agent")
                    fourth=send(member,"before account deletion")
                    console_page(op)
                    console_action(op,target,"delete")
                    wait_until("Console account deletion",lambda:settled(2,fourth),70)
                    assert grants()==["email:3"] and status(other_job)=="pending"
                    # Only synthetic queue entries may exist, not a denied send.
                    assert not sqlite_rows(bd,"SELECT id FROM outbox WHERE body='must not enqueue'")
                    assert sqlite_rows(ed,"SELECT COUNT(*) FROM users")==[(4,)]
                    assert sqlite_rows(ed,"SELECT COUNT(*) FROM audit WHERE action='im_revoke_all' AND detail='email:2'")[0][0]>=4
                    print("PASS Console ACL loss and deletion; other member remains authorized; no rejected send queued",flush=True)
                finally:
                    other_ctx.close();member_ctx.close();owner_ctx.close();browser.close()
        finally:
            # No external transports, no orphan process, no real provider tokens.
            try:
                if nginx is not None:
                    nginx.terminate();nginx.wait(timeout=12)
            finally:
                try:
                    if ep is not None:ep.stop()
                finally:
                    try:bp.stop()
                    finally:
                        if uv is not None:
                            uv.should_exit=True;ct.join(10)
                            if ct.is_alive():raise RuntimeError("Console did not stop")
    print("PASS: current private Console + pinned real Email + pinned real Bridge, Nginx HTTPS Chromium, durable lifecycle enforcement",flush=True)
if __name__=="__main__":main()
