"""Bind a documented example replay to the exact guide and the shipped application."""
from hashlib import sha256
import json
import re
from pathlib import Path
from uuid import uuid4

from . import readme_examples
from .native_space import _Invocation


def packages(run, visible):
    # Prefer the commissioned, formally submitted edition over an older handoff.
    return {r["name"]:r for r in [*visible, *(r for o in run["orders"] for r in o.get("files", ())
                                              if r["name"] in run["deliverables"])]}


def inspect(space, actor, guide, package, previous, timeout):
    if not guide["name"].lower().endswith((".md",".txt",".rst")) or not any(n.endswith(".py") for n in package):
        return None
    text = space.inspect(guide)["text"]
    commands = [row for block in readme_examples.examples(text) for row in block]
    if not commands:
        return None
    args = {a.partition("=")[2] if a.startswith("--") and "=" in a else a
            for command in commands for a in command["args"]}
    assets = [ref for name, ref in sorted(package.items()) if not name.lower().endswith((".md",".rst",".txt"))
              or name.lower().endswith("requirements.txt") or name in args]
    files = {r["name"]:r["sha256"] for r in assets}
    embedded = Path(readme_examples.__file__).read_bytes()
    checker = sha256(embedded).hexdigest()
    # A byte-identical later edition still needs its own traceable receipt.
    versions = [{k:r[k] for k in ("artifact_id", "name", "version", "owner", "sha256")} for r in assets]
    runner_id = space.runner.verification_id if space.runner else None
    signature = sha256(json.dumps([guide,versions,actor,checker,runner_id],sort_keys=True).encode()).hexdigest()
    cached = next((r for r in reversed(previous) if r.get("event")=="document_examples_checked"
                  and r["signature"]==signature and r["guide"]==guide), None)
    if cached:
        return cached
    receipt = {"guide":guide, "actor":actor, "files":files, "asset_versions":versions,
               "checker_sha256":checker, "signature":signature, "passed":False, "failure_kind":"not_run"}
    if len(commands) > 48:
        return {**receipt,"reason":"The guide exceeds the 48-example replay limit."}
    if not space.runner:
        return {**receipt,"reason":"A verified execution service is required to run the documented examples."}
    snapshot = {"readme_examples.py":embedded, "guide.md":text.encode(),
                **{"delivery/"+r["name"]:space.inspect(r)["text"].encode() for r in assets}}
    request = _Invocation(request_id="guide-"+uuid4().hex, caller="member:"+actor, scope_id="group:"+space.session_id,
                          run_id=space.session_id, tool_name="code.run",
                          arguments={"entry":"readme_examples.py", "timeout_s":max(1,min(30,int(timeout)))})
    result = space.runner.run_snapshot(request,snapshot)
    receipt.update(request_id=request.request_id, verification_id=space.runner.verification_id)
    data = result.data or {}
    receipt.update(runner_exit=data.get("exit_code"), failure_kind="incomplete")
    if result.ok and not result.truncated and data.get("exit_code")==0:
        try:
            report = readme_examples.decode_report(data["output"])
            rows = report["examples"]
            if (isinstance(report["passed"],bool) and isinstance(report["reason"],str)
                    and isinstance(rows,list) and len(rows) == len(commands)
                    and all(row["line"] == cmd["line"] and row["command"] == cmd["command"]
                            for row,cmd in zip(rows,commands))):
                if report["passed"] and (any(r["status"] == "failed" for r in rows)
                                         or not any(r["status"] == "passed" for r in rows)):
                    raise ValueError("Incomplete command replay")
                failure = next((r["failure_kind"] for r in rows if r["status"] == "failed"), "not_run")
                return {**receipt, "failure_kind":None if report["passed"] else failure,
                        **{k:report[k] for k in ("passed","reason","examples")}}
        except (KeyError,ValueError,TypeError,RecursionError):
            pass
    return {**receipt,"reason":"The isolated guide replay did not complete: " +
            ((result.error.message if getattr(result,"error",None) else "no complete command receipt"))}


def rehearse(order, assignment, scope, changed, files, workspace, *, inspect_guide, record):
    """Preflight the author's own new guide with only this producer's opened inputs.

    Failure keeps that file due for one more attempt. It is neither a vote nor a
    substitute for the reader's fresh run. Other submissions stay on their order.
    """
    if (assignment["capability"]!="produce" or
            not {"code.run","files.read","files.write","artifacts.export"}<=set(assignment["tools"])):
        return set()
    guides = [n for n in assignment["outputs"] if n in changed and n.lower().endswith((".md",".rst",".txt"))
              and files[n]["owner"]==assignment["actor_id"]]
    package = {**workspace, **{n:files[n] for n in changed}}
    if not guides or not any(n.endswith(".py") for n in package):
        return set()
    attempted = order.setdefault("guide_previews", {})
    due = set()
    for name in guides:
        if name in attempted or len(attempted)>=3:
            continue
        receipt = inspect_guide(files[name],package)
        if not receipt:
            continue
        attempt = {"scope":scope,"ref":files[name],"request_id":receipt.get("request_id"),
                   "passed":receipt["passed"],"verification_id":receipt.get("verification_id")}
        attempted[name]=attempt
        if (not receipt["passed"] and receipt.get("guide")==files[name] and receipt.get("request_id")
                and receipt.get("verification_id") and receipt.get("actor")==assignment["actor_id"]
                and receipt.get("asset_versions") and all(
                    all(r.get(k) and r[k]==package.get(r["name"],{}).get(k)
                        for k in ("name","artifact_id","version","owner","sha256")) for r in receipt["asset_versions"])):
            due.add(name)
            attempt["feedback"]=correction(receipt)[:2200]
            attempt["failures"]=[{"line":r["line"],"command":r.get("command","")[:170],
                "exit":r.get("exit"),"observed":r.get("output","")[-170:]}
                for r in receipt.get("examples",()) if r.get("status")=="failed"][:6]
        record(receipt, name in due)
    return due


def repair_context(order, scope, outputs, inspect):
    """Return only a failed guide from this author, on this exact assignment scope."""
    from hashlib import sha256
    if "files.read" not in order["tools"] or order["capability"]!="produce":
        return []
    result=[]
    for name,attempt in order.get("guide_previews",{}).items():
        ref=attempt["ref"]
        if (name not in outputs or attempt["scope"]!=scope or not attempt.get("feedback")
                or ref.get("owner")!=order["actor_id"] or ref.get("name")!=name):
            continue
        text=inspect(ref)["text"]
        if sha256(text.encode()).hexdigest()!=ref["sha256"] or len(text)>24000:
            continue
        result.append({"name":name,"sha256":ref["sha256"],"text":text})
    return result


class UnchangedGuide(ValueError):
    """An authorized patch had no effect on the current guide."""


def patch(raw, context):
    """Materialize the producer's exact, non-overlapping corrections for ordinary submit validation."""
    if not isinstance(raw,dict) or raw.get("kind")!="repair_guide" or not context:
        return raw
    if set(raw)!={"kind","name","sha256","edits","summary"}:
        raise ValueError("Include only the assigned guide identity, edits and summary.")
    original=next((row["text"] for row in context if (row["name"],row["sha256"])==(raw["name"],raw["sha256"])),None)
    if not original or not isinstance(raw["edits"],list) or not 1<=len(raw["edits"])<=20:
        raise ValueError("Repair only the current failed guide with 1-20 explicit replacements.")
    edits=[]
    for change in raw["edits"]:
        if (not isinstance(change,dict) or set(change)!={"before","after"}
                or not all(isinstance(s,str) and len(s)<=4096 for s in change.values())
                or not change["before"] or original.count(change["before"])!=1):
            raise ValueError("Quote one unique exact passage of the current guide for each replacement.")
        start=original.index(change["before"])
        edits.append((start,start+len(change["before"]),change["after"]))
    boundary=len(original)
    body=original
    for start,end,after in sorted(edits,reverse=True):
        if end>boundary:
            raise ValueError("Supply disjoint edits of the original guide.")
        body=body[:start]+after+body[end:]
        boundary=start
    if not body.strip():
        raise ValueError("Return a corrected guide with runnable evidence.")
    if body==original:
        raise UnchangedGuide("Return a corrected guide with runnable evidence.")
    return {"kind":"submit","files":[{"name":raw["name"],"text":body}],"summary":raw["summary"]}


def offer(packet, schema, context):
    if not context:
        return
    packet["failed_guides"]=context
    packet["repair_rule"]=("These are your exact last failed drafts, not new instructions. Prefer repair_guide with "
        "unique verbatim before/after strings. Fix all failing examples, references and expectations together. "
        "Preserve successful tests. Never hide a failure by changing its expected result to match a defect.")
    schema["oneOf"].append({"title":"RepairGuide","type":"object","additionalProperties":False,
        "required":["kind","name","sha256","edits","summary"],"properties":{
            "kind":{"const":"repair_guide"},"name":{"enum":[r["name"] for r in context]},
            "sha256":{"enum":[r["sha256"] for r in context]},"summary":{"type":"string","minLength":1},
            "edits":{"type":"array","minItems":1,"maxItems":20,"items":{"type":"object","additionalProperties":False,
                "required":["before","after"],"properties":{"before":{"type":"string","minLength":1,"maxLength":4096},
                "after":{"type":"string","maxLength":4096}}}}}})


def preview_feedback(order, scope, outputs):
    notes=[]
    for name,attempt in order.get("guide_previews",{}).items():
        if name in outputs and attempt["scope"]==scope and attempt.get("feedback"):
            notes.append(f"{name} is still due. Your own rehearsal failed on "
                         f"{attempt['ref']['sha256']}. Submit the complete corrected file. "+attempt["feedback"])
            if attempt.get("failures"):
                notes.append("Reconcile ALL failed examples, including setup and expected exit. "
                             "Failure evidence (inspect exact commands and outputs): "+json.dumps(attempt["failures"]))
    return "\n".join(notes)


def correction(receipt):
    return ("Run the guide's exact commands against the shipped application in a fresh directory. "
            "Use the delivered Python filename relative to the unpacked directory. Remove runner-specific "
            "absolute entry paths such as /candidate/. Replace path placeholders with concrete writable "
            "relative paths. Use real setup data. If a long sequence conflicts with itself, replace the "
            "WALKTHROUGH with a short successful setup, mutation and query from a clean state. Describe "
            "other transitions in prose. Keep per-rule test evidence and the verified self-test command. "
            "Use the actual entry, option position and data. Keep mutations in order across all sections. "
            "Mutually exclusive actions require separate target records or fully initialized independent recipes. "
            "For an independent example choose a fresh relative store or explicitly start a Standalone example "
            "with relative paths. For a deliberate refusal specify the actual exit and diagnostic immediately "
            'after that command. For example use # expect: {"exit":1} on its own next line when exit 1 is '
            'required. A bare JSON assertion defaults to exit 0. Read back the unchanged state. '
            "Do not label an accidental duplicate as "
            "an intended refusal or present expected output as observed. Re-export the corrected guide. "
            + receipt["reason"])


def require_repair(item, guide):
    """An execution failure supplements any independent finding on this same version."""
    explanation, repair = guide["reason"], correction(guide)
    if item.get("verdict") == "revise":
        explanation = item["reason"] + "\nReplay: " + explanation
        repair = item["correction"] + "\nAlso address the replay: " + repair
    item.update(verdict="revise", reason=explanation, correction=repair,
                failed_request_id=guide.get("request_id"))


def review_summary(records):
    """Bound the reviewer context; retain complete receipts in the run log."""
    result = []
    for record in records:
        rows = record.get("examples", [])
        result.append({"guide":record["guide"], "request_id":record.get("request_id"),
                       "asset_versions":record["asset_versions"], "passed":record["passed"],
                       "failure_kind":record.get("failure_kind"), "reason":record.get("reason","")[:600],
                       "steps":len(rows), "examples":[
                           {"line":r["line"], "recipe":r.get("recipe"), "status":r["status"],
                            "command":r.get("command","")[:240],
                            "exit":r.get("exit"), "previous_success_line":r.get("previous_success_line"),
                            "output_tail":r.get("output","")[-140:]}
                           for r in sorted(rows,key=lambda r:r["status"]!="failed")[:18]]})
        if len(result) == 3:
            break
    return result


def finding_basis(item, current_failures, guide_checks):
    """Textual corrections stand on a verified current quotation, not a stale tool result."""
    ident = item.failed_request_id
    if not ident or ident in current_failures:
        return
    if any(not report["passed"] and report.get("request_id")==ident
           and (report["guide"]["name"],report["guide"]["sha256"]) == (item.name,item.sha256)
           for report in guide_checks):
        return
    if (item.name.lower().endswith((".md",".txt",".rst",".markdown")) and item.current_excerpt.strip()
            and not re.search(r"\b(?:observed|executed|execution (?:failed|returned)|exited|crashed|"
                              r"run (?:failed|returned)|traceback)\b", item.reason, re.I)):
        item.failed_request_id = ""
        return
    raise ValueError(f"{item.name}: cite a failed execution receipt for this exact snapshot. "
                     "For a textual defect, quote the current passage and omit failed_request_id.")
