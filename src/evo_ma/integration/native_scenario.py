"""Bounded report compiler. Exact rational production, independent Decimal replay on published cells."""
from decimal import Decimal, localcontext
from fractions import Fraction
from hashlib import sha256
import re

from pydantic import BaseModel, ConfigDict, Field
from . import native_numeric as audit
from .native_numeric_consistency import unit_result
from .native_numeric_tables import index_tables
from .native_equations import lower

class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class Phase(Record):
    initialize: list[str] = Field(default_factory=list, max_length=16)
    repeat: str | int = 1
    ops: list[str] = Field(min_length=1, max_length=64)
    columns: list[str] = Field(default_factory=list, max_length=14)
    show: int | None = Field(default=None, ge=0, le=100)
    monitor: str = ""


class Case(Record):
    title: str = Field(min_length=1, max_length=100)
    phases: list[str] = Field(min_length=1, max_length=12)


class ScenarioModel(Record):
    timing: str = Field(min_length=1, max_length=2400)
    inputs: dict[str, str] = Field(min_length=1, max_length=40)
    phases: dict[str, Phase] = Field(min_length=1, max_length=24)
    cases: dict[str, Case] = Field(min_length=1, max_length=8)
    ledger: dict | None = None
    labels: dict[str, str] = Field(default_factory=dict, max_length=64)


def digest(s):
    return sha256(s.encode()).hexdigest()


def _literal(raw):
    return Fraction(raw.replace(",", "").replace("−","-").rstrip("%"))


def _eval(op, a, b):
    if op == "pct":
        return a*b/100
    if op == "gross" and 0 <= b < 100:
        return a*100/(100-b)
    if op in ("grow","reduce"):
        return a*(100+b if op=="grow" else 100-b)/100
    if op == "points":
        return 100*a/b
    if op == "absdiff":
        return abs(a-b)
    if op == "round" and b.denominator==1 and abs(b)<=18:
        scale = Fraction(10)**int(b)
        return (1 if a>=0 else -1)*int(abs(a)*scale+Fraction(1,2))/scale
    if op == "pow" and b.denominator==1 and abs(b)<=100 and (a or b):
        if max(a.numerator.bit_length(),a.denominator.bit_length())*abs(b)>32768:
            raise ValueError("Exponent exceeds the report limit.")
        return a**int(b)
    if op in {"add","sub","mul","div","min","max"}:
        return {"add":Fraction.__add__, "sub":Fraction.__sub__, "mul":Fraction.__mul__,
                "div":Fraction.__truediv__, "min":min, "max":max}[op](a,b)
    raise ValueError(f"Unsupported {op} or invalid arguments. Use the defined operations.")


def _decimal(x):
    return Decimal(x.numerator)/Decimal(x.denominator)


def _format(x, unit):
    cents = _eval("round", x, Fraction(2))
    return format(_decimal(cents), ",.2f") + ("%" if unit=="%" else "")


def _sources(model, sources):
    refs = audit._input_hints(sources)
    inputs, values, units, disclosures, rationale = {}, {}, {}, [], {}
    for key, spec in model.inputs.items():
        if not audit._NAME.fullmatch(key):
            raise ValueError("Use simple variable names.")
        parts = spec.split(maxsplit=2)
        if len(parts)<2 or not re.fullmatch(r"[A-Za-z%$€£¥\u3400-\u9fff]{1,12}",parts[1]):
            raise ValueError(f"{key}: specify '#ref unit' or '?value unit rationale'.")
        token, unit = parts[:2]
        if re.fullmatch(r"#\d{1,2}",token) and 0<int(token[1:])<=len(refs):
            ref = int(token[1:])
            row = refs[ref-1]
            value = row["value"]
            inputs[key] = dict(ref=ref,unit=unit)
            audit._quantity(sources[row["source"]],audit.Operand(unit=unit,source=row["source"],
                            value=value,quote=row["quote"]))
        elif token.startswith("?") and len(parts)==3 and audit._NUMBER.fullmatch(token[1:]):
            value = token[1:]
            if len(value)>32 or len(parts[2])>1200:
                raise ValueError("Use short choices and reasons.")
            if unit=="%" and not value.endswith("%"):
                value += "%"
            suffix = "" if unit in ("count","%") else " "+unit
            line = f"Assumption [{key}] = {value}{suffix}"
            disclosures.append(line)
            rationale[key] = parts[2]
            inputs[key] = dict(source="assumption",value=value,quote=line,unit=unit)
        else:
            raise ValueError(f"{key}: use listed #ID or ?value unit rationale. Derive all intermediate values.")
        if value.endswith("%") != (unit=="%"):
            raise ValueError(f"{key}: use % exactly for percentages.")
        values[key],units[key] = _literal(value),unit
    return inputs,values,units,disclosures,rationale


_WORDS = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split()


def _age(text, start, end):
    return bool(re.match(r"(?i)^[\s-]*(?:years?|months?|weeks?|days?|yrs?)[\s-]+old\b|^\s*[岁歲]",text[end:])
                or re.search(r"(?i)\b(?:aged?|age of|age is|age:)\s*$",text[:start]))


def duration_clues(sources):
    """Supply exact phrases, including word durations that are absent from numeric literal IDs."""
    clues=[]
    words="|".join(_WORDS[1:])
    for text in sources.values():
        for m in re.finditer(r"(?i)(?<![\d.,])\b(\d{1,3}|"+words+r")[\s-]+(?:[a-z]+[\s-]+)?(?:years?|months?|weeks?|days?|hours?|periods?|cycles?)\b",text):
            if not _age(text,*m.span(1)):
                clues.append(dict(periods=m[1].lower(),context=text[max(0,m.start()-28):m.end()+22]))
    return clues[:16]


def _duration(raw, sources, values, units, bindings=None):
    """Resolve a bounded period count. A sub-period split must point back to its total."""
    symbol, _, minus = str(raw).partition("-")
    if minus and not re.fullmatch(r"\d{1,2}",minus):
        raise ValueError("Use a duration name or name-N.")
    if symbol in values and units[symbol]=="count" and values[symbol].denominator==1:
        num, basis = int(values[symbol]), {"input":symbol}
        origin=(bindings or {}).get(symbol,{})
        if "ref" in origin:
            hint=audit._input_hints(sources)[origin["ref"]-1]
            quote=hint["quote"]
            pos=quote.find(hint["value"])
            start=sources[hint["source"]].find(quote)+pos
            if _age(sources[hint["source"]],start,start+len(hint["value"])):
                raise ValueError(f"{symbol} is an age, not an elapsed duration. Use the actual interval from "
                                 f"the source, including words: {duration_clues(sources)[:3]}")
    elif symbol=="1":
        num, basis = 1, {"constant":1}
    else:
        num = (_WORDS.index(symbol) if symbol in _WORDS else
               int(symbol) if re.fullmatch(r"\d{1,3}",symbol) else -1)
        if not 1<=num<=100:
            raise ValueError(f"Unknown period count {symbol}.")
        tokens = [str(num)]+([_WORDS[num]] if num<len(_WORDS) else [])
        matches = [(k,m) for k,v in sources.items() for m in re.finditer(
            r"(?<![\w.])(?:"+"|".join(tokens)+r")(?![\w%]|\.\d)",v,re.I)]
        matches=[(k,m) for k,m in matches if not _age(sources[k],*m.span())]
        if not matches:
            raise ValueError(f"Ground repeat {raw} in requester text, or use a disclosed count input.")
        k, m = matches[0]
        basis = {"source":k, "span":list(m.span()), "literal":m[0]}
    count = num-int(minus or 0)
    if not 1<=count<=100:
        raise ValueError("Require 1 to 100 periods per phase.")
    return count, {**basis,"minus":num-count}


def _clean(s):
    if re.search(r"[|\r\n<>]",s) or not 1<=len(s)<=100:
        raise ValueError("Use short plain headings.")
    return s


def _case(model, case, sources, bundle, tables, budget, *, ledger_rows=None):
    from .native_movement import check_changes
    inputs, initial, units, disclosures, _ = bundle
    state = {**initial, **{k:Fraction(k) for k in ("0","1","100")}}
    units = {**units, **dict.fromkeys(("0","1","100"), "count")}
    stages, checkpoints, exact, monitor, links = [], [], [], [], {}
    displayed, live = 0, {}
    blocks=[]
    for name in case.phases:
        if name not in model.phases:
            raise ValueError(f"Undefined phase {name}.")
        phase = model.phases[name]
        if phase.initialize:
            blocks.append((name+" (initialize)",Phase(ops=phase.initialize)))
        blocks.append((name,phase))
    prior_outputs = {}
    origins = {}
    for name,phase in blocks:
        initializing=name.endswith(" (initialize)")
        inherited={key:{node} for key,node in prior_outputs.items()}
        if not origins:
            origins=inherited
        written=set()
        count,basis = _duration(phase.repeat,sources,initial,bundle[2],inputs)
        show = count if phase.show is None else phase.show
        if not phase.columns:
            show = 0
        if show>count or len(set(phase.columns))!=len(phase.columns):
            raise ValueError(f"{name}: invalid show or duplicate column.")
        budget[0] += count*len(phase.ops)
        if budget[0]>10000:
            raise ValueError("Limit reports to 10000 instructions.")
        if any('internalExpr' in line for line in [*phase.ops,*phase.columns,phase.monitor]):
            raise ValueError('The internalExpr prefix is reserved.')
        rows, ops = [], lower(phase.ops,state)
        tid = f"T{len(tables)+1}" if show else ""
        start = len(stages)+1
        for p in range(1,count+1):
            entry = state.copy()
            for tokens in ops:
                if len(tokens)!=4 or not audit._NAME.fullmatch(tokens[0]):
                    raise ValueError(f"{name}: use 'output op left right': {tokens[:5]}.")
                out, op, left, right = tokens
                for key in (left,right):
                    if key not in state:
                        raise ValueError(f"{name}: undefined {key} in {' '.join(tokens)}. "
                            f"Set initialize=['{key} = existing_variable'] ONCE before ops using a real "
                            "input or prior output. Otherwise correct the reference or remove the unused metric.")
                x = _eval(op,state[left],state[right])
                if max(x.numerator.bit_length(),x.denominator.bit_length())>16384 or abs(x)>=10**50:
                    raise ValueError(f"{name}: excessive magnitude or precision.")
                try:
                    units[out] = unit_result(op, units[left],units[right],left,right)
                except ValueError as exc:
                    raise ValueError(f"{name}: {out} = {op}({left} [{units[left]}], {right} [{units[right]}]). {exc}") from exc
                sources_used = origins.get(left,set()) | origins.get(right,set())
                if (left==right and op in {"sub","div"} or op=="mul" and "0" in (left,right)
                        or op=="pow" and right=="0"):
                    sources_used=set()
                origins[out]=sources_used
                written.add(out)
                state[out] = x
                exact.append(x)
                live[out] = len(exact)
            check_changes(ops, phase.columns, entry, state, units)
            if ledger_rows is not None and not initializing:
                ledger_rows.append(state.copy())
            if phase.monitor:
                if phase.monitor not in written:
                    raise ValueError(f"{name}: recalculate the monitored outcome in each period.")
                if not monitor:
                    displayed = 0
                if phase.monitor not in live:
                    raise ValueError(f"{name}: monitor an assigned variable.")
                monitor.append((live[phase.monitor],state[phase.monitor]>0))
            if p<=show:
                row = [str(displayed+p)]
                for key in phase.columns:
                    if key not in state:
                        raise ValueError(f"{name}: missing column {key}.")
                    row.append(_format(state[key],units[key]))
                rows.append(row)
        if show:
            labels = [_clean(model.labels.get(k,k.replace("_"," ")))+
                      (f" ({units[k]})" if units[k]!="count" else "") for k in phase.columns]
            header = ["Period",*labels]
            tables.append("### "+_clean(case.title)+(" — "+name.replace("_"," ") if len(case.phases)>1 else "")
                          +"\n\n"+"\n".join("| "+" | ".join(r)+" |" for r in
                                              [header,["---"]*len(header),*rows]))
            stages.append(dict(operations=ops, repeat=show, table=tid,
                          columns={str(i):k for i,k in enumerate(phase.columns,2)},
                          units={str(i):units[k] for i,k in enumerate(phase.columns,2)}))
            displayed += show
        if count>show:
            stages.append(dict(operations=ops, repeat=count-show))
        outputs=set(phase.columns or written) & written
        used=set().union(*(origins.get(k,set()) for k in outputs))
        carry=sorted(k for k,node in prior_outputs.items() if node in used)
        if not initializing:
            if prior_outputs and not carry:
                raise ValueError(f"{name}: disconnected phase. Derive outputs from the preceding state "
                                 f"{sorted(prior_outputs)[:18]}, not original values. Independent alternatives "
                                 "belong in separate cases.")
            current={k:live[k] for k in written if not k.startswith("internalExpr")}
            # A pure reporting step can add ratios without replacing the quantities it measured.
            # Preserve only the predecessor versions actually consumed to calculate those ratios.
            if count==1 and all(op=="points" for _,op,_,_ in ops):
                current={**{k:prior_outputs[k] for k in carry},**current}
            prior_outputs=current
            origins={}
        checkpoints.append(dict(phase=name,repeat=count,basis=basis,table=tid,displayed=show,carry=carry,
                            stages=list(range(start,len(stages)+1)),end_step=len(exact),
                            terminal={k:_format(state[k],units[k]) for k in phase.columns}))
    if monitor and "first_positive" in live:
        raise ValueError("first_positive is reserved for the monitored result.")
    for key,node in live.items():
        if key.startswith("internalExpr"):
            continue
        links[key] = dict(value=_format(state[key],units[key]),node=node,unit=units[key])
    if monitor:
        first = next((i for i,(_,hit) in enumerate(monitor,1) if hit),None)
        links["first_positive"] = dict(value=str(first) if first else "none",tested=[n for n,_ in monitor])
    return (dict(inputs=inputs,timing=model.timing,assumptions=disclosures,stages=stages),
            checkpoints, links, exact)


def compile_report(spec,sources,filename,prose=""):
    model = ScenarioModel.model_validate(spec)
    # JSON object key order is not part of the contract. Preserve only explicit sequence order.
    model = model.model_copy(update={"inputs":dict(sorted(model.inputs.items())),
                                     "cases":dict(sorted(model.cases.items()))})
    if not all(audit._NAME.fullmatch(k) for k in [*model.cases,*model.phases]):
        raise ValueError("Use short alphanumeric phase and case IDs starting with a letter.")
    if model.ledger is not None:
        from .native_resource_ledger import lower_plan, verify
        rebuilt=lower_plan(model.ledger,dict(timing=model.timing,inputs=model.inputs),sources)
        if ScenarioModel.model_validate(rebuilt)!=model:
            raise ValueError("Rebuild from the resource ledger before changing any formulas, durations or labels.")
    bundle = _sources(model,sources)
    lines,plans,proofs,links,exact = [],[],{}, {}, []
    budget = [0]
    execution = {}
    with localcontext() as ctx:
        ctx.prec = 70
        programs={}
        for index,(key,case) in enumerate(model.cases.items()):
            caption=f"Case {chr(65+index)}"
            first=len(lines)
            journal=[] if model.ledger is not None else None
            plan, checkpoints, outputs, expected = _case(model,case,sources,bundle,lines,budget,ledger_rows=journal)
            if journal is not None:
                execution[key]=verify(model,sources,bundle,key,journal)
            signature=tuple((p["repeat"],tuple(tuple(s) for s in p["operations"])) for p in plan["stages"])
            if signature in programs:
                raise ValueError(f"{key} repeats the entire calculation for {programs[signature]}. "
                                 "Implement the different condition or merge redundant cases.")
            programs[signature]=key
            for i in range(first,len(lines)):
                lines[i]=lines[i].replace("### ","### "+caption+" — ",1)
            plans.append(plan)
            exact.append(expected)
            proofs[key] = checkpoints
            links.update({key+"."+k:v for k,v in outputs.items()})
        from .native_policy import verify_choices
        verify_choices(sources,execution)
        for alias,source in bundle[0].items():
            value = source.get("value")
            if "ref" in source:
                hint = audit._input_hints(sources)[source["ref"]-1]
                value = hint["value"]
            binding = {"input":alias, "value":value, **source}
            links[alias] = binding
            for case in model.cases:
                links.setdefault(case+"."+alias,binding)
        from .native_case_contract import event_links, reconcile_prose
        for label,quantity in event_links(execution):
            if label in links:
                raise ValueError("Reserved execution label: "+label)
            links[label]=quantity
        # A percentage last written before consumption is not the monitored path's return.
        for key,path in execution.items():
            if path and path[-1].get("demand"):
                for field in ("change_pct","free_change_pct"):
                    old=key+"."+field
                    if old in links and "node" in links[old]:
                        del links[old]
        body, bindings = _explain(prose,links,sources)
        from . import native_decision
        decision = native_decision.compare(execution,links)
        if model.ledger:
            native_decision.check(body,decision)
            for key,path in execution.items():
                costs=[(i,event["cost"]) for i,event in enumerate(path,1) if "movement" in event]
                if (costs and any(e.get("demand") for e in path)
                        and key+".cost" in bindings
                        and not re.search(r"(?i)(?:terminal|final|last) [^.;\n]{0,48}\{\{\s*"+
                                          re.escape(key)+r"\.cost\s*\}\}",prose)
                        and links[key+".cost"]["value"] not in {v for i,v in costs}):
                    raise ValueError(f"{key}.cost is the terminal cycle fee. Cite the actual movement using "
                                     f"{key}.event{costs[0][0]}_cost or describe cycle costs without that tag.")
            from .native_case_contract import check_outcomes
            check_outcomes(body,execution,links)
        reconcile_prose(body,execution)
        events=[]
        gaps=[]
        for index,(key,case) in enumerate(model.cases.items()):
            for entry in execution.get(key,[]):
                if change:=entry.get("first_change"):
                    pct=change["percent"] or "undefined"
                    bindings.update({k:v for k,v in links.items() if v.get("case")==key
                                     and v.get("quantity") in ("delta","after_use","percent")})
                    events.append(f"Case {chr(65+index)} — rate effect alone, excluding planned use: "
                                  f'{change["delta"]} on {change["after_use"]} ({pct}).')
            tag=key+".first_positive"
            if tag in links:
                names=list(dict.fromkeys(model.phases[p].monitor.replace("_"," ") for p in case.phases
                                        if model.phases[p].monitor))
                events.append(f"Case {chr(65+index)} — first positive {'/'.join(names)} period: {links[tag]['value']}.")
                if model.ledger and names==["gap"]:
                    gaps.append(links[tag]["value"])
                bindings[tag]=links[tag]
        if gaps:
            if all(value=="none" for value in gaps):
                events.append("All scheduled draws funded.")
            else:
                events.append("Any gap means incomplete coverage, even in the final period. "
                              "‘None’ means all scheduled draws are funded.")
        if model.ledger:
            events.extend(native_decision.reserve_evidence(decision,sources,body))
            events.extend(native_decision.measured_tradeoffs(decision,sources))
        text = "\n\n".join(part for part in [body,*bundle[3],*events,*lines] if part)
        if len(text)>30000:
            raise ValueError("Reduce table width and use show to print only the requested rows.")
        visible = "\n".join(audit._visible(text))
        tables, cells = index_tables(visible,filename)
        if len(tables)!=len(lines):
            raise ValueError("One indexed table required for every displayed phase.")
        replay = audit._run_plans(plans,filename,sources,visible,tables,cells)
        audit._check_net_dependencies(replay,tables)
        covered = set()
        for key,check,values in zip(model.cases,replay,exact,strict=True):
            for n,(step,x) in enumerate(zip(check["trace"]["steps"],values,strict=True),1):
                reference = _decimal(x)
                if abs(Decimal(step[6])-reference)>max(1,abs(reference))*Decimal("1e-38"):
                    raise ValueError(f"{key} step {n} differs in independent replay.")
            for obs in check["observations"]:
                if not obs["matches"] or obs["cell"] in covered:
                    raise ValueError(f"Check precision or duplicate result at {obs['cell']}.")
                covered.add(obs["cell"])
        if not cells or covered!=cells.keys():
            raise ValueError("Display calculated columns for each case. Every cell must be replayable.")
    return dict(text=text, plans=plans, decision=decision, execution=execution, checkpoints=proofs, links=links, bindings=bindings, reasons=bundle[4],
                cells=len(covered), steps=budget[0])


def _explain(prose,links,sources):
    refs = {}
    def sub(m):
        name = m[1]
        if name not in links:
            raise ValueError(f"Unknown result {name}. Use an exact available tag.")
        refs[name] = links[name]
        return links[name]["value"]
    tags = re.compile(r"\{\{\s*([A-Za-z]\w*(?:\.[A-Za-z]\w*)?)\s*\}\}")
    plain = tags.sub("",prose)
    if re.search(r"[|<>]|\{\{|\}\}|^\s*(?:~~~|```)",plain,re.M):
        raise ValueError("Use prose and valid {{case.variable}} tags only.")
    for m in audit._NUMBER.finditer(plain):
        match = next(((k,v.span()) for k,s in sources.items() for v in audit._NUMBER.finditer(s)
                      if v[0]==m[0]),None)
        if match:
            refs["literal:"+m[0]] = {"source":match[0],"span":list(match[1])}
            continue
        # Only bind a printed result automatically if the exact displayed precision is unambiguous.
        candidates = [k for k,v in links.items() if v["value"]==m[0] and "node" in v]
        choices = [k for k,v in links.items() if "." not in k and v["value"]==m[0]]
        if len(candidates)+len(choices)!=1:
            raise ValueError(f"Unbound number {m[0]}. Use a result tag or refer to a table in words.")
        key=(candidates+choices)[0]
        refs[key]=links[key]
    return tags.sub(sub,prose),refs
