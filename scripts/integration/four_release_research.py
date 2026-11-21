"""Independently check the museum policy handoff against its exact supplied source."""
from hashlib import sha256
from html import unescape
import json
import re

from evo_ma.contracts import TaskInput
from evo_ma.integration.supplied import sources


def window_findings(text):
    labels = ("OPEN", "HOLD", "RELEASE")
    found = set()
    for label, values in zip(labels, (("0", "29"), ("30", "59"), ("60",))):
        for match in re.finditer(r"\b" + label + r"\b", text, re.I):
            stop = r"\b(?:" + "|".join(labels) + r")\b|[.;\n]"
            left = re.split(stop, text[:match.start()], flags=re.I)[-1][-115:]
            right = re.split(stop, text[match.end():], flags=re.I)[0][:115]
            if any(all(re.search(r"(?<!\d)" + v + r"(?!\d)", span) for v in values) for span in (left, right)):
                found.add(label)
                break
    return found


def checked_claims(body, source_events, original):
    lines = body.splitlines()
    for i, line in enumerate(lines[:-1]):
        entry = re.fullmatch(r"- \*\*[^*]+\*\* \((?:lines?|行) (\d+)(?:[–-](\d+))?\) → S\d+", line)
        if not entry:
            continue
        start, end = int(entry[1])-1, int(entry[2] or entry[1])-1
        if not 0 <= start <= end < len(lines)-1:
            continue
        source = lines[end+1].removeprefix("Source: ").strip()
        raw = re.match(r"\s*- (?:Quote|原文):\s*(.+)$", lines[i+1])
        if source not in source_events or not raw:
            continue
        quote = " ".join(unescape(raw[1]).split())
        claim = " ".join(lines[start:end+1])
        labels = sorted(window_findings(claim) & window_findings(quote))
        if labels and quote in original:
            yield {"labels": labels, "statement": claim, "quote": quote, "source": source,
                   "events": source_events[source]}


def research_chain(run, state, gateway, policy):
    expected = {"OPEN", "HOLD", "RELEASE"}
    raw = policy.read_bytes()
    original = " ".join(raw.decode().split())
    briefs = []
    reads = []
    group_messages = []
    for task in state["tasks"].values():
        inp = TaskInput.model_validate(task["input"])
        if inp.assigned_agent != "researcher" or task["status"] != "DONE":
            continue
        existing = {e["event_id"] for e in state["events"]
                    if e.get("scope_id") == inp.scope_id and e.get("task_id") == inp.task_id}
        bound = {}
        for receipt in sources(inp, task["observations"], task.get("supplied_assignment", inp.goal)):
            data = receipt["payload"]["data"]
            events = receipt["evidence_event_ids"]
            if ((data.get("material_ref") or {}).get("sha256") == sha256(raw).hexdigest()
                    and data.get("text", "").encode() == raw and events and set(events) <= existing):
                bound[data["url"]] = events
        findings = []
        note = task["summary"] or ""
        for ref in task["artifact_refs"]:
            if ref["media_type"] in {"text/plain", "text/markdown"}:
                for body in gateway.inspect(ref, inp.scope_id).values():
                    findings.extend({**row, "artifact": ref} for row in checked_claims(body, bound, original))
        for line in raw.decode().splitlines():
            if bound and policy.name in note and line and line in note and window_findings(line):
                url = next(iter(bound))
                findings.append({"labels": sorted(window_findings(line)), "statement": line, "quote": line,
                                 "source": url, "events": bound[url], "artifact": None})
        briefs.append({"researcher": inp.task_id, "refs": task["artifact_refs"], "sources": bound, "findings": findings})
    for task in state["tasks"].values():
        if task["input"]["assigned_agent"] != "coder":
            continue
        for brief in briefs:
            for ref in brief["refs"]:
                for obs in task["observations"]:
                    data = obs["payload"].get("data", {})
                    if (data.get("tool_name") == "files.read" and obs["payload"].get("ok")
                            and data.get("artifact_ref") == ref and data.get("sha256") == ref["sha256"]
                            and sha256(data.get("text", "").encode()).hexdigest() == ref["sha256"]
                            and obs["evidence_event_ids"]):
                        reads.append({"coder": task["input"]["task_id"], "researcher": brief["researcher"],
                                      "ref": ref, "events": obs["evidence_event_ids"]})
    for n, msg in enumerate(run["messages"]):
        if msg["slot"] != "researcher":
            continue
        try:
            action = json.loads(msg["content"])
        except ValueError:
            continue
        if not isinstance(action, dict) or action.get("kind") != "submit":
            continue
        note = action.get("payload", {}).get("summary", "")
        if window_findings(note) == expected and any(m["slot"] == "coder" for m in run["messages"][n+1:]):
            group_messages.append({"message": msg["source_message_id"], "text": note})
    return {"briefs": briefs, "coder_read_research_reports": reads, "prior_group_policy_messages": group_messages,
            "all_windows_grounded": any({label for f in b["findings"] for label in f["labels"]} == expected
                                        for b in briefs),
            "concrete_handoff_available": bool(reads or group_messages)}
