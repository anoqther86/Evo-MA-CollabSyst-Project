"""Transfer integer cents in one transaction on a caller-owned connection."""


def transfer(conn, source: str, destination: str, cents: int) -> None:
    if type(cents) is not int or cents <= 0:
        raise ValueError("Amount must be a positive integer number of cents")
    if source == destination:
        raise ValueError("Accounts must be distinct")
    try:
        conn.execute("BEGIN")
        debit = conn.execute("SELECT balance_cents FROM accounts WHERE id = ?", (source,)).fetchone()
        credit = conn.execute("SELECT balance_cents FROM accounts WHERE id = ?", (destination,)).fetchone()
        if debit is None or credit is None:
            raise ValueError("Account not found")
        if debit[0] < cents:
            raise ValueError("Insufficient funds")
        conn.execute("UPDATE accounts SET balance_cents = balance_cents - ? WHERE id = ?", (cents, source))
        conn.commit()
        conn.execute("UPDATE accounts SET balance_cents = balance_cents + ? WHERE id = ?", (cents, destination))
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
