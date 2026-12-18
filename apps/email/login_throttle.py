"""Persistent, atomic login rate limits shared by processes.

Call allow() inside a write transaction and commit before returning the
authentication response. Store hashed bucket identifiers rather than raw
usernames or client addresses.
"""
import hashlib
import time

WINDOW = 300
LIMIT = 10


def schema(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS auth_rate_limits(
        bucket TEXT PRIMARY KEY, count INTEGER NOT NULL, expires REAL NOT NULL
    )""")
    conn.execute("CREATE INDEX IF NOT EXISTS auth_rate_limits_expiry ON auth_rate_limits(expires)")


def allow(conn, buckets, *, now=None):
    """Consume one attempt from each bucket, or none if any is exhausted."""
    now = time.time() if now is None else now
    conn.execute("DELETE FROM auth_rate_limits WHERE expires<=?", (now,))
    keys = [hashlib.sha256((kind + "\0" + str(value)).encode()).hexdigest()
            for kind, value in buckets]
    keys = list(dict.fromkeys(keys))
    for key in keys:
        row = conn.execute("SELECT count FROM auth_rate_limits WHERE bucket=?", (key,)).fetchone()
        if row is not None and row[0] >= LIMIT:
            return False
    for key in keys:
        conn.execute("""INSERT INTO auth_rate_limits(bucket,count,expires) VALUES(?,1,?)
            ON CONFLICT(bucket) DO UPDATE SET count=count+1""", (key, now + WINDOW))
    return True
