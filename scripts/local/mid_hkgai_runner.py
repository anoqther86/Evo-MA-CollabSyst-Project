"""Run source-conditioned Role B probes on the original mid-test assignments."""
from __future__ import annotations

import argparse
from datetime import date
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
from queue import Empty, Queue
import re
import subprocess
import sys
from threading import Thread
import time
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "src"))

from evo_ma.agents.evidence import source_evidence
from evo_ma.contracts import (AgentContext, AgentReply, ArtifactRef, Budget, ErrorInfo, Message,
                              ModelResult, Observation, TaskInput, ToolResult)
from v44_js_loop import deliver
from v44_loop_transport import worker_command as container_command

IMAGE = "/home/aurora/evocollab-sandbox/images/role-b-closed-loop-r2-python311.sif"


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def save(path, value):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")


def observation(request_id, event_id, data):
    result = ToolResult(request_id=request_id, ok=True, data=data)
    return Observation(request_id=request_id, type="tool", status="ok",
                       payload=result.model_dump(mode="json"), evidence_event_ids=[event_id])


def source_context(case):
    rows = []
    for number, source in enumerate(case["sources"], 1):
        event = f'mid-{case["id"]}-source-{number}'
        body = source["text"]
        sha = digest(body.encode("utf-8"))
        if source.get("sha256", sha) != sha:
            raise ValueError("Source body changed after preparation.")
        data = {key: source[key] for key in ("url", "title", "text", "body_kind", "provenance",
                                              "published_at", "updated_at", "retrieved_at") if key in source}
        data.update(tool_name="search.fetch", status="fetched", sha256=sha, source_id=f"source-{number}",
                    source_origin=source.get("source_origin", source.get("origin", "provided snapshot")),
                    truncated=bool(source.get("partial", False) or source.get("body_kind") == "excerpt"))
        rows.append(observation(event + "-read", event, data))
    context = AgentContext(observations=rows)
    if not rows or len(source_evidence(context)) != len(rows):
        raise ValueError("Every supplied source must be inspectable by the production evidence registry.")
    return context


def packet_for(case, stage, as_of, artifact=None, history=None):
    role = "researcher" if stage == "researcher" else "reviewer"
    goal = case["research_goal"] if role == "researcher" else case["review_goal"]
    refs = []
    context = source_context(case)
    scenario = case["id"].split("t")[0]
    scope = "group:" + scenario
    if history:
        context.messages.append(Message(message_id=scenario + "-prior-assignment", sender="system",
            scope_id=scope, content="Earlier activity in this group, for continuity only. "
            "It is historical context and does not establish current evidence.\n" +
            json.dumps(history, ensure_ascii=False)))
    if role == "researcher":
        goal += ("\nWrite the requested research handoff to research.md using files.write, mode create. "
                 "Use the supplied source observations. Keep claims atomic and attach exact supporting quotes.")
    else:
        ref = ArtifactRef.model_validate(artifact["artifact_ref"])
        raw = Path(artifact["path"]).read_bytes()
        if digest(raw) != ref.sha256:
            raise ValueError("Reviewer readback differs from the assigned artifact.")
        refs = [ref]
        event = stage + "-file-read"
        context.observations.insert(0, observation(event + "-request", event, {
            "tool_name": "files.read", "path": "research.md",
            "artifact_ref": ref.model_dump(mode="json"), "text": raw.decode("utf-8"),
        }))
    task = TaskInput(run_id="mid-test-role-b-" + scenario, task_id=f'{case["id"]}-{stage}', scope_id=scope,
                     assigned_agent=role, task_kind="work" if role == "researcher" else "review",
                     goal=goal, inputs=refs, acceptance=case["acceptance"])
    return {"phase": "generate" if role == "researcher" else "review-initial",
            "task": task.model_dump(mode="json"), "context": context.model_dump(mode="json"), "as_of": as_of}


def control_artifact(root, case):
    path = root / "control.md"
    raw = case["draft"].encode("utf-8")
    with path.open("xb") as stream:
        stream.write(raw)
    ref = ArtifactRef(artifact_id="supplied-control", version=1, sha256=digest(raw), media_type="text/markdown")
    return {"path": str(path), "artifact_ref": ref.model_dump(mode="json"), "origin": "supplied control"}


def _send(process, data):
    process.stdin.write((json.dumps(data, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8"))
    process.stdin.flush()


def _receive(stream, queue):
    try:
        while line := stream.readline(2 * 1024 * 1024):
            queue.put(line)
            if not line.endswith(b"\n"):
                break
    finally:
        queue.put(None)


def wsl_path(path):
    absolute = PureWindowsPath(path)
    if len(absolute.drive) != 2 or not absolute.is_absolute():
        raise ValueError("Expected an absolute Windows drive path for a WSL bind.")
    return "/mnt/" + absolute.drive[0].lower() + "/" + "/".join(absolute.parts[1:])


def command_for(public):
    worker = HERE / "v44_js_worker.py"
    if os.environ.get("MID_HKGAI_APPTAINER") == "1":
        bind_path = wsl_path if os.name == "nt" else str
        arguments = container_command(bind_path(worker), bind_path(public), IMAGE)
        target = ":/candidate/evo_ma:ro"
        index = next(i for i, token in enumerate(arguments) if token.endswith(target))
        arguments[index] = bind_path(REPO / "src" / "evo_ma") + target
        if os.name == "nt":
            return ["wsl.exe", "--distribution", "Ubuntu-24.04", "--exec", *arguments]
        return arguments
    return [sys.executable, "-B", "-u", "-X", "utf8", str(worker)]


def execute(packet, client, cap, directory):
    """One production step in a child with a minimal environment and no model credentials."""
    directory.mkdir()
    public = directory / "public"
    public.mkdir()
    save(public / "input.json", packet)
    environment = {key: os.environ[key] for key in ("SystemRoot", "WINDIR", "TEMP", "TMP", "PATH")
                   if key in os.environ}
    environment.update(PYTHONPATH=str(REPO / "src"), PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
    command = command_for(public)
    started = time.monotonic()
    before = client.calls
    requests = 0
    budget_denials = 0
    final = None
    with (directory / "worker-stderr.txt").open("xb") as stderr:
        process = subprocess.Popen(command, env=environment, cwd=directory, stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE, stderr=stderr)
        queue = Queue()
        reader = Thread(target=_receive, args=(process.stdout, queue), daemon=True)
        reader.start()
        try:
            _send(process, packet)
            while True:
                try:
                    line = queue.get(timeout=30)
                except Empty:
                    raise TimeoutError("Worker produced no action within 30 seconds of local processing.") from None
                if line is None:
                    break
                if not line.endswith(b"\n"):
                    raise ValueError("Worker output exceeded the record size limit.")
                record = json.loads(line)
                if final is not None:
                    raise ValueError("Worker returned multiple terminal records.")
                if record.get("type") == "final":
                    reply = AgentReply.model_validate(record["reply"])
                    if reply.task_id != packet["task"]["task_id"]:
                        raise ValueError("Role returned a reply for another task.")
                    final = record
                    save(directory / "final.json", record)
                    continue
                if set(record) != {"type", "messages", "schema", "budget"} or record["type"] != "model_request":
                    raise ValueError("Unknown worker request.")
                requests += 1
                save(directory / f"call-{requests:02d}-request.json", record)
                if client.fatal or client.calls - before >= cap:
                    budget_denials += 1
                    result = ModelResult(ok=False, error=ErrorInfo(
                        code="BUDGET_EXCEEDED" if not client.fatal else "MODEL_ERROR",
                        message="No further provider attempts available for this phase.", recoverable=False),
                        provider="hkgai", model=client.model)
                else:
                    result = client.generate_json(record["messages"], record["schema"],
                                                  Budget.model_validate(record["budget"]))
                value = result.model_dump(mode="json")
                save(directory / f"call-{requests:02d}-result.json", value)
                _send(process, value)
            if process.wait(timeout=5) != 0 or final is None:
                raise RuntimeError("Production worker did not produce a final action; see worker-stderr.txt.")
        finally:
            if process.poll() is None:
                process.kill()
            process.wait()
            reader.join(timeout=5)
            process.stdin.close()
            process.stdout.close()
    reply = final["reply"]
    summary = {"kind": reply["kind"], "prompt_version": final["prompt_version"],
               "http_attempts": client.calls - before, "phase_attempt_cap": cap, "model_requests": requests,
               "denied_requests": budget_denials, "elapsed_seconds": round(time.monotonic() - started, 3),
               "provider_fatal": client.fatal}
    if reply["kind"] in {"fail", "ask_human"}:
        summary["detail"] = reply["payload"]
    if reply["kind"] == "tool":
        summary["tool"] = reply["payload"]["tool_name"]
    save(directory / "execution.json", summary)
    return final, summary


def assess_review(final, artifact):
    reply = AgentReply.model_validate(final["reply"])
    if reply.kind != "submit" or reply.payload.result_type != "review":
        return None
    # Blocked is a valid abstention; a completed judgment must name these exact bytes.
    if reply.payload.verdict != "blocked" and reply.payload.reviewed_artifacts != [
            ArtifactRef.model_validate(artifact["artifact_ref"])]:
        raise ValueError("Reviewer verdict does not bind the assigned artifact.")
    return reply.payload.verdict


def tool_receipt(action, case, artifact, step):
    """Execute requests only against the supplied index, source bodies and assigned file."""
    name, args = action["tool_name"], action["arguments"]
    req = "local-" + str(step)
    local = case.get("source_mode") == "local_only"
    sources = [] if local else [row.payload["data"] for row in source_context(case).observations]
    data = None
    if local and name in {"search.fetch", "search.query"}:
        raise RuntimeError("Local-only agent requested web access.")
    if local and name == "files.read" and args.get("path") in case.get("files", {}):
        data = case["files"][args["path"]]
    elif name == "files.read" and artifact and args.get("path") == "research.md":
        raw = Path(artifact["path"]).read_bytes()
        if digest(raw) != artifact["artifact_ref"]["sha256"]:
            raise ValueError("Assigned file changed during observation.")
        data = {"path": "research.md", "artifact_ref": artifact["artifact_ref"], "text": raw.decode()}
    elif name == "search.fetch":
        for source in sources:
            selectors = {k: args[k] for k in ("source_id", "url") if k in args}
            if selectors and all(source[k] == v for k, v in selectors.items()):
                start, size = args.get("offset", 0), args.get("max_chars", 24000)
                if type(start) is int and type(size) is int and 0 <= start < len(source["text"]) and size > 0:
                    window = source["text"][start:start + size]
                    if "max_bytes" in args and type(args["max_bytes"]) is int and args["max_bytes"] >= 0:
                        window = window.encode()[:args["max_bytes"]].decode(errors="ignore")
                    data = {**source, "text": window, "offset": start, "sha256": digest(window.encode()),
                            "truncated": source["truncated"] or window != source["text"],
                            "backend": "supplied_snapshot", "network_used": False}
                break
    elif name == "search.query":
        query = str(args.get("query", ""))
        tokens = set(re.findall(r"[\w]{2,}", query.casefold()))
        matches = []
        for source in sources:
            host = urlsplit(source["url"]).hostname
            domains = args.get("domains", [])
            if domains and not any(host == d or host.endswith("." + d) for d in domains):
                continue
            content = (source["title"] + " " + source["text"]).casefold()
            rank = sum(t in content for t in tokens)
            if rank:
                matches.append((rank, {k: source[k] for k in ("url", "title", "source_id")}))
        matches.sort(key=lambda pair: -pair[0])
        results = [row for _, row in matches[:args.get("max_results", 5)]]
        data = {"query": query, "sources": results, "coverage": "supplied_snapshot_index_only",
                "search_status": "found" if results else "no_relevant_results", "network_used": False}
    if data is not None:
        return observation(req, req + "-event", {**data, "tool_name": name})
    error = ToolResult(request_id=req, ok=False, data={"tool_name": name},
                       error=ErrorInfo(code="NOT_FOUND", message="Requested resource is unavailable in the supplied case."))
    return Observation(request_id=req, type="tool", status="error", payload=error.model_dump(mode="json"),
                       evidence_event_ids=[req + "-event"])


def run_stage(packet, client, cap, directory, case, artifact=None):
    initial = client.calls
    started = time.monotonic()
    directory.mkdir()
    steps = []
    resumed_rejection = False
    while True:
        final, summary = execute(packet, client, cap - (client.calls - initial),
                                 directory / f"step-{len(steps) + 1:02d}")
        steps.append(summary)
        reply = final["reply"]
        state = reply["resume_state"]
        if (case.get("source_mode") == "local_only" and packet["phase"] == "generate"
                and reply["kind"] == "fail" and reply["payload"].get("recoverable")
                and not resumed_rejection and not client.fatal and client.calls - initial < cap
                and packet["context"]["remaining_budget"]["steps_remaining"] > 1
                and (state.get("pending_research_revision") or state.get("action_validation_recovery")
                     or state.get("pending_research_audit"))):
            context = AgentContext.model_validate(packet["context"])
            context.resume_state = state
            context.remaining_budget.steps_remaining -= 1
            packet = {**packet, "context": context.model_dump(mode="json")}
            summary["resumed_with_validation_feedback"] = True
            resumed_rejection = True
            continue
        if reply["kind"] != "tool" or reply["payload"]["tool_name"] not in {"files.read", "search.query", "search.fetch"}:
            break
        receipt = tool_receipt(reply["payload"], case, artifact, len(steps))
        summary["tool_result"] = receipt.model_dump(mode="json")
        if client.fatal or client.calls - initial >= cap or len(steps) >= cap:
            summary["continuation_unavailable"] = True
            break
        context = AgentContext.model_validate(packet["context"])
        context.observations.append(receipt)
        context.resume_state = reply["resume_state"]
        context.remaining_budget.steps_remaining -= 1
        packet = {**packet, "context": context.model_dump(mode="json")}
    save(directory / "final.json", final)
    aggregate = {**summary, "http_attempts": client.calls - initial, "phase_attempt_cap": cap,
                 "model_requests": sum(s["model_requests"] for s in steps),
                 "denied_requests": sum(s["denied_requests"] for s in steps), "steps": steps,
                 "elapsed_seconds": round(time.monotonic() - started, 3)}
    save(directory / "execution.json", aggregate)
    return final, aggregate, packet


def group_history(case, root):
    if not case["id"].endswith("t2"):
        return None
    prior = root.parent / (case["id"][:-1] + "1")
    if not (prior / "summary.json").exists():
        return None
    history = {"previous_case_id": prior.name}
    for stage in ("researcher", "review-generated"):
        path = prior / stage / "final.json"
        if path.is_file():
            reply = json.loads(path.read_bytes())["reply"]
            history[stage] = {**{"kind": reply["kind"]}, **{k: str(value)[:1000]
                for k, value in reply["payload"].items() if k in {"summary", "verdict", "question", "tool_name", "message"}}}
    lineage = prior / "version-1" / "lineage.json"
    if lineage.exists():
        row = json.loads(lineage.read_bytes())
        raw = (prior / "version-1" / "research.md").read_bytes()
        if not row["accepted"] or digest(raw) != row["artifact_ref"]["sha256"]:
            raise ValueError("Earlier report does not match its accepted write.")
        history["research_report_sha256"] = digest(raw)
        history["research_report_excerpt"] = raw.decode("utf-8")[:2500]
    return history


def run_case(case, root, as_of, cap, client, score_case):
    started = time.monotonic()
    stages = {}
    history = group_history(case, root)
    packet = packet_for(case, "researcher", as_of, history=history)
    # Reserve the normal two-call Reviewer path for a generated report or the independent control.
    author_cap = max(0, min(6, cap - 4)) if cap > 10 else max(0, min(4, cap - 2))
    artifact = None
    if author_cap:
        final, stages["researcher"], packet = run_stage(packet, client, author_cap, root / "researcher", case)
        artifact = deliver(root, final, packet)
        text = Path(artifact["path"]).read_bytes().decode("utf-8") if artifact else ""
        stages["researcher"].update(accepted_write=bool(artifact),
            score=score_case(case, "researcher", text=text, delivered=bool(artifact)))
    else:
        stages["researcher"] = {"skipped": "budget_reserved_for_review", "accepted_write": False}
    control = control_artifact(root, case)
    for stage, report in (("review-generated", artifact), ("review-control", control)):
        if not report:
            stages[stage] = {"skipped": "no_accepted_research_write"}
            continue
        remaining = cap - client.calls
        if client.fatal or remaining < 1:
            stages[stage] = {"skipped": "provider_fatal" if client.fatal else "attempt_cap_exhausted"}
            continue
        final, summary, _ = run_stage(packet_for(case, stage, as_of, report, history), client,
                                      min(remaining, 3), root / stage, case, report)
        verdict = assess_review(final, report)
        summary.update(verdict=verdict, reviewed_artifact=report["artifact_ref"])
        if stage == "review-control":
            summary["expected_verdict"] = case["expected_verdict"]
            summary["score"] = score_case(case, "reviewer",
                text=json.dumps(final["reply"]["payload"], ensure_ascii=False),
                verdict=verdict, delivered=verdict is not None)
        stages[stage] = summary
    result = {"case_id": case["id"], "model": client.model, "http_attempts": client.calls,
              "previous_task_context": history,
              "attempt_cap": cap, "provider_fatal": client.fatal,
              "elapsed_seconds": round(time.monotonic() - started, 3), "stages": stages}
    save(root / "summary.json", result)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path, help="Separate output directory for this model/run.")
    parser.add_argument("--case", dest="case_ids", action="append", help="Repeat to select more than one case.")
    parser.add_argument("--teacher", type=Path, help="Directory containing the original teacher scenario folders.")
    parser.add_argument("--as-of", type=date.fromisoformat, default=date.today())
    parser.add_argument("--max-calls", type=int, default=10)
    parser.add_argument("--prepare", action="store_true", help="Validate public packets without model credentials or calls.")
    args = parser.parse_args(argv)
    if args.max_calls < 1:
        parser.error("A positive request budget is required.")
    from mid_hkgai_cases import load_cases, score_case

    cases = load_cases(teacher_root=args.teacher) if args.teacher else load_cases()
    if args.case_ids:
        requested = set(args.case_ids)
        cases = [case for case in cases if case["id"] in requested]
        if requested != {case["id"] for case in cases}:
            parser.error("Unknown case ID.")
    args.output.mkdir(parents=True, exist_ok=True)
    paths = [args.output.resolve() / case["id"] for case in cases]
    if any(path.exists() for path in paths):
        parser.error("A selected case already exists in this output directory. Existing trial results are immutable.")
    for case, path in zip(cases, paths):
        path.mkdir()
        as_of = args.as_of.isoformat()
        save(path / "manifest.json", {"case_id": case["id"], "teacher_goal": case["teacher_goal"],
            "as_of": as_of, "max_http_attempts": args.max_calls, "prepare_only": args.prepare,
            "sources": [{**{key: val for key, val in source.items() if key != "text"},
                         "body_bytes": len(source["text"].encode()), "body_sha256": digest(source["text"].encode())}
                        for source in case["sources"]]})
        if args.prepare:
            save(path / "researcher-input.json", packet_for(case, "researcher", as_of))
            save(path / "control-input.json", packet_for(case, "review-control", as_of, control_artifact(path, case)))
            print(f'Prepared {case["id"]}', flush=True)
            continue
        from mid_hkgai_client import Client
        client = Client.from_env(path, args.max_calls)
        result = run_case(case, path, as_of, args.max_calls, client, score_case)
        print(json.dumps({"case": case["id"], "model": client.model, "attempts": client.calls,
                          "accepted_write": result["stages"]["researcher"].get("accepted_write"),
                          "generated_review": result["stages"]["review-generated"].get("verdict"),
                          "control_review": result["stages"]["review-control"].get("verdict")}), flush=True)
        if client.fatal:
            return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
