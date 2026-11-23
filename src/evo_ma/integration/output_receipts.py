"""Bind named file deliverables to the actual bytes submitted by a team actor."""
import re
from .work_orders import is_author
from .material_assessment import assessment_order


# Limit this deterministic check to concrete filenames and direct output clauses.
# Other statements (including a discussion about a file) remain semantic questions.
_NAME = re.compile(r"(?<![\w/.-])(?:[\w-]+/)*[\w-]+(?:\.[\w-]+)*\."
                   r"(?:txt|md|rst|tex|csv|tsv|jsonl?|xml|toml|ya?ml|html?|css|js|jsx|ts|tsx|vue|"
                   r"py|java|c|cpp|h|hpp|sh|ps1|r|sql|ipynb|pdf|docx?|xlsx?|pptx?|png|jpe?g|svg|"
                   r"zip|tar|gz|log|ini|cfg|ics|vcf|dat)\b(?![/\w])", re.I)
_OUTPUT = re.compile(
    r"\b(?:write|create|generate|produce|export|deliver|return|save|submit|attach|provide|"
    r"revise|update|correct|rewrite|edit|replace|modify|fix)\b"
    r"|(?:写出|写入|生成|制作|导出|提交|交付|返回|提供|修订|修改|更新)", re.I)
_CLAIM = re.compile(
    r"^\s*(?:(?:i|we)\s+(?:have\s+)?|(?:i|we)['’]ve\s+)?"
    r"(?:wrote|created|generated|produced|exported|delivered|returned|saved|submitted|attached|revised|updated)\b"
    r"|^\s*(?:我|我们)?(?:已经|已)(?:生成|导出|提交|交付|提供|更新|写入)", re.I)
_SOURCE = re.compile(r"\b(?:from|using|based (?:\w+ ){0,2}on|based upon|grounded (?:\w+ ){0,2}in|"
                     r"according to|against|following|by reading|drawing on|derived from|with reference to|"
                     r"match(?:es)?(?=\s+)|(?:consistent|aligned|in agreement) with)\b|根据|依据|以.+?作为", re.I)
_REVISION = re.compile(r"\b(?:revise|rewrite|edit|replace|modify|update|correct|fix)\b|修订|修改|更新", re.I)
_BASELINE_LIST = re.compile(r"\b(?:prior|original|existing|supplied|previous|input|assigned)\s+"
                            r"(?:(?:source|work|published)\s+)?(?:drafts?|versions?|files?|documents?|products?|reports?)\b", re.I)
_EACH_OUTPUT = re.compile(r"\b(?:export|deliver|return|save|submit|provide|attach)\s+(?:each|all|both)\b", re.I)
_DESTINATION = re.compile(r"\b(?:export|deliver|return|save|submit|attach|output)\b|\b(?:save|write)\s+as\b", re.I)
_HANDOFF = re.compile(r"\b(?:export|deliver|return|save|submit|attach|output|include|forward|send|copy)\b", re.I)
_SAME_NAMES = re.compile(r"\b(?:same|original|existing|unchanged)\s+file\s*names?\b|保留原文件名|沿用原名", re.I)
_AUTHOR = re.compile(r"\b(?:write|create|generate|produce|compose|author)\b|起草|撰写|生成|编写|制作", re.I)
_RETURN_SOURCE = re.compile(r"\b(?:return|deliver|send|include|attach|forward|copy|export|revise|edit|modify|"
                            r"update|fix|replace|rewrite)\b|返回|交付|附上|转发|复制|导出|修订|修改|更新", re.I)
_TANGIBLE = re.compile(r"\b(?:export|downloadable|attach|as (?:a |an )?(?:file|attachment)|"
                       r"(?:create|write|generate|produce|revise|update)\s+(?:(?:a|an|the|new|two|three)\s+)*"
                       r"(?:files?|workbooks?|slides?|decks?|applications?|archives?))\b|导出|可下载|制作文件|生成文件", re.I)
_REUSE = re.compile(r"\b(?:unchanged|as[- ]is|byte[- ]identical|verbatim|without changes?|copy|forward)\b|原样|无需修改|复制", re.I)
_QUOTED = re.compile(r"`([^`\n]+)`|\"([^\"\n]+)\"|“([^”\n]+)”")
_COMMISSION = re.compile(r"\b(?:draft|adapt|prepare|develop|craft|design|compose|assemble|translate|"
                         r"author|write|create|generate|produce|revise|correct|edit|rewrite|publish)\b"
                         r"|起草|编写|制作|撰写|修订|改写|翻译|发布", re.I)
_INLINE = re.compile(r"\b(?:in[- ]?line|in (?:the |this )?(?:chat|reply|message)|"
                     r"(?:no|without) (?:a |an )?(?:files?|attachments?))\b|在(?:聊天|消息|回复)中|直接回复|无需附件", re.I)


def commissioned_writer(task, candidate, *, has_consumer):
    from evo_ma.agents.reviewer.code_review import CODE_MEDIA

    inp = task["input"]
    if ((inp["assigned_agent"] != "coder" and not is_author(task.get("work_order"))) or not inp.get("parent_task_id")
            or candidate.get("result_type") != "answer"
            or any(r["media_type"] in CODE_MEDIA for r in candidate["artifact_refs"])):
        return False
    return bool(is_author(task.get("work_order")) or _COMMISSION.search(inp["goal"]) or has_consumer and not _REUSE.search(inp["goal"]))


def standalone_inline(task, has_consumer, requester_messages):
    instructions = [task["input"]["goal"], *task["input"]["acceptance"], *requester_messages]
    return not has_consumer and any(_INLINE.search(text) for text in instructions)


def bind_review_materials(state, reviewer):
    """Carry a scoped writer's sources alongside its accepted version, never a sibling's private files."""
    inp = reviewer["input"]
    scope = inp["scope_id"]
    if (inp["assigned_agent"] != "reviewer" or inp["task_kind"] != "work"
            or reviewer["status"] != "READY" or not scope.startswith("group:")
            or scope != state["scenario"]["scope_id"]):
        return False
    if assessment_order(state, reviewer):
        return False
    from .shared_review import tested_companions
    package = tested_companions(state, reviewer)
    attached = [ref for ref in package if ref not in inp["inputs"]]
    inp["inputs"].extend(attached)
    package_changed = reviewer.get("tested_package_support", []) != package
    if package_changed:
        reviewer["tested_package_support"] = package
    files = state["artifacts"]
    def record(ref):
        item = files.get(f"{ref['artifact_id']}:{ref['version']}", {})
        return item if item.get("ref") == ref and scope in item.get("scopes", []) else {}

    targets, candidates = [], []
    from .customer_products import customer_refs, declarations
    contracted = declarations(state, reviewer)
    requested = customer_refs(state, reviewer, inp["inputs"]) if contracted else []
    for ref in inp["inputs"]:
        item = record(ref)
        author = state["tasks"].get(item.get("source_task_id"), {})
        if (item.get("owner_agent") == inp["assigned_agent"] or author.get("status") != "DONE"
                or item.get("owner_agent") != author["input"]["assigned_agent"]
                or author["input"]["scope_id"] != scope or ref not in author.get("artifact_refs", [])
                or (ref not in requested if requested else ref not in author.get("accepted_writer_products", []))):
            continue
        targets.append(ref)
        candidates.extend(author["input"]["inputs"])
    if not targets:
        return bool(attached) or package_changed
    from .review_ledger import prior_repair_check
    repeated = [check for ref in targets if (check := prior_repair_check(state, ref, scope))]
    criteria = inp.setdefault("acceptance", [])
    additions = [check for check in dict.fromkeys(repeated) if check not in criteria]
    criteria.extend(additions)
    replaced = {record(ref).get("filename") for ref in targets}
    supports = [ref for ref in package if ref not in targets]
    if requested:
        candidates.extend(inp["inputs"])
    for ref in candidates:
        item = record(ref)
        if (ref in supports or ref in targets or ref in reviewer.get("exact_review_targets", [])
                or not item or item.get("filename") in replaced):
            continue
        if item.get("owner_agent") == "researcher" or requested and item.get("artifact_io") == "gateway":
            source = state["tasks"].get(item.get("source_task_id"), {})
            if (source.get("status") != "DONE" or source["input"]["scope_id"] != scope
                    or ref not in source.get("artifact_refs", [])):
                continue
        elif item.get("owner_agent") != "human" or item.get("artifact_io") != "requester":
            continue
        supports.append(ref)
    changed = bool(additions or attached) or package_changed
    for ref in supports:
        if ref not in inp["inputs"]:
            inp["inputs"].append(ref)
            changed = True
    if reviewer.get("review_support_refs", []) != supports:
        reviewer["review_support_refs"] = supports
        changed = True
    if not reviewer.get("exact_review_targets"):
        reviewer["exact_review_targets"] = targets
        changed = True
    return changed


def _names(text):
    names = set()
    for match in _QUOTED.finditer(text):
        value = next(v for v in match.groups() if v is not None)
        if len(value) <= 180 and _NAME.search(value) and _NAME.search(value).end() == len(value):
            names.add(value)
    return names | set(_NAME.findall(_QUOTED.sub(" ", text)))


_DENIED_FILE_ACTION = re.compile(
    r"\b(?:(?:do(?:es)?\s+not|don['’]t|must\s+not|should\s+not|never)\s+(?:need\s+to\s+)?"
    r"(?:create|write|make|export|generate|include|deliver|list|attach|return|require|produce|submit|save)\b"
    r"|no\s+(?:separate|additional|standalone)\b)|(?:不要|无需|不得|不用)(?:另行|单独)?(?:生成|制作|导出|写入|创建|附上|提交|提供)",
    re.I)


def positive_file_instructions(text):
    """Keep affirmative clauses for filename checks; the full instructions still go to the agents."""
    clauses = re.split(r"(?:[;；。!?！？\n]|(?<=\.)\s+|\b(?:but|however|instead|then)\b|但是|而是|改为)", text,
                       flags=re.I)
    retained = []
    for clause in clauses:
        denied = _DENIED_FILE_ACTION.search(clause)
        if not denied:
            retained.append(clause)
            continue
        retained.append(clause[:denied.start()])
        # In "do not create A, deliver B" the comma starts a new imperative.
        # In "do not create, export or list A" all verbs share the negation.
        tail = clause[denied.start():]
        for separator in re.finditer(r"[,，]\s*(?:please\s+)?(?=" + _OUTPUT.pattern + r")", tail, re.I):
            if _names(tail[:separator.start()]):
                retained.append(positive_file_instructions(tail[separator.end():]))
                break
    return "\n".join(retained)


def _permits_reuse(name, text):
    for clause in re.split(r"[;；。!?！？\n]|(?<=\.)\s+|\band (?=update|revise|copy|forward)", text, flags=re.I):
        if not _REUSE.search(clause) or re.search(r"\b(?:do not|must not|never|cannot)\b|不得|不要", clause, re.I):
            continue
        names = _names(clause)
        if not names or name in names:
            return True
    return False


def _output_names(text, action):
    names = set()
    for clause in re.split(r"[;；。!?！？\n]|(?<=\.)\s+", text):
        match = action.search(clause)
        if not match:
            continue
        # "Write an article using input.md" does not request a copy of input.md.
        output = _SOURCE.split(clause[match.end():], maxsplit=1)[0]
        names.update(_names(output))
    return names


def _separate_revision_names(text, input_names):
    """A listed baseline identifies what to revise. A named export separately fixes its destination."""
    sources, destinations = set(), set()
    if not _REVISION.search(text) or not _EACH_OUTPUT.search(text):
        return sources, destinations
    for line in text.splitlines():
        baseline = _BASELINE_LIST.search(line)
        target = _DESTINATION.search(line)
        if baseline and (not target or baseline.start() < target.start()):
            sources.update(_names(line[baseline.end():target.start() if target else None]))
        if target:
            destinations.update(_output_names(line[target.start():], _DESTINATION))
    return sources.intersection(input_names), destinations


_REVIEW_FILE_ACTION = re.compile(
    r"(?:^|\b(?:and|then|also|please|must)\s+)(?:please\s+)?"
    r"(?P<verb>write|create|produce|generate|save|export|persist|revise|rewrite|edit|modify|update|correct|fix|replace)\s+"
    r"|(?:^|并|然后|请)(?P<cn>写入|创建|生成|导出|保存)\s*", re.I)
_REVIEW_INPUT = re.compile(r"\b(?:about|on|for|of|against|from|using|based on|concerning|regarding|"
                           r"whether|that|how|when|mentioning|referencing|including|inspecting)\b|针对|关于|依据", re.I)


def reviewer_file_assignment(state, parent, kind, payload):
    """Catch a positive file-authoring order. Returning judgments or existing files stays available."""
    scope = parent["input"]["scope_id"]
    items = [payload] if kind == "delegate" else list(payload["items"])
    if kind == "plan":
        for update in payload["updates"]:
            if update["task_id"] in parent["children"]:
                child = state["tasks"][update["task_id"]]
                current = {**child["input"], "work_order": child.get("work_order")}
                items.append({"proposed_agent":current["assigned_agent"], **current,
                    **{k:v for k,v in update.items() if v is not None}})
    # A receipt can be returned for an existing file or a file a producer in this plan will deliver.
    available = {r.get("filename") for r in state["artifacts"].values() if scope in r.get("scopes", [])}
    for row in items:
        if row.get("proposed_agent",row.get("target_agent")) in {"coder","researcher"}:
            for text in [row["goal"], *row.get("acceptance", [])]:
                available.update(_output_names(positive_file_instructions(text),_OUTPUT))
    for row in items:
        if row.get("proposed_agent",row.get("target_agent")) != "reviewer":
            continue
        order = row.get("work_order") or {}
        if is_author(order) and {"files.write", "artifacts.export"}.issubset(order.get("extra_tools", [])):
            continue
        if destination := _review_file_destination(row, available):
            return destination
    return None


def _review_file_destination(assignment, available):
    for text in [assignment["goal"], *(assignment.get("acceptance") or [])]:
        for line in positive_file_instructions(text).splitlines():
            clause = line.strip()
            declared = re.match(r"(?:deliver(?:able)?|output file|attachment)\s*:\s*[`'\"“‘]?", clause, re.I)
            if declared and (name := _NAME.match(clause, declared.end())) and name[0] not in available:
                return name[0]
            for action in _REVIEW_FILE_ACTION.finditer(clause):
                before = clause[:action.start()]
                if (re.search(r"\b(?:not|never|without|avoid|coder|editor|author|writer)\b|不要|不得|编辑",before,re.I)
                        or re.search(r"\b(?:not|never)\s*$",clause[:action.end()],re.I)):
                    continue
                after = clause[action.end():].strip()
                target = _REVIEW_INPUT.split(after,maxsplit=1)[0]
                if (action["verb"] and _REVISION.fullmatch(action["verb"]) and
                        (product := re.match(r"(?:the|this|that|each|both)\s+(?:(?:attached|input|assigned|"
                                             r"original|existing|current)\s+)*(?:files?|drafts?|documents?|"
                                             r"decks?|workbooks?|attachments?)\b", target, re.I))):
                    return product[0]
                for match in _NAME.finditer(target):
                    prefix = target[:match.start()].strip().strip('`"\'“‘').strip()
                    # A filename merely mentioned in instructions for an inline judgment is not its destination.
                    if prefix and not re.search(r"(?:^|\b)(?:as|to|into|named|called|file|report)\s*[:(]?\s*$"
                            r"|(?:report|record|summary|findings|notes|audit|checklist|statement)\s*\(\s*$"
                            r"|文件[名为]?\s*[:：]?\s*$",prefix,re.I):
                        continue
                    if (action.group("verb") or "").lower() != "export" or match[0] not in available:
                        return match[0]
                if re.search(r"\b(?:downloadable|separate|new)\s+(?:(?:audit|review|QA|verification)\s+)*"
                             r"(?:file|PDF|attachment)\b|\bas (?:a |an )?(?:PDF|attachment|downloadable file)\b"
                             r"|可下载的?文件|独立附件",target,re.I):
                    return "a separate review file"
    return None


def latest_writes(task):
    paths = {}
    for row in task["observations"]:
        if row["type"] != "tool" or not row["payload"].get("ok"):
            continue
        data = row["payload"].get("data") or {}
        path = data.get("path")
        if data.get("tool_name") == "files.write" and path and data.get("sha256"):
            paths[path] = data["sha256"]
        elif data.get("tool_name") == "files.delete":
            paths.pop(path, None)
    return paths


def writer_repair_context(state, task):
    """Expose only this worker's current successful writes and their exact matching exports."""
    latest = latest_writes(task)
    exports = {}
    inp = task["input"]
    for manifest in state["artifacts"].values():
        if (manifest.get("source_task_id") != inp["task_id"] or inp["scope_id"] not in manifest["scopes"]
                or manifest.get("artifact_io") != "gateway"):
            continue
        ref, name = manifest["ref"], manifest.get("filename")
        if latest.get(name) == ref["sha256"]:
            exports[name] = ref
    return {"current_workspace_files": [{"path": name, "sha256": digest, "exported_ref": exports.get(name)}
                                        for name, digest in list(latest.items())[-16:]],
            "steps": "For a missing file use files.write with path and complete content. For a written file "
                     "without an exported_ref use artifacts.export with paths. Wait for the successful receipt, "
                     "then put each exact exported_ref in artifact_refs. Only the controller creates these IDs."}


def child_product_inventory(state, parent, files):
    """Show a final checker every unreturned, named writer output that was not consumed as an input."""
    scope = parent["input"]["scope_id"]
    children = [state["tasks"][key] for key in parent["children"] if state["tasks"][key]["input"]["scope_id"] == scope]
    consumed = {ref["sha256"] for child in children if child["input"]["assigned_agent"] != "reviewer"
                for ref in child["input"]["inputs"]}
    produced = {}
    for child in children:
        inp = child["input"]
        if inp["assigned_agent"] == "reviewer":
            continue
        names = _output_names("\n".join([inp["goal"], *inp["acceptance"]]), _OUTPUT)
        writes = latest_writes(child)
        accepted_names = set()
        for ref in child.get("accepted_writer_products", []):
            manifest = state["artifacts"].get(f"{ref['artifact_id']}:{ref['version']}", {})
            if (child.get("status") == "DONE" and manifest.get("ref") == ref
                    and manifest.get("source_task_id") == inp["task_id"] and scope in manifest["scopes"]
                    and manifest.get("filename") and ref in child["artifact_refs"]):
                accepted_names.add(manifest["filename"])
        names.update(accepted_names)
        for name in sorted(names & writes.keys()):
            produced[name] = {"name": name, "sha256": writes[name], "producer_task": inp["task_id"],
                              "assignment": inp["goal"][:400], "worker_status": child["status"],
                              "accepted_writer_product": name in accepted_names}
    returned = {(row["name"], row["sha256"]) for row in files}
    return [row for row in produced.values() if (row["name"], row["sha256"]) not in returned
            and (row["accepted_writer_product"] or row["sha256"] not in consumed)]


def _revision_origin(state, scope, producer, name, digest):
    """Trace a guarded write chain to an assigned source or an exact copy of a previous product."""
    if not producer or not _REVISION.search(producer["input"]["goal"]):
        return {}
    bases = {}
    for source in producer["input"]["inputs"]:
        manifest = state["artifacts"].get(f"{source['artifact_id']}:{source['version']}", {})
        if manifest.get("ref") == source and scope in manifest.get("scopes", []) and manifest.get("filename"):
            origin = state["tasks"].get(manifest.get("source_task_id"), {})
            prior_product = (manifest.get("artifact_io") == "revision_input"
                             or source in origin.get("accepted_writer_products", []))
            bases[source["artifact_id"], source["version"]] = (source, manifest["filename"], prior_product)
    copies = [path for ref, path, prior in bases.values() if prior and ref["sha256"] == digest]
    if len(copies) == 1:
        return {"revision_source_name": copies[0], "copied_prior_product": True}
    for obs in reversed(producer["observations"]):
        req = state.get("requests", {}).get(obs.get("request_id"), {})
        payload = obs.get("payload", {})
        data = payload.get("data") or {}
        if (req.get("task_id") != producer["input"]["task_id"] or req.get("scope_id") != scope
                or req.get("status") != "DONE" or req.get("result") != payload or not payload.get("ok")
                or not obs.get("evidence_event_ids") or obs.get("type") != "tool"
                or obs.get("status") != "success"):
            continue
        if data.get("tool_name") == "artifacts.import" and name in data.get("paths", []):
            imported = data.get("artifact_ref") or {}
            source = bases.get((imported.get("artifact_id"), imported.get("version")))
            if source and source[0] == imported and digest == imported["sha256"]:
                return {"revision_source_name": source[1], "revision_base_ref": source[0]}
            break
        if data.get("tool_name") != "files.write" or data.get("path") != name:
            continue
        args = req["payload"].get("arguments", {})
        if args.get("path") != name or data.get("sha256") != digest or not args.get("edit"):
            break
        if data.get("already_applied"):
            continue
        base = args.get("base_ref") or {}
        source = bases.get((base.get("artifact_id"), base.get("version")))
        if source and source[0] == base:
            return {"revision_source_name": source[1], "revision_base_ref": source[0]}
        if args.get("mode") != "update":
            break
        digest = args.get("expected_hash", args.get("expected_sha256"))
    return {}


def _restaged_draft(state, scope, producer, name, ref):
    """Match an assigned, previously submitted draft to a fresh import and export in this work order."""
    if not producer or not producer.get("revision_working_files"):
        return {}
    inp = producer["input"]
    if (inp.get("task_kind") != "work" or not inp.get("parent_task_id") or not inp.get("acceptance")
            or inp.get("scope_id") != scope or not inp.get("goal")
            or (inp["assigned_agent"] != "coder" and not is_author(producer.get("work_order")))):
        return {}
    rows = [r for r in producer["revision_working_files"] if r["path"] == name]
    if len(rows) != 1:
        return {}
    working = rows[0]
    prior = working["ref"]
    if prior not in inp["inputs"] or prior == ref or prior["sha256"] != ref["sha256"]:
        return {}
    previous = state["artifacts"].get(f"{prior['artifact_id']}:{prior['version']}", {})
    origin = previous.get("revision_origin")
    if (previous.get("ref") != prior or previous.get("artifact_io") != "revision_input" or not origin
            or previous.get("source_task_id") != "prior-" + origin or scope not in previous.get("scopes", [])
            or previous.get("owner_agent") != inp["assigned_agent"] or previous.get("filename") != working["source"]
            or not any(c.get("slot") == inp["assigned_agent"] and c.get("origin") == origin
                       and c.get("files", {}).get(working["source"]) == prior for c in state.get("retry_candidates", []))):
        return {}
    staged = exported = False
    for obs in producer["observations"]:
        request = state.get("requests", {}).get(obs.get("request_id"), {})
        receipt = obs.get("payload", {})
        if (request.get("task_id") != inp["task_id"] or request.get("scope_id") != scope
                or request.get("status") != "DONE" or request.get("result") != receipt or not receipt.get("ok")
                or receipt.get("request_id") != obs.get("request_id") or obs.get("type") != "tool"
                or obs.get("status") != "success" or not obs.get("evidence_event_ids")):
            continue
        data = receipt.get("data") or {}
        tool = data.get("tool_name")
        if tool == "artifacts.import" and name in data.get("paths", []):
            imported = data.get("artifact_ref") == prior
            exported = exported and imported
            staged = imported
        elif tool in {"files.write","files.delete"} and data.get("path") == name:
            if tool == "files.delete" or data.get("sha256") != ref["sha256"]:
                staged = exported = False
        elif staged and tool == "artifacts.export" and name in data.get("paths", []):
            exported = (ref in receipt.get("artifact_refs", []) and
                        data.get("file_sha256", {}).get(name) == ref["sha256"])
    return {"restaged_from": prior} if exported else {}


def _whole_recovered_bundle(task, files):
    working = task.get("revision_working_files") or []
    if not working:
        return False
    by_path = {f["name"]: f["restaged_from"] for f in files
               if f.get("restaged_from") and f["producer_task"] == task["input"]["task_id"]}
    return len(by_path) == len(working) and all(by_path.get(r["path"]) == r["ref"] for r in working)


def file_inventory(state, scope, refs, gateway, *, excerpts=False, writer=False):
    """Read exact authorized versions. A receipt identifies one filename, revision and digest."""
    result = []
    remaining = 6000
    for ref in refs:
        manifest = state["artifacts"][f"{ref['artifact_id']}:{ref['version']}"]
        if manifest["ref"] != ref or scope not in manifest["scopes"]:
            raise ValueError("No matching file in the current scope")
        if manifest.get("artifact_io") == "gateway":
            contents = gateway.inspect(ref, scope)
        else:
            contents = {manifest.get("filename"): None}
        for name, text in contents.items():
            entry = {"ref": ref["artifact_id"], "version": ref["version"], "sha256": ref["sha256"],
                     "name": name, "producer_task": manifest.get("source_task_id")}
            if writer and text is not None:
                producer = state.get("tasks", {}).get(entry["producer_task"])
                entry.update(_revision_origin(state, scope, producer, name, ref["sha256"]))
                if producer and manifest.get("owner_agent") == producer["input"]["assigned_agent"]:
                    entry.update(_restaged_draft(state, scope, producer, name, ref))
                # Give each file an equal share, including middle sections in a combined document.
                size = max(1, 10000 // max(len(refs), 1))
                chunk = size // 3
                if len(text) <= size:
                    entry.update(length=len(text), opening_excerpt=text)
                else:
                    middle = (len(text) - chunk) // 2
                    entry.update(length=len(text), opening_excerpt=text[:chunk],
                                 middle_excerpt=text[middle:middle+chunk], ending_excerpt=text[-chunk:])
            elif excerpts and text is not None:
                start = text[:min(600, remaining)]
                remaining -= len(start)
                tail = min(350, remaining, len(text) - len(start))
                entry.update(length=len(text), opening_excerpt=start, ending_excerpt=text[-tail:] if tail else "")
                remaining -= tail
            result.append(entry)
    return result


def current_authored_files(task, files, decisions):
    instructions = "\n".join([task["input"]["goal"], *task["input"]["acceptance"], *decisions])
    input_hashes = {r["sha256"] for r in task["input"]["inputs"]}
    owned = [f for f in files if f["producer_task"] == task["input"]["task_id"]]
    restaged = _whole_recovered_bundle(task, files)
    mixed_revision = (re.search(r"\b(?:retain|preserve|keep|leave unchanged)\b|保留|维持", instructions, re.I)
                      and any(f.get("revision_source_name") and f["sha256"] not in input_hashes for f in owned))
    return [f for f in owned if f["sha256"] not in input_hashes or _permits_reuse(f["name"], instructions)
            or mixed_revision and f.get("copied_prior_product") or restaged and f.get("restaged_from")]


def input_only_products(task, manifest, input_names):
    """A colleague's product or named basis is an input unless this work order actually commissions its return."""
    inp = task["input"]
    instructions = positive_file_instructions("\n".join([inp["goal"], *inp["acceptance"]]))
    owned = [p for p in manifest if p["owner"] == inp["assigned_agent"] and
             (p["filename"].casefold() in instructions.casefold() or p["requested_item"].casefold() in instructions.casefold())]
    if not owned:
        return set()
    support = {p["filename"] for p in manifest if p["owner"] != inp["assigned_agent"]}
    support.update(name for product in owned for basis in product["sources"] for name in _names(basis))
    # An explicit handoff may include an unchanged attachment owned by another worker.
    handoffs = _output_names(instructions, _HANDOFF)
    outputs = {p["filename"] for p in owned}
    return set(input_names).intersection(support) - outputs - handoffs


def output_gap(task, candidate, files, *, root, decisions=(), input_names=(), supporting_products=()):
    inp = task["input"]
    # A delegated reader returns decisions about the input versions. Its words about
    # exports, corrections, etc. describe the inspected material. Actual file
    # commissions must be caught even when resuming a previously issued work order.
    if (not root and inp.get("task_kind") == "work" and inp["assigned_agent"] == "reviewer"
            and not is_author(task.get("work_order"))
            and all(ref in inp["inputs"] for ref in candidate.get("artifact_refs", []))):
        destination = _review_file_destination(inp, set(input_names))
        if destination:
            return (f"This read-only review order also commissions {destination}. Have the Leader assign "
                    "that file to an authorized author and request the independent decision in the reply.")
        return None
    writes = latest_writes(task)
    returned = {r["name"]: r for r in files if r["name"]}
    instructions = positive_file_instructions("\n".join([inp["goal"], *inp["acceptance"]]))
    named = _output_names(instructions, _OUTPUT)
    claimed = _output_names(candidate["summary"], _CLAIM)
    baselines, destinations = _separate_revision_names(instructions, input_names)
    if _SAME_NAMES.search("\n".join([instructions, *decisions])):
        destinations.update(baselines)
        named.update(baselines)
    # Leave explicit destination names exact, even when they coincide with the original names.
    movable = baselines - destinations
    named -= movable
    claimed -= movable
    source_names = set(input_names) - writes.keys()
    # An existing input named in the prose provenance of a newly returned file
    # is not a second authored product. Preserve explicit instructions to return
    # the original, including bundles of original and newly authored files.
    requested_sources = _output_names(instructions, _RETURN_SOURCE)
    for name in source_names:
        # "Write ledger.tsv" designates the input path as the new output name;
        # "write an explanation of ledger.tsv" does not.
        if re.search(r"\b(?:write|create|generate|produce)\s+(?:(?:a|the|new|updated|revised|file)\s+)*"
                     r"[`\"“]?" + re.escape(name) + r"(?![\w/.-])", instructions, re.I):
            requested_sources.add(name)
    incidental = source_names - requested_sources
    claimed -= incidental
    named -= incidental
    # Actual writes that the assignment names as deliverables cannot be replaced by a
    # summary of their content or by the input reference. Scratch files remain private.
    mentioned = _names(instructions)
    if _OUTPUT.search(instructions):
        named.update(mentioned.intersection(writes) - movable)
    if supporting_products and not root:
        movable.difference_update(supporting_products)
        named.difference_update(supporting_products)
        claimed.difference_update(supporting_products)
    required = named | claimed
    restaged = not root and _whole_recovered_bundle(task, files)
    if (not root and _TANGIBLE.search(instructions) and (_AUTHOR.search(instructions) or _REVISION.search(instructions))
            and not named and not _permits_reuse("", "\n".join([instructions, *decisions]))):
        input_hashes = {ref["sha256"] for ref in inp["inputs"]}
        if not restaged and not any(f["sha256"] not in input_hashes for f in files):
            return ("The assignment asks for a new or revised file, but no new product bytes were returned. "
                    "Export the completed file and return its immutable reference. Returning its input alone "
                    "does not deliver the commissioned output.")
    if not files and not writes and (root or not named):
        # Direct conversational replies, including discussion of files, have a
        # separate inline completeness check. No concrete file action is inferred here.
        return None
    missing = sorted(required.difference(returned))
    if missing:
        return ("The submission is missing the exact exported file(s): " + ", ".join(missing[:12])
                + ". Export the named deliverables and include their immutable references in artifact_refs. "
                  "A workspace write or an upstream input reference alone does not return these files.")
    if movable and not root:
        own = [f for f in files if f["producer_task"] == inp["task_id"] and writes.get(f["name"]) == f["sha256"]]
        covered = {f.get("revision_source_name") or f["name"] for f in own}
        if restaged:
            for row in task["revision_working_files"]:
                covered.update((row["source"], row["path"]))
                covered.update(row.get("predecessor_paths", []))
        if missing_sources := sorted(movable - covered):
            return ("The revised bundle lacks a staged, exported product for " + ", ".join(missing_sources[:12])
                    + ". Create the revision using its exact assigned base_ref and a literal edit, or export "
                      "the revision at that original filename. Include every requested product.")
    stale = sorted(name for name in writes.keys() & returned.keys()
                   if writes[name] != returned[name]["sha256"])
    if stale:
        return ("The returned versions predate the latest workspace writes to " + ", ".join(stale[:12])
                + ". Export and return the versions with the current byte digests.")
    if not root and (_REVISION.search(instructions) or _AUTHOR.search(instructions)):
        old_hashes = {ref["sha256"] for ref in inp["inputs"]}
        checked = current_authored_files(task, files, decisions)
        unchanged = sorted(n for n in named if n in returned and returned[n]["sha256"] in old_hashes
                           and not (restaged and returned[n].get("restaged_from"))
                           and not (returned[n].get("copied_prior_product") and returned[n] in checked)
                           and not _permits_reuse(n, "\n".join([instructions, *decisions])))
        if unchanged:
            return ("The requested revision still has the input bytes for " + ", ".join(unchanged[:12])
                    + ". Apply the required change and export the updated version, or obtain approval to reuse it.")
    return None


def present_requested_filename(engine, task, candidate, files, *, supporting_products=()):
    """Correct one observable naming mismatch, leaving missing content and ambiguous bundles for the author."""
    inp = task["input"]
    if (not inp.get("parent_task_id") or len(files) != 1 or len(candidate["artifact_refs"]) != 1
            or candidate["result_type"] not in {"research", "answer"}
            or task.get("revision_working_files") or task.get("revision_author")):
        return False
    row, = files
    ref, = candidate["artifact_refs"]
    instructions = positive_file_instructions("\n".join([inp["goal"], *inp["acceptance"]]))
    destinations = _output_names(instructions, _OUTPUT).difference(supporting_products)
    if (len(destinations) != 1 or row["name"] in destinations or row["producer_task"] != inp["task_id"]
            or latest_writes(task).get(row["name"]) != ref["sha256"]
            or ref["sha256"] in {r["sha256"] for r in inp["inputs"]}
            or ref["media_type"] not in {"text/markdown", "text/plain", "text/html"}):
        return False
    destination, = destinations
    # The writer may have separately created the actually commissioned file.
    # Never replace it, and do not rename evidence explicitly mentioned in the order.
    if destination in latest_writes(task) or row["name"] in _names(instructions):
        return False
    manifest = engine.state["artifacts"][f"{ref['artifact_id']}:{ref['version']}"]
    if manifest.get("artifact_io") != "gateway" or manifest.get("owner_agent") != inp["assigned_agent"]:
        return False
    presented = engine.tools.present_authored_file(inp, ref, destination)
    if not presented:
        return False
    key = f"{presented['artifact_id']}:{presented['version']}"
    engine.state["artifacts"][key] = {**manifest, "filename":destination, "ref":presented}
    candidate["artifact_refs"] = [presented]
    # Keep quoted filenames in the author's delivery sentence consistent with its attachment.
    candidate["summary"] = re.sub(r"(?<![\w/.-])" + re.escape(row["name"]) + r"(?![\w/-])",
                                  lambda _: destination, candidate["summary"])
    engine._event("authored_filename_corrected", inp["task_id"], inp["scope_id"],
                  from_path=row["name"], to_path=destination, original=ref, presented=presented)
    return True
