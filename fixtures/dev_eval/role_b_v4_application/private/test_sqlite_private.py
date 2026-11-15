"""Host-only acceptance oracle; never expose this file or results before review."""
import sqlite3
import unittest
from solution import transfer


class PrivateTransferTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.addCleanup(self.conn.close)
        self.conn.execute("CREATE TABLE accounts (id TEXT PRIMARY KEY, balance_cents INTEGER NOT NULL CHECK(balance_cents >= 0))")
        self.conn.executemany("INSERT INTO accounts VALUES (?, ?)", [("alice", 1000), ("bob", 200)])
        self.conn.commit()

    def assert_unchanged(self):
        self.assertEqual(dict(self.conn.execute("SELECT id, balance_cents FROM accounts")), {"alice": 1000, "bob": 200})
        self.assertFalse(self.conn.in_transaction)

    def test_credit_failure_rolls_back_debit(self):
        self.conn.execute("CREATE TRIGGER reject_credit BEFORE UPDATE OF balance_cents ON accounts WHEN NEW.id = 'bob' AND NEW.balance_cents > OLD.balance_cents BEGIN SELECT RAISE(ABORT, 'credit blocked'); END")
        self.conn.commit()
        with self.assertRaisesRegex(sqlite3.IntegrityError, "credit blocked"):
            transfer(self.conn, "alice", "bob", 300)
        self.assert_unchanged()

    def test_missing_destination(self):
        with self.assertRaises(ValueError):
            transfer(self.conn, "alice", "nobody", 300)
        self.assert_unchanged()

    def test_missing_source(self):
        with self.assertRaises(ValueError):
            transfer(self.conn, "nobody", "bob", 300)
        self.assert_unchanged()

    def test_invalid_amounts(self):
        for amount in [True, False, 1.5, "3", None, -1, 0]:
            with self.subTest(amount=amount), self.assertRaises(ValueError):
                transfer(self.conn, "alice", "bob", amount)
            self.assert_unchanged()

    def test_same_account(self):
        with self.assertRaises(ValueError):
            transfer(self.conn, "alice", "alice", 100)
        self.assert_unchanged()

    def test_full_balance_and_connection_stays_open(self):
        transfer(self.conn, "alice", "bob", 1000)
        self.assertEqual(dict(self.conn.execute("SELECT id, balance_cents FROM accounts")), {"alice": 0, "bob": 1200})
        self.assertFalse(self.conn.in_transaction)
        self.assertEqual(self.conn.execute("SELECT 1").fetchone(), (1,))

    def test_account_identifier_is_a_value(self):
        name = "x' OR 1=1 --"
        self.conn.execute("INSERT INTO accounts VALUES (?, ?)", (name, 50))
        self.conn.commit()
        transfer(self.conn, "alice", name, 100)
        balances = dict(self.conn.execute("SELECT id, balance_cents FROM accounts"))
        self.assertEqual(balances, {"alice": 900, "bob": 200, name: 150})


if __name__ == "__main__":
    unittest.main()
