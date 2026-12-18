"""Private lifecycle contract; no public service or actual email is contacted."""
import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from console import Store,create_app,main
from deploy.render_nginx import render

PROXY="console-proxy-test-key-"+"a"*32
REVOKE="email-revocation-test-key-"+"b"*32
PW="test-owner-password-12345"
DOMAIN="skyski.test"
C="https://console."+DOMAIN
HOST="email."+DOMAIN
PATH="/internal/email/revocation-state"
HEADERS={"Host":HOST,"X-Skyski-Email-Revocation-Key":REVOKE}


class EmailRevocationTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)
        env=patch.dict(os.environ,{"SKYSKI_EMAIL_REVOCATION_KEY":REVOKE,
            "SKYSKI_MCSM_GATEWAY_KEY":"","SKYSKI_MCSM_GATEWAY_HOST":"",
            "SKYSKI_EMAIL_GATEWAY_KEY":"","SKYSKI_FOXEL_GATEWAY_KEY":"",
            "CONSOLE_OIDC_CLIENTS":""})
        env.start();self.addCleanup(env.stop)
        self.store=Store(self.path,DOMAIN,PROXY)
        _,self.codes=self.store.provision("admin",PW,"admin")
        self.store.provision("member",PW)
        self.store.provision("other",PW)
        with self.store.db() as c:
            c.execute("INSERT INTO services VALUES(?,?,?,1,0)",(HOST,"Email","test"))
            c.execute("INSERT INTO services VALUES(?,?,?,1,1)",("nas."+DOMAIN,"NAS","test"))
            c.execute("INSERT INTO grants SELECT id,? FROM users WHERE role='member'",(HOST,))
            c.execute("INSERT INTO grants SELECT id,? FROM users WHERE name='member'",("nas."+DOMAIN,))
            self.users={r["name"]:(r["id"],r["subject"]) for r in c.execute(
                "SELECT u.id,u.name,i.subject FROM users u JOIN user_subjects i ON i.uid=u.id")}
        self.app=create_app(self.store)
        self.machine=TestClient(self.app,base_url="http://127.0.0.1",headers=HEADERS)
        self.addCleanup(self.machine.close)
        self.owner=TestClient(self.app,base_url=C,headers={"X-Skyski-Proxy-Key":PROXY,"X-Skyski-Client":"192.0.2.2"})
        self.addCleanup(self.owner.close)

    def read(self,*names,client=None):
        subject_list=[self.users[name][1] for name in names]
        r=(client or self.machine).post(PATH,json={"subjects":subject_list})
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.headers["Cache-Control"],"no-store")
        states=r.json()["states"]
        self.assertEqual([s["subject"] for s in states],subject_list)
        return {name:s for name,s in zip(names,states)}

    def post(self,path,body):
        r=self.owner.post(path,json=body,headers={"Origin":C,"X-Skyski-Request":"1"})
        self.assertEqual(r.status_code,200,r.text)
        return r

    def login(self):
        self.post("/api/login",{"name":"admin","password":PW})
        self.post("/api/verify",{"code":self.codes[0]})

    def action(self,action):
        self.post("/api/admin/users/"+str(self.users["member"][0])+"/action",
                  {"action":action,"owner_password":PW})

    def test_web_and_cli_disable_survive_reenable_and_restart(self):
        before=self.read("member","other")
        self.assertTrue(before["member"]["allowed"])
        self.login()
        self.action("disable")
        disabled=self.read("member")["member"]
        self.assertFalse(disabled["active"])
        self.assertFalse(disabled["allowed"])
        self.assertGreater(disabled["generation"],before["member"]["generation"])
        self.action("enable")
        enabled=self.read("member","other")
        self.assertTrue(enabled["member"]["allowed"])
        self.assertEqual(enabled["member"]["generation"],disabled["generation"])
        self.assertEqual(enabled["other"],before["other"])
        # Explicit session revoke does not revoke an IM grant.
        self.action("revoke")
        self.assertEqual(self.read("member")["member"],enabled["member"])
        # Use the actual CLI paths, with no polling between disable and enable.
        with patch.dict(os.environ,{"CONSOLE_DATA_DIR":str(self.path),"CONSOLE_DOMAIN":DOMAIN,"CONSOLE_PROXY_KEY":PROXY}):
            with contextlib.redirect_stdout(io.StringIO()):
                for state in ("disable","enable"):
                    with patch.object(sys,"argv",["console.py","user-state","member",state]):main()
        restarted=Store(self.path,DOMAIN,PROXY)
        with TestClient(create_app(restarted),headers=HEADERS) as reopened:
            later=self.read("member",client=reopened)["member"]
        self.assertTrue(later["allowed"])
        self.assertGreater(later["generation"],enabled["member"]["generation"])
        self.action("delete")
        deleted=self.read("member","other")
        self.assertFalse(deleted["member"]["active"])
        self.assertFalse(deleted["member"]["allowed"])
        self.assertGreater(deleted["member"]["generation"],later["generation"])
        self.assertEqual(deleted["other"],before["other"])

    def test_email_service_and_acl_loss_are_durable_and_scoped(self):
        self.login()
        before=self.read("member","other","admin")
        uid=self.users["member"][0]
        self.post(f"/api/admin/access/{uid}/nas.{DOMAIN}",{"allowed":False})
        self.assertEqual(self.read("member","other","admin"),before)
        self.post(f"/api/admin/access/{uid}/{HOST}",{"allowed":False})
        self.assertFalse(self.read("member")["member"]["allowed"])
        self.post(f"/api/admin/access/{uid}/{HOST}",{"allowed":True})
        restored=self.read("member","other","admin")
        self.assertTrue(restored["member"]["allowed"])
        self.assertGreater(restored["member"]["generation"],before["member"]["generation"])
        self.assertEqual(restored["other"],before["other"])
        self.assertEqual(restored["admin"],before["admin"])
        for active in (False,True):
            self.post("/api/admin/services",{"host":HOST,"title":"Email","active":active})
        after=self.read("member","other","admin")
        for name in after:
            self.assertTrue(after[name]["allowed"])
            self.assertGreater(after[name]["generation"],restored[name]["generation"])
        self.post(f"/api/admin/services/{HOST}/delete",{})
        self.post("/api/admin/services/create",{"host":HOST,"title":"Email"})
        self.post(f"/api/admin/access/{uid}/{HOST}",{"allowed":True})
        latest=self.read("member","other","admin")
        self.assertTrue(latest["member"]["allowed"])
        self.assertFalse(latest["other"]["allowed"])
        for name in after:self.assertGreater(latest[name]["generation"],after[name]["generation"])

    def test_auth_scope_invalid_payload_and_unknown_subject(self):
        subjects=[self.users["member"][1]]
        payload={"subjects":subjects}
        with TestClient(self.app,base_url="http://127.0.0.1") as noauth:
            for headers in ({"Host":HOST},{"Host":HOST,"X-Skyski-Proxy-Key":PROXY},
                            {**HEADERS,"Host":"nas."+DOMAIN},
                            {**HEADERS,"Origin":C},{**HEADERS,"Cookie":"session=bad"},
                            [("Host",HOST),("X-Skyski-Email-Revocation-Key",REVOKE),
                             ("X-Skyski-Email-Revocation-Key",REVOKE)]):
                self.assertEqual(noauth.post(PATH,json=payload,headers=headers).status_code,403)
        self.assertEqual(self.machine.get(PATH).status_code,403)
        for bad in ({"subjects":[]},{"subjects":[123]},{"subjects":["bad"]},
                    {"subjects":subjects*2},{"subjects":subjects*129},
                    dict(payload,other="forged")):
            self.assertIn(self.machine.post(PATH,json=bad).status_code,(400,422))
        unknown="z"*43
        r=self.machine.post(PATH,json={"subjects":[unknown,subjects[0]]})
        self.assertEqual(r.status_code,200)
        self.assertEqual(r.json()["states"][0],{"subject":unknown,"generation":None,"active":False,"allowed":False})
        self.assertEqual(set(r.json()["states"][1]),{"subject","generation","active","allowed"})
        with patch.dict(os.environ,{"SKYSKI_EMAIL_REVOCATION_KEY":""}):
            with TestClient(create_app(self.store),headers=HEADERS) as disabled:
                self.assertEqual(disabled.post(PATH,json=payload).status_code,403)
        for invalid in ("short",PROXY):
            with patch.dict(os.environ,{"SKYSKI_EMAIL_REVOCATION_KEY":invalid}):
                with self.assertRaises(ValueError):create_app(self.store)
        with patch.dict(os.environ,{"SKYSKI_EMAIL_GATEWAY_KEY":REVOKE}):
            with self.assertRaises(ValueError):create_app(self.store)
        config=render(DOMAIN,PROXY,"/tls.crt","/tls.key",{HOST:"127.0.0.1:8080"})
        self.assertIn("location /internal/ { return 404; }",config)
        self.assertIn("location = "+PATH+" { return 404; }",config)
        self.assertNotIn(REVOKE,config)

    def test_failed_transaction_does_not_increment_epoch(self):
        before=self.read("member")["member"]
        with self.assertRaises(RuntimeError):
            with self.store.db() as c:
                c.execute("UPDATE users SET active=0 WHERE id=?",(self.users["member"][0],))
                raise RuntimeError("rollback")
        self.assertEqual(self.read("member")["member"],before)

    def test_migrate_existing_accounts_and_acl_without_resetting_state(self):
        # Simulate the pre-feature schema, preserving all real account/ACL rows.
        with self.store.db() as c:
            for row in c.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE 'email_revocation_%'").fetchall():
                c.execute("DROP TRIGGER "+row["name"])
            c.execute("DROP TABLE email_revocation_epochs")
        migrated=Store(self.path,DOMAIN,PROXY)
        with TestClient(create_app(migrated),headers=HEADERS) as client:
            states=self.read("member","other","admin",client=client)
            self.assertTrue(all(s["active"] and s["allowed"] and s["generation"]==0 for s in states.values()))
            with migrated.db() as c:
                c.execute("UPDATE users SET active=0 WHERE id=?",(self.users["member"][0],))
                c.execute("UPDATE users SET active=1 WHERE id=?",(self.users["member"][0],))
            self.assertEqual(self.read("member",client=client)["member"]["generation"],1)
