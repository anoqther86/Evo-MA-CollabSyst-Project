"""Locate lines an author actually contributed to a rendered research report."""
from collections import defaultdict
import hashlib
import re


_HEADING = re.compile(r"^#{1,6}(?:\s|$)")
_TASK_RECAP = re.compile(
    r"^(?:(?:the|this|our) )?(?:(?:assigned|original|current|role|research|reporting) )*"
    r"(?:task|assignment|instructions?|request|brief|requester|deliverable)\s+"
    r"(?:(?:explicitly|specifically) )?(?:asks?(?:\s|$)|calls? for\b|"
    r"requires? (?:us to |the (?:author|reviewer) to |an? (?:report|brief|summary)\b|that (?:we|the author)\b)|"
    r"instructs? (?:us|the author)\b|is to\b)|"
    r"^(?:本次|这项|原始|当前)?(?:任务|作业|简报)(?:要求|指示)(?:我们|作者)?",
    re.IGNORECASE,
)
_ANSWER_TRANSITION = re.compile(r"\b(?:our (?:answer|finding)|we (?:found|conclude)|the answer is)\b|(?:答案是|我们发现|结论是)", re.I)
_BOILERPLATE = {"This is incomplete research; unresolved requirements remain unverified.",
                "Status: COMPLETE", "Status: PARTIAL"}


def authored_lines(report_text, pairs, occurrences):
    """Return exact, one-based body lines. Claim IDs designate owned text only.

    The source register and quotations can establish what the author *could*
    have written. They must not supply a missing report answer. Handoff prose
    remains visible so a reviewer can assess it against the requested kind of
    deliverable, including whether a proposed step contains an actual answer.
    """
    digest = hashlib.sha256(report_text.encode()).hexdigest()
    envelopes = occurrences if isinstance(occurrences, dict) else {row["claim_id"]: row for row in occurrences}
    owners = defaultdict(list)
    recaps = set()
    for pair in pairs:
        if pair["report_sha256"] == digest:
            claim_id = pair["claim_id"]
            if (envelopes.get(claim_id, {}).get("material_role") == "instructions"
                    and _TASK_RECAP.match(pair["statement"].strip())
                    and not _ANSWER_TRANSITION.search(pair["statement"])):
                recaps.add(claim_id)
            for number in range(pair["line_start"], pair["line_end"] + 1):
                owners[number].append(claim_id)
    result = []
    gap_list = False
    for number, line in enumerate(report_text.splitlines(), 1):
        text = line.strip()
        if text in {"## Evidence", "## 证据"}:
            break
        if _HEADING.match(text):
            gap_list = text == "### Unresolved requirements"
            continue
        if (not text or text in _BOILERPLATE or text.startswith(("Source: ", "来源："))
                or gap_list and line.startswith("- ")):
            continue
        claim_ids = owners.get(number, [])
        # A scenario fact supplied in the prompt can itself be an answer. Only
        # exclude recognizable requests to produce a deliverable.
        if (claim_ids and all(claim_id in recaps for claim_id in claim_ids)) or (
                not claim_ids and _TASK_RECAP.match(text.removeprefix("- ").strip()) and not _ANSWER_TRANSITION.search(text)):
            continue
        result.append({"line": number, "text": line, "claim_ids": claim_ids})
    return result
