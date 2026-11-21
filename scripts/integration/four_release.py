"""Exercise one software release through the public four-member team entry point."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import time

from evo_ma.integration.gateway import PhaseToolGateway
from evo_ma.runtime.store import atomic_json
from four_release_research import research_chain
from four_release_lineage import release_lineage
from four_release_windows import final_policy
from roleb_final import run_cli

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures/dev/team_four_release"
STARTER = FIXTURE / "slot_label.py"
POLICY = FIXTURE / "desk-policy.md"
BEHAVIOR = "slot_label(minutes) and the minute-30 desk demonstration follow the supplied pickup policy."
CRITERIA = [
    "Provide a short, source-backed handoff explaining all pickup windows.",
    BEHAVIOR,
    "Independently test the unchanged baseline before editing and verify any corrected candidate.",
    "Deliver the exact accepted release file and report the QA outcome.",
]


def tool(name, **arguments):
    return {"kind": "tool", "payload": {"tool_name": name, "arguments": arguments}}


def submit(kind, summary, refs=None, events=None, **extra):
    return {"kind": "submit", "payload": {"result_type": kind, "summary": summary,
            "artifact_refs": refs or [], "evidence_event_ids": events or [], **extra}}


def delegate(role, goal, criteria):
    return {"kind": "delegate", "payload": {"target_agent": role, "goal": goal,
            "acceptance": criteria, "input_refs": "$INPUTS", "reason": goal}}


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def offline_case():
    """Fixed protocol actions; baseline/revision still really execute in the configured runner."""
    original = STARTER.read_bytes()
    repaired = original.decode().replace("minutes <= 30", "minutes < 30")
    latest = "$LAST_EXPORT_ARTIFACTS"
    test_events = "$LAST_TEST_EVENT_IDS"
    test = tool("code.test", artifact_refs=latest, suite="public")
    execute = tool("code.run", artifact_refs=latest, entry=STARTER.name)
    export = tool("artifacts.export", paths=[STARTER.name])
    check = tool("code.test", artifact_refs="$INPUTS", suite="public")
    source = tool("files.read", artifact_ref="$FIRST_INPUT")
    policy_note = POLICY.name + " — " + " ".join(POLICY.read_text(encoding="utf-8").splitlines()[2:])
    issue = {"criterion": BEHAVIOR, "location": "slot_label.py, slot_label(minutes)",
             "expected": "Move minute 30 into HOLD and rerun both the boundary and demo checks.",
             "observed": "if minutes <= 30: routes minute 30 to OPEN. The minute-30 demo also prints OPEN.",
             "severity": "error", "evidence_event_ids": test_events}
    verdict = {"$if_tests_pass": "pass", "$if_tests_fail": "changes_requested"}
    qa = submit("review", "Offline fixture assessed the operator acceptance checks.", events=test_events,
                verdict=verdict, reviewed_artifacts="$INPUTS", issues={"$if_tests_pass": [], "$if_tests_fail": [issue]})
    return {"scripts": {
        "coordinator": [delegate("researcher", "Interpret the attached desk notice.", [CRITERIA[0]]),
                        delegate("coder", "Assess the original candidate first; apply QA feedback and retest.", [BEHAVIOR]),
                        submit("answer", policy_note + " Independent QA accepted the revised file.", "$OBSERVATION_ARTIFACTS")],
        "researcher": [submit("research", policy_note)],
        "coder": [
            tool("files.write", path=STARTER.name, mode="create", content=original.decode()), export, execute, test,
            submit("code", "Unmodified release candidate for independent QA.", latest, test_events),
            tool("files.write", path=STARTER.name, mode="update", expected_hash=sha(original), content=repaired),
            export, execute, test, submit("code", "Revised candidate for QA.", latest, test_events)],
        "reviewer": [source, check, qa] * 2,
    }}


def load_goal():
    task = (FIXTURE / "02_task_1.md").read_text(encoding="utf-8")
    return re.search(r"(?s)\x60\x60\x60text\n(.+?)\n\x60\x60\x60", task)[1]


def summary(args, run, state):
    from evo_ma.agents.reviewer.code_review import CODE_MEDIA

    gateway = PhaseToolGateway(args.data_dir)
    scope = state["scenario"]["scope_id"]
    events = {e["event_id"]: e for e in state["events"]}
    receipt_events = {e["data"]["request_id"]: e for e in events.values() if e["type"] == "tool_receipt"}
    slots = {t["task_id"]: t["slot"] for t in run["tasks"]}
    checks = []
    for request in state["requests"].values():
        payload = request.get("payload", {})
        name = payload.get("tool_name")
        if name not in {"code.test", "code.run"}:
            continue
        result = request.get("result") or {}
        data = result.get("data", {})
        event = receipt_events.get(request["request_id"], {})
        valid = (request["status"] == "DONE" and event.get("task_id") == request["task_id"]
                 and request["request_id"] == result.get("request_id") and result.get("ok")
                 and not result.get("truncated") and data.get("tool_name") == name
                 and bool(data.get("sandbox_verification_id")))
        checks.append({"task": request["task_id"], "role": slots[request["task_id"]], "tool": name,
                       "registered": bool(valid), "event": event.get("event_id"), "seq": event.get("seq"),
                       **{k: data.get(k) for k in ("artifact_refs", "passed", "exit_code", "tests_run",
                                                  "output", "suite_hashes", "sandbox_verification_id")}})
    checks.sort(key=lambda row: row["seq"] or 0)
    reviews = []
    for msg in run["messages"]:
        if msg["slot"] != "reviewer":
            continue
        try:
            action = json.loads(msg["content"])
        except ValueError:
            continue
        if not isinstance(action, dict) or action.get("kind") != "submit":
            continue
        verdict = action.get("payload", {})
        if verdict.get("result_type") == "review":
            reviews.append(verdict)
    code_reviews = [r for r in reviews if any(ref["media_type"] in CODE_MEDIA for ref in r["reviewed_artifacts"])]
    root = state["tasks"][state["root_task_id"]]
    research_outputs = []
    for task in run["tasks"]:
        if task["slot"] == "researcher":
            research_outputs.append(task.get("summary") or "")
            for ref in task["artifact_refs"]:
                if ref["media_type"] in {"text/plain", "text/markdown"}:
                    research_outputs.extend(gateway.inspect(ref, scope).values())
    for index, text in enumerate(research_outputs, 1):
        (args.output / f"research-{index}.md").write_bytes(text.encode())
    usage = {}
    for event in events.values():
        if event["type"] == "role_step":
            slot = slots.get(event["task_id"])
            bucket = usage.setdefault(slot, {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0})
            for key in bucket:
                bucket[key] += event["data"]["usage"].get(key, 0)
    starter_digest = sha(STARTER.read_bytes())
    rejections = [r for r in code_reviews if r["verdict"] == "changes_requested"
                  and any(a["sha256"] == starter_digest for a in r["reviewed_artifacts"])]
    rejection = rejections[0] if rejections else {}
    passed = next((r for r in reversed(code_reviews) if r["verdict"] == "pass"), {})
    final_refs = [a for a in passed.get("reviewed_artifacts", []) if a["media_type"] in CODE_MEDIA]
    first_refs = [a for a in rejection.get("reviewed_artifacts", []) if a["media_type"] in CODE_MEDIA]
    delivery = [a["ref"] for a in run["artifacts"]]
    paths = []
    for ref in final_refs:
        if ref in delivery:
            files = run_cli(args, args.data_dir, "artifact", "--artifact-id", ref["artifact_id"],
                            "--version", ref["version"])["files"]
            for name, text in files.items():
                if name == STARTER.name and sha(text.encode()) == ref["sha256"]:
                    (args.output / "accepted-slot_label.py").write_bytes(text.encode())
                    paths.append(ref)
    coder = next((t for t in state["tasks"].values() if t["input"]["assigned_agent"] == "coder"
                  and any(o["type"] == "review" and o["payload"] == rejection for o in t["observations"])
                  and t["revision"] > 0 and all(ref in t["artifact_refs"] for ref in final_refs)), {})
    public = {"public/" + path.name: sha(path.read_bytes()) for path in (FIXTURE / "public").glob("test_*.py")}
    qa_suite = {**public, **{"review/" + path.name: sha(path.read_bytes())
                            for path in (FIXTURE / "review").glob("test_*.py")}}
    def verified_tests(action, refs, success):
        evidence = set(action.get("evidence_event_ids", []))
        evidence.update(e for issue in action.get("issues", []) for e in issue.get("evidence_event_ids", []))
        return [c for c in checks if refs and c["registered"] and c["tool"] == "code.test"
                and c["role"] == "reviewer" and c["task"] == coder.get("review_task_id") and c["event"] in evidence
                and all(r in (c["artifact_refs"] or []) for r in refs) and c["passed"] is success
                and c["suite_hashes"] == qa_suite and c["tests_run"] >= 8 and (c["exit_code"] == 0) == success]
    before = verified_tests(rejection, first_refs, False)
    after = verified_tests(passed, final_refs, True)
    def coder_test(refs):
        return bool(refs) and any(c["registered"] and c["role"] == "coder" and c["tool"] == "code.test"
                and c["passed"] is True and c["suite_hashes"] == public and c["tests_run"] >= 5 and c["exit_code"] == 0
                and c["task"] == coder.get("input", {}).get("task_id")
                and all(r in (c["artifact_refs"] or []) for r in refs) for c in checks)
    accepted_demo = any(c["registered"] and c["role"] == "coder" and c["tool"] == "code.run"
        and c["exit_code"] == 0 and final_refs and all(r in (c["artifact_refs"] or []) for r in final_refs)
        and (c["output"] or "").strip() == "HOLD" for c in checks)
    note = "\n".join(research_outputs)
    material_read = any(t["input"]["assigned_agent"] == "researcher" and any(
        (d := o["payload"].get("data", {})).get("tool_name") == "files.read"
        and (r := d.get("artifact_ref", {})).get("sha256") == sha(POLICY.read_bytes())
        and sha(d.get("text", "").encode()) == r["sha256"] and o["payload"].get("ok")
        for o in t["observations"]) for t in state["tasks"].values())
    issue_text = json.dumps(rejection.get("issues", []))
    # One behavior defect has two presentations. Match the concrete counterexample,
    # and rely on independent test execution on both digests for actual behavior.
    handoff = research_chain(run, state, gateway, POLICY)
    # Only immutable research files that appeared in the actual root delivery
    # can complete an abbreviated coordinator message.
    documents = {}
    for brief in handoff["briefs"]:
        for ref in brief["refs"]:
            if ref in delivery and ref["media_type"] in {"text/plain", "text/markdown"}:
                name, body = next(iter(gateway.inspect(ref, scope).items()))
                if sha(body.encode()) == ref["sha256"]:
                    documents[ref["sha256"]] = (name, body)
    integrated = final_policy(root["summary"], delivery, handoff, documents)
    gates = {"completed": run["status"] == "DONE", "root_coordinator": root["input"]["assigned_agent"] == "coordinator",
             "all_four_roles": set(usage) == {"coordinator", "researcher", "coder", "reviewer"},
             "research_grounded_in_policy": handoff["all_windows_grounded"],
             "handoff_available_to_coder": handoff["concrete_handoff_available"],
             "delivered_pickup_windows": integrated["complete_across_delivery"],
             "supplied_policy_read": material_read,
             "research_handoff": all(s in note.upper() for s in ("OPEN", "HOLD", "RELEASE", "29", "30", "59", "60")),
             "local_only": state["team_options"]["source_mode"] == "local_only" and not any(
                 r["tool_name"].startswith("search.") for r in run["tool_receipts"]),
             "unchanged_baseline_rejected": bool(rejection and code_reviews[0] == rejection),
             "actionable_feedback": all(s in issue_text.upper() for s in ("30", "OPEN", "HOLD")),
             "same_coder_received_feedback_and_revised": bool(coder and final_refs and passed and
                           all(ref["sha256"] != starter_digest for ref in final_refs)),
             "independent_fail_then_pass": bool(before and after and before[0]["seq"] < after[-1]["seq"]),
             "coder_tests_on_both": coder_test(first_refs) and coder_test(final_refs),
             "accepted_demo_executed": accepted_demo,
             "delivered_exact_reviewed_code": bool(paths) and all(ref in delivery for ref in final_refs)}
    if args.mode == "live":
        gates["all_four_called_model"] = all(usage.get(slot, {}).get("calls", 0) > 0
                                for slot in ("coordinator", "researcher", "coder", "reviewer"))
    return {"roles": state["scenario"]["actors"], "tasks": run["tasks"], "usage_by_role": usage,
            "policy_chain": handoff, "final_policy": integrated,
            "reviews": reviews, "execution_receipts": checks, "research_handoffs": research_outputs,
            "release": paths, "final_answer": root["summary"], "gates": gates,
            "lineage": release_lineage(state, paths, lambda ref: gateway.inspect(ref, scope), STARTER.name,
                                       starter_digest, public, qa_suite),
            "dispatcher_seconds": state.get("execution_time_s"), "pending_requests": run["pending_requests"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("offline", "live"), required=True)
    parser.add_argument("--session", required=True)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--verify-only", action="store_true",
                        help="Evaluate the saved CLI trace and receipts without dispatching any agent")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    path = args.output / "result.json"
    if args.verify_only:
        original = json.loads(path.read_text(encoding="utf-8"))
        run = json.loads((args.output / "trace.json").read_text(encoding="utf-8"))
        if (original["session"] != args.session or original["mode"] != args.mode
                or original["run_id"] != run["run_id"] or run["run_id"] != args.session + "-release"):
            parser.error("The saved trace does not match this session, mode and run.")
        state = json.loads((args.data_dir / "runs" / run["run_id"] / "state.json").read_text(encoding="utf-8"))
        if state["run_id"] != run["run_id"] or state["status"] != run["status"]:
            parser.error("The saved runtime state and public trace do not match.")
        checked = summary(args, run, state)
        checked["gates"]["within_ten_minutes"] = original["wall_seconds"] <= 600
        checked.update(mode=args.mode, run_id=run["run_id"], wall_seconds=original["wall_seconds"])
        atomic_json(args.output / "verification.json", checked)
        print(json.dumps(checked["gates"]))
        return 0 if all(checked["gates"].values()) else 1
    if path.exists():
        parser.error("Use a fresh output directory; the previous trial is retained.")
    result = {"mode": args.mode, "session": args.session, "fixture": "Museum photo pickup desk",
              "design": "Supplied legacy candidate with a seeded boundary defect. No scripted live roles or verdicts.",
              "baseline_sha256": sha(STARTER.read_bytes()), "state": "setup"}
    atomic_json(path, result)
    try:
        setup = time.monotonic()
        run_cli(args, args.data_dir, "create", "--profile", "software", "--roster", FIXTURE / "01_role_initialization.md",
                "--mode", args.mode, "--source-mode", "local_only", "--researcher-implementation", "researcher")
        options = []
        options += ["--code-accept", BEHAVIOR,
                    "--code-accept", "Keep the public slot_label(minutes) interface and the runnable desk demonstration."]
        for criterion in CRITERIA:
            options += ["--accept", criterion]
        for source in (POLICY, STARTER):
            options += ["--material", source]
        if args.mode == "offline":
            atomic_json(args.output / "offline.case.json", offline_case())
            options += ["--case", args.output / "offline.case.json"]
        run_id = args.session + "-release"
        result.update(setup_seconds=round(time.monotonic() - setup, 3), state="posted", run_id=run_id)
        atomic_json(path, result)
        start = time.monotonic()
        try:
            run = run_cli(args, args.data_dir, "post", "--goal", load_goal(), "--run-id", run_id,
                          "--require-reviewed-code", "--run-entry", STARTER.name, "--timeout-seconds", 600,
                          "--provenance", "proxy-rehearsal", *options)
        finally:
            result["wall_seconds"] = round(time.monotonic() - start, 3)
            atomic_json(path, result)
        result["state"] = run["status"]
        atomic_json(args.output / "trace.json", run)
        state = json.loads((args.data_dir / "runs" / run_id / "state.json").read_text(encoding="utf-8"))
        result.update(summary(args, run, state))
        result["gates"]["within_ten_minutes"] = result["wall_seconds"] <= 600
        atomic_json(path, result)
        print(json.dumps({k: result[k] for k in ("mode", "state", "wall_seconds", "gates")}))
        return 0 if all(result["gates"].values()) else 1
    except (RuntimeError, ValueError, OSError) as exc:
        result["error"] = str(exc)
        atomic_json(path, result)
        raise


if __name__ == "__main__":
    raise SystemExit(main())
