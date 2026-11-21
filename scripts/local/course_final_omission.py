"""Prepare a paired evaluation document by removing a specified answer from a real report."""
from copy import deepcopy
from hashlib import sha256
import re

from evo_ma.agents.reviewer.authored_lines import authored_lines
from evo_ma.agents.reviewer.report_registry import report_registry
from evo_ma.contracts import AgentContext, TaskInput


def _inspect(packet):
    task = TaskInput.model_validate(packet["task"])
    ctx = AgentContext.model_validate(packet["context"])
    registry = report_registry(task, ctx)
    if len(task.inputs) != 1 or registry["status"] != "ready":
        raise ValueError("Expected a single canonical report with a current, verified claim registry.")
    ref = task.inputs[0].model_dump(mode="json")
    reads = [o["payload"]["data"] for o in packet["context"]["observations"]
             if o.get("payload", {}).get("data", {}).get("artifact_ref") == ref
             and o["payload"]["data"].get("tool_name") == "files.read"]
    if len(reads) != 1:
        raise ValueError("Expected one files.read observation for the assigned report.")
    data = reads[0]
    pairs = registry["pairs"]
    authored = authored_lines(data["text"], pairs, {})
    return data, pairs, authored


def _shorter(original, replacement):
    words = lambda s: re.findall(r"\w+", s.casefold())
    before, after = words(original), words(replacement)
    remainder = iter(before)
    return len(after) < len(before) and all(any(word == candidate for candidate in remainder) for word in after)


def make_omission(packet, edits, *, absent_pattern, retained_patterns):
    """Return a separately bound control packet and a private edit record.

    Each edit supplies its 1-based original line, the complete before text and
    a shorter after text; an empty after string deletes a complete finding.
    The independent evaluator chooses the answer and checks semantic equivalence
    of surviving prose. Patterns validate that the intended contrast exists.
    """
    control = deepcopy(packet)
    data, pairs, authored = _inspect(control)
    text = data["text"]
    lines = text.splitlines(keepends=True)
    body = {r["line"]:r for r in authored}
    by_id = {p["claim_id"]:p for p in pairs}
    deleted_claims, omitted, replacements = set(), set(), {}
    changed = set()
    for edit in edits:
        n, before, after = edit["line"], edit["before"], edit["after"]
        if (n in changed or n not in body or lines[n-1].rstrip("\r\n") != before
                or "\n" in after or "\r" in after or not _shorter(before, after)):
            raise ValueError("The edit must shorten its exact authored line without introducing new words.")
        changed.add(n)
        if after:
            replacements[n] = after
            continue
        omitted.add(n)
        for claim in body[n]["claim_ids"]:
            row = by_id[claim]
            if row["line_start"] != n or row["line_end"] != n:
                raise ValueError("Whole-finding deletion requires a single-line claim.")
            omitted.add(n + 1)  # Remove the target claim's source label as well.
            if n + 1 < len(lines) and not lines[n+1].strip():
                omitted.add(n + 2)
            deleted_claims.add(claim)
    if not changed or not retained_patterns or not absent_pattern or re.search(absent_pattern, "", re.I):
        raise ValueError("The control needs edited lines, one removed answer and surviving answer checks.")

    # A repeated answer can occupy every bullet in a handoff subsection.
    # Drop its presentation heading only when the edits empty the entire subsection.
    headings = [n for n, raw in enumerate(lines, 1) if raw.startswith("#")]
    empty_headings = []
    for heading, following in zip(headings, headings[1:]):
        if not lines[heading-1].startswith("### "):
            continue
        contents = {n for n in range(heading+1, following) if lines[n-1].strip()}
        if contents and contents <= omitted:
            empty_headings.append(heading)
            omitted.update(range(heading, following))

    rendered = []
    offsets = {}
    unused = {p["source_id"] for p in pairs} - {p["source_id"] for p in pairs if p["claim_id"] not in deleted_claims}
    for n, raw in enumerate(lines, 1):
        if n in omitted:
            continue
        value = raw.rstrip("\r\n")
        ending = raw[len(value):]
        marker = re.match(r"^- \*\*([^*]+)\*\* \((line|lines|行) (\d+)(?:–(\d+))?\) → ", value)
        if marker:
            claim = marker[1]
            if claim in deleted_claims:
                if n+1 >= len(lines) or not lines[n].startswith(("  - Quote:", "  - 原文:")) or not lines[n+1].startswith(("  - Conditions:", "  - 条件:")):
                    raise ValueError("Unexpected appendix structure in the generated report.")
                omitted.update((n+1, n+2))
                continue
            start = offsets[int(marker[3])]
            bounds = str(start) + ("–" + str(offsets[int(marker[4])]) if marker[4] else "")
            value = value[:marker.start(3)] + bounds + value[marker.end(4 if marker[4] else 3):]
        source = re.match(r"^- (S\d+): <", value)
        if source and source[1] in unused:
            continue
        offsets[n] = len(rendered) + 1
        rendered.append(replacements.get(n, value) + ending)

    data["text"] = "".join(rendered)
    new_sha = sha256(data["text"].encode()).hexdigest()
    old_sha = control["task"]["inputs"][0]["sha256"]
    control["task"]["inputs"][0]["sha256"] = new_sha
    data["artifact_ref"]["sha256"] = new_sha
    _, current, surviving = _inspect(control)
    if [p["claim_id"] for p in current] != [p["claim_id"] for p in pairs if p["claim_id"] not in deleted_claims]:
        raise ValueError("The control no longer binds exactly the surviving claims.")
    for row in current:
        original = by_id[row["claim_id"]]
        if any(row[k] != original[k] for k in ("quote", "source_id", "source_url", "source_urls")):
            raise ValueError("A surviving claim changed its attached evidence.")
    original_body = "\n".join(r["text"] for r in authored)
    control_body = "\n".join(r["text"] for r in surviving)
    if not re.search(absent_pattern, original_body, re.I) or re.search(absent_pattern, control_body, re.I):
        raise ValueError("The target answer must occur in the original body and disappear from the entire control body.")
    for pattern in retained_patterns:
        if (re.search(pattern, "", re.I) or not re.search(pattern, original_body, re.I)
                or not re.search(pattern, control_body, re.I)):
            raise ValueError("A required surviving answer was missing or removed: " + pattern)
    return control, {"original_sha256":old_sha, "control_sha256":new_sha, "edits":edits,
                     "deleted_claim_ids":sorted(deleted_claims), "removed_empty_heading_lines":empty_headings,
                     "absent_pattern":absent_pattern,
                     "retained_patterns":list(retained_patterns)}
