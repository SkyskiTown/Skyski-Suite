"""Bounded loopback-only HTTP server shared by Bridge API and owner UI."""
from http.server import ThreadingHTTPServer
import socket
import threading
import time


class LocalHTTPServer(ThreadingHTTPServer):
    # The stdlib default listen backlog of 5 can reset connections during
    # modest parallel bursts. Cap simultaneously running handlers as well.
    request_queue_size = 128
    max_workers = 64

    def __init__(self, address, handler):
        if address[0] != "127.0.0.1":
            raise ValueError("Bridge HTTP services must remain on IPv4 loopback")
        self._slots = threading.BoundedSemaphore(self.max_workers)
        super().__init__(address, handler)

    def process_request(self, request, client_address):
        if not self._slots.acquire(blocking=False):
            # Fail closed without creating an unbounded number of threads.
            try:
                request.settimeout(.25)
                request.sendall(
                    b"HTTP/1.1 503 Service Unavailable\r\n"
                    b"Connection: close\r\nContent-Length: 0\r\n"
                    b"Cache-Control: no-store\r\nRetry-After: 1\r\n\r\n"
                )
                # Half-close after the reply and consume a bounded amount of
                # pending input. Closing a socket with unread request bytes
                # can abort the connection (notably on Windows) before the
                # client receives the 503. Never create a worker to drain it.
                request.shutdown(socket.SHUT_WR)
                remaining = 64 * 1024
                deadline = time.monotonic() + .25
                while remaining:
                    duration = deadline - time.monotonic()
                    if duration <= 0:
                        break
                    request.settimeout(duration)
                    chunk = request.recv(min(4096, remaining))
                    if not chunk:
                        break
                    remaining -= len(chunk)
            except OSError:
                pass
            finally:
                self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()
