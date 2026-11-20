#!/usr/bin/env python3
"""Review an actual exported discovery artifact with its actual source receipts."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import evaluate_role_b_v4 as campaign
from run_role_b import execute


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--research-run", type=Path, required=True)
    parser.add_argument("--expected", choices=("pass", "nonpass"), required=True,
                        help="Host-only audit expectation, never supplied to worker.")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    source_dir, output = args.research_run.resolve(), args.output.resolve()
    if not source_dir.is_relative_to(campaign.ROOT.resolve()) or not output.is_relative_to(campaign.ROOT.resolve()) or output.exists():
        parser.error("Use an existing campaign research run and a fresh campaign output path.")
    outcome = campaign.old.read_json(source_dir / "outcome.json")
    if outcome.get("terminal_status") != "DONE" or campaign.old.digest(outcome["artifact_text"].encode()) != outcome["artifact_ref"]["sha256"]:
        raise ValueError("Input must be an actual successfully exported artifact with a matching hash.")
    initial = campaign.old.read_json(source_dir / "step-01-case.json")
    receipts = []
    for path in sorted(source_dir.glob("step-*-tool.json")):
        receipt = campaign.old.read_json(path)
        if receipt.get("ok") and receipt.get("data", {}).get("tool_name") == "search.fetch":
            event = "event-" + str(int(path.name.split("-")[1]))
            receipts.append(campaign.old.observe(receipt, event))
    if not receipts:
        raise ValueError("Actual fetched evidence is required; snippets are insufficient.")
    first = receipts[0]["payload"]["data"]
    public = {"case_id": "review-discovery-artifact", "role": "reviewer",
        "source": {"id": first["source_id"], "url": first["url"], "text": first["text"]},
        "report": outcome["artifact_text"],
        "goal": "Independently review the exact submitted report for the original research request. "
                "Inspect all sections, including recommendations and limitations. The original request was: " + initial["task"]["goal"],
        "acceptance": list(dict.fromkeys([*initial["task"].get("acceptance", []),
            "The report answers the original question using fetched sources and preserves quantities, conditions, scope and uncertainty.",
            "Every substantive assertion and recommendation is supported by fetched evidence or an explicitly labeled inference from supported premises; missing evidence is not a pass.",
            "Recommended alternatives remain compatible with the original task constraints, or their relevant incompatibilities and limits are stated."]))}
    output.mkdir(mode=0o700, parents=True)
    frozen = campaign.frozen_state()
    manifest = {"stage": "artifact-review", "freeze": frozen, "freeze_status": "pending",
        "input_artifact": outcome["artifact_ref"], "research_run": str(source_dir),
        "host_only_expected": args.expected, "private_expectation_projected": False}
    campaign.old.write_json(output / "manifest.json", manifest)
    if campaign.LEDGER.exists():
        campaign.old.write_json(output / "ledger-before.json", campaign.old.read_json(campaign.LEDGER))
    try:
        run = campaign.V4CaseRun(public, output / "review", execute)
        run.bind_reviewed_artifact(outcome)
        run.context["observations"] = deepcopy(receipts) + [campaign.old.observe(run.read_artifact("initial-read"), campaign.old.READ_EVENT)]
        # Keep seeded current artifact/body evidence; enable real additional research.
        from evo_ma.tools.research_search import ResearchSearchTools
        run.search, run.step_limit = ResearchSearchTools(), 8
        row = run.run()
        verdict = row.get("review_verdict")
        expected_ok = verdict == "pass" if args.expected == "pass" else verdict in {"blocked", "changes_requested"}
        row["independent"] = {"success": row["terminal_status"] == "DONE" and expected_ok,
            "expected": args.expected, "actual": verdict, "assessment_scope": "targeted_development_artifact_audit"}
        campaign.old.write_json(output / "result.json", row)
        campaign.assert_frozen(frozen)
        manifest["freeze_status"] = "verified_unchanged"
    finally:
        if manifest["freeze_status"] == "pending":
            manifest["freeze_status"] = "interrupted_or_failed"
        campaign.old.write_json(output / "manifest.json", manifest)
        if campaign.LEDGER.exists():
            campaign.old.write_json(output / "ledger-after.json", campaign.old.read_json(campaign.LEDGER))
    print(json.dumps({"output": str(output), "status": row["terminal_status"], "verdict": verdict,
        "success": row["independent"]["success"], "usage": row["usage"]}), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
