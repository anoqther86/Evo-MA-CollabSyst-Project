"""Independent, source-bound checks of derived quantities in qualitative editions."""
from decimal import Decimal, DecimalException, ROUND_HALF_UP, ROUND_CEILING, ROUND_FLOOR, localcontext
import re
from typing import Literal
from pydantic import Field
from . import native_numeric as numeric
from .native_independent import Record, ask, evidence


class Derivation(Record):
    filename: str
    passage: str = Field(min_length=4, max_length=480)
    displayed: str = Field(min_length=1, max_length=36)
    relation: str = Field(min_length=6, max_length=350)
    steps: list[str] = Field(min_length=1,max_length=8)
    rounding: Literal["nearest","ceil","floor"]


class Derivations(Record):
    calculations: list[Derivation] = Field(max_length=8)


def compute(note,files,sources,hints):
    text=files.get(note.filename,"")
    target=evidence(text,note.passage)
    if not target or text.count(note.passage)!=1:
        raise ValueError("Quote one unique complete result in context.")
    match=[m for m in numeric._NUMBER.finditer(note.passage) if m[0]==note.displayed]
    if len(match)!=1:
        raise ValueError("Select one exact result token.")
    pos=target["start"]+match[0].start()
    if not any(m.start()==pos and m[0]==note.displayed for m in numeric._NUMBER.finditer(text)):
        raise ValueError("A partial numeric match is not a result.")
    actual=numeric._value(note.displayed)
    by_id={"r"+str(h["ref"]):h for h in hints}
    inputs={}
    values={}
    used=set()
    with localcontext() as ctx:
        ctx.prec=44
        for i,step in enumerate(note.steps,1):
            op,a,b=step.split()
            if op not in {"add","sub","mul","div","pct","points","grow","reduce","absdiff"}:
                raise ValueError("Unknown operation.")
            for k in (a,b):
                if k in by_id:
                    h=by_id[k]
                    row=numeric.Operand(value=h["value"],quote=h["quote"],source=h["source"],
                                        unit="%" if h["value"].endswith("%") else "count")
                    values[k],_=numeric._quantity(sources[h["source"]],row)
                    inputs[k]=h
                elif k not in values:
                    raise ValueError("Use original refs or earlier steps.")
                used.add(k)
            result=numeric._compute(op,values[a],values[b],ROUND_HALF_UP)
            if not result.is_finite() or abs(result)>Decimal("1e40"):
                raise ValueError("Result outside bounds.")
            values["v"+str(i)]=result
        if len(inputs)<2 or any("v"+str(j) not in used for j in range(1,i)):
            raise ValueError("No grounded chain.")
        mode={"nearest":ROUND_HALF_UP,"ceil":ROUND_CEILING,"floor":ROUND_FLOOR}[note.rounding]
        precision=Decimal(1).scaleb(actual.as_tuple().exponent)
        expected=result.quantize(precision,rounding=mode)
    first=next(iter(inputs.values()))
    mismatch=actual!=expected
    suffix="%" if note.displayed.endswith("%") else ""
    return dict(filename=note.filename,passage=note.passage,target=target,source=first["source"],
                quote=first["quote"],origin=evidence(sources[first["source"]],first["quote"]),
                kind="recomputed",method="source_arithmetic",result="contradiction" if mismatch else "supported",
                check=f"{note.relation} From the source operands this gives {expected}{suffix}, "
                      f"printed {note.displayed}. Verify the mapping and rounding across all editions.",
                arithmetic=dict(inputs=inputs,steps=note.steps,expected=str(expected),actual=note.displayed,
                                unrounded=str(result),rounding=note.rounding))


def strict_crossings(calculations,editions):
    """Pair an inclusive claim of strict advantage with a verified exact integer crossing."""
    for row in calculations:
        data=row.get("arithmetic",{})
        if (row.get("result")!="supported" or not data or
                not re.search(r"(?i)\b(?:break[- ]?even|crossover|equal\w*|parity)\b",row["check"]+" "+row["passage"])):
            continue
        value=Decimal(data["unrounded"])
        if value<=0 or value!=value.to_integral_value():
            continue
        text=editions[row["filename"]]
        for sentence in re.split(r"(?<=[.!?])\s+|\n+",text):
            if (re.search(r"(?i)\b(?:at or above|at or beyond|at and above|at or after)\b",sentence)
                    and re.search(r"(?i)\b(?:lower|less|better|greater|higher|cheaper|beats?|exceeds?)\b",sentence)
                    and re.search(r"(?i)\b(?:threshold|break[- ]?even|crossover|parity)\b",sentence)
                    and not re.search(r"(?i)\b(?:equal\w*|tie[ds]?|no worse|no higher|not|unless|if)\b",sentence)):
                return [dict(row,passage=sentence,target=evidence(text,sentence),result="contradiction",
                             method="strict_crossing",check=f"The exact crossing at {value} is equality. "
                             "Do not claim a strict advantage at the tie. Check which side is strictly better, "
                             "including in practical advice and other editions.")]
    return []


def inspect(decide,actor,packet):
    files=packet["editions"]
    raw="\n".join(files.values())
    if not (re.search(r"(?i)\b(?:break[- ]?even|payback|derived|crossover|threshold|calculat\w+|"
                      r"per[- ]unit|ratio|net (?:cost|saving\w*))\b|[0-9]\s*[×÷=]",raw)
            and len(numeric._NUMBER.findall(raw))>=3):
        return []
    sources=packet["sources"]
    hints=numeric._input_hints(sources)
    if len(hints)<2:
        return []
    prompt="""Independently reconstruct NEW computed figures from original source quantities.
Prioritize derived decision thresholds and differences for EACH distinct alternative over easy
subtotals or repeated numbers. Reconstruct the relationship and units independently. If comparing
linear totals, solve their equality using the difference in slopes, then check the claimed crossing.
Do not use the reported answer as input. Do not check dates, IDs, direct quotes or hypothetical
examples that need extra inputs. Use one unique exact passage containing the exact displayed value
once. Prefer a full table row. Derive a result with steps like 'sub r4 r2', 'div r1 v1'.
Each step is three tokens: op left right. rN means ref N from source_numbers. vN means result of
step N counting from 1. Only add sub mul div absdiff pct points grow reduce. pct applies percentage
points to an amount. Use nearest for ordinary rounded results, ceil for a minimum whole count,
floor for a maximum whole count. Explain the relation. If none is grounded output calculations=[]."""
    data=dict(sources=sources,source_numbers=hints,editions=files)
    out=[]
    for _ in range(2):
        try:
            reply=ask(decide,actor,prompt,data,Derivations)
        except ValueError:
            data["repair"]="Short exact excerpts. Use only source tokens."
            continue
        for note in reply.calculations:
            try:
                row=compute(note,files,sources,hints)
            except (DecimalException,ValueError,KeyError):
                continue
            if row not in out:
                out.append(row)
        if out or not reply.calculations:
            break
        data["repair"]="Quote the whole unique phrase with the exact numeric token. Check reference indices."
    return out
