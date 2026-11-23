from hashlib import sha256

import pytest

from evo_ma.integration import native_work
from evo_ma.integration.shared_acceptance import MANIFEST


MAKER = {"actor_id":"builder", "instructions":"Build the requested tool."}
READER = {"actor_id":"auditor", "instructions":"Check the user's experience."}
CATALOG = ["files.read", "files.write", "artifacts.export", "code.test"]
GOAL = "Build a shared inventory service. Competing users must never oversell the final unit."


def plan(goal=GOAL, updates=()):
    proposed = {"deliverables":["inventory.py", "help.md"], "orders":[
        {"id":"make", "actor_id":"builder", "capability":"produce", "goal":"Implement.", "depends_on":[],
         "tools":["files.write", "artifacts.export"], "outputs":["inventory.py", "help.md"],
         "acceptance":["Runnable package."]},
        {"id":"inspect", "actor_id":"auditor", "capability":"review", "goal":"Verify actual behavior.",
         "depends_on":["make"], "tools":["files.read"], "outputs":[], "acceptance":["Works for users."]}]}
    return native_work.plan(lambda *_:proposed, actor=MAKER, roster=[MAKER, READER], goal=goal,
                            tools=CATALOG, scope_updates=updates)


def test_shared_request_binds_registered_probe_to_independent_reader_not_customer_package():
    p = plan()
    producer, reader = p["orders"]
    assert MANIFEST in producer["outputs"] and MANIFEST not in p["deliverables"]
    assert reader["shared_check"] == "exclusive" and reader["required_checks"] == ["code.test"]
    for unrelated in ("Write a report about a shared reservation system.",
                      "Build a read-only dashboard for a shared registry.",
                      "Build a personal booking application."):
        assert "shared_check" not in plan(unrelated)["orders"][1]
    assert "shared_check" not in plan(updates=["Only a single user needs it."])["orders"][1]


@pytest.mark.parametrize("state", ["missing","older dependency","package only","wrong mode","failed","passed"])
def test_exact_concurrent_evidence_before_software_pass_with_separate_docs(state):
    p = plan()
    maker, reader = p["orders"]
    order = {k:v for k,v in reader.items() if k in native_work.Order.model_fields}
    inputs = [{"name":n, "owner":"builder", "text":n, "sha256":sha256(n.encode()).hexdigest()}
              for n in maker["outputs"]]
    targets = [r for r in inputs if r["name"] in p["deliverables"]]
    hashes = {r["name"]:r["sha256"] for r in inputs}
    proof = {"mode":"exclusive", "clients":2, "status":"passed", "file_hashes":hashes}
    result = {"ok":True, "passed":True, "verification_id":"verified", "snapshot_hashes":hashes,
              "shared_contention":proof}
    if state == "older dependency": result["snapshot_hashes"] = {**hashes, MANIFEST:"a"*64}
    if state == "package only": result.pop("shared_contention")
    if state == "wrong mode": proof["mode"] = "independent_updates"
    if state == "failed": proof.update(status="failed", reason="Both users obtained the exclusive unit.")
    observations = [] if state == "missing" else [{"tool":"code.test", "result":result}]
    def decide(*_):
        assert state not in {"missing","older dependency"}
        return {"kind":"review", "verdict":"pass", "items":[
            {"name":r["name"],"sha256":r["sha256"],"verdict":"pass","reason":"The item is complete."}
            for r in targets]}
    action = native_work.perform(decide, actor=READER, order=order, goal=GOAL, inputs=inputs,
        observations=observations, review_targets=targets, shared_check=reader["shared_check"],
        shared_outputs=reader["shared_outputs"])
    if state in {"missing","older dependency"}:
        assert action == {"kind":"tool", "tool":"code.test", "arguments":{"suite":"public"}}
    else:
        items = {i["name"]:i["verdict"] for i in action["items"]}
        assert items["help.md"] == "pass"
        assert items["inventory.py"] == ("pass" if state=="passed" else "revise")
        if state == "failed":
            assert "Both users obtained" in action["items"][0]["reason"]
