"""Leader decisions at the boundary between team work and a requester decision."""

from evo_ma.contracts import canonical_json


ROUTES = ("team_work", "public_evidence", "private_information", "requester_choice", "authorization")
REQUESTER_ROUTES = {"private_information", "requester_choice", "authorization"}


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
by selecting its ID. For a missing public fact use public_evidence if the team may
look it up. Ask the requester only for essential nonpublic information they own,
a material decision that cannot be made under their instructions, or their explicit
authorization. State exactly which decision or piece of information is needed.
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
    result = decide([{"role":"system","content":system},
                     {"role":"user","content":canonical_json(context)}], schema)
    if (not isinstance(result,dict) or result.get("route") not in ROUTES
            or not isinstance(result.get("guidance"),str) or not result["guidance"].strip()
            or result.get("source_order") not in ["", *completed]):
        raise ValueError("The leader must classify the question and choose a concrete response within the plan.")
    return result
