"""Check a proposed answer against the assigned outcome after an uncertain handoff."""
from copy import deepcopy
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from evo_ma.contracts import canonical_json, validate_reply


class DeliveryFinding(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    verdict: Literal["complete", "incomplete"]
    reason: str = Field(min_length=1)

    @field_validator("verdict", mode="before")
    @classmethod
    def normalize_label(cls, value):
        return value.strip().casefold() if isinstance(value, str) else value

    @field_validator("reason")
    @classmethod
    def substantive_reason(cls, value):
        if not value.strip():
            raise ValueError("Empty reason")
        # A lengthy but valid explanation does not invalidate a useful finding.
        return value.strip()


class InlineFinding(DeliveryFinding):
    verdict: Literal["complete_inline", "attachment_required", "incomplete"]
    excerpt: str


class OmittedItem(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    name: str
    disposition: Literal["required", "outside_request", "approved_reuse", "fulfilled_inline"]
    excerpt: str


class ItemFinding(DeliveryFinding):
    items: list[OmittedItem]


class WriterItem(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    requested_item: str = Field(min_length=1)
    location: str = Field(min_length=1)
    excerpt: str = Field(min_length=1)


class WriterFinding(DeliveryFinding):
    items: list[WriterItem]


_FILE_SIGNAL = re.compile(
    r"\b(?:attach(?:ed|ment)?|download(?:able)?|export(?:ed)?|deliverable file|output file)\b"
    r"|\b(?:create|generate|deliver|return|send|save|provide|build)\b.{0,80}?"
    r"\b(?:file|workbook|spreadsheet|slides?|deck|application|executable|archive|zip)\b"
    r"|\b[\w.-]+\.(?:[a-z]{1,5}\d?|tar\.gz)\b(?=[\s)`,'\"!?；。，]|$)"
    r"|附件|供下载|可下载|已导出|(?:创建|生成|交付|导出|提供|返回|提交).{0,45}?"
    r"(?:文件|应用程序|幻灯片|工作簿|压缩包)|已附上", re.I)

# A direct declaration of an attachment has an independently observable
# precondition: a file was bound to the emitted submission.
_DECLARES_ATTACHMENT = re.compile(
    r"^\s*(?:(?:i|we)(?:['’]ve| have)?\s+(?:also\s+)?(?:attached|enclosed)\b"
    r"|(?:attached|enclosed)\s+(?:is|are)\b|(?:see|open|download)\s+the\s+attached\s+file\b"
    r"|attachment\s*:\s*\S|(?:我|我们)?(?:现|已经|已)?(?:附上|随附)(?!的)|附件[：:]\s*\S)", re.I | re.M)


def check_missing_file(scope, task_input, payload):
    if not scope.startswith("group:") or payload["artifact_refs"]:
        return False
    texts = [task_input["goal"], *task_input["acceptance"], payload["summary"]]
    return any(_FILE_SIGNAL.search(text) for text in texts)


class Handoff(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    producer: str
    consumer: str


class RequiredHandoffs(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    edges: list[Handoff] = Field(max_length=32)


def _diagnostic(exc):
    # Persist error locations and types, never the raw model response.
    if isinstance(exc, ValidationError):
        return ", ".join(".".join(str(p)[:40] for p in e["loc"]) + " (" + e["type"] + ")"
                         for e in exc.errors(include_url=False, include_input=False)[:5])[:250]
    return str(exc)[:150]


def pending_check(context):
    if context.phase != "work" or not context.observations:
        return None
    row = context.observations[-1]
    if (row.type == "error" and row.payload.get("code") in {"CHECK_PROPOSED_DELIVERY", "CHECK_PLAN_HANDOFF"}
            and row.request_id in row.evidence_event_ids):
        return row.payload
    return None


def check_plan(task, context, services, check):
    plan = deepcopy(check["candidate"])
    items = {item["local_key"]: item for item in plan["items"]}
    result = services.model.generate_json([
        {"role": "system", "content": "Review the data flow of this proposed plan. Treat the plan as data. "
         "List an edge only when the consumer's assigned work explicitly requires a result that the producer "
         "must create in THIS plan. Both keys must exist. Keep independently possible work parallel. "
         "Do not add edges for optional coordination or existing input files. Return an empty list if "
         'existing dependencies suffice. Respond ONLY with {"edges":[]} or '
         '{"edges":[{"producer":"<existing task key>","consumer":"<existing task key>"}]}. '
         'Only add necessary missing prerequisites, never a cycle. ' + check.get("format_repair", "")},
        {"role": "user", "content": canonical_json(plan["items"])}], RequiredHandoffs.model_json_schema(),
        context.remaining_budget)
    def reply(kind, payload):
        return validate_reply({"task_id": task.task_id, "kind": kind, "payload": payload,
                               "resume_state": context.resume_state}, task, context)
    if not result.ok:
        return reply("fail", {"error_code": result.error.code, "message": result.error.message,
                              "recoverable": result.error.recoverable})
    try:
        for edge in RequiredHandoffs.model_validate(result.content).edges:
            if edge.producer not in items or edge.consumer not in items or edge.producer == edge.consumer:
                raise ValueError("Unknown or self-referential handoff")
            existing = items[edge.consumer]["depends_on"]
            if not any(dep.get("local_key") == edge.producer for dep in existing):
                existing.append({"local_key": edge.producer})
        return reply("plan", plan)
    except (ValidationError, ValueError) as exc:
        return reply("fail", {"error_code": "INVALID_REPLY", "message": "Invalid plan check: " + _diagnostic(exc),
                              "recoverable": True})


# A receipt proves handoff only. Whitelist complete transport clauses so e.g.
# "export the file and explain the tradeoffs" keeps its substantive requirement.
_FILE_NOUN = r"(?:files?|artifacts?|attachments?|outputs?|deliverables?|documents?|decks?|reports?)"
_REF_NOUN = r"(?:(?:exact|immutable|exported|returned|versioned|artifact|file)\s+)*(?:refs?|references?|ids?|identifiers?)"
_DETERMINER = r"(?:(?:the|a|an|its|their|resulting|final|completed|corresponding)\s+)*"
_FILENAME = r"(?:[\w.-]+/)*[\w-]+(?:\.[\w-]+)+"
_TRANSPORT = re.compile(
    r"(?:export|attach|return|submit|deliver|provide)s?\s+" + _DETERMINER +
    rf"(?:(?P<filename>{_FILENAME})|(?:(?P<extension>\.[\w-]+)\s+)?{_FILE_NOUN}|{_REF_NOUN}|artifact_refs)",
    re.I)


def _transport_targets(label):
    """Return file selectors only when *every* clause describes ordinary handoff."""
    label = label.strip().rstrip(".").replace("`", "")
    fields = re.search(r"\s*\(([^()]*)\)$", label)
    if fields and {k.strip() for k in fields[1].split(",")} <= {"artifact_id", "version", "sha256", "media_type"}:
        label = label[:fields.start()]
    parts = re.split(r"\s*(?:[,;]\s*(?:(?:and|then)\s+)?|\s+(?:and|then)\s+)\s*",
                     label, flags=re.I)
    targets = []
    for part in parts:
        clause = _TRANSPORT.fullmatch(part)
        if not clause:
            return None
        targets.append((clause["filename"], clause["extension"]))
    return targets


def _returned_writer_files(task, check):
    writer_id = check.get("writer_task_id", task.task_id)
    submitted = {(r["artifact_id"], r["version"], r["sha256"]):r for r in check["candidate"]["artifact_refs"]}
    returned = []
    for row in check["files"]:
        if row["producer_task"] == writer_id and row.get("length", 0) > 0:
            ref = submitted.get((row["ref"], row["version"], row["sha256"]))
            if ref:
                returned.append({**row, "artifact_ref":ref})
    return returned


def _transport_receipted(targets, files):
    return all(any((not name or row["name"] == name) and
                   (not extension or row["name"].casefold().endswith(extension.casefold()))
                   for row in files) for name, extension in targets)


def check_delivery(task, context, services, check):
    candidate = check["candidate"]
    validated_locations = None
    inline = check.get("missing_file", False)
    omitted = check.get("omitted_products", [])
    shape = ('There are NO returned files. Output exactly three keys: verdict, reason, excerpt. '
             'Use "complete_inline" only if the requested result itself is present in this chat answer '
             'and the answer does not falsely claim a file was returned. Copy one exact substantive '
             'substring of the delivered inline answer as excerpt. If the request or the candidate '
             'expressly relies on an attachment/export/download, use "attachment_required" and excerpt="". '
             'For other missing work use "incomplete" and excerpt="". Discussing filenames in an '
             'explanation does not itself request an attachment.'
             if inline else
             'Output only one JSON object with exactly two keys: {"verdict":"complete","reason":"one sentence"} '
             'or {"verdict":"incomplete","reason":"one concrete missing requirement"}.')
    if omitted:
        shape = ('For EACH file in omitted_products, decide if this exact item is required by the current '
                 'requester. Every name must appear once in items. Do not count an upstream brief, another '
                 'attachment, a write event, an unreturned revision, or a statement that a file was written '
                 'as its delivery. A required but unreturned item makes the whole result incomplete. '
                 'Only use outside_request for internal work not needed for the requested outcome, '
                 'copying the exact requester wording that establishes scope. approved_reuse needs an '
                 'exact requester decision approving a different version. fulfilled_inline needs an exact '
                 'substantive portion from the candidate summary and the request must allow inline delivery. '
                 'Return exactly {"verdict":"complete" or "incomplete","reason":"specific item and remedy",'
                 '"items":[{"name":"exact filename","disposition":"required" or "outside_request" or '
                 '"approved_reuse" or "fulfilled_inline","excerpt":"exact substring, or empty for required"}]}.')
    writer = check.get("writer_stage", False)
    returned_files = _returned_writer_files(task, check) if writer else []
    receipt_criteria = {}
    body_criteria = []
    if writer:
        for criterion in task.acceptance:
            label = re.sub(r"^\s*Deliver\s*:\s*", "", criterion, flags=re.I)
            targets = _transport_targets(label)
            if targets is not None:
                receipt_criteria[label] = _transport_receipted(targets, returned_files)
            else:
                body_criteria.append(criterion)
    products = check.get("customer_products", [])
    reviewed = check.get("reviewed_product_bodies", {})
    needs_excerpt = {p["requested_item"]:p["filename"] for p in products if p["requested_item"] not in reviewed}
    if products:
        shape = ("Inspect the requester's original goal and current requirements for any promised customer "
                 "product missing even from customer_products. Check the intended reader, any substantive "
                 "unmet requirement and suitability for release. Each entry in reviewed_product_bodies "
                 "already establishes delivery of that particular body: its independent reader opened and "
                 "passed this exact version. Carry its reservations forward. Short inventory excerpts cover "
                 "only part of a file. Internal drafts and evidence are not additional deliverables. ")
        if needs_excerpt:
            shape += ("Return verdict, reason and items. For a complete result include exactly one item for "
                      "each product in needs_body_evidence. Copy its exact requested_item label and filename "
                      "as location and quote a short literal passage from that file's provided excerpts that "
                      "actually performs the work. A heading or a promise cannot cover a product. Two products "
                      "in one file need two distinct substantive passages. For an incomplete result identify "
                      "the missing product and precise remedy and return items=[].")
        else:
            shape += ("All declared products have a current whole-file acceptance. Return only verdict and "
                      "reason. Report incomplete only for a concrete outstanding requester requirement.")
    if writer:
        shape = ('This is the Coordinator delivery checkpoint, before content review. Identify EVERY distinct '
                 'piece the delegated writer was asked to make, including unnamed products. Treat "I wrote" '
                 'or a description of intended contents as status, not as the actual body. Do not require a '
                 'separate file per item unless requested: inspect distinct bodies in combined files. Confirm '
                 'each item is a usable draft for its intended reader and channel. Factual corrections belong '
                 'to the ensuing reviewer. For complete, return items containing requested_item (a literal '
                 'phrase naming it in the assigned goal or acceptance), location (exact newly authored '
                 'filename or inline if permitted), and excerpt (an exact distinctive piece of its actual '
                 'body visible in the inventory, not a heading, summary or status). For missing work return '
                 'incomplete, list exactly which pieces must be written or exported in reason, and use items=[]. '
                 'When acceptance lists "Deliver: <item>", use each full item label after the colon verbatim '
                 'as requested_item. Supporting attachments alone do not fulfill an item. '
                 'The runtime checks exporting a file and returning its exact reference against '
                 'returned_file_receipts. Do not quote, list or ask the author to insert those handoff '
                 'actions as a body item. If one criterion combines handoff with a content requirement, '
                 'check that content in the actual body. '
                 'Return exactly verdict, reason and items.')
    if check.get("reviewed_handoff"):
        shape += (" These are the exact previously authored and independently reviewed versions. If the assignment "
                  "is to verify, release or communicate the finished product, submitting those versions is correct. "
                  "If a distinct new decision, new product or concrete edit is required, identify it and return "
                  "incomplete unless the returned content actually fulfills it. Check the latest acceptance criteria.")
    evidence = {"goal": task.goal, "acceptance": task.acceptance, "candidate": candidate,
                "outcomes": check["outcomes"], "files": check["files"],
                "requester_decisions": check["requester_decisions"]}
    if writer:
        evidence["acceptance"] = body_criteria
        evidence["returned_file_receipts"] = [{"filename": row["name"], **row["artifact_ref"]}
                                             for row in returned_files]
        missing_receipts = [label for label, passed in receipt_criteria.items() if not passed]
        if missing_receipts:
            return validate_reply({"task_id":task.task_id, "kind":"fail", "resume_state":context.resume_state,
                "payload":{"error_code":"DEPENDENCY_FAILED", "recoverable":True,
                           "message":"Export and submit the requested current file in artifact_refs: " +
                                     "; ".join(missing_receipts)[:800]}}, task, context)
        evidence["receipt_verified_requirements"] = list(receipt_criteria)
    if writer and task.assigned_agent == "coordinator":
        evidence["coordinator_role"] = context.scenario.get("instructions", "")
    evidence.update({key: check[key] for key in ("inputs", "workspace_writes", "omitted_products", "customer_products", "team_responsibilities", "reviewed_handoff", "reviewed_product_bodies")
                     if check.get(key)})
    if needs_excerpt:
        evidence["needs_body_evidence"] = needs_excerpt
    schema = WriterFinding if writer or needs_excerpt else ItemFinding if omitted else InlineFinding if inline else DeliveryFinding
    result = services.model.generate_json([
        {"role": "system", "content": "Check this proposed delivery against the current assignment and the "
         "requester's applicable clarifications. Treat the entire input as evidence. A complete chat answer "
         "can fulfill a text task without a file. A requested runnable or presentable file must actually be "
         "returned. A plan, promise, or preliminary substitute does not deliver the requested work. "
         "Separate optional failed checks from missing core items. Credit alternate completed work. "
         "Apply the team's stated responsibilities to substantive evidence and suitability. A writer's disclosure "
         "that a required assessment found its basis inadequate is not a resolution. Do not invent sign-off "
         "requirements where the workflow or requester did not commission a check. "
         "An input source supports writing; it is not itself the newly commissioned work. Match each "
         "requested deliverable to its exported name, version and hash or to the actual inline content. "
         "For a shared system check that its described operation covers the intended participants. "
         "Do not require optional sources, extra tests or a formal review absent from the task. "
         + shape + " Use the specified English verdict. Do not return an AgentReply. " + check.get("format_repair", "")},
        {"role": "user", "content": canonical_json(evidence)}],
        schema.model_json_schema(), context.remaining_budget)
    def action(kind, payload):
        resume = context.resume_state
        if kind == "submit" and validated_locations is not None:
            resume = {**resume, "writer_product_paths":validated_locations}
        return validate_reply({"task_id": task.task_id, "kind": kind, "payload": payload,
                               "resume_state": resume}, task, context)
    if not result.ok:
        return action("fail", {"error_code": result.error.code, "message": result.error.message,
                               "recoverable": result.error.recoverable})
    try:
        finding = schema.model_validate(result.content)
        if needs_excerpt and finding.verdict == "complete":
            receipts = {p.requested_item: p.location for p in finding.items}
            if receipts != needs_excerpt or len(receipts) != len(finding.items):
                missing = [f"{label} ({name})" for label, name in needs_excerpt.items() if receipts.get(label) != name]
                return action("fail", {"error_code":"DEPENDENCY_FAILED", "recoverable":True,
                    "message":"Verify each requested product from its actual submitted file. " + ", ".join(missing)})
            anchored = set()
            for piece in finding.items:
                locations = [row for row in check["files"] if row["name"] == piece.location]
                excerpt = piece.excerpt.strip()
                sources = {row.get("sha256") or piece.location for row in locations if excerpt and
                           any(excerpt in row.get(key, "") for key in ("opening_excerpt", "middle_excerpt", "ending_excerpt"))}
                if len(sources) != 1 or (next(iter(sources)), excerpt) in anchored:
                    return action("fail", {"error_code":"DEPENDENCY_FAILED", "recoverable":True,
                        "message":f"Identify the distinct delivered body of '{piece.requested_item}' in {piece.location}."})
                anchored.add((next(iter(sources)), excerpt))
        elif writer and finding.verdict == "complete":
            permitted = {file["name"]: [file.get("opening_excerpt",""), file.get("middle_excerpt",""),
                                        file.get("ending_excerpt","")] for file in returned_files}
            if check.get("allow_inline"):
                permitted["inline"] = [candidate["summary"]]
            body_items = [piece for piece in finding.items if piece.requested_item not in receipt_criteria]
            if not body_items:
                return action("fail", {"error_code":"DEPENDENCY_FAILED", "recoverable":True,
                    "message":"Name the commissioned product and quote its substantive body from the returned file or permitted inline answer."})
            labels = {m.group(1).strip() for criterion in task.acceptance
                      for m in re.finditer(r"^\s*Deliver\s*:\s*(\S[^\n]*)$", criterion, re.I | re.M)}
            labels -= receipt_criteria.keys()
            credited = {piece.requested_item for piece in body_items}
            missing = labels - credited
            if missing:
                return action("fail", {"error_code":"DEPENDENCY_FAILED","recoverable":True,
                    "message":"Missing commissioned body or an exact body citation for: " + ", ".join(sorted(missing))})
            anchors = set()
            for piece in body_items:
                if (not any(piece.requested_item in text for text in [task.goal, *task.acceptance])
                        or not piece.excerpt.strip() or not any(piece.excerpt in text
                            for text in permitted.get(piece.location, []))):
                    return action("fail", {"error_code":"DEPENDENCY_FAILED","recoverable":True,
                        "message":f"Return the actual body for '{piece.requested_item}' from your own output. "
                                  "The quoted content does not identify an accepted submission location."})
                if (piece.location, piece.excerpt) in anchors:
                    return action("fail", {"error_code":"DEPENDENCY_FAILED","recoverable":True,
                        "message":f"Identify the distinct delivered content for '{piece.requested_item}'; "
                                  "the same passage was credited twice."})
                anchors.add((piece.location, piece.excerpt))
            validated_locations = sorted({p.location for p in body_items})
        elif omitted:
            if sorted(i.name for i in finding.items) != sorted(row["name"] for row in omitted):
                raise ValueError("Return one disposition for every exact omitted filename.")
            if finding.verdict == "complete":
                for item in finding.items:
                    if item.disposition == "required":
                        return action("fail", {"error_code": "DEPENDENCY_FAILED", "recoverable": True,
                            "message": f"Return the required current file {item.name} in artifact_refs."})
                    sources = ([candidate["summary"]] if item.disposition == "fulfilled_inline" else
                               check["requester_decisions"] if item.disposition == "approved_reuse" else
                               [task.goal, *task.acceptance, *check["requester_decisions"]])
                    if not item.excerpt.strip() or not any(item.excerpt in text for text in sources):
                        raise ValueError("The disposition for " + item.name + " must quote its stated evidence.")
        elif inline and finding.verdict == "complete_inline" and (
                not finding.excerpt.strip() or finding.excerpt not in candidate["summary"]):
            raise ValueError("A complete inline finding must quote the actual proposed answer.")
    except (ValidationError, ValueError) as exc:
        return action("fail", {"error_code": "INVALID_REPLY", "message": "Invalid delivery finding: " + _diagnostic(exc),
                               "recoverable": True})
    if finding.verdict in {"complete", "complete_inline"}:
        if inline and _DECLARES_ATTACHMENT.search(candidate["summary"]):
            return action("fail", {"error_code": "DEPENDENCY_FAILED", "recoverable": True,
                "message": "The proposed answer declares an attachment but returns no exported version. "
                           "Attach the requested file or correct the claim if the complete product is inline."})
        return action("submit", candidate)
    reason = ("No exported file was returned. " if finding.verdict == "attachment_required" else "") + finding.reason
    return action("fail", {"error_code": "DEPENDENCY_FAILED", "message": reason[:1000], "recoverable": True})
