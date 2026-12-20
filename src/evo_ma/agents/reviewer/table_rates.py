"""Ground a disputed percentage in an explicit policy and complete scoped rows."""
from decimal import Decimal
import re

from evo_ma.agents.researcher.table_calculations import CalculationError, _scope_words, _select


def rate_correction(check, table, pair, judgment_text):
    """Return a correction only for one unambiguous named rate with corroborated operands."""
    statement, quote = pair['statement'], pair['quote']
    percentages = re.findall(r'(?<![\w.])(\d{1,3}(?:\.\d{1,6})?\s*%)', statement)
    fractions = [row for row in check.calculations if row.operation == 'fraction']
    qualification = r'\b(?:not|never|incorrect|false|wrong|instead of|hypothetical|unless)\b'
    if len(percentages) != 1 or len(fractions) != 1 or re.search(qualification, statement, re.I):
        return None
    row = fractions[0]
    if len(row.subset) != 1 or row.value_column is not None:
        return None
    subset = row.subset[0]
    if not re.fullmatch(r'[A-Za-z]{4,30}', subset.equals):
        return None
    policy = re.search(r'\bdivide\s+' + re.escape(subset.equals) +
                       r'\s+(?P<unit>[a-z]+)\s+by\s+all\s+(?P=unit)(?=[.;!]|$)', quote, re.I)
    if (not policy or re.search(qualification, re.split(r'[.!?\n]', quote[:policy.start()])[-1], re.I)
            or len(re.findall(r'\bdivide\b', quote, re.I)) != 1):
        return None
    # Match common grammatical variants of the named row category, such as
    # cancelled/cancellation or returned/return. Other categories stay unresolved.
    stem = re.sub(r'(?:ed|ing)$', '', subset.equals.casefold())
    metric = re.escape(stem) + r'(?:ed|ing|s|ation|ations)?\s+(?:rate|percentage|ratio)'
    percentage = percentages[0]
    if not re.search(r'\b' + re.escape(percentage) + r'\s+' + metric + r'\b|\b' +
                     metric + r'\s+(?:(?:is|was|of)\s+)?' + re.escape(percentage), statement, re.I):
        return None
    rows = table.quoted + table.outside
    scoped = _scope_words(statement)
    filters = {item.column: item.equals for item in check.population}
    if subset.column in filters or subset.column >= len(rows[0]):
        return None
    # Every distinguishing source-cell value actually named in the claim must
    # be selected. A missing date must never turn a per-day rate into an all-days rate.
    for column in range(len(rows[0])):
        values = {record[column] for record in rows}
        if column == subset.column or len(values) == 1:
            continue
        # Distinctive words in labels count too, e.g. North in "Depot North".
        names = {value: _scope_words(value).split() for value in values}
        common = set.intersection(*(set(words) for words in names.values()))
        named = {value for value, words in names.items()
                 if any(label and re.search(r'(?<!\w)' + re.escape(label) + r'(?!\w)', scoped)
                        for label in [' '.join(words), ' '.join(word for word in words if word not in common)])}
        if named and named != {filters.get(column)}:
            return None
    try:
        population = _select(table.quoted, check.population, scoped, schema_rows=rows)
        if not population or (table.outside and _select(table.outside, check.population, scoped, schema_rows=rows)):
            return None
        selected = _select(population, row.subset, _scope_words(policy[0]), schema_rows=rows)
    except CalculationError:
        return None
    n, total = len(selected), len(population)
    # Require the model's independent full-report explanation to identify the
    # same operands. The controller determines whether its percentage follows.
    if not re.search(r'(?<![\w/.])' + str(n) + r'\s*(?:/|of|out of)\s*' +
                     str(total) + r'(?!\w|[./]\d)', judgment_text, re.I):
        return None
    claimed = Decimal(percentage.rstrip('%').strip())
    actual = Decimal(n * 100) / total
    if actual.quantize(Decimal(1).scaleb(claimed.as_tuple().exponent)) == claimed:
        return None
    offered = row.result.replace(' ', '')
    if offered not in {percentage.replace(' ', ''), f'{n}/{total}'}:
        if not re.fullmatch(r'\d{1,3}(?:\.\d{1,6})?%', offered):
            return None
        value = Decimal(offered[:-1])
        if actual.quantize(Decimal(1).scaleb(value.as_tuple().exponent)) != value:
            return None
    scope = ', '.join(item.equals for item in check.population) or 'all source rows'
    return {'reason': f'For {scope}, {n} of {total} source rows are {subset.equals}. The stated {percentage} disagrees with the source policy.',
            'expected': f'Replace {percentage} with {n}/{total} (approximately {actual:.1f}%) for {scope}, using all {total} records as the denominator.',
            'evidence_quote': policy[0]}
