"""Scope software evidence to the assigned editions and the actual process result."""
from . import native_dependency_repair


def failure_ids(observations, snapshot):
    """Keep an earlier ID only for uninterrupted, byte-identical failed reruns of that case."""
    current = native_dependency_repair.current_checks(observations, snapshot)
    valid, latest = set(), []
    for (tool, case), result in current.items():
        ident = result.get("request_id")
        code = result.get("exit_code")
        if not ident or not (result.get("passed") is False or (type(code) is int and code != 0)):
            continue
        valid.add(ident)
        latest.append({"tool":tool, "failed_request_id":ident, "exit_code":code,
                       "diagnostic":str(result.get("output") or "")[-240:]})
        if (tool != "code.run" or case is None or type(code) is not int or not code
                or result.get("ok") is not True or result.get("truncated")
                or not isinstance(result.get("output"),str) or not result["output"]):
            continue
        for obs in reversed(observations):
            if obs.get("tool") != tool:
                continue
            _, key = native_dependency_repair.check_case(tool, obs.get("arguments"))
            if key is None:
                break
            if key != case:
                continue
            earlier = obs["result"]
            if (not earlier.get("request_id") or earlier.get("ok") is not True or earlier.get("truncated")
                    or type(earlier.get("exit_code")) is not int
                    or any(earlier.get(k) != result.get(k) for k in (
                        "snapshot_hashes","verification_id","exit_code","output","error","passed","stdout","stderr"))):
                break
            valid.add(earlier["request_id"])
    return valid, latest


def _identity(ref):
    return tuple(ref.get(k) for k in ("artifact_id","version","sha256","name","owner"))


def review_handoff(run, order, workspace):
    """Expose only observations on exact files passed by an assigned, finished reviewer."""
    if (order.get("capability") in {"review","publish"} or "files.read" not in order.get("tools",())
            or not any(n.lower().endswith(".py") for n in workspace)):
        return []
    available = {n:_identity(ref) for n,ref in workspace.items() if all(_identity(ref))}
    reports = []
    for prior in run["orders"]:
        if (prior["id"] not in order.get("depends_on",()) or prior.get("status") != "done"
                or prior.get("capability") != "review"):
            continue
        approved = {}
        for vote in run.get("reviews",()):
            if vote.get("order_id") != prior["id"]:
                continue
            ref = vote["ref"]
            name = ref["name"]
            if available.get(name) != _identity(ref):
                continue
            if vote.get("verdict") == "pass":
                approved[name] = ref
            else:
                approved.pop(name,None)
        if not any(n.lower().endswith(".py") for n in approved):
            continue
        def visible(ref):
            return ref.get("name") in approved and available[ref["name"]] == _identity(ref)
        report = {"order":prior["id"],"reviewer":prior["actor_id"],
                  "passed_files":list(approved.values()),"document_replays":[],"processes":[]}
        for e in reversed(run.get("events",())):
            if (e.get("event") != "document_examples_checked" or e.get("actor") != prior["actor_id"]
                    or not e.get("verification_id") or not e.get("request_id") or not visible(e["guide"])
                    or not e.get("asset_versions") or not all(visible(r) for r in e["asset_versions"])):
                continue
            if any(r["guide"] == e["guide"]["name"] for r in report["document_replays"]):
                continue
            report["document_replays"].append({
                "guide":e["guide"]["name"], "request_id":e["request_id"],"passed":e["passed"],
                "steps":[{"command":r["command"][:300],"exit":r["exit"],"status":r["status"],
                          "output_tail":r.get("output","")[-160:]} for r in e.get("examples",())[:12]]})
            if len(report["document_replays"]) >= 2:
                break
        for obs in reversed(run.get("tool_receipts",())):
            if (obs.get("order") != prior["id"] or obs.get("actor") != prior["actor_id"]
                    or obs.get("tool") != "code.run" or not obs.get("inputs")
                    or not all(visible(r) for r in obs["inputs"])):
                continue
            result = obs["result"]
            if (not result.get("verification_id") or not result.get("request_id")
                    or result.get("snapshot_hashes") != {r["name"]:r["sha256"] for r in obs["inputs"]}
                    or type(result.get("exit_code")) is not int or result.get("ok") is not True):
                continue
            report["processes"].append({"request_id":result["request_id"],"arguments":obs.get("arguments"),
                                        "exit":result["exit_code"],"output_tail":result.get("output","")[-200:]})
            if len(report["processes"]) >= 5:
                break
        report["processes"].reverse()
        reports.append(report)
    return reports
