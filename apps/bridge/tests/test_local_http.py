"""Prove the worker cap fails closed and capacity becomes available again."""
from concurrent.futures import ThreadPoolExecutor
import http.client
from http.server import BaseHTTPRequestHandler
import threading
import time
import unittest
from local_http import LocalHTTPServer


class LocalHTTPTests(unittest.TestCase):
    def test_worker_cap_and_recovery(self):
        lock=threading.Lock()
        release=threading.Event()
        ready=threading.Event()
        active=0
        peak=0
        class TinyServer(LocalHTTPServer):
            max_workers=2
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_GET(self):
                nonlocal active,peak
                with lock:
                    active+=1
                    peak=max(peak,active)
                    if active==2:ready.set()
                try:
                    assert release.wait(20)
                    self.send_response(200)
                    self.send_header("Content-Length","0")
                    self.end_headers()
                finally:
                    with lock:active-=1
        with TinyServer(("127.0.0.1",0),Handler) as server:
            runner=threading.Thread(target=server.serve_forever,daemon=True)
            runner.start()
            def request():
                conn=http.client.HTTPConnection("127.0.0.1",server.server_port,timeout=10)
                try:
                    conn.request("GET","/")
                    r=conn.getresponse();r.read();return r.status
                finally:conn.close()
            try:
                with ThreadPoolExecutor(max_workers=3) as pool:
                    first=pool.submit(request);second=pool.submit(request)
                    try:
                        self.assertTrue(ready.wait(10))
                        for _ in range(3):
                            self.assertEqual(pool.submit(request).result(timeout=5),503)
                        self.assertEqual(peak,2)
                    finally:release.set()
                    self.assertEqual([first.result(),second.result()],[200,200])
                # Handler slots must be available again after responses finish.
                deadline=time.monotonic()+2
                while (status:=request())==503 and time.monotonic()<deadline:
                    time.sleep(.01)
                self.assertEqual(status,200)
            finally:
                release.set();server.shutdown();runner.join(5)
        self.assertFalse(runner.is_alive())

    def test_no_non_loopback_bind(self):
        with self.assertRaises(ValueError):
            LocalHTTPServer(("0.0.0.0",0),BaseHTTPRequestHandler)


if __name__ == "__main__":
    unittest.main()
