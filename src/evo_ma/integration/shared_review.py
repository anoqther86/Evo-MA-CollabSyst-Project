"""Independent ordinary QA on the exact exported public application."""
from .shared_acceptance import MANIFEST, confirmed_failure, failure_message


def tested_companions(state, task):
    """Recover the exact public runner package submitted by the producer of the reviewed entry."""
    from .shared_acceptance import required_for_run
    inputs = task["input"]["inputs"]
    entries = [ref for ref in inputs if ref.get("media_type") == "text/x-python"
               and ref not in task.get("tested_package_support", [])]
    if not entries or not state.get("requests") or not required_for_run(state):
        return []
    scope = task["input"]["scope_id"]
    files = state["artifacts"]
    def record(ref):
        return files.get(f"{ref['artifact_id']}:{ref['version']}", {})
    packages = []
    for req in state["requests"].values():
        receipt = req.get("result") or {}
        data = receipt.get("data") or {}
        if (req.get("scope_id") != scope or data.get("tool_name") != "code.test"
                or not receipt.get("ok") or receipt.get("truncated") or not data.get("sandbox_verification_id")
                or receipt.get("request_id") != req.get("request_id")):
            continue
        refs = data.get("artifact_refs", [])
        producer = state["tasks"].get(req.get("task_id"), {})
        hashes = (data.get("shared_contention") or {}).get("file_hashes", {})
        if (not hashes.get(MANIFEST) or producer.get("status") != "DONE"
                or producer["input"]["scope_id"] != scope or not all(ref in refs for ref in entries)):
            continue
        if not all(ref in producer.get("artifact_refs", []) and record(ref).get("ref") == ref
                   and record(ref).get("source_task_id") == req["task_id"] and scope in record(ref).get("scopes", [])
                   and record(ref).get("artifact_io") == "gateway" and hashes.get(record(ref).get("filename")) == ref["sha256"]
                   for ref in refs):
            continue
        if any(record(a).get("filename") == record(b).get("filename") and a != b for a in refs for b in inputs):
            continue
        companions = sorted((ref for ref in refs if ref not in entries), key=lambda ref: ref["artifact_id"])
        if companions not in packages:
            packages.append(companions)
    return packages[0] if len(packages) == 1 else []


def formal_failure(task, context, services):
    from evo_ma.agents.requirements import human_requirement_control
    from evo_ma.agents.reviewer.code_review import evidence
    from evo_ma.contracts import validate_reply

    if (human_requirement_control(task, context) or context.remaining_budget.remaining_seconds <= 0
            or context.remaining_budget.steps_remaining <= 0
            or any(m.scope_id != task.scope_id for m in context.messages)
            or any(m.owner_agent != "reviewer" or m.scope_id != task.scope_id
                   for m in [*context.memories,*services.memories])):
        return None
    current = evidence(task, context, snapshot_tests=True)
    if current["read_refs"] != current["expected"]:
        return None
    digests = {r.sha256 for r in task.inputs}
    for event,receipt in current["tests"].items():
        finding = confirmed_failure(receipt,digests,context.scenario["requires_shared_contention"])
        if finding:
            message = failure_message(finding)
            issue = {"location":finding["filename"],"criterion":"Concurrent normal use of the public application.",
                     "severity":"error", "observed":finding["observed"] + " Reproduce: " + finding["reproduce"],
                     "expected":finding["repair"],"evidence_event_ids":[event]}
            return validate_reply({"task_id":task.task_id,"kind":"submit","payload":{"result_type":"review",
                "verdict":"changes_requested","issues":[issue],"summary":message,
                "evidence_event_ids":[*sorted(current["reads"]),event],
                "artifact_refs":[],"reviewed_artifacts":[r.model_dump(mode="json") for r in task.inputs]},
                "resume_state":{**context.resume_state,"review_origin":"verified_shared_user_failure"}},task,context)
    return None


def check_work_order(task, context, services, files, reads, state, action, advice):
    mode = context.scenario["requires_shared_contention"]
    refs = [ref.model_dump(mode="json") for ref, item in zip(task.inputs, files)
            if item["use"] != "previous version for comparison" and
            (item["use"] != "support" or item["filename"] == MANIFEST or
             ref.model_dump(mode="json") in context.scenario.get("tested_package_support", []))]
    hashes = {r["sha256"] for r in refs}
    evidence = [read["evidence_event_ids"][0] for read in reads.values()]
    passed, unavailable = None, None
    for obs in context.observations:
        receipt = obs.payload
        data = receipt.get("data") or {}
        if (obs.type != "tool" or data.get("tool_name") != "code.test"
                or receipt.get("request_id") != obs.request_id or not obs.evidence_event_ids
                or len(data.get("artifact_refs", [])) != len(refs)
                or any(r not in refs for r in data.get("artifact_refs", []))):
            continue
        proof = data.get("shared_contention") or {}
        verified = receipt.get("ok") and not receipt.get("truncated") and obs.status in ("ok","success")
        if verified and (finding := confirmed_failure(data,hashes,mode)):
            message = failure_message(finding)
            refs_affected, votes = [], {}
            for ref,item in zip(task.inputs, files):
                if item["filename"] == finding["filename"] and ref.sha256 == proof["file_hashes"][finding["filename"]]:
                    refs_affected.append(ref.model_dump(mode="json"))
                    # Locate the tested entry point without guessing which source line caused the failure.
                    lines = item["text"].splitlines()
                    excerpt = next((line.strip()[:220] for line in lines if line.startswith(("if __name__", "def main("))),
                                   " ".join(item["text"].split())[:160])
                    votes[item["alias"]] = {"verdict":"changes_requested","reason":message,"excerpt":excerpt}
                else:
                    votes[item["alias"]] = {"verdict":"reference" if item["use"] == "support" else "unread",
                        "reason":"The observed behavioral failure is attributed to the application. A complete "
                                 "acceptance decision for this separate file remains open.","excerpt":""}
            if not advice:
                state["file_verdicts"] = votes
            return action("submit",{"result_type":"answer","summary":message,
                "artifact_refs":refs_affected,"evidence_event_ids":[*evidence,obs.evidence_event_ids[0]]},state), None
        if (verified and data.get("sandbox_verification_id") and data.get("passed") is True
                and data.get("exit_code") == 0 and data.get("tests_run", 0) > 0
                and proof.get("mode") == mode and proof.get("status") == "passed"
                and proof.get("rounds") == 3 and proof.get("clients") == 2):
            passed = {"event":obs.evidence_event_ids[0],"mode":mode,"rounds":3,
                      "observations":proof.get("observed", []),"file_hashes":proof.get("file_hashes",{})}
        else:
            unavailable = str(proof.get("reason") or "The exact application did not pass the verified public suite.")
    if passed and not unavailable:
        return None, passed
    if unavailable or "code.test" not in services.tool_catalog or state.get("requested_user_check") == sorted(hashes):
        return action("fail",{"error_code":"DEPENDENCY_FAILED","recoverable":False,"message":
            "Independent shared-use acceptance is pending. " + (unavailable or
            "The reviewer needs code.test and an executable snapshot including its interface declaration.")}), None
    state["requested_user_check"] = sorted(hashes)
    return action("tool",{"tool_name":"code.test","arguments":{"artifact_refs":refs,"suite":"public"}},state), None
