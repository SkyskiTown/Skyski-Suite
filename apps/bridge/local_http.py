"""Bounded loopback-only HTTP server shared by Bridge API and owner UI."""
from http.server import ThreadingHTTPServer
import threading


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
