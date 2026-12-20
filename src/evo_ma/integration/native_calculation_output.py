"""Verified substitutions for a producer's own arithmetic, before normal publication."""
from copy import deepcopy
from decimal import Decimal, localcontext
from hashlib import sha256
import re

from . import native_numeric as arithmetic

_TOKEN = re.compile(r"\[\[(?:table:([12]):(\d{1,2}):([0-8])|value:([12]):(\d{1,2}):(\d{1,3}):([A-Za-z][A-Za-z_0-9]{0,39}):([0-8]))\]\]")


def available(order, observations, goal, answers, opened):
    """Re-run stored programs against current requester sources, never accept copied receipt data."""
    if order.capability != "produce" or not {"files.write","artifacts.export"} <= set(order.tools):
        return {}
    sources = arithmetic.preview_sources(goal, answers, opened, order)
    digests = {k:sha256(v.encode()).hexdigest() for k,v in sources.items()}
    valid = {}
    receipts = [row["result"] for row in observations if row.get("tool")=="numeric.preview"]
    for n, receipt in enumerate(receipts[:2], 1):
        if (not receipt.get("ok") or not receipt.get("program") or receipt.get("actor") != order.actor_id
                or receipt.get("order") != order.id or receipt.get("source_sha256") != digests):
            continue
        try:
            current = arithmetic.preview(receipt["program"], (order.id,order.actor_id,order.capability,sources), order)
        except ValueError:
            continue
        if receipt == current["result"]:
            valid[n] = receipt
    return valid


def expand(text, valid):
    """Round only at the display boundary. No expression evaluation or free-form templating."""
    if not isinstance(text,str) or not re.search(r"\[\[(?:table|value):",text):
        return text
    remaining = 600

    def substitute(match):
        nonlocal remaining
        table, stage, places, key, at, period, column, precision = match.groups()
        proof = valid.get(int(table or key))
        if not proof:
            raise ValueError("Use a successful numeric preview from this order and current inputs.")
        digits = int(places or precision)
        names = proof["columns"][2:]
        rows = [r for r in proof["rows"] if r[0]==int(stage or at) and (table or r[1]==int(period))]
        if not rows or (column and column not in names):
            raise ValueError("Select an existing preview stage, period and exact output name.")
        remaining -= (len(rows)*len(names) if table else 1)
        if remaining<0:
            raise ValueError("Render at most 600 values in a single body.")
        def display(value):
            with localcontext() as ctx:
                ctx.prec = 96
                ctx.rounding = arithmetic._ROUND[proof["program"]["calculation"].get("rounding","half_up")]
                return format(Decimal(value), f".{digits}f")
        if column:
            return display(rows[0][2+names.index(column)])
        units = proof["stage_units"][str(int(stage))]
        if any(not re.fullmatch(r"[\w% /.-]{1,32}", units[k]) for k in names):
            raise ValueError("Use short plain units for a generated table.")
        return "\n".join(["| Period | "+" | ".join(f"{k} ({units[k]})" for k in names)+" |",
                          "|"+"---|"*(len(names)+1),
                          *["| "+str(r[1])+" | "+" | ".join(map(display,r[2:]))+" |" for r in rows]])

    body = _TOKEN.sub(substitute,text)
    if re.search(r"\[\[(?:table|value):",body):
        raise ValueError("Use [[table:preview:stage:places]] or [[value:preview:stage:period:variable:places]].")
    return body


def apply(raw, valid, outputs):
    if not isinstance(raw,dict) or not valid:
        return raw
    proposal = deepcopy(raw)
    if proposal.get("kind")=="submit" and isinstance(proposal.get("files"),list):
        for row in proposal["files"]:
            if isinstance(row,dict) and row.get("name") in outputs and "text" in row:
                row["text"] = expand(row["text"],valid)
    elif proposal.get("kind")=="tool" and proposal.get("tool")=="files.write":
        args = proposal.get("arguments")
        if isinstance(args,dict) and args.get("path",args.get("name")) in outputs and "text" in args:
            args["text"] = expand(args["text"], valid)
    return proposal
