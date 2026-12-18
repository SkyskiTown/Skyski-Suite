"""Real SQLite tests, including concurrency and a process-independent restart."""
import concurrent.futures
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from login_throttle import allow, schema, LIMIT, WINDOW


class LoginThrottleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "test.db"
        with sqlite3.connect(self.path) as conn:
            schema(conn)

    def tearDown(self):
        self.temp.cleanup()

    def attempt(self, *buckets, now=1000):
        with sqlite3.connect(self.path, timeout=20) as conn:
            conn.execute("BEGIN IMMEDIATE")
            return allow(conn, buckets, now=now)

    def test_distributed_attempts_same_account(self):
        for i in range(LIMIT):
            self.assertTrue(self.attempt(("ip", i), ("account", "member")))
        self.assertFalse(self.attempt(("ip", "new"), ("account", "member")))
        self.assertTrue(self.attempt(("ip", "new"), ("account", "other")))
        self.assertTrue(self.attempt(("ip", "new"), ("account", "member"), now=1000+WINDOW))

    def test_concurrent_workers_never_exceed_limit(self):
        with concurrent.futures.ThreadPoolExecutor(max_workers=12) as workers:
            results = list(workers.map(lambda i: self.attempt(("ip", "shared"), ("account", i)), range(30)))
        self.assertEqual(sum(results), LIMIT)

    def test_reopened_database_and_cleanup(self):
        for _ in range(LIMIT):
            self.assertTrue(self.attempt(("factor", 1)))
        self.assertFalse(self.attempt(("factor", 1)))
        with sqlite3.connect(self.path) as conn:
            schema(conn)
        self.assertFalse(self.attempt(("factor", 1)))
        self.assertTrue(self.attempt(("factor", 2), now=1000+WINDOW))
        with sqlite3.connect(self.path) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM auth_rate_limits").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
