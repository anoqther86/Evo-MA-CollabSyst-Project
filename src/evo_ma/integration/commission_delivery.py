"""Reconcile the Leader's concrete return instructions before offering any work."""
import re

from .customer_products import declarations
from .material_assessment import _CLEARANCE, _FINAL_RULING
from .output_receipts import _NAME, _output_names, _permits_reuse, positive_file_instructions
from .requirement_sheet import denied_tools, for_scope
from .shared_acceptance import required_for_run
from .standalone_units import separate_channels
from .work_orders import grantable


_DELIVER = re.compile(r"^\s*(?:deliver(?:able)?|output(?: file)?|submit|export|write|save|attach)\s*[:\s]\s*"
                      r"(?:(?:the |an? )?(?:file|findings|report|document|it)\s+)?(?:(?:as|to)\s+)?[`'\"“‘]?", re.I)
_DESTINATION = re.compile(r"\b(?:write|save|export|store|record|deliver|create|submit)\s+"
                          r"(?:(?!\b(?:read|using|from|inspect|based on)\b).){0,110}?"
                          r"\b(?:as|to|into|named|called)\s+[`'\"“‘]?", re.I)
_REPLY = re.compile(r"\b(?:in (?:your|the|this|a) (?:reply|response|message|chat)|"
                    r"inline(?=[.,;!]|\s*$))\b", re.I)
_REPLY_ONLY = re.compile(r"\b(?:only (?:in|as) (?:your |the |this |a )?(?:reply|response|message|chat)|"
                         r"(?:reply|response|inline|chat) only|no (?:new )?(?:files?|attachments?)|"
                         r"(?:do not|must not|never) (?:create|write|export|attach) (?:any |a |an? )?(?:files?|attachments?))\b", re.I)
_FILE_TOOLS = {"files.write", "artifacts.export"}
_COMPOSE = re.compile(r"\b(?:author|assemble|compose|create|draft|edit|prepare|produce|revise|rewrite|write)\b", re.I)
_INVESTIGATE = re.compile(r"(?:^|[.;:]\s*|\b(?:and|then)\s+)(?:please\s+)?"
                          r"(?:conduct research|investigate|research|search for|find evidence|"
                          r"gather evidence|verify claims|fact[- ]check)\b(?!\.)", re.I)
_PACKAGING = re.compile(r"\b(?:copy|transcribe|package|record|quote|summarize|include|reproduce)\s+"
                        r"(?:the |a )?(?:previously |already )?(?:recorded|issued|existing|previous|signed)\s+"
                        r"(?:independent |per-file )?(?:judg[e]?ments?|decisions?|verdicts?|clearance)\b", re.I)


def _destinations(text):
    names = set()
    for line in positive_file_instructions(text).splitlines():
        for expression in (_DELIVER, _DESTINATION):
            for start in expression.finditer(line):
                if filename := _NAME.match(line, start.end()):
                    names.add(filename.group())
    return names


def _entries(state, parent, kind, payload):
    if kind == "delegate":
        yield payload, payload["target_agent"], payload
        return
    for row in payload["items"]:
        yield row, row["proposed_agent"], row
    for row in payload.get("updates", []):
        if row["task_id"] not in parent["children"]:
            continue
        child = state["tasks"][row["task_id"]]
        effective = {**child["input"], "work_order":child.get("work_order"),
                     **{k:v for k,v in row.items() if v is not None}}
        if row.get("proposed_agent") not in {None, child["input"]["assigned_agent"]} and row.get("work_order") is None:
            effective["work_order"] = None
        yield row, row.get("proposed_agent") or child["input"]["assigned_agent"], effective


def _inline_criteria(effective, names, others, manifest, requester):
    """Only discard a conflicting internal packaging label when no consumer needs those bytes."""
    if not (manifest and (effective.get("work_order") or {}).get("capability") == "assess"
            and _REPLY.search(effective["goal"]) and not _destinations(effective["goal"])):
        return None
    needed = [requester, *(part for p in manifest for part in [p["filename"], *p["sources"]])]
    for other in others:
        if other is not effective:
            needed.extend([other["goal"], *other["acceptance"]])
    if any(name in line for line in needed for name in names):
        return None
    criteria = []
    for line in effective["acceptance"]:
        label = re.fullmatch(r"\s*Deliver:\s*[`\"]?(" + _NAME.pattern + r")[`\"]?\s*(?:\(([^()]*)\))?\s*", line, re.I)
        if label and label[1] in names:
            criteria.append("Return " + (label[2] or "the assessment") + " in the reply.")
        elif _TANGIBLE_CLAUSE.search(line) or any(n in line for n in names):
            return None
        else:
            criteria.append(line)
    return criteria


_TANGIBLE_CLAUSE = re.compile(r"\b(?:export|artifact|attachment|downloadable|file)\b", re.I)


def _bind_use_checks(state, parent, kind, payload, manifest):
    root = state.get("tasks", {}).get(state.get("root_task_id"), {}).get("input", {})
    if root.get("scope_id") != parent["input"]["scope_id"]:
        return
    request = " ".join([root.get("goal", ""), *root.get("acceptance", [])])
    shared = required_for_run(state) if root.get("goal") else None
    for row, role, effective in _entries(state, parent, kind, payload):
        capability = (effective.get("work_order") or {}).get("capability", "primary")
        criteria = effective.get("acceptance", [])
        instructions = " ".join([effective["goal"], *criteria])
        matching = [p for p in manifest if p["filename"].casefold() in instructions.casefold()
                    or p["requested_item"].casefold() in instructions.casefold()]
        checking = role == "reviewer" and capability != "author" and (
            _CLEARANCE.search(instructions) or _FINAL_RULING.search(instructions)
            or capability != "assess" and matching)
        products = (matching or manifest) if checking else [p for p in matching if p["owner"] == role]
        if not checking and not products:
            continue
        checks = [f"Intended use of {p['requested_item']}: {p['use_check']}" for p in products if p.get("use_check")]
        if shared and (checking or role == "coder"):
            outcome = ("both simultaneous independent changes persist and are visible to each client"
                       if shared == "independent_updates" else
                       "one claimant succeeds and the other gets a clear conflict, with one consistent shared result")
            checks.append(f"Through the normal public operation, two independent clients act at the same time; "
                          f"{outcome}. Both clients can then continue using the system.")
        if separate_channels(request + " " + instructions):
            checks.append("Read each independently circulated headline or short item in isolation. "
                          "Its own attribution, numbers and stated uncertainty must agree with the supporting evidence.")
        additions = [check for check in dict.fromkeys(checks) if check not in criteria]
        if additions:
            row["acceptance"] = [*criteria, *additions]


def align_work_orders(engine, parent, kind, payload):
    state, scope = engine.state, parent["input"]["scope_id"]
    if (parent["input"]["assigned_agent"] != "coordinator" or scope != state["scenario"]["scope_id"]
            or not scope.startswith("group:") or state["scenario"].get("private_agent")):
        return None
    manifest = payload.get("customer_products") or declarations(state, parent)
    restricted = set(denied_tools(for_scope(state, scope)))
    changes = []
    entries = list(_entries(state, parent, kind, payload))
    for row, role, effective in entries:
        goal, criteria = effective["goal"], effective["acceptance"]
        order = effective.get("work_order") or {}
        text = "\n".join([goal, *criteria])
        names = _destinations(text)
        # An owner's work may already have all its tools yet still need the author's
        # execution method. Bind only an actual composition with its named inputs.
        # A primary research order can legitimately commission a report of new findings.
        composed_names = _output_names(positive_file_instructions(goal), _COMPOSE)
        authored = {p["filename"] for p in manifest if p["owner"] == role
                    and p["filename"].lower().endswith((".md",".txt",".rst",".html",".htm"))
                    and p["filename"] in composed_names
                    and any(src.casefold() in text.casefold() for src in p.get("sources", []))
                    and not _INVESTIGATE.search(goal) and not _permits_reuse(p["filename"], text)}
        # Coder may own executable and documentation on the same implementation order.
        # Leave native software production with that actor.
        if role not in {"researcher", "coordinator"}:
            authored = set()
        names.update(authored)
        named_products = {p["filename"] for p in manifest if p["owner"] == role and p["filename"] in names}
        names = {n for n in names if n in named_products or not _permits_reuse(n, text)}
        if not names:
            continue
        # Don't turn an instruction to judge the given file into an instruction to author it.
        available = {state.get("artifacts", {}).get(f"{ref['artifact_id']}:{ref['version']}", {}).get("filename")
                     for ref in effective.get("input_refs", effective.get("inputs", []))}
        if names <= available and not re.search(r"\b(?:create|write|save|revise|edit|modify)\b", text, re.I):
            continue
        label = ", ".join(sorted(names))
        capability = order.get("capability", "primary")
        inline = _inline_criteria(effective, names, [e for _,_,e in entries], manifest,
                                  "\n".join([parent["input"].get("goal", ""), *parent["input"].get("acceptance", [])]))
        if inline is not None:
            changes.append((row, {"acceptance":inline}, role, [], "reply"))
            continue
        new_judgment = _PACKAGING.sub("", text)
        if role == "reviewer" and (_CLEARANCE.search(new_judgment) or _FINAL_RULING.search(new_judgment)):
            # Preserve independent judgment. The planner can assign packaging to another member.
            return (f"Reviewer cannot author {label} while issuing independent clearance on this order. "
                    "Ask for the per-file verdict in the reply. Commission a separate author to package "
                    "the recorded decisions if that file is required. Keep its filename and dependencies.")
        if _REPLY_ONLY.search(text):
            return (f"The order for {role} requires both a reply-only result and {label}. Align its goal and criteria: "
                    "keep a required file with an authorized author, or pass internal advice to dependent work "
                    "in the reply and remove the incidental file requirement.")
        catalog = set(engine.tools.catalog(role)) - restricted
        additions = _FILE_TOOLS - catalog - set(order.get("extra_tools", []))
        revised = {}
        if additions or capability == "assess" or role == "reviewer" or authored and capability != "author":
            member = next((a for a in state["scenario"]["actors"] if a["slot"] == role), None)
            if not member:
                continue  # Normal membership and share approval checks own this case.
            allowed = grantable(engine.tools, member, state["team_options"].get("source_mode", "web"), restricted)
            if _FILE_TOOLS & restricted or additions - set(allowed):
                return (f"{role} cannot create and export {label} with its allowed tools. Assign an authorized "
                        "author or obtain an explicit change to the requirement. Do not accept a reply as that file.")
            revised["work_order"] = {"capability":"author",
                                     "extra_tools":[*order.get("extra_tools", []), *sorted(additions)]}
        if _REPLY.search(text):
            # The file carries the findings; the reply returns its exact version to the dependent role.
            def file_mode(sentence):
                return _REPLY.sub("in the commissioned file", sentence)
            revised["goal"] = file_mode(goal) + f" Submit the exported file reference for {label}."
            revised["acceptance"] = [file_mode(c) for c in criteria]
        revised = {k:v for k,v in revised.items() if effective.get(k) != v}
        if revised:
            changes.append((row, revised, role, sorted(names), "file"))
    for row, revised, role, names, mode in changes:
        row.update(revised)
        engine._event("work_order_delivery_aligned", parent["input"]["task_id"], scope,
                      assignee=role, filenames=names, work_order=row.get("work_order"), return_mode=mode)
    _bind_use_checks(state, parent, kind, payload, manifest)
    return None
