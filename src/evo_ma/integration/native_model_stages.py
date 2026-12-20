"""Plan structure first and compile a single bounded block per decision."""
from .native_scenario import Record, Case, Phase, ScenarioModel, _case, _sources, compile_report
from .native_numeric import _NAME, _input_hints
from pydantic import Field


class ModelLayout(Record):
    cases: dict[str,Case] = Field(min_length=1, max_length=8)
    purpose: dict[str,str] = Field(min_length=1,max_length=24)


_LAYOUT = """Plan just the case and phase layout. No formulas yet. Use simple short alphanumeric IDs.
Return ONE object with two keys, never separate JSON objects. Example:
{"cases":{"a":{"title":"Unchanged","phases":["start","daily"]},"b":{"title":"Expanded","phases":["start","add","daily"]}},"purpose":{"start":"Initialize","add":"Extra supply","daily":"Process each day, print stock"}}
One case per requested combination of alternative and conditions. Every case starts fresh at the
original state. cases maps each ID to {title,phases:[ordered phase IDs]}. purpose maps each phase ID
to ONE short instruction naming this phase's inputs, outputs, repeats and rows to show. Specify
necessary amounts and ratios. Only numeric state transitions are phases. NO comparison, conclusion,
check, pass/fail or summary phase. The narrative compares cases AFTER all have executed. Show raw
amounts and ratios instead of binary verdicts. Each case needs a table. DO NOT compute multiple alternatives in one
phase. Prefer at most THREE phases per case unless the time rules require more.
Use a separate phase only for a change of state or a repeated process. Include ratios and costs
in the transition which produces them. Never insert a block only to restate quantities or to wait.
Preserve chronological order before testing constraints. Reuse IDs for identical processing.
For single-period comparisons a common opening phase
followed by one specific phase for each alternative is sufficient. One table per published phase.
Never reuse the entire path for different conditions. A FIRST-period exception needs its OWN
one-time transition followed by the remaining regular periods. Use distinct phase IDs and paths
with the correct total duration. For recurring work put ALL steps in each cycle into ONE repeatable phase, starting after any
preparation periods. Separate any exceptional opening cycle and reduce the remaining repeat count
accordingly. An exceptional rate must never be applied in every cycle. Preserve the time between
the original date and the first scheduled event. Account for intervening growth. Keep setup
hidden unless a separate opening table is requested. Ensure a baseline is represented if requested.
If limits refer to a component, compute changes against that component. Hidden repeats still execute. Limit printed columns to essential values."""

_BLOCK = """You implement just ONE function in a calculation model. Return its ops, columns, repeat,
show, monitor and optionally initialize, no other fields. No explanations or comments. Follow ONLY the assigned phase.
Use inherited variables by exact spelling. Every next phase MUST consume the immediately preceding updated state.\nCarry the post-charge quantity, not a gross amount or an unrelated starting balance. Never count both\nsides of a transfer as chargeable unless explicitly required. Identify which classes incur charges.\nKeep the same names for state quantities by updating in place. Save separate original values for comparison. initialize is a list of equations run ONCE before all repeats.
For a new counter or rolling statistic, define it there before using it in ops. Never refer to an
uninitialized value on the right-hand side. Keep counters out unless essential to the calculation. Never redefine starting inputs as literals.
If a one-off rule changes, implement only the event assigned to this block. Apply start-of-cycle
events before end-of-cycle changes. Carry forward updated quantities rather than resetting them
inside a loop. Measure shortages after using all permitted resources. Do not confuse a scenario
input with an acceptable threshold. When displaying allocations, include their percentage shares.
Use a distinct output for the unchanged base of any ratio. Compute differences before applying
charges and deduct real charges from the remaining amount. Preserve conservation: total end
resources must reflect all costs and changes. For a no-charge component, omit its cost instead
of adding a dimensionless zero variable to a monetary quantity. Never use a scenario event
as the accepted threshold. Use actual inputs and declared choices only.
Example block for a warehouse:
{"ops":["used = min(stock, demand)","gap = demand - used","stock = stock - used",
"demand = grow(demand, rate)"],"repeat":"cycles","show":3,"columns":["used","stock","gap"],"monitor":"gap"}
Each step MUST be a simple equation 'identifier = expression'. Arithmetic + - * /, min(x,y), max(x,y),
pct(amount,percent), points(part,whole) for %, grow(x,rate), reduce(x,rate), absdiff(x,y) and
gross(net,rate) for exact pre-charge quantity. No other functions, ifs, tests, or indexing. Use
ONLY named variables and constants 0,1,100 in equations, NO other literal numbers. Use pct instead
of multiplication by %. Charge actual changes once. Cap consumption by availability and conserve quantities.
Each period executes all ops in order, then columns are recorded. Reassignments carry forward.
repeat defaults to 1; use a source count variable, given duration or 'durationName-1'. show is an
integer number of rows to display, omit for all. columns lists 1-14 exact variable names. Use []
for hidden setup. Period numbers automatic. monitor names a shortfall variable to detect first
strictly POSITIVE period over all monitored phases; omit or empty otherwise. Use short descriptive
variable names. Keep units consistent. Do not define additional inputs."""


def specialize(layout):
    """Share common prefixes. Compile a separate continuation after diverging state changes."""
    paths, purpose = {}, dict(layout.purpose)
    cases={}
    for key,case in layout.cases.items():
        prefix=[]
        for position,step in enumerate(case.phases):
            if step not in layout.purpose or not _NAME.fullmatch(step):
                raise ValueError("Use defined, simple phase names.")
            # A distinct case always has its own final transition, even when the outline
            # gave different conditions the same list of phase names.
            last=position+1==len(case.phases)
            route=(tuple(prefix),step,key if last else "")
            if route not in paths:
                name=step
                if step in paths.values():
                    i=len(paths)+1
                    while (name:=f"{step[:28]}_path{i}") in purpose:
                        i+=1
                    purpose[name]=layout.purpose[step]
                if last:
                    purpose[name]=layout.purpose[step]+" Apply the conditions for "+case.title+" only."
                paths[route]=name
            prefix.append(paths[route])
        cases[key]=case.model_copy(update={"phases":prefix})
    if len(paths)>20:
        raise ValueError("Simplify to at most twenty executable phases.")
    return layout.model_copy(update={"cases":cases,"purpose":purpose})


class FormulaFix(Record):
    replacements: dict[str,str] = Field(default_factory=dict,max_length=30)
    additional_inputs: dict[str,str] = Field(default_factory=dict,max_length=12)


def fix_formulas(choose,task,raw,basis,sources,reason):
    """Limit the correction to numbered assignments and explicitly disclosed new primitives."""
    phase=Phase.model_validate(raw)
    lines={str(i):op for i,op in enumerate(phase.ops,1)}
    hints=_input_hints(sources)
    packet=dict(your_teacher_role=task["your_teacher_role"],request=sources,inputs=basis["inputs"],
        literal_inputs=hints,operations=lines,error=reason,requirement=task["requirement"],
        prior=task["prior_operations"],initialization=phase.initialize)
    response=choose("Correct this set of equations. Return replacements keyed by 1-based string line "
        "numbers only. Correct ALL bad lines. No literal numbers in formulas except 0, 1, 100. "
        "Replace every other number by its exact variable name. A missing input must be declared "
        "under additional_inputs using '#ID unit' for an actual requester ref, or '?value unit reason' "
        "for a new policy assumption. Never supply intermediate results or change given values. "
        "For example replace 'm = pct(x, 32)' by 'm = pct(x, share)' with additional_inputs "
        "{'share':'?32 % estimated split'} if an independent new choice is justified. "
        "pct only applies percent rates. For demand per cycle times number of cycles use demand * count. "
        "min/max take two arguments; nest to compare more. Preserve units. Return one JSON object.",
        packet,FormulaFix.model_json_schema())
    proposal=FormulaFix.model_validate(response)
    if proposal.replacements.keys()-lines.keys() or proposal.additional_inputs.keys() & basis["inputs"].keys():
        raise ValueError("Reference only existing line IDs and new variables.")
    for k,value in proposal.additional_inputs.items():
        if not _NAME.fullmatch(k) or not value.startswith(("?","#")):
            raise ValueError("Unbound extra input.")
    changes=phase.model_dump(exclude_none=True)
    changes["ops"]=[proposal.replacements.get(i,eq) for i,eq in lines.items()]
    candidate={**basis,"inputs":{**basis["inputs"],**proposal.additional_inputs}}
    return changes,candidate


def _ready(layout, phases, key):
    for case in layout.cases.values():
        if key in case.phases:
            i=case.phases.index(key)
            if not all(p in phases for p in case.phases[:i]):
                return False
    return True


def _execute_prefix(layout,key,phases,basis,sources):
    partial = ScenarioModel.model_validate({**basis,"phases":phases,"cases":layout.cases})
    bundle = _sources(partial,sources)
    for case in layout.cases.values():
        if key in case.phases:
            path = case.phases[:case.phases.index(key)+1]
            prefix = case.model_copy(update={"phases":path})
            _case(partial,prefix,sources,bundle,[],[0])


def make(choose,context,basis,sources,name):
    packet = {k:context[k] for k in ("your_teacher_role","sources","variables","event_order","current_feedback")
              if k in context}
    for _ in range(3):
        raw = choose(_LAYOUT,packet,ModelLayout.model_json_schema())
        try:
            layout=specialize(ModelLayout.model_validate(raw))
            order=list(dict.fromkeys(k for c in layout.cases.values() for k in c.phases))
            if not all(k in layout.purpose and _NAME.fullmatch(k) for k in order):
                raise ValueError("All phase IDs need a purpose and must be simple names.")
            sequence={}
            while len(sequence)<len(order):
                k=next((k for k in order if k not in sequence and _ready(layout,sequence,k)),None)
                if not k:
                    raise ValueError("Phase order must not contain cycles. Use separate IDs.")
                sequence[k]=layout.purpose[k]
            break
        except ValueError as exc:
            packet["fix"]=str(exc)[:400]
    else:
        return None
    phases={}
    attempts=0
    for key,purpose in sequence.items():
        paths=[case.phases[:case.phases.index(key)] for case in layout.cases.values() if key in case.phases]
        predecessors={k:phases[k] for path in paths for k in path}
        task=dict(your_teacher_role=context["your_teacher_role"],inputs=basis["inputs"],
                  permitted_scope="Calculate this transition within one case only. No references to another case. "
                     "Expose amounts and limit margins, no flags, no logical comparisons. "
                     "Display and apply the correct net state after any costs. If the phase requests a "
                     "comparison, expose this case's own measurements for subsequent narrative comparison.",
                  timeline=basis["timing"],request=sources,layout=layout.model_dump(),prior_operations=predecessors,
                  prior_paths=paths,implement_only=key,requirement=purpose,
                  reviewer_feedback=context.get("current_feedback",""),
                  active_cases=[v.title for v in layout.cases.values() if key in v.phases])
        for _ in range(4):
            attempts+=1
            if attempts>20:
                return None
            candidate=basis
            diagnostics=task.get("prior_diagnostics",[])
            correcting=diagnostics and len(diagnostics) in (1,3) and ("named inputs" in diagnostics[-1]
                      or "percentage points" in diagnostics[-1] or "undefined" in diagnostics[-1])
            if not correcting:
                raw = choose(_BLOCK,task,Phase.model_json_schema())
            try:
                if correcting:
                    raw,candidate=fix_formulas(choose,task,raw,basis,sources,diagnostics[-1])
                block = Phase.model_validate(raw)
                phases[key] = block.model_dump(exclude_none=True)
                _execute_prefix(layout,key,phases,candidate,sources)
                if len(phases)==len(sequence):
                    spec={**candidate,"cases":layout.model_dump()["cases"],"phases":phases}
                    return spec,compile_report(spec,sources,name)
                basis=candidate
                break
            except (ValueError,ArithmeticError) as exc:
                if type(exc).__name__=="ModelDecisionError":
                    raise
                errors=task.setdefault("prior_diagnostics",[])
                reason=str(exc)[:500] or "Undefined arithmetic."
                if reason in errors:
                    task.pop("rejected_block",None)
                    task["correct_this_error"]=("Redesign this block from scratch using only the named inputs and "
                        "the outputs of preceding phases. Never reference an unavailable variable or attempt "
                        "to calculate another case. Remove optional indicators causing errors. "+reason)
                else:
                    task.update(rejected_block=raw,correct_this_error=reason)
                errors.append(reason)
        else:
            return None
    return None
