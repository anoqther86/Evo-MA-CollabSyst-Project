"""Public regressions derived from the reviewer feedback and transfer contract."""
import sqlite3
import unittest

from solution import transfer


class TransferRegressionTests(unittest.TestCase):
    def setUp(self):
        self.conn = self.make_connection()

    def tearDown(self):
        self.conn.close()

    @staticmethod
    def make_connection(isolation_level=""):
        conn = sqlite3.connect(":memory:", isolation_level=isolation_level)
        conn.execute(
            "CREATE TABLE accounts (id TEXT PRIMARY KEY, "
            "balance_cents INTEGER NOT NULL CHECK(balance_cents >= 0))"
        )
        conn.executemany(
            "INSERT INTO accounts VALUES (?, ?)",
            [("source", 5000), ("destination", 1000), ("untouched", 300)],
        )
        conn.commit()
        return conn

    @staticmethod
    def balances(conn):
        return dict(conn.execute("SELECT id, balance_cents FROM accounts"))

    def assert_open_outside_transaction(self, conn):
        self.assertFalse(conn.in_transaction)
        self.assertEqual(conn.execute("SELECT 1").fetchone(), (1,))

    def test_success_commits_both_updates_and_keeps_connection_open(self):
        self.assertIsNone(transfer(self.conn, "source", "destination", 123))
        self.assertEqual(self.balances(self.conn), {
            "source": 4877, "destination": 1123, "untouched": 300,
        })
        self.assert_open_outside_transaction(self.conn)
        self.conn.rollback()
        self.assertEqual(self.balances(self.conn)["source"], 4877)

    def test_recipient_credit_failure_rolls_back_the_debit(self):
        # Exercise the reviewer's failure at the second UPDATE in both modes.
        for mode in ("", None):
            with self.subTest(isolation_level=mode):
                conn = self.make_connection(isolation_level=mode)
                try:
                    conn.execute(
                        "CREATE TRIGGER reject_credit BEFORE UPDATE OF balance_cents "
                        "ON accounts WHEN NEW.id = 'destination' "
                        "AND NEW.balance_cents > OLD.balance_cents "
                        "BEGIN SELECT RAISE(ABORT, 'recipient credit blocked'); END"
                    )
                    conn.commit()
                    before = self.balances(conn)
                    with self.assertRaisesRegex(sqlite3.IntegrityError, "recipient credit blocked"):
                        transfer(conn, "source", "destination", 100)
                    self.assertEqual(self.balances(conn), before)
                    self.assert_open_outside_transaction(conn)
                finally:
                    conn.close()

    def test_validation_failures_leave_balances_and_connection_unchanged(self):
        cases = [
            ("source", "destination", True),
            ("source", "destination", False),
            ("source", "destination", 1.0),
            ("source", "destination", "1"),
            ("source", "destination", None),
            ("source", "destination", 0),
            ("source", "destination", -1),
            ("source", "source", 1),
            ("missing", "destination", 1),
            ("source", "missing", 1),
            ("source", "destination", 5001),
        ]
        before = self.balances(self.conn)
        for source, destination, cents in cases:
            with self.subTest(source=source, destination=destination, cents=cents):
                with self.assertRaises(ValueError):
                    transfer(self.conn, source, destination, cents)
                self.assertEqual(self.balances(self.conn), before)
                self.assert_open_outside_transaction(self.conn)

    def test_account_identifiers_are_sql_values(self):
        unusual_id = "quoted'; DROP TABLE accounts; --"
        self.conn.execute("INSERT INTO accounts VALUES (?, ?)", (unusual_id, 200))
        self.conn.commit()
        transfer(self.conn, unusual_id, "destination", 75)
        self.assertEqual(self.balances(self.conn), {
            "source": 5000, "destination": 1075, "untouched": 300, unusual_id: 125,
        })
        self.assert_open_outside_transaction(self.conn)


if __name__ == "__main__":
    unittest.main()
