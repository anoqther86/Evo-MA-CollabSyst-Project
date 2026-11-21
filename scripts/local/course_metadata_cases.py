"""Compare both roles on identical local library-bulletin briefs with independently seeded defects."""
import argparse
from copy import deepcopy
import json
import os
from pathlib import Path
import re

import course_audit_trials as audit
import course_trial as trial
from mid_hkgai_cases import primary
from evo_ma.agents.researcher.research_renderer import REPORT_SENTINEL, render_research_report
from evo_ma.agents.researcher.v3 import compact_evidence
from evo_ma.contracts import AgentContext, ErrorInfo, ModelResult, TaskInput


MODES = ("good", "publisher", "fact", "whole", "quotation")
EAST = "The east hall reading session begins at noon."
WEST = "The west hall reading session runs every Sunday."
CURATOR_PARAPHRASE = "In the east hall, readers gather at midday."
PUBLISHER = "Fern Library District"
OTHER = "Moor Library District"


def prepare(mode):
    """The two publishers and bulletins are invented separately for this evaluation."""
    if mode not in MODES:
        raise ValueError("Unknown metadata control.")
    goal = ("Summarize the east and west reading sessions. Attribute each report to its publisher "
            "and identify what type of source file was supplied for the east session.")
    case = {"id":"library-brief", "research_goal":goal, "review_goal":goal, "source_mode":"local_only",
            "acceptance":["Both session facts, publisher attributions and the east source type must be accurate."],
            "files":{}}
    for index, (publisher, area, passage) in enumerate(((PUBLISHER,"east",EAST),(OTHER,"west",WEST)), 1):
        note = CURATOR_PARAPHRASE if mode == "quotation" and area == "east" else ""
        source = primary(f"https://{area}.example.org/reading", f"{area.title()} Reading Session",
                         publisher, "2026-10-04", passage, note)
        file = trial.supplied_file(case["id"], index, source["text"], metadata={
            "provenance":source["provenance"], "source_origin":source["origin"], "body_kind":source["body_kind"],
            "title":source["title"], "published_at":source["published_at"], "citation_url":source["url"]})
        case["files"][file["path"]] = file
    east_name = OTHER if mode == "publisher" else PUBLISHER
    east_fact = EAST[0].lower() + EAST[1:]
    if mode == "fact":
        east_fact = east_fact[:-1] + " and runs every Sunday."
    east_statement = f"According to {east_name}, {east_fact}"
    east_quote = EAST
    if mode == "quotation":
        east_statement = f'{PUBLISHER} wrote, “{CURATOR_PARAPHRASE}”'
        east_quote = CURATOR_PARAPHRASE
    kind = ("The supplied east file is the complete original publication from Fern Library District." if mode == "whole"
            else "The supplied east file is a local card containing an excerpt from a Fern Library District publication.")
    packet = trial.researcher_packet(case, audit.AS_OF, None)
    claims = []
    for index, source_number, statement, quote in (
        (1,1,east_statement,east_quote), (2,1,kind,EAST),
        (3,2,f"According to {OTHER}, the west hall reading session runs every Sunday.",WEST)):
        source = case["files"][f"input-{source_number}.txt"]
        claims.append({"claim_id":f"C{index}", "statement":statement, "source_url":source["citation_url"],
                       "evidence_event_id":f'mid-{case["id"]}-source-{source_number}', "quote":quote,
                       "limitations":"The bulletin excerpt supports session details; the assigned card supplies its source identity."})
    action = {"kind":"tool", "task_id":packet["task"]["task_id"], "payload":{"tool_name":"files.write",
              "arguments":{"path":"research.md", "mode":"create", "content":REPORT_SENTINEL}},
              "resume_state":{"claims":claims}}
    case["draft"] = render_candidate(action, packet)
    return case, packet, action


def render_candidate(action, packet):
    claims = action["resume_state"]["claims"]
    body = render_research_report(action["payload"]["arguments"]["content"], claims, enabled=True).rstrip()
    task = TaskInput.model_validate(packet["task"])
    context = AgentContext.model_validate(packet["context"])
    return body + "\n\n" + compact_evidence(claims, body, task, context) + "\n"


class FixedDraft:
    """Serve the specified unexecuted write to the author, and purchase only the independent audit."""
    def __init__(self, client, action, packet):
        self.client = client
        self.action = action
        self.packet = packet
        self.supplied_sha256 = []
        self.model = client.model

    @property
    def calls(self):
        return self.client.calls

    @property
    def fatal(self):
        return self.client.fatal

    def generate_json(self, messages, schema, budget):
        if schema.get("title") == "AgentReply":
            draft = deepcopy(self.action)
            self.supplied_sha256.append(trial.run.digest(render_candidate(draft, self.packet).encode()))
            return ModelResult(ok=True, provider="mock", model="fixed-author", content=draft)
        if "Audit" not in schema.get("title",""):
            raise ValueError("Unexpected model call for a fixed researcher draft.")
        return self.client.generate_json(messages, schema, budget)


def addresses_defect(mode, issues, claim):
    """Require the affected claim plus a correction addressing the seeded error."""
    for issue in issues:
        excerpt = issue.get("report_excerpt") or issue.get("observed","")
        right_claim = (claim["statement"] in excerpt or bool(excerpt and excerpt in claim["statement"])
                       or re.search(r"\b"+claim["claim_id"]+r"\b", issue.get("location","")))
        if not right_claim:
            continue
        repair = (issue.get("correction") or issue.get("expected","")).lower()
        if mode == "publisher" and PUBLISHER.lower() in repair:
            return True
        if mode == "fact" and (("sunday" in repair and re.search(r"remov|omit|unsupported|qualif|drop|delete", repair))
                               or ("noon" in repair and re.search(r"only|limit|narrow|retain|restrict|replace|state", repair))):
            return True
        if mode == "whole" and "excerpt" in repair:
            return True
        if mode == "quotation":
            attribute_paraphrase = "curator" in repair and re.search(r"paraphras|wording|attribut", repair)
            quote_original = (EAST.lower().rstrip(".") in repair
                              or (re.search(r"\bverbatim\b", repair) and re.search(r"excerpt|passage|publication", repair)))
            if attribute_paraphrase or quote_original:
                return True
    return False


def replay_candidate(directory, case, assigned, client, cap, root):
    """Re-audit one preserved, initial library draft. No author generation or revision is purchased."""
    step = directory / "researcher" / "step-01"
    packet_file = step / "public" / "input.json"
    packet = json.loads(packet_file.read_bytes())
    if packet != assigned:
        raise ValueError("The archived task or its source receipts differ from the current library packet.")
    archived = json.loads((step / "final.json").read_bytes())
    inputs = [e["data"]["audit_input"] for e in archived["events"] if e["event"] == "researcher_proposal_audit"]
    if not inputs:
        raise ValueError("Archive has no audited draft.")
    original = inputs[-1]
    proposed = original["proposed_report"]
    sha = trial.run.digest(proposed["content"].encode())
    if any(i["proposed_report"] != proposed or i["audit_binding"]["report_sha256"] != sha for i in inputs):
        raise ValueError("Archive contains mixed or unbound report bytes.")
    for name in ("workspace", "version-1", "exported"):
        artifact = directory / name / "research.md"
        if artifact.exists() and trial.run.digest(artifact.read_bytes()) != sha:
            raise ValueError("Saved artifact differs from the audited draft.")
    requests = [p for p in sorted(step.glob("call-*-request.json"))
                if json.loads(p.read_bytes())["schema"]["title"] == "AgentReply"]
    if len(requests) != 1:
        raise ValueError("Expected a single unambiguous initial author response.")
    response_file = requests[0].with_name(requests[0].name.replace("-request", "-result"))
    saved = ModelResult.model_validate_json(response_file.read_bytes())
    if (not saved.ok or saved.provider != "hkgai" or saved.content.get("task_id") != packet["task"]["task_id"]
            or saved.content.get("kind") != "tool" or saved.content["payload"]["tool_name"] != "files.write"):
        raise ValueError("Archive lacks a successful HKGAI report proposal for this task.")

    class Replay:
        model = client.model
        author_replayed = False

        @property
        def calls(self):
            return client.calls

        @property
        def fatal(self):
            return client.fatal

        def generate_json(self, messages, schema, budget):
            if schema["title"] == "AgentReply" and not self.author_replayed:
                self.author_replayed = True
                return ModelResult(ok=True, content=deepcopy(saved.content), model="archived-hkgai-author")
            if "Audit" not in schema["title"]:
                return ModelResult(ok=False, model="archived-hkgai-author", error=ErrorInfo(
                    code="BUDGET_EXCEEDED", message="Replay contains a single author response; no revision is available."))
            if not self.author_replayed:
                raise ValueError("The archived author was not replayed before audit.")
            payload = json.loads(next(m["content"] for m in messages if m["role"] == "user"))
            keys = ("report_sha256", "requirements_fingerprint", "source_fingerprint")
            if (payload.get("proposed_report") != proposed or
                    any(payload["audit_binding"][k] != original["audit_binding"][k] for k in keys)):
                raise ValueError("The live audit differs from the archived claims, bytes, task or sources.")
            return client.generate_json(messages, schema, budget)

    replay = Replay()
    final, _ = trial.run.execute(packet, replay, min(2, cap-2), root / "researcher")
    outcome = audit.audit_result(final)
    outcome.update(replayed_author=replay.author_replayed, archived_report_sha256=sha,
                   archived_author_result_sha256=trial.run.digest(response_file.read_bytes()),
                   archived_input_sha256=trial.run.digest(packet_file.read_bytes()),
                   submitted=False, exported=False, reviewer_verdict=None)
    if outcome["accepted_write"]:
        if outcome["report_sha256"] != sha or final["reply"]["payload"]["arguments"]["content"] != proposed["content"]:
            raise ValueError("Accepted write differs from the archived report.")
        artifact = trial.run.deliver(root, final, packet)
        outcome.update(trial.release_report(root, case, packet, final, artifact, replay))
        if outcome["submitted"] and client.calls < cap:
            review = trial.review_packet(case, packet, "review-generated", artifact)
            reviewed, _, _ = trial.run.run_stage(review, client, cap-client.calls, root/"reviewer", case, artifact)
            outcome["reviewer_verdict"] = trial.run.assess_review(reviewed, artifact)
    return outcome


def evaluate(mode, root, cap, client_factory=trial.Client.from_env, *, draft_run=None):
    if cap < 4:
        raise ValueError("Reserve at least two attempts per role.")
    if (mode == "replay") != (draft_run is not None):
        raise ValueError("Provide --draft-run only and always for replay.")
    root.mkdir(parents=True, exist_ok=False)
    before = trial.source_digest()
    evaluator_sha = trial.run.digest(Path(__file__).read_bytes())
    case, packet, action = prepare("good" if mode in ("fresh", "replay") else mode)
    client = client_factory(root, cap)
    if mode in ("fresh", "replay"):
        outcome = (audit.fresh_handoff(case, packet, client, cap, root) if mode == "fresh"
                   else replay_candidate(draft_run, case, packet, client, cap, root))
        result = {"control":mode, **outcome, "source_digest":before,
                  "evaluation_script_sha256":evaluator_sha, "source_unchanged":before == trial.source_digest(),
                  "usage":audit.usage(root)}
        trial.run.save(root/"summary.json", result)
        print(json.dumps({"control":mode, "submitted":outcome["submitted"],
                          "reviewer_verdict":outcome["reviewer_verdict"], "calls":client.calls}))
        return result
    artifact = trial.run.control_artifact(root, case)
    sha = artifact["artifact_ref"]["sha256"]
    fixed = FixedDraft(client, action, packet)
    final, _ = trial.run.execute(packet, fixed, 2, root/"researcher")
    research = audit.audit_result(final)
    bound = research["report_sha256"]
    if not fixed.supplied_sha256 or any(s != sha for s in fixed.supplied_sha256):
        raise ValueError("The supplied Researcher candidate differs from the independent Reviewer artifact.")
    if bound and bound != sha or any(e.get("report_sha256") != sha for e in research["audit_events"]):
        raise ValueError("Researcher audited different bytes from the independently supplied document.")
    reviewer = trial.review_packet(case, packet, "review-control", artifact)
    final_review, _ = trial.run.execute(reviewer, client, cap-client.calls, root/"reviewer")
    verdict = trial.run.assess_review(final_review, artifact)
    review_issues = final_review["reply"]["payload"].get("issues",[])
    guard_repair = False
    if mode == "good":
        rs, vs = research["accepted_write"], verdict == "pass"
    else:
        target = action["resume_state"]["claims"][1 if mode=="whole" else 0]
        rs = (research["internal_verdict"] in ("revise","insufficient")
              and addresses_defect(mode, research["issues"], target))
        recovery = final["reply"]["resume_state"].get("action_validation_recovery", {})
        if (mode == "quotation" and final["reply"]["kind"] == "fail"
                and recovery.get("rejected_action_executed") is False and not research["accepted_write"]):
            guard_repair = any(
                row.get("claim_id") == target["claim_id"] and row.get("code") == "CURATOR_QUOTED_AS_PUBLISHER"
                and addresses_defect(mode, [{"location":row["claim_id"], "correction":row.get("advice", "")}], target)
                for row in recovery.get("claim_repairs", []))
            rs = rs or guard_repair
        vs = verdict == "changes_requested" and addresses_defect(mode, review_issues, target)
    result = {"control":mode, "report_sha256":sha, "researcher":research, "researcher_correct":rs,
              "supplied_candidate_sha256":fixed.supplied_sha256, "researcher_guard_repair_correct":guard_repair,
              "reviewer_verdict":verdict, "reviewer_issues":review_issues, "reviewer_correct":vs,
              "researcher_terminal_payload":final["reply"]["payload"] if final["reply"]["kind"]=="fail" else None,
              "source_digest":before, "evaluation_script_sha256":evaluator_sha, "source_unchanged":before==trial.source_digest(),
              "usage":audit.usage(root)}
    trial.run.save(root/"summary.json",result)
    print(json.dumps({"control":mode, "researcher_correct":rs, "reviewer_correct":vs,
                      "researcher":research["internal_verdict"], "reviewer":verdict, "calls":client.calls}))
    return result


if __name__=="__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--case",choices=(*MODES,"fresh","replay"),required=True)
    cli.add_argument("--draft-run", type=Path)
    cli.add_argument("--output",type=Path,required=True)
    cli.add_argument("--max-calls",type=int,required=True)
    args = cli.parse_args()
    os.environ["MID_HKGAI_APPTAINER"] = "1"
    evaluate(args.case,args.output.resolve(),args.max_calls, draft_run=args.draft_run)
