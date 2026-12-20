"""Trusted team input receipts and same-group citation continuity."""
from hashlib import sha256
import json
import re

from evo_ma.agents.local_materials import local_material_context
from evo_ma.contracts import AgentContext, ArtifactRef, Message, Observation, TaskInput, ToolResult, canonical_json
from .review_ledger import _matching_read


def receipt_digest(value):
    return sha256(canonical_json(value).encode()).hexdigest()


def _source_passages(researcher, brief, fetch_event, url, body):
    """Carry the source around validated citations, including the continuation after a quoted claim."""
    passages = []
    for obs in reversed(researcher["observations"]):
        receipt = obs.get("payload", {})
        data = receipt.get("data") or {}
        if not (obs.get("type") == "tool" and obs.get("status") == "success" and receipt.get("ok")
                and data.get("tool_name") == "files.write" and data.get("sha256") == brief["sha256"]):
            continue
        for claim in data.get("validated_claims", []):
            if claim.get("source_url") != url or claim.get("evidence_event_id") != fetch_event:
                continue
            words = str(claim.get("quote","")).split()
            if len(words) < 4 or len(words) > 300:
                continue
            match = re.search(r"\s+".join(map(re.escape,words)),body)
            if match:
                start = max(match.start(),match.end()-550)
                snippet = body[start:match.end()+480]
                if snippet not in passages:
                    passages.append(snippet)
            if len(passages)==3:
                return passages
        break
    return passages


def citation_sources(messages):
    """Expose the relevant text from the same receipt, without accepting aliases from document content."""
    sources = {}
    for message in messages:
        if message.sender != "system" or not message.message_id.startswith("review-citations-"):
            continue
        try:
            entries = json.loads(message.content.split("\n",1)[1])
        except (IndexError,ValueError):
            continue
        if (not isinstance(entries,list) or message.message_id != "review-citations-" + receipt_digest(entries)[:24]):
            continue
        for entry in entries:
            alias = "fetch" + str(len(sources)+1)
            passages = [entry["page_excerpt"], *entry.get("cited_passages", [])]
            sources[alias] = {"url":entry["url"], "text":"\n".join(passages)}
    return sources


def reviewed_citations(state, task):
    """Surface retrieval provenance for public citations already in the reviewer's exact file."""
    if task.assigned_agent != "reviewer" or task.task_kind != "work":
        return []
    assigned = state["tasks"].get(task.task_id, {})
    cited_urls = set()
    briefs = []
    for target in task.inputs:
        ref = target.model_dump(mode="json")
        read = _matching_read(assigned, ref) if assigned else None
        manifest = state["artifacts"].get(f"{target.artifact_id}:{target.version}", {})
        author = state["tasks"].get(manifest.get("source_task_id"), {})
        if not (read and manifest.get("ref") == ref and task.scope_id in manifest.get("scopes", [])
                and author.get("status") == "DONE" and author["input"]["scope_id"] == task.scope_id
                and ref in author.get("artifact_refs", [])):
            continue
        body = read["payload"]["data"]["text"]
        cited_urls.update(u.rstrip(".,;:") for u in re.findall(r"https?://[^\s<>\"'()\[\]]+", body))
        briefs.extend(src for src in author["input"]["inputs"] if _matching_read(author, src))
    verified = {}
    for ref in briefs:
        item = state["artifacts"].get(f"{ref['artifact_id']}:{ref['version']}", {})
        researcher = state["tasks"].get(item.get("source_task_id"), {})
        if not (item.get("owner_agent") == "researcher" and item.get("artifact_io") == "gateway"
                and item.get("ref") == ref and task.scope_id in item.get("scopes", [])
                and researcher.get("status") == "DONE" and researcher["input"]["scope_id"] == task.scope_id
                and ref in researcher.get("artifact_refs", [])):
            continue
        for obs in researcher["observations"]:
            receipt = obs.get("payload", {})
            data = receipt.get("data") or {}
            url = data.get("url")
            if (url in cited_urls and obs.get("type") == "tool" and obs.get("status") == "success"
                    and obs.get("evidence_event_ids") and receipt.get("request_id") == obs.get("request_id")
                    and receipt.get("ok") and data.get("tool_name") == "search.fetch"
                    and data.get("source_origin") == "public_web_fetch" and data.get("body_fetched") is True
                    and isinstance(data.get("text"), str) and data["text"].strip()):
                event = obs["evidence_event_ids"][0]
                entry = {"url":url, "retrieval_event":event,"page_excerpt":data["text"][:480]}
                excerpts = _source_passages(researcher,ref,event,url,data["text"])
                if excerpts:
                    entry["cited_passages"] = excerpts
                if url not in verified or (excerpts and not verified[url].get("cited_passages")):
                    verified[url] = entry
    if not verified:
        return []
    entries = list(verified.values())[:3]
    return [Message(message_id="review-citations-" + receipt_digest(entries)[:24], sender="system",
        scope_id=task.scope_id, content="Public retrieval receipts for URLs in the file you opened. "
        "The author read the source brief. Separate retrieval, publication date, event date and "
        "independent corroboration. Check what the source actually supports.\n" + canonical_json(entries))]


def research_deliveries(state, task, context):
    """Show the author’s findings and gaps only for immutable reports this recipient can open."""
    refs = [ref.model_dump(mode="json") for ref in task.inputs]
    for ob in context.observations:
        if ob.type == "child" and ob.status == "success" and ob.payload.get("status") == "DONE":
            refs.extend(ob.payload.get("artifact_refs", []))
    seen, messages = set(), []
    for ref in reversed(refs):
        key = f"{ref['artifact_id']}:{ref['version']}"
        if key in seen:
            continue
        seen.add(key)
        item = state["artifacts"].get(key, {})
        author = state["tasks"].get(item.get("source_task_id"), {})
        if (item.get("owner_agent") != "researcher" or item.get("artifact_io") != "gateway"
                or task.scope_id not in item.get("scopes", ()) or item.get("ref") != ref
                or author.get("status") != "DONE" or ref not in author.get("artifact_refs", ())
                or author["input"]["scope_id"] != task.scope_id):
            continue
        for obs in reversed(author["observations"]):
            receipt = obs["payload"]
            data = receipt.get("data") or {}
            if (obs["type"] != "tool" or not obs["evidence_event_ids"] or receipt.get("ok") is not True
                    or data.get("tool_name") != "files.write" or data.get("sha256") != ref["sha256"]
                    or not data.get("validated_claims") or not data.get("validated_handoff")):
                continue
            handoff = data["validated_handoff"]
            preview = {"report": ref, "coverage": handoff["status"], "gaps": handoff["gaps"][:3],
                       "claims": data["validated_claims"][:3]}
            messages.append(Message(message_id="research-handoff-" + receipt_digest(ref)[:24],
                sender="system", scope_id=task.scope_id, content=
                "Researcher's delivery preview. Read the exact attached report for all claims and limitations. "
                "The source excerpts were matched to retrieval receipts. Check their meaning for your assignment.\n"
                + canonical_json(preview)))
            break
        if len(messages) == 2:
            break
    return messages + reviewed_citations(state, task)


def pinned_read(gateway, task, raw):
    ref = ArtifactRef.model_validate(raw)
    name, text = next(iter(gateway.inspect(ref, task.scope_id).items()))
    token = receipt_digest([task.run_id, task.task_id, task.scope_id, raw])[:24]
    request_id = "input-read-" + token
    result = ToolResult(request_id=request_id, ok=True, data={"tool_name": "files.read",
        "path": name, "title": name, "text": text, "sha256": ref.sha256,
        "artifact_ref": raw, "size": len(text.encode()), "truncated": False})
    return Observation(type="tool", status="success", request_id=request_id,
                       evidence_event_ids=["input-bytes-" + token], payload=result.model_dump(mode="json"))


def sources(task, observations, goal):
    context = AgentContext(observations=observations, scenario={"supplied_assignment": goal})
    prepared = local_material_context(task, context)
    return [obs.model_dump(mode="json") for obs in prepared.observations
            if obs.payload.get("data", {}).get("tool_name") == "task.material"]


def prior_sources(store, gateway, run_id, scope, goal, options):
    state = store.load(run_id)
    root = state["tasks"][state["root_task_id"]]
    earlier = state.get("team_options", {})
    if (state.get("scenario", {}).get("scope_id") != scope or state["status"] != "DONE"
            or earlier.get("source_mode") != "local_only" or root["input"]["goal"] != goal
            or root["input"]["acceptance"] != options.get("acceptance", [])
            or earlier.get("materials", {}) != options.get("materials", {})
            or len(root["artifact_refs"]) != 1):
        raise ValueError("Prior submission must be a completed single-report delivery in this group with the same assignment and materials.")
    ref = root["artifact_refs"][0]
    manifest = state["artifacts"][f"{ref['artifact_id']}:{ref['version']}"]
    if manifest["ref"] != ref or scope not in manifest["scopes"] or manifest.get("owner_agent") != "researcher":
        raise ValueError("Expected the exact Researcher delivery in this group.")
    gateway.inspect(ref, scope)
    author = state["tasks"][manifest["source_task_id"]]
    task = TaskInput.model_validate(author["input"])
    if task.run_id != run_id or task.scope_id != scope or task.assigned_agent != "researcher" or ref not in author["artifact_refs"]:
        raise ValueError("The report has no bound Researcher source task.")
    return sources(task, author["observations"], goal)
