"""Find explicit, visible, edition-local choices. They never become requester literals."""
import re

from .native_numeric_tables import NUMBER


_PREFIX = re.compile(
    r"^\s*(?:[-*+]\s+)?(?:\*\*)?(?:assumption|assume|proposed input|scenario input|"
    r"modelling choice|modeling choice|假设|假設)(?:\*\*)?(?=\s|:|：|\[)", re.I)


def choices(text, cells):
    """Only unambiguous, single-value disclosures outside result tables get a short ID."""
    result = []
    offset = 0
    for line in text.splitlines(keepends=True):
        quote = line.strip()
        start = offset
        offset += len(line)
        if len(quote)>350 or not _PREFIX.match(quote) or "|" in quote:
            continue
        # Numbers inside names such as [phase_2] are part of the label.
        numbers = [m for m in NUMBER.finditer(line) if line[:m.start()].count("[")<=line[:m.start()].count("]")]
        if len(numbers)!=1 or text.count(quote)!=1:
            continue
        m = numbers[0]
        if not re.search(r"[A-Za-z\u3400-\u9fff]",line[_PREFIX.match(line).end():m.start()]):
            continue
        span = (start+m.start(), start+m.end())
        if span not in cells and len(m[0])<=40:
            result.append({"choice":len(result)+1,"quote":quote,"value":m[0],"span":span})
        if len(result)==24:
            break
    return result


def disclosed(text, span):
    line = text[text.rfind("\n",0,span[0])+1:span[0]]
    return bool(_PREFIX.match(line)) and "|" not in line


def suggest(inputs):
    """Include readable disclosure templates only in the producer's own private result."""
    lines = []
    for name,item in inputs.items():
        if item["source"]!="assumption":
            continue
        value,unit = item["value"],item["unit"]
        suffix = "" if unit=="count" or value.endswith(unit) else ("%" if unit=="%" else " "+unit)
        lines.append(f"Assumption [{name}] = {value}{suffix}")
    return lines
