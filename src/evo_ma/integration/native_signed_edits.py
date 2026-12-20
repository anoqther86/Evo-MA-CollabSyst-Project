"""Keep previously signed products readable and route commissioned edits to their maintainer."""
import re
from pathlib import PurePosixPath
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError


class EditScope(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    filename: str
    decision: Literal["direct", "conditional", "read_only", "ambiguous"]
    maintainer: str
    requester_quote: str
    assignment_quote: str


class SignedEditScope(BaseModel):
    scopes: list[EditScope]

_EDIT = re.compile(r"\b(?:amend|update|revise|rewrite|edit|change|extend|modify|fix|repair|correct|adapt|"
                   r"replace|rename|remove|add|insert|make|implement|convert|translate|migrate|incorporate|"
                   r"publish a new (?:version|edition)|new edition|new version)\b", re.I)
_TRANSFER = re.compile(r"\b(?:reassign|assign|transfer|take(?:s)? (?:over|ownership)|hand (?:over|off)|"
                       r"new (?:owner|maintainer)|responsible for|in charge of|maintain(?:s)?|owns?)\b", re.I)


def _sentences(sources, quote):
    return [sentence for text in sources for sentence in re.split(r"(?<=[.!?])\s+|\n+", text)
            if quote and quote in sentence]


def _about_file(sentence, name, filenames):
    """When a direction names files, distinguish the work it changes from its inputs."""
    operation = _EDIT.search(sentence) or _TRANSFER.search(sentence)
    if not operation:
        return False
    action = re.split(r"\b(?:using|based on|according to|by referring to|as (?:an? )?(?:input|reference))\b",
                      sentence[operation.start():], maxsplit=1, flags=re.I)[0]
    def names(text):
        return {n for n in filenames if re.search(r"(?<!\w)" + re.escape(n) + r"(?!\w)", text, re.I)}
    if named := names(action):
        return name in named
    # A passive form may name the change target before its verb.
    mentions = names(sentence)
    return not mentions or (mentions == {name} and name in names(sentence[:operation.start()]))


def _direct(sentence):
    return not re.search(r"^\s*(?:if|unless|when|should .+? (?:fail|reveal))\b|"
                         r"\b(?:contingent|conditional(?:ly)?|only (?:after|when|if)|if (?:needed|necessary|required))\b|"
                         r"\bif\b[^.;]*(?:defect|problem|fail|expose|reveal)\w*|"
                         r"\b(?:do not|must not|should not|must never|may not|cannot|read[- ]only)\b",
                         sentence, re.I)


def validate(plan, signed, instructions, roster, resolve=None):
    if plan.question:
        return
    edits = {edit.name: edit for edit in plan.signed_edits}
    outputs = {name: order for order in plan.orders for name in order.outputs}
    if len(edits) != len(plan.signed_edits) or edits.keys() - (signed.keys() & outputs.keys()):
        raise ValueError("Declare signed_edits once per previously signed output that is actually being edited.")
    if not signed.keys() & outputs.keys():
        return
    undeclared = [n for n in outputs if n in signed and n not in edits]
    if undeclared:
        held = ", ".join(f"{n} v{signed[n]['version']} is signed and maintained by {signed[n]['owner']}" for n in undeclared)
        first_new = next((n for n in plan.deliverables if n not in signed), None)
        suggestions = ""
        if first_new:
            stem = PurePosixPath(first_new).stem
            occupied = set(outputs) | set(signed)
            aliases = []
            for n in undeclared:
                alias = f"{stem}-{PurePosixPath(n).name}"
                if alias not in occupied:
                    aliases.append(f"{n} -> {alias}")
                    occupied.add(alias)
            if aliases:
                suggestions = (" For separately commissioned NEW companion files, use distinct new paths e.g. "
                               + ", ".join(aliases) + " throughout deliverables, outputs and acceptance.")
        raise ValueError(held + ". Fix all of these collisions on this retry. Use read-only or conditional "
                         "dependencies as inputs; remove their names from outputs and deliverables. "
                         "If an actual change to a signed edition is authorized, use signed_edits and its maintainer."
                         + suggestions)
    actors = {actor["actor_id"]: actor.get("name", "") for actor in roster}
    uncertain = []
    for name in signed.keys() & outputs.keys():
        ref, order, edit = signed[name], outputs[name], edits.get(name)
        owner = ref["owner"]
        guidance = (f"{name} v{ref['version']} is signed and maintained by {owner}. For a read-only import or "
                    "a repair contingent on QA, keep this file out of initial outputs and deliverables. "
                    "Give the new product to its author and its first test to independent QA. QA may then "
                    "commission the dependency owner and include the repaired file in delivery. For a direct "
                    "change, cite the requester's instruction in signed_edits and commission its maintainer.")
        sentences = _sentences(instructions, edit.instruction)
        # A workflow prerequisite is not an instruction to rewrite the dependency at plan time.
        filenames = set(signed) | set(outputs)
        if not sentences:
            raise ValueError(guidance + " The cited direction is missing or conditional.")
        named_or_unique = len(signed) == 1 or name in edit.instruction
        clear_change = bool(named_or_unique and _EDIT.search(edit.instruction) and
                            any(_direct(sentence) and _about_file(sentence, name, filenames) for sentence in sentences))
        clear_assignment = True
        if order.actor_id != owner:
            role = (order.actor_id, actors.get(order.actor_id, ""))
            reassignment = _sentences(instructions, edit.reassignment)
            labels = "|".join(re.escape(label) for label in role if label)
            assigned = (re.search(r"(?<!\w)(?:" + labels + r")(?!\w)\s+(?:(?:is|now|will|shall|must|should|to|the|our)\s+){0,4}(?:"
                                  + _TRANSFER.pattern + "|" + _EDIT.pattern + ")", edit.reassignment, re.I)
                        or re.search(r"\b(?:assign|reassign|transfer|hand over)\b[^.;!?]*?\bto (?:the )?(?:"
                                     + labels + r")(?!\w)", edit.reassignment, re.I))
            if not reassignment:
                raise ValueError(guidance + " A new maintainer needs an express requester assignment naming "
                                 f"{order.actor_id} or {role[1]} in signed_edits.reassignment.")
            clear_assignment = bool(assigned and any(_direct(sentence) and _about_file(sentence, name, filenames)
                                                     for sentence in reassignment))
        if not (clear_change and clear_assignment):
            uncertain.append({"file":name, "historical_owner":owner, "proposed_author":order.actor_id,
                              "change_excerpt":edit.instruction, "transfer_excerpt":edit.reassignment})
    if not uncertain:
        return
    reason = ("The cited direction is missing, conditional, read-only or ambiguous for " +
              ", ".join(x["file"] for x in uncertain) + ". Preserve signed inputs by default. "
              "A new maintainer requires explicit assignment by the requester.")
    if resolve is None:
        raise ValueError(reason)
    try:
        decisions = SignedEditScope.model_validate(resolve(uncertain))
    except ValidationError:
        raise ValueError(reason) from None
    scopes = {scope.filename:scope for scope in decisions.scopes}
    if len(scopes) != len(decisions.scopes) or set(scopes) != {item["file"] for item in uncertain}:
        raise ValueError(reason)
    for subject in uncertain:
        scope = scopes[subject["file"]]
        if (scope.decision != "direct" or scope.maintainer != subject["proposed_author"]
                or not _sentences(instructions, scope.requester_quote)
                or (scope.maintainer != subject["historical_owner"] and not _sentences(instructions, scope.assignment_quote))):
            raise ValueError(reason)
