"""Bounded arithmetic on reviewer-supplied operands. No interpreter, tool I/O or code execution."""
from copy import deepcopy
from decimal import Decimal, DecimalException, ROUND_HALF_EVEN, ROUND_HALF_UP, ROUND_DOWN, localcontext
from hashlib import sha256
import operator
import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from .native_editions import _visible
from . import native_numeric_sources as provenance
from .native_numeric_tables import BINARY, NUMBER as _NUMBER, bindings, index_tables
from .native_numeric_consistency import audit_tables, unit_result


_DIRECT = re.compile(r"\b(?:calculate|recalculate|compute|recompute|re-compute|re-calculate)\b", re.I)
_FORECAST = re.compile(r"\b(?:scenarios?|projections?|year-by-year|month-by-month|cash flows?)\b", re.I)
_TABLE = re.compile(r"\b(?:tables?|tabulate|tabular)\b", re.I)
_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,39}")
_MATH = {"add": operator.add, "sub": operator.sub, "mul": operator.mul, "div": operator.truediv,
         "min": min, "max": max}
_ROUND = {"half_up": ROUND_HALF_UP, "half_even": ROUND_HALF_EVEN, "down": ROUND_DOWN}
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=350)]
Step = Annotated[list[Label], Field(min_length=4, max_length=4)]


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Operand(_Record):
    source: Label = "task"
    quote: Label | None = None
    value: Label
    unit: Label


class InputReference(_Record):
    ref: int = Field(ge=1, le=24)
    unit: Label


class ChoiceReference(_Record):
    choice: int = Field(ge=1, le=24)
    unit: Label


class Stage(_Record):
    repeat: int = Field(default=1, ge=1, le=100)
    operations: list[Step] = Field(min_length=1, max_length=64)
    table: Label | None = None
    first_row: int = Field(default=1, ge=1, le=2048)
    columns: dict[str, Label] = Field(default_factory=dict, max_length=64)
    unit: Label = "count"
    units: dict[str, Label] = Field(default_factory=dict, max_length=64)


class Observation(_Record):
    name: Label
    stage: int = Field(default=1, ge=1)
    period: int = Field(default=1, ge=1)
    quote: Label
    value: Label
    unit: Label


class Calculation(_Record):
    timing: Annotated[str,StringConstraints(strip_whitespace=True,min_length=1,max_length=2400)]
    assumptions: list[Label] = Field(default_factory=list, max_length=16)
    inputs: dict[str, Operand | InputReference | ChoiceReference] = Field(min_length=1, max_length=40)
    stages: list[Stage] = Field(min_length=1, max_length=24)
    rounding: Literal["half_up", "half_even", "down"] = "half_up"
    observations: list[Observation] = Field(default_factory=list, max_length=128)


_GUIDE = (
    "To pass, send recalculations keyed by filename. One record or an array per file. "
    'Save space with operations:["cost pct amount rate","net sub amount cost"] and short variable names. '
    "For a visible defect use revise with its excerpt instead. "
    'Example record for repeated subtraction: {"timing":"remove each period before measuring",'
    '"inputs":{"stock":{"value":"80","unit":"kg"},"used":{"value":"5","unit":"kg"}},'
    '"stages":[{"repeat":3,"operations":[["stock","sub","stock","used"]],'
    '"table":"T1","columns":{"2":"stock"},"unit":"kg"}]}. '
    "Bind every listed numeric cell. columns maps 1-based column IDs to variables, one data row per "
    "repeat starting at first_row (default 1); units overrides unit by column. Split stages for rule changes. "
    "For prose use observations:[{name,stage,period,quote,value,unit}]; name is an output variable, "
    "stage/period start at 1. Quote unique visible text. Copy full signed numbers with commas and %. "
    'Use {"ref":N,"unit":"%"} for a requester literal, matching its meaning even when values repeat. '
    'Use {"choice":N,"unit":"%"} for an independently justified disclosed_choices entry in THIS file. '
    "Choice IDs are local to this file. A result, constraint or charge cannot be invented as a choice. "
    "If a needed choice is undisclosed, revise that file with an exact passage and ask for a labelled "
    "assumption outside the table. Do not pass or recalculate a file with unsupported inputs. "
    "Inputs default to source=task, quote=value if unique. Use listed source IDs or source=assumption "
    "only for disclosed choices in this target with assumptions listed. Never seed calculations with reported results. "
    "Percentages are points. Unit must occur in text or use count. Each operation is [output,op,left,right] "
    "on named inputs, earlier results or constants 0,1,100. Use add/sub/mul/div/min/max/pow or round "
    "(right is integer places). Variables persist across ordered steps. rounding defaults to half_up. "
    'For a literal_inputs index use {"ref":1,"unit":"%"} to bind the exact source, quote and value. '
    "Use points(part,total) to return percentage points. Never multiply by raw % with mul. "
    "Use grow/reduce(amount,points) for increases/decreases, pct(amount,points) for the change, "
    "gross(net,points) for the pre-fee sale, "
    "absdiff(before,after) for unsigned turnover, each in the same four-element array. "
    "A percent sign is part of the value. Do not treat a "
    "reported result or program output as an input. Reconstruct the opening state from the original starting "
    "date through all intervening periods. Check costs against the actual change from the previous state. "
    "Check net results, tables and prose against each other and the request, even if program output agrees."
)


def compact_operations(spec,kind):
    # Only the wire form differs. Every string expands to the same strict bounded operation.
    operations=spec["$defs"][kind]["properties"]["operations"]
    operations["items"]={"oneOf":[operations["items"],{"type":"string","maxLength":180,
        "description":"Four space-separated tokens: out op left right. E.g. stock reduce stock loss"}]}


def prepare(packet, schema, goal, answers, opened, refs):
    """Offer arithmetic for requested calculations, not incidental prose or quoted statistics."""
    sources = {"task": goal, **{f"answer{i}": text for i, text in enumerate(answers, 1)}}
    request = "\n".join(sources.values())
    direct = bool(_DIRECT.search(request))
    sources.update({f"input{i}": row["text"] for i, row in enumerate(opened.values())
                    if row.get("owner") == "requester"})
    relevant = (direct or (_FORECAST.search(request) and _TABLE.search(request))) and sum(
        len(_NUMBER.findall(text)) for text in sources.values()) >= 2
    targets, descriptions, diagnostics, choices = [], {}, {}, {}
    for key in sorted(refs):
        name = key[0]
        if name.lower().endswith(BINARY):
            targets.append(name)
            continue
        if not relevant or not name.lower().endswith((".md", ".txt", ".rst", ".markdown", ".csv", ".tsv")):
            continue
        text = "\n".join(_visible(opened[key]["text"]))
        tables, cells = index_tables(text, name)
        if (direct and _NUMBER.search(text)) or (cells and len(_NUMBER.findall(text)) >= 3):
            targets.append(name)
            descriptions[name] = tables
            choices[name] = [{k:v for k,v in r.items() if k!="span"} for r in
                             provenance.choices(text,{(c.start,c.end) for c in cells.values()})]
            diagnostics[name] = audit_tables(text, tables, cells, request, key,
                                             packet.get("tool_observations", ()))
    if not targets:
        return None
    packet["numeric_verification"] = {"files": targets, "source_ids": list(sources),
                                      "literal_inputs":_input_hints(sources),
                                      "disclosed_choices":choices,
                                      "host_findings":diagnostics,
                                      "tables": descriptions, "requester_answers": list(answers),
                                      "instructions": _GUIDE}
    vote = next(branch for branch in schema["oneOf"] if branch["title"] == "Review")
    spec = Calculation.model_json_schema()
    compact_operations(spec,"Stage")
    schema["$defs"].update(spec.pop("$defs", {}))
    schema["$defs"]["Calculation"] = spec
    plan = {"$ref":"#/$defs/Calculation"}
    vote["properties"]["recalculations"] = {"type": "object", "propertyNames": {"enum": targets},
        "additionalProperties": {"oneOf":[plan, {"type":"array","minItems":1,"maxItems":8,"items":plan}]}}
    return targets, sources, diagnostics


def _value(raw):
    return Decimal(raw.replace(",", "").replace("−", "-").removesuffix("%"))


def _unit(text, unit, value):
    if unit != "count" and unit not in text:
        raise ValueError("Quote the displayed unit or use count for a dimensionless amount.")
    if value.endswith("%") and unit != "%":
        raise ValueError("Use unit % for a percentage shown in points.")


def _input_hints(sources):
    """Give the reviewer literal input tokens without guessing their meaning or doing their work."""
    examples = []
    for source, text in sources.items():
        if source.startswith("input"):
            continue
        for index, number in enumerate(_NUMBER.finditer(text)):
            if index >= 96 or len(examples) >= 24:
                return examples
            for left,right in ((15,15),(30,0),(0,30),(70,12),(12,70),(100,0),(0,100)):
                quote = text[max(0,number.start()-left):number.end()+right].strip()
                if (text.find(quote)==text.rfind(quote) and _NUMBER.findall(quote).count(number[0])==1):
                    examples.append({"source":source, "value":number[0], "quote":quote, "ref":len(examples)+1})
                    break
    return examples


def _quantity(text, field):
    """Identify a single original number span, never a substring of a reported amount."""
    quote = field.quote or field.value
    start = text.find(quote)
    if start>=0 and text.find(quote,start+1)>=0 and quote.count(field.value)==1:
        # A repeated prefix is not necessarily a repeated quantity. Match the
        # entire token before counting occurrences, never part of a larger amount.
        offset=quote.index(field.value)
        candidates=[m.start()-offset for m in _NUMBER.finditer(text) if m[0]==field.value
                    and m.start()>=offset and text.startswith(quote,m.start()-offset)]
        start=candidates[0] if len(candidates)==1 else -1
    elif start>=0 and text.find(quote,start+1)>=0:
        start=-1
    if start < 0:
        raise ValueError(f"Give a unique surrounding quote for {field.value[:40]} in its source.")
    matches = [m.span() for m in _NUMBER.finditer(text)
               if m[0] == field.value and start <= m.start() and m.end() <= start+len(quote)]
    if len(field.value) > 40 or len(matches) != 1:
        raise ValueError("Copy one complete displayed number in its quoted passage, including sign and percentage.")
    _unit(text, field.unit, field.value)
    return _value(field.value), matches[0]


def _compute(op, a, b, rounding):
    if op in ("grow","reduce"):
        return a*(1+b/100 if op=="grow" else 1-b/100)
    if op == "points":
        return a*100/b
    if op == "pct":
        return a*b/100
    if op == "gross" and 0 <= b < 100:
        return a/(1-b/100)
    if op == "absdiff":
        return abs(a-b)
    if op in _MATH:
        return _MATH[op](a, b)
    if op == "pow" and b == b.to_integral_value() and abs(b) <= 100:
        return a ** int(b)
    if op == "round" and b == b.to_integral_value() and abs(b) <= 18:
        return a.quantize(Decimal(1).scaleb(-int(b)), rounding=rounding)
    raise ValueError("Unknown operation or invalid exponent/precision. Use the approved arithmetic operators.")


def _execute(plan, sources, text, tables, cells, *, preview_fields=()):
    values = {n: Decimal(n) for n in ("0", "1", "100")}
    lineage = {n: set() for n in values}
    grounded, derived, checked = set(), set(), []
    units = {n:"count" for n in values}
    history = []
    # A plan-local SSA ledger. Operands refer to a prior step (1-based) or an original input/constant.
    versions, steps = {}, []
    hints = _input_hints(sources)
    resolved = {}
    spans = {(c.start,c.end): c for c in cells.values()}
    choices = provenance.choices(text,spans) if not preview_fields else []
    assumption_spans = set()
    disclosures = list(plan.assumptions)
    for name, item in plan.inputs.items():
        if not _NAME.fullmatch(name):
            raise ValueError("Use simple alphanumeric variable names starting with a letter.")
        origin = {}
        if isinstance(item, ChoiceReference):
            if item.choice>len(choices):
                raise ValueError(f"{name}: select a visible choice from this edition, or revise for missing disclosure.")
            row = choices[item.choice-1]
            origin = {"choice":item.choice}
            item = Operand(source="assumption",value=row["value"],quote=row["quote"],unit=item.unit)
            if row["quote"] not in disclosures:
                disclosures.append(row["quote"])
        elif isinstance(item, InputReference):
            origin = {"ref":item.ref}
            if item.ref > len(hints):
                raise ValueError("Use a listed literal input ID.")
            row = hints[item.ref-1]
            item = Operand(unit=item.unit, **{k:row[k] for k in ("source","quote","value")})
        resolved[name] = {**item.model_dump(exclude_none=True), **origin}
        units[name] = item.unit
        if item.source == "assumption" and (plan.assumptions or "choice" in origin):
            values[name], span = _quantity(text, item)
            if span in spans:
                raise ValueError("Quote a disclosed assumption outside the result table, not a cell being checked.")
            if not preview_fields and not provenance.disclosed(text,span):
                raise ValueError(f"{name}: quote a visible labelled assumption, outside any result row. "
                                 "Request a disclosure from the author if absent.")
            assumption_spans.add(span)
            resolved[name]["visible_span"]=list(span)
        elif item.source in sources:
            try:
                values[name], source_span = _quantity(sources[item.source], item)
                resolved[name]["source_span"]=list(source_span)
            except ValueError as exc:
                matches=[row["ref"] for row in hints if row["source"]==item.source
                         and row["value"].replace(",","").rstrip("%")==item.value.replace(",","").rstrip("%")]
                guidance=(f" Check literal_inputs ref(s) {matches} for {name}. Use the matching ref and unit."
                          if matches else f" {name} is not a listed literal. Compute derived values in stages, "
                          "or cite a disclosed assumption from the target when it is a choice.")
                options=[c["choice"] for c in choices if c["value"].replace(",","").rstrip("%")
                         ==item.value.replace(",","").rstrip("%")]
                if options:
                    guidance+=f" Also inspect disclosed_choices {options}. Use choice plus unit only for a declared choice."
                elif not matches:
                    guidance+=" If absent, revise with an exact excerpt requesting explicit disclosure."
                raise ValueError(str(exc)+guidance) from exc
            grounded.add(name)
        else:
            raise ValueError("Use a listed requester source or disclose an assumption outside the results.")
        lineage[name] = {name}
    explicit = 0
    rounding = _ROUND[plan.rounding]
    for stage_no, stage in enumerate(plan.stages, 1):
        rows = bindings(stage, tables, cells)
        for period in range(1, stage.repeat + 1):
            written = set()
            for position,(out, op, left, right) in enumerate(stage.operations):
                if not _NAME.fullmatch(out) or left not in values or right not in values:
                    missing=[k for k in (left,right) if k not in values]
                    raise ValueError(f"Stage {stage_no}, period {period}, output {out}: undefined {missing}. "
                                     "Use valid names, previously assigned operands or 0, 1, 100.")
                a, b = values[left], values[right]
                if (op=="mul" and "%" in (units[left],units[right]) and not {left,right} & {"0","1"}
                        and not (position+1<len(stage.operations) and
                                 stage.operations[position+1][1:]==["div",out,"100"])):
                    raise ValueError(f"{out}: multiplication by percentage points risks a 100-fold error. "
                                     "Use pct(amount,rate) directly or divide the rate by 100 before multiplying.")
                result = _compute(op, a, b, rounding)
                units[out] = unit_result(op, units[left], units[right], left, right)
                deps = lineage[left] | lineage[right]
                if (op == "mul" and (left == "0" or right == "0")) or (
                        left == right and op in {"sub", "div"}) or (op=="pow" and right=="0"):
                    deps = set()
                substantive = (left in derived or right in derived or
                               not ((op in {"add","sub"} and right=="0") or
                                    (op in {"mul","div","pow"} and right=="1") or
                                    (op=="add" and left=="0") or (op=="mul" and left=="1") or
                                    (op in {"min","max"} and left==right)))
                if substantive and deps:
                    derived.add(out)
                else:
                    derived.discard(out)
                steps.append([stage_no, period, out, op, versions.get(left, left), versions.get(right, right),
                              str(result), units[out]])
                versions[out] = len(steps)
                values[out], lineage[out] = result, deps
                written.add(out)
            if preview_fields:
                if any(name not in values for name in preview_fields):
                    if stage_no==len(plan.stages):
                        missing=[n for n in preview_fields if n not in values]
                        actual=list(dict.fromkeys(row[0] for part in plan.stages for row in part.operations))
                        raise ValueError(f"Select exact output variables from {actual[-12:]}. Undefined: {missing[:3]}.")
                    continue
                history.append({"stage":stage_no,"period":period,
                    "values":{k:format(values[k],"f") for k in preview_fields},
                    "units":{k:units[k] for k in preview_fields}})
                continue
            observations = []
            for row in plan.observations:
                if row.stage == stage_no and row.period == period:
                    observed, span = _quantity(text, row)
                    if span in assumption_spans or provenance.disclosed(text,span):
                        raise ValueError("A disclosed input cannot also serve as an observed result.")
                    observations.append((row, observed, spans.get(span)))
                    explicit += 1
            for name, cell in rows.get(period, []):
                unit = stage.units.get(str(cell.column), "%" if cell.value.endswith("%") else stage.unit)
                _unit(text, unit, cell.value)
                row = Observation(name=name, stage=stage_no, period=period, unit=unit,
                                  quote=cell.quote, value=cell.value)
                observations.append((row, _value(cell.value), cell))
            for row, observed, cell in observations:
                name = row.name
                if name not in values or not lineage[name] or (
                        not cell and (name not in written or name not in derived or not lineage[name] & grounded)):
                    raise ValueError(f"Bind {name} to a real calculation from requester inputs in this period.")
                value = values[name]
                if units[name] != row.unit and units[name] != "count":
                    raise ValueError(f"Calculated {name} has unit {units[name]}, not {row.unit}.")
                rounded = value.quantize(Decimal(1).scaleb(observed.as_tuple().exponent), rounding=rounding)
                checked.append({**row.model_dump(), "computed": str(value), "rounded": str(rounded),
                                "matches": observed == rounded, "inputs": sorted(lineage[name]), "node":versions.get(name,name),
                                "derived": bool(name in derived and lineage[name] & grounded),
                                "cell": cell.key if cell else None})
    if preview_fields:
        if not history or not any(k in derived and lineage[k] & grounded for k in preview_fields):
            raise ValueError("Preview a derived value based on requester inputs.")
        return {"inputs":resolved,"rows":history}
    if explicit != len(plan.observations) or not checked:
        raise ValueError("Check a real output with observations or table columns in an executed stage and period.")
    if not any(r["derived"] for r in checked):
        raise ValueError("Checking only copied inputs or constants does not verify a calculated result.")
    return {**plan.model_dump(exclude={"observations"}, exclude_none=True), "inputs":resolved,
            "assumptions":disclosures, "observations":checked,
            "trace":{"columns":["stage","period","output","op","lhs","rhs","value","unit"],"steps":steps}}


def _check_net_dependencies(results, tables):
    """Where a row explicitly lists a fee and a net result, ensure the rate reaches the latter.

    A dependency is necessary but not sufficient for a correct calculation. Do not infer a formula
    from prose, or impose this on gross amounts, zero fees or tables without explicit headers.
    """
    groups = {}
    for result in results:
        for obs in result["observations"]:
            if not obs["cell"]:
                continue
            table, row, column = obs["cell"].split(".")
            headers = tables[table]["headers"]
            if not headers:
                continue
            label = headers[int(column)-1]
            fees, nets = groups.setdefault((table,row), ([],[]))
            dependencies = {(inp["source"],inp["value"]) for name in obs["inputs"]
                            if (inp:=result["inputs"][name])["value"].endswith("%")}
            if re.search(r"\b(?:fees?|commission|charges?|costs?)\b", label, re.I):
                if _value(obs["value"]) and dependencies and not obs["value"].endswith("%"):
                    fees.append(dependencies)
            elif re.search(r"\b(?:net|closing balance|ending balance|after costs|after fees)\b", label, re.I):
                nets.append(dependencies)
    for (table,row), (fees,nets) in groups.items():
        if fees and nets and any(not any(fee & net for net in nets) for fee in fees):
            raise ValueError(f"{table} row {row}: a calculated fee rate never reaches the net result. "
                             "Trace the cost through the balance in payment order or revise the inconsistent table.")



def repair_inputs(checks, sources, text, cells, choose):
    """Ask the same reader about ambiguous literals, never rewrite values or arithmetic."""
    if isinstance(checks,dict):
        checks=[checks]
    if not isinstance(checks,list) or not 1<=len(checks)<=8:
        return checks
    plans=[Calculation.model_validate(c) for c in checks]
    options={}
    rows={}
    hints=_input_hints(sources)
    choices=provenance.choices(text,{(c.start,c.end) for c in cells.values()})
    for idx, plan in enumerate(plans):
        for name,field in plan.inputs.items():
            if (not isinstance(field,Operand) or field.source not in sources or field.quote
                    or not _NUMBER.fullmatch(field.value) or len(field.value)>40
                    or (field.value.endswith("%") and field.unit!="%")):
                continue
            def same(value):
                return (value.endswith("%")==(field.unit=="%") and
                        value.replace(",","").rstrip("%")==field.value.replace(",","").rstrip("%"))
            candidates={f'ref_{r["ref"]}':r for r in hints
                        if r["source"]==field.source and same(r["value"])}
            candidates.update({f'choice_{r["choice"]}':{"source":"assumption","quote":r["quote"]}
                               for r in choices if same(r["value"])})
            if not candidates:
                continue
            try:
                _quantity(sources[field.source],field)
                if all(r["source"]!="assumption" for r in candidates.values()):
                    continue
            except ValueError:
                pass
            if len(options)>=24:
                raise ValueError("Check fewer ambiguous inputs in one calculation. Supply explicit ref or choice IDs.")
            key=f"input_{len(options)+1}"
            options[key]={"variable":name,"value":field.value,"unit":field.unit,
                          "timing":plan.timing,"options":candidates}
            rows[key]=(idx,name,field.unit)
    if not options:
        return checks
    schema={"title":"NumericInputSources","type":"object","additionalProperties":False,
            "required":list(options),"properties":{
                key:{"type":"string","enum":["",*v["options"]]} for key,v in options.items()}}
    answer=choose(options,schema)
    if (not isinstance(answer,dict) or set(answer)!=set(options) or any(
            not isinstance(answer[k],str) or answer[k] not in v["options"] for k,v in options.items())):
        raise ValueError("Unresolved calculation inputs. Use an explicit source or request disclosure "
                         "in a revision with a current passage. Do not approve unsupported values.")
    repaired=deepcopy(checks)
    for key,(idx,name,unit) in rows.items():
        origin,num=answer[key].split("_")
        repaired[idx]["inputs"][name]={origin:int(num),"unit":unit}
    return repaired

def _constant_operands(checks):
    """JSON sometimes represents the three built-in constants as integers, not names."""
    if not isinstance(checks,(list,dict)):
        return checks
    plans=deepcopy(checks)
    for plan in plans if isinstance(plans,list) else [plans]:
        if not isinstance(plan,dict) or not isinstance(plan.get("stages"),list):
            continue
        for stage in plan["stages"]:
            if not isinstance(stage,dict) or not isinstance(stage.get("operations"),list):
                continue
            for index,row in enumerate(stage["operations"]):
                if isinstance(row,str) and len(row)<=180:
                    terms=row.split()
                    if len(terms)==4 and all(_NAME.fullmatch(t) or t in {"0","1","100"} for t in terms):
                        row=stage["operations"][index]=terms
                if isinstance(row,list) and len(row)==3 and row[1]=="set":
                    row=stage["operations"][index]=[row[0],"add",row[2],"0"]
                if not isinstance(row,list) or len(row)!=4:
                    continue
                for i in (2,3):
                    if type(row[i]) is int and row[i] in (0,1,100):
                        row[i]=str(row[i])
    return plans


def _run_plans(checks, name, sources, text, tables, cells):
    if isinstance(checks, dict):
        checks = [checks]
    if not isinstance(checks, list) or not 1 <= len(checks) <= 8:
        raise ValueError(f"Give independent recalculations for {name} before passing it.")
    plans = [Calculation.model_validate(check) for check in checks]
    if sum(stage.repeat * len(stage.operations) for plan in plans for stage in plan.stages) > 10000:
        raise ValueError("Too many operations in this recalculation.")
    try:
        with localcontext() as ctx:
            ctx.prec, ctx.Emax, ctx.Emin = 48, 64, -64
            return [_execute(plan, sources, text, tables, cells) for plan in plans]
    except DecimalException:
        raise ValueError("Undefined arithmetic or out-of-range result in the independent check.") from None


def _standalone_revision(item, target):
    """A documented content refusal can stand on its own without an optional numeric attachment."""
    excerpt = item.get("current_excerpt", "").strip()
    return (item["verdict"] == "revise" and item.get("finding_kind", "content") == "content"
            and item.get("reason", "").strip() and item.get("correction", "").strip()
            and excerpt and excerpt in target["text"]
            and any(char.isalnum() for char in excerpt)
            and all(item.get(k) in (None, target[k]) for k in ("artifact_id", "version")))


def apply(result, scope, submitted, order, opened, *, choose=None):
    """Recalculate only on the authorized independent reviewer's exact submitted edition."""
    targets, sources = scope[:2]
    diagnostics = scope[2] if len(scope)>2 else {}
    voted = {item["name"] for item in result["items"]}
    if not isinstance(submitted, dict) or set(submitted) - (voted & set(targets)):
        raise ValueError("Provide recalculations only for the numerical files in this review decision.")
    for item in result["items"]:
        name = item["name"]
        if name not in targets:
            continue
        target = opened[name, item["sha256"]]
        if (order.capability != "review" or "files.read" not in order.tools
                or order.actor_id == target.get("owner") or target.get("opened_by") != order.actor_id
                or sha256(target["text"].encode()).hexdigest() != item["sha256"]):
            raise ValueError("Recalculation requires the authorized independent reader of this exact edition.")
        if name.lower().endswith(BINARY):
            if item["verdict"]=="pass":
                item.update(verdict="revise", reason="A text artifact cannot serve as a binary spreadsheet.",
                            current_excerpt=target["text"][:100],
                            correction="Commission a CSV or Markdown table with actual data and review that file.")
                result["verdict"] = "revise"
            continue
        if name not in submitted and item["verdict"] == "revise":
            continue
        text = "\n".join(_visible(target["text"]))
        tables, cells = index_tables(text, name)
        try:
            calculations=_constant_operands(submitted.get(name))
            if choose and calculations and item["verdict"]=="pass":
                calculations=repair_inputs(calculations,sources,text,cells,
                    lambda options,schema: choose(name,item["sha256"],options,schema))
            results = _run_plans(calculations, name, sources, text, tables, cells)
        except ValueError as error:
            # Scope, authorization, version and review finding checks are outside this exception.
            # Never use an invalid plan to clear a target, including siblings in a mixed vote.
            if not _standalone_revision(item, target):
                raise
            result["verdict"] = "revise"
            item["numeric_recalculation_rejected"] = {
                "status": "invalid", "reviewer": order.actor_id,
                "target": {k:target[k] for k in ("name", "artifact_id", "version", "sha256", "owner")},
                "reason": "Optional calculation rejected. No numeric clearance. " + str(error).splitlines()[0][:200]}
            continue
        rows = [obs for plan in results for obs in plan["observations"]]
        covered = {r["cell"] for r in rows if r["cell"]}
        mismatch = next((obs for obs in rows if not obs["matches"]), None)
        if not mismatch and item["verdict"]=="pass" and cells.keys()-covered:
            missing = sorted(cells.keys()-covered)
            raise ValueError(f"Check every numeric cell of {name}. Missing table.row.column {missing[:6]}. "
                             "Bind stage.table and stage.columns, then repeat once per row.")
        if not mismatch and item["verdict"]=="pass":
            _check_net_dependencies(results, tables)
        item["numeric_verification"] = {"reviewer": order.actor_id,
            "target": {k: target[k] for k in ("name", "artifact_id", "version", "sha256", "owner")},
            "source_sha256": {k:sha256(s.encode()).hexdigest() for k,s in sources.items()},
            "checked_cells":len(covered), "total_cells":len(cells), "calculations": results}
        if mismatch and item["verdict"] == "pass":
            problem = (f"Recalculation for {mismatch['cell'] or mismatch['name']} at stage "
                       f"{mismatch['stage']}, period {mismatch['period']} gives "
                       f"{mismatch['rounded']} {mismatch['unit']}, but the target shows {mismatch['value']}.")
            item.update(verdict="revise", reason=problem, current_excerpt=mismatch["quote"],
                        correction="Reconcile the reported value with the source inputs and timing. " + problem)
            result["verdict"] = "revise"
        if item["verdict"] == "pass" and diagnostics.get(name):
            finding = diagnostics[name][0]
            item.update(verdict="revise", reason=finding["reason"], current_excerpt=finding["excerpt"],
                        correction=finding["repair"], numeric_conflicts=diagnostics[name])
            result["verdict"] = "revise"


class PreviewStage(_Record):
    repeat: int = Field(default=1,ge=1,le=100)
    operations: list[Step] = Field(min_length=1,max_length=64)


class ScratchExecution(Calculation):
    timing: Annotated[str,StringConstraints(strip_whitespace=True,min_length=1,max_length=900)]


class PreviewPlan(_Record):
    timing: Annotated[str,StringConstraints(strip_whitespace=True,min_length=1,max_length=900)]
    assumptions: list[Label] = Field(default_factory=list,max_length=16)
    inputs: dict[str,Operand | InputReference] = Field(min_length=1,max_length=40)
    stages: list[PreviewStage] = Field(min_length=1,max_length=24)
    rounding: Literal["half_up","half_even","down"] = "half_up"


class NumericPreview(_Record):
    kind: Literal["numeric_preview"]
    calculation: PreviewPlan
    outputs: list[Label] = Field(min_length=1,max_length=24)


def preview_action(raw,scope,order,*,choose=None):
    """A failed authorized scratch calculation is an observation, never evidence of clearance."""
    if not scope or scope[:3]!=(order.id,order.actor_id,order.capability):
        raise ValueError("This order cannot request a numerical preview.")
    try:
        return preview(raw,scope,order,choose=choose)
    except ValueError as exc:
        if hasattr(exc,"errors"):
            errors=exc.errors(include_url=False,include_input=False)
            reason=" | ".join(".".join(map(str,e["loc"]))+" "+e["msg"] for e in errors[:3])
        else:
            reason=str(exc)
        return {"kind":"numeric_preview","result":{"ok":False,"approval":False,
            "actor":order.actor_id,"order":order.id,"error":reason[:450],
            "next":"No values calculated. Try a smaller calculation with just four-part operations "
                   "or proceed to the assigned submission or independent review. Do not claim a verified result."}}


def _scratch(raw):
    # A preview has no table to bind. Ignore empty presentation fields only.
    if not isinstance(raw,dict) or not isinstance(raw.get("calculation"),dict):
        return raw
    plan=dict(raw["calculation"])
    if plan.get("observations")==[]:
        plan.pop("observations")
    if isinstance(plan.get("stages"),list):
        stages=[]
        for item in plan["stages"]:
            if not isinstance(item,dict):
                return raw
            stage=dict(item)
            if stage.get("table") in (None,""):
                stage.pop("table",None)
            if stage.get("columns")=={}:
                stage.pop("columns")
            if isinstance(stage.get("operations"),list):
                stage["operations"]=[[op[0],"add",op[2],"0"]
                    if isinstance(op,list) and len(op)==3 and op[1]=="set" else op
                    for op in stage["operations"]]
            stages.append(stage)
        plan["stages"]=stages
    return {**raw,"calculation":plan}


def preview_sources(goal,answers,opened,order):
    sources={"task":goal, **{f"answer{i}":v for i,v in enumerate(answers,1)}}
    if "files.read" in order.tools:
        sources.update({f"input{i}":row["text"] for i,row in enumerate(opened.values())
                        if row.get("owner")=="requester"})
    return sources


def offer(packet, schema, goal, answers, opened, order, remaining):
    """Authorize a read-only calculation for this one order, never a review clearance."""
    request = "\n".join([goal,*answers])
    if not remaining or not (_DIRECT.search(request) or (_TABLE.search(request) and _FORECAST.search(request))):
        return None
    if order.capability=="produce":
        packet["input_provenance"]=(
            "For each model choice used, put a unique disclosure in the same calculation document outside "
            "tables: Assumption [descriptive label] = literal with unit. One input per line. Give the rationale "
            "separately. Use disclosure_lines for retained preview choices only. Never relabel given facts "
            "or computed outputs as assumptions. In prose relate derived results to their formulas.")
    if sum(obs.get("tool")=="numeric.preview" for obs in packet.get("tool_observations",()))>=2:
        return None
    tools=set(order.tools)
    if order.capability=="review":
        if "files.read" not in tools or remaining<=len(set(order.required_checks)):
            return None
    elif order.capability!="produce" or not {"files.write","artifacts.export"} <= tools:
        return None
    sources=preview_sources(goal,answers,opened,order)
    if sum(len(_NUMBER.findall(v)) for v in sources.values())<2:
        return None
    spec=NumericPreview.model_json_schema()
    compact_operations(spec,"PreviewStage")
    schema["$defs"].update(spec.pop("$defs",{}))
    schema["oneOf"].append(spec)
    packet["numeric_preview"]={
        "literal_inputs":_input_hints(sources),
        "instructions":(
            "Compute one small check. Every output MUST be an exact variable assigned by an operation. "
            'Compact operations like ["cost pct amount rate","net sub amount cost"] are accepted. '
            "Use pct(quantity,rate) for a share of quantity and points(part,total) for a percentage. "
            "Never use mul with a raw % or divide pct again. For recurring flows explicitly order "
            "start, changes, charges, growth and end. Use separate stages for setup and reporting. "
            "For alternatives fork from a preserved opening balance. Track gross changes and net results. "
            "Each stage contains operations and optional repeat ONLY. No table, columns, code, files or observations. "
            'Example {"kind":"numeric_preview","outputs":["left"],"calculation":{"timing":"shrink each cycle",'
            '"inputs":{"left":{"ref":1,"unit":"kg"},"loss":{"ref":2,"unit":"%"}},'
            '"stages":[{"repeat":3,"operations":[["lost","pct","left","loss"],["left","sub","left","lost"]]}]}}. '
            "Use numbered literals for requester values. Give explicit choices as source=assumption, "
            "value and unit. For each chosen input in the final calculation, add one visible line in the SAME "
            "document outside the table: Assumption [meaningful label] = value with unit. Explain the rationale "
            "on another line. Distinguish original facts, proposed choices and derived results. Use separate "
            "labels for equal amounts with different meanings. Derive changes by subtracting "
            "the opening amount from the target. Never assume a derived total or a fee. "
            "[out,op,left,right] uses variables or 0,1,100. "
            "Use add/sub/mul/div/min/max/pow/round, grow/reduce(amount,points) for the new balance, "
            "pct(amount,points) for a change, gross(net,feePoints), "
            "absdiff(before,after). Run preliminary periods before the reporting stage. "
            "Request net balances, signed changes and charges. Check every result against your final text. "
            "Preview never counts as independent verification or release.")}
    return order.id, order.actor_id, order.capability, sources


def _literal_formats(data,sources):
    """Match punctuation in scratch operands only when the whole source has one equivalent token."""
    for item in data["inputs"].values():
        value=item.get("value")
        source=sources.get(item.get("source"))
        if (not value or item.get("quote") or not source or not _NUMBER.fullmatch(value)
                or len(value)>40 or (value.endswith("%") and item.get("unit")!="%")):
            continue
        percentage=item.get("unit")=="%"
        stripped=value.replace(",","").rstrip("%")
        matches=[m for m in _NUMBER.finditer(source)
                 if m[0].endswith("%")==percentage and m[0].replace(",","").rstrip("%")==stripped]
        if len(matches)!=1 or matches[0][0]==value:
            continue
        # Bind only display differences (grouping separators or a percent sign
        # already explicit in the unit). Never infer an input from another source.
        token=matches[0]
        quote=source[max(0,token.start()-20):token.end()+20]
        if len(quote)<=350 and source.count(quote)==1:
            item.update(value=token[0],quote=quote)


def bind_preview(proposal,sources,choose):
    """Let this producer identify an ambiguous requester token before execution."""
    raw=deepcopy(proposal)
    fields=raw["calculation"]["inputs"]
    hints=_input_hints(sources)
    for name,item in fields.items():
        if not isinstance(item,dict) or type(item.get("ref"))!=int or "value" not in item:
            continue
        candidate=next((h for h in hints if h["ref"]==item["ref"]),None)
        if (candidate and item["value"]==candidate["value"] and
                all(item.get(k,candidate[k])==candidate[k] for k in ("source","quote"))
                and set(item)<={"source","quote","ref","value","unit"} and "unit" in item):
            fields[name]={"ref":item["ref"],"unit":item["unit"]}
    request=NumericPreview.model_validate(raw)
    plan=request.calculation.model_dump(exclude_none=True)
    _literal_formats(plan,sources)
    options={}
    names={}
    for name,field in plan["inputs"].items():
        if "ref" in field or field.get("quote") or field.get("source") not in sources:
            continue
        value=field["value"]
        if not _NUMBER.fullmatch(value) or len(value)>40 or (value.endswith("%") and field["unit"]!="%"):
            continue
        choices={str(h["ref"]):h for h in hints if h["source"]==field["source"] and
                 h["value"].endswith("%")== (field["unit"]=="%") and
                 h["value"].replace(",","").rstrip("%")==value.replace(",","").rstrip("%")}
        if len(choices)<2:
            continue
        key="operand_"+str(len(options)+1)
        names[key]=name
        options[key]={"name":name,"unit":field["unit"],"candidates":choices}
    if options:
        schema={"type":"object","title":"PreviewLiteralSelection","required":list(options),
                "properties":{k:{"type":"string","enum":["",*v["candidates"]]} for k,v in options.items()},
                "additionalProperties":False}
        answer=choose(options,schema)
        if (not isinstance(answer,dict) or set(answer)!=set(options)
                or any(not isinstance(answer[k],str) or answer[k] not in v["candidates"] for k,v in options.items())):
            raise ValueError("Select a matching requester reference by context or derive the missing input.")
        for k,name in names.items():
            fields[name]={"ref":int(answer[k]),"unit":options[k]["unit"]}
    return raw


def preview(raw, scope, order, *, choose=None):
    if not scope or scope[:3]!=(order.id,order.actor_id,order.capability):
        raise ValueError("This order cannot request a numerical preview.")
    proposal=_scratch(raw)
    if isinstance(proposal,dict):
        proposal={**proposal, "calculation":_constant_operands(proposal.get("calculation"))}
    if (choose and order.capability=="produce" and isinstance(proposal,dict)
            and isinstance(proposal.get("calculation"),dict) and isinstance(proposal["calculation"].get("inputs"),dict)):
        proposal=bind_preview(proposal,scope[3],choose)
    request=NumericPreview.model_validate(proposal)
    if len(set(request.outputs)) != len(request.outputs) or not all(_NAME.fullmatch(n) for n in request.outputs):
        raise ValueError("Select distinct, named output variables.")
    data=request.calculation.model_dump()
    _literal_formats(data,scope[3])
    # A scratch value explicitly tagged as an assumption is local to this preview.
    # Keep each variable distinct even when two assumed operands share a literal.
    # Final review still requires an actual quote in the authored material.
    assumed=[(name,item) for name,item in data["inputs"].items()
             if item.get("source")=="assumption" and not item.get("quote")]
    for name,item in assumed:
        literal=item["value"]
        if len(literal)>40 or not _NUMBER.fullmatch(literal):
            raise ValueError("Supply a complete signed literal for each assumed input.")
        quote=f"Assumption [{name}] = {literal} ({item['unit']})"
        item["quote"]=quote
        if quote not in data["assumptions"]:
            data["assumptions"].append(quote)
    plan=ScratchExecution.model_validate(data)
    if sum(s.repeat*len(s.operations) for s in plan.stages)>10000:
        raise ValueError("Too many preview operations.")
    if sum(s.repeat for s in plan.stages)*len(request.outputs)>600:
        raise ValueError("Preview at most 600 values per action.")
    sources=scope[3]
    try:
        with localcontext() as ctx:
            ctx.prec,ctx.Emax,ctx.Emin=48,64,-64
            trace=_execute(plan,sources,"\n".join(plan.assumptions),{},{},preview_fields=request.outputs)
    except DecimalException:
        raise ValueError("Undefined or out-of-range preview arithmetic.") from None
    return {"kind":"numeric_preview","result":{"ok":True,"approval":False,"actor":order.actor_id,
        "order":order.id,"timing":plan.timing,"assumptions":plan.assumptions,
        "source_sha256":{k:sha256(v.encode()).hexdigest() for k,v in sources.items()},
        "disclosure_lines":provenance.suggest(trace["inputs"]),
        "inputs":trace["inputs"],"columns":["stage","period",*request.outputs],
        "program":request.model_dump(exclude_none=True),
        "stage_units":{str(r["stage"]):r["units"] for r in trace["rows"]},
        "units":trace["rows"][-1]["units"],
        "rows":[[r["stage"],r["period"],*(r["values"][k] for k in request.outputs)] for r in trace["rows"]]}}
