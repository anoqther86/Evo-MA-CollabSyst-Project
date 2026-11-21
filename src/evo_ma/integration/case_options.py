"""Validate team post configuration before allocating a run ID.

Script payloads containing runtime placeholders are resolved by ScriptedAgent.
"""
import math

from evo_ma.contracts import PAYLOAD_TYPES, ROLES, canonical_json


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


def _check_scripts(scripts, root_agent):
    if not isinstance(scripts, dict) or not scripts.get(root_agent):
        raise ValueError(f"An offline team post requires --case with a nonempty scripts.{root_agent}")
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


def validate_options(mode, options, *, root_agent="coordinator"):
    if not isinstance(options, dict):
        raise ValueError("Team post options must be a JSON object")
    canonical_json(options)
    if "model_responses" in options:
        raise ValueError("model_responses is an agent-test field; offline team --case uses scripts")
    allowed = {"acceptance", "budget", "review", "web_search", "learn_memory"}
    if mode == "offline":
        allowed.add("scripts")
    if set(options) - allowed:
        raise ValueError(f"Unsupported {mode} team post options: {', '.join(sorted(set(options) - allowed))}")
    if "review" in options and type(options["review"]) is not bool:
        raise ValueError("review must be a boolean")
    if "web_search" in options and type(options["web_search"]) is not bool:
        raise ValueError("web_search must be a boolean")
    if "learn_memory" in options and type(options["learn_memory"]) is not bool:
        raise ValueError("learn_memory must be a boolean")
    acceptance = options.get("acceptance", [])
    if not isinstance(acceptance, list) or not all(isinstance(s, str) and s.strip() for s in acceptance):
        raise ValueError("acceptance must be an array of nonempty strings")
    _check_budget(options.get("budget", {}))
    if mode == "offline":
        _check_scripts(options.get("scripts"), root_agent)
        if options.get("review") and "reviewer" not in options["scripts"]:
            raise ValueError("Add a reviewer script for offline --review")
