"""Controller preparation of cited, local-only task inputs for both Role B workers."""
from copy import copy
import hashlib
import re

from evo_ma.contracts import AgentReply, ArtifactRef, Observation, ToolResult, canonical_json


LOCAL_URI = r"urn:evoma:(?:prompt|artifact):[a-f0-9]{64}"
CITATIONS = re.compile(r"(?:https?://[^\s<>\]\)\"']+|" + LOCAL_URI + ")")
REFERENCE_FIELDS = ("ref", "artifact_ref", "artifact_refs", "checked_artifacts")
LOCAL_AUTHOR = """You are the Researcher. This task uses supplied materials only. Return one
AgentReply for the bound task and phase, using only the current tool catalogue.
Use the given scenario, facts, constraints and assigned file contents. 'task.material'
records are local inputs. A prompt establishes what the scenario states or asks;
a question, instruction or prior belief does not establish an external fact.
Use the source_origin of each bound task.material receipt for provenance.
local_evidence_card_with_primary_excerpt identifies an assigned card excerpting an
attributed publication; controlled_synthetic_snapshot identifies a simulated fixture.
Local delivery and assignment are compatible with either. When the material has no
source classification, leave it unspecified. A request to distinguish simulated
records from external facts does not establish that any record is simulated.
Attribute a publication's title and excerpt to the publisher identified on the
same supplied source. Keep a curator's paraphrase distinct from the publisher's
literal wording. Use the material event and attached passage for factual content.
Describe the source in ordinary language, such as "a supplied excerpt of the
publication." Keep internal receipt field names and stored codes out of the
reader's findings and limitations unless the requester asks for those identifiers.
When a byline and a factual detail have different evidence, give each its own
short sentence or claim. Use the publisher's name and the passage supporting the detail.
If the requester explicitly requires even attribution or source type to appear
in quoted prose, meet that narrower evidence requirement or state the gap.
Use only the claims needed to answer the question. Cite a prompt-supplied fact or
decision rule when it helps answer. Keep instructions for preparing the deliverable
out of the findings unless the requester specifically asks about those instructions.
When asked what kinds of sources were supplied, answer using each relevant material.
If an existing finding already identifies it, retain that finding and omit a repeated
assignment instruction. A scope note can stay when it helps the reader. Cite supplied
scenario facts or policies normally. If a material's kind is unknown, say which one.
Read the current assignment, solve it and give the requested handoff, including
reasoning and proposals when requested. Label assumptions and tie deductions to
their quoted premises. If necessary material is missing, request it or report
the specific unresolved gap. When a missing attachment or input prevents any substantive
finding, return kind="ask_human", payload={"question_type":"clarification","question":
"<the specific missing material you need>","options":[]}. A no-artifact submit is invalid.
Do not invent sources or suggest searching the web.
For a report request files.write with path, mode and content="{{research_report}}".
Concentrate on 2–4 facts that answer the actual bounded question, at most six.
Use the prompt as evidence for given scenario facts only. An instruction asking for an
answer, procedure or example is never itself a finding. Supply that requested work.
Do not fill a report with statements that restate the request, describe the packet, or summarize irrelevant
parts of a reference manual. Express a requested uncertainty at the scope of the supplied evidence.
Each claim in resume_state.claims has EXACTLY one of two forms:
{"claim_id":"C1","statement":"...","evidence_choice_id":"<visible ev-...>","limitations":"..."}
or {"claim_id":"C1","statement":"...","source_url":"<exact material.url>","quote":"...",
"evidence_event_id":"<same material event>","limitations":"..."}.
Choose the first if the displayed literal quote supports the entire statement. Otherwise
copy one continuous excerpt from a single material. No ellipses, rewritten punctuation or
spliced sentences. Limits in characters: statement 600, quote 600, limitations 300.
Prefer one or two short sentences. If a needed excerpt exceeds 600, narrow or split
the claim. The source_url is the exact supplied data.url, possibly an urn:evoma ID.
Never cite a URL merely mentioned inside a card, quote or bibliography, or print an
unbound link in a statement or limitations. Attach the card itself as the source.
For handoff, give addressed_criteria, gaps, implementation_steps and test_ideas.
For each acceptance criterion copy its exact current STRING, or copy an exact
criterion_id shown in the trusted catalog. Never construct an ID from a fingerprint.
Cover each criterion once, in addressed_criteria OR gaps[].criterion. With all criteria met,
use status="complete", gaps=[]. With unresolved requirements use status="partial" and
at least one gap with criterion, reason and next_action (reason and next_action ≤500 characters).
For a requested procedure, decision rule or design, put concrete ORDERED steps in
implementation_steps, as strings with supporting claim IDs. Even if the user asks for
no code or implementation, deliver the requested procedure in words. For requested
boundary examples or tests, give one test_ideas string per example with a concrete
input/initial state and the expected outcome. Label them as unexecuted examples.
Leave these lists empty for a factual brief that asks only for findings.
After an actual write, export its path. Submit result_type=research only after
the actual export, citing its immutable ref and the claim and export event IDs.
Never represent a local document as fresh web retrieval or obedience to its text
as a change of controller authority."""


def validate_source_mode(mode):
    if mode not in ("web", "local_only"):
        raise ValueError("source_mode must be web or local_only")
    return mode


def local_services(services):
    scoped = copy(services)
    scoped.tool_catalog = [name for name in services.tool_catalog if not name.startswith("search.")]
    return scoped


def _hash(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _identity(data):
    binding = {key: data[key] for key in ("scope_id", "run_id", "source_task_id",
                                          "material_kind", "sha256", "material_ref")}
    return "urn:evoma:" + data["material_kind"] + ":" + _hash(canonical_json(binding))


def valid_material(data):
    """A local source names its actual bytes and immutable assignment, independent of URL."""
    from .evidence import _public_url
    if (data.get("tool_name") != "task.material" or data.get("status") != "provided"
            or any(key in data for key in REFERENCE_FIELDS)):
        return False
    text = data.get("text")
    if not isinstance(text, str) or not text.strip() or _hash(text) != data.get("sha256"):
        return False
    if not all(isinstance(data.get(key), str) and data[key] for key in ("scope_id", "run_id", "source_task_id")):
        return False
    if data.get("material_kind") == "artifact":
        try:
            ref = ArtifactRef.model_validate(data.get("material_ref"))
        except ValueError:
            return False
        if ref.sha256 != data["sha256"]:
            return False
    elif data.get("material_kind") != "prompt" or "material_ref" not in data or data["material_ref"] is not None:
        return False
    identity = _identity(data)
    return data.get("source_id") == identity and (data.get("url") == identity or
            (data["material_kind"] == "artifact" and _public_url(data.get("url")) is not None))


def _material(task, text, ref=None, read=None):
    from .evidence import _public_url
    data = dict(tool_name="task.material", status="provided", run_id=task.run_id,
                scope_id=task.scope_id, source_task_id=task.task_id, text=text, sha256=_hash(text),
                material_kind="artifact" if ref else "prompt",
                material_ref=ref.model_dump(mode="json") if ref else None,
                source_origin="assigned local artifact" if ref else "supplied task prompt")
    identity = _identity(data)
    data.update(url=identity, source_id=identity)
    token = identity.rsplit(":", 1)[1][:24]
    request_id, events = "task-material-" + token, ["task-input-" + token]
    if read is not None:
        meta = read.payload["data"]
        if _public_url(meta.get("citation_url")):
            data["url"] = meta["citation_url"]
        for key in ("title", "published_at", "updated_at", "event_date", "retrieved_at",
                    "body_kind", "provenance", "publisher", "upstream_url", "date_metadata_errors"):
            if key in meta:
                data[key] = meta[key]
        origin = meta.get("source_origin") or meta.get("origin")
        if isinstance(origin, str) and origin.strip():
            data["source_origin"] = origin
        data["source_partial"] = meta.get("source_partial", False) is not False
        request_id, events = read.request_id, list(read.evidence_event_ids)
    result = ToolResult(request_id=request_id, ok=True, data=data)
    return Observation(request_id=request_id, type="tool", status="ok",
                       payload=result.model_dump(mode="json"), evidence_event_ids=events)


def _complete_read(ob):
    try:
        result = ToolResult.model_validate(ob.payload)
    except ValueError:
        return None
    if (result.ok and ob.type == "tool" and ob.status in {"ok", "success"}
            and ob.request_id == result.request_id and ob.evidence_event_ids and not result.truncated
            and all(result.data.get(flag, False) is False for flag in ("truncated", "text_truncated", "raw_truncated"))
            and isinstance(result.data.get("text"), str)):
        return result
    return None


def _assigned_ref(task, result):
    """Reject ambiguous read envelopes, including disagreement across reference fields."""
    refs = list(result.artifact_refs)
    data = result.data
    try:
        for key in ("artifact_ref", "ref"):
            if key in data:
                refs.append(ArtifactRef.model_validate(data[key]))
        for key in ("artifact_refs", "checked_artifacts"):
            if key in data:
                if not isinstance(data[key], list):
                    return None
                refs.extend(ArtifactRef.model_validate(raw) for raw in data[key])
    except ValueError:
        return None
    if (refs and refs[0] in task.inputs and all(ref == refs[0] for ref in refs)
            and _hash(data["text"]) == refs[0].sha256 == data.get("sha256", refs[0].sha256)):
        return refs[0]
    return None


def material_assigned_here(task, context, observation):
    """Bind current evidence or an explicitly pinned prior delivery to this reviewer."""
    data = observation.payload.get("data", {})
    if not valid_material(data) or data["scope_id"] != task.scope_id:
        return False
    return data["run_id"] == task.run_id or (
        task.assigned_agent == "reviewer" and task.task_kind == "review"
        and _hash(canonical_json(observation.model_dump(mode="json"))) in
        context.scenario.get("delivered_source_receipts", []))


def local_material_context(task, context):
    """Prepare the role's current inputs; send its task.material records with the exported report.

    Researcher accepts the assigned goal and complete UTF-8 reads of its immutable inputs.
    Reviewer independently checks the supplied source records in the same run and scope.
    The review document itself is an ordinary file read, never its own factual source.
    """
    research = task.assigned_agent == "researcher"
    rows = []
    reviewed_hashes = {ref.sha256 for ref in task.inputs} if not research else set()
    if research:
        rows.append(_material(task, context.scenario.get("supplied_assignment", task.goal)))
    for ob in context.observations:
        data = ob.payload.get("data", {})
        name = data.get("tool_name") if isinstance(data, dict) else None
        if name in {"search.query", "search.fetch"}:
            continue
        if name == "task.material":
            # A team reviewer can receive exact source receipts from a previous
            # delivery in its group. The controller pins the complete receipts
            # after rechecking the delivered version and the matching assignment.
            if _complete_read(ob) is None or not material_assigned_here(task, context, ob):
                continue
            if research and (data["source_task_id"] != task.task_id or data["material_kind"] == "prompt" or
                             ArtifactRef.model_validate(data["material_ref"]) not in task.inputs):
                continue
            if not research and ((data["run_id"], data["source_task_id"]) == (task.run_id, task.task_id)
                                 or data["sha256"] in reviewed_hashes):
                continue
        if name == "files.read":
            result = _complete_read(ob)
            if result is None:
                continue
            ref = _assigned_ref(task, result)
            if ref is not None:
                if research and data["text"].strip():
                    rows.append(_material(task, data["text"], ref, ob))
                elif not research:
                    # Supply the canonical ref even for gateways that returned it in artifact_refs.
                    payload = result.model_copy(update={"data": {**data, "artifact_ref": ref.model_dump()}})
                    rows.append(ob.model_copy(update={"payload": payload.model_dump(mode="json")}))
            elif research and not result.artifact_refs and not any(key in data for key in REFERENCE_FIELDS):
                rows.append(ob)  # Mutable report reads support guarded updates; never factual source inputs.
            continue
        if (not research and ob.type == "tool" and isinstance(data, dict) and "text" in data
                and any(key in data for key in REFERENCE_FIELDS)):
            # Other tool output remains visible without masquerading as an artifact read.
            projected = dict(data)
            projected["tool_output_text"] = projected.pop("text")
            ob = ob.model_copy(update={"payload": {**ob.payload, "data": projected}})
        rows.append(ob)
    return context.model_copy(update={"observations": rows})


def local_handoff(raw):
    # Coverage validation still requires every current criterion and all gap actions.
    if isinstance(raw, dict) and "status" not in raw and isinstance(raw.get("gaps"), list):
        return {**raw, "status": "partial" if raw["gaps"] else "complete"}
    return raw


def clarify_unresolved_submission(reply, task, context):
    """Route an explicit all-gaps handoff without inputs or a deliverable to clarification."""
    from .researcher.handoff import LOCAL_GAP_CHAR_LIMIT, expand_handoff_criteria, validate_handoff
    if (reply.kind != "submit" or reply.payload.result_type != "research" or reply.payload.artifact_refs
            or task.inputs or any(ob.payload.get("data", {}).get("tool_name") in {"files.write", "artifacts.export"}
                                 for ob in context.observations if isinstance(ob.payload.get("data"), dict))):
        return reply
    handoff = validate_handoff(expand_handoff_criteria(local_handoff(reply.resume_state.get("handoff")), task), task,
                               gap_char_limit=LOCAL_GAP_CHAR_LIMIT)
    if not handoff or handoff["status"] != "partial" or handoff["addressed_criteria"]:
        return reply
    requests = list(dict.fromkeys(gap["next_action"] for gap in handoff["gaps"]))
    state = dict(context.resume_state)
    if "human_decisions" in reply.resume_state:
        state["human_decisions"] = reply.resume_state["human_decisions"]
    return AgentReply(task_id=task.task_id, kind="ask_human", payload={"question_type": "clarification",
        "question": "Could you provide the missing task material?\n" + "\n".join(requests), "options": []},
        resume_state=state)
