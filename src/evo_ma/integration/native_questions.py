"""Leader decisions at the boundary between team work and a requester decision."""

from evo_ma.contracts import canonical_json
from .native_software_receipts import review_handoff as review_handoff


ROUTES = ("team_work", "public_evidence", "private_information", "requester_choice", "authorization")
REQUESTER_ROUTES = {"private_information", "requester_choice", "authorization"}


def repairable_inputs(run, question):
    """Pin a repair to an opened direct input, its existing owner and the current commission."""
    if (run.get("named_amendment") or not question.get("order") or question.get("phase")!="WORKING"
            or run.get("delivery")):
        return {}
    current=next((o for o in run["orders"] if o["status"]!="done"),None)
    if (not current or current["id"]!=question["order"] or current["actor_id"]!=question.get("actor")
            or current["capability"]!="produce" or "files.read" not in current["tools"]):
        return {}
    action=next((e for e in reversed(run.get("events",[])) if e["event"]=="member_action"
                 and e.get("actor")==current["actor_id"] and e["order"]==current["id"]),{})
    if action.get("action")!="ask":
        return {}
    result={}
    for source in run["orders"]:
        if (source["id"] not in current["depends_on"] or source["status"]!="done"
                or source["capability"]!="produce"
                or not {"files.write","artifacts.export"}<=set(source["tools"])):
            continue
        for ref in source.get("files",[]):
            if (ref["name"] in source["outputs"] and ref["owner"]==source["actor_id"]
                    and ref["sha256"] in action.get("opened",()) and ref in run["staged_files"]
                    and not any(old["name"]==ref["name"] for old in run.get("prior",()))
                    and not any(e.get("event")=="input_repair_requested" and e["ref"]==ref
                                for e in run.get("events",[]))):
                result[ref["name"]]={"producer":source["id"],"ref":ref}
    return result


def route_question(decide, leader, run, question, catalog):
    orders = [{"id":o["id"], "actor":o["actor_id"], "activity":o.get("activity") or o["goal"],
               "status":o["status"], "tools":o.get("tools", []), "inputs_from":o.get("depends_on", []),
               "outputs_due":o.get("outputs", []), "files":[(r["name"], r["version"]) for r in o.get("files", [])]}
              for o in run["orders"]]
    completed = [o["id"] for o in orders if o["status"] == "done" and o["files"]]
    system = leader["instructions"] + """
You are responsible for resolving team problems before involving the requester.
Classify the proposed question. Select team_work for file paths, handoffs, work-order
permissions, program errors, tests, formatting, resolving review disagreements, and
routine choices the requester delegated. Give the responsible member one concrete
next action or a justified assumption. You can attach the files of a completed order
by selecting its ID. A read-only review returns votes and available checks on its inputs,
never a new report. If an author needs test evidence, point to the opened program and
review receipts. Have the author submit reproducible commands with expected results for
independent replay. Do not invent observations or request a nonexistent report.
For a missing public fact use public_evidence if the team may
look it up. Ask the requester only for essential nonpublic information they own,
a material decision that cannot be made under their instructions, or their explicit
authorization. State exactly which decision or piece of information is needed. Check prior
answers first. A material preference that changes the recommendation belongs to the requester.
Permission to use assumptions or to choose routine details never supplies a personal preference.
If current instructions conflict and neither supersedes the other, ask which requirement controls.
Do not grant consent on the requester's behalf, sign files, relax required checks or
invent evidence. If the same attempted internal remedy did not work, use its
recorded outcome to choose a different feasible action. Compare the member's grants with the
whole team's tools. A teammate who lacks a public lookup grant is not evidence that the
requester must visit the website. If lookup is disabled, use the supplied material and
identify the limit on verification. Only request an attachment if a requirement truly
depends on a specific nonpublic source the requester can provide."""
    context = {"task":run["goal"], "instructions":run["requirements"], "proposed_question":question,
               "orders":orders, "available_tools":list(catalog),
               "previous_internal_actions":run.get("internal_question_actions", [])[-4:]}
    schema = {"title":"RouteTeamQuestion", "type":"object", "additionalProperties":False,
              "required":["route","guidance","source_order"], "properties":{
                  "route":{"type":"string","enum":list(ROUTES)},
                  "guidance":{"type":"string","minLength":1},
                  "source_order":{"type":"string","enum":["",*completed]}}}
    eligible=repairable_inputs(run,question)
    if eligible:
        context["repairable_inputs"]=eligible
        system+=("""
If a current upstream artifact is incomplete or defective and prevents further work,
choose team_work and set repair_file to that exact filename. This sends a repair to
the existing producer and invalidates affected downstream work. In guidance specify
the observable defect, necessary repair and retest. Leave source_order empty. A text
instruction alone cannot reopen an order. If an old failure may be stale, direct a
fresh test on the current version first. For other issues use empty repair_file.""")
        schema["properties"]["repair_file"]={"type":"string","enum":["",*eligible]}
        schema["required"].append("repair_file")
    result = decide([{"role":"system","content":system},
                     {"role":"user","content":canonical_json(context)}], schema)
    if (not isinstance(result,dict) or result.get("route") not in ROUTES
            or not isinstance(result.get("guidance"),str) or not result["guidance"].strip()
            or result.get("source_order") not in ["", *completed]):
        raise ValueError("The leader must classify the question and choose a concrete response within the plan.")
    if (result.get("repair_file","") not in ["",*eligible] or (result.get("repair_file") and
            (result["route"]!="team_work" or result["source_order"]))):
        raise ValueError("Return only a current repairable input to its owner. No combined handoff or approval.")
    return result
