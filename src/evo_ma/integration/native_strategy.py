"""Advisory planning from current constraints. No filename-based dispatch or tool grants."""
import re
from . import native_editions


def choose(goal, tools, updates=(), *, has_prior=False, supplied=False, shared=False):
    text="\n".join([goal,*(s for s in updates if isinstance(s,str))])
    tools=set(tools)
    hints=[]
    def contains(pattern):
        return bool(re.search(pattern,text,re.I))
    build=contains(r"\b(?:implement|build|create|develop|deliver|write|modify|upgrade|extend|fix)\b.{0,80}\b(?:app|application|program|cli|script|software|service|website|server|tool)\b|开发|编写程序|实现.{0,10}应用")
    compute=contains(r"\b(?:calculat\w*|simulat\w*|projections?|scenarios?|recompute|forecast\w*|cash flows?)\b|计算|测算|模拟|逐年|逐月") and len(re.findall(r"\d+(?:\.\d+)?",text))>=2
    time_series=compute and contains(r"\b(?:each|every|per)\s+(?:\w+\s+)?(?:cycle|year|month|day|period|step)\b|"
        r"\b(?:annual(?:ly)?|monthly|year-by-year|month-by-month|recurr\w*|repeated\w*|cycles?|periods?)\b|每年|每月|逐期|递推")
    executable="code.run" in tools and "files.read" in tools
    if has_prior:
        hints.append(("continuation","Map previous approved inputs to the new outputs. Reuse exact versions, "
                      "verify old behavior and the new path, and keep unrelated files outside the change."))
    if supplied:
        hints.append(("sources","Open assigned sources. Separate their constraints, proposals and verified facts. "
                      "For disagreements preserve attribution and route only decisions that the requester owns."))
    if build or shared:
        if executable:
            hints.append(("behavior","Prefer one runnable entry with an isolated noninteractive self-test exercising "
                "real behavior and failure paths. Assign execution to the implementer, dependent documentation "
                "author and independent reviewer. Give each the actual application. For persistence test restart. "
                "Prefer one coherent guide with rule-by-rule evidence when no separate files are required. "
                "Record current results only. Recheck dependent claims after changes to the application."))
        else:
            hints.append(("inspection","Plan source inspection and reproducible user-run tests. Separate expectations "
                          "from observed behavior. Do not claim execution without an available runtime."))
    if compute:
        if not build and contains(r"\b(?:tables?|tabulate|tabular)\b"):
            hints.append(("scenario_report","For an analytical document commission ONE .md covering all scenarios, "
                          "tables and prose together, plus independent review of that exact file. Its producer has a "
                          "built-in executable model with phased recurrence and automatic table rendering. No helper "
                          "script or separate summary order needed unless the requester requires such products."))
        if time_series and executable:
            hints.append(("recurrence","Use the built-in executable report model for numeric Markdown tables. "
                "For standalone software run and pin its exact output for a different reviewer. "
                "Check date of origin, all intervening periods, event order, every change, cost and end state. "
                "Reconstruct results independently from the original inputs. Keep internal files out of user delivery."))
        else:
            hints.append(("arithmetic","Use a short Decimal calculation per scenario with explicit source variables, "
                          "choices and units. Compute differences before costs. Check each table independently."))
        hints.append(("unknowns","Resolve material private limits or timing choices with the requester before "
                      "choosing a scenario. Do not ask for facts already supplied or internal method choices."))
    limits=native_editions.limits(text)
    if limits:
        hints.append(("editions","Assign distinct outputs for independently bounded editions. Use one writer "
                      "when roles permit. Keep verifiable facts, attribution and required disclosures consistent. "
                      "Aim near the middle of each interval, counting prose separately from tables."))
    if not hints:
        return {}
    return {"constraints":[dict(method=label,advice=advice) for label,advice in hints],
            "scope":"Apply compatible suggestions only. Current roles, grants and requester requirements govern."}


def writing_pair(packet,names):
    if len(names)!=2 or len(set(names))!=2 or packet.get("tool_observations") or packet.get("received_files"):
        return False
    if any(packet.get(k) for k in ("failed_guides","guide_checks","numeric_preview","numeric_verification",
                                   "current_feedback","external_input_acceptance")):
        return False
    rules=packet.get("edition_limits") or []
    relevant=[r for r in rules if r["filename"] in names]
    return (len(relevant)==2 and {r["filename"] for r in relevant}==set(names)
            and all(n.lower().endswith((".md",".txt",".markdown",".rst")) for n in names)
            and all(r.get("maximum") and not r.get("section") for r in relevant)
            and sum(r["maximum"] for r in relevant)<=750)
