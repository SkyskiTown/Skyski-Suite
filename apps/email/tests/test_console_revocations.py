"""Public consumer tests: synthetic Console contract, real loopback HTTP,
real Email IM route handlers/SQLite transactions; no private server source.
"""
import contextlib
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import instant_messaging as im

KEY="revocation-test-"+"r"*32
OWNER="a"*43
AGENT="b"*43
OTHER="c"*43
NEW="d"*43
GRANT={"user_id":2,"platform":"escargot","address":"peer@example.invalid","allowed":True}
SEND={"platform":"escargot","address":"peer@example.invalid","body":"message"}

class Context:
    PUBLIC="https://email.example.invalid"
    MFA_MODE="sso"
    digest=staticmethod(lambda s:hashlib.sha256(s.encode()).hexdigest())
    def __init__(self,path):
        self.path=path
        self.SSO_BINDINGS={OWNER:1,AGENT:2,OTHER:3}
        self.STOP=threading.Event()
        self.app=FastAPI()
        with self.db() as c:
            c.executescript("""
            CREATE TABLE users(id INTEGER PRIMARY KEY,name TEXT,active INTEGER,role TEXT);
            CREATE TABLE sessions(token TEXT PRIMARY KEY,user_id INTEGER,expires REAL);
            CREATE TABLE sso_sessions(token TEXT PRIMARY KEY,subject TEXT);
            CREATE TABLE audit(action TEXT,detail TEXT);
            """)
            for uid,role in enumerate(("admin","agent","agent","agent"),1):
                c.execute("INSERT INTO users VALUES(?,?,1,?)",(uid,"test"+str(uid),role))
            for subject,uid in self.SSO_BINDINGS.items():
                token=self.digest(str(uid))
                c.execute("INSERT INTO sessions VALUES(?,?,?)",(token,uid,time.time()+3600))
                c.execute("INSERT INTO sso_sessions VALUES(?,?)",(token,subject))
            im.schema(c)
        # Minimal authenticated dependency mirrors the immutable subject passed
        # by the gateway. The production route still rechecks its real session.
        @self.app.middleware("http")
        async def subject(req,call_next):
            req.state.sso_subject=req.headers.get("x-test-subject","")
            req.state.sso_uid=self.SSO_BINDINGS.get(req.state.sso_subject)
            return await call_next(req)
        im.install(self)
    @contextlib.contextmanager
    def db(self):
        c=sqlite3.connect(self.path,timeout=10)
        c.row_factory=sqlite3.Row
        c.execute("PRAGMA foreign_keys=ON")
        try:
            yield c
            c.commit()
        except BaseException:
            c.rollback()
            raise
        finally:
            c.close()
    def user(self,req:Request):
        with self.db() as c:
            row=c.execute("SELECT * FROM users WHERE id=?",(req.state.sso_uid,)).fetchone()
        if not row:
            raise HTTPException(401)
        return dict(row)
    def admin(self,req:Request):
        u=self.user(req)
        if u["role"]!="admin":
            raise HTTPException(403)
        return u
    @staticmethod
    def audit(c,u,mid,action,detail):
        c.execute("INSERT INTO audit VALUES(?,?)",(action,detail))

class Contract:
    def __init__(self):
        self.states={s:(0,True,True) for s in (OWNER,AGENT,OTHER,NEW)}
        self.requests=[]
        self.reply=None
        self.status=200
        contract=self
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                contract.requests.append((self.path,dict(self.headers),body))
                if (self.path!="/internal/email/revocation-state" or
                    self.headers.get("Host")!="email.example.invalid" or
                    self.headers.get("X-Skyski-Email-Revocation-Key")!=KEY or
                    self.headers.get("Cookie") or self.headers.get("Origin")):
                    self.send_error(403);return
                result=[]
                for s in body["subjects"]:
                    generation,active,allowed=contract.states.get(s,(None,False,False))
                    result.append(dict(subject=s,generation=generation,active=active,allowed=allowed))
                reply=contract.reply if contract.reply is not None else json.dumps({"states":result}).encode()
                self.send_response(contract.status)
                self.send_header("Content-Length",str(len(reply)))
                if contract.status==302:
                    self.send_header("Location","http://127.0.0.1:"+str(self.server.server_port)+"/redirect")
                self.end_headers()
                try:self.wfile.write(reply)
                except (BrokenPipeError,ConnectionResetError):pass
            def log_message(self,*args):pass
        self.server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True)
        self.thread.start()
    def close(self):
        self.server.shutdown();self.server.server_close();self.thread.join(3)

class ConsumerTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ctx=Context(Path(tmp.name)/"email.db")
        self.contract=Contract()
        self.addCleanup(self.contract.close)
        self.env=patch.dict(os.environ,{
            "SKYSKI_EMAIL_REVOCATION_KEY":KEY,
            "SKYSKI_CONSOLE_REVOCATION_PORT":str(self.contract.server.server_port),
            "SKYSKI_EMAIL_GATEWAY_KEY":"g"*48,
            "BRIDGE_IM_ENABLED":"true","BRIDGE_IM_GATEWAY_KEY":"b"*48,"BRIDGE_IM_ADMIN_KEY":"a"*48,
            "HTTP_PROXY":"http://127.0.0.1:1","HTTPS_PROXY":"http://127.0.0.1:1",
            "ALL_PROXY":"http://127.0.0.1:1","NO_PROXY":""})
        self.env.start();self.addCleanup(self.env.stop)
        self.client=TestClient(self.ctx.app)
        self.addCleanup(self.client.close)
        self.calls=[]
        self.grants={1,2,3,4}
        self.pending_messages={2,3,4}
        self.revision=0
        self.bridge_down=False
        mock=patch.object(im,"call",self.bridge)
        mock.start();self.addCleanup(mock.stop)
    def bridge(self,path,body,owner=False):
        self.calls.append((path,dict(body),owner))
        actor=int(body.get("actor","email:0").split(":")[-1])
        if path=="/v1/admin/revoke-actor":
            if self.bridge_down:raise HTTPException(503,"offline")
            self.revision+=1
            revoked=int(actor in self.grants);self.grants.discard(actor)
            cancelled=int(actor in self.pending_messages);self.pending_messages.discard(actor)
            return {"revoked":revoked,"cancelled":cancelled}
        if path=="/v1/admin/grant-version":return {"version":self.revision}
        if path=="/v1/admin/grant-snapshot":return {"revision":self.revision,"contacts":[]}
        if path=="/v1/admin/grant":
            if self.revision!=body["expected_revision"]:raise HTTPException(409,"stale")
            if body["allowed"]:self.grants.add(actor)
            else:self.grants.discard(actor)
            self.revision+=1
            return {"allowed":body["allowed"]}
        if path=="/v1/im/contacts":return {"contacts":["peer"] if actor in self.grants else []}
        if path=="/v1/im/send":
            if actor not in self.grants:raise HTTPException(403,"no grant")
            self.pending_messages.add(actor)
            return {"status":"queued"}
        if path=="/v1/im/history":
            if actor not in self.grants:raise HTTPException(403,"no grant")
            return {"messages":[]}
        raise AssertionError(path)
    def request(self,uid,path="/api/im/contacts",body=None,subject=None):
        subject=subject or {1:OWNER,2:AGENT,3:OTHER}[uid]
        kw=dict(headers={"X-Test-Subject":subject,"Cookie":"sid="+str(uid)})
        return self.client.get(path,**kw) if body is None else self.client.post(path,json=body,**kw)
    def pending(self):
        with self.ctx.db() as c:return {r[0] for r in c.execute("SELECT user_id FROM im_revocations")}
    def observation(self,uid):
        with self.ctx.db() as c:
            row=c.execute("SELECT subject,generation,eligible FROM im_console_observations WHERE user_id=?",(uid,)).fetchone()
            return tuple(row) if row else None
    def reconcile(self):
        for uid in sorted(self.pending()):self.assertTrue(im.reconcile_one(self.ctx,uid))
    def ready(self):
        im.scan_console(self.ctx)
        self.assertEqual(self.pending(),{1,2,3,4})
        self.reconcile()
        self.assertEqual(self.pending(),set())
        self.assertEqual(self.grants,set())
        self.assertEqual(self.pending_messages,set())
        self.assertEqual(self.request(2).json(),{"contacts":[]})
        self.assertEqual(self.request(1,"/api/im/admin/grant",dict(GRANT,expected_revision=self.revision)).status_code,200)
        self.assertEqual(self.request(2,"/api/im/send",SEND).status_code,202)
    def test_initial_activation_denies_and_queues_all_including_unbound(self):
        self.assertEqual(self.request(2).status_code,409)
        self.assertEqual(self.pending(),{1,2,3,4})
        self.assertEqual(self.calls,[])
        self.assertEqual(self.observation(2),(AGENT,0,1))
        im.scan_console(self.ctx)
        self.reconcile()
        self.assertEqual(self.grants,set())
        self.assertEqual(self.pending_messages,set())
        self.assertEqual(self.observation(4),("",None,0))
        self.assertEqual(self.request(1,"/api/im/admin/grant",dict(GRANT,user_id=4,expected_revision=self.revision)).status_code,403)
    def test_disable_enable_between_polls_persists_queue_and_stale_grant_fails(self):
        self.ready()
        old=self.revision
        self.contract.states[AGENT]=(1,True,True)
        self.assertEqual(self.request(2,"/api/im/send",SEND).status_code,409)
        self.assertEqual(self.pending(),{2})
        self.assertEqual(self.observation(2),(AGENT,1,1))
        self.assertEqual(self.request(1,"/api/im/admin/grant",dict(GRANT,expected_revision=old)).status_code,409)
        self.reconcile()
        self.assertNotIn(2,self.grants)
        self.assertNotIn(2,self.pending_messages)
        self.assertEqual(self.request(2,"/api/im/send",SEND).status_code,403)
        self.assertEqual(self.request(1,"/api/im/admin/grant",dict(GRANT,expected_revision=old)).status_code,409)
        self.assertEqual(self.request(1,"/api/im/admin/grant",dict(GRANT,expected_revision=self.revision)).status_code,200)
    def test_acl_loss_observed_by_background_and_no_regrant_while_ineligible(self):
        self.ready()
        self.grants.add(3)
        self.contract.states[AGENT]=(1,True,False)
        im.scan_console(self.ctx)
        self.assertEqual(self.pending(),{2})
        self.reconcile()
        self.assertEqual(self.grants,{3})
        self.assertEqual(self.request(2).status_code,403)
        self.assertEqual(self.request(1,"/api/im/admin/grant",dict(GRANT,expected_revision=self.revision)).status_code,403)
        im.scan_console(self.ctx)
        self.assertEqual(self.pending(),set())
        self.contract.states[AGENT]=(1,True,True)
        self.assertEqual(self.request(2).status_code,409)
        self.reconcile()
        self.assertEqual(self.request(2).json(),{"contacts":[]})
    def test_owner_grant_detects_target_revocation_without_target_request(self):
        self.ready()
        before=len(self.calls)
        self.contract.states[AGENT]=(1,False,False)
        self.assertEqual(self.request(1,"/api/im/admin/grant",dict(GRANT,expected_revision=self.revision)).status_code,403)
        self.assertEqual(self.pending(),{2})
        self.assertEqual(self.observation(2),(AGENT,1,0))
        self.assertEqual(len(self.calls),before)
        self.contract.states[OWNER]=(1,False,False)
        self.assertEqual(self.request(1,"/api/im/admin/contacts").status_code,403)
        self.assertEqual(self.pending(),{1,2})
        self.assertEqual(len(self.calls),before)
        self.reconcile()
        self.assertEqual(self.grants,set())
        self.assertEqual(self.pending_messages,set())
    def test_outage_and_recovery_no_cached_authorization(self):
        self.ready()
        self.contract.status=503
        count=len(self.calls)
        for path,body in (("/api/im/contacts",None),("/api/im/send",SEND),("/api/im/history",{k:v for k,v in SEND.items() if k!="body"})):
            self.assertEqual(self.request(2,path,body).status_code,503)
        self.assertEqual(self.request(1,"/api/im/admin/grant",dict(GRANT,expected_revision=self.revision)).status_code,503)
        self.assertEqual(self.request(1,"/api/im/admin/contacts").status_code,503)
        self.assertEqual(len(self.calls),count)
        self.contract.status=200
        self.contract.states[AGENT]=(1,False,False)
        self.assertEqual(self.request(2).status_code,403)
        self.bridge_down=True
        self.reconcile()
        self.assertEqual(self.pending(),{2})
        im.scan_console(self.ctx)
        self.assertEqual(self.pending(),{2})
        self.bridge_down=False
        self.reconcile()
        self.assertEqual(self.pending(),set())
        self.assertNotIn(2,self.grants)
    def test_remap_and_unbind_queued_even_if_console_unreachable(self):
        self.ready()
        self.contract.status=503
        del self.ctx.SSO_BINDINGS[AGENT]
        self.ctx.SSO_BINDINGS[NEW]=2
        del self.ctx.SSO_BINDINGS[OTHER]
        im.scan_console(self.ctx)
        self.assertEqual(self.pending(),{2,3})
        self.assertEqual(self.observation(2),(NEW,None,0))
        self.assertEqual(self.observation(3),("",None,0))
        self.reconcile()
        self.contract.status=200
        self.assertEqual(self.request(2,subject=NEW).status_code,401) # old bound session
        with self.ctx.db() as c:c.execute("UPDATE sso_sessions SET subject=? WHERE token=?",(NEW,self.ctx.digest("2")))
        self.assertEqual(self.request(2,subject=NEW).status_code,409)
        self.reconcile()
        self.assertEqual(self.request(2,subject=NEW).json(),{"contacts":[]})
    def test_generation_rollback_unknown_and_local_disable_fail_closed(self):
        self.ready()
        self.contract.states[AGENT]=(5,True,True)
        im.scan_console(self.ctx);self.reconcile()
        self.contract.states[AGENT]=(4,True,True)
        self.assertEqual(self.request(2).status_code,409)
        self.reconcile()
        del self.contract.states[AGENT]
        self.assertEqual(self.request(2).status_code,403)
        self.assertEqual(self.observation(2),(AGENT,None,0))
        self.reconcile()
        self.assertEqual(self.request(2).status_code,403)
        self.assertEqual(self.pending(),set())
        self.contract.states[AGENT]=(4,True,True)
        with self.ctx.db() as c:c.execute("UPDATE users SET active=0 WHERE id=2")
        im.scan_console(self.ctx)
        self.assertEqual(self.pending(),{2})
        self.assertEqual(self.observation(2),(AGENT,4,0))
    def test_disabled_bridge_retains_revocation_and_enforcement_survives_removed_env(self):
        self.ready()
        self.contract.states[AGENT]=(1,True,True)
        with patch.dict(os.environ,{"BRIDGE_IM_ENABLED":"false"}):
            im.scan_console(self.ctx)
            self.assertFalse(im.reconcile_one(self.ctx,2))
        self.assertEqual(self.pending(),{2})
        self.reconcile()
        with patch.dict(os.environ,{"SKYSKI_EMAIL_REVOCATION_KEY":"","SKYSKI_CONSOLE_REVOCATION_PORT":""}):
            self.assertEqual(self.request(2).status_code,503)
            self.assertEqual(self.request(1,"/api/im/admin/contacts").status_code,503)
            self.ctx.MFA_MODE="local"
            with self.ctx.db() as c:
                c.execute("BEGIN IMMEDIATE")
                with self.assertRaises(HTTPException):im.sync_console(self.ctx,c,[2])
    def test_legacy_config_never_calls_console_or_initializes_revocation(self):
        with patch.dict(os.environ,{"SKYSKI_EMAIL_REVOCATION_KEY":"","SKYSKI_CONSOLE_REVOCATION_PORT":""}):
            im.scan_console(self.ctx)
            self.assertEqual(self.request(2).status_code,200)
            self.assertEqual(self.pending(),set())
            self.assertEqual(self.contract.requests,[])
            self.assertIsNone(self.observation(2))
    def test_strict_transport_and_no_redirect_or_key_reuse(self):
        # Strict scope and exact response list, no duplicate or forged fields.
        self.assertEqual(im.console_states(self.ctx,[AGENT]),{AGENT:(0,True)})
        original=dict(subject=AGENT,generation=0,active=True,allowed=True)
        bad=[
            {"states":[]},{"states":[dict(original,subject=OTHER)]},
            {"states":[dict(original,generation=True)]},{"states":[dict(original,generation=-1)]},
            {"states":[dict(original,generation=2**63)]},{"states":[dict(original,generation=None)]},
            {"states":[dict(original,active=False)]},{"states":[dict(original,allowed=1)]},
            {"states":[dict(original,extra=1)]},{"states":[original],"extra":1},
        ]
        for reply in [json.dumps(x).encode() for x in bad]+[b'{"states":[],"states":[]}',b'x'*65537]:
            self.contract.reply=reply
            with self.assertRaises(HTTPException) as e:im.console_states(self.ctx,[AGENT])
            self.assertEqual(e.exception.status_code,503)
        self.contract.status=302
        before=len(self.contract.requests)
        with self.assertRaises(HTTPException):im.console_states(self.ctx,[AGENT])
        self.assertEqual(len(self.contract.requests),before+1)
        for env in ({"SKYSKI_EMAIL_GATEWAY_KEY":KEY},{"BRIDGE_IM_GATEWAY_KEY":KEY},
                    {"SKYSKI_CONSOLE_REVOCATION_PORT":"https://public.example.invalid"},
                    {"SKYSKI_EMAIL_REVOCATION_KEY":""}):
            with patch.dict(os.environ,env):
                with self.assertRaises(HTTPException):im.console_configuration(self.ctx)

if __name__=="__main__":unittest.main()
