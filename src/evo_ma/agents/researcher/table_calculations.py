"""Recompute a critic's arithmetic against complete, receipt-bound tabular inputs."""
from calendar import month_abbr, month_name
from dataclasses import dataclass
from decimal import Decimal, localcontext
import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from evo_ma.agents.citation_semantics import _quantities, _UNITS
from evo_ma.agents.evidence import normalize_whitespace


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class CellFilter(_Strict):
    column: Annotated[int, Field(ge=0, le=15)]
    equals: Annotated[str, Field(min_length=1, max_length=120)]


class RowCalculation(_Strict):
    operation: Literal["count", "sum", "fraction"]
    subset: Annotated[list[CellFilter], Field(max_length=4)]
    value_column: Annotated[int, Field(ge=0, le=15)] | None
    result: Annotated[str, Field(min_length=1, max_length=60)]


class CalculationCheck(_Strict):
    claim_id: Annotated[str, Field(min_length=1, max_length=64)]
    population: Annotated[list[CellFilter], Field(max_length=4)]
    calculations: Annotated[list[RowCalculation], Field(min_length=1, max_length=8)]


class CalculationError(ValueError):
    """Only fixed diagnostics from this module may be shown in repair prompts."""


@dataclass
class EvidenceTable:
    quoted: list[list[str]]
    outside: list[list[str]]


def derivation_table(statement, quote, sources):
    """Return a candidate table for a required independent calculation check."""
    if not sources or any(source.partial for source in sources) or not re.search(
            r"\b(?:derived?|calculat\w*|totals?|count|ratio|rate|percentage|sum|divided by)\b|\d\s*[+/]\s*\d",
            statement, re.I):
        return None
    tables = []
    for source in sources:
        lines = [line for line in source.text.splitlines() if "|" in line or "\t" in line]
        if not 2 <= len(lines) <= 64:
            return None
        text, passage = normalize_whitespace(source.text), normalize_whitespace(quote)
        left = text.find(passage)
        if left < 0 or not passage or text.find(passage, left + 1) >= 0:
            return None
        separator = "|" if "|" in lines[0] else "\t"
        rows = [[cell.strip() for cell in line.strip().strip(separator).split(separator)] for line in lines]
        if not 2 <= len(rows[0]) <= 16 or any(len(row) != len(rows[0]) or not all(row) for row in rows):
            return None
        if all(re.fullmatch(r":?-{3,}:?", cell) for cell in rows[1]):
            rows, lines = rows[2:], lines[2:]  # The Markdown heading and its separator aren't records.
        table = EvidenceTable([], [])
        pos = 0
        for row, line in zip(rows, lines):
            value = normalize_whitespace(line)
            start = text.index(value, pos)
            pos = start + len(value)
            if left <= start and pos <= left + len(passage):
                table.quoted.append(row)
            else:
                table.outside.append(row)
        if not table.quoted:
            return None
        tables.append(table)
    return tables[0] if all(table == tables[0] for table in tables) else None


def _scope_words(text):
    text = text.casefold()
    for month in range(1, 13):
        text = re.sub(r"\b" + month_name[month].casefold() + r"\b", month_abbr[month].casefold(), text)
    return text


def _select(rows, filters, allowed_text, *, schema_rows=None):
    schema_rows = rows if schema_rows is None else schema_rows
    if len({item.column for item in filters}) != len(filters):
        raise CalculationError("A calculation repeats a filter column.")
    for item in filters:
        if item.column >= len(schema_rows[0]):
            raise CalculationError("A calculation selects an unknown column.")
        values = {record[item.column] for record in schema_rows}
        named = re.search(r"(?<!\w)" + re.escape(_scope_words(item.equals)) + r"(?!\w)", allowed_text)
        # Selecting the one constant value of a column excludes no record.
        # The critic can use the complete source label even when prose uses a short name.
        if not named and values != {item.equals}:
            raise CalculationError("A calculation filter is outside the stated scope.")
    return [row for row in rows if all(row[item.column] == item.equals for item in filters)]


_MEASURE = re.compile(r"([+-]?\d{1,18}(?:\.\d{1,10})?)\s*([a-zA-Z%]{0,16})")
_RATIO = re.compile(r"(?<![\w./])\d+\s*/\s*\d+(?!\w|[./]\d)|(?<![\w.])\d+(?:\.\d+)?\s*%")
_DIVIDED_BY = re.compile(r"(?<![\w.])(\d+)\s+divided\s+by\s+(\d+)(?!\w|\.\d)", re.I)
_RATIO_PERCENT = re.compile(
    r"(?<![\w./])(?P<n>\d{1,3})\s*/\s*(?P<d>\d{1,3})\s*\(\s*"
    r"(?P<qualifier>(?:about|approximately|exactly)\s+|approx\.\s*|[≈~]\s*)?"
    r"(?P<pct>\d{1,3}(?:\.\d{1,10})?\s*%)\s*\)", re.I)
_UNIT = {"min": "minute", "mins": "minute", "hr": "hour", "hrs": "hour", "sec": "second"}


def _unit(text):
    lower = text.lower()
    name = _UNIT.get(lower, lower.removesuffix("s") if len(lower) > 2 else lower)
    return _UNITS.get(name, name)


def _percentage_matches(literal, numerator, denominator, *, rounded):
    percentage = Decimal(literal.rstrip("%").strip())
    if not rounded:
        return percentage * denominator == numerator * 100
    expected = Decimal(numerator * 100) / denominator
    return expected.quantize(Decimal(1).scaleb(percentage.as_tuple().exponent)) == percentage


def _result_quantities(row, population, allowed_text, statement):
    selected = _select(population, row.subset, allowed_text)
    literal = row.result.strip()
    if not re.search(r"(?<![\w.])" + re.escape(literal) + r"(?!\w|\.\d)", statement):
        raise CalculationError("A calculation must identify the actual claimed result.")
    if row.operation == "sum":
        if row.value_column is None or row.value_column >= len(population[0]) or not selected:
            raise CalculationError("Select a numeric column from the scoped rows for the sum.")
        values = [_MEASURE.fullmatch(record[row.value_column]) for record in selected]
        reported = _MEASURE.fullmatch(literal)
        if not reported or not all(values):
            raise CalculationError("The sum needs simple numeric values in a consistent unit.")
        units = {_unit(value[2]) for value in values}
        if len(units) != 1 or (reported[2] and _unit(reported[2]) not in units):
            raise CalculationError("The sum changes units.")
        with localcontext() as arithmetic:
            arithmetic.prec = 48
            valid = sum(Decimal(value[1]) for value in values) == Decimal(reported[1])
    elif row.value_column is not None:
        raise CalculationError("Counts and fractions use rows, not a numeric column.")
    elif row.operation == "count":
        valid = literal == str(len(selected))
    elif re.fullmatch(r"\d{1,3}(?:\.\d{1,10})?\s*%", literal):
        valid = _percentage_matches(literal, len(selected), len(population), rounded=True)
    else:
        valid = re.sub(r"\s+", "", literal) == f"{len(selected)}/{len(population)}"
    if not valid:
        raise CalculationError("The claimed result disagrees with the scoped source arithmetic.")
    numbers = _quantities(literal)
    ratio = None
    if row.operation == "fraction":
        ratio = f"{len(selected)}/{len(population)}"
        numbers.update(_quantities(ratio))
    return numbers, ratio


def verify_calculations(checks, tables, claims, task):
    if sorted(item.claim_id for item in checks) != sorted(tables):
        raise CalculationError("Audit each referred calculation claim exactly once.")
    by_id = {claim["claim_id"]: claim for claim in claims}
    for check in checks:
        claim = by_id[check.claim_id]
        allowed_text = _scope_words(" ".join((claim["statement"], task.goal, *task.acceptance)))
        table = tables[check.claim_id]
        all_rows = table.quoted + table.outside
        population = _select(table.quoted, check.population, allowed_text, schema_rows=all_rows)
        if not population:
            raise CalculationError("The stated population has no matching source rows.")
        if table.outside and _select(table.outside, check.population, allowed_text, schema_rows=all_rows):
            raise CalculationError("The quotation omits at least one row in the selected population.")
        covered, computed = set(), set()
        for row in check.calculations:
            numbers, ratio = _result_quantities(row, population, allowed_text, claim["statement"])
            covered.update(numbers)
            if ratio is not None:
                computed.update([ratio, re.sub(r"\s+", "", row.result)])
        for match in _RATIO_PERCENT.finditer(claim["statement"]):
            if f"{match['n']}/{match['d']}" not in computed:
                continue
            rounded = (match["qualifier"] or "").strip().casefold() != "exactly"
            if not _percentage_matches(match["pct"], int(match["n"]), int(match["d"]), rounded=rounded):
                raise CalculationError("The adjacent percentage does not match the verified fraction at the stated precision.")
            covered.update(_quantities(match["pct"]))
            computed.add(re.sub(r"\s+", "", match["pct"]))
        if not (_quantities(claim["statement"]) - _quantities(claim["quote"])) <= covered:
            raise CalculationError("Recompute every quantity absent from the attached quotation.")
        # A ratio binds its operands to each other. Two unrelated correct
        # counts cannot establish a claimed fraction with the wrong denominator.
        ratios = {re.sub(r"\s+", "", value) for value in _RATIO.findall(claim["statement"])}
        ratios.update(f"{num}/{den}" for num, den in _DIVIDED_BY.findall(claim["statement"]))
        quoted = {re.sub(r"\s+", "", value) for value in _RATIO.findall(claim["quote"])}
        quoted.update(f"{num}/{den}" for num, den in _DIVIDED_BY.findall(claim["quote"]))
        if ratios - quoted - computed:
            raise CalculationError("Verify each stated fraction or percentage against its scoped denominator.")
