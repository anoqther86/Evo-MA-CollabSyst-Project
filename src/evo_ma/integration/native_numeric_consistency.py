"""Deterministic cross-checks on cell coordinates, table movements and pinned tabular outputs."""
from decimal import Decimal
import re

from .native_numeric_tables import NUMBER


def unit_result(op, a, b, left, right):
    """Keep point values distinct from ratios and reject incompatible additions."""
    if op in ("add","sub","min","max","absdiff"):
        if left=="0":
            return b
        if right=="0":
            return a
        if a!=b:
            raise ValueError(f"Cannot combine {a} with {b}. Convert to one unit first.")
        return a
    if op in ("pct","gross","grow","reduce"):
        if b!="%":
            raise ValueError("The right input to pct, gross, grow or reduce must be percentage points.")
        return a
    if op=="points":
        if a!=b:
            raise ValueError("points(part,total) requires identical units.")
        return "%"
    if op=="div" and a=="%" and right=="100":
        return "count"
    if op=="div" and a==b:
        return "count"
    if op=="mul" and a=="count":
        return b
    if op=="div" and b!="count":
        return f"{a}/{b}"[:80]
    if op=="mul" and a=="%" and b!="count":
        return b
    return a


def _amount(cell):
    return Decimal(cell.value.replace(",","").replace("−","-").rstrip("%"))


def _label(s):
    return re.sub(r"\s+", " ", s.casefold().strip(" *_"))


def _allocations(text, tables, cells, request, flag):
    """Compare multiple itemized allocations on the same base, using the stated per-trade fee."""
    fees=re.findall(r"(?i)\b(?:costs?|fee|commission)\s+(?:of\s+|is\s+)?(\d+(?:\.\d+)?)%\s+of\s+(?:the\s+)?amount\s+traded\b", request)
    if len(set(fees))!=1:
        return
    rate=Decimal(fees[0])/100
    if not 0<rate<1:
        return
    bases={}
    for tid,meta in tables.items():
        headers=meta["headers"]
        if len(headers)!=3 or headers[1]!="%" or not 3<=meta["rows"]<=30:
            continue
        values=[cells.get(f"{tid}.{r}.3") for r in range(1,meta["rows"]+1)]
        if not all(values) or any(c.value.endswith("%") for c in values):
            continue
        labels=[_label(c.quote.strip("|").split("|")[0]) for c in values]
        if labels[-1]!="total" or len(set(labels))!=len(labels):
            continue
        amounts=list(map(_amount,values))
        if sum(amounts[:-1])!=amounts[-1]:
            flag(values[-1],"Displayed allocations do not add up to the displayed total.",
                 "Reconcile the components to their total on one cost basis.")
            continue
        cash=[i for i,l in enumerate(labels) if re.search(r"\bcash\b", l)]
        if len(cash)!=1 or re.search(r"\b(?:fee|cost|commission)\b"," ".join(labels)):
            continue
        key=(tuple(labels),headers[2],amounts[-1])
        if key not in bases:
            bases[key]=amounts
            continue
        delta=[v-b for v,b in zip(amounts,bases[key])]
        turnover=sum(abs(v) for i,v in enumerate(delta) if i!=cash[0])
        fee=turnover*rate
        suffix=text[values[-1].end:]
        trailer=re.split(r"\n\s*(?:#|\|)",suffix,maxsplit=1)[0][:1400]
        if not fee or re.search(r"(?i)\b(?:incremental|in addition to|paid separately|before fees)\b",trailer):
            continue
        # Only challenge an explicit post-trade cash claim. A nominal allocation alone can be pre-fee.
        for m in re.finditer(r"(?i)\bcash\s+(?:remains|is|after (?:fees?|costs?):?)\s+(?:[A-Z]{3}\s*)?([\d,]+(?:\.\d+)?)",trailer):
            stated=Decimal(m[1].replace(",",""))
            if stated==amounts[cash[0]] and fee>=1:
                changes=", ".join(f"{label} {d:+}" for label,d in zip(labels[:-1],delta) if d)
                flag(values[cash[0]],f"Signed changes from the first table: {changes}. "
                     f"Non-cash turnover {turnover}, fee {fee}, net cash {stated-fee}; the text keeps gross cash.",
                     "Reconcile buy and sell directions, fee base and available cash. Deduct fees before testing sufficiency.")
                break


def _compare_receipts(tid, meta, cells, observations, key, flag):
    """Compare repeated opening/closing column groups with matching rows in a pinned stdout table."""
    headers=list(map(_label,meta["headers"]))
    if not headers or headers[0] not in {"year","period","cycle","month","week","day"}:
        return
    starts=[i for i,h in enumerate(headers,1) if re.search(r"\b(?:start|opening)(?: balance)?$",h)]
    ends=[i for i,h in enumerate(headers,1) if re.search(r"\b(?:end|ending|closing)(?: balance)?$",h)]
    n=meta["rows"]
    if not starts or len(starts)!=len(ends) or n<2:
        return
    for a,b in zip(starts,ends):
        if a>=b:
            return
        for row in range(2,n+1):
            x,y=cells.get(f"{tid}.{row-1}.{b}"),cells.get(f"{tid}.{row}.{a}")
            if x and y and _amount(x)!=_amount(y):
                flag(y,f"{tid} opening at row {row} differs from the preceding closing value.",
                     "Show any intervening flows or carry the previous closing balance forward.")
                break
    for obs in observations:
        r=obs.get("result",{})
        if (obs.get("tool")!="code.run" or not r.get("ok") or r.get("truncated")
                or r.get("snapshot_hashes",{}).get(key[0])!=key[1]):
            continue
        log=r.get("output","")
        if not isinstance(log,str) or not re.search(r"(?i)\b(?:start|opening) balance\b.*\b(?:end|closing) balance\b",log):
            continue
        rows=[]
        for line in log[:100000].splitlines():
            fields=line.split()
            if 3<=len(fields)<=40 and all(NUMBER.fullmatch(x) for x in fields):
                rows.append(fields)
        if len(rows)!=n*len(starts) or any(r[0]!=str(i%n+1) for i,r in enumerate(rows)):
            continue
        for i,row in enumerate(rows):
            group,index=divmod(i,n)
            end=cells.get(f"{tid}.{index+1}.{ends[group]}")
            if end and _amount(end)!=Decimal(row[-1].replace(",","").replace("−","-").rstrip("%")):
                flag(end,f"{tid}, period {index+1}: reported ending {end.value} differs from the corresponding "
                     f"pinned execution row {row[-1]}.",
                     "Reconcile the scenario order and ending balances against the executed version and independent arithmetic.")
                break


def audit_tables(text,tables,cells,request,key,observations):
    issues=[]
    def flag(cell,reason,repair):
        if len(issues)<8:
            issues.append({"cell":cell.key,"excerpt":cell.quote,"reason":reason,"repair":repair})
    _allocations(text,tables,cells,request,flag)
    for tid,meta in tables.items():
        _compare_receipts(tid,meta,cells,observations,key,flag)
    return issues
