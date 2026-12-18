"""Actual app authentication boundaries using a fresh temporary database."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os
import random
import tempfile
import unittest
from unittest.mock import patch
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

_import_dir = tempfile.TemporaryDirectory()
os.environ.setdefault("DATA_DIR", _import_dir.name)
import app as a
import account_security as security

PW = "test-only-password-12345"
PUBLIC = "http://localhost:8080"


class EmailAdversarial(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patches = patch.multiple(a,DATA=Path(tmp.name),FERNET=Fernet(Fernet.generate_key()),
                                 MFA_MODE="local",PUBLIC=PUBLIC,SECURE=False)
        patches.start()
        self.addCleanup(patches.stop)
        a.init()
        with a.db() as db:
            a.add_user(db,"audit-member",PW,"agent")
            a.add_user(db,"audit-other",PW,"agent")

    def client(self,ip="192.0.2.1"):
        # Don't enter lifespan repeatedly; each request still hits the actual app.
        return TestClient(a.app,base_url=PUBLIC,headers={"X-Inbox-Request":"1"},client=(ip,5000))

    def login(self,c,name="audit-member",password=PW):
        return c.post("/api/login",json={"name":name,"password":password})

    def test_malformed_json_and_request_size(self):
        bad=[b"{",b"["*1500+b"0"+b"]"*1500,b'{"name":"audit-member","password":"\\ud800"}',
             b'{"name":"audit-member","password":NaN}',b'{"name":"audit-member","password":1e9999}',
             b'{"name":"audit-member","name":"audit-other","password":"wrong"}',
             b'{"name":"audit-member","password":"\xff"}']
        rng=random.Random(20261218)
        bad.extend(b'{"invalid":'+bytes(rng.randrange(256) for _ in range(64))+b"\xff" for _ in range(100))
        c=self.client()
        self.addCleanup(c.close)
        for i,raw in enumerate(bad):
            with self.subTest(case=i):
                r=c.post("/api/login",content=raw,headers={"Content-Type":"application/json"})
                self.assertEqual(r.status_code,400)
                self.assertNotIn("set-cookie",r.headers)
        oversized=c.post("/api/login",content=b" "*16385,headers={"Content-Type":"application/json"})
        self.assertEqual(oversized.status_code,413)
        response=self.login(c,password="test-private-payload"*100)
        self.assertEqual(response.status_code,422)
        self.assertNotIn("test-private-payload",response.text)
        self.assertEqual(c.get("/api/me").status_code,401)
        self.assertEqual(self.login(c).status_code,200)
        self.assertEqual(c.get("/api/me").json()["name"],"audit-member")

    def test_ambiguous_security_headers_are_denied(self):
        c=self.client()
        self.addCleanup(c.close)
        for name,values in (
            ("Origin",[PUBLIC,"https://other.example.invalid"]),
            ("X-Inbox-Request",["1","0"]),
        ):
            with self.subTest(name=name):
                r=c.post("/api/login",json={"name":"audit-member","password":PW},headers=[(name,v) for v in values])
                self.assertEqual(r.status_code,403)
                self.assertNotIn("set-cookie",r.headers)

    def test_concurrent_account_throttle_and_mfa_single_use(self):
        def attempt(i):
            c=self.client(f"192.0.2.{i+1}")
            try:return self.login(c,password="wrong-synthetic").status_code
            finally:c.close()
        with ThreadPoolExecutor(max_workers=16) as pool:
            results=list(pool.map(attempt,range(64)))
        self.assertEqual(results.count(401),10)
        self.assertEqual(results.count(429),54)
        c=self.client("198.51.100.1")
        self.addCleanup(c.close)
        self.assertEqual(self.login(c).status_code,429)
        # A separate identity remains unaffected. Seed an authentic recovery
        # credential in the isolated database, then exercise the HTTP verify route.
        with a.db() as db:
            uid=db.execute("SELECT id FROM users WHERE name='audit-other'").fetchone()[0]
            db.execute("UPDATE users SET totp_secret=? WHERE id=?",
                       (a.FERNET.encrypt(b"GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"),uid))
            code=security.new_codes(db,uid)[0]
        challenge=self.login(c,"audit-other").json()["challenge"]
        def verify(i):
            client=self.client(f"198.51.100.{i+10}")
            try:
                return client.post("/api/login/verify",json={"challenge":challenge,"code":code}).status_code
            finally:client.close()
        with ThreadPoolExecutor(max_workers=12) as pool:
            outcomes=list(pool.map(verify,range(24)))
        self.assertEqual(outcomes.count(200),1)
        self.assertTrue(all(status in (200,401,429) for status in outcomes))
        with a.db() as db:
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0],"ok")
            self.assertEqual(db.execute("SELECT count(*) FROM sessions").fetchone()[0],1)
        print("Email: 64 concurrent login attempts (10 admitted), 24 simultaneous recovery submissions (1 accepted)")


if __name__ == "__main__":
    unittest.main()
