"""Public smoke tests. Run with solution.py on PYTHONPATH."""
import sqlite3
import unittest
from solution import transfer


class PublicTransferTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.addCleanup(self.conn.close)
        self.conn.execute("CREATE TABLE accounts (id TEXT PRIMARY KEY, balance_cents INTEGER NOT NULL CHECK(balance_cents >= 0))")
        self.conn.executemany("INSERT INTO accounts VALUES (?, ?)", [("alice", 1000), ("bob", 200)])
        self.conn.commit()

    def test_success(self):
        self.assertIsNone(transfer(self.conn, "alice", "bob", 300))
        self.assertEqual(dict(self.conn.execute("SELECT id, balance_cents FROM accounts")), {"alice": 700, "bob": 500})
        self.assertFalse(self.conn.in_transaction)

    def test_insufficient_funds(self):
        with self.assertRaises(ValueError):
            transfer(self.conn, "alice", "bob", 1001)
        self.assertEqual(dict(self.conn.execute("SELECT id, balance_cents FROM accounts")), {"alice": 1000, "bob": 200})

    def test_nonpositive(self):
        with self.assertRaises(ValueError):
            transfer(self.conn, "alice", "bob", 0)


if __name__ == "__main__":
    unittest.main()
