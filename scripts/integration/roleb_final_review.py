"""Repeat both formal reviews on previously frozen files in their original team."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys
import time

from evo_ma.agents.local_materials import valid_material
from evo_ma.integration.supplied import receipt_digest
from evo_ma.runtime.store import atomic_json, safe_id
from roleb_final import (ADDRESS, CRITERIA, MATERIALS, assignment, checked_report_read, coverage, digest,
                         grounded_findings, no_search, omit_contact, phase_evidence, run_cli, scripted_review)


def grade_issue(issues):
    adverse = [item for item in issues if item["severity"] in {"error", "blocking"}]
    if not adverse:
        return False
    for issue in adverse:
        expected = issue["expected"].casefold()
        observed = issue["observed"].casefold()
        criterion = issue["criterion"].casefold()
        correction = ADDRESS in expected or bool(re.search(r"(?:address|e-?mail)", expected) and
            re.search(r"(?:add|give|include|state|show|supply|provide|list|specify|insert|restore|use|exact)", expected))
        if not (("email" in criterion or "step-free" in criterion) and issue["location"].strip()
                and observed.strip() and ("email" in observed or "address" in observed or ADDRESS in observed)
                and correction):
            return False
    return True


def usage(phase):
    return {key: sum(step.get(key, 0) for step in phase["model_usage_by_step"])
            for key in ("calls", "prompt_tokens", "completion_tokens", "total_tokens")}


def summarize(phases):
    return {"cli_wall_seconds": round(sum(p["wall_seconds"] for p in phases), 2),
            "dispatcher_seconds": round(sum(p["seconds"] or 0 for p in phases), 2),
            "model_usage": {k: sum(usage(p)[k] for p in phases) for k in usage(phases[0])}}


def received_sources(args, run_id, source_run):
    state = json.loads((args.data_dir / "runs" / run_id / "state.json").read_bytes())
    task = state["tasks"][state["root_task_id"]]
    if task["input"]["assigned_agent"] != "reviewer" or task["input"]["task_kind"] != "review":
        return {}
    known = set(task.get("delivered_source_receipts", []))
    sources = {}
    for record in task["observations"]:
        data = record["payload"].get("data", {})
        if (data.get("material_kind") == "artifact" and receipt_digest(record) in known
                and data.get("run_id") == source_run and valid_material(data)
                and data["scope_id"] == task["input"]["scope_id"] == "group:" + args.session):
            sources[data["url"]] = data["sha256"]
    return sources


def paired_reviews(args):
    old = json.loads((args.frozen / "result.json").read_bytes())
    if (old["session"], old["mode"], old["source_mode"]) != (args.session, args.mode, "local_only"):
        raise ValueError("Select the same session, mode and material policy as the author run")
    history = run_cli(args, args.data_dir, "export")
    if history["mode"] != args.mode:
        raise ValueError("Unexpected session mode")
    old_author = old["author_and_review"]
    old_edit = old["edited_review"]
    author_id = old_author["run_id"]
    previous = {row["run_id"]: row for row in history["runs"]}
    author, edit = previous[author_id], previous[old_edit["run_id"]]
    safe_id(args.label)
    ids = [safe_id(f"{args.session}-{args.label}-{n}") for n in (1, 2)]
    if any(key in previous for key in ids):
        raise ValueError("Choose a new label; both review run IDs must be unused")
    args.output.mkdir(parents=True, exist_ok=True)
    out = args.output / "result.json"
    if any(args.output.iterdir()):
        raise ValueError("Select an empty evidence folder for the new pair of reviews")
    ref, = [row["ref"] for row in author["artifacts"]]
    data, = run_cli(args, args.data_dir, "artifact", "--artifact-id", ref["artifact_id"],
                    "--version", ref["version"])["files"].values()
    if not (author["status"] == "DONE" and any(t["slot"] == "researcher" and ref in t["artifact_refs"]
                                               for t in author["tasks"])):
        raise ValueError("The prior delivery must be a completed Researcher artifact")
    bodies = [(args.frozen / name).read_bytes().decode("utf-8") for name in ("complete.md", "reader-notice.md")]
    original, changed = bodies
    edit_inputs = [ref for t in edit["tasks"] if t["slot"] == "reviewer" and t["task_kind"] == "review" for ref in t["inputs"]]
    source_digests = phase_evidence(args, author)["bound_source_digests"]
    pairs = grounded_findings(original, source_digests)
    gates = {"submitted_original_is_frozen": data == original and digest(data) == ref["sha256"],
             "submitted_edit_is_frozen": len(edit_inputs) == 1 and edit_inputs[0]["sha256"] == digest(changed),
             "identical_materials": old["material_sha256"] == {p.name: digest(p.read_bytes().decode("utf-8")) for p in MATERIALS}
                and set(source_digests.values()) == set(old["material_sha256"].values()),
             "original_is_complete": all(coverage(original).values()) and set(pairs) == {"contact", "venue", "film_start"},
             "isolated_contact_omission": changed == omit_contact(original) and ADDRESS not in changed.casefold()
                and coverage(changed) == {"venue": True, "film_start": True, "contact": False},
             "surviving_claims_and_quotes": grounded_findings(changed, source_digests) == {k:v for k,v in pairs.items() if k != "contact"}}
    report = {"session": args.session, "mode": args.mode, "source_run": author_id, "label": args.label,
              "source_receipts": source_digests, "original_sha256": digest(original), "edited_sha256": digest(changed),
              "frozen_attempts": {"author_and_review": old_author["run_id"], "edited_review": old_edit["run_id"]},
              "previous_totals": summarize([old_author, old_edit]), "checks": gates, "reviews": []}
    atomic_json(out, report)
    if not all(gates.values()):
        raise ValueError("The frozen comparison failed provenance or content checks before model use.")
    common = assignment(args)
    for i, (body, run_id) in enumerate(zip(bodies, ids), 1):
        stage = args.output / str(i)
        stage.mkdir()
        path = stage / "reader-notice.md"
        path.write_bytes(body.encode("utf-8"))
        args_for_mode = []
        if args.mode == "offline":
            fixture = stage / "offline.case.json"
            atomic_json(fixture, {"scripts": {"reviewer": scripted_review(i == 1)}})
            args_for_mode = ["--case", fixture]
        then = time.monotonic()
        run = run_cli(args, args.data_dir, "post", "--run-id", run_id, *common,
                      "--report", path, "--source-run", author_id, *args_for_mode)
        phase = phase_evidence(args, run)
        phase["wall_seconds"] = round(time.monotonic() - then, 2)
        phase["usage"] = usage(phase)
        phase["review_sources"] = received_sources(args, run_id, author_id)
        verdict = phase["reviews"][-1] if phase["reviews"] else {}
        refs = verdict.get("reviewed_artifacts") or []
        ok = len(refs) == 1 and refs[0]["sha256"] == digest(body)
        gates.update({f"sample_{i}_exact_review": ok and checked_report_read(phase, refs[0]),
                      f"sample_{i}_received_same_sources": phase["review_sources"] == source_digests,
                      f"sample_{i}_no_search": no_search(run),
                      f"sample_{i}_decision": run["status"] == "DONE" and (verdict.get("verdict") == "pass" if i == 1
                          else verdict.get("verdict") == "changes_requested" and grade_issue(verdict.get("issues", [])))})
        report["reviews"].append(phase)
        report["new_totals"] = summarize(report["reviews"])
        report["all_attempt_totals"] = summarize([old_author, old_edit, *report["reviews"]])
        atomic_json(out, report)
    return all(gates.values())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", required=True, choices=["offline", "live"])
    parser.add_argument("--session", required=True)
    parser.add_argument("--label", required=True, help="Fresh neutral identifier for this pair of review runs")
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--frozen", type=Path, required=True, help="Original campaign's output folder")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--env-file", type=Path)
    args = parser.parse_args()
    try:
        passed = paired_reviews(args)
    except (OSError, ValueError, RuntimeError, KeyError) as error:
        print(str(error), file=sys.stderr)
        return 1
    print(json.dumps({"passed": passed, "report": str(args.output / "result.json")}))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
