"""Live loopback API negative tests and transaction races. No provider transports."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import http.client
import json
import random
import tempfile
import threading
import unittest
from bridge_core import Bridge, Endpoint
from bridge_api import API, server

ADMIN = "a" * 48
GATEWAY = "b" * 48
EP = {"platform":"escargot","address":"synthetic@example.invalid"}


class BridgeAdversarial(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.bridge = Bridge(Path(tmp.name)/"bridge.db")
        self.bridge.register(Endpoint(**EP),"test-room",True)
        self.bridge.grant("email:1",Endpoint(**EP),True)
        self.api = API(self.bridge,ADMIN,GATEWAY)
        self.httpd = server(self.api,0)
        self.thread = threading.Thread(target=self.httpd.serve_forever,daemon=True)
        self.thread.start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.thread.join,5)
        self.addCleanup(self.httpd.shutdown)

    def request(self,path,body,token=GATEWAY,raw=False):
        conn = http.client.HTTPConnection("127.0.0.1",self.httpd.server_port,timeout=15)
        try:
            payload = body if raw else json.dumps(body).encode("utf-8")
            headers = {"Content-Type":"application/json"}
            if token is not None:
                headers["Authorization"]="Bearer "+token
            conn.request("POST",path,payload,headers)
            resp = conn.getresponse()
            return resp.status,json.loads(resp.read())
        finally:
            conn.close()

    def test_malformed_json_real_http(self):
        inputs = [b"{",b"["*1500+b"0"+b"]"*1500,
                  b'{"actor":"email:1","actor":"email:2"}',
                  b'{"actor":"\\ud800"}',b'{"actor":NaN}',b'{"actor":1e9999}',
                  b'{"actor":"\xff"}',b'{"actor":"email:1"} garbage',
                  b"[" + b"0,"*17000+b"0]"]
        # The last oversized message is refused at HTTP framing (413).
        rng=random.Random(20261218)
        inputs += [b'{"actor":'+bytes(rng.randrange(256) for _ in range(48))+b"\xff" for _ in range(100)]
        for i,body in enumerate(inputs):
            with self.subTest(case=i):
                status,_=self.request("/v1/im/contacts",body,raw=True)
                self.assertEqual(status,413 if len(body)>32768 else 400)
        self.assertEqual(self.request("/v1/im/contacts",{"actor":"email:1"}),(200,{"contacts":[EP]}))
        with self.bridge.transaction() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM outbox").fetchone()[0],0)

    def test_concurrent_revocation_fences_pending_sends(self):
        # Start a bounded cohort of requests from authorized and unauthorized
        # actors while a revocation competes for the same SQLite transaction.
        def send(i):
            who="email:1" if i%2==0 else "email:2"
            return i,self.request("/v1/im/send",dict(EP,actor=who,body="synthetic-"+str(i)))[0]
        with ThreadPoolExecutor(max_workers=12) as pool:
            futures=[pool.submit(send,i) for i in range(96)]
            revoked=pool.submit(self.request,"/v1/admin/revoke-actor",{"actor":"email:1"},ADMIN)
            self.assertEqual(revoked.result()[0],200)
            results=[f.result() for f in futures]
        self.assertTrue(all(status==403 for i,status in results if i%2))
        self.assertTrue(all(status in (202,403) for i,status in results if not i%2))
        for _ in range(12):
            self.assertEqual(self.request("/v1/im/send",dict(EP,actor="email:1",body="after revocation"))[0],403)
        with self.bridge.transaction() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM grants WHERE actor='email:1'").fetchone()[0],0)
            self.assertEqual(db.execute("SELECT count(*) FROM outbox WHERE status='pending'").fetchone()[0],0)
            self.assertEqual(db.execute("SELECT count(*) FROM outbox WHERE actor='email:2'").fetchone()[0],0)
            self.assertEqual(db.execute("SELECT count(*) FROM outbox WHERE status='cancelled'").fetchone()[0],
                             sum(status==202 for _,status in results))
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0],"ok")
        print("Bridge: 96 concurrent send attempts, atomic revocation and no unauthorized queue entries")


if __name__ == "__main__":
    unittest.main()
