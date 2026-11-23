from copy import deepcopy

from evo_ma.integration import shared_review


def test_independent_reviewer_recovers_only_the_producers_exact_tested_bundle():
    scope = "group:claims"
    def ref(name, media):
        return {"artifact_id": name, "version": 1, "sha256": name * 3, "media_type": media}
    entry, interface, helper = (ref("desk", "text/x-python"), ref("adapter", "application/json"),
                                ref("store", "text/x-python"))
    package = [entry, interface, helper]
    names = ["desk.py", "shared-check.json", "store.py"]
    state = {"root_task_id":"root", "tasks":{
        "root":{"input":{"goal":"Build a shared booking system with two independent clients.", "scope_id":scope}},
        "producer":{"status":"DONE", "input":{"scope_id":scope}, "artifact_refs":package.copy()}},
        "artifacts":{f"{r['artifact_id']}:1":{"ref":r, "filename":n, "artifact_io":"gateway",
                     "scopes":[scope],"source_task_id":"producer"} for r,n in zip(package,names)},
        "requests":{"req":{"request_id":"req","task_id":"producer","scope_id":scope,
            "result":{"request_id":"req","ok":True,"data":{"tool_name":"code.test","sandbox_verification_id":"sandbox",
            "artifact_refs":package,"shared_contention":{"file_hashes":dict(zip(names,[r["sha256"] for r in package]))}}}}}}
    review = {"input":{"inputs":[entry], "scope_id":scope}}
    assert shared_review.tested_companions(state,review) == [interface,helper]
    review["input"]["inputs"] += [interface,helper]
    review["tested_package_support"] = [interface,helper]
    assert shared_review.tested_companions(state,review) == [interface,helper]
    for field,value in [("scopes",["group:other"]),("source_task_id","sibling"),("artifact_io","private")]:
        changed = deepcopy(state)
        changed["artifacts"]["adapter:1"][field] = value
        assert not shared_review.tested_companions(changed,review)
    state["tasks"]["producer"]["artifact_refs"].remove(interface)
    assert not shared_review.tested_companions(state,review)
