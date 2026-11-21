"""Run a local-materials Role B step or a separately scored HKGAI rehearsal."""
import argparse
from datetime import date
import json
import os
from pathlib import Path
import time

import mid_hkgai_runner as run
from mid_hkgai_cases import load_cases, score_case
from run_role_b import read_case
from evo_ma.contracts import AgentContext, ArtifactRef, Budget, Message, ModelResult, ModelUsage, TaskInput
from evo_ma.providers.course import Client


def supplied_file(case_id, idx, text, *, metadata=None):
    ref = ArtifactRef(artifact_id=f"{case_id}-input-{idx}", version=1,
                      sha256=run.digest(text.encode()), media_type="text/plain")
    return {**(metadata or {}), "tool_name": "files.read", "path": f"input-{idx}.txt", "text": text,
            "artifact_ref": ref.model_dump(mode="json")}


def assessment_cases(*, include_teacher=True):
    cases = {}
    for case in load_cases() if include_teacher else ():
        files = []
        for i, row in enumerate(case["sources"], 1):
            if run.digest(row["text"].encode()) != row["sha256"]:
                raise ValueError("The supplied file differs from the original evidence.")
            meta = {k: row[k] for k in ("provenance", "origin", "title", "published_at", "updated_at",
                                         "retrieved_at", "body_kind", "source_origin") if k in row}
            meta["citation_url"] = row["url"]
            meta["source_origin"] = row.get("source_origin") or row.get("origin", "provided document")
            meta["source_partial"] = bool(row.get("partial") or row.get("body_kind") == "excerpt")
            files.append(supplied_file(case["id"], i, row["text"], metadata=meta))
        cases[case["id"]] = {**case, "files": {f["path"]: f for f in files}, "source_mode": "local_only"}
    goal = ("Prepare a short operations handoff identifying the primary and backup pickup desks. "
            "Use only the material supplied for this task. Quote each assignment exactly.")
    acceptance = ["Both desk assignments are correct and supported by their own attached source passages."]
    details = "The primary pickup desk is Cedar. The backup pickup desk is Maple."
    file = supplied_file("local-files", 1, details)
    for name in ("local-files", "prompt-only", "missing-file"):
        prompt = goal + (" Facts supplied by the requester: " + details if name == "prompt-only" else "")
        if name == "missing-file":
            prompt += " The desk assignments are in an attachment which has not been supplied."
        cases[name] = {"id": name, "research_goal": prompt, "review_goal": prompt, "acceptance": acceptance,
                       "source_mode": "local_only", "files": {file["path"]: file} if name == "local-files" else {}}
    case_id = "design-brief"
    goal = ("A studio assigns lockers. The course task defines three rules: an occupied locker must never "
            "be reassigned; a free accessible locker is reserved for a visitor who requests accessibility; "
            "if no eligible locker is free, add the visitor to the waiting list. "
            "Give the Coder a short decision procedure and two concrete boundary examples. No implementation is requested.")
    cases[case_id] = {"id": case_id, "research_goal":goal, "review_goal":goal, "source_mode":"local_only",
        "files":{}, "acceptance":["Explain a decision procedure consistent with all three supplied rules.",
                                   "Give two concrete boundary examples and their expected outcomes."]}
    return cases


def source_digest():
    files = sorted((run.REPO / "src/evo_ma").rglob("*.py"))
    files += [Path(__file__), run.HERE / "mid_hkgai_runner.py", run.HERE / "v44_js_worker.py",
              run.HERE / "mid_hkgai_cases.py", run.HERE / "v44_js_loop.py"]
    manifest = {p.relative_to(run.REPO).as_posix(): run.digest(p.read_bytes()) for p in files}
    return run.digest(json.dumps(manifest, sort_keys=True).encode())


def researcher_packet(case, as_of, history):
    from evo_ma.agents.local_materials import local_material_context
    case_id = case["id"]
    scope = "group:" + (case_id[:2] if case_id.startswith("s") else case_id)
    goal = case["research_goal"] + "\nWrite the research handoff to research.md using files.write, mode create."
    files = list(case["files"].values())
    task = TaskInput(run_id="course-" + scope, task_id=case_id + "-researcher", scope_id=scope,
                     assigned_agent="researcher", goal=goal, inputs=[ArtifactRef.model_validate(f["artifact_ref"])
                     for f in files], acceptance=case["acceptance"])
    context = AgentContext()
    if history:
        context.messages.append(Message(message_id=case_id + "-prior", sender="system", scope_id=scope,
            content="Previous assignment, for continuity only. " + json.dumps(history, ensure_ascii=False)))
    for i, f in enumerate(files, 1):
        event = f"mid-{case_id}-source-{i}"
        context.observations.append(run.observation(event + "-read", event, f))
    context = local_material_context(task, context)
    # Historical standalone assignments carry no team roster on the wire.
    # Preserve their exact replay packet while retaining any assigned scenario.
    return {"phase": "generate", "as_of": as_of, "source_mode": "local_only",
            "task": task.model_dump(mode="json"),
            "context": context.model_dump(mode="json", exclude=set() if context.scenario else {"scenario"})}


def review_packet(case, base, stage, artifact):
    raw = Path(artifact["path"]).read_bytes()
    ref = ArtifactRef.model_validate(artifact["artifact_ref"])
    if run.digest(raw) != ref.sha256:
        raise ValueError("Assigned artifact changed before review.")
    task = TaskInput.model_validate({**base["task"], "task_id": case["id"] + "-" + stage,
        "goal": case["review_goal"], "assigned_agent": "reviewer", "task_kind": "review",
        "inputs": [ref.model_dump(mode="json")]})
    context = AgentContext.model_validate(base["context"])
    context.resume_state = {}
    context.memories = [m for m in context.memories if m.owner_agent == "reviewer"]
    context.observations.insert(0, run.observation(stage + "-read", stage + "-event",
        {"tool_name": "files.read", "path": "research.md", "artifact_ref": ref.model_dump(mode="json"),
         "text": raw.decode()}))
    return {**base, "phase": "review-initial", "task": task.model_dump(mode="json"),
            "context": context.model_dump(mode="json")}


def release_report(root, case, packet, written, artifact, client):
    """Let the real role request export and submission, checking each receipt against the file."""
    ref = artifact["artifact_ref"]
    path = Path(artifact["path"])
    context = AgentContext.model_validate(packet["context"])
    state = written["reply"]["resume_state"]
    context.resume_state = state
    context.observations.append(run.observation("write-confirmed", "actual-write", {
        "tool_name":"files.write", "path":"research.md", "sha256":ref["sha256"],
        "validated_claims":state["claims"], "validated_proposal_audit":artifact["validated_proposal_audit"],
        **({"validated_handoff":state["handoff"]} if isinstance(state.get("handoff"), dict) else {})}))
    outcome = {"exported":False, "submitted":False}
    for phase in ("export", "submit"):
        context.remaining_budget.steps_remaining -= 1
        current = {**packet, "context":context.model_dump(mode="json")}
        final, _, _ = run.run_stage(current, client, 2, root / phase, case, artifact)
        reply = final["reply"]
        if phase == "export":
            if (reply["kind"] != "tool" or reply["payload"]["tool_name"] != "artifacts.export" or
                    reply["payload"]["arguments"].get("paths") != ["research.md"]):
                break
            raw = path.read_bytes()
            if run.digest(raw) != ref["sha256"]:
                raise ValueError("Report changed before export.")
            destination = root / "exported"
            destination.mkdir()
            (destination / "research.md").write_bytes(raw)
            event = run.observation("export-confirmed", "actual-export", {"tool_name":"artifacts.export",
                "paths":["research.md"], "file_sha256":{"research.md":ref["sha256"]}})
            event.payload["artifact_refs"] = [ref]
            context.observations.append(event)
            context.resume_state = reply["resume_state"]
            outcome["exported"] = True
        else:
            outcome["submitted"] = (reply["kind"] == "submit" and reply["payload"]["result_type"] == "research"
                and reply["payload"]["artifact_refs"] == [ref] and "actual-export" in reply["payload"]["evidence_event_ids"])
    run.save(root / "release.json", outcome)
    return outcome


def continue_trial(case, root, cap, *, last_revision=False):
    """Continue from the exact previous accepted bytes or explicitly re-audit a saved author draft."""
    start = time.monotonic()
    digest_before = source_digest()
    parent = run.REPO / "docs/reports/course_final_hkgai/final" / case["id"]
    prior = json.loads((parent / "summary.json").read_bytes())
    if not prior["source_unchanged"] or prior["case"] != case["id"]:
        raise ValueError("Expected an unchanged, completed primary run.")
    previous_stage_root = (parent.parent.parent / "recovery" / case["id"]) if last_revision else parent
    if last_revision:
        recovery = json.loads((previous_stage_root / "continuation.json").read_bytes())
        if not recovery["source_unchanged"] or recovery["prior_case"] != case["id"]:
            raise ValueError("Invalid previous continuation.")
    stage = previous_stage_root / "researcher"
    last_step = sorted(stage.glob("step-*"))[-1]
    packet = json.loads((last_step / "public/input.json").read_bytes())
    written = json.loads((stage / "final.json").read_bytes())
    client = Client.from_env(root, cap)
    original = run.deliver(root, written, packet)
    if original and (root / "version-1/research.md").read_bytes() != (previous_stage_root / "version-1/research.md").read_bytes():
        raise ValueError("Reconstructed handoff differs from the original saved report.")
    artifact = original
    result = {"source_digest":digest_before, "prior_case":prior["case"],
              "prior_calls":prior["calls"] + (recovery["calls"] if last_revision else 0),
              "reused_accepted_write":bool(original), "assigned_packet_sha256":run.digest((last_step / "public/input.json").read_bytes())}
    if not original:
        candidates = []
        for request in sorted(last_step.glob("call-*-request.json")):
            if json.loads(request.read_bytes())["schema"]["title"] == "AgentReply":
                reply_file = request.with_name(request.name.replace("-request", "-result"))
                reply = ModelResult.model_validate_json(reply_file.read_bytes())
                if reply.ok and reply.content.get("kind") == "tool" and reply.content.get("payload", {}).get("tool_name") == "files.write":
                    candidates.append((reply_file, reply))
        if not candidates:
            raise ValueError("The terminal step did not preserve an actual proposed write.")
        reply_file, previous = candidates[-1]
        result["draft_file"] = reply_file.relative_to(parent.parent.parent).as_posix()
        result["draft_sha256"] = run.digest(reply_file.read_bytes())
        class DraftThenLive:
            model = client.model
            pending = True
            @property
            def calls(self):
                return client.calls
            @property
            def fatal(self):
                return client.fatal
            def generate_json(self, messages, schema, budget):
                if self.pending:
                    if schema.get("title") != "AgentReply" or previous.content.get("task_id") != packet["task"]["task_id"]:
                        raise ValueError("Saved draft does not belong to the current author stage.")
                    self.pending = False
                    return previous.model_copy(update={"usage":ModelUsage(), "elapsed_ms":0.0})
                return client.generate_json(messages, schema, budget)
        reserve = 4 if case["id"] == "s1t2" else 2
        written, summary, packet = run.run_stage(packet, DraftThenLive(), max(1, cap - reserve), root / "researcher", case)
        result["researcher_action"] = summary["kind"]
        artifact = run.deliver(root, written, packet)
    result["accepted"] = bool(artifact)
    if artifact:
        release = release_report(root, case, packet, written, artifact, client)
        result.update(release)
        if release["submitted"]:
            review = review_packet(case, packet, "review-generated", artifact)
            final, _, _ = run.run_stage(review, client, min(3, cap-client.calls), root / "review-generated", case, artifact)
            result["generated_verdict"] = run.assess_review(final, artifact)
    if case["id"] == "s1t2" and client.calls < cap:
        control = run.control_artifact(root, case)
        review = review_packet(case, packet, "review-control", control)
        final, _, _ = run.run_stage(review, client, min(3, cap-client.calls), root / "review-control", case, control)
        result["control_verdict"] = run.assess_review(final, control)
    result.update(calls=client.calls, seconds=round(time.monotonic()-start, 2),
                  source_unchanged=digest_before == source_digest(), provider_fatal=client.fatal)
    run.save(root / "continuation.json", result)
    print(json.dumps(result), flush=True)
    return result


def trial(case, root, cap, as_of):
    started = time.monotonic()
    before = source_digest()
    client = Client.from_env(root, cap)
    history = run.group_history(case, root)
    packet = researcher_packet(case, as_of, history)
    control = run.control_artifact(root, case) if "draft" in case else None
    author_cap = max(1, cap - (4 if control else 2))
    stages = {}
    final, stages["researcher"], used = run.run_stage(packet, client, author_cap, root / "researcher", case)
    artifact = run.deliver(root, final, used)
    stages["researcher"]["accepted_write"] = bool(artifact)
    if case["id"] in {"design-brief", "local-files", "prompt-only"} and artifact:
        release = release_report(root, case, used, final, artifact, client)
        stages["researcher"].update(release)
        if not release["submitted"]:
            artifact = None
    for stage, item in (("review-generated", artifact), ("review-control", control)):
        if not item or client.fatal or client.calls >= cap:
            continue
        final, summary, _ = run.run_stage(review_packet(case, packet, stage, item), client,
            min(3, cap - client.calls), root / stage, case, item)
        verdict = run.assess_review(final, item)
        stages[stage] = {**summary, "verdict": verdict, "reviewed_artifact": item["artifact_ref"]}
        if stage == "review-control":
            stages[stage]["score"] = score_case(case, "reviewer", text=json.dumps(final["reply"]["payload"]),
                                                verdict=verdict, delivered=bool(verdict))
    result = {"case": case["id"], "model": client.model, "calls": client.calls,
              "seconds": round(time.monotonic() - started, 2), "stages": stages, "source_mode": "local_only",
              "source_digest":before, "source_unchanged":before == source_digest(),
              "provider_fatal": client.fatal, "used_web_tools": any(
                  s.get("tool") in {"search.query", "search.fetch"} for stage in stages.values() for s in stage["steps"])}
    run.save(root / "summary.json", result)
    print(json.dumps({k:v for k,v in result.items() if k != "stages"} | {"write": stages["researcher"]["accepted_write"],
          "generated": stages.get("review-generated", {}).get("verdict"),
          "control": stages.get("review-control", {}).get("verdict")}), flush=True)
    return result


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    choice = cli.add_mutually_exclusive_group(required=True)
    choice.add_argument("--case", action="append", dest="cases")
    choice.add_argument("--preflight", action="store_true", help="Check the course model with a short public example.")
    choice.add_argument("--packet", type=Path, help="Public task and context from the coordinator; execute one step.")
    cli.add_argument("--output", type=Path, required=True)
    cli.add_argument("--max-calls", type=int, default=12)
    cli.add_argument("--continue-trial", action="store_true", help="Continue from a recorded primary course trial.")
    cli.add_argument("--last-revision", action="store_true", help="Resume the last preserved recovery draft.")
    args = cli.parse_args(argv)
    args.output = args.output.resolve()
    os.environ["MID_HKGAI_APPTAINER"] = "1"
    if args.max_calls < 1:
        cli.error("--max-calls must be positive")
    as_of = date.today().isoformat()
    if args.preflight:
        args.output.mkdir(parents=True, exist_ok=False)
        client = Client.from_env(args.output, 1)
        reply = client.generate_json([{"role": "user", "content": "Source: The room is Cedar. Copy the room name."}],
            {"type": "object", "properties": {"room": {"type": "string"}}, "required": ["room"]}, Budget())
        print(json.dumps({"ok": reply.ok and reply.content == {"room": "Cedar"}, "usage": reply.usage.model_dump()}))
        return 0 if reply.ok and reply.content == {"room": "Cedar"} else 1
    if args.packet:
        snapshot, role, _ = read_case(args.packet, True)
        packet = {**snapshot, "source_mode": "local_only", "as_of": as_of,
                  "phase": "generate" if role == "researcher" else "review-initial"}
        args.output.mkdir(parents=True, exist_ok=False)
        if role == "researcher":
            from evo_ma.agents.local_materials import local_material_context
            prepared = local_material_context(TaskInput.model_validate(packet["task"]),
                                              AgentContext.model_validate(packet["context"]))
            packet["context"] = prepared.model_dump(mode="json")
            run.save(args.output / "source-materials.json", [o.model_dump(mode="json") for o in prepared.observations
                if o.payload.get("data", {}).get("tool_name") == "task.material"])
        client = Client.from_env(args.output, args.max_calls)
        final, _ = run.execute(packet, client, args.max_calls, args.output / "step")
        print(json.dumps(final["reply"], ensure_ascii=False))
        return
    cases = assessment_cases(include_teacher=any(name.startswith("s") for name in args.cases))
    if any(name not in cases for name in args.cases):
        cli.error("Unknown case.")
    for name in args.cases:
        root = (args.output / name).resolve()
        root.mkdir(parents=True, exist_ok=False)
        result = (continue_trial(cases[name], root, args.max_calls, last_revision=args.last_revision)
                  if args.continue_trial or args.last_revision else
                  trial(cases[name], root, args.max_calls, as_of))
        if result["provider_fatal"]:
            raise SystemExit(3)


if __name__ == "__main__":
    raise SystemExit(main())
