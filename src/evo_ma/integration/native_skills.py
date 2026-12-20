"""Retrieve bounded public methods and personal experience for the current work order."""
from dataclasses import dataclass
from hashlib import sha256
import os
from pathlib import Path
import re
from . import native_semantic_skills


# The tags describe operations. Actor names and classroom profiles are intentionally absent.
_CARDS = {
    "reconcile-records": (
        "ledger reconcile allocation total balance limit capacity reservation arithmetic budget quantity correction "
        "revision cancellation superseded subtraction aggregation",
        "Build a row per record or entity and apply its effective changes once. Recompute the requested "
        "totals from those rows, then check the decision at the boundary against the original rule."),
    "trace-state-changes": (
        "upstream downstream persistence persisted state history register database stored save reload records "
        "report counter cancellation withdrawal deletion restore migration",
        "Trace a real operation from the writer through storage to the reader. If the reader needs a fact "
        "that was discarded, identify the writer and the dependent output. Recheck both using real operations "
        "and an existing saved record."),
    "concurrent-use": (
        "concurrent concurrency contention simultaneous overlapping collision locking atomic transactions "
        "competing clients parallel",
        "Exercise independent clients against the same resource. Check both responses and what a fresh "
        "client observes after contention, then check that both clients can continue."),
    "source-reconciliation": (
        "evidence attribution quote citation source supersede superseded superseding correction corrigendum "
        "clause outdated uncertainty uncertain effective publication archive passage conflicting",
        "For each affected claim, locate the supporting passage, its authority and effective scope. Resolve "
        "superseded claims, and keep material uncertainty with the claim wherever it is published."),
    "isolated-editions": (
        "standalone separately publication publishing channels headline social newsletter bulletin caption "
        "title edition audience excerpt",
        "Read each separately distributed edition on its own. Check the visible attribution, numbers and "
        "qualifiers without relying on a different edition for context."),
    "targeted-reinspection": (
        "repair revise revision rework retest regression rejected disputed defect disagreement contradict "
        "contradiction acceptance correction superseded version reproducible",
        "Reproduce the specific finding on the submitted version against the requester's current criterion. "
        "Identify the file that controls the outcome and repeat the same check on the new version."),
}

_COMMON = set("""
a an the am is are be been was were of on in from by with within for to as at or and any against
can may must all not but should will would has have it its if into how this that those these use
using used task work order goal actual prior file files product deliverable output result deliver submit
produce author review confirm check verified given current signed workflow observable reassess
relevance new returned package need needed before after each own required requester team request make
create provide reader implement include ensure user instruction named real
""".split())


def _terms(text):
    terms = set()
    for word in re.findall(r"[^\W_]+", text.casefold()):
        if word.endswith("s") and len(word) > 4 and not word.endswith("ss"):
            word = word[:-1]
        if len(word) > 2 and not word.isdecimal() and word not in _COMMON:
            terms.add(word)
    return terms


@dataclass
class Advice:
    skills: dict
    memories: list
    mode: str = "lexical"

    def log_fields(self):
        return {
            "skill_mode": self.mode,
            "skill_ids": list(self.skills),
            "memory_ids": [m["lesson_id"] for m in self.memories],
            "memory_kinds": [m["kind"] for m in self.memories],
            "memory_sources": list(dict.fromkeys(m["source"] for m in self.memories)),
        }


def _versions(refs):
    return {(ref["artifact_id"], ref["version"], ref["sha256"]) for ref in refs
            if ref.get("artifact_id") and ref.get("version") and ref.get("sha256")}


def retrieve(actor_id, goal, memories, *, order=None, feedback="", inputs=(), signed_receipts=None):
    """Rank this member's signed procedures, role-specific cautions and public methods."""
    request = _terms(goal)
    if order is None:
        focus = request.copy()
    else:
        focus = _terms(" ".join([order.get("activity",""), order["goal"], *order["acceptance"], *order["outputs"]]))
    focus.update(_terms(feedback))
    candidates = []
    for key, (tags, guidance) in _CARDS.items():
        overlap = focus & _terms(tags)
        if len(overlap) >= 2:
            candidates.append((len(overlap), key, guidance))
    lexical = [key for _, key, _ in sorted(candidates, key=lambda c: (-c[0], c[1]))[:2]]
    mode = os.environ.get("EVO_SKILL_MODE", "semantic")
    if mode not in {"off", "lexical", "semantic"}:
        raise ValueError("EVO_SKILL_MODE must be off, lexical or semantic")
    keys = [] if mode == "off" else lexical
    if mode == "semantic":
        query = goal if order is None else " ".join([order.get("activity",""), order["goal"], *order["acceptance"]])
        path = os.environ.get("EVO_SKILL_MODEL_DIR") or str(Path.home()/".local/share/evocollab/models/potion-base-8M")
        semantic = native_semantic_skills.matches(query, path)
        if semantic is None:
            mode = "lexical-fallback"
        else:
            # Keep literal matches, then fill unused places with confident semantic matches.
            keys = list(dict.fromkeys([*lexical, *semantic]))[:2]
    selected = {key:_CARDS[key][1] for key in keys}

    opened = _versions(inputs)
    linked_sources = set()
    if opened and signed_receipts:
        for source in {row.get("source") for row in memories}:
            receipt = signed_receipts.get(source, {})
            if (receipt.get("status") == "SIGNED" and receipt.get("acceptance_mode") != "human_override"
                    and opened & _versions(receipt.get("files", []))):
                linked_sources.add(source)
    lessons, cautions = [], {}
    role = order.get("capability") if order else "planning"
    for index, row in enumerate(memories):
        if row.get("actor_id", actor_id) != actor_id:
            continue
        evidence = row.get("evidence", [])
        if not row.get("source") or not row.get("lesson") or not evidence:
            continue
        kind = row.get("kind", "success")  # Older groups stored signed lessons only.
        failed = kind == "failure"
        if failed and (row.get("capability") != role or row.get("actor_id") != actor_id
                       or row.get("outcome") not in {"TIMED_OUT", "REJECTED", "BLOCKED"}):
            continue
        words = _terms(row["lesson"])
        local = len(words & focus)
        topic = len(words & request)
        linked = not failed and row["source"] in linked_sources
        if not failed and not linked and local == 0 and topic < 2:
            continue
        identity = [actor_id, row["source"], row["lesson"]]
        if failed:
            identity.append(role)
        lesson_id = sha256("\0".join(identity).encode()).hexdigest()[:20]
        lesson = {"lesson_id":lesson_id, "source":row["source"], "lesson":row["lesson"][:850],
                   "kind":kind, "capability":row.get("capability"), "evidence":evidence[:2]}
        if failed:
            lesson["outcome"] = row["outcome"]
            cautions[row["lesson"]] = index, lesson
            continue
        lessons.append((linked, 3 * local + min(topic, 2), index, lesson))
    lessons.sort(key=lambda item: item[:3], reverse=True)
    # Keep the strongest signed match and the latest relevant warning together.
    history = [row for _, _, _, row in lessons[:1 if cautions else 2]]
    history.extend(row for _, row in sorted(cautions.values(), reverse=True)[:2-len(history)])
    return Advice(selected, history, mode)
