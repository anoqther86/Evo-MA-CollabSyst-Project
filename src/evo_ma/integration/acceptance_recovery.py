"""Recover a commissioned review at the producer whose evidence or output needs to change."""
import re
from hashlib import sha256

from evo_ma.contracts import TERMINAL_STATUSES
from .output_receipts import _revision_origin, latest_writes
from .review_ledger import _matching_read
from .work_orders import is_author


_CORRECTION = re.compile(
    r"\b(?:revis(?:e|ed|ion|ions)|correct(?:ed|ion|ions)?|edit(?:ing)?|amend(?:ed|ment)?|"
    r"repair|rewrite|fix(?:es)?|update(?:d)?|replace(?:ment)?|remediat(?:e|ion))\b"
    r"|修订|修正|修复|改正|返工|修改|更正|更新", re.I)
_LITERAL_EDIT = re.compile(
    r"(?:\b(?:replace|change|correct)\s+|将\s*)[\"'“‘`]([^\"'”’`\r\n]{1,240})[\"'”’`]\s*"
    r"(?:\b(?:with|to)\b|改为|改成|替换为)\s*[\"'“‘`]([^\"'”’`\r\n]{0,240})[\"'”’`]", re.I)
_REVIEWED_DRAFT = re.compile(
    r"\b(?:correct|revise|repair|fix|rewrite|edit|update)\s+(?:(?:the|all|any|each|both|a|these|those)\s+)?"
    r"(?:reviewed|rejected|incorrect|flagged|returned)\b"
    r"|\b(?:draft|file|notice|document)s?\b[^.;\n]{0,52}\b(?:marked|found|judged)\s+"
    r"(?:incorrect|inaccurate|wrong|defective)\b|(?:修订|修正|修改)被(?:退回|标错)的", re.I)


def _manifest(state, ref, scope):
    record = state["artifacts"].get(f"{ref['artifact_id']}:{ref['version']}", {})
    return record if record.get("ref") == ref and scope in record.get("scopes", []) else {}


def _decisions(state, scope):
    return [(event["task_id"], row) for event in state["events"]
            if event["type"] == "artifact_review_recorded" and event["scope_id"] == scope
            for row in event["data"]["items"] if row.get("ref") and row["verdict"] != "reference"]

def _renamed_replacement(state, producer, old, submitted, scope, reason, written):
    """A changed path needs exact source-to-output lineage; similar names or similar prose are insufficient."""
    inp = producer["input"]
    if old not in inp["inputs"]:
        return None
    old_path = _manifest(state, old, scope)["filename"]
    # "Revise client.md using rejected research.md" commissions a revision of the client document.
    # An explicit original path or a commission to correct the reviewer's flagged drafts is needed.
    targeted = False
    filename = re.compile(r"(?<![\w./-])" + re.escape(old_path) + r"(?![\w/-])")
    for clause in re.split(r"[;\n]|(?<=[.!?])\s+", " ".join([inp["goal"], *inp.get("acceptance", [])])):
        target, *basis = re.split(r"\b(?:using|based on|according to|against|with evidence from)\b|根据|依据",
                                  clause, maxsplit=1, flags=re.I)
        if basis and filename.search(basis[0]) and not filename.search(target):
            continue
        if (_CORRECTION.search(target) and filename.search(target)) or _REVIEWED_DRAFT.search(target):
            targeted = True
            break
    if not targeted:
        return None
    products = []
    for ref in producer.get("accepted_writer_products", []):
        destination = _manifest(state, ref, scope)
        if (ref in producer.get("artifact_refs", []) and ref["sha256"] != old["sha256"]
                and destination.get("source_task_id") == inp["task_id"] and destination.get("artifact_io") == "gateway"
                and written.get(destination.get("filename")) == ref["sha256"]):
            products.append((destination["filename"], ref))
    if not products:
        return None
    traced = [ref for name, ref in products
              if _revision_origin(state, scope, producer, name, ref["sha256"]).get("revision_base_ref") == old]
    if traced:
        return traced[0] if len(traced) == 1 and traced[0] in submitted else None
    read = _matching_read(producer, old)
    direct, full_writes = [], []
    seen_read = False
    for obs in producer.get("observations", []):
        if obs is read:
            seen_read = True
        request = state.get("requests", {}).get(obs.get("request_id"), {})
        result = request.get("result") or {}
        data = result.get("data") or {}
        if (request.get("task_id") != inp["task_id"] or request.get("scope_id") != scope
                or request.get("status") != "DONE" or not result.get("ok") or result != obs.get("payload")
                or result.get("request_id") != obs.get("request_id") or not obs.get("evidence_event_ids")
                or obs.get("type") != "tool" or obs.get("status") not in {"success","ok"}
                or data.get("tool_name") != "files.write"):
            continue
        args = request["payload"].get("arguments", {})
        if args.get("path") != data.get("path"):
            continue
        for path, ref in products:
            if data["path"] != path or ref["sha256"] != data.get("sha256"):
                continue
            if args.get("base_ref") == old and args.get("edit"):
                direct.append(ref)
            if (seen_read and isinstance(args.get("content"), str)
                    and sha256(args["content"].encode()).hexdigest() == ref["sha256"]):
                full_writes.append(ref)
    if direct:
        return direct[0] if direct[0] in submitted and all(r == direct[0] for r in direct) else None
    # Some editors write the complete new text. Recognize only a single explicit literal correction
    # in the required verdict, applied once to the exact bytes the editor read. Other rewrites
    # need the gateway's base_ref edit. Duplicate source bytes cannot establish unique lineage.
    edits = set(_LITERAL_EDIT.findall(reason))
    if (not read or len(edits) != 1 or
            any(r != old and r["sha256"] == old["sha256"] for r in inp["inputs"])):
        return None
    before, after = edits.pop()
    text = read["payload"]["data"]["text"]
    if text.count(before) != 1 or before == after:
        return None
    digest = sha256(text.replace(before, after, 1).encode()).hexdigest()
    matches = [r for _, r in products if r["sha256"] == digest]
    if len(matches) == 1 and matches[0] in full_writes and matches[0] in submitted:
        return matches[0]
    return None


def _submitted_replacement(state, producer, old, submitted, scope, review):
    """A fix replaces the commissioned draft only when the producer actually used and rewrote it."""
    inp = producer["input"]
    instructions = " ".join([inp.get("goal", ""), *inp.get("acceptance", [])])
    if producer.get("status") != "DONE" or not _CORRECTION.search(instructions):
        return None
    path = _manifest(state, old, scope).get("filename")
    if not path:
        return None
    writes = latest_writes(producer)
    written = writes.get(path)
    if (not written or written == old["sha256"] or
            not any(ref in submitted and _manifest(state,ref,scope).get("filename") == path
                    for ref in producer.get("artifact_refs", []))):
        if review["verdict"] == "changes_requested" and review.get("read_event"):
            return _renamed_replacement(state, producer, old, submitted, scope, review["reason"], writes)
        return None
    used_original = bool(_matching_read(producer, old))
    if not used_original:
        for obs in producer.get("observations", []):
            request = state.get("requests", {}).get(obs.get("request_id"), {})
            receipt = request.get("result") or {}
            data = receipt.get("data") or {}
            if (request.get("task_id") != inp["task_id"] or request.get("scope_id") != scope
                    or request.get("status") != "DONE" or not receipt.get("ok") or not obs.get("evidence_event_ids")):
                continue
            args = request["payload"].get("arguments", {})
            if (data.get("tool_name") == "artifacts.import" and data.get("artifact_ref") == old
                    or data.get("tool_name") == "files.write" and data.get("sha256") == written
                    and data.get("path") == path and args.get("base_ref") == old and args.get("edit")):
                used_original = True
                break
    if not used_original:
        return None
    for ref in producer.get("artifact_refs", []):
        manifest = _manifest(state, ref, scope)
        if (ref in submitted and ref["sha256"] == written and manifest.get("filename") == path
                and manifest.get("source_task_id") == inp["task_id"] and manifest.get("artifact_io") == "gateway"):
            return ref
    return None


def required_input_gaps(state, root, candidate):
    """An author required to use a review cannot publish its rejected basis under a fresh filename."""
    scope = root["input"]["scope_id"]
    from .customer_products import customer_refs, declarations
    contracted = declarations(state, root)
    rows = _decisions(state, scope)
    gaps = []
    for ref in customer_refs(state, root, candidate["artifact_refs"]):
        producer = state["tasks"].get(_manifest(state, ref, scope).get("source_task_id"), {})
        inp = producer.get("input", {})
        if inp.get("scope_id") != scope:
            continue
        prerequisites = set(producer.get("dependencies", []))
        for origin, row in rows:
            original = row["ref"]
            if origin not in prerequisites or original not in inp["inputs"]:
                continue
            if contracted and not customer_refs(state, root, [original]):
                # The product Reviewer receives the actual antecedent and its findings.
                # A source-only reservation is decided against the affected product's body.
                continue
            # Later real clearance of these exact input bytes supersedes the earlier ruling.
            latest_index = max(i for i, (_, r) in enumerate(rows) if r["ref"] == original)
            latest_origin, latest = rows[latest_index]
            if latest["verdict"] == "pass" and latest.get("read_event"):
                continue
            replacement = _submitted_replacement(state, producer, original, candidate["artifact_refs"], scope, latest)
            if replacement:
                # The latest decision on the replacement must follow the source hold. If the
                # corrected version has no such opinion, route that version for inspection.
                later = next(((review_id, r) for review_id, r in reversed(rows[latest_index + 1:])
                              if r["ref"] == replacement), None)
                if later and later[1]["verdict"] == "pass" and later[1].get("read_event"):
                    continue
                if not any(g["ref"] == replacement for g in gaps):
                    status = "revise" if later and later[1]["verdict"] == "changes_requested" else "reread"
                    gaps.append({"ref":replacement, "name":_manifest(state,replacement,scope).get("filename"), "status":status,
                                 "origin":later[0] if later else latest_origin,
                                 "detail":later[1]["reason"] if later else
                                 "Read the exact replacement against the correction: " + latest["reason"]})
                continue
            if any(g["ref"] == original for g in gaps):
                continue
            reviewer = next((a for a in state["scenario"]["actors"] if a["slot"] == "reviewer"), {})
            gaps.append({"ref":original, "name":latest.get("path"),
                         "status":"revise" if latest["verdict"] == "changes_requested" else "reread",
                         "origin":latest_origin,
                         "detail":"A required review of this input for the returned product is unresolved: "
                                  + latest["reason"] + " Assigned reviewer's responsibility: "
                                  + reviewer.get("instructions", "")[:350]})
    return gaps


def blocked_product_edits(state, root):
    """A waiting writer whose prerequisite failed still has the already rejected, editable drafts."""
    scope = root["input"]["scope_id"]
    stalled = [state["tasks"][cid] for cid in root["children"] if state["tasks"][cid]["status"] == "BLOCKED"
               and state["tasks"][cid]["input"]["scope_id"] == scope and state["tasks"][cid].get("dependencies")]
    latest = {}
    for origin, row in _decisions(state,scope):
        ref = row["ref"]
        manifest = _manifest(state, ref, scope)
        owner = manifest.get("owner_agent")
        key = (owner, row.get("path") or ref["artifact_id"])
        latest.pop(key,None)
        if row["verdict"] == "changes_requested" and any(
                c["input"]["assigned_agent"] == owner and ref in c["input"]["inputs"] for c in stalled):
            latest[key] = {"ref":ref, "name":row.get("path"), "status":"revise",
                           "origin":origin, "detail":row["reason"]}
    return list(latest.values())


def dispatch_owner_edit(engine, root, gaps, decision_id):
    state, scope = engine.state, root["input"]["scope_id"]
    if (not gaps or state.get("mode") != "real" or not scope.startswith("group:")
            or root["input"]["task_id"] != state["root_task_id"]
            or any(state["tasks"][cid]["status"] not in TERMINAL_STATUSES for cid in root["children"])
            or len(state["tasks"]) >= state["budget"]["max_tasks"] + 1
            or root["step_seq"] >= state["budget"]["max_steps"] - 1):
        return False
    pending = [g for g in gaps if g["status"] == "revise"]
    if not pending:
        return False
    owners = {g["ref"]["artifact_id"]:_manifest(state,g["ref"],scope).get("owner_agent") for g in pending}
    role = owners[pending[0]["ref"]["artifact_id"]]
    if role in {None, "human", "reviewer"} or role not in state["scopes"][scope]:
        return False
    owned = [g for g in pending if owners[g["ref"]["artifact_id"]] == role]
    targets = [g["ref"] for g in owned]
    attempts = root.setdefault("dispatched_owner_edits", [])
    identity = sorted((r["artifact_id"],r["version"],r["sha256"]) for r in targets)
    binding = [[list(item) for item in identity], decision_id]
    if binding in attempts or len(attempts) >= 3:
        return False
    refs, goals = list(targets), []
    for gap in owned:
        record = _manifest(state,gap["ref"],scope)
        source = state["tasks"].get(record.get("source_task_id"), {})
        review = state["tasks"].get(gap.get("origin"), {})
        for prior in (source, review):
            inp = prior.get("input",{})
            if inp.get("scope_id") != scope:
                continue
            for other in inp["inputs"]:
                if other not in refs and _manifest(state,other,scope) and len(refs) < 16:
                    refs.append(other)
        if source and source["input"]["goal"] not in goals:
            goals.append(source["input"]["goal"])
    labels = ", ".join(g["name"] or g["ref"]["artifact_id"] for g in owned)
    checks = [f"{g['name'] or g['ref']['artifact_id']} v{g['ref']['version']} ({g['ref']['sha256'][:12]}): "
              + g["detail"] for g in owned]
    goal = ("Revise these exact rejected files: " + labels + ". The first references are the drafts, followed "
            "by their available supporting evidence. Make the smallest change that addresses the observed "
            "defect at the actual point of use. Verify, narrow or remove unsupported assertions. If adding "
            "verified evidence resolves the finding, return that evidence with the relevant product. "
            "For a reproducible failure, exercise the same operation on the repair. Export changes under "
            "the requested filenames. Return the exact files and supporting references for independent re-review. "
            "Findings: " + " | ".join(checks)[:1900])
    # Recommission the document duty on the new order. Grants on the old, completed
    # order have expired; a revision does not require its optional search or execution rights.
    prior_writing = any(is_author(state["tasks"].get(_manifest(state, ref, scope).get("source_task_id"), {})
                                  .get("work_order")) for ref in targets)
    order = {}
    if prior_writing or role == "coordinator":
        required = {"files.write", "artifacts.export"} - set(engine.tools.catalog(role))
        order["work_order"] = {"capability": "author", "extra_tools": sorted(required)}
    assignment = {"goal":goal, "input_refs":refs, **order,
                  "acceptance":[*checks, root["input"]["goal"][:1100], *[g[:700] for g in goals[:2]]]}
    if role == "coordinator":
        engine._plan(root, {"items":[{"local_key":"repair", "proposed_agent":role, "depends_on":[], **assignment}],
                            "updates":[], "wait_for":[{"local_key":"repair"}]})
    else:
        engine._delegate(root, {"target_agent":role, **assignment,
            "reason":"Apply concrete findings to the actual rejected product using its available evidence."})
    attempts.append(binding)
    engine._event("review_owner_edit_dispatched",root["input"]["task_id"],scope,
                  targets=targets, owner=role, child=(root.get("wait_for") or [None])[0])
    return True
