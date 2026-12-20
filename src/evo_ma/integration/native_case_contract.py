"""Compare an executable schedule to dated requirements collected before production."""
from .native_scenario import _duration, _sources


"""Validate equal background rates when only the initial event should differ."""
def check_background(plan, sources, values, refs):
    import re
    from .native_scenario import _duration
    # Require a source-defined exception scoped to a first cycle. A scheduled
    # permanent rate change or multiple exceptions do not meet this condition.
    clause = re.compile(
        r"\b(?:as (?:in )?|(?:the )?same as |identical to )(?:the )?"
        r"(?:base(?:line)?|normal|ordinary|reference)(?: case| scenario| path)?"
        r"\s*,?\s*(?:except(?: that| for)?|apart from|but only)\b([^.;\n]+(?:\.\d+[^.;\n]*)*)", re.I)
    exceptions = [m[1] for m in clause.finditer(sources.get("task",""))]
    if len(exceptions)!=1 or not re.search(
            r"\bfirst(?:[ -]\w+){0,2}[ -](?:period|cycle|day|week|month|quarter|year|round)\b",
            exceptions[0],re.I):
        return
    if re.search(r"\b(?:and|also|thereafter|onward\w*|following|then|subsequent\w*|remaining|later|from)\b",
                 exceptions[0],re.I):
        return
    if any(re.search(r"\b(?:change|instead|replace|override|thereafter|subsequent|afterwards|growth)\b",
                     s,re.I) for key,s in sources.items() if key.startswith("answer")):
        return

    def background(e):
        return {pool:values.get(e.growth.get(pool),0)-values.get(e.decline.get(pool),0)
                for pool in plan.order}
    def match(path):
        def duration(e):
            return _duration(e.periods,sources,values,
                             {k:r["unit"] for k,r in refs.items()},refs)[0]
        def bindings(d):
            return tuple(sorted((k,values[v]) for k,v in d.items()))
        return tuple((duration(e), values.get(e.demand), values.get(e.escalate,0),
                      bindings(e.targets),bindings(e.release)) for e in path.intervals
                     if e.demand or e.growth or e.decline or e.first_decline)
    clean = [p for p in plan.cases.values() if not any(e.first_decline for e in p.intervals)]
    for key,path in plan.cases.items():
        if not any(e.first_decline for e in path.intervals):
            continue
        schedule=match(path)
        peers=[p for p in clean if match(p)==schedule]
        if not peers:
            continue
        def timed(p):
            return [e for e in p.intervals if e.demand or e.growth or e.decline or e.first_decline]
        for index,e in enumerate(timed(path)):
            if not e.first_decline or schedule[index][0]<=1:
                continue
            bases=[timed(p)[index] for p in peers]
            rates=background(bases[0])
            if not all(background(b)==rates for b in bases):
                continue
            for pool,rate in background(e).items():
                if rate!=rates[pool]:
                    example=bases[0]
                    alias=example.growth.get(pool) or example.decline.get(pool) or "no regular change"
                    raise ValueError(f"{key}: only the FIRST cycle is exceptional. Reuse the regular "
                                     f"baseline rate for {pool} ({alias}) after that cycle. "
                                     "Do not substitute an escalation or a different ongoing rate. "
                                     "Keep first_decline as the one-time override.")


def used_inputs(plan):
    used={plan.total,plan.reserve,*plan.shares.values(),*plan.friction.values()}
    for path in plan.cases.values():
        for e in path.intervals:
            used.update([str(e.periods).partition("-")[0],e.demand,e.escalate])
            for field in (e.targets,e.release,e.growth,e.decline,e.first_decline):
                used.update(field.values())
    return used


def explicit_delay(sources):
    """A single elapsed interval followed by recurrent use in the same units."""
    import re
    from .native_scenario import _WORDS
    matches=set()
    pattern=(r"\bin\s+(\d{1,3}|"+"|".join(_WORDS[1:])+r")\s+"
             r"(years?|months?|weeks?|days?|cycles?|periods?)\s*,?\s+(?:and\s+)?then\s+"
             r"(?:begin\s+|start\s+)?(?:withdraw|consume|spend|draw|pay|use|disburse|deliver)\w*\b")
    for s in sources.values():
        for m in re.finditer(pattern,s,re.I):
            unit=m[2].casefold().rstrip("s")
            if re.search(r"\bfor\s+(?:(?:about|roughly|around)\s+)?(?:\d{1,3}|"+
                         "|".join(_WORDS[1:])+r")\s+"+unit+r"s?\b",s[m.end():m.end()+260],re.I):
                token=m[1].lower()
                matches.add(int(token) if token.isdigit() else _WORDS.index(token))
    return next(iter(matches)) if len(matches)==1 else None


def check_periods(spec,sources,checks):
    """Only use unambiguous precommitted intervals. Never use display counts for execution."""
    from .native_resource_ledger import Ledger
    from .native_scenario_flow import ModelInputsView
    plan=Ledger.model_validate(spec["ledger"])
    model=ModelInputsView(inputs=spec["inputs"],timing=spec["timing"])
    refs,values,units,_,_=_sources(model,sources)
    required={}
    for note in checks:
        for row in note.get("constraints",[]):
            tag=row.get("stage")
            if tag in ("preparation","consumption") and row.get("periods"):
                from .native_scenario import duration_clues, _WORDS
                # A reviewer cannot convert a number on another line into a schedule.
                value=row["periods"]
                tokens={str(value)}
                if type(value) is int and 0<value<len(_WORDS):
                    tokens.add(_WORDS[value])
                if (row["quote"] and row["quote"] in sources.get(row["source"],"")
                        and any(h["periods"] in tokens for h in duration_clues({"q":row["quote"]}))):
                    required.setdefault(tag,set()).add(row["periods"])
    if delay:=explicit_delay(sources):
        required["preparation"]={delay}
    peers={(k,rate) for path in plan.cases.values() for e in path.intervals
           if e.demand for k,rate in e.first_decline.items()}
    for key,case in plan.cases.items():
        if not any(e.demand for e in case.intervals):
            if required.get("consumption") and not plan.reserve:
                raise ValueError(f"{key} lacks the independently requested consumption stage.")
            continue
        observed=dict(preparation=0,consumption=0)
        for i,e in enumerate(case.intervals):
            if (not e.demand and e.first_decline and peers.intersection(e.first_decline.items())
                    and any(f.demand for f in case.intervals[i+1:])
                    and not (len(e.repeated_rate_quote)>=6 and any(e.repeated_rate_quote in v for v in sources.values()))):
                raise ValueError(f"{key}: the same shock precedes use here but follows use in a peer. "
                                 "Align matched timelines. Put first_decline in the recurring demand interval, "
                                 "or cite the distinct earlier event in repeated_rate_quote.")
            count,_=_duration(e.periods,sources,values,units,refs)
            if e.demand:
                observed["consumption"]+=count
            elif not observed["consumption"] and (e.growth or e.decline or e.first_decline):
                observed["preparation"]+=count
        for stage,possibilities in required.items():
            if len(possibilities)==1 and observed[stage] not in possibilities:
                raise ValueError(f"{key} executes {observed[stage]} {stage} periods. A source-backed "
                                 f"independent check requires {next(iter(possibilities))}. "
                                 "Count full cycles once, independently of displayed rows.")


def paired_controls(plan,task):
    """Complete an explicitly requested unchanged comparison by omitting transfers only."""
    import re
    from .native_resource_ledger import Pathway
    if plan.reserve or not all(any(e.demand for e in c.intervals) for c in plan.cases.values()):
        return
    if not any(re.search(r"\b(?:both|each|all|two)\s+(?:cases|scenarios|conditions|environments)\b",line)
               and re.search(r"\b(?:current|existing|original|unchanged)\b",line)
               and re.search(r"\b(?:adjustment|proposal|adjusted|proposed|alternative|revised)\b",line)
               and not re.search(r"\b(?:not|exclude|except|only|without)\b",line)
               for line in re.split(r"(?<=[.!?])\s+|\n+",task.lower())):
        return
    import json
    controls=set()
    changed={}
    for key,path in plan.cases.items():
        reference=[e.model_copy(update={"targets":{},"release":{}}) for e in path.intervals
                   if e.demand or e.growth or e.decline or e.first_decline]
        signature=json.dumps([e.model_dump(exclude={"rows","repeated_rate_quote"}) for e in reference],
                             sort_keys=True)
        if any(e.targets or e.release for e in path.intervals):
            changed[signature]=(key,reference)
        else:
            controls.add(signature)
    if len(changed)<2 or controls-changed.keys():
        raise ValueError("Compare unchanged and changed policies under each requested condition. "
                         "Give the changed policy in each environment with identical demand horizons. "
                         "The matching no-transfer paths can be generated from these.")
    for signature,(key,events) in changed.items():
        if signature in controls:
            continue
        if len(plan.cases)>=8:
            raise ValueError("Leave room for the requested unchanged comparisons within eight paths.")
        name=next("control"+s for s in "ABCDEFGH" if "control"+s not in plan.cases)
        plan.cases[name]=Pathway(title=f"Unchanged, conditions of {key[:40]}",intervals=events)


def option_shortfalls(decision):
    """Return diagnostics only when all proposed transfers miss a confirmed constraint."""
    from decimal import Decimal
    issues=[]
    for row in decision["cases"].values():
        if not row["changed"] or not row.get("reserve_totals"):
            continue
        misses=[]
        if Decimal(row["surplus"].replace(",",""))<0:
            misses.append("after-cost reserve surplus "+row["surplus"])
        for field,check in row.get("reserve_checks",{}).items():
            if check["loss_vs_reference"]=="above":
                misses.append(field+" "+row[field]+" exceeds loss limit "+check["reference"]+"%")
        if not misses:
            return []
        issues.append(row["model_key"]+" "+", ".join(misses))
    return issues


def event_links(execution):
    """Expose event-local quantities without letting later operations replace their values."""
    for case,records in execution.items():
        for n,event in enumerate(records,1):
            prefix=f"{case}.event{n}_"
            facts={}
            if "movement" in event:
                facts.update({"move_"+k:v for k,v in event["movement"].items()})
                facts.update(cost=event["cost"],before=event["before"])
            facts.update(event.get("first_change",{}))
            if path:=event.get("market_path"):
                from decimal import Decimal
                facts["drawdown_pct"]=format(Decimal(path["loss_pct"]),".2f")+"%"
            for role,amount in facts.items():
                if amount is not None:
                    yield prefix+role,dict(value=amount,event=n,case=case,quantity=role)


def check_outcomes(body,execution,links):
    """Enforce unambiguous single-case assertions, including the final demand date."""
    import re
    for sentence in re.split(r"(?<=[.!?])\s+|\n+",body):
        if re.search(r"(?i)\b(?:combin\w*|includ\w*|reflect\w* both)\b.{0,40}"
                     r"\b(?:withdrawals|spending|draws|consumption)\b",sentence):
            for events in execution.values():
                for event in events:
                    pct=event.get("first_change",{}).get("percent")
                    if pct and pct.lstrip("-") in sentence and not re.search(
                            r"(?i)\b(?:not|without|exclude\w*)\b.{0,30}(?:include|combin|reflect)",sentence):
                        raise ValueError("Event change measures rate effects alone after planned use. "
                                         "Use the measured percentage and compare against the applicable limit.")
        labels=re.findall(r"\b[Cc]ase\s+([A-H])\b",sentence)
        if len(labels)!=1:
            continue
        index=ord(labels[0])-65
        if index>=len(execution):
            continue
        gap=links.get(list(execution)[index]+".first_positive",{}).get("value")
        if gap and gap!="none" and re.search(
                r"(?i)\b(?:lasts|covers|funds|survives|sustains|meets)\s+(?:the\s+)?(?:full|entire|all)\b"
                r"|\b(?:no|without (?:a|any))\s+(?:positive )?(?:gap|shortfall|unmet demand)\b",sentence):
            raise ValueError(f"Case {labels[0]} has unmet demand in period {gap}. "
                             "A gap even in the final period means the full schedule is not funded.")


def reconcile_prose(body,execution):
    """Reject explicit fixed-amount assertions unsupported by *any* executed movement."""
    from decimal import Decimal
    import re
    moves=[e for path in execution.values() for e in path if "movement" in e]
    if not moves:
        return
    def number(x):
        return abs(Decimal(x.replace(",","")))
    actual={number(d) for e in moves for d in e["movement"].values()}
    # A target share and the fraction released from an existing pool use
    # different denominators. Reject only named, non-hypothetical claims.
    for clause in re.split(r"(?<=[.!?;])\s+|\n+",body):
        if re.search(r"(?i)\b(?:not|no|if|instead of|rather than|hypothetical)\b",clause):
            continue
        for pool in {k for e in moves for k in e.get("released_pct_of_own_pool",{})}:
            pattern=(r"\b(?:sell(?:s|ing)?|sold|mov(?:e[sd]?|ing)|shift(?:s|ed|ing)?|"
                     r"transfer(?:s|red|ring)?|releas(?:e[sd]?|ing))\s+(\d+(?:\.\d+)?)\s*%\s+of\s+"
                     r"(?:(?:the|existing|current|its)\s+)*"+re.escape(pool).replace("_",r"[ _-]")+
                     r"(?:\s+(?:holdings?|balance|pool|sleeve))?(?=\s+(?:to|into|at|on|for|from)\b|[.,;:]|$)")
            for match in re.finditer(pattern,clause,re.I):
                choices={e["released_pct_of_own_pool"][pool] for e in moves
                         if pool in e.get("released_pct_of_own_pool",{})}
                if all(abs(number(p.rstrip("%"))-number(match[1]))>Decimal("0.01") for p in choices):
                    raise ValueError(f"Fraction removed from {pool} differs from execution {sorted(choices)}. "
                                     "A target percentage of TOTAL is not the percentage sold from one pool. "
                                     "Describe the target weight or the signed movement instead.")
    units="|".join(re.escape(e["unit"]) for e in moves)
    for match in re.finditer(r"\b(?:transfe(?:r|rred|rring)|mov(?:e|ed|ing)|shift(?:ed|ing)?|"
                             r"releas(?:e|ed|ing)|sell|sold|buy|bought)(?:s)?\s+(?:of\s+)?"
                             r"(?:"+units+r")\s*([+-]?\d[\d,]*(?:\.\d+)?)(?![\d%])",body,re.I):
        if number(match[1]) not in actual:
            raise ValueError("Stated movement differs from every executed transfer. "
                             "Use the signed event movement tag or describe the target share.")
