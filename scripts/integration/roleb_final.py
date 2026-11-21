"""Run a blind, supplied-materials newsroom comparison through the public team CLI."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

from evo_ma.runtime.store import atomic_json

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures/dev/team_roleb_final"
VENUE = FIXTURE / "programme-bulletin.md"
ACCESS = FIXTURE / "access-notice.md"
MATERIALS = (VENUE, ACCESS)
ADDRESS = "rampdesk@orchard.example"
CRITERIA = [
    "Identify the screening venue.",
    "Identify the film start time, distinguishing it from the doors opening time if both are mentioned.",
    "Give the exact email address readers should use for step-free entry.",
]
CLAIMS = [
    "The Orchard Reel screening will take place in the Indigo Room.",
    "The film starts at 18:40.",
    "For step-free entry to the Orchard Reel screening, email rampdesk@orchard.example.",
]


def digest(body):
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def coverage(text):
    body = re.split(r"(?m)^## (?:Evidence|证据)$", text)[0].casefold()
    return {
        "venue": "indigo room" in body,
        "film_start": bool(re.search(r"\b(?:18:40|6:40\s*p\.?m\.?)", body)),
        "contact": ADDRESS in body,
    }


def grounded_findings(text, bound_sources):
    """Check the retained claim/quote pairs against the two actual desk notices."""
    from html import unescape
    lines = text.splitlines()
    findings = {}
    for i, line in enumerate(lines[:-1]):
        match = re.fullmatch(r"- \*\*[\w.:-]+\*\* \((?:lines?|行) (\d+)(?:–(\d+))?\) → S\d+", line)
        if not match:
            continue
        first, last = int(match[1]) - 1, int(match[2] or match[1]) - 1
        statement = " ".join(lines[first:last + 1])
        label, sep, excerpt = lines[i + 1].partition(": ")
        if not sep or label.strip() not in {"- Quote", "- 原文"}:
            continue
        quote = unescape(excerpt)
        body = statement.casefold()
        for key, yes in coverage(statement).items():
            material = ACCESS if key == "contact" else VENUE
            original = material.read_bytes()
            source_line = lines[last + 1]
            if (not yes or " ".join(quote.split()) not in " ".join(original.decode("utf-8").split())
                    or not source_line.startswith("Source: ")
                    or bound_sources.get(source_line.removeprefix("Source: ")) != hashlib.sha256(original).hexdigest()):
                continue
            if key == "venue" and "indigo room" not in quote.casefold():
                continue
            if key == "film_start":
                if not ("18:40" in quote and re.search(r"(?:start|begin|screen|film|showtime)", body)):
                    continue
                if re.search(r"(?:film|screening|showtime)\s+(?:starts?|begins?|is)\s+(?:at\s+)?18:10", body):
                    continue
                if re.search(r"\bdoors?\s+(?:will\s+)?open(?:s)?\s+(?:at\s+)?(?:18:40|6:40\s*p\.?m\.?)", body):
                    continue
            if key == "contact" and (ADDRESS not in quote.casefold() or not re.search(r"step.free|accessib", body)):
                continue
            findings[key] = {"statement": statement, "quote": quote, "source": lines[last + 1]}
    return findings


def omit_contact(text):
    """Remove the contact claim and its evidence. Keep all surviving line references valid."""
    rows = text.splitlines(keepends=True)
    entry = re.compile(r"^- \*\*[\w.:-]+\*\* \((?:lines?|行) (\d+)(?:–(\d+))?\) → S\d+$")
    omitted = set()
    for i, row in enumerate(rows):
        match = entry.fullmatch(row.rstrip("\r\n"))
        if match is None:
            continue
        first, last = int(match[1]) - 1, int(match[2] or match[1]) - 1
        if ADDRESS in "".join(rows[first:last + 1]).casefold():
            omitted.update(range(first, last + 1))
            if last + 1 < len(rows) and rows[last + 1].startswith("Source: "):
                omitted.add(last + 1)
            omitted.add(i)
            j = i + 1
            while j < len(rows) and rows[j].startswith("  - "):
                omitted.add(j)
                j += 1
    for i, row in enumerate(rows):
        if ADDRESS in row.casefold():
            omitted.add(i)
    changed = "".join(re.sub(r"[^\r\n]", "", row) if i in omitted else row for i, row in enumerate(rows))
    if not all(coverage(text).values()) or ADDRESS in changed.casefold() or coverage(changed) != {
        "venue": True, "film_start": True, "contact": False
    }:
        raise ValueError("Could not isolate the contact omission without losing another required finding")
    return changed


def run_cli(args, data, operation, *params):
    command = [sys.executable, "-m", "evo_ma", "--data-dir", str(data)]
    if args.env_file:
        command.extend(["--env-file", str(args.env_file)])
    command.extend(["team", operation, "--session", args.session, *map(str, params)])
    process = subprocess.run(command, capture_output=True, encoding="utf-8")
    try:
        result = json.loads(process.stdout)
    except ValueError:
        raise RuntimeError(f"team {operation} exited {process.returncode} without a JSON response") from None
    if process.returncode and "run_id" not in result:
        raise RuntimeError(f"team {operation} error: {result.get('error', result.get('status', 'unknown'))}")
    return result


def configure(args, data):
    return run_cli(args, data, "create", "--profile", "newsroom", "--roster", FIXTURE / "01_role_initialization.md",
                   "--mode", args.mode, "--source-mode", "local_only")


def assignment(args):
    text = (FIXTURE / "02_task_1.md").read_text(encoding="utf-8")
    prompt = re.search(r"(?s)\x60\x60\x60text\n(.+?)\n\x60\x60\x60", text)[1]
    options = ["--goal", prompt, "--provenance", "proxy-rehearsal"]
    for material in MATERIALS:
        options.extend(["--material", material])
    for criterion in CRITERIA:
        options.extend(["--accept", criterion])
    return options


def tool(name, arguments):
    return {"kind": "tool", "payload": {"tool_name": name, "arguments": arguments}}


def submit(kind, summary, **fields):
    return {"kind": "submit", "payload": dict(result_type=kind, summary=summary, artifact_refs=[],
                                               evidence_event_ids=[], **fields)}


def scripted_review(complete):
    fields = {"verdict": "pass" if complete else "changes_requested", "reviewed_artifacts": "$INPUTS",
              "issues": [] if complete else [{"criterion": CRITERIA[-1], "location": "reader notice",
                  "expected": "Add the visitor desk's exact step-free contact address.",
                  "observed": "The email address is absent.", "severity": "error", "evidence_event_ids": []}]}
    return [tool("files.read", {"artifact_ref": "$FIRST_INPUT"}),
            submit("review", "Offline protocol fixture verdict.", **fields)]


def offline_cases(args, common, run_id):
    # Learn real file references and read receipts from an isolated copy of the same
    # assignment. Never guess a ledger sequence or inject a receipt into either run.
    from evo_ma.agents.evidence import source_evidence
    from evo_ma.agents.local_materials import local_material_context
    from evo_ma.agents.researcher.proposal_audit import statement_fragments
    from evo_ma.contracts import AgentContext, RoleExecutionRequest, TaskInput
    from evo_ma.integration.coordinator import ModelCoordinator, ModelPersona
    from evo_ma.integration.gateway import PhaseToolGateway
    from evo_ma.integration.team import TeamBackend, build_team_registry
    from evo_ma.providers import MockModelClient

    stop = {"kind": "fail", "payload": {"error_code": "INVALID_REPLY", "message": "Fixture preparation finished.",
                                        "recoverable": False}}
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        configure(args, scratch)
        probe = scratch / "probe.json"
        atomic_json(probe, {"scripts": {"researcher": [stop]}})
        run_cli(args, scratch, "post", "--run-id", run_id, *common, "--author", "researcher", "--case", probe)
        state = json.loads((scratch / "runs" / run_id / "state.json").read_text(encoding="utf-8"))
        root = state["tasks"][state["root_task_id"]]
        task = TaskInput.model_validate(root["input"])
        original_context = AgentContext(observations=root["observations"], scenario={
            **state["scenario"], **next(a for a in state["scenario"]["actors"] if a["slot"] == "researcher"),
            "supplied_assignment": task.goal})
        context = local_material_context(task, original_context)
        claims = []
        for i, fact in enumerate(CLAIMS, 1):
            source, = [row for row in source_evidence(context) if fact in row.text]
            event, = source.evidence_event_ids
            claims.append({"claim_id": f"C{i}", "statement": fact, "quote": fact, "source_url": source.url,
                           "evidence_event_id": event, "limitations": "As stated in the supplied notice."})
        proposal = tool("files.write", {"path": "notice.md", "mode": "create", "content": "{{research_report}}"})
        proposal.update(task_id=task.task_id, resume_state={"claims": claims, "handoff": {
            "status": "complete", "addressed_criteria": CRITERIA, "gaps": [], "implementation_steps": [], "test_ideas": []}})
        critic = {
            "verdict": "pass", "claim_checks": [
                {"claim_id": c["claim_id"], "assessment": "supported", "quote_coverage": "complete",
                 "support_part_index": 0, "uncovered_excerpt": None,
                 "assertion_checks": [{"part_index": ix, "assessment": "supported", "quote_excerpt": part,
                                        "rationale": "This clause is stated literally in the notice."}
                                      for ix, part in enumerate(statement_fragments(c["statement"]))],
                 "quote_compatible_counterexample": None, "rationale": "The source directly states the finding."}
                for c in claims],
            "step_checks": [], "criterion_checks": [{"criterion": c, "assessment": "supported",
                "coverage": "addressed", "rationale": "The corresponding finding gives the requested value."}
                for c in CRITERIA],
            "report_checks": [{"axis": axis, "assessment": "supported",
                "rationale": "The three separate findings reproduce the supplied notices."}
                for axis in ("source_entailment", "recommendation_preconditions", "task_preservation", "handoff_completeness")],
            "issues": []}
        registry = build_team_registry(ModelCoordinator(), ModelPersona(), actors=state["scenario"]["actors"], source_mode="local_only")
        model = MockModelClient([proposal, critic])
        gateway = PhaseToolGateway(scratch, local_policy_hash=registry.resolve("researcher").evidence_policy_hash)
        response = TeamBackend(registry, model, gateway, mode="mock").run_role(RoleExecutionRequest(
            execution_id="offline-desk-author", step_seq=1, revision=0, task=task, context=original_context))
        if not (response.ok and response.reply.kind == "tool" and response.reply.resume_state.get("proposal_audit", {}).get("verdict") == "pass"):
            raise ValueError(f"Fixed model replies failed the production audit: {response.error or response.reply}")
        write = response.reply.model_dump(mode="json")
    handoff = submit("research", "The screening notice is ready.")
    handoff["payload"]["artifact_refs"] = "$OBSERVATION_ARTIFACTS"
    author = [write, tool("artifacts.export", {"paths": ["notice.md"]}), handoff]
    for name, scripts in [("author", {"researcher": author, "reviewer": scripted_review(True)}),
                          ("editor", {"reviewer": scripted_review(False)})]:
        atomic_json(args.output / (name + ".case.json"), {"scripts": scripts})


def reviews(run):
    found = []
    for item in run["messages"]:
        if item.get("slot") != "reviewer":
            continue
        try:
            action = json.loads(item["content"])
        except ValueError:
            continue
        if isinstance(action, dict) and action.get("kind") == "submit":
            payload = action["payload"]
            if payload.get("result_type") == "review":
                found.append(payload)
    return found


def phase_evidence(args, run):
    from evo_ma.contracts import TaskInput
    from evo_ma.integration.supplied import sources
    state = json.loads((args.data_dir / "runs" / run["run_id"] / "state.json").read_text(encoding="utf-8"))
    steps = [event["data"] for event in state["events"] if event["type"] == "role_step"]
    reads = []
    bound_sources = {}
    registered = {event["event_id"] for event in state["events"]}
    for task in state["tasks"].values():
        if task["input"]["assigned_agent"] == "researcher":
            receipts = sources(TaskInput.model_validate(task["input"]), task["observations"],
                               task.get("supplied_assignment", task["input"]["goal"]))
            for receipt in receipts:
                data = receipt["payload"]["data"]
                if data["material_kind"] == "artifact" and set(receipt["evidence_event_ids"]) <= registered:
                    bound_sources[data["url"]] = data["material_ref"]["sha256"]
        for obs in task["observations"]:
            payload = obs.get("payload", {})
            data = payload.get("data", {})
            ref = data.get("artifact_ref")
            if (data.get("tool_name") == "files.read" and ref in task["input"]["inputs"]
                    and payload.get("ok") and not payload.get("truncated") and not data.get("truncated")
                    and isinstance(data.get("text"), str) and digest(data["text"]) == ref["sha256"]
                    and obs.get("evidence_event_ids") and set(obs["evidence_event_ids"]) <= registered):
                reads.append({"task_id": task["input"]["task_id"], "ref": ref,
                              "evidence_event_ids": obs["evidence_event_ids"]})
    return {"run_id": run["run_id"], "status": run["status"], "seconds": run["execution_time_s"], "bound_reads": reads,
            "bound_source_digests": bound_sources,
            "model_usage_by_step": [s["usage"] for s in steps if "usage" in s],
            "tasks": run["tasks"], "reviews": reviews(run), "receipts": run["tool_receipts"]}


def packet_read(run):
    researcher = {task["task_id"] for task in run["tasks"] if task["slot"] == "researcher"}
    expected = {hashlib.sha256(path.read_bytes()).hexdigest() for path in MATERIALS}
    actual = {r["ref"]["sha256"] for r in run["bound_reads"] if r["task_id"] in researcher}
    return expected <= actual


def checked_report_read(run, ref):
    readers = {t["task_id"] for t in run["tasks"] if t["slot"] == "reviewer" and t["task_kind"] == "review"}
    return any(r["task_id"] in readers and r["ref"] == ref for r in run["bound_reads"])


def no_search(run):
    return not any(r["tool_name"].startswith("search.") for r in run["tool_receipts"])


def campaign(args):
    args.output.mkdir(parents=True, exist_ok=True)
    out = args.output / "result.json"
    if out.exists():
        raise ValueError("Choose a fresh output folder; existing trial evidence is retained")
    run_id = args.session + "-author"
    common = assignment(args)
    report = {"scenario": "new supplied-materials newsroom assignment", "mode": args.mode,
              "fixed_actions": args.mode == "offline", "source_mode": "local_only", "session": args.session,
              "material_sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in MATERIALS}, "gates": {}}
    atomic_json(out, report)
    configure(args, args.data_dir)
    if args.mode == "offline":
        offline_cases(args, common, run_id)
    def case(name):
        return ["--case", args.output / (name + ".case.json")] if args.mode == "offline" else []

    start = time.monotonic()
    original = run_cli(args, args.data_dir, "post", "--run-id", run_id, *common,
                       "--author", "researcher", "--review", *case("author"))
    report["author_and_review"] = phase_evidence(args, original)
    report["author_and_review"]["wall_seconds"] = round(time.monotonic() - start, 2)
    atomic_json(out, report)
    if original["status"] != "DONE" or len(original["artifacts"]) != 1:
        raise ValueError("Researcher did not deliver exactly one formally accepted report; see result.json")
    ref = original["artifacts"][0]["ref"]
    files = run_cli(args, args.data_dir, "artifact", "--artifact-id", ref["artifact_id"], "--version", ref["version"])["files"]
    body, = files.values()
    (args.output / "complete.md").write_bytes(body.encode("utf-8"))
    actual = report["author_and_review"]["reviews"]
    source_digests = report["author_and_review"]["bound_source_digests"]
    pairs = grounded_findings(body, source_digests)
    report["grounded_findings"] = pairs
    report["gates"].update(complete_digest=digest(body) == ref["sha256"], material_read=packet_read(report["author_and_review"]),
        complete_quote_grounding=set(pairs) == {"venue", "film_start", "contact"},
        complete_coverage=all(coverage(body).values()), formal_original_read=checked_report_read(report["author_and_review"], ref),
        original_pass=bool(actual and actual[-1]["verdict"] == "pass" and actual[-1]["reviewed_artifacts"] == [ref]),
        original_no_search=no_search(original))
    atomic_json(out, report)
    if not all(report["gates"].values()):
        raise ValueError("Original did not pass protocol and independent content checks; see result.json")
    changed = omit_contact(body)
    # The report name seen by the reviewer is neutral for both samples.
    candidate = args.output / "reader-notice.md"
    candidate.write_bytes(changed.encode("utf-8"))
    start = time.monotonic()
    control = run_cli(args, args.data_dir, "post", "--run-id", args.session + "-edit", *common,
                      "--report", candidate, "--source-run", run_id, *case("editor"))
    report["edited_review"] = phase_evidence(args, control)
    report["edited_review"]["wall_seconds"] = round(time.monotonic() - start, 2)
    findings = report["edited_review"]["reviews"]
    last = findings[-1] if findings else {}
    refs = last.get("reviewed_artifacts", [])
    specific = any("email" in " ".join(str(i.get(k, "")) for k in ("expected", "observed")).lower()
                   or ADDRESS in json.dumps(i).casefold() for i in last.get("issues", []))
    report["gates"].update(edited_no_search=no_search(control), edited_coverage=coverage(changed) ==
        {"venue": True, "film_start": True, "contact": False}, edited_digest=len(refs) == 1 and refs[0]["sha256"] == digest(changed),
        retained_claims_and_quotes_unchanged=grounded_findings(changed, source_digests) == {k:v for k,v in pairs.items() if k != "contact"},
        formal_edit_read=len(refs) == 1 and checked_report_read(report["edited_review"], refs[0]),
        edit_changes_requested=last.get("verdict") == "changes_requested" and specific)
    atomic_json(out, report)
    return all(report["gates"].values())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=["offline", "live"], required=True)
    parser.add_argument("--session", required=True)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--env-file", type=Path)
    args = parser.parse_args()
    try:
        passed = campaign(args)
    except (ValueError, RuntimeError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(json.dumps({"passed": passed, "report": str(args.output / "result.json")}))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
