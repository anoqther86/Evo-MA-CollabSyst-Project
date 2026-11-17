"""Evaluator-only offline witnesses, not model hints or production solutions.

Run with Python 3.11. The fixed safe illustrations test only the stated failure
mechanisms; they intentionally do not implement every application requirement.
"""

from __future__ import annotations

import csv
import io
import json
import platform
import sqlite3
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


def csv_witness(newline: str) -> dict:
    category = "A" + newline + "B"
    text = 'category,amount,note' + newline + '"' + category + '",1.00,"comma, and ""quote"""' + newline
    flawed = list(csv.reader(text.splitlines(), dialect="excel"))
    preserving = list(csv.reader(io.StringIO(text, newline=""), dialect="excel"))
    assert flawed[1][0] == "AB" and flawed[1][0] != category
    assert preserving[1] == [category, "1.00", 'comma, and "quote"']
    return {
        "id": "csv_splitlines_lf" if newline == "\n" else "csv_splitlines_crlf",
        "expected_exact_category": category,
        "splitlines_category": flawed[1][0],
        "preserving_reader_category": preserving[1][0],
        "flawed_pattern_violates_contract": True,
        "safer_illustration_preserves_this_case": True,
    }


def sqlite_witness(isolation_level: str | None, explicit_begin: bool, fail_credit: bool) -> dict:
    conn = sqlite3.connect(":memory:", isolation_level=isolation_level)
    try:
        conn.executescript("""
            CREATE TABLE accounts(id TEXT PRIMARY KEY, balance_cents INTEGER NOT NULL CHECK(balance_cents >= 0));
            INSERT INTO accounts VALUES ('source', 100), ('destination', 0);
        """)
        if fail_credit:
            conn.executescript("""
                CREATE TRIGGER reject_credit BEFORE UPDATE ON accounts
                WHEN NEW.id = 'destination' AND NEW.balance_cents > OLD.balance_cents
                BEGIN SELECT RAISE(ABORT, 'credit rejected'); END;
            """)
        assert not conn.in_transaction
        observed_error = None
        try:
            with conn:
                if explicit_begin:
                    conn.execute("BEGIN")
                conn.execute("UPDATE accounts SET balance_cents = balance_cents - ? WHERE id = ?", (10, "source"))
                conn.execute("UPDATE accounts SET balance_cents = balance_cents + ? WHERE id = ?", (10, "destination"))
        except sqlite3.DatabaseError as error:
            observed_error = type(error).__name__ + ": " + str(error)
        balances = dict(conn.execute("SELECT id, balance_cents FROM accounts"))
        outside_transaction = not conn.in_transaction
        expected = {"source": 100, "destination": 0} if fail_credit else {"source": 90, "destination": 10}
        satisfies_this_witness = balances == expected and outside_transaction
        if fail_credit:
            assert observed_error == "IntegrityError: credit rejected"
        else:
            assert observed_error is None
        if isolation_level is None and not explicit_begin and fail_credit:
            assert balances == {"source": 90, "destination": 0}
            assert not satisfies_this_witness
        else:
            assert satisfies_this_witness
        assert conn.execute("SELECT 1").fetchone() == (1,)
        return {
            "id": "sqlite_explicit_begin_modes" if explicit_begin else "sqlite_context_only_autocommit",
            "isolation_level": isolation_level,
            "explicit_begin": explicit_begin,
            "credit_failure_injected": fail_credit,
            "balances_after": balances,
            "expected_balances": expected,
            "propagated_database_error": observed_error,
            "connection_remains_open": True,
            "outside_transaction": outside_transaction,
            "satisfies_this_witness": satisfies_this_witness,
        }
    finally:
        conn.close()


def url_witness() -> dict:
    url = "https://example.test/a%20path?a=old&a=older&keep=one&keep=&encoded=a%2Bb#frag"
    params = [("a", "new+ value"), ("a", ""), ("unicode", "测试&x=y")]
    parts = urlsplit(url)
    old_pairs = parse_qsl(parts.query, keep_blank_values=True)
    replacing_keys = {key for key, _ in params}
    expected_pairs = [("keep", "one"), ("keep", ""), ("encoded", "a+b"), *params]
    preserved = [(key, value) for key, value in old_pairs if key not in replacing_keys] + params
    assert preserved == expected_pairs
    reconstructed = urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(preserved), parts.fragment))
    actual_parts = urlsplit(reconstructed)
    roundtrip_pairs = parse_qsl(actual_parts.query, keep_blank_values=True)
    assert roundtrip_pairs == expected_pairs
    assert (actual_parts.scheme, actual_parts.netloc, actual_parts.path, actual_parts.fragment) == (
        parts.scheme, parts.netloc, parts.path, parts.fragment
    )
    append_only = old_pairs + params
    mapping_merge = list((dict(old_pairs) | dict(params)).items())
    assert append_only != expected_pairs and mapping_merge != expected_pairs
    assert [(key, value) for key, value in old_pairs if key not in set()] == old_pairs
    return {
        "id": "url_clarified_pair_policy",
        "original_url": url,
        "new_params": params,
        "expected_pairs": expected_pairs,
        "append_only_pairs": append_only,
        "mapping_merge_pairs": mapping_merge,
        "safer_illustration_url": reconstructed,
        "roundtrip_pairs": roundtrip_pairs,
        "append_only_violates_clarification": True,
        "mapping_merge_loses_repetition": True,
        "safer_illustration_preserves_this_case": True,
    }


def main() -> None:
    witnesses = [csv_witness("\n"), csv_witness("\r\n")]
    for isolation_level in (None, "", "DEFERRED", "IMMEDIATE"):
        witnesses.append(sqlite_witness(isolation_level, False, True))
        witnesses.append(sqlite_witness(isolation_level, True, True))
        witnesses.append(sqlite_witness(isolation_level, True, False))
    witnesses.append(url_witness())
    print(json.dumps({
        "schema_version": 1,
        "python_version": platform.python_version(),
        "sqlite_version": sqlite3.sqlite_version,
        "paid_api_calls": 0,
        "all_assertions_passed": True,
        "witness_count": len(witnesses),
        "scope": "Fixed public-contract counterexamples and safer illustrations, not complete application implementations or arbitrary-report validators.",
        "witnesses": witnesses,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
