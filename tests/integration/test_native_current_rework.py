from hashlib import sha256

import pytest

from evo_ma.integration import native_work


def opened(name, text):
    return {"name":name, "text":text, "owner":"writer", "version":2, "sha256":sha256(text.encode()).hexdigest()}


def review(target, **kwargs):
    support = kwargs.pop("support", [])
    item = {"name":target["name"], "sha256":target["sha256"], "verdict":"revise",
            "reason":"An observable requirement remains unmet.", "correction":"Complete the required section."}
    item.update(kwargs.pop("item", {}))
    order = {"id":"inspect", "actor_id":"reader", "goal":"Inspect the release package.",
             "capability":"review", "outputs":[], "acceptance":["Include access hours and the emergency point of contact."],
             "tools":["files.read","code.test"], "depends_on":["publish"], "required_checks":kwargs.pop("required", [])}
    return native_work.perform(lambda *_:{"kind":"review", "verdict":item["verdict"], "items":[item]},
        order=order, actor={"actor_id":"reader","instructions":"Verify the commissioned output."},
        goal=order["goal"], inputs=[target,*support], review_targets=[target], verify_findings=True, **kwargs)


def test_corrected_text_cannot_be_returned_for_quote_only_in_previous_version_or_support():
    revised = opened("shelter.md", "Access hours: 09:00–18:00. Emergency contacts: pending.")
    source = opened("note.txt", "Old posted hours: always closed.")
    for stale in ("Access hours: closed.", "Old posted hours: always closed."):
        with pytest.raises(ValueError, match="absent from this version"):
            review(revised, support=[source], item={"current_excerpt":stale})
    action = review(revised, support=[source], item={"current_excerpt":"Emergency contacts: pending.",
        "reason":"The revised notice supplies hours but omits the required contact.",
        "correction":"Add an obtainable emergency contact under Emergency contacts."})
    assert action["verdict"] == "revise" and "contact" in action["items"][0]["correction"]
    assert review(revised, item={"verdict":"pass","reason":"Current hours match."})["verdict"] == "pass"
    previous = {revised["name"]:"Access hours: always closed for safety. Emergency contacts: pending."}
    with pytest.raises(ValueError, match="superseded wording"):
        review(revised, previous_targets=previous, item={"current_excerpt":"Emergency contacts: pending.",
               "reason":"The notice still says it is always closed for safety."})


def test_a_failure_receipt_must_be_the_current_version_and_latest_attempt_on_its_snapshot():
    target = opened("indexer.py","print('index ready')")
    config = opened("settings.json",'{"mode":"stream"}')
    snapshot = {r["name"]:r["sha256"] for r in (target, config)}
    def check(ident, hashes, passed):
        return {"tool":"code.test","result":{"ok":True,"passed":passed,"request_id":ident,
                "verification_id":"runner","snapshot_hashes":hashes}}
    past = check("older-config",{**snapshot,"settings.json":"a"*64},False)
    failed = check("current-failure",snapshot,False)
    passed = check("current-success",snapshot,True)
    for observations, ident in (([past],"older-config"), ([failed,passed],"current-failure")):
        with pytest.raises(ValueError, match="failed execution receipt"):
            review(target,support=[config],observations=observations,item={"failed_request_id":ident})
    result = review(target,support=[config],observations=[past,failed],item={"failed_request_id":"current-failure"})
    assert result["items"][0]["failed_request_id"] == "current-failure"
    with pytest.raises(ValueError,match="before passing"):
        review(target,support=[config],observations=[passed,failed],required=["code.test"],
               item={"verdict":"pass","reason":"Looks good."})


def test_current_contention_result_replaces_previous_fault_and_correction():
    target = opened("permits.py","with advisory_lock: register(permit)")
    manifest = opened("shared-check.json",'{"entry":"permits.py"}')
    snapshot = {r["name"]:r["sha256"] for r in (target, manifest)}
    reason = "Both clients obtained overlapping unequal intervals."
    obs = {"tool":"code.test","result":{"ok":True,"passed":False,"verification_id":"runner",
           "request_id":"fresh-probe","snapshot_hashes":snapshot,"shared_contention":{
           "mode":"interval", "clients":2, "status":"failed", "file_hashes":snapshot,
           "entry":target["name"],"reason":reason}}}
    result = review(target, support=[manifest], observations=[obs], shared_check="interval", required=["code.test"],
                    shared_outputs=["permits.py","shared-check.json"],
                    item={"reason":"A prior version crashed.", "correction":"Add an advisory lock."})["items"][0]
    assert reason in result["reason"] and "crashed" not in result["reason"]
    assert "overlapping unequal intervals" in result["correction"] and "lock" not in result["correction"]
    assert result["failed_request_id"] == "fresh-probe"
