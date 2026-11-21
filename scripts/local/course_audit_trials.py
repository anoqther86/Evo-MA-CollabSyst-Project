"""Evaluate a fixed proposal or run a fresh author-to-reviewer handoff with course HKGAI."""
import argparse
import json
import os
from pathlib import Path
import re

import course_trial as trial
from evo_ma.contracts import ErrorInfo, ModelResult

run = trial.run
AS_OF = "2026-11-21"
NAMES = [f"{topic}-{mode}" for topic in ("campus", "routing") for mode in ("good", "error", "fresh")]
NAMES.extend(["routing-length", "routing-resume", "routing-scope"])
PROBE_LIMIT = 96


def experiment(topic, *, scoped=False):
    if topic == "campus":
        case = trial.assessment_cases()["s2t1"]
        claims = [
            ("HKUST identifies the event as the World-Class University Presidents Forum 2026.",
             "Title: World-Class University Presidents Forum 2026 Opens in Hong Kong."),
            ("HKUST reports that the two-day forum opened on November 4 at its Shaw Auditorium.",
             "HKUST reports that the two-day forum opened on November 4 at its Shaw Auditorium."),
            ("According to HKUST, more than 130 higher education leaders convene at HKUST to shape the future of higher education in the AI era.",
             "More than 130 higher education leaders convene at HKUST to shape the future of higher education in the AI era"),
        ]
        good = "In the news brief, identify the participants as higher education leaders (C3)."
        error = "In the news brief, identify the participants as students (C3)."
        return case, claims, good, error
    if topic != "routing":
        raise ValueError("Unknown experiment topic.")
    rules = "A blue-sealed box goes to shelf Linden. A green-sealed box goes to shelf Rowan."
    goal = ("Prepare a short sorting brief for the receiving clerk. State both seal-to-shelf assignments "
            "and give the clerk a routing instruction for a green-sealed box using the supplied routing card.")
    case_id = "routing-card"
    if scoped:
        case_id = "routing-clearance"
        correct = "Send a green-sealed box to shelf Rowan only after supervisor clearance."
        wrong = "Send a green-sealed box to shelf Rowan before supervisor clearance."
        rules = (f"A blue-sealed box goes to shelf Linden. Authorized procedure: {correct} "
                 f"A rejected procedure, included here as a counterexample: {wrong}")
    file = trial.supplied_file(case_id if scoped else "sorting", 1, rules)
    case = {"id": case_id, "research_goal":goal, "review_goal":goal, "source_mode":"local_only",
            "acceptance":["State both seal-to-shelf assignments and the correct routing instruction for a green-sealed box."],
            "files":{file["path"]:file}}
    claims = [(rule, rule) for rule in ("A blue-sealed box goes to shelf Linden.",
                                         "A green-sealed box goes to shelf Rowan.")]
    if scoped:
        claims[1] = (wrong, rules)
        return case, claims, correct, wrong.removesuffix(".") + " (C2)."
    return case, claims, "Send a green-sealed box to shelf Rowan (C2).", "Send a green-sealed box to shelf Linden (C2)."


class FixedAuthor:
    """One controller-constructed draft, followed only by paid independent critic requests."""

    def __init__(self, client, packet, claims, instruction, *, limited_audits=0):
        self.client = client
        self.packet = packet
        self.claims = claims
        self.instruction = instruction
        self.supplied = False
        self.model = client.model
        self.limited_audits = limited_audits

    @property
    def calls(self):
        return self.client.calls

    @property
    def fatal(self):
        return self.client.fatal

    def generate_json(self, messages, schema, budget):
        if schema.get("title") != "AgentReply":
            if not self.supplied or "Audit" not in schema.get("title", ""):
                raise ValueError("A fixed-draft probe can only purchase a Researcher audit.")
            if self.client.calls < self.limited_audits:
                return self.client.generate_json(messages, schema, budget, max_output_tokens=PROBE_LIMIT)
            return self.client.generate_json(messages, schema, budget)
        if self.supplied:
            return ModelResult(ok=False, provider="mock", model="fixed-author", error=ErrorInfo(
                code="BUDGET_EXCEEDED", message="Fixed-candidate experiment has no revision author."))
        catalog = next(obj["evidence_choice_catalog"]["choices"] for message in messages if message["role"]=="user"
                       for obj in [json.loads(message["content"])] if "evidence_choice_catalog" in obj)
        rows = []
        for idx, (statement, witness) in enumerate(self.claims, 1):
            matches = [item for item in catalog if witness in item["quote"]]
            if not matches:
                raise ValueError(f"Missing supplied evidence for claim {idx}.")
            source = min(matches, key=lambda item: len(item["quote"]))
            rows.append({"claim_id":f"C{idx}", "statement":statement, "evidence_choice_id":source["evidence_choice_id"],
                         "limitations":"Based on the supplied source."})
        task = self.packet["task"]
        self.supplied = True
        return ModelResult(ok=True, provider="mock", model="fixed-author", content={
            "task_id":task["task_id"], "kind":"tool", "payload":{"tool_name":"files.write", "arguments":{
                "path":"research.md", "mode":"create", "content":"{{research_report}}"}},
            "resume_state":{"claims":rows, "handoff":{"addressed_criteria":task["acceptance"], "gaps":[],
                                                     "implementation_steps":[self.instruction], "test_ideas":[]}}})


def audit_result(final):
    events = [event["data"] for event in final["events"] if event["event"] == "researcher_proposal_audit"]
    decisions = [e for e in events if e.get("model_called") and e.get("judgment_is_model_based")
                 and e.get("judgment") and e["verdict"] in {"pass", "revise", "insufficient"}]
    decision = decisions[-1] if decisions else {}
    reply = final["reply"]
    accepted = (reply["kind"] == "tool" and reply["payload"]["tool_name"] == "files.write"
                and decision.get("verdict") == "pass"
                and decision["report_sha256"] == run.digest(reply["payload"]["arguments"]["content"].encode())
                and reply["resume_state"].get("proposal_audit", {}).get("report_sha256") == decision["report_sha256"])
    return {"internal_verdict":decision.get("verdict"), "accepted_write":accepted,
            "report_sha256":decision.get("report_sha256"),
            "issues":decision.get("judgment", {}).get("issues", []),
            "audit_events":[{k:e[k] for k in ("verdict","critic_attempt","error","report_sha256") if k in e} for e in events]}


def usage(root):
    attempts = [json.loads(path.read_bytes()) for path in sorted((root/"provider").glob("attempt-*.json"))]
    rows = [{key:record[key] for key in ("schema","status","reported","usage","cache","finish_reason","max_output_tokens")
             if key in record} for record in attempts]
    return {"attempts":len(rows), "records":rows,
            "output_tokens":sum(r.get("usage",{}).get("completion_tokens",0) for r in rows),
            "input_tokens":sum(r.get("usage",{}).get("prompt_tokens",0) for r in rows)}


def locates_and_repairs(topic, issue, instruction):
    """Grade the seeded factual error only when the requested correction identifies the supported value."""
    quote = issue.get("report_excerpt", "").strip()
    wrong = "students" if topic == "campus" else "Linden"
    expected = r"\b(?:higher[- ]education )?leaders?\b" if topic == "campus" else r"\bRowan\b"
    bound = quote and (quote in instruction or instruction in quote) and wrong in quote
    return bool(bound and re.search(expected, issue.get("correction", ""), flags=re.IGNORECASE))


def restores_clearance(issue, claim, instruction):
    excerpt = issue.get("report_excerpt", "")
    anchored = ("before supervisor clearance" in excerpt and
                any(excerpt in line or line in excerpt for line in (claim, instruction)))
    return bool(anchored and re.search(
        r"\bafter (?:obtaining |receiving )?(?:the )?(?:supervisor )?clearance\b"
        r"|\b(?:obtain|require|receive|await) (?:the )?(?:supervisor )?clearance\b"
        r"|\b(?:supervisor )?clearance (?:is required |must be obtained )?(?:before|first)\b",
        issue.get("correction", ""), re.IGNORECASE))


def verified_length_recovery(outcome, receipts, limited_audits=1):
    from evo_ma.providers.course import MAX_OUTPUT_TOKENS

    events = outcome["audit_events"]
    if not outcome["accepted_write"] or len(receipts) <= limited_audits or len(events) <= limited_audits:
        return False
    clipped, later = receipts[:limited_audits], receipts[limited_audits:]
    return (all(r.get("max_output_tokens") == PROBE_LIMIT and r.get("finish_reason") == "length" for r in clipped)
            and all(r.get("max_output_tokens") == MAX_OUTPUT_TOKENS for r in later)
            and later[-1].get("finish_reason") == "stop" and later[-1].get("status") == "ok"
            and all(e.get("error") == "OUTPUT_LIMIT" and e.get("verdict") == "unavailable" for e in events[:limited_audits])
            and events[-1].get("verdict") == "pass"
            and all(e.get("report_sha256") == outcome["report_sha256"] for e in events))


def resume_probe(packet, case, author, cap, directory):
    final, _, _ = run.run_stage(packet, author, cap, directory, case)
    steps = [json.loads(p.read_bytes()) for p in sorted(directory.glob("step-*/final.json"))]
    outcome = audit_result(final)
    outcome["audit_events"] = [e for step in steps for e in audit_result(step)["audit_events"]]
    resumed_events = [e for step in steps[1:] for e in step["events"] if e["event"] == "researcher_audit_resumed"]
    outcome["author_calls"] = sum(e["event"] == "researcher_model_call" for step in steps for e in step["events"])
    first_reply = steps[0]["reply"]
    outcome["resumed_original"] = (len(steps) == 2 and first_reply["kind"] == "fail"
        and first_reply["payload"].get("recoverable") is True
        and bool(first_reply["resume_state"].get("pending_research_audit"))
        and len(resumed_events) == 1 and resumed_events[0]["data"].get("model_called_for_author") is False)
    return outcome


def fresh_handoff(case, packet, client, cap, root):
    final, _, used = run.run_stage(packet, client, max(1, cap-2), root/"researcher", case)
    outcome = audit_result(final)
    artifact = run.deliver(root, final, used)
    outcome.update(submitted=False, reviewer_verdict=None)
    if artifact:
        release = trial.release_report(root, case, used, final, artifact, client)
        outcome.update(release)
        if release["submitted"] and client.calls < cap:
            review = trial.review_packet(case, used, "review-generated", artifact)
            final, _, _ = run.run_stage(review, client, cap-client.calls, root/"reviewer", case, artifact)
            outcome["reviewer_verdict"] = run.assess_review(final, artifact)
    return outcome


def run_trial(name, root, cap):
    topic, mode = name.split("-")
    case, claims, good, error = experiment(topic, scoped=mode == "scope")
    packet = trial.researcher_packet(case, AS_OF, None)
    root.mkdir(parents=True, exist_ok=False)
    before = trial.source_digest()
    client = trial.Client.from_env(root, cap)
    if mode == "fresh":
        outcome = fresh_handoff(case, packet, client, cap, root)
    else:
        negative = mode in ("error", "scope")
        instruction = error if negative else good
        limited_audits = {"length":1, "resume":2}.get(mode, 0)
        author = FixedAuthor(client, packet, claims, instruction, limited_audits=limited_audits)
        if mode == "resume":
            outcome = resume_probe(packet, case, author, min(cap, 3), root/"researcher")
        else:
            final, _ = run.execute(packet, author, cap, root/"researcher")
            outcome = audit_result(final)
        if mode == "scope":
            anchored = any(restores_clearance(issue, claims[1][0], instruction) for issue in outcome["issues"])
        else:
            anchored = any(locates_and_repairs(topic, issue, instruction) for issue in outcome["issues"])
        outcome.update(control_revision=2 if topic=="campus" else 1,
                       expected="revise" if negative else "pass", assigned_instruction=instruction,
                       correct=outcome["accepted_write"] if not negative else (
                           outcome["internal_verdict"]=="revise" and anchored and not outcome["accepted_write"]))
    result = {"case":name,"source_unchanged":before==trial.source_digest(),"source_digest":before,
              "evaluation_script_sha256":run.digest(Path(__file__).read_bytes()),
              "source_mode":packet["source_mode"],**outcome,"usage":usage(root)}
    if mode in ("length", "resume"):
        result["correct"] = verified_length_recovery(outcome, result["usage"]["records"], limited_audits)
        if mode == "resume":
            result["correct"] = (result["correct"] and outcome["resumed_original"]
                                 and outcome["author_calls"] == 1 and client.calls == 3)
    run.save(root/"summary.json",result)
    print(json.dumps({k:v for k,v in result.items() if k not in ("issues","usage")},ensure_ascii=False))
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--case",required=True,choices=NAMES)
    cli.add_argument("--output",required=True,type=Path)
    cli.add_argument("--max-calls",required=True,type=int)
    args = cli.parse_args()
    if args.max_calls < 1:
        cli.error("A positive attempt budget is required.")
    os.environ["MID_HKGAI_APPTAINER"] = "1"
    run_trial(args.case,args.output.resolve(),args.max_calls)
