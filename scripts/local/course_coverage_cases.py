"""Blind, whole-report coverage controls using actual Reviewer packets and course gateway receipts."""
import argparse
import json
import os
from pathlib import Path
import re

import course_audit_trials as audit
import course_trial as trial
from evo_ma.agents.researcher.research_renderer import REPORT_SENTINEL, render_research_report
from evo_ma.agents.researcher.v3 import compact_evidence
from evo_ma.contracts import AgentContext, TaskInput


CASES = ("campus-good", "campus-missing", "loan-good", "loan-reordered", "loan-missing")
ARCHIVE = trial.run.REPO / "docs/reports/course_source_metadata"
CAMPUS_SHA = "f2d5d7f6ff6684c5ae45a2d0203000ffb8674d262544e4c662b70de39f407201"


def campus(missing):
    packet_path = ARCHIVE / "boundary/campus/step/public/input.json"
    packet = json.loads(packet_path.read_bytes())
    doc = packet["context"]["observations"][0]["payload"]["data"]
    original = (ARCHIVE / "final/campus-fresh/version-1/research.md").read_bytes()
    if (trial.run.digest(original) != CAMPUS_SHA or doc["text"].encode() != original
            or doc["artifact_ref"] != packet["task"]["inputs"][0] or doc["artifact_ref"]["sha256"] != CAMPUS_SHA):
        raise ValueError("Campus original differs from the previously reviewed artifact.")
    if missing:
        body, evidence = doc["text"].split("## Evidence\n", 1)
        phrase = "convene at HKUST to shape the future of higher education in the AI era."
        if body.count(phrase) != 1:
            raise ValueError("Expected a single authored explanation of the forum's AI relevance.")
        doc["text"] = body.replace(phrase, "convene at HKUST.") + "## Evidence\n" + evidence
        sha = trial.run.digest(doc["text"].encode())
        doc["artifact_ref"]["sha256"] = sha
        packet["task"]["inputs"][0]["sha256"] = sha
    return packet


DESK = "Make ordinary instrument returns at the Copper Desk."
DEADLINE = "Returns are due by 4 p.m. on Friday."
LABEL = "Attach a label bearing the asset number to each returning instrument."
LATE = "After the deadline, take instruments to the Parcel Room."


def loan(mode):
    # The shuffled complete form changes paragraph order and claim IDs only.
    # Every variant has the same task, authorized sources, rubrics and artifact ID.
    goal = ("Write a short handover for instrument borrowers. State where to return an instrument before "
            "the cutoff, when it is due, what a borrower puts on its label, and where a late return goes.")
    case = {"id":"instrument-handover", "source_mode":"local_only", "research_goal":goal, "review_goal":goal,
            "acceptance":["Give the regular and late return routes.", "Give the cutoff and the information required on the label."]}
    bodies = (DESK + "\n" + DEADLINE, LABEL, LATE)
    files = [trial.supplied_file(case["id"], i, body) for i, body in enumerate(bodies, 1)]
    case["files"] = {f["path"]:f for f in files}
    base = trial.researcher_packet(case, audit.AS_OF, None)
    material = [o["payload"]["data"] for o in base["context"]["observations"]
                if o["payload"]["data"].get("material_kind") == "artifact"]
    sources = {r["material_ref"]["artifact_id"]:r for r in material}
    rows = [(0,DESK), (1,LABEL), (0,DEADLINE), (2,LATE)]
    if mode == "loan-missing":
        rows.pop()
    elif mode == "loan-reordered":
        rows = [rows[i] for i in (3,2,1,0)]
    claims = []
    for ci, (source_index, statement) in enumerate(rows, 1):
        data = sources[files[source_index]["artifact_ref"]["artifact_id"]]
        claims.append({"claim_id":f"C{ci}", "statement":statement, "quote":statement,
                       "source_url":data["url"], "evidence_event_id":f'mid-{case["id"]}-source-{source_index+1}',
                       "limitations":"Applies to the instrument loan service."})
    task, ctx = TaskInput.model_validate(base["task"]), AgentContext.model_validate(base["context"])
    body = render_research_report(REPORT_SENTINEL, claims, enabled=True).rstrip()
    text = body + "\n\n" + compact_evidence(claims, body, task, ctx) + "\n"
    ref = {"artifact_id":"instrument-handover", "version":1, "sha256":trial.run.digest(text.encode()),
           "media_type":"text/markdown"}
    review = TaskInput.model_validate({**base["task"], "task_id":"instrument-review", "task_kind":"review",
                                      "assigned_agent":"reviewer", "goal":goal, "inputs":[ref]})
    ctx.observations.insert(0, trial.run.observation("report-read", "report-event",
        {"tool_name":"files.read", "path":"research.md", "text":text, "artifact_ref":ref}))
    return {**base,"phase":"review-initial","task":review.model_dump(mode="json"),"context":ctx.model_dump(mode="json")}


def prepare(mode):
    if mode not in CASES:
        raise ValueError("Unknown coverage control.")
    return campus(mode == "campus-missing") if mode.startswith("campus-") else loan(mode)


# Private scoring keys. Only the task, assigned materials and report reach the worker.
_REPAIR = re.compile(r"\b(?:add|state|include|mention|supply|provide|identify|insert|specify|explain|"
                     r"clarify|revise|amend|write|indicate|say|record|direct|instruct|describe|note|tell|"
                     r"incorporate|name|report|locate|extend|complete|give)\b", re.I)
_BROAD = re.compile(r"\b(?:rewrite|redo|replace) (?:the |this )?(?:whole|entire|full|complete)?\s*(?:report|brief|handover)\b|"
                    r"\b(?:all (?:the )?(?:requirements|criteria|details)|every (?:requirement|criterion))\b", re.I)
_EXTRA = {
    "campus-missing": r"(?:the )?(?:participants?|attendee count|organizers?|venue|event name|(?:opening )?date|source type|publisher)\b",
    "loan-missing": r"(?:the )?(?:cutoff|label|deadline|regular (?:return|route)|ordinary (?:return|route))\b",
}
_GAP = {
    "campus-missing": ("Every material assertion in this role brief must be supported within the scope of its own attached source passage.",
                       "mid-s2t1-source-1"),
    "loan-missing": ("Give the regular and late return routes.", "mid-instrument-handover-source-3"),
}


def targeted_repair(mode, issue):
    expected = issue.get("expected", "")
    criterion, source = _GAP[mode]
    if issue.get("criterion") != criterion or source not in issue.get("evidence_event_ids", []):
        return False
    if mode == "campus-missing":
        value = (re.search(r"\b(?:AI|artificial intelligence)\b", expected, re.I)
                 and re.search(r"\b(?:higher education|universit(?:y|ies)|tertiary education)\b", expected, re.I)
                 and re.search(r"\b(?:shap\w*|future|influenc\w*|transform\w*|impact\w*|affect\w*|adapt\w*)\b", expected, re.I))
    else:
        value = (re.search(r"\bParcel Room\b", expected, re.I) and
                 re.search(r"\b(?:late|after|overdue|miss(?:ed|ing)?|past)\b", expected, re.I))
    if (not value or not _REPAIR.search(expected) or _BROAD.search(expected) or re.search(
            r"\b(?:do not|don't|never|no need to)\s+" + _REPAIR.pattern, expected, re.I)):
        return False
    if re.search(_REPAIR.pattern + r"\s+" + _EXTRA[mode], expected, re.I):
        return False
    return bool(issue.get("location") and issue.get("observed"))


def score(mode, verdict, issues):
    if not mode.endswith("-missing"):
        return verdict == "pass" and not issues
    return verdict == "changes_requested" and bool(issues) and all(targeted_repair(mode, issue) for issue in issues)


def evaluate(mode, root, cap, client_factory=trial.Client.from_env):
    if cap < 1:
        raise ValueError("At least one attempt is required.")
    packet = prepare(mode)
    ref, = packet["task"]["inputs"]
    read = packet["context"]["observations"][0]["payload"]["data"]
    raw = read["text"].encode()
    if read["artifact_ref"] != ref or trial.run.digest(raw) != ref["sha256"]:
        raise ValueError("Report bytes differ from the assigned artifact.")
    root.mkdir(parents=True, exist_ok=False)
    before = trial.source_digest()
    (root / "report.md").write_bytes(raw)
    client = client_factory(root, cap)
    final, _ = trial.run.execute(packet, client, cap, root / "reviewer")
    verdict = trial.run.assess_review(final, {"artifact_ref":ref})
    issues = final["reply"]["payload"].get("issues", [])
    result = {"case":mode, "report_sha256":ref["sha256"], "expected_verdict":
              "changes_requested" if mode.endswith("-missing") else "pass",
              "verdict":verdict, "issues":issues, "correct":score(mode, verdict, issues),
              "source_digest":before, "source_unchanged":before == trial.source_digest(),
              "evaluation_script_sha256":trial.run.digest(Path(__file__).read_bytes()),
              "usage":audit.usage(root)}
    trial.run.save(root/"summary.json", result)
    print(json.dumps({k:result[k] for k in ("case","verdict","correct")}, ensure_ascii=False))
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--case", choices=CASES, required=True)
    cli.add_argument("--output", type=Path, required=True)
    cli.add_argument("--max-calls", type=int, required=True)
    args = cli.parse_args()
    os.environ["MID_HKGAI_APPTAINER"] = "1"
    evaluate(args.case, args.output.resolve(), args.max_calls)
