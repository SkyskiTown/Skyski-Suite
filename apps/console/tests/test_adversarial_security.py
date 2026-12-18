"""Isolated application-level negative tests; no real accounts or external traffic."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import random
import tempfile
import unittest
from fastapi.testclient import TestClient
from console import Store, create_app, CHALLENGE, CENTRAL, STATE, SERVICE

C = "https://console.suite.example"
E = "https://email.suite.example"
KEY = "synthetic-proxy-credential-012345678901234567890"
PW = "synthetic-local-password-12345"


class ConsoleAdversarial(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Store(Path(temp.name), "suite.example", KEY)
        _, self.codes = self.store.provision("member", PW)
        self.store.provision("other", PW)
        with self.store.db() as db:
            db.execute("INSERT INTO services VALUES('email.suite.example','Email','test',1,0)")
            db.execute("INSERT INTO grants SELECT id,'email.suite.example' FROM users WHERE name='member'")
        self.app = create_app(self.store)

    def client(self, ip="192.0.2.1", app=None):
        return TestClient(app or self.app, base_url=C, follow_redirects=False,
                          headers={"X-Skyski-Proxy-Key": KEY, "X-Skyski-Client": ip,
                                   "Origin": C, "X-Skyski-Request": "1"})

    def post(self, client, path, value):
        return client.post(path, json=value)

    def test_malformed_json_and_validation_redaction(self):
        bad = [
            b"{", b"[" * 1500 + b"0" + b"]" * 1500, b'{"name":"member","password":"\\ud800"}',
            b'{"name":NaN,"password":"invalid"}', b'{"name":1e9999,"password":"invalid"}',
            b'{"name":"member","name":"other","password":"invalid"}',
            b'{"name":"member","password":"\xff"}', b'{"name":"member","password":"invalid"} trailing',
            b"[" + b"0," * 17000 + b"0]",
        ]
        rng = random.Random(20261218)
        # The prefix guarantees a malformed object while the seeded suffix
        # varies arbitrary byte sequences and Unicode decoder failure paths.
        bad.extend(b'{"invalid":' + bytes(rng.randrange(256) for _ in range(64)) + b"\xff" for _ in range(100))
        with self.client() as c:
            for i, raw in enumerate(bad):
                with self.subTest(case=i):
                    r = c.post("/api/login", content=raw, headers={"Content-Type":"application/json"})
                    self.assertEqual(r.status_code, 400)
                    self.assertNotIn("set-cookie", r.headers)
            self.assertEqual(c.post("/api/login", content=b" " * 65537,
                                    headers={"Content-Type":"application/json"}).status_code, 413)
            invalid = self.post(c, "/api/login", {"name":"member","password":"private-synthetic-value"*100})
            self.assertEqual(invalid.status_code, 422)
            self.assertNotIn("private-synthetic-value", invalid.text)
            self.assertEqual(c.get("/api/me").status_code, 401)
            self.assertEqual(self.post(c, "/api/login", {"name":"member","password":PW}).status_code, 200)
            self.assertNotIn(CENTRAL, c.cookies)

    def test_ambiguous_security_headers_are_denied(self):
        with self.client() as c:
            for name,values in (
                ("X-Skyski-Proxy-Key",[KEY,"wrong"]),
                ("X-Skyski-Client",["192.0.2.1","192.0.2.2"]),
                ("Origin",[C,"https://other.suite.example"]),
                ("X-Skyski-Request",["1","0"]),
                ("Host",["console.suite.example","email.suite.example"]),
            ):
                with self.subTest(name=name):
                    r=c.post("/api/login",json={"name":"member","password":PW},headers=[(name,v) for v in values])
                    self.assertEqual(r.status_code,403)
                    self.assertNotIn("set-cookie",r.headers)

    def test_concurrent_account_limit_and_restart(self):
        def attempt(i):
            with self.client(f"192.0.2.{i%200+1}") as c:
                return self.post(c, "/api/login", {"name":"member","password":"wrong-synthetic"}).status_code
        with ThreadPoolExecutor(max_workers=16) as pool:
            results = list(pool.map(attempt, range(64)))
        self.assertEqual(results.count(401), 8)
        self.assertEqual(results.count(429), 56)
        restarted = create_app(Store(self.store.path, self.store.domain, KEY))
        with self.client("198.51.100.10",restarted) as c:
            self.assertEqual(self.post(c,"/api/login",{"name":"member","password":PW}).status_code,429)
            self.assertEqual(self.post(c,"/api/login",{"name":"other","password":PW}).status_code,200)
        with self.store.db() as db:
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0],"ok")
            self.assertEqual(db.execute("SELECT count(*) FROM sessions").fetchone()[0],0)
        print("Console: 64 concurrent local login attempts, exactly 8 admitted to password verification")

    def test_concurrent_mfa_and_service_ticket_single_use(self):
        with self.client() as c:
            self.assertEqual(self.post(c,"/api/login",{"name":"member","password":PW}).status_code,200)
            challenge=c.cookies.get(CHALLENGE)
        def verify(_):
            with self.client() as c:
                r=c.post("/api/verify",json={"code":self.codes[0]},headers={"Cookie":CHALLENGE+"="+challenge})
                return r.status_code, r.cookies.get(CENTRAL)
        with ThreadPoolExecutor(max_workers=12) as pool:
            results=list(pool.map(verify,range(24)))
        accepted=[cookie for status,cookie in results if status==200]
        self.assertEqual(len(accepted),1)
        self.assertTrue(all(status in (200,401,429) for status,_ in results))
        with self.client() as c:
            c.cookies.set(CENTRAL,accepted[0],domain="console.suite.example",path="/")
            entry=c.get(E+"/_skyski/start")
            self.assertEqual(entry.status_code,303)
            state=c.cookies.get(STATE)
            entered=c.get(entry.headers["location"])
            self.assertEqual(entered.status_code,303)
            callback=entered.headers["location"]
        def consume(_):
            with self.client() as c:
                r=c.get(callback,headers={"Cookie":STATE+"="+state})
                return r.status_code,r.cookies.get(SERVICE)
        with ThreadPoolExecutor(max_workers=12) as pool:
            results=list(pool.map(consume,range(24)))
        self.assertEqual(sum(status==303 for status,_ in results),1)
        self.assertTrue(all(status in (303,400,403) for status,_ in results))
        with self.store.db() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM sessions").fetchone()[0],1)
            self.assertEqual(db.execute("SELECT count(*) FROM service_sessions").fetchone()[0],1)
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0],"ok")
        print("Console: 24 parallel MFA and 24 callback submissions; each credential consumed once")


if __name__ == "__main__":
    unittest.main()
