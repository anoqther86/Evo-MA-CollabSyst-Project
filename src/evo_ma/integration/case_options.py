"""Validate team post configuration before allocating a run ID.

Script payloads containing runtime placeholders are resolved by ScriptedAgent.
"""
import math
from pathlib import PureWindowsPath

from evo_ma.contracts import PAYLOAD_TYPES, ROLES, canonical_json
from evo_ma.runtime.store import safe_id


def _check_budget(budget):
    counts = {"max_steps", "max_tasks", "max_depth", "max_revisions"}
    if not isinstance(budget, dict) or set(budget) - (counts | {"timeout_s"}):
        raise ValueError("Unknown team budget field or invalid budget object")
    for name, limit in budget.items():
        valid_type = type(limit) is int or (name == "timeout_s" and type(limit) is float)
        if not valid_type or limit <= 0 or (type(limit) is float and not math.isfinite(limit)):
            raise ValueError(f"Invalid positive budget for {name}")


def _check_target(target, scripts):
    if not isinstance(target, str) or target not in scripts:
        raise ValueError("Add an offline script for every explicitly assigned or delegated role")


def _check_scripts(scripts, root_slot):
    if not isinstance(scripts, dict) or not scripts.get(root_slot):
        raise ValueError(f"An offline team post requires --case with a nonempty scripts.{root_slot}")
    if set(scripts) - set(ROLES):
        raise ValueError("Use canonical coordinator, researcher, coder, reviewer slots in scripts")
    for slot, spec in scripts.items():
        steps = spec
        if isinstance(spec, dict):
            if set(spec) - {"replies", "offer_reply"} or "replies" not in spec:
                raise ValueError(f"{slot} script object needs replies and optionally offer_reply")
            steps = spec["replies"]
            if "offer_reply" in spec:
                offers = spec["offer_reply"]
                offers = offers if isinstance(offers, list) else [offers]
                if not offers or not all(isinstance(r, dict) and r.get("kind") in ("accept", "decline")
                           and isinstance(r.get("payload"), dict) for r in offers):
                    raise ValueError(f"{slot} offer_reply must contain accept/decline actions")
        if not isinstance(steps, list) or not steps:
            raise ValueError(f"{slot} work replies must be a nonempty JSON array")
        for reply in steps:
            if (not isinstance(reply, dict) or not isinstance(reply.get("kind"), str)
                    or reply["kind"] not in PAYLOAD_TYPES or not isinstance(reply.get("payload"), dict)):
                raise ValueError(f"{slot} replies need a known kind and a payload object")
            payload = reply["payload"]
            if reply["kind"] == "delegate":
                _check_target(payload.get("target_agent"), scripts)
            if reply["kind"] == "plan":
                for field in ("items", "updates"):
                    rows = payload.get(field, [])
                    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
                        raise ValueError("Plan items and updates must contain JSON objects")
                    for row in rows:
                        if field == "items" or row.get("proposed_agent") is not None:
                            _check_target(row.get("proposed_agent"), scripts)


def _check_file(name, content):
    if (not isinstance(name, str) or not name.strip() or name.startswith(".") or name == "manifest.json"
            or PureWindowsPath(name).name != name or any(ord(c) < 32 or c in ":/" for c in name)):
        raise ValueError("A supplied file needs a plain filename")
    if not isinstance(content, str) or not content.strip() or "\x00" in content or len(content.encode("utf-8")) > 65536:
        raise ValueError("A supplied file needs nonempty UTF-8 text of at most 64 KiB")


def validate_options(mode, options, source_mode="web", *, root_agent="coordinator"):
    if not isinstance(options, dict):
        raise ValueError("Team post options must be a JSON object")
    canonical_json(options)
    if "model_responses" in options:
        raise ValueError("model_responses is an agent-test field; offline team --case uses scripts")
    allowed = {"acceptance", "budget", "review", "author", "report", "source_run_id", "materials",
               "require_reviewed_code", "code_acceptance", "on_stall", "run_entry", "code_review_only",
               "web_search", "learn_memory"}
    if mode == "offline":
        allowed.add("scripts")
    if set(options) - allowed:
        raise ValueError(f"Unsupported {mode} team post options: {', '.join(sorted(set(options) - allowed))}")
    if options.get("on_stall", "stop") not in ("ask", "stop"):
        raise ValueError("on_stall must be ask or stop")
    if "code_review_only" in options and (type(options["code_review_only"]) is not bool or not options.get("require_reviewed_code")):
        raise ValueError("Code-specific review applies to checked software releases")
    if "run_entry" in options:
        entry = options["run_entry"]
        if not isinstance(entry, str) or not options.get("require_reviewed_code") or not entry.endswith(".py"):
            raise ValueError("A checked Python release requires a relative Python entry path")
        for component in entry.split("/"):
            _check_file(component, "entry")
    if "review" in options and type(options["review"]) is not bool:
        raise ValueError("review must be a boolean")
    if "require_reviewed_code" in options and type(options["require_reviewed_code"]) is not bool:
        raise ValueError("require_reviewed_code must be a boolean")
    if options.get("require_reviewed_code") and (not options.get("review") or "author" in options or "report" in options):
        raise ValueError("A checked executable delivery needs a coordinator assignment with review enabled")
    if "code_acceptance" in options and (not options.get("require_reviewed_code")
            or not isinstance(options["code_acceptance"], list) or not options["code_acceptance"]
            or not all(isinstance(s, str) and s.strip() for s in options["code_acceptance"])):
        raise ValueError("Code acceptance requires a checked release and a nonempty list of public criteria")
    if {"materials", "report", "source_run_id"} & options.keys() and source_mode != "local_only":
        raise ValueError("Supplied assignment files require a local_only team")
    if "materials" in options:
        materials = options["materials"]
        if not isinstance(materials, dict) or not 1 <= len(materials) <= 16:
            raise ValueError("Supply between 1 and 16 named materials")
        for name, content in materials.items():
            _check_file(name, content)
    if "author" in options and options["author"] != "researcher":
        raise ValueError("Only a Researcher can be selected as the report author")
    if "report" in options:
        report = options["report"]
        if not isinstance(report, dict) or set(report) != {"name", "text"} or "author" in options:
            raise ValueError("A formal review needs one supplied report and no selected author")
        _check_file(report["name"], report["text"])
    if "source_run_id" in options:
        if "report" not in options or not isinstance(options["source_run_id"], str):
            raise ValueError("A source run must accompany a report submitted for formal review")
        safe_id(options["source_run_id"])
    if "web_search" in options and type(options["web_search"]) is not bool:
        raise ValueError("web_search must be a boolean")
    if "learn_memory" in options and type(options["learn_memory"]) is not bool:
        raise ValueError("learn_memory must be a boolean")
    acceptance = options.get("acceptance", [])
    if not isinstance(acceptance, list) or not all(isinstance(s, str) and s.strip() for s in acceptance):
        raise ValueError("acceptance must be an array of nonempty strings")
    _check_budget(options.get("budget", {}))
    if mode == "offline":
        root_slot = "reviewer" if "report" in options else options.get("author", root_agent)
        _check_scripts(options.get("scripts"), root_slot)
        if options.get("review") and "reviewer" not in options["scripts"]:
            raise ValueError("Add a reviewer script for offline --review")
