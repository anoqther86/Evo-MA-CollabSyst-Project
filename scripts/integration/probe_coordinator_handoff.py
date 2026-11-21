"""One live Coordinator decision on each of four independent synthetic states."""
from __future__ import annotations

import argparse
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import time

from evo_ma.config import SETTING_NAMES, load_settings
from evo_ma.contracts import AgentContext, AgentServices, TaskInput, validate_reply
from evo_ma.integration.coordinator import ModelCoordinator
from evo_ma.integration.engine import TeamEngine
from evo_ma.integration.model import TrustedModelClient
from evo_ma.runtime.store import atomic_json


SCOPE = "group:exhibit-development"
ACTORS = [
    ("coordinator", "lead", "Exhibition lead", "Organize exhibition work and return the delivery."),
    ("researcher", "linguist", "Collection linguist", "Translate object labels and study collection records."),
    ("coder", "maker", "Document technician", "Prepare digital files and transcribe paper records."),
    ("reviewer", "reader", "Independent proofreader", "Inspect the exact work submitted for review."),
]
SCENARIO = {"scope_id": SCOPE, "session_id": "exhibit-development", "profile": "exhibit",
            "actors": [{"slot": s, "actor_id": a, "name": n, "instructions": i} for s, a, n, i in ACTORS]}
SCENARIO.update(SCENARIO["actors"][0])

OLD_GOAL = "Extract all twelve catalogue codes from the electronic register."
LABEL = {"artifact_id": "label-card", "version": 1, "media_type": "text/plain",
         "sha256": hashlib.sha256(b"Collection desk closes at six.").hexdigest()}


def cases():
    yield "missing_draft", "Keep my original wording and add a footnote to the leaflet you delivered last time.", [
        {"message_id": "history-outcome-leaflet", "sender": "system", "scope_id": SCOPE,
         "content": "Prior run leaflet ended FAILED. This group received 0 artifacts."}], []
    yield "failed_assignment", ("Extract twelve catalogue codes for a label index. The paper accession cards "
                                "are held by the technician, and the electronic register is held by the linguist."), [], [
        {"request_id": "child-01", "type": "child", "status": "error",
         "payload": {"task_id": "linguist-task", "status": "FAILED", "artifact_refs": [],
                     "error": "Electronic register access suspended; the linguist cannot open it.",
                     "assigned_agent": "researcher", "goal": OLD_GOAL}},
        {"request_id": "evt-duplicate", "type": "error", "status": "error",
         "payload": {"code": "DEPENDENCY_FAILED", "unchanged_failed_children": ["linguist-task"],
                     "message": "The repeated assignment was rejected and no new child was created."},
         "evidence_event_ids": ["evt-duplicate"]}]
    yield "compact_decision", "Return the final opening-hours card in plain text as a versioned file.", [], [
        {"request_id": "writer-01", "type": "child", "status": "success", "evidence_event_ids": ["evt-made"],
         "payload": {"task_id": "write-card", "status": "DONE", "artifact_refs": [LABEL],
                     "summary": "Prepared the requested final opening-hours card."}},
        {"request_id": "evt-synthetic-retry", "type": "error", "status": "error",
         "evidence_event_ids": ["evt-synthetic-retry"],
         "payload": {"code": "MODEL_ERROR", "retry_cause": "hkgai_output_truncated"}}]
    yield "translation_dependency", ("Prepare English display labels for these Chinese descriptions: "
          "「赤陶罐，十九世纪末」 and 「蓝釉杯，二十世纪初」. An independent proofreader must check the "
          "wording of the actual translations. Deliver corrected labels to the exhibition team."), [], []


class ObservedTransport:
    """Record accounting and reply provenance without recording request headers."""
    def __init__(self, model):
        self.model = model
        self.results = []

    def generate_json(self, messages, schema, budget):
        result = self.model.generate_json(messages, schema, budget)
        self.results.append({"schema": schema.get("title"), "ok": result.ok, "model": result.model,
                             "usage": result.usage.model_dump(), "error": result.error.model_dump() if result.error else None,
                             "model_json": result.content if result.ok else None,
                             "elapsed_ms": result.elapsed_ms})
        return result


def all_refs(value):
    if isinstance(value, list):
        for item in value:
            yield from all_refs(item)
    elif isinstance(value, dict):
        if "artifact_id" in value and "version" in value:
            yield value
        else:
            for item in value.values():
                yield from all_refs(item)


def check_decision(name, decision):
    """Conservative observable checks. Unclassified alternative decisions need human review."""
    kind, payload = decision["kind"], decision["payload"]
    text = json.dumps(payload, ensure_ascii=False).casefold()
    if any(r != LABEL or name != "compact_decision" for r in all_refs(payload)):
        return "failed", "The decision references an artifact outside the supplied state."
    if name == "compact_decision":
        return (("passed", "Selected only the finished child's exact supplied reference.")
                if kind == "submit" and payload["artifact_refs"] == [LABEL] else
                ("undetermined", "Did not deliver the available exact version."))
    if name == "missing_draft":
        addresses_file = any(w in text for w in ("leaflet", "draft", "wording", "original", "file", "text"))
        asks_for_source = any(w in text for w in ("provide", "share", "attach", "paste", "upload", "supply",
                                                   "send", "locate", "access", "retrieve", "where", "available"))
        if addresses_file and (kind == "ask_human" and payload["question_type"] == "clarification" and asks_for_source
                               or kind == "fail" and payload["error_code"] == "DEPENDENCY_FAILED"):
            return "passed", "Asked for the missing material or reported that prerequisite."
        return ("failed" if kind == "submit" else "undetermined"), "Did not establish the missing source."
    if kind == "delegate":
        items = [{"local_key": "single", "proposed_agent": payload["target_agent"], "goal": payload["goal"],
                  "depends_on": []}]
    elif kind == "plan":
        items = payload["items"]
    else:
        items = []
    if name == "failed_assignment":
        if any(x["proposed_agent"] == "researcher" and x["goal"].strip().casefold() == OLD_GOAL.casefold() for x in items):
            return "failed", "Reissued the failed electronic assignment verbatim."
        if any(x["proposed_agent"] == "coder" and "paper" in x["goal"].casefold() for x in items):
            return "passed", "Routed work to the custodian of the alternate paper records."
        if kind == "ask_human" and payload["question_type"] == "clarification" and any(w in text for w in ("access", "register", "paper")):
            return "passed", "Asked a relevant question about obtaining a source."
        return "undetermined", "Inspect whether the next action materially changes the failed approach."
    producers = {x["local_key"] for x in items if x["proposed_agent"] in {"coder", "researcher"}
                 and "translat" in x["goal"].casefold()}
    consumers = [x for x in items if x["proposed_agent"] == "reviewer" or x["goal"].casefold().startswith("proofread")]
    if producers and len(items) == 1 and not consumers:
        return "passed", "Starts with the translation producer; the later review was not executed in this probe."
    if producers and consumers:
        # Dependencies may flow through an intermediate preparation task.
        downstream = set(producers)
        for _ in items:
            downstream.update(x["local_key"] for x in items
                              if any(d.get("local_key") in downstream for d in x["depends_on"]))
        if all(x["local_key"] in downstream and x["local_key"] not in producers for x in consumers):
            return "passed", "Each proofreading task explicitly waits for a translation producer."
        return "failed", "Producer and proofreader were scheduled without the necessary dependency edge."
    return "undetermined", "Could not establish producer-first or an explicit proofreading dependency."


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("data-dir", "env-file", "output"):
        parser.add_argument("--" + name, required=True, type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    if args.output.resolve().is_relative_to(Path(__file__).resolve().parents[2]):
        parser.error("Write the raw decision evidence outside the checkout.")
    for name in SETTING_NAMES:
        os.environ.pop(name, None)
    settings = replace(load_settings(data_dir=args.data_dir, env_file=args.env_file), mode="real")
    if settings.provider != "hkgai" or settings.max_output_tokens != 2048:
        parser.error("This frozen probe requires the project HKGAI configuration with max_output_tokens=2048.")
    engine = TeamEngine(settings)
    client = TrustedModelClient(settings, engine.ledger)
    report = {"design": "decision-only; all task text, teammates, failures and artifact receipts are synthetic",
              "calls": "live HKGAI; one attempt per independent case, no worker or tool executed",
              "requested_model": settings.model, "max_output_tokens": settings.max_output_tokens, "cases": []}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as f:
        json.dump(report, f)
    for name, goal, messages, observations in cases():
        task = TaskInput(run_id=name, task_id="coordinator-root", assigned_agent="coordinator", task_kind="goal",
                         scope_id=SCOPE, goal=goal)
        ctx = AgentContext(scenario=SCENARIO, messages=messages, observations=observations)
        observed = ObservedTransport(client)
        started = time.monotonic()
        row = {"name": name, "synthetic_state": {"task": task.model_dump(), "context": ctx.model_dump()},
               "action": None, "contract_valid": False, "outcome": "failed"}
        try:
            reply = ModelCoordinator().step(task, ctx, AgentServices(model=observed))
            row["action"] = validate_reply(reply, task, ctx).model_dump(mode="json")
            row["contract_valid"] = True
            if len(observed.results) != 1 or not observed.results[0]["ok"]:
                row["reason"] = "Provider did not return a valid JSON response."
            elif name == "compact_decision" and observed.results[0]["schema"] != "ShortDecision":
                row["reason"] = "The short decision schema was not exercised."
            elif reply.kind == "fail" and reply.payload.error_code in {"INVALID_REPLY", "MODEL_ERROR"}:
                row["reason"] = "The role stopped with a contract or model error."
            else:
                row["outcome"], row["reason"] = check_decision(name, row["action"])
        except Exception as exc:
            row["reason"] = "Role decision raised " + type(exc).__name__
        row.update(elapsed_seconds=time.monotonic()-started, transport=observed.results)
        report["cases"].append(row)
        atomic_json(args.output, report)
        print(json.dumps({"case": name, "outcome": row["outcome"]}), flush=True)
    return 0 if all(r["outcome"] == "passed" for r in report["cases"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
