"""Index visible scalar table cells for automatic, edition-specific Decimal observations."""
import csv
from dataclasses import dataclass
import re


NUMBER = re.compile(r"(?<![\d.+−-])[+−-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?%?(?!\d|\.\d)")
_INDEX = re.compile(r"(?:#|no\.?|index|id|row|item|step|period|month|year|day|week|cycle|round|date|"
                    r"case|scenario|label|option|category|name|trial|序号|年份)", re.I)
_SCALAR = re.compile(r"[\s*_$€£¥~≈<>≤≥]*[A-Za-z]{0,8}[\s*$€£¥]*([+−-]?\d[\d,]*(?:\.\d+)?%?)"
                     r"[\s*_%]*(?:[A-Za-z]{1,12}(?:/[A-Za-z]{1,10})?)?[\s*]*")
BINARY = (".xls", ".xlsx", ".xlsm", ".ods", ".xlsb")


@dataclass(frozen=True)
class Cell:
    table: str
    row: int
    column: int
    value: str
    quote: str
    start: int
    end: int

    @property
    def key(self):
        return f"{self.table}.{self.row}.{self.column}"


def _fields(line, name):
    """Return raw cell offsets, preserving thousands separators in quoted CSV fields."""
    if name.endswith(".csv"):
        try:
            fields = next(csv.reader([line], strict=True))
        except (csv.Error, StopIteration):
            return []
        offsets = []
        pos = 0
        for field in fields:
            encoded = field.replace('"', '""')
            at = line.find(encoded, pos)
            if at < 0:
                return []
            offsets.append((at, field))
            pos = at + len(encoded) + int(line[pos:pos+1] == '"') + 1
        return offsets
    delim = "\t" if "\t" in line else "|"
    if delim not in line:
        return []
    parts, start = [], 0
    for field in line.split(delim):
        parts.append((start, field))
        start += len(field) + 1
    if delim == "|":
        if parts and not parts[0][1].strip():
            parts.pop(0)
        if parts and not parts[-1][1].strip():
            parts.pop()
    return parts


def index_tables(text, name):
    """Scalar data only. Omit headings, labels, prose, separators and ordinal columns."""
    cells, tables = {}, {}
    header, current, row, pos = [], "", 0, 0
    for line in text.split("\n"):
        offset, pos = pos, pos+len(line)+1
        parts = _fields(line, name.lower())
        if len(parts) < 2:
            header, current = [], ""
            continue
        if all(re.fullmatch(r"\s*:?-+:?\s*", f) for _, f in parts):
            continue
        scalars = {}
        for col, (at, raw) in enumerate(parts, 1):
            if len(raw) > 128:
                continue
            match = _SCALAR.fullmatch(raw)
            if match and NUMBER.fullmatch(match[1]) and not re.fullmatch(r"[A-Za-z]\d+", raw.strip()):
                scalars[col] = (offset+at+match.start(1), match[1])
        if not scalars:
            header, current = [f.strip(" *_")[:60] for _,f in parts], ""
            continue
        if header and len(header) != len(parts):
            header, current = [], ""
        if 1 in scalars and (header and _INDEX.fullmatch(header[0]) or
                            not header and scalars[1][1] == str(row+1 if current else 1)):
            scalars.pop(1)
        if not scalars:
            continue
        if not current:
            current, row = f"T{len(tables)+1}", 0
            tables[current] = {"headers": header, "rows": 0, "columns": {}}
        row += 1
        meta = tables[current]
        meta["rows"] = row
        for col, (start, value) in scalars.items():
            quote = line.strip() if len(line.strip()) <= 350 else value
            c = Cell(current, row, col, value, quote, start, start+len(value))
            meta["columns"][str(col)] = meta["columns"].get(str(col), 0)+1
            cells[c.key] = c
            if len(cells) > 2048 or len(tables) > 64:
                raise ValueError("Split very large numerical tables into separately reviewed files.")
    return tables, cells


def bindings(stage, tables, cells):
    """Yield observations in period order without repeating literal cell quotes in a model response."""
    if not (stage.table or stage.columns):
        return {}
    meta = tables.get(stage.table)
    if not meta or not stage.columns or set(stage.columns)-set(meta["columns"]):
        raise ValueError("Use a listed table and its 1-based numeric column IDs, e.g. columns={'2':'net'}.")
    if stage.first_row + stage.repeat - 1 > meta["rows"]:
        raise ValueError("The requested repetitions extend past the table. Set first_row and repeat.")
    rows = {}
    for period in range(1, stage.repeat+1):
        for col, variable in stage.columns.items():
            cell = cells.get(f"{stage.table}.{stage.first_row+period-1}.{col}")
            if cell:
                rows.setdefault(period, []).append((variable,cell))
    return rows
