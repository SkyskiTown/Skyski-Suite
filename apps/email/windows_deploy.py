"""Single-process native deployment launcher; also testable on POSIX."""
import argparse
import asyncio
import contextlib
import getpass
import json
import os
from pathlib import Path
import secrets
import sys
import threading
import time
from urllib.parse import urlsplit
import webbrowser

ROOT = Path(__file__).resolve().parent
DATA = ROOT / 'data'
ENV = ROOT / '.env'
STATE = DATA / 'server-state.json'
STOP = DATA / 'server-stop.json'
KEYS = {'PUBLIC_URL', 'GMAIL_CLIENT_ID', 'GMAIL_CLIENT_SECRET',
        'OUTLOOK_CLIENT_ID', 'OUTLOOK_CLIENT_SECRET', 'SYNC_INTERVAL', 'SYNC_DAYS', 'REQUIRE_REVIEW', 'AI_MODE', 'AI_BASE_URL', 'AI_MODEL', 'AI_API_KEY', 'OFFICE_LAYOUT_ENABLED', 'SOFFICE_PATH',
        'WEB_PUSH_ENABLED', 'WEB_PUSH_CONTACT', 'INBOX_MFA_MODE', 'SKYSKI_EMAIL_GATEWAY_KEY', 'SKYSKI_SSO_BINDINGS',
        'BRIDGE_IM_ENABLED', 'BRIDGE_IM_PORT', 'BRIDGE_IM_GATEWAY_KEY', 'BRIDGE_IM_ADMIN_KEY',
        'SKYSKI_EMAIL_REVOCATION_KEY', 'SKYSKI_CONSOLE_REVOCATION_PORT'}


def load_config():
    if not ENV.is_file():
        raise ValueError('Missing .env. Run Install.cmd first.')
    values = {}
    for number, line in enumerate(ENV.read_text(encoding='utf-8-sig').splitlines(), 1):
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        key, sep, value = line.partition('=')
        key, value = key.strip(), value.strip()
        if not sep or key not in KEYS or key in values:
            raise ValueError(f'Invalid or duplicate setting on .env line {number}.')
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key] = value
    for key in KEYS:
        os.environ.pop(key, None)
    os.environ.update(values)
    public = values.get('PUBLIC_URL', 'http://localhost:8080').rstrip('/')
    u = urlsplit(public)
    if (u.scheme not in ('http', 'https') or not u.hostname or u.username or u.password
            or u.path or u.query or u.fragment):
        raise ValueError('PUBLIC_URL must be an HTTP(S) origin, without a path.')
    # A plain HTTP deployment is deliberately local only; HTTPS is handled by a proxy.
    if u.scheme == 'http' and u.hostname not in ('localhost', '127.0.0.1'):
        raise ValueError('Use localhost HTTP or an HTTPS reverse proxy for remote access.')
    port = (u.port or 80) if u.scheme == 'http' else 8080
    for key, default, minimum in [('SYNC_INTERVAL', '120', 30), ('SYNC_DAYS', '30', 1)]:
        if int(values.get(key, default)) < minimum:
            raise ValueError(f'{key} must be at least {minimum}.')
    os.environ['PUBLIC_URL'] = public
    os.environ['DATA_DIR'] = str(DATA)
    return public, port


class Busy(Exception):
    pass


@contextlib.contextmanager
def instance_lock():
    DATA.mkdir(parents=True, exist_ok=True)
    with (DATA / 'server.lock').open('a+b') as f:
        if f.seek(0, 2) == 0:
            f.write(b'0'); f.flush()
        f.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as e:
            raise Busy('Another instance is active.') from e
        try:
            yield
        finally:
            f.seek(0)
            if os.name == 'nt':
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)


def write_json(path, obj):
    tmp = path.with_name(path.name + '.' + secrets.token_hex(6) + '.tmp')
    try:
        tmp.write_text(json.dumps(obj), encoding='utf-8')
        # Windows readers/antivirus may briefly hold a handle without delete sharing.
        for attempt in range(20):
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                if attempt==19:raise
                time.sleep(.05)
    finally:
        tmp.unlink(missing_ok=True)


def read_json(path):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def running():
    try:
        with instance_lock():
            return False
    except Busy:
        return True


def setup(password_stdin=False):
    if not ENV.exists():
        # Do not overwrite credentials on reinstall.
        with ENV.open('x', encoding='utf-8') as f:
            f.write((ROOT / '.env.example').read_text(encoding='utf-8'))
    load_config()
    with instance_lock():
        import app
        app.init()
        with app.db() as c:
            if c.execute("SELECT 1 FROM users WHERE role='admin' AND active=1").fetchone():
                print('Existing administrator retained.'); return
        name = input('Administrator username [admin]: ').strip() or 'admin'
        if password_stdin:
            if sys.stdin.isatty():
                raise ValueError('--password-stdin requires redirected input.')
            first, second = sys.stdin.readline(), sys.stdin.readline()
            if not first or not second:
                raise ValueError('Missing password or confirmation in redirected input.')
            password, confirmation = first.rstrip('\r\n'), second.rstrip('\r\n')
        else:
            if not sys.stdin.isatty():
                raise ValueError('Use an interactive console or explicitly supply --password-stdin.')
            password = getpass.getpass('Password (at least 12 characters): ')
            confirmation = getpass.getpass('Confirm password: ')
        if password != confirmation:
            raise ValueError('Passwords differ. Run Install.cmd again.')
        with app.db() as c:
            app.add_user(c, name, password, 'admin')
        print('Administrator created.')


def run_native_server(server):
    # A single native Windows worker needs neither subprocess transports nor IOCP.
    # Use an explicit selector loop, rather than a process-wide deprecated policy.
    # Proactor socket-reset callbacks can leave an idle connection in Uvicorn's
    # drain set after its ASGI task has finished (WinError 10054).
    if os.name=='nt':
        with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
            runner.run(server.serve())
    else:
        server.run()


def serve(open_browser):
    public, port = load_config()
    with instance_lock():
        import app
        import uvicorn
        app.init()
        with app.db() as c:
            if not c.execute("SELECT 1 FROM users WHERE role='admin' AND active=1").fetchone():
                raise ValueError('No administrator. Run Install.cmd first.')
        token = secrets.token_hex(24)
        STOP.unlink(missing_ok=True)
        class NativeServer(uvicorn.Server):
            async def shutdown(self, sockets=None):
                # Also stop notification producers before draining on Ctrl+C.
                app.STOP.set()
                await super().shutdown(sockets=sockets)
        server = NativeServer(uvicorn.Config(app.app, host='127.0.0.1', port=port, workers=1,
                                                timeout_graceful_shutdown=60))
        finished = threading.Event()
        write_json(STATE, {'token': token, 'pid': os.getpid(), 'url': public, 'status': 'starting'})
        def monitor():
            announced = False
            while not finished.wait(0.25):
                if read_json(STOP).get('token') == token:
                    # Signal background workers and SSE streams before Uvicorn drains
                    # connections, not after its lifespan shutdown.
                    app.STOP.set()
                    server.should_exit = True
                    return
                if server.started and not announced:
                    announced = True
                    try:
                        write_json(STATE, {'token': token, 'pid': os.getpid(), 'url': public, 'status': 'ready'})
                    except OSError:
                        announced = False
                        continue
                    print('Ready: ' + public, flush=True)
                    if open_browser:
                        # Do not block the stop monitor if a browser cannot be opened.
                        threading.Thread(target=webbrowser.open, args=(public,), daemon=True).start()
        thread = threading.Thread(target=monitor, daemon=True)
        thread.start()
        try:
            run_native_server(server)
            if not server.started:
                raise ValueError('Server did not start. Check the console and port settings.')
        finally:
            app.STOP.set()
            finished.set(); thread.join()
            # Do not let a transient Windows sharing violation strand a ready marker.
            for path in (STATE, STOP):
                for attempt in range(20):
                    try:
                        path.unlink(missing_ok=True)
                        break
                    except PermissionError:
                        if attempt==19:raise
                        time.sleep(.05)


def stop():
    if not running():
        print('Server is not running.'); return
    state = read_json(STATE)
    token = state.get('token')
    if not token:
        raise ValueError('Server is still initializing, or installation is active. Try again.')
    write_json(STOP, {'token': token})
    print('Stop requested. Waiting for active requests to finish...', flush=True)
    for _ in range(300):
        if not running():
            print('Server stopped.'); return
        # A failed/interrupted read is not proof that the service has stopped.
        current=read_json(STATE).get('token')
        if current and current!=token:
            print('Original server stopped; another instance has started.'); return
        time.sleep(.25)
    raise ValueError('Stop not yet confirmed. Check the server console; do not start another instance.')


def main():
    p = argparse.ArgumentParser(); p.add_argument('command', choices=['setup','start','stop','status'])
    p.add_argument('--no-browser', action='store_true')
    p.add_argument('--password-stdin', action='store_true', help='Read password and confirmation from redirected stdin for setup only')
    args = p.parse_args()
    if args.password_stdin and args.command != 'setup': p.error('--password-stdin is only valid for setup')
    try:
        if args.command == 'setup': setup(args.password_stdin)
        elif args.command == 'start': serve(not args.no_browser)
        elif args.command == 'stop': stop()
        else:
            if running():
                state = read_json(STATE)
                print('Active: ' + str(state.get('status', 'initializing')) + ' ' + str(state.get('url', '')))
            else: print('Server is not running.')
    except (ValueError, Busy, OSError, EOFError) as e:
        print('Error: ' + str(e), file=sys.stderr); return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
