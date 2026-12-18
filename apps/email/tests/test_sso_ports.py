"""Regression: never release the application listener before startup."""
import socket
import unittest
import urllib.request

from sso_ports import reserve_listener, start


async def app(scope, receive, send):
    if scope["type"] == "lifespan":
        while True:
            event = await receive()
            if event["type"] == "lifespan.startup":
                await send({"type": "lifespan.startup.complete"})
            elif event["type"] == "lifespan.shutdown":
                await send({"type": "lifespan.shutdown.complete"})
                return
    elif scope["type"] == "http":
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": scope["path"].encode()})


class PortTests(unittest.TestCase):
    def test_concurrent_reservation_and_real_servers(self):
        with (reserve_listener() as first, reserve_listener() as second,
              reserve_listener() as future_nginx):
            ports = [s.getsockname()[1] for s in (first, second, future_nginx)]
            self.assertEqual(len(set(ports)), 3)
            # A second ordinary bind must fail while each reservation is held.
            for port in ports:
                with socket.socket() as contender:
                    with self.assertRaises(OSError):
                        contender.bind(("127.0.0.1", port))
            servers = []
            try:
                servers.append(start(app, first))
                servers.append(start(app, second))
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                for port in ports[:2]:
                    with opener.open(f"http://127.0.0.1:{port}/ready", timeout=3) as res:
                        self.assertEqual(res.status, 200)
                        self.assertEqual(res.read(), b"/ready")
                # The external proxy's reservation must survive both startups.
                with socket.socket() as contender:
                    with self.assertRaises(OSError):
                        contender.bind(("127.0.0.1", ports[2]))
                future_nginx.close()
                with socket.socket() as proxy:
                    proxy.bind(("127.0.0.1", ports[2]))
            finally:
                for server, thread in servers:
                    server.should_exit = True
                    thread.join(timeout=8)
                    self.assertFalse(thread.is_alive())
