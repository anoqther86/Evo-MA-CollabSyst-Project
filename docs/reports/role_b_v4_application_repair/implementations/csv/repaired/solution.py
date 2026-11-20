"""Expense aggregation; amounts are represented as integer cents."""
import csv
import io
import re


def summarize_expenses(csv_text: str) -> dict[str, str]:
    totals = {}
    try:
        rows = (
            row for row in csv.reader(io.StringIO(csv_text, newline=""), strict=True)
            if row
        )
        if next(rows, None) != ["category", "amount", "note"]:
            raise ValueError("Expected category,amount,note header")
        for row in rows:
            if len(row) != 3 or row[0] == "":
                raise ValueError("Each record needs a nonempty category and three fields")
            category, amount, _ = row
            if re.fullmatch(r"[+-]?[0-9]+(?:\.[0-9]{1,2})?", amount) is None:
                raise ValueError("Invalid monetary amount")
            magnitude = amount.lstrip("+-")
            whole, _, fraction = magnitude.partition(".")
            cents = int(whole) * 100 + int(fraction.ljust(2, "0"))
            if cents > 100_000_000_000:
                raise ValueError("Amount outside permitted range")
            if amount.startswith("-"):
                cents = -cents
            totals[category] = totals.get(category, 0) + cents
    except csv.Error as error:
        raise ValueError("Malformed CSV") from error
    return {category: ("-" if value < 0 else "") + f"{abs(value) // 100}.{abs(value) % 100:02d}"
            for category, value in totals.items()}
