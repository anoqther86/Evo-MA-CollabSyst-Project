"""Resolve a reviewer's dispute about an order against the actual commissioning sources."""
from pydantic import BaseModel, ConfigDict, Field
from typing import Literal

from evo_ma.contracts import canonical_json


class Ruling(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    decision: Literal["reinspect", "unresolved"]
    criterion_index: int
    source_id: str
    quote: str
    reason: str


class ReviewedRuling(Ruling):
    retained_clauses: list[str] = Field(default_factory=list)


class CurrentBasis(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    settled: bool
    criterion_index: int
    source_id: str
    quote: str
    reason: str
    retained_clauses: list[str] = Field(default_factory=list, description="Copy every separate, still applicable obligation within the selected criterion verbatim. Exclude the disputed requirement.")


def dispute(action, run, order, *, check_reversal=True):
    if action.get("kind") == "ask" and action.get("need") == "acceptance_basis":
        return action["question"]
    if not check_reversal:
        return ""
    # Catch an unlabelled reversal. A changed file went through repair and is now
    # back to previously rejected bytes. Resolve the standard before another edit.
    for item in action.get("items", ()):
        if item["verdict"] != "revise" or item.get("failed_request_id"):
            continue
        previous = [ev["sha256"] for ev in run["events"] if ev["event"] == "independent_review"
                    and ev["order_id"] == order["id"] and ev["name"] == item["name"]
                    and ev["verdict"] == "revise"]
        if previous and previous[-1] != item["sha256"] and item["sha256"] in previous:
            return (f'{item["name"]}: earlier repairs returned to a previously rejected draft. '
                    f'Reconcile the work-order criterion with the commissioning evidence. {item["reason"]}')
    return ""


def requester_sources(run):
    sources = {}
    fields = {"requester_answer":"text", "requester_update_received_by_leader":"message", "requester_decision":"feedback"}
    for i,event in enumerate(run["events"],1):
        text = event.get(fields.get(event["event"]))
        if text:
            sources[f"requester-{i}"] = text
    return sources


class UpdateCoverage(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    source_id: str
    effective_instruction: str
    affected_criteria: list[int]


class Conflict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    criterion_index: int
    source_id: str
    quote: str
    opposed_order_quote: str = Field(description="Exact words in the selected work-order criterion that demand the incompatible result. Quote the obsolete value or direction itself.")
    discrepancy: str


class ReviewUpdates(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    updates: list[UpdateCoverage]
    conflicts: list[Conflict]


def inspect_updates(decide, reviewer, goal, criteria, updates):
    """Read the ordered changes before exposing the reviewer to the submitted answer."""
    packet = {"request":goal,"criteria":criteria,
              "chronological_updates":[{"source_id":k,"text":v} for k,v in updates.items()]}
    instructions = (reviewer["instructions"] + "\nIndependently derive the effective requirements before inspecting "
        "the submission. Account for EVERY listed requester update in chronological order, including updates to "
        "other subjects. State the instruction which still applies and zero-based affected criterion indices "
        "([] for unrelated, obsolete, or delegated choices). Compare each Leader criterion with those effective "
        "requirements. Flag a conflict only if enforcing an order would require an incompatible outcome. "
        "An order can be general or omit a detail while remaining compatible. A new title does not change "
        "other requirements. A generic instruction to match the current requirements already follows amendments. "
        "For each actual conflict quote the incompatible value or direction from the work order in opposed_order_quote. "
        "A value found only in an older requester message cannot conflict with a generic order. Identify the controlling source, quote it verbatim, "
        "and state the opposing requirements. If aligned return conflicts=[]. Do not assess the product or "
        "propose any author repairs at this stage.")
    audit = ReviewUpdates.model_validate(decide([{"role":"system","content":instructions},
        {"role":"user","content":canonical_json(packet)}], ReviewUpdates.model_json_schema()))
    if [row.source_id for row in audit.updates] != list(updates):
        raise ValueError("Account once for every confirmed requester update in the supplied order.")
    indices = set(range(len(criteria)))
    for row in audit.updates:
        if not row.effective_instruction.strip() or not set(row.affected_criteria).issubset(indices):
            raise ValueError("Name valid affected criteria and summarize each effective update.")
    sources = {"request":goal,**updates}
    for conflict in audit.conflicts:
        if (conflict.criterion_index not in indices or not conflict.discrepancy.strip() or not conflict.quote.strip()
                or conflict.quote not in sources.get(conflict.source_id,"")):
            raise ValueError("Ground a conflict in an actual order criterion and an exact requester passage.")
    result = audit.model_dump()
    # The source history may contain genuine contradictions which do not occur
    # in the selected order. Leave those instructions visible to the file reviewer.
    result["conflicts"] = [c for c in result["conflicts"] if c["opposed_order_quote"].strip()
                           and c["opposed_order_quote"] in criteria[c["criterion_index"]]]
    return result


def adjudicate(decide, leader, reviewer, run, order, inputs):
    sources = {"request": run["goal"], "leader_role": leader["instructions"], "reviewer_role":reviewer["instructions"],
               **requester_sources(run)}
    sources.update({f"material-{i}": f["text"] for i,f in enumerate(inputs,1) if f.get("owner") == "requester"})
    packet = {"dispute": order["pending_criterion"], "criteria": order["acceptance"],
              "sources": sources, "requester_updates_in_time_order":list(requester_sources(run))}
    # Establish the effective requirement independently before the Leader selects a remedy.
    # Earlier sources remain authoritative for obligations untouched by a later instruction.
    basis_instructions = (reviewer["instructions"] + "\nIndependently identify the one criterion in dispute "
        "and the currently binding source. Read requester updates in chronological order. Match by subject, "
        "file, edition and condition; a later instruction supersedes only the affected obligation. Recompute "
        "derived results from the original source rather than treating either the question or plan as fact. "
        "Give the zero-based criterion index and a short, exact passage that establishes the effective rule "
        "or its deciding input. For a changed requirement quote the effective replacement, excluding obsolete "
        "values where possible. Explain why the chosen source still applies. If genuinely ambiguous, "
        "return settled=false. Preserve separate, unaffected obligations within the same criterion as "
        "retained_clauses. You are selecting the basis only; product review remains pending.")
    basis = CurrentBasis.model_validate(decide([{"role":"system","content":basis_instructions},
        {"role":"user","content":canonical_json(packet)}],CurrentBasis.model_json_schema()))
    if not basis.reason.strip():
        raise ValueError("Explain how the effective source applies to the disputed criterion.")
    if not basis.settled:
        return Ruling(decision="unresolved",criterion_index=-1,source_id="",quote="",reason=basis.reason)
    if (not 0 <= basis.criterion_index < len(order["acceptance"]) or not basis.quote.strip()
            or basis.quote not in sources.get(basis.source_id,"")):
        raise ValueError("Identify the disputed criterion and quote the currently effective source exactly.")
    # Only literal subclauses may become additional criteria. The review also
    # receives the original criterion in full, so omitting a paraphrase here
    # cannot drop a surviving obligation or add one from a different order.
    original = order["acceptance"][basis.criterion_index]
    basis.retained_clauses = [part for part in basis.retained_clauses if part.strip() and part in original]
    packet.update(member=leader, independently_selected_basis=basis.model_dump())
    instructions = (leader["instructions"] + "\nAs Leader, settle which commissioning instruction governs this review. "
        "Use the latest applicable requester instruction. An answer inferred by your planner may be wrong. "
        "Select the zero-based index of the disputed criterion. For reinspect, cite an exact, relevant verbatim "
        "quote and source_id in sources, and explain the conflict. A quote may identify the source inputs or "
        "calculation rule. The reviewer will independently verify the complete requirement using the sources. "
        "Use unresolved if the supplied evidence cannot settle the applicable requirement. This ruling cannot "
        "clear a file, waive a test or authorize an edit. Adopt the independently selected source and its "
        "exact passage for that criterion, or return unresolved and explain the disagreement.")
    answer = decide([{"role":"system","content":instructions},{"role":"user","content":canonical_json(packet)}],
                    Ruling.model_json_schema())
    ruling = Ruling.model_validate(answer)
    if not ruling.reason.strip():
        raise ValueError("Give the reason for the acceptance ruling.")
    if ruling.decision == "reinspect":
        if not 0 <= ruling.criterion_index < len(order["acceptance"]):
            raise ValueError("Select the zero-based index of one disputed work-order criterion.")
        if not ruling.quote.strip() or ruling.quote not in sources.get(ruling.source_id, ""):
            raise ValueError("Quote the supplied commissioning source exactly and name its source_id.")
        if (ruling.criterion_index != basis.criterion_index or ruling.source_id != basis.source_id
                or ruling.quote.strip() != basis.quote.strip()):
            raise ValueError(f"Criterion {basis.criterion_index} is governed by {basis.source_id}: "
                             f"{basis.quote}. Cite this effective passage or identify an unresolved dispute.")
    return ReviewedRuling(**ruling.model_dump(), retained_clauses=basis.retained_clauses)
