"""Compose one authorized report and split independent semantic checks by executable case."""
from copy import deepcopy
import re
from pydantic import Field
from . import native_numeric
from .native_scenario import Phase, Record, ScenarioModel, compile_report, digest, _sources as _sources_for_model


class _UnchangedReport(ValueError):
    pass


class ReportBody(Record):
    prose: str = Field(min_length=10, max_length=12000)


class PhaseCorrection(Record):
    rebuild: bool = False
    replacements: dict[str,Phase] = Field(default_factory=dict,max_length=12)


class RepairScope(Record):
    change: str = Field(pattern="^(wording|ledger|inputs)$")
    edits: dict[str,str] = Field(default_factory=dict,max_length=8)
    feedback_quote: str = Field(min_length=6, max_length=300)
    reason: str = Field(min_length=10,max_length=450)


class Interpretation(Record):
    reasoning: str = Field(min_length=12,max_length=1800)
    recommendation: str = Field(min_length=12,max_length=1300)
    limitations: str = Field(min_length=10,max_length=1300)


class Finding(Record):
    valid: bool
    check: str = Field(min_length=8, max_length=1200)


class CaseAudit(Record):
    phases: dict[str,Finding] = Field(min_length=1,max_length=24)
    interpretation: Finding


class ModelInputs(Record):
    resource_ledger: bool = False
    timing: str = Field(min_length=1,max_length=2400)
    facts: dict[str,int] = Field(min_length=1,max_length=24)
    units: dict[str,str] = Field(default_factory=dict,max_length=24)
    choices: dict[str,str] = Field(default_factory=dict,max_length=16)


_INPUTS = """Before writing formulas define the necessary primitive INPUTS. Reconstruct the full
timeline and state update order in timing. Set resource_ledger=true for a fixed total split among
pools with transfers or allocations, per-pool costs, growth, losses or ordered consumption.
The host can compute balance shares, charges, exceptional first periods, protected amounts and
full depletion schedules. Supply ALL opening shares, every per-pool rate, total and proposed
alternative shares. Declare each new proportion separately as "amount % reason" in choices.
Never combine multiple quantities into a narrative choice. Maintain a safety margin on strict
limits. When there is ongoing demand, preserve all preparation periods before it starts. Keep variable names
short. Use word durations in the timing field rather than inventing count references. Choose a simple policy consistent with all constraints.
facts maps descriptive single-word variable names to INTEGER literal_inputs ref IDs (not values).
units maps these names to their exact physical unit as written (currency, kg, etc). Omit for counts
and percentages. Distinguish same numbers by meaning. Use a count variable for each numeric duration.
Keep non-numeric policies in timing. Never prefix a policy with a placeholder number.
For a duration written as a word omit its alias in facts. Use the word directly as periods later.
Do not invent a numeric ID or borrow an unrelated duration. choices maps names to a string 'amount unit
rationale' for each NEW independent policy choice, e.g. '12 % reserve capacity'. Use % in points.
Only use primitive choices, no formulas. NEVER supply computed balances, ratios, or results as inputs.
Include every adjustable variable needed for EACH alternative. Keep supplied units exact. Omit
administrative numbers such as word budgets. Use common bases for comparisons. Choose a simple way to account for any costs exactly. Do not
invent requester preferences or use assumed results. Use only short simple identifiers. Prefer a single initial change when the request allows it.
For allocations choose explicit destination percentages of non-buffer pools. Do not declare a redundant
amount moved, buffer target, implied delta or absolute risk measure as a choice. If a fixed release is
explicitly required, declare only the required gross amount. Use common policies across paired scenarios.
Do not confuse a starting age with a duration. Bind unambiguous separate demand, horizon and rate
variables. Keep physical units like kg separate from time. Include actual schedule in timing."""

def bind(raw,sources):
    proposal = ModelInputs.model_validate(raw)
    hints = native_numeric._input_hints(sources)
    duplicate_sources = {}
    if set(proposal.facts)&set(proposal.choices):
        if not proposal.resource_ledger:
            raise ValueError("Separate fact and choice names.")
        # Give explicit choices their own namespace. Facts keep their original references.
        names=set(proposal.facts)|set(proposal.choices)
        separate={}
        for key,value in proposal.choices.items():
            alias=key
            if key in proposal.facts:
                alias="chosen_"+key[:33]
                if alias in names:
                    raise ValueError("Specify different names for facts and proposed shares.")
                names.add(alias)
                duplicate_sources[alias]=key
            separate[alias]=value
        proposal=proposal.model_copy(update={"choices":separate})
    bindings = {}
    cadence = []
    for name,ref in proposal.facts.items():
        if not 1<=ref<=len(hints):
            raise ValueError(f"{name}: use a listed ref ID from 1 to {len(hints)}.")
        literal = hints[ref-1]["value"]
        unit = proposal.units.get(name,"count")
        frequency = re.fullmatch(r"([A-Za-z%]{1,10})\s*(?:/| per )\s*(year|month|week|day|period|cycle)s?",unit,re.I)
        if frequency:
            # The input is one payment or one period's rate. Never convert cadence by relabelling.
            cadence.append(f"{name} is specified in {unit}. Apply to the matching period only.")
            unit=frequency[1]
        if literal.endswith("%"):
            unit="%"
        if unit.lower() in {"year","years","month","months","days","day","periods","period","unitless","number"}:
            unit = "count"
        if proposal.resource_ledger and unit=="count" and re.search(
                r"(?i)(?:^|_)(?:delay|wait|preparation|lead_time|pre_use|until|before)(?:_|$)",name):
            from .native_case_contract import explicit_delay
            delay=explicit_delay(sources)
            if delay and literal!=str(delay):
                raise ValueError(f"{name} points to {literal}, but the source delay is {delay}. "
                                 "Omit that alias from facts. Use the source word directly as periods "
                                 "in the preparation interval. Never reuse a later horizon or display count.")
        bindings[name] = f"#{ref} {unit}"
    policy = list(cadence)
    for name,value in proposal.choices.items():
        tokens = value.lstrip("?").split()
        if len(tokens)>=2 and tokens[0].endswith("%") and tokens[1]!="%":
            tokens.insert(1,"%")
        if not tokens or not native_numeric._NUMBER.fullmatch(tokens[0]) or len(tokens)<3:
            # Keep narrative policy visible for review. Never promote prose to a primitive.
            policy.append(f"{name}: {value}")
            continue
        if tokens[1].lower() in {"days","day","months","month","years","year","period","periods","cycle","cycles"}:
            policy.append(f"{name} is a count in {tokens[1]}.")
            tokens[1]="count"
        available={"count","%",*(item.split()[1] for item in bindings.values())}
        if tokens[1] not in available:
            # A numbered policy or a one-time event is not a measured quantity.
            # Only use the units of already bound inputs (plus counts and percentages).
            policy.append(f"{name}: {value}")
            continue
        # A second spelling of the same named, measured input is not another policy.
        # Never merge unrelated quantities by value or discard an unused, novel amount.
        if name in duplicate_sources:
            original = duplicate_sources[name]
            ref = proposal.facts[original]
            unit = bindings[original].split()[1]
            if (unit != "count" and unit == tokens[1]
                    and not (tokens[0].endswith("%") and unit != "%")
                    and native_numeric._value(tokens[0]) == native_numeric._value(hints[ref-1]["value"])):
                policy.append(f"{original} repeats the sourced value. Use {original} only. Note: {value}")
                continue
        bindings[name] = "?"+" ".join(tokens)
    basis = {"inputs":bindings,"timing":" ".join([proposal.timing,*policy])}
    _sources_for_model(ModelInputsView.model_validate(basis),sources)
    return basis


class ModelInputsView(Record):
    inputs: dict[str,str]
    timing: str


_BODY = """Write the complete client-facing explanation in the requested language and format. Your
calculated tables and labelled choice values will be appended verbatim by the host. Do not repeat
tables or disclosure lines. Explain timing, choices and assumptions, method, limitations, comparisons
and whether constraints are met. Refer to actual table headings and implications, not internal mechanics.
Use {{input_name}} for primitives. Use {{case.variable}} with exact available result keys for derived quantities. Use only exact tags. Do NOT write extra percentages, costs or event dates by hand. These are terminal values
after ALL periods and include % where appropriate. Supply units for amounts. first_positive is the
first monitored period with a positive gap, or none. Use it for any requested event dates. No literal
derived numerals, unbound amounts or invented results. Source literals must be copied exactly. Keep
well within the requested length. No extra output files."""

_CHECK = """Independently audit this case against the requester and confirmed answers. Use the exact checkpoint keys p1, p2 etc as keys of phases. Use short checks under 60 words. The host recomputed
each intermediate by separate rational and Decimal paths and checked every printed cell. This verifies
arithmetic only. Inspect input IDs and meanings against sources. Reconstruct the expected operations,
units and chronology independently. Compare them to each phase, row range, carry, hidden periods,
cost base, scenario and terminal claims. Trace any fee through every downstream balance. Compare
pre-change and post-change quantities. Identify whether a reported surplus or gap has the right sign.
Verify every change of rule occurs exactly when specified, not once per period by mistake.
For each carry list, verify the correct changed state, with all applicable charges included.
Identify precisely which changes are subject to costs. Check for double-counting opposite legs of
a transfer. Never accept a transition that restores a stale quantity or drops the cost. Give a concrete check for EACH supplied checkpoint ID,
including setup. Mark invalid and state the specific correction if it fails. In interpretation assess
the prose against this case. Accept disclosed reasonable choices consistent with the request. Do not
invent constraints. The full cross-case review and delivery decision are separate."""


def _sources(goal, answers):
    return {"task":goal, **{f"answer{i}":a for i,a in enumerate(answers,1)}}


def _fingerprint(sources):
    return {k:digest(s) for k,s in sources.items()}


def eligible(order, goal):
    return (order.capability=="produce" and len(order.outputs)==1
            and order.outputs[0].lower().endswith((".md",".markdown"))
            and {"files.write","artifacts.export"}<=set(order.tools)
            and native_numeric._TABLE.search(goal)
            and (native_numeric._DIRECT.search(goal) or native_numeric._FORECAST.search(goal))
            and len(native_numeric._input_hints({"task":goal}))>=2)


def _issue(exc):
    return str(exc).split("For further information")[0][:650]


def repair(choose,context,prior,sources,name):
    """Repair the author's own phases. Derive every later value again, including terminal tags."""
    original=prior["model"]
    if original.get("ledger"):
        # Preserve an already verified calculation across a purely editorial correction.
        # A change of inputs, policy, timing, units, scenarios or results requires rebuilding.
        feedback=context.get("current_feedback")
        if isinstance(feedback,str) and feedback.strip():
            try:
                context["verified_outcomes"]=prior.get("decision",{})
                context["evidence_rule"]=("Treat reviewer explanations as hypotheses. Verify their arithmetic "
                    "against reserve_totals and market_path before revising. Repair real defects and "
                    "explain disputed results from the model. Never adopt an incorrect premise.")
                response=choose("Classify ALL returned findings. For wording, also supply edits mapping "
                    "each short exact unique excerpt of previous_prose to its corrected replacement. "
                    "Address every affected paragraph. Preserve valid tags, avoid literal new numbers. "
                    "Never try to patch host-generated tables or computation statements. "
                    "Use wording only if EVERY required "
                    "change is in explanation, interpretation, recommendations or prose length. For a "
                    "different assumption, input, timing convention or alternative choose inputs. For "
                    "incorrect mechanics, events, table layout or missing results choose ledger. "
                    "Quote a contiguous instruction from current_feedback exactly.",context,
                    RepairScope.model_json_schema())
                route=RepairScope.model_validate(response)
                if route.feedback_quote.strip() and route.feedback_quote in feedback:
                    if route.change=="inputs":
                        return None
                    if route.change=="wording":
                        checked=compile_report(original,sources,name)
                        context["repair_scope"]=route.model_dump()
                        return original,checked
            except (ValueError,ArithmeticError):
                pass
        # Always recompile the declaration. Editing generated assignment lines would sever its proof.
        from .native_resource_ledger import compose
        context["current_feedback"]={"finding":context.get("current_feedback",""),
            "previous_ledger":original["ledger"],"previous_prose":prior["prose"],
            "instruction":"Reissue this ledger correcting the identified issues. Retain valid selections for prose edits."}
        basis={k:original[k] for k in ("timing","inputs")}
        context["event_order"]=original["timing"]
        return compose(choose,context,basis,sources,name)
    prompt={**context,"prior_tables":compile_report(original,sources,name,prior["prose"])["text"]}
    for _ in range(2):
        raw=choose("Repair the actual model using current feedback. Return replacements keyed ONLY by "
            "existing phase IDs. Each value is an entire corrected phase, including any unchanged "
            "ops and output columns in that phase. Preserve unrelated phases. Correct the source of "
            "the error, especially gross versus net, the sign of gaps and cumulative timing. The host "
            "reruns all later calculations and asks for prose separately. For a wording-only problem "
            "use empty replacements. Set rebuild true only if new inputs or a different layout are necessary.",
            prompt,PhaseCorrection.model_json_schema())
        try:
            change=PhaseCorrection.model_validate(raw)
            if change.rebuild:
                return None
            if set(change.replacements)-original["phases"].keys():
                raise ValueError("Replace existing phases by their exact IDs only.")
            spec=deepcopy(original)
            spec["phases"].update({k:v.model_dump(exclude_none=True) for k,v in change.replacements.items()})
            return spec,compile_report(spec,sources,name)
        except (ValueError,ArithmeticError) as exc:
            prompt.update(error=_issue(exc),rejected=raw)
    return None


def _body_budget(sources, base):
    from . import native_editions
    rules=native_editions.limits(sources["task"])
    if len(rules)!=1 or rules[0]["minimum"] or not (limit:=rules[0]["maximum"]):
        return None
    # The host appends an assumption list and sometimes monitored outcomes outside tables.
    reserved=native_editions.measure(base)["body_words"]
    return {"maximum":limit,"automatic_words":reserved,"aim":max(1,min(280,int((limit-reserved)*.8)))}


def _check_budget(report,budget):
    if not budget:return
    from . import native_editions
    n=native_editions.measure(report["text"])["body_words"]
    if n>budget["maximum"]:
        raise ValueError(f"Measured {n} words including automatic text. Rewrite just the prose in "
                         f"about {budget['aim']} words. Omit repetition and keep key comparisons and caveats.")


def _results(calc, prefix=""):
    # {{source}} is common to every case. Keep {{case.source}} only when it refers to a later assignment.
    return {k:v["value"] for k,v in calc["links"].items()
            if k.startswith(prefix) and not ("." in k and "input" in v and k.split(".",1)[1] in calc["links"])}


def produce(choose,packet,order,answers,registry):
    name = order.outputs[0]
    sources = _sources(packet["requester_task"],answers)
    context = {k:packet[k] for k in ("your_teacher_role","leader_order","current_feedback",
                                     "your_experience","suggested_methods") if k in packet}
    context.update(sources=sources,literal_inputs=native_numeric._input_hints(sources),
                   peer_checks=packet.get("independent_requirements",[]))
    opened={r["sha256"] for r in packet.get("opened_files",())}
    prior = next((r for h,r in reversed(list(registry.items())) if r["owner"]==order.actor_id
                  and r["name"]==name and r["order"]==order.id and (not opened or h in opened)
                  and r["sources"]==_fingerprint(sources)),None)
    from .native_policy import allocation_count,apply_corrections
    count=allocation_count(sources["task"])
    if count:
        context["allocation_count"]=count
        context["contract"]=("Use resource_ledger for this split. Declare each original share, "
            "the total, any protected quantity, and all applicable rates. Propose distinct new "
            "destination shares for each alternative. Opening rows will be shown automatically.")
    built=None
    if prior:
        context["previous_spec_to_repair"]=prior["model"]
        context["previous_prose"]=prior["prose"]
        built=repair(choose,context,prior,sources,name)
    if not built:
        for _ in range(3):
            raw = choose(_INPUTS,context,ModelInputs.model_json_schema())
            try:
                if count and isinstance(raw,dict):
                    raw=dict(raw,resource_ledger=True)
                basis = bind(raw,sources)
                break
            except (ArithmeticError,ValueError) as exc:
                context.update(invalid_input_map=raw,fix=_issue(exc))
        else:
            return None
        context.pop("fix",None)
        context.pop("invalid_input_map",None)
        context.update(variables=basis["inputs"],event_order=basis["timing"])
        from .native_model_stages import make
        if raw.get("resource_ledger"):
            from .native_resource_ledger import compose
            built=compose(choose,context,basis,sources,name)
            if not built:
                # Keep a rejected allocation on the audited path. A free formula cannot
                # silently replace its fee and settlement constraints.
                raise ValueError("Ledger could not be reconciled. "+context.get("last_model_error","Rebuild distinct choices."))
        else:
            built = make(choose,context,basis,sources,name)
        if not built:
            return None
    spec,calc = built
    context.update(variables=spec["inputs"],event_order=spec["timing"])
    budget=_body_budget(sources,calc["text"])
    author = {**context,"model":spec,"exact_tables":calc["text"],"rationale":calc["reasons"],
              "available_results":_results(calc)}
    if budget:
        author["length_contract"]=budget
        author["write_now"]=f"Write roughly {budget['aim']} body words, making space for all automatic text. Do not repeat material. Explain comparisons, timing, limitations and conclusions."
    if spec.get("ledger"):
        from .native_decision import GUIDE
        author.update(decision_facts=calc["decision"],decision_check=GUIDE)
        author["takeaway"]=("Use case letters consistently. Include a short standalone recommendation, "
            "reconcile the exact relative effects and explicitly state each option's tradeoff. "
            "When the rate affects only one pool, the aggregate effect equals that rate weighted by "
            "the pool's share of the remaining balance. Explicitly explain this distinction. Reserve "
            "words for qualitative assessments and the mechanism behind any shortage.")
        author["execution_order_and_actual_changes"]=calc["execution"]
        author["numeric_revision_rule"]=("Recompute objections independently. With a protected reserve and "
            "no draws, both signed changes use closing minus opening, which includes ALL rate events "
            "and transaction costs. Only their bases differ. Do not label these changes as fees alone. "
            "For a market index report the sampling interval, distinguish aggregate from component "
            "changes and limit conclusions to the measured observations.")
        author["event_tags"]=("Use eventN_percent for signed first shock as a share of the whole after-use "
            "balance. Use eventN_move_POOL for the actual signed transfer and eventN_cost for that fee. "
            "N indexes executed events per case starting at 1. Copy only keys from available_results. "
            "Do not substitute terminal or initial state for these event quantities. Distinguish inferred "
            "overlap from known composition and explain unquantified exposures if asked.")
        author["governing_evidence"]=("Use the executed events as authoritative. Name exact movements and policy type. "
            "All moves precede associated start-of-period demand. Rate changes follow demand. "
            "Never infer a movement from the initial shares. Compare the signed percent of the "
            "after-use total with confirmed tolerances. Never report internal sorting or field names.")
        author["model"]=spec["ledger"]
        # The exact bound input values and choices remain visible under available_results.
        author.pop("literal_inputs",None)
        author["required_check"]="Check post-charge percentages against each table, and all personal limits against actual percentage changes. If cases have equal totals in an asset category but different mix, say that. Cite the table letters. State exact shortage dates from first_positive. Do not conflate preparation with depletion. Keep under 260 words."
        author["actual_order"]="Use case_labels to identify alternatives in plain language. Do not describe internal sorting or table generation."
        author["integrity"]=("Use the appended numerical outcomes as authoritative. Any positive gap means "
            "failure to fully fund the horizon, including the last period. A percentage on the post-use "
            "balance is isolated market or rate movement ONLY, never spending. Compare to the relevant "
            "limit explicitly. Label inferences about unavailable composition as assumptions. Distinguish "
            "units of denomination from underlying risk. No inferred holdings presented as fact.")
        author["method"]="Use pre-cost target ratios for changed pools. The buffer is residual after fees. free_change_pct uses the opening total minus the protected amount as its base. If the request asks about risk, compare actual changes to confirmed limits, separately from consumption. Avoid any unsupported estimated figures."
        author["ledger_convention"]=("State assumptions explicitly. Pool targets use pre-charge total. The "
            "first pool settles residual and cost. Transfer fees apply to gross changes once. Draws are "
            "at the start, grossed up only for affected pools. End changes then apply. Use only the "
            "ordered events actually defined. A negative change is a loss. Surplus is buffer minus reserve. "
            "A positive gap means unmet demand. Distinguish shocks from spending. Check comparative direction "
            "against the exact table. Use short prose and case letters. Never call the terminal balance "
            "the opening one. Do not describe a partial payment as full coverage. "
            "State how concentrated the opening position is if requested. Include this independently "
            "of assessing the alternatives. Retain all qualitative constraints even if prose is compressed.")
        if any(k.endswith(".before_shock") for k in calc["links"]):
            author["timing_note"]="State the exact delay and changes before consumption begins. For first-cycle shocks, before_shock is total AFTER planned use, shock_change is the separate signed impact of rate changes. Do not claim a risk bound just from one component's loss."
        if spec["ledger"].get("reserve") and not any(
                e.get("demand") for path in calc["execution"].values() for e in path):
            for field in ("integrity","event_tags","governing_evidence","ledger_convention","takeaway"):
                author.pop(field,None)
            author["decision_check"]=("This is a protected reserve, with no consumption event. "
                "Use change_pct for the entire opening total and free_change_pct for the unreserved "
                "portion. Read reserve_checks for the separate loss references, never reuse one for "
                "both. The higher surplus means a LARGER remaining buffer, irrespective of cost. "
                "Never recommend on a false breach. Compare both separately. Explicitly explain "
                "the opening concentration, unknowns and possible overlap, denomination risk and "
                "the cost and residual buffer of each choice. Compare like scenarios. An equal "
                "outcome is a tie on that criterion. gross_movement is the total amount moved "
                "over the non-buffer pools, not just one pool. Never rank equal amounts even "
                "in the recommendation. A shock to one component is not the unreserved change. "
                "Make the recommendation conditional on any missed limit. "
                "Do not mention post-use metrics. Clearly label assumptions and simulations. "
                "Do not assert actual overlap, its magnitude or holdings without constituent data. "
                "If unobserved, explain why overlap is possible in conditional language. "
                "A smaller loss below a limit leaves MORE headroom and is FARTHER from it. "
                "Compare the actual loss magnitudes to each stated limit. Never use a generic if statement "
                "instead of stating whether each option satisfies each criterion.")
        else:
            author["cost_scope"]=("A bare case.cost is the LAST cycle's fee. Omit it. Transfer costs "
                                  "must use only the eventN_cost tag for the transfer, never terminal cost.")
            for k in list(author["available_results"]):
                if k.endswith(".cost"):
                    del author["available_results"][k]
        if any(e.get("demand") for path in calc["execution"].values() for e in path):
            author["causality"]=("Explain WHY coverage changes in one or two sentences. Trace how the "
                "scheduled demand path, changing productive base, and growth or early loss interact. "
                "Name when the adjustment takes effect and why the tradeoff follows. Do not just "
                "repeat gap dates or rankings. Distinguish one-time transfers from recurring costs.")
        author["case_labels"]={f"Case {chr(65+i)}":k for i,k in enumerate(sorted(spec["cases"]))}
    if any(r.get("market_path") for r in calc["decision"]["cases"].values()):
        author["timing_note"]=("Name the preparation duration, when the transfer occurs and how it "
            "changes exposure. Demand and its costs precede each rate effect. Use market_path "
            "for peak-to-trough loss at period ends. Cite ONLY the matching eventN_drawdown_pct tag "
            "for that loss. Any pre-use percentage is earlier accumulation, never a loss estimate. "
            "The appended calculation compounds only rates, "
            "excluding transfers, fees and demand. Distinguish it from a single shock and from "
            "within-period movements that are not observed. Compare matched policies on both risk "
            "and coverage. State the tradeoff and which you recommend.")
    if prior:
        author["revision_contract"]=("Reply through the revised document, not a change log. Correct each "
            "remaining issue and explain its cause or the assumptions behind a disputed calculation. "
            "For a timing question state when the test occurs, what is set aside, and what remains "
            "after use. Show how each percentage denominator maps to the requested quantity. "
            "Keep valid analysis intact. Do not resubmit the same interpretation or merely reformat it.")
    author.pop("previous_spec_to_repair",None)
    author.pop("fix",None)
    def render(prose):
        report=compile_report(spec,sources,name,prose)
        previous=registry.get(digest(report["text"]))
        if (prior and previous and previous["owner"]==order.actor_id and previous["order"]==order.id
                and previous["name"]==name and previous["sources"]==_fingerprint(sources)):
            raise _UnchangedReport("That would resubmit the unchanged document. Re-explain the disputed "
                             "interpretation with evidence, including basis, timing and constraints. "
                             "Do not alter valid input assumptions to force a different answer.")
        return report

    # Apply targeted corrections only to the same author's source. All paths recompile.
    candidate=None
    if prior and spec==prior["model"] and context.get("repair_scope",{}).get("change")=="wording":
        candidate=apply_corrections(prior["prose"],context["repair_scope"].get("edits",{}))
    attempts=3 if spec.get("ledger") and context.get("peer_checks") else 2
    for turn in range(attempts+bool(candidate)):
        response=({"prose":candidate} if not turn and candidate else
                  choose(_BODY,author,ReportBody.model_json_schema()))
        try:
            prose = ReportBody.model_validate(response).prose
            report = render(prose)
            _check_budget(report,budget)
            break
        except (ArithmeticError,ValueError) as exc:
            author.update(fix=_issue(exc),previous=response)
            if isinstance(exc,_UnchangedReport):
                author["mandatory_repair"]=str(exc)
                continue
            author["mandatory_repair"]=("Rewrite naturally without ANY literal digits. Refer to figures in "
                "the appended tables. For material conclusions use ONLY exact result tags {{case.name}}. "
                "The host inserts the value including % for point quantities.")
    else:
        # Preserve the executed model. Ask for an interpretation separately from the values.
        packet=dict(your_teacher_role=context["your_teacher_role"],request=sources,
                    tables=calc["text"],policy=spec["timing"],choices=calc["reasons"],executed=calc["execution"])
        packet["case_labels"]={f"Case {chr(65+i)}":spec["cases"][k]["title"]
                               for i,k in enumerate(sorted(spec["cases"]))}
        packet.update(decision_facts=calc.get("decision"),decision_check=author.get("decision_check"))
        packet["decision_check"]=(author.get("decision_check") or "")+(
            " Cover the opening position explicitly. Explain its dominant source of exposure and risks "
            "in a complete sentence. An explicit choice must refer to named cases, with all tradeoffs.")
        packet["review_criteria"]=context.get("peer_checks",[])
        if author.get("causality"):
            packet["causality"]=author["causality"]
        packet["last_rejected_claim"]=author.get("fix","")
        packet["repair_feedback"]=context.get("current_feedback","")
        packet["interpretation_rules"]=("Address EVERY requested qualitative analysis in words, including "
            "the opening distribution, sources of concentration, conditional overlap, exposure and "
            "unreported protections if relevant. Separate assumptions from facts. Use very short paragraphs. "
            "Never estimate rounded amounts or percentages in words. Point to exact appended figures and "
            "use relative direction against thresholds. The reported rate-only result measures aggregate "
            "change on the remaining total after use. Distinguish that result from the input shock "
            "on the component. A market_path records cumulative peak-to-trough losses at period "
            "ends. Compare it to drawdown limits when available. Explain any shortage. A gap "
            "in the last period means the schedule fails. Rate effects exclude planned use. Explicitly "
            "compare tolerances. State any inferred overlap as conditional on unknown composition.")
        if (spec.get("ledger") or {}).get("reserve") and not any(
                e.get("demand") for path in calc["execution"].values() for e in path):
            packet["interpretation_rules"]=author["decision_check"]
            packet["decision_check"]=author["decision_check"]
        # A corrected explanation still has to pass the original calculations and edition budget.
        if prior:
            packet["revision_contract"]=author["revision_contract"]
            packet["last_prose"]=prior["prose"]
        for turn in range(4 if prior else 2):
            if turn==2:
                packet.pop("last_prose",None)
                packet["focus"]=("Start again from the measured results. Use short, separate sentences "
                    "about the opening position, the intervention, the measured outcome and the "
                    "tradeoff. Keep each field below 75 words. Respond to the specific failure.")
            response=choose("Explain these results in words only. Refer to figures in the tables without "
                "writing ANY digits, approximate numbers or placeholders. Use the supplied alphabetic case labels "
                "Case A, Case B etc. Never copy numeric titles. Explain timing, method, comparison and risks. "
                "Give a recommendation satisfying the requester's constraints, any assumptions and material "
                "limitations. Include required disclosures. If causality is requested include an explicit "
                "mechanism and the timing of each stage. Be specific but concise, under 265 words. "
                "The host appends tables and first-occurrence periods.",packet,Interpretation.model_json_schema())
            try:
                parts=Interpretation.model_validate(response)
                prose="\n\n".join([parts.reasoning,parts.recommendation,parts.limitations])
                report=render(prose)
                _check_budget(report,budget)
                break
            except (ArithmeticError,ValueError) as exc:
                packet["repair"]=_issue(exc)
                if budget and str(exc).startswith("Measured "):
                    # Repeating an overlong example anchors the next attempt at the wrong length.
                    packet.pop("rejected_explanation",None)
                    packet.pop("last_prose",None)
                    packet["length_contract"]=dict(budget,per_field_aim=max(1,budget["aim"]//3))
                    packet["compression_rule"]=("Start afresh. One short paragraph per field. Keep the "
                        "recommendation separate, leave measured values in the attached results, and "
                        "do not repeat limitations or copy any earlier wording.")
                else:
                    packet["rejected_explanation"]=response
        else:
            if prior:
                raise ValueError("Retain the computed model. Revise only the failing explanation. "
                                 +packet["repair"])
            return None
    text = report["text"]
    registry[digest(text)] = dict(owner=order.actor_id,name=name,order=order.id,sources=_fingerprint(sources),
                                  model=spec,prose=prose,steps=report["steps"],execution=report["execution"],cells=report["cells"],
                                  decision=report["decision"])
    return dict(kind="submit",summary="Computed report for independent verification.",files=[dict(name=name,text=text)])


def audit(choose,actor,order,opened,refs,scope,registry,packet,schema):
    """Only offer attached evidence after an independent reader has opened that exact edition."""
    selected = {}
    outcomes = {}
    targets,sources = scope[:2]
    for name,h in sorted(refs):
        entry = registry.get(h)
        row = opened[name,h]
        if not entry or name not in targets or entry["name"]!=name:
            continue
        if (actor["actor_id"]!=order.actor_id or order.capability!="review" or "files.read" not in order.tools
                or row.get("owner")!=entry["owner"] or row.get("owner")==order.actor_id
                or row.get("opened_by")!=order.actor_id or digest(row["text"])!=h
                or entry["sources"]!=_fingerprint(sources)):
            continue
        report = compile_report(entry["model"],sources,name,entry["prose"])
        if report["text"]!=row["text"]:
            raise ValueError("The opened report is stale. Require a fresh review.")
        spec = ScenarioModel.model_validate(entry["model"])
        if spec.ledger:
            outcomes[name] = report["decision"]
        reviews, issues = {}, []
        for key,case in spec.cases.items():
            items = {f"p{i}":cp for i,cp in enumerate(report["checkpoints"][key],1)}
            parts = report["text"].rsplit("\n\n### ",sum(bool(p["table"]) for rows in report["checkpoints"].values() for p in rows))
            detail = {p:spec.phases[p].model_dump() for p in case.phases}
            context = dict(your_teacher_role=actor, sources=sources, target=name,sha256=h,
                literal_inputs=native_numeric._input_hints(sources),inputs=spec.inputs, timing=spec.timing,
                case=case.model_dump(),operations=detail,checkpoints=items,prose=parts[0],
                tables=[parts[int(cp["table"][1:])] for cp in items.values() if cp["table"]],
                results=_results(report,key+"."))
            if spec.ledger:
                context["denominators"]=("Check the complete appended findings before alleging missing "
                    "quantities. For a peak-to-trough criterion, check market_path across the "
                    "whole horizon. Reconstruct by chaining closing wealth divided by the capital "
                    "after use and charges. Single-period rate_only need not equal cumulative loss. "
                    "A rate on one component is NOT the whole. For a first change recompute "
                    "signed delta divided by aggregate after_use. Do not compare a component's rate directly "
                    "against a limit applying to the aggregate. Separate changes in exposure from planned draws.")
                context["declaration"]={**spec.ledger,"cases":{key:spec.ledger["cases"][key]}}
                from .native_case_contract import check_periods
                check_periods(entry["model"],sources,packet.get("independent_requirements",[]))
                context["executed_events"]=report["execution"][key]
                context["decision_facts"]=report["decision"]
                context["cross_case_check"]="Read the whole recommendation as well as the comparison. Check the letter, sign and ordering against every relevant matched pair. Check this case's recommendation independently of any correct sentence elsewhere."
                context["prior_independent_checks"]=packet.get("independent_requirements",[])
                context["reconciliation"]="Follow each executed event in sequence. Its opening reflects all preceding intervals. first_decline REPLACES regular growth for that pool in that cycle. Compare the first_close with the table. Check each prose claim against executed_events. Recompute movement from state immediately BEFORE transfer. A fixed release differs from a share target. Reject a wrong order, magnitude or risk conclusion even if all balances agree. Use after-use denominator for isolated change, never compare just a component rate."
            for attempt in range(2):
                response = choose(_CHECK,context,CaseAudit.model_json_schema())
                try:
                    assessment = CaseAudit.model_validate(response)
                    if set(assessment.phases)!=set(items):
                        raise ValueError("Use exactly these phase IDs: "+", ".join(items))
                    break
                except ValueError as exc:
                    if attempt:
                        raise
                    context["fix"]=_issue(exc)
            reviews[key] = assessment.model_dump()
            for point,judge in {**assessment.phases,"interpretation":assessment.interpretation}.items():
                if not judge.valid:
                    issues.append(f"{key} {point}: {judge.check}")
        selected[name] = dict(plans=report["plans"],issues=issues,reviews=reviews,
            checkpoints=report["checkpoints"],bindings=report["bindings"],steps=report["steps"],
            reasons=report["reasons"],sha256=h)
    if selected and set(selected)==set(targets):
        packet["numeric_verification"] = {"verified_outcomes":outcomes,"event_paths":{
            name:registry[row["sha256"]].get("execution",{}) for name,row in selected.items()},
            "independent_case_reviews":{
            k:{"reviews":v["reviews"],"issues":v["issues"],"steps":v["steps"]} for k,v in selected.items()},
            "instructions":"The host attaches your checked calculations. Do not resubmit them. Issue your "
            "own full review now. Assess cross-case coverage, methodology and all other requirements. "
            "When revising despite valid individual reviews, identify the contrary evidence. For reserves "
            "independently subtract the opening total from closing and compare to rate_delta minus fees. "
            "Divide that net change by opening, then by opening less reserved. Test actual arithmetic before "
            "attributing combined changes solely to fees. For a market path distinguish component returns, "
            "aggregate peak-to-trough movement at observed dates and unknown intra-period lows. "
            "A limitation on sampling does not invalidate a correctly qualified discrete comparison. "
            "Recompute from each event opening after ALL preceding intervals. For each affected pool "
            "first_decline REPLACES its regular growth once. Cross-check first_close. Distinguish "
            "target_pct_of_total from released_pct_of_own_pool. For a disagreement trace the first "
            "divergent step, including its actual opening state and preceding duration. "
            "Any failed checkpoint requires revise with an exact excerpt and actionable correction."}
        packet.pop("numeric_preview",None)
        vote = next(s for s in schema["oneOf"] if s.get("title")=="Review")
        vote["properties"].pop("recalculations",None)
    return selected


def attach(result,submitted,selected,opened):
    for item in result["items"]:
        name = item["name"]
        proof = selected.get(name)
        if not proof or proof["sha256"]!=item["sha256"]:
            continue
        item["scenario_checks"] = {k:v for k,v in proof.items() if k!="plans"}
        if item["verdict"]!="pass":
            continue
        if proof["issues"]:
            item.update(verdict="revise",reason=proof["issues"][0][:400],
                        correction="Correct the model and regenerate the report. "+proof["issues"][0][:350],
                        current_excerpt=opened[name,item["sha256"]]["text"][:100])
            result["verdict"]="revise"
        elif isinstance(submitted,dict) and name not in submitted:
            submitted[name]=proof["plans"]
