"""Extract scoped, first-attempt Coordinator evidence from two saved Mid Test runs."""

import argparse
from collections import defaultdict
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile


TERMINAL = {"DONE", "FAILED", "TIMED_OUT", "BLOCKED", "CANCELLED"}
ERRORS = {"INVALID_REPLY", "PERMISSION_DENIED", "NOT_FOUND", "VERSION_CONFLICT",
          "DEPENDENCY_FAILED", "BUDGET_EXCEEDED", "MODEL_ERROR", "TOOL_ERROR", "TIMEOUT",
          "SANDBOX_UNAVAILABLE", "PUBLICATION_UNKNOWN"}


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def error_code(reason):
    prefix = str(reason or "").split(":", 1)[0]
    return prefix if prefix in ERRORS else None


def load_snapshot(base, path):
    if not path.resolve().is_relative_to(base.resolve()):
        raise ValueError("Snapshot is outside the selected data directory")
    raw = path.read_bytes()
    return json.loads(raw), hashlib.sha256(raw).hexdigest()


def visible_ref(state, scope, ref):
    if not isinstance(ref, dict):
        return False
    key = f"{ref.get('artifact_id')}:{ref.get('version')}"
    manifest = state["artifacts"].get(key, {})
    return manifest.get("ref") == ref and scope in manifest.get("scopes", [])


def assignments(tasks, root_id, events):
    direct = {k:v for k,v in tasks.items() if v["input"]["parent_task_id"] == root_id}
    initial_slots = {e["task_id"]:e["data"]["agent"] for e in events if e["type"] == "task_registered"}
    rows, identical, declined = [], defaultdict(list), set()
    for task_id, task in direct.items():
        inp = task["input"]
        fingerprint = sha(" ".join(inp["goal"].casefold().split()))
        identical[(inp["assigned_agent"], fingerprint)].append(task_id)
        rows.append({"task_id":task_id, "initial_slot":initial_slots.get(task_id),
                     "slot":inp["assigned_agent"], "kind":inp["task_kind"],
                     "normalized_goal_sha256":fingerprint, "acceptance_count":len(inp["acceptance"]),
                     "dependencies":[k for k in task["dependencies"] if k in tasks],
                     "status":task["status"], "error_code":error_code(task.get("error"))})
    reoffers, active_offer = [], {}
    for event in events:
        tid = event["task_id"]
        if tid not in direct:
            continue
        if event["type"] == "task_reoffered":
            row = {"task_id":tid, "event_id":event["event_id"],
                   "follows_decline":tid in declined, "later_accepted_event":None,
                   "final_workflow_status":direct[tid]["status"]}
            active_offer[tid] = row
            reoffers.append(row)
            declined.discard(tid)
        if event["type"] == "action":
            if event["data"]["kind"] == "decline":
                declined.add(tid)
            elif event["data"]["kind"] == "accept" and tid in active_offer:
                active_offer.pop(tid)["later_accepted_event"] = event["event_id"]
    duplicate_goals = [ids for ids in identical.values() if len(ids) > 1]
    return rows, reoffers, duplicate_goals


def request_evidence(state, scope, tasks, events, imported):
    receipts = {(e["type"], e["task_id"], e["data"].get("request_id")):e for e in events}
    human, reads, errors, tested = [], [], [], []
    imported_paths = {}
    requests = state["requests"]
    for rid, req in sorted(requests.items()):
        tid = req["task_id"]
        if req["scope_id"] != scope or tid not in tasks or req["request_id"] != rid:
            continue
        slot = tasks[tid]["input"]["assigned_agent"]
        base = {"task_id":tid, "slot":slot, "request_id":rid}
        if req["type"] == "human":
            event = receipts.get(("human_reply", tid, rid))
            answer = req.get("answer") or {}
            consumed = bool(event and req["status"] == "ANSWERED"
                and answer.get("reply_id") in state["consumed_replies"]
                and (answer.get("run_id"), answer.get("scope_id"), answer.get("request_id")) ==
                    (state["run_id"], scope, rid)
                and answer.get("provenance") == event["data"].get("provenance"))
            human.append({**base, "kind": req["payload"]["question_type"], "status":req["status"],
                          "reply_consumed":consumed, "provenance":answer["provenance"] if consumed else None,
                          "event_id":event["event_id"] if consumed else None})
            continue
        event = receipts.get(("tool_receipt", tid, rid))
        receipt = req.get("result") or {}
        if (req["type"] != "tool" or req["status"] != "DONE" or not event
                or receipt.get("request_id") != rid or receipt.get("ok") != event["data"].get("ok")):
            continue
        tool = req["payload"]["tool_name"]
        row = {**base, "event_id":event["event_id"], "tool":tool}
        data = receipt.get("data") or {}
        if receipt["ok"] is False:
            errors.append({**row, "error_code":error_code((receipt.get("error") or {}).get("code"))})
            continue
        ref = data.get("artifact_ref")
        if tool == "artifacts.import" and ref in imported:
            for path in data.get("paths", []):
                imported_paths[tid, path] = ref
        if tool == "files.read":
            ref = ref or imported_paths.get((tid, data.get("path")))
            if (ref in imported and ref is not None and receipt.get("truncated") is False
                    and data.get("truncated") is False and isinstance(data.get("text"), str)
                    and data.get("sha256") == sha(data["text"]) == ref["sha256"]):
                reads.append({**row, "ref":ref})
        if tool == "code.test":
            tested.append({**row, "passed":data.get("passed"), "tests_run":data.get("tests_run"),
                           "has_runner_receipt":bool(data.get("sandbox_verification_id"))})
    return human, reads, errors, tested


def round_evidence(state, session, entry, previous, state_hash):
    scenario = session["scenario"]
    scope = scenario["scope_id"]
    root_id = state["root_task_id"]
    root = state["tasks"][root_id]
    if (state["scenario"] != scenario or state["run_id"] != entry["run_id"]
            or state["mode"] != "real" or root["input"]["goal"] != entry["goal"]
            or root["input"]["scope_id"] != scope or root["input"]["assigned_agent"] != "coordinator"):
        raise ValueError("Run does not match its live scenario assignment")
    tasks = {tid:t for tid,t in state["tasks"].items() if t["input"]["scope_id"] == scope
             and t["input"]["run_id"] == state["run_id"] and t["input"]["task_id"] == tid}
    events = [e for e in state["events"] if e["scope_id"] == scope and e["task_id"] in tasks
              and e["mode"] == "real"]
    root_events = [e for e in events if e["task_id"] == root_id]
    actions = [{"event_id":e["event_id"], "kind":e["data"]["kind"]}
               for e in root_events if e["type"] == "action"]
    delegated, reoffers, duplicates = assignments(tasks, root_id, events)
    prior_run, prior_refs, prior_message_ids = previous
    imported = [r["ref"] for r in state["imported_artifacts"] if r["source_run_id"] == prior_run
                and r["ref"] in prior_refs and r["ref"] in root["input"]["inputs"]
                and visible_ref(state, scope, r["ref"])]
    human, reads, errors, tested = request_evidence(state, scope, tasks, events, imported)
    messages = [m for m in state["messages"] if m["scope_id"] == scope]
    inherited_ids = {m["message_id"] for m in messages} & prior_message_ids
    outputs = [r for r in root.get("artifact_refs",[]) if state["status"] == "DONE" and
               root["status"] == "DONE" and visible_ref(state, scope, r)]
    terminal_faults = [{"task_id":tid, "slot":t["input"]["assigned_agent"], "status":t["status"],
                        "error_code":error_code(t.get("error"))} for tid,t in tasks.items()
                       if t["status"] in TERMINAL - {"DONE"}]
    steps = [e for e in root_events if e["type"] == "role_step"]
    coord_reads = [r for r in reads if r["task_id"] == root_id]
    observed_decline = any(e["type"] == "action" and e["data"]["kind"] == "decline"
                           and tasks[e["task_id"]]["input"]["parent_task_id"] == root_id for e in events)
    after_failures = []
    direct_ids = {r["task_id"] for r in delegated}
    for e in events:
        if (e["task_id"] in direct_ids and e["type"] == "task_terminal"
                and e["data"]["status"] in TERMINAL - {"DONE"}):
            next_action = next((a for a in root_events if a["seq"] > e["seq"] and a["type"] == "action"), None)
            after_failures.append({"child_task_id":e["task_id"], "failure_event":e["event_id"],
                "next_coordinator_action":next_action["data"]["kind"] if next_action else None,
                "next_coordinator_event":next_action["event_id"] if next_action else None})
    checks = {
        "distribution_observed":bool(delegated), "coordinator_clarification_observed":
            any(r["task_id"] == root_id and r["kind"] == "clarification" for r in human),
        "decline_handling":("reoffer_observed" if reoffers else
                            "decline_without_recorded_reoffer" if observed_decline else "not_triggered"),
        "prior_version_read_by_coordinator":("observed" if coord_reads else
            "not_observed" if imported else "no_prior_input"),
        "delivery_has_scoped_reference":bool(outputs),
        "semantic_quality_of_plan_clarifications_and_recovery":"requires_independent_review",
    }
    result = {"run_id":entry["run_id"], "source_state_sha256":state_hash, "state_revision":state["revision"],
              "assigned_at":entry["assigned_at"], "goal_sha256":sha(entry["goal"]),
              "workflow_status":state["status"], "execution_time_s":state.get("execution_time_s"),
              "root_status":root["status"], "root_task_id":root_id, "root_error_code":error_code(root.get("error")),
              "coordinator_actions":actions, "coordinator_step_calls_with_receipt":
                  sum(e["data"]["usage"]["calls"] for e in steps),
              "invalid_coordinator_reply_events":[e["event_id"] for e in root_events if e["type"]=="invalid_reply"],
              "direct_assignments":delegated, "same_slot_and_normalized_goal_groups":duplicates,
              "reoffers":reoffers, "after_child_failures":after_failures, "scoped_terminal_failures":terminal_faults, "tool_error_receipts":errors,
              "human_requests":human, "previous_run_id":prior_run,
              "restored_message_id_count":len(inherited_ids), "exact_prior_inputs":imported,
              "prior_file_read_receipts":reads, "root_delivered_refs":outputs, "code_test_receipts":tested,
              "coordinator_memory_ids_retrieved":sorted({mid for e in steps for mid in e["data"].get("retrieved_memory_ids",[])}),
              "observations":checks}
    next_ids = {"history-" + sha(state["run_id"] + "\0" + m["message_id"])
                for m in messages if not m["message_id"].startswith("history-")}
    return result, (state["run_id"], outputs, next_ids)


def summarize(directory, session_id):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}", session_id) or ".." in session_id:
        raise ValueError("Invalid session ID")
    session, _ = load_snapshot(directory, directory / "sessions" / session_id / "session.json")
    scenario = session["scenario"]
    if (session.get("version") != 1 or session["mode"] != "live" or scenario["session_id"] != session_id
            or scenario["scope_id"] != "group:" + session_id
            or scenario["profile"] not in {"software", "newsroom", "fund"}):
        raise ValueError("Expected a live teaching scenario with a matching group scope")
    indexed = {entry["run_id"]:entry for entry in session["runs"]}
    if len(indexed) != len(session["runs"]):
        raise ValueError("Duplicate assignment ID")
    previous = (None, [], set())
    rounds = []
    for number in (1, 2):
        run_id = f"{session_id}-r{number}"
        row = {"run_id":run_id, "workflow_status":"NOT_ASSIGNED"}
        if run_id in indexed:
            row["workflow_status"] = "REGISTERED_WITHOUT_SNAPSHOT"
            path = directory / "runs" / run_id / "state.json"
            if path.exists():
                state, checksum = load_snapshot(directory, path)
                row, previous = round_evidence(state, session, indexed[run_id], previous, checksum)
        rounds.append({"round":number, **row})
    return {"schema_version":1, "session_id":session_id, "scenario":scenario["profile"],
            "teacher_roster_sha256":scenario.get("source_sha256"),
            "assessment":"Coordinator observations on the two first attempts; no automatic grade.",
            "rounds":rounds}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--session", required=True)
    parser.add_argument("--output", type=Path, required=True, help="New report path; existing reports are preserved")
    args = parser.parse_args()
    report = summarize(args.data_dir, args.session)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=args.output.parent, delete=False) as temp:
        path = Path(temp.name)
        try:
            json.dump(report, temp, ensure_ascii=False, indent=2, allow_nan=False)
            temp.write("\n")
            temp.flush()
            os.fsync(temp.fileno())
            os.link(path, args.output)
        finally:
            path.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
