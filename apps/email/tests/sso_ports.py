"""Loopback socket ownership for the real SSO test harness."""
import socket
import threading
import time

import uvicorn


def reserve_listener():
    """The caller owns the bound socket until a service takes it over."""
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        listener.bind(("127.0.0.1", 0))
        return listener
    except BaseException:
        listener.close()
        raise


def start(app, listener):
    # Uvicorn consumes the existing bound port; there is no close/rebind gap.
    server = uvicorn.Server(uvicorn.Config(
        app, host="127.0.0.1", port=listener.getsockname()[1],
        log_level="error", access_log=False,
    ))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()
    for _ in range(200):
        if server.started:
            return server, thread
        if not thread.is_alive():
            break
        time.sleep(.05)
    server.should_exit = True
    thread.join(timeout=8)
    raise RuntimeError("Actual application server failed to start")
