"""Lower an optional, author-declared resource ledger to the bounded report language.

Independent state simulation below operates on the declaration, never the emitted formulas.
There are no requester-specific quantities, units, names, event paths or ordering heuristics.
"""
from fractions import Fraction
import re

from pydantic import Field
from .native_scenario import Record, _duration, _sources


class Interval(Record):
    periods: int | str = 1
    rows: int | None = Field(default=None, ge=0, le=100)
    targets: dict[str,str] = Field(default_factory=dict)
    release: dict[str,str] = Field(default_factory=dict)
    demand: str = ""
    escalate: str = ""
    growth: dict[str,str] = Field(default_factory=dict)
    decline: dict[str,str] = Field(default_factory=dict)
    first_decline: dict[str,str] = Field(default_factory=dict)
    repeated_rate_quote: str = Field(default="", max_length=180)


class Pathway(Record):
    title: str = Field(min_length=1,max_length=80)
    intervals: list[Interval] = Field(min_length=1,max_length=8)


class Ledger(Record):
    total: str
    shares: dict[str,str] = Field(min_length=2,max_length=5)
    order: list[str] = Field(min_length=2,max_length=5)
    friction: dict[str,str] = Field(default_factory=dict)
    reserve: str = ""
    cases: dict[str,Pathway] = Field(min_length=1,max_length=8)


GUIDE = """Build the declared resource ledger. Every rate and quantity must be a VARIABLE NAME.
First distinguish types of time:
- A future deadline is not a repetition count. A protected amount due once belongs ONLY in reserve.
  To test its availability, use NO demand. Apply a one-off change via decline with periods=1.
  Cover is measured after that change before delivery. Show the final result (rows=1).
  With reserve, use periods=1 unless a verbatim repeated_rate_quote explicitly grounds a recurring
  rate per period. The time to a due date is NOT such a rate. No extra interval for elapsed time unless
  the request states a change during every period. A fall is NEVER growth.
- For recurring consumption use demand. Include ALL preparation cycles before the first demand.
  Use preparation for common intervals once. It is automatically prepended to EVERY path.
  A word duration like "twelve" is allowed. Apply ordinary growth during preparation when specified.
  Then continuous demand runs for the full duration, with rows limiting display ONLY.
- For a FIXED quantity moved from a pool to the buffer, use release={pool:amount_variable}
  at interval entry BEFORE demand, instead of targets. Each gross release is charged once.
  A ratio is a destination, never a fixed amount or a percentage-point change. A target and a
  release are mutually exclusive. Every chosen quantity must actually be used by the ledger.
  To compare multiple policies under a common external event, use distinct targets in each path
  and the identical event. Never encode the policy only in a title or explanatory text.
- Do not reuse the original proportions as new targets. Supply a changed share for at least one
  non-buffer pool if a change is requested. Choose amounts with margin after all fees and losses.
  For an independent choice missing from variables use new_shares={"trialRate":"45 % policy target"}.
  Never place buffer in targets. Use a new rate name in targets, not the literal percentage.
total names the initial quantity. shares maps new short pool names to original percentage variables
summing to 100%. order lists every pool, immediately available buffer FIRST then draw priority.
friction maps each chargeable non-buffer pool to its percent transfer fee. Omit uncharged pools.
reserve optionally names a fixed protected quantity to compare against buffer, never a recurring draw.
cases maps short IDs to {title,intervals:[...]}. One path per requested combination, each starts
at the original split. Opening quantities and shares appear automatically. Do not add an unchanged
path just to show opening values. An interval supports:
periods = full count from request (digits or English word or count variable, default 1).
rows = number of first periods displayed, 0 hides preparation. Keep long hidden tails in periods.
targets = optional NEW shares of non-buffer pools as fraction in percent of total BEFORE fees,
once on interval entry. Do NOT place different targets in shared preparation. Idle holding time alone needs no repeated operations. Omit buffer, which absorbs transfers and costs. Untargeted pools stay fixed.
demand = optional initial amount per period consumed at START, escalate = percent increase next period.
Covers demand from buffer then other pools, debiting charges on gross quantities released.
growth and decline map pools to end-period rate names, each cycle. Omit zero changes.
first_decline overrides growth or decline ONCE in the first cycle only. Use positive magnitudes.
A path may have any mix of intervals. Keep preparation, changes and consumption in correct order.
Generic examples of individual fields:
preparation=[{"periods":"twelve","rows":0,"growth":{"silo":"gain"}}]
a recurring interval={"periods":"season","rows":3,"targets":{"silo":"trialRate"},"demand":"usage",
"escalate":"increase","growth":{"silo":"gain"},"first_decline":{"silo":"damage"}}
a nonrecurring interval={"targets":{"silo":"trialRate"},"decline":{"silo":"damage"}}
Use literal_inputs to recover actual durations from source. Do not copy example values.
Only paths with future events require a separate case. All cases display opening quantities."""


def _total(terms):
    return " + ".join(terms)


def _validate(plan, values, units):
    names = set(plan.order)
    if len(names)!=len(plan.order) or names!=plan.shares.keys():
        raise ValueError("Draw order must name every pool exactly once.")
    if any(not re.fullmatch("[a-zA-Z][a-zA-Z0-9_]{0,17}",k) for k in names):
        raise ValueError("Use short pool labels.")
    def require(key, unit, limit=None):
        if key not in values or units[key]!=unit or values[key]<0 or (limit is not None and values[key]>limit):
            raise ValueError(f"Invalid input {key}. Need a nonnegative {unit} variable within range.")
        return values[key]
    u=units.get(plan.total)
    if u in (None,"%") or not require(plan.total,u):
        raise ValueError("Choose a positive declared total quantity.")
    if sum(require(k,"%",100) for k in plan.shares.values())!=100:
        raise ValueError("Opening shares must sum to 100%.")
    if plan.reserve and require(plan.reserve,u)>=values[plan.total]:
        raise ValueError("Protected portion must leave a positive remainder.")
    for k,v in plan.friction.items():
        if k not in plan.order[1:] or require(v,"%",100)>=100:
            raise ValueError("Friction only applies to named non-buffer pools and must be below 100%.")
    for path in plan.cases.values():
        for item in path.intervals:
            if item.release and item.targets:
                raise ValueError("Separate a fixed release from a target rebalance.")
            for pool,x in item.release.items():
                if pool not in plan.order[1:] or not require(x,u):
                    raise ValueError("A fixed release must come from a non-buffer pool and be positive.")
            if item.demand:
                require(item.demand,u)
                if plan.reserve and item.demand==plan.reserve:
                    raise ValueError("Do not deduct the protected quantity. Use reserve for one-time coverage. "
                                     "Remove demand and execute each independent shock just once.")
            if item.escalate:
                if not item.demand:
                    raise ValueError("Escalation requires demand.")
                require(item.escalate,"%")
            if not any([item.demand,item.targets,item.release,item.growth,item.decline,item.first_decline]):
                raise ValueError("No event. Opening quantities are already displayed.")
            if set(item.growth)&set(item.decline):
                raise ValueError("Select one regular rate per pool.")
            for costs in [item.targets,item.growth,item.decline,item.first_decline]:
                if costs.keys()-names:
                    raise ValueError("Rates and targets must be keyed by pool.")
                for k in costs.values():
                    require(k,"%",None if costs is item.growth else 100)
            if plan.order[0] in item.targets:
                raise ValueError("Omit the buffer target. It settles movements and all fees.")
            if sum(values[x] for x in item.targets.values())>100:
                raise ValueError("Targets exceed total.")


def lower_plan(raw,basis,sources):
    plan=Ledger.model_validate(raw)
    from .native_scenario_flow import ModelInputsView
    model=ModelInputsView.model_validate(basis)
    bound,values,units,_,_=_sources(model,sources)
    _validate(plan,values,units)
    from .native_case_contract import used_inputs, check_background
    check_background(plan,sources,values,bound)
    # Never let an idle amount appear as a disclosed operation or linked outcome.
    unused=set(model.inputs)-used_inputs(plan)
    orphan=[k for k in sorted(unused) if model.inputs[k].startswith("?") and units[k]==units[plan.total]]
    if orphan:
        raise ValueError("Unused policy amount "+", ".join(orphan)+". Use release for a fixed movement "
                         "or rebuild with only the target shares actually applied.")
    pools=plan.order
    buffer=pools[0]
    def bal(k):return "held_"+k
    def share(k):return "share_"+k
    held=[bal(k) for k in pools]
    shares=[share(k) for k in pools]
    def summarize():
        return ["balance = "+_total(held)]+[f"{share(k)} = points({bal(k)}, balance)" for k in pools]
    phases={"opening":dict(ops=[f"{bal(k)} = pct({plan.total}, {plan.shares[k]})" for k in pools]+summarize(),
                           columns=held+shares+["balance"])}
    cases={}
    for idx,(key,path) in enumerate(sorted(plan.cases.items())):
        route=["opening"]
        def emit(ops,cols,**kwargs):
            name=f"path{chr(65+idx)}_step{len(route)}"
            phases[name]=dict(ops=ops,columns=cols,**kwargs)
            route.append(name)
        for item in path.intervals:
            n,_=_duration(item.periods,sources,values,units,bound)
            display=n if item.rows is None else item.rows
            if display>n:
                raise ValueError("Display cannot exceed interval duration.")
            if item.targets or item.release:
                ops=["basis = "+_total(held)]
                deltas=[]
                fees=[]
                for k in pools[1:]:
                    if k in item.release:
                        ops.append(f"goal_{k} = {bal(k)} - {item.release[k]}")
                    elif k in item.targets:
                        ops.append(f"goal_{k} = pct(basis, {item.targets[k]})")
                    else:
                        continue
                    ops.append(f"move_{k} = goal_{k} - {bal(k)}")
                    deltas.append("move_"+k)
                    if k in plan.friction:
                        ops.append(f"charge_{k} = pct(absdiff(goal_{k}, {bal(k)}), {plan.friction[k]})")
                        fees.append("charge_"+k)
                    ops.append(f"{bal(k)} = goal_{k}")
                if fees:
                    ops.append("cost = "+_total(fees))
                ops.append(f"{bal(buffer)} = {bal(buffer)} - ("+_total(deltas)+")"+(" - cost" if fees else ""))
                cols=held+shares+["balance"]+(["cost"] if fees else [])
                if len(cols)+len(deltas)<=14:
                    cols.extend(deltas)
                emit(ops+summarize(),cols)
            if not any([item.demand,item.growth,item.decline,item.first_decline]):
                # A targets-only interval declares a single move at entry. A hidden idle
                # span with no demand or rate changes has no state transitions to emit.
                if n!=1 and display:
                    raise ValueError("Display a transfer once. Use rows=0 for an idle holding span.")
                continue
            segments=[(n,item.periods,display)]
            if item.first_decline and n>1:
                if "-" in str(item.periods):
                    raise ValueError("Use the full count for first-cycle overrides.")
                segments=[(1,1,min(display,1)),(n-1,str(item.periods)+"-1",max(0,display-1))]
            for seg,(_,repeat,show) in enumerate(segments):
                ops,cols,init=[],[],[]
                if item.demand:
                    if seg==0:init.append(f"scheduled = {item.demand}")
                    ops.extend(["due = scheduled","gap = due"])
                    fees=[]
                    for k in pools:
                        rate=plan.friction.get(k)
                        cap=f"gross(gap, {rate})" if rate else "gap"
                        ops.extend([f"draw_{k} = min({bal(k)}, {cap})", f"{bal(k)} = {bal(k)} - draw_{k}"])
                        if rate:
                            ops.append(f"fee_{k} = pct(draw_{k}, {rate})")
                            fees.append("fee_"+k)
                        received=f"reduce(draw_{k}, {rate})" if rate else f"draw_{k}"
                        ops.append(f"gap = max(0, gap - {received})")
                    if fees:ops.append("cost = "+_total(fees))
                    if item.escalate:ops.append(f"scheduled = grow(due, {item.escalate})")
                    cols=["due",*["draw_"+k for k in pools]]+(["cost"] if fees else [])+["gap"]
                if item.demand and item.first_decline and not seg:
                    ops.append("before_shock = "+_total(held))
                for k in pools:
                    shock=item.first_decline.get(k) if not seg else None
                    rate=shock or item.decline.get(k) or item.growth.get(k)
                    if rate:
                        fn="reduce" if shock or k in item.decline else "grow"
                        ops.append(f"{bal(k)} = {fn}({bal(k)}, {rate})")
                ops.append("balance = "+_total(held))
                cols.extend(held+["balance"])
                if item.demand and item.first_decline and not seg:
                    ops.append("shock_change = balance - before_shock")
                if not item.demand:
                    ops.append(f"change_pct = points(balance - {plan.total}, {plan.total})")
                    cols.append("change_pct")
                    if plan.reserve:
                        ops.extend([f"surplus = {bal(buffer)} - {plan.reserve}",
                              f"free_change_pct = points(balance - {plan.total}, {plan.total} - {plan.reserve})"])
                        cols.extend(["surplus","free_change_pct"])
                emit(ops,cols,initialize=init,repeat=repeat,show=show,monitor="gap" if item.demand else "")
        cases[key]=dict(title=path.title,phases=route)
    used={line.partition("=")[0].strip() for phase in phases.values() for line in phase["ops"]+phase.get("initialize",[])}
    # Shield source names from the generated state namespace without losing input provenance.
    renames={}
    for key in sorted(used & values.keys()):
        alt="calc_"+key
        if alt in used or alt in values or len(alt)>40:
            raise ValueError("Rename input "+key)
        renames[key]=alt
    if renames:
        # Only source names are remapped. Bindings, choices and references must stay unambiguous.
        moved={renames.get(k,k):v for k,v in basis["inputs"].items()}
        def mapped(d):return {k:renames.get(x,x) for k,x in d.items()}
        plan.total=renames.get(plan.total,plan.total)
        plan.reserve=renames.get(plan.reserve,plan.reserve)
        plan.shares=mapped(plan.shares)
        plan.friction=mapped(plan.friction)
        for path in plan.cases.values():
            for event in path.intervals:
                event.periods=renames.get(event.periods,event.periods)
                event.demand=renames.get(event.demand,event.demand)
                event.escalate=renames.get(event.escalate,event.escalate)
                for field in ("targets","release","growth","decline","first_decline"):
                    setattr(event,field,mapped(getattr(event,field)))
        return lower_plan(plan.model_dump(),{**basis,"inputs":moved},sources)
    return {**basis,"cases":cases,"phases":phases,"ledger":plan.model_dump(exclude_defaults=True)}

def verify(model,sources,bundle,key,record):
    """Rebuild each period from constraints alone. Never trust an aggregate that balances by accident."""
    plan=Ledger.model_validate(model.ledger)
    _,v,u,_,_=bundle
    _validate(plan,v,u)
    path=plan.cases[key]
    buffer,*others=plan.order
    state={k:v[plan.total]*v[x]/100 for k,x in plan.shares.items()}
    rates={k:v[r]/100 for k,r in plan.friction.items()}
    rows=iter(record)
    def inspect(expected):
        row=next(rows,None)
        if row is None or any(row.get(k)!=x for k,x in expected.items()):
            raise ValueError("Resource ledger differs from the declared transition or time schedule.")
        if min(state.values())<0:
            raise ValueError("Insufficient settlement balance after charges. Leave more in the buffer.")
        if any(row.get("held_"+k)!=x for k,x in state.items()) or row.get("balance")!=sum(state.values()):
            raise ValueError("Closing quantities must reconcile individually as well as in total.")
    inspect({"share_"+k:v[s] for k,s in plan.shares.items()})
    # Derive an execution record independently, without reading any prose, title or formula.
    from .native_scenario import _format
    unit=u[plan.total]
    def fmt(x):return _format(x,unit)
    from .native_policy import MarketPath, needs_path
    market=MarketPath() if needs_path(sources) else None
    timeline=[]
    # Accumulate on unrounded quantities independently of the generated operations.
    transfer_fees=rate_delta=Fraction()
    for event in path.intervals:
        if event.targets or event.release:
            start=sum(state.values())
            targets={k:start*v[ref]/100 for k,ref in event.targets.items()}
            targets.update({k:state[k]-v[ref] for k,ref in event.release.items()})
            changes={k:x-state[k] for k,x in targets.items()}
            opening={k:fmt(x) for k,x in state.items()}
            released={k:_format(-100*d/state[k],"%") for k,d in changes.items() if state[k] and d<0}
            toll=sum(abs(x)*rates.get(k,0) for k,x in changes.items())
            transfer_fees+=toll
            state.update(targets)
            state[buffer]=start-toll-sum(state[k] for k in others)
            expected={"move_"+k:d for k,d in changes.items()}
            expected.update({"share_"+k:100*x/(start-toll) for k,x in state.items()})
            if rates.keys()&targets.keys():expected["cost"]=toll
            inspect(expected)
            timeline.append(dict(event="release" if event.release else "rebalance",before=fmt(start),
                                 movement={k:fmt(d) for k,d in changes.items()},cost=fmt(toll),unit=unit,
                                 gross_movement=fmt(sum(abs(d) for d in changes.values())),
                                 policy=event.release or event.targets, opening=opening,
                                 released_pct_of_own_pool=released,
                                 target_pct_of_total={k:_format(v[ref],"%") for k,ref in event.targets.items()}))
        if not any([event.demand,event.growth,event.decline,event.first_decline]):continue
        duration,_=_duration(event.periods,sources,v,u,bundle[0])
        amount=v.get(event.demand,Fraction())
        timeline.append(dict(event="consume_then_change" if event.demand else "change",periods=duration,
                             demand=event.demand,escalation=event.escalate,growth=event.growth,
                             decline=event.decline,first_decline=event.first_decline,
                             opening={k:fmt(x) for k,x in state.items()}))
        for t in range(duration):
            expected={}
            if event.demand:
                remaining=amount
                cost=Fraction()
                for k in plan.order:
                    yield_ratio=1-rates.get(k,Fraction())
                    filled=min(state[k]*yield_ratio,remaining)
                    taken=filled/yield_ratio
                    remaining-=filled
                    cost+=taken-filled
                    state[k]-=taken
                    expected["draw_"+k]=taken
                expected.update(due=amount,gap=remaining)
                if rates:expected.update(cost=cost)
                amount*=1+v.get(event.escalate,Fraction())/100
            before_change=sum(state.values())
            for k in plan.order:
                normal=v.get(event.growth.get(k),Fraction())-v.get(event.decline.get(k),Fraction())
                change=-v[event.first_decline[k]] if t==0 and k in event.first_decline else normal
                state[k]+=state[k]*change/100
            rate_delta+=sum(state.values())-before_change
            if market is not None:
                market.observe(before_change,sum(state.values()))
            if event.demand and event.first_decline and t==0:
                delta=sum(state.values())-before_change
                expected.update(before_shock=before_change,shock_change=delta)
                timeline[-1]["first_change"]=dict(after_use=fmt(before_change),delta=fmt(delta),
                    percent=_format(100*delta/before_change,"%") if before_change else None)
            inspect(expected)
            if not t:
                timeline[-1]["first_close"]={k:fmt(x) for k,x in state.items()}
    if next(rows,None) is not None:
        raise ValueError("Unexpected extra periods in ledger.")
    if market is not None and timeline and market.exposed:
        timeline[-1]["market_path"]=market.evidence()
    if (plan.reserve and timeline and timeline[-1]["event"]=="change"
            and not any(event.demand for event in path.intervals)):
        start,held=v[plan.total],v[plan.reserve]
        final=sum(state.values())
        net=final-start
        if net!=rate_delta-transfer_fees:
            raise ValueError("The change does not reconcile with all transfers and rate events.")
        timeline[-1]["reserve_totals"]=dict(
            opening=fmt(start),closing=fmt(final),rate_delta=fmt(rate_delta),fees=fmt(transfer_fees),
            net=fmt(net),reserved=fmt(held),unreserved_base=fmt(start-held),buffer=fmt(state[buffer]),
            whole=_format(100*net/start,"%"),unreserved=_format(100*net/(start-held),"%"),
            has_rate_effect=bool(rate_delta),unit=unit)
    return timeline


class Proposal(Ledger):
    new_shares: dict[str,str] = Field(default_factory=dict,max_length=10)
    preparation: list[Interval] = Field(default_factory=list,max_length=3)


def prepare(raw,basis,sources):
    """Reconcile an author's explicit percentage schedule before generating any formulas."""
    from copy import deepcopy
    raw=deepcopy(raw)
    # Accept a display bound by a previously resolved count. Never change execution duration.
    from .native_scenario_flow import ModelInputsView
    _,counts,types,_,_=_sources(ModelInputsView.model_validate(basis),sources)
    if isinstance(raw,dict) and isinstance(raw.get("cases"),dict):
        for case in raw["cases"].values():
            if isinstance(case,dict) and isinstance(case.get("intervals"),list):
                for event in case["intervals"]:
                    var=event.get("rows") if isinstance(event,dict) else None
                    if isinstance(var,str) and types.get(var)=="count" and counts[var].denominator==1:
                        event["rows"]=int(counts[var])
    proposal=Proposal.model_validate(raw)
    inputs=dict(basis["inputs"])
    for key,choice in proposal.new_shares.items():
        match=re.fullmatch(r"(\d+(?:\.\d+)?)\s*%\s+(.{3,180})",choice.strip().lstrip("?"))
        if key in inputs and inputs[key].startswith("?") and inputs[key].split()[1]=="%":
            # Repeating a link to the very same choice confers no right to override it.
            if choice==key or (match and Fraction(match[1])==Fraction(inputs[key].split()[0].strip("?%"))):
                continue
        if key in inputs or not match or not re.fullmatch("[A-Za-z][A-Za-z0-9_]{0,39}",key):
            raise ValueError("Use a NEW named share with e.g. '45 % chosen utilization'.")
        inputs[key]=f"?{match[1]} % {match[2]}"
    basis={**basis,"inputs":inputs}
    _,values,units,_,_=_sources(ModelInputsView.model_validate(basis),sources)
    if proposal.reserve and (any(e.demand==proposal.reserve for e in proposal.preparation)
            or any(e.demand==proposal.reserve for path in proposal.cases.values() for e in path.intervals)):
        raise ValueError("Do not deduct the protected quantity. Separate non-recurring coverage from demand.")
    for path in proposal.cases.values():
        path.intervals=[*deepcopy(proposal.preparation),*path.intervals]
        for index,e in enumerate(path.intervals):
            if proposal.reserve:
                count,_=_duration(e.periods,sources,values,units)
                if count>1 and (e.growth or e.decline):
                    if len(e.repeated_rate_quote)<6 or not any(e.repeated_rate_quote in s for s in sources.values()):
                        raise ValueError("Do not compound a single event to its deadline. Use periods=1, rows=1. "
                                         "For a genuine recurring rate quote its source in repeated_rate_quote.")
                if index==len(path.intervals)-1 and e.rows==0:
                    raise ValueError("The final coverage event must be visible. Use rows=1 for a single event.")
            buffer=proposal.order[0]
            if buffer in e.targets:
                if set(e.targets)!=set(proposal.order) or not all(units.get(x)=="%" for x in e.targets.values()) or sum(
                        values[x] for x in e.targets.values())!=100:
                    raise ValueError("Omit the buffer target. The residual pays fees.")
                e.targets.pop(buffer)
                if not e.targets:
                    raise ValueError("No target change was given.")
            if e.targets and all(e.targets.get(k)==proposal.shares.get(k) for k in e.targets):
                if not any(p.growth or p.decline or p.demand or p.targets for p in path.intervals[:index]):
                    raise ValueError("The new targets just copy opening shares. Use new_shares to declare an actual choice.")
    from .native_case_contract import used_inputs, paired_controls
    paired_controls(proposal,sources["task"])
    used=used_inputs(proposal)
    # Omit redundant nominal residual ratios. They are not deployed shares after fees.
    basis["inputs"]={k:x for k,x in inputs.items() if k in used or not (x.startswith("?") and units[k]=="%")}
    declaration=proposal.model_dump(exclude={"new_shares","preparation"})
    return lower_plan(declaration,basis,sources)


class CoverageChoice(Record):
    title: str = Field(min_length=1,max_length=80)
    targets: dict[str,str] = Field(min_length=1,max_length=4)


class CoverageRepair(Record):
    """One common external event, distinct choices, and no implicit payment."""
    growth: dict[str,str] = Field(default_factory=dict)
    decline: dict[str,str] = Field(default_factory=dict)
    new_shares: dict[str,str] = Field(default_factory=dict,max_length=10)
    cases: dict[str,CoverageChoice] = Field(min_length=1,max_length=8)


def coverage_frame(raw):
    """Offer a smaller language only for an explicit one-off coverage test."""
    try:
        parsed=Proposal.model_validate(raw)
    except ValueError:
        return
    if not parsed.reserve or any(e.demand or e.escalate or e.release or e.repeated_rate_quote
            or e.first_decline for path in parsed.cases.values()
            for e in [*parsed.preparation,*path.intervals]):
        return
    for path in parsed.cases.values():
        events=[*parsed.preparation,*path.intervals]
        if sum(bool(e.targets) for e in events)>1 or any(e.periods not in (1,"1")
                for e in events if e.growth or e.decline):
            return
        # Preserve a genuine staged change. A quantity misfiled as a percentage
        # must be corrected by the author, never silently executed or dropped.
        changes=[e for e in events if e.growth or e.decline]
        if len(changes)>1 and not (len(changes)==2 and not changes[1].growth
                and changes[1].decline=={parsed.order[0]:parsed.reserve}):
            return
    return parsed.model_dump(include={"total","order","shares","friction","reserve"})


def coverage_retry(choose,packet,frame):
    message=("Re-declare the one-time test for the protected quantity. Inspect the original "
        "request and previous error. The opening quantities, protected quantity and fees are fixed "
        "by frame. Choose shares for the non-buffer pools only. Use existing percent variables or "
        "NEW variable names in new_shares with 'number % rationale'. The first pool receives "
        "the remainder after costs. Apply the common external event ONCE to affected pools only, "
        "growth or decline maps pool to a percent variable, never an amount. Stop BEFORE payment. "
        "Do not turn the protected amount into a rate. Allow slack for costs and all confirmed "
        "loss limits. Give each policy a neutral title describing the mix, no outcome claims.")
    data={k:v for k,v in packet.items() if k not in {"time_rule","representation","repeat_warning"}}
    raw=choose(message,dict(data,frame=frame),CoverageRepair.model_json_schema())
    fix=CoverageRepair.model_validate(raw)
    if not (fix.growth or fix.decline):
        raise ValueError("Missing external rate event. Recheck the source.")
    return dict(frame,new_shares=fix.new_shares,cases={
        k:dict(title=c.title,intervals=[dict(periods=1,rows=1,targets=c.targets,
                growth=fix.growth,decline=fix.decline)]) for k,c in fix.cases.items()})


def compose(choose,context,basis,sources,name):
    from .native_scenario import compile_report
    packet={k:context[k] for k in ("your_teacher_role","current_feedback","sources","event_order") if k in context}
    from .native_scenario import duration_clues
    packet["duration_clues"]=duration_clues(sources)
    if context.get("peer_checks"):
        packet["prior_independent_checks"]=context["peer_checks"]
    packet["time_rule"]="Use the source delay to first use as preparation. A starting age, date, ID or item count is NEVER a duration. Copy the delay as a word if needed. Then apply the full consumption interval. Do not substitute the display limit for either."
    packet["variables"]=basis["inputs"]
    if context.get("allocation_count"):
        packet["required_choices"]=context["allocation_count"]
        packet["choice_contract"]=("Execute the requested number of different allocations. Keep all "
            "pools in the opening state. Specify destination weights for non-buffer pools only. "
            "Use new_shares for missing policy variables. Keep protected amounts available after "
            "fees, without consuming them. Use neutral action titles. Size joint exposure for the "
            "confirmed loss limits, including costs. Each comparison starts from the same opening state.")
    packet["representation"]=("Place a one-time adjustment and its one-time shock in the SAME interval "
        "with periods=1 and rows=1 ONLY for a standalone shock without recurring demand. "
        "For a first-cycle shock in a consumption schedule the SAME interval must include demand, "
        "escalation, regular growth and first_decline for the whole horizon. NEVER add an extra "
        "shock-only interval before consumption. Match every policy under the same rate schedule. "
        "If a scenario differs ONLY for its first period, reuse the SAME regular rate variable "
        "across scenarios, with first_decline overriding it once. Check the source meaning of "
        "each rate. Never confuse a demand escalation with growth of available resources. "
        "If a shock tolerance applies, target the AFFECTED pool at a share low enough for its "
        "weighted loss after planned use. The residual is automatic. Do not use a buffer share as "
        "a target for the affected pool. Each alternative needs "
        "its own actual targets or release. Opening and adjusted holdings are printed automatically. "
        "Repeated consumption: pair each policy with each requested environment. Preserve the "
        "identical policy and horizon in its adverse and ordinary paths. Do not restart escalation.")
    packet["literal_inputs"]=context["literal_inputs"]
    rejected=[]
    fallback=None
    for attempt in range(3):
        frame=coverage_frame(rejected[-1]) if (attempt==1 and context.get("allocation_count")
                and not fallback) else None
        if frame:
            try:
                raw=coverage_retry(choose,packet,frame)
            except ValueError as exc:
                packet["fix"]=str(exc)[:450]
                continue
        else:
            raw=choose(GUIDE,packet,Proposal.model_json_schema())
        if raw in rejected:
            packet.pop("previous",None)
            packet["repeat_warning"]="Do not repeat the rejected declaration. Change the actual events, not their titles."
        rejected.append(raw)
        try:
            spec=prepare(raw,basis,sources)
            from .native_case_contract import check_periods
            check_periods(spec,sources,context.get("peer_checks",[]))
            proof=compile_report(spec,sources,name)
            if context.get("allocation_count"):
                from .native_case_contract import option_shortfalls
                misses=option_shortfalls(proof["decision"])
                if misses:
                    fallback=spec,proof
                    packet.update(previous=raw,fix="Every proposed choice misses a constraint. "
                        + " | ".join(misses)[:550],
                        repair_rule="Try feasible, distinct policies. Use NEW names in new_shares and "
                        "point targets at them. Allow buffer headroom after costs. Reduce the combined "
                        "weight exposed to adverse rates enough to allow for fees too. Preserve the "
                        "actual shock and confirmed limits. Titles must describe actions, not outcomes.")
                    continue
            return spec,proof
        except (ArithmeticError,ValueError) as exc:
            packet.update(previous=raw,fix=str(exc)[:550])
            context["last_model_error"]=packet["fix"]
            if "single event" in str(exc) or "protected quantity" in str(exc):
                packet.pop("previous",None)
                packet["repair_rule"]="Rebuild the timeline. Separate a deadline from repeated consumption. For a one-time reserve, do not consume it. A single shock is a single displayed step."
    return fallback
