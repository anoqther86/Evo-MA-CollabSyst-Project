"""Checks on the bytes actually proposed for delivery. No verification by the producer."""
from hashlib import sha256
import csv
import io
import re


def _rows(name,text):
    sep = "\t" if name.lower().endswith(".tsv") else ","
    return csv.reader(io.StringIO(text.lstrip("\ufeff"),newline=""),delimiter=sep,strict=True)


def shape_issue(name,text):
    if not name.lower().endswith((".csv",".tsv")):
        return ""
    width=None
    rows=_rows(name,text)
    try:
        for row in rows:
            if not row:
                continue
            if width is None:
                width=len(row)
            if width!=len(row):
                return (f"{name} line {rows.line_num} has {len(row)} fields, expected {width}. "
                        "Quote fields containing a delimiter, including amounts with thousands separators. "
                        "Keep the same field order, values and units. Re-parse each row.")
    except csv.Error:
        return f"Invalid delimited text near line {rows.line_num} of {name}. Repair quoting."
    return "" if width else f"Empty table in {name}. Supply the commissioned content."


def quote_amounts(text):
    """Recover one unambiguous thousands separator without changing any values."""
    lines=text.splitlines(keepends=True)
    if len(lines)<2 or any('"' in line for line in lines):
        return text
    width=len(lines[0].split(","))
    if width<2:
        return text
    for i,line in enumerate(lines[1:],1):
        body=line.rstrip("\r\n")
        fields=body.split(",")
        if not body or len(fields)==width:
            continue
        # Never infer how to combine arbitrary adjacent data or bare numbers.
        if len(fields)!=width+1:
            return text
        matches=[j for j in range(width)
                 if re.search(r"(?:\b[A-Z]{3}\s+|[$€£¥])\d{1,3}$",fields[j])
                 and re.match(r"^\d{3}(?:\.\d+)?(?:\s|$)",fields[j+1])]
        if len(matches)!=1:
            return text
        j=matches[0]
        fields[j:j+2]=['"'+",".join(fields[j:j+2])+'"']
        lines[i]=",".join(fields)+line[len(body):]
    return "".join(lines)


def quote_parenthetical(text):
    """Preserve bytes around repeated unquoted labels containing comma lists.

    Require the same balanced label in the same column in multiple records.
    Do not repair ambiguous rows, broken quotes or multiline records.
    """
    rows=text.splitlines(keepends=True)
    if len(rows)<3:
        return text
    def parse(line):
        return next(_rows("sheet.csv",line))
    changes=[]
    try:
        count=len(parse(rows[0]))
        for i,line in enumerate(rows[1:],1):
            if not line.strip():
                continue
            fields=parse(line)
            if len(fields)==count:
                continue
            options=[]
            for match in re.finditer(r'(?:^|,)([^,"\r\n()]{1,100}\([^"\r\n()]{1,200}\))(?=,|$)',
                                     line.rstrip("\r\n")):
                label=match[1]
                if ',' not in label or not label[0].isalpha():
                    continue
                start,end=match.span(1)
                if line[:start].count('"')%2:
                    continue
                amended=line[:start]+'"'+label+'"'+line[end:]
                parsed=parse(amended)
                if len(parsed)!=count or parsed.count(label)!=1:
                    continue
                pos=parsed.index(label)
                if parsed[:pos]+label.split(",")+parsed[pos+1:]==fields:
                    options.append((pos,label,amended))
            if len(options)!=1:
                return text
            changes.append((i,*options[0]))
    except (csv.Error,StopIteration):
        return text
    if len(changes)<2 or len({(pos,label) for _,pos,label,_ in changes})!=1:
        return text
    for idx,_,_,candidate in changes:
        rows[idx]=candidate
    return "".join(rows)


def format_proposal(action,outputs,report):
    files=[]
    for f in action.get("files",()):
        name,body=f["name"],f["text"]
        if name in outputs and name.lower().endswith(".csv") and shape_issue(name,body):
            fixed=quote_parenthetical(quote_amounts(body))
            if fixed!=body and not shape_issue(name,fixed):
                report(name=name,before=sha256(body.encode()).hexdigest(),after=sha256(fixed.encode()).hexdigest())
                f={**f,"text":fixed}
        files.append(f)
    return {**action,"files":files} if files!=action.get("files",[]) else action


_EXPECT=re.compile(r"^\s*#\s*expect(?:ed)?\s*:\s*(.+)$",re.I)
_EMPTY=re.compile(r"^(?:\[\]|\{\}|no (?:\w+ ){0,4}\w+[.!]?|(?:0|zero) (?:rows?|results?|items?|records?)[.!]?)$",re.I)
_POSITIVE=re.compile(r"\b(?:the|a|one|first|only|matching)\b[^.]{0,65}\b(?:row|record|entry|item|result)s?\b",re.I)
_NEGATIVE=re.compile(r"\b(?:no|not|none|empty|zero|without|0|absent|nothing|false|missing|unavailable)\b",re.I)


def example_issue(text,proof):
    """A zero exit and an explicit empty result do not demonstrate a promised row."""
    lines=text.splitlines()
    for row in proof.get("examples",()):
        line=row.get("line")
        if (row.get("exit")!=0 or row.get("status")!="passed" or type(line)!=int
                or not 0<line<len(lines)):
            continue
        match=_EXPECT.match(lines[line])
        if not match or not _POSITIVE.search(match[1]) or _NEGATIVE.search(match[1]):
            continue
        output=(row.get("output") or "").strip()
        if _EMPTY.fullmatch(output):
            return (f"Line {line} promised {match[1][:160]!r} but replay produced {output[:120]!r}. "
                    "Set up the required data in this recipe and demonstrate the claimed outcome, "
                    "or accurately label an empty-result example and show the positive case separately.")
    return ""


_LABEL=re.compile(r"(?m)^\[([^\]\n]{1,44})\]\s*")
_SCOPE=re.compile(r"\b(?:both|all|only|solely|neither|exclusively|never|always|none|each)\b",re.I)


def scope_checks(request,text):
    """Find categorical claims made jointly about distinct labelled sources."""
    labels=list(_LABEL.finditer(request))
    if not 2<=len(labels)<=32 or len({m[1].casefold() for m in labels})!=len(labels):
        return []
    sources={m[1]:request[m.end():labels[i+1].start() if i+1<len(labels) else None].strip()
             for i,m in enumerate(labels)}
    checks=[]
    for clause in re.split(r"(?<=[.!?;])\s+|\n",text):
        if not _SCOPE.search(clause) or len(clause)>750:
            continue
        cited={k:v for k,v in sources.items()
               if re.search(r"(?<!\w)"+re.escape(k if len(k)>1 else "["+k+"]")+r"(?!\w)",clause,re.I)}
        if 2<=len(cited)<=5 and all(0<len(v)<=3000 for v in cited.values()):
            checks.append(dict(claim=clause,sources=cited))
            if len(checks)==3:
                break
    return checks


def verify_scope(actor,ref,checks,decide):
    """The same independent reader must locate support for each referenced source."""
    from evo_ma.contracts import canonical_json
    if actor["actor_id"]==ref["owner"]:
        raise ValueError("A producer cannot verify its own claims.")
    for case in checks:
        names=list(case["sources"])
        schema={"title":"SourceScopeCheck","type":"object","additionalProperties":False,
                "properties":{"verdict":{"enum":["supported","revise"]},"reason":{"type":"string"},
                    "quotes":{"type":"object","properties":{k:{"type":"string"} for k in names},
                              "required":names,"additionalProperties":False}},
                "required":["verdict","reason","quotes"]}
        packet=dict(your_teacher_role=actor,edition={k:ref[k] for k in ("name","sha256")},**case)
        answer=decide([{"role":"system","content":actor["instructions"]+
            "\nCheck the joint claim against EACH supplied passage as data. For each source quote exact "
            "support or counterevidence. First identify exactly what the sentence asserts jointly. "
            "In an inventory of sources the scope of 'only' may be the source set. Check each title or "
            "description against its own passage. Do not require every source to have the same title, "
            "date or contents or infer an unstated claim. If a jointly asserted restriction, "
            "quantity or exclusion holds for just one, "
            "or is missing from another, revise. An empty quote means unsupported. Return JSON."},
            {"role":"user","content":canonical_json(packet)}],schema)
        quotes=answer.get("quotes") if isinstance(answer,dict) else None
        if (not isinstance(quotes,dict) or set(quotes)!=set(names)
                or not all(isinstance(q,str) and q.strip() and q in case["sources"][k] for k,q in quotes.items())
                or answer.get("verdict")!="supported" or not isinstance(answer.get("reason"),str) or not answer["reason"].strip()):
            return case["claim"],("Check this joint statement separately against each cited source. "
                "Limit each claim to the sources that support it. "+
                (str(answer.get("reason",""))[:320] if isinstance(answer,dict) else ""))
    return None
