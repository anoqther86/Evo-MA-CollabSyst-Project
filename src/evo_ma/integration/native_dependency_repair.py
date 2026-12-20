"""Route defects in an opened dependency to its owner and recheck the affected product."""
import re
from pathlib import PurePosixPath
from uuid import uuid4

from evo_ma.contracts import canonical_json
from . import native_criteria, native_evidence, native_delivery_scope


def candidates(run, targets, manifests, actors, reviewer):
    """Offer only current, writable editions on the target's actual input lineage."""
    owners = {a["actor_id"] for a in actors} - {reviewer}
    orders = run["orders"]
    producers = {name: i for i, order in enumerate(orders) for name in order["outputs"]}
    inherited = {r["name"]: r for r in [*run["prior"], *run.get("prior_work", [])]}
    result = {}
    for target in targets:
        pos = producers[target["name"]]
        support, _ = native_evidence.lineage(manifests, [target])
        choices = []
        for ref in support:
            if ref in targets or ref["owner"] not in owners:
                continue
            source = producers.get(ref["name"])
            if source is None:
                eligible = inherited.get(ref["name"]) == ref
            else:
                eligible = source <= pos and ref in orders[source]["files"]
            if eligible and ref not in choices:
                choices.append(ref)
        if choices:
            result[target["name"]] = choices
    return result


def delivery_authority(run, base, target_body, verified_runtime):
    sources = {"request":run["goal"], **native_criteria.requester_sources(run)}
    name = base["name"]
    literal = re.compile(r"(?<![\w./-])"+re.escape(name)+r"(?![\w/-]|\.\w)", re.I)
    module = re.compile(r"\b(?:from|import|require)\s+[\x22\x27]?" + re.escape(PurePosixPath(name).stem)
                        + r"(?![\w./-])")
    known = base in run["prior"] or (verified_runtime and bool(literal.search(target_body) or module.search(target_body)))
    scope = native_delivery_scope.resolve(name, sources, runtime_dependency=known)
    if scope and scope["public"]:
        return {"source":scope["source"], "quote":scope["quote"]}
    return None


def commission(run, reviewer, failures, choices, opened_files, log):
    """Extend the dependency graph without giving the downstream author upstream write access."""
    orders = run["orders"]
    changed = []
    for finding in failures:
        repair = finding.get("upstream_repair")
        if not repair:
            continue
        base = next(r for r in choices[finding["name"]] if
                    r["name"] == repair["name"] and r["version"] == repair["version"])
        source_name = base["name"]
        consumer = next(o for o in orders if finding["name"] in o["outputs"])
        producer = next((o for o in orders if source_name in o["outputs"]), None)
        if producer is None:
            producer = {"id":"repair-"+uuid4().hex, "actor_id":base["owner"], "capability":"produce",
                        "activity":"Repair a previously supplied dependency", "goal":repair["correction"],
                        "acceptance":[repair["recheck"]], "outputs":[source_name], "depends_on":[],
                        "tools":["files.read","files.write","artifacts.export"], "observations":[],
                        "status":"done", "files":[base]}
            orders.insert(0, producer)
        if consumer is not producer and producer["id"] not in consumer["depends_on"]:
            consumer["depends_on"].append(producer["id"])
        if producer["id"] not in reviewer["depends_on"]:
            reviewer["depends_on"].append(producer["id"])
        notes = reviewer.setdefault("dependency_rechecks", {})
        note = {"source":base,"target":finding["ref"],"recheck":repair["recheck"]}
        for obs in reviewer["observations"]:
            if (finding.get("failed_request_id") and obs["result"].get("request_id") == finding["failed_request_id"]
                    and obs["tool"] in {"code.test","code.run"} and "arguments" in obs):
                note["repeat"] = {"tool":obs["tool"],"arguments":obs["arguments"]}
        if repair["needed_for_delivery"] and source_name not in run["deliverables"]:
            target_body = next(f["text"] for f in opened_files if native_evidence.key(f) == native_evidence.key(finding["ref"]))
            authority = delivery_authority(run, base, target_body, bool(note.get("repeat")))
            if authority:
                run["deliverables"].append(source_name)
                run.setdefault("shipping_dependencies", []).append(source_name)
            log(run, "dependency_delivery_scope", source=base, target=finding["ref"],
                disposition="deliver" if authority else "internal", requester_authority=authority)
        notes[finding["name"]+"\n"+source_name] = note
        producer.setdefault("dependency_bases", {})[source_name] = base
        if consumer is not producer:
            producer["internal_support"] = [r for r in producer.get("internal_support", ())
                                             if r["name"] != finding["name"]] + [finding["ref"]]
        direction = (f"Repair {source_name} v{base['version']} for {finding['name']}. "
                     f"Observed: {repair['excerpt']}. Correction: {repair['correction']}. "
                     f"Acceptance: {repair['recheck']}.")
        producer["feedback"] = "\n".join(filter(None, [producer.get("feedback"), direction]))
        if consumer is not producer:
            consumer["feedback"] = (consumer.get("feedback","") +
                                    "\nThe dependency owner will repair "+source_name+". Use the new edition.")
        changed.append(source_name)
        log(run, "dependency_repair_assigned", reviewer=reviewer["actor_id"], author=base["owner"],
            repair_order=producer["id"], review_order=reviewer["id"], **note)
    return changed


def check_case(tool, arguments):
    """Identify the tested behavior independently of the host's execution time allowance."""
    if tool == "code.run" and not (arguments or {}).get("entry"):
        return (tool, None)
    case = {k:v for k,v in (arguments or {}).items() if k != "timeout_s"}
    if tool == "code.test":
        case.setdefault("suite","public")
    else:
        case.setdefault("args",[])
    return (tool, canonical_json(case))


def current_checks(observations, hashes):
    checks = {}
    for obs in observations:
        tool = obs.get("tool")
        result = obs.get("result", {})
        if (tool not in {"code.test","code.run"} or not result.get("verification_id")
                or result.get("snapshot_hashes") != hashes):
            continue
        key = check_case(tool, obs.get("arguments"))
        if key[1] is None:
            # Earlier logs did not record arguments. An unnamed later attempt can supersede any same-tool case.
            checks = {k:r for k,r in checks.items() if k[0] != tool}
        else:
            checks.pop((tool,None),None)
        checks[key] = result
    return checks


def repeat_check(rechecks, hashes, observations):
    """Return the original executable check to run again on the new assembled workspace."""
    failures = {}
    checks = current_checks(observations,hashes)
    for note in rechecks.values():
        check = note.get("repeat")
        if not check:
            continue
        receipt = checks.get(check_case(check["tool"],check["arguments"]))
        if receipt is None:
            return {"kind":"tool", **check}, failures
        passed = receipt.get("passed") is True if check["tool"] == "code.test" else receipt.get("exit_code") == 0
        if not receipt.get("ok") or not passed:
            failures[note["target"]["name"]] = receipt["request_id"]
    return None, failures
