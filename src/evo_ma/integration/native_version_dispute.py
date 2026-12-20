"""Route a question about the submitted edition to the Leader before ordering an edit."""
import re


# Also recognize the explicit historical assertion when an older reviewer omits finding_kind.
# A complaint about stale data, a visible release label, a referenced source or the deployed
# application does not by itself dispute which artifact the host opened.
_SELECTION = (r"(?:\b(?:current|opened|reviewed|submitted|provided|received|available|supplied)\s+"
              r"(?:snapshot|artifact|copy|file|document|version|draft)\s+(?:is|remains|appears to be)"
              r"|\bi\s+(?:still\s+|only\s+)?(?:see|have received|was given|opened))\s+"
              r"(?:still\s+)?(?:the\s+|an?\s+)?")
_OLD_COPY = re.compile(_SELECTION + r"(?:pre[- ]revision|unrevised|previous|earlier|old|original)\s+"
                       r"(?:version|copy|draft|file|snapshot)\b", re.I)
_WRONG_VERSION = re.compile(_SELECTION + r"v(?:ersion\s*)?(\d+)\b", re.I)


def disputes_identity(item, version):
    if not version or item["verdict"] != "revise" or item.get("failed_request_id"):
        return False
    if item.get("finding_kind") == "submitted_version":
        return True
    number = _WRONG_VERSION.search(item["reason"])
    if number and int(number[1]) != version["current"]["version"]:
        return True
    return version["relation"] == "revised" and bool(_OLD_COPY.search(item["reason"]))


def disputed_findings(action, versions):
    mismatched = [{"name":v["current"]["name"], "reason":"The submitted reference does not descend from the selected base."}
                  for v in versions if v["relation"] in {"older_than_base", "different_artifact"}]
    if mismatched:
        return mismatched
    if action.get("kind") == "ask" and action.get("need") == "submitted_version":
        return [{"name":v["current"]["name"], "reason":action["question"]} for v in versions]
    by_ref = {(v["current"]["name"], v["current"]["sha256"]):v for v in versions}
    return [item for item in action.get("items", ())
            if disputes_identity(item, by_ref.get((item["name"], item["sha256"])))]


def adjudicate(run, order, action, versions, findings, snapshot, leader_id, log):
    """The Leader settles file identity; only the independent reviewer may clear content."""
    disputed = {f["name"] for f in findings}
    receipts = [{k:v[k] for k in ("current","base","relation","request") if k in v}
                for v in versions if v["current"]["name"] in disputed]
    outstanding = [i for i in action.get("items", ()) if i["verdict"] == "revise" and i["name"] not in disputed]
    previous = order.get("version_ruling", {})
    wrong_lineage = any(r["relation"] in {"older_than_base", "different_artifact"} for r in receipts)
    if wrong_lineage:
        decision = "withhold_mismatched_submission"
    elif outstanding:
        decision = "repair_other_targets"
    elif previous.get("snapshot") == snapshot:
        decision = "unresolved"
    else:
        decision = "reinspect_current"
    log(run, "leader_version_adjudication", actor=leader_id, reviewer=order["actor_id"], order_id=order["id"],
        snapshot=snapshot, targets=receipts, findings=findings, decision=decision)
    named = ", ".join(f"{r['current']['name']} v{r['current']['version']} ({r['relation']})" for r in receipts)
    if wrong_lineage:
        raise ValueError(f"The Leader withheld {named}: this submitted artifact does not descend from the "
                         "selected base. Restore the correct submission before independent review.")
    if decision == "unresolved":
        raise ValueError(f"Independent review is unresolved for {named}. The Leader verified the submitted "
                         "versions twice. The reviewer still disputes their identity. Retrieve the submitted files.")
    order["version_ruling"] = {"snapshot":snapshot, "guidance":(
        f"Leader decision for this inspection: the host opened {named}. The producer submission receipt "
        "determines which version is current. An unchanged or reverted file carries the same bytes as its "
        "base. A different version number alone establishes no content repair. Inspect the actual request, "
        "including placement, behavior, and required tests. If only the file identity was in doubt, "
        "complete an independent verdict on these bytes. Send an author a correction only for a "
        "specific remaining defect in this version.")}
    return outstanding
