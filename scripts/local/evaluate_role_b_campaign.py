#!/usr/bin/env python3
"""Repeat the same frozen development cases; preserve every run and failure."""
from copy import deepcopy
from datetime import datetime, timezone
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from evaluate_role_b_v2 import DATASET, ROOT, digest, image_digest, read_json, run, source_fingerprints, write_json
from evo_ma.evaluation import summarize


def campaign(output, *, repetitions=3, provider="hkust-deepseek", versions=("v1", "v2"),
             selected_cases=None, prepare_only=False, executor=None, public_path=None, private_path=None,
             checker_revision="contract-v3"):
    if type(repetitions) is not int or not 1 <= repetitions <= 10:
        raise ValueError("Repetitions must be 1..10.")
    if checker_revision not in {"contract-v2", "contract-v3"}:
        raise ValueError("Unsupported checker revision.")
    public_path = Path(public_path or DATASET / "public/cases.json")
    private_name = "checks-v3.json" if checker_revision == "contract-v3" else "checks-v2.json"
    private_path = Path(private_path or DATASET / "private" / private_name)
    output = Path(output)
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    frozen = {"public_sha256": digest(public_path.read_bytes()), "checker_sha256": digest(private_path.read_bytes())}
    frozen_code = source_fingerprints()
    frozen_image = image_digest("repair-v2")
    manifest = {**frozen, "host_source_sha256": frozen_code, "worker_image_sha256": frozen_image,
        "created_at": datetime.now(timezone.utc).isoformat(), "repetitions": repetitions,
        "provider": provider, "versions": list(versions), "selected_cases": selected_cases,
        "checker_configuration_filename": private_path.name,
        "budget_profile": "repair-v2", "checker_scope": "frozen_before_this_campaign",
        "purpose": "development_regression_repetitions_not_independent_hidden_tasks",
        "prepare_only": prepare_only, "code_changes_during_campaign": None, "freeze_status": "pending"}
    write_json(output / "campaign_manifest.json", manifest)

    def verify_freeze(repeat, phase):
        matches = (digest(public_path.read_bytes()) == frozen["public_sha256"]
                   and digest(private_path.read_bytes()) == frozen["checker_sha256"]
                   and source_fingerprints() == frozen_code and image_digest("repair-v2") == frozen_image)
        if not matches:
            manifest.update(freeze_status="changed", code_changes_during_campaign=None)
            write_json(output / "campaign_manifest.json", manifest)
            write_json(output / "freeze_violation.json", {"repeat": repeat, "phase": phase,
                "status": "ABORTED_CHANGED_INPUT_OR_CODE", "prior_results_preserved": True})
            raise ValueError("Frozen source, image or case data changed; retained prior results, no further calls.")
    assignments, results = [], []
    aborted = False
    for repeat in range(1, repetitions + 1):
        verify_freeze(repeat, "before")
        directory = output / f"repeat-{repeat:02d}"
        summary = run(public_path, private_path, directory, provider=provider,
            selected_cases=selected_cases, versions=versions, budget_profile="repair-v2",
            order_offset=repeat - 1, prepare_only=prepare_only or aborted, executor=executor)
        verify_freeze(repeat, "after")
        plan = read_json(directory / "run_manifest.json")["assignments"]
        rows = [json.loads(line) for line in (directory / "case_results.jsonl").read_text().splitlines()]
        for item in plan:
            item = deepcopy(item)
            item["original_case_id"], item["repeat"] = item["case_id"], repeat
            item["case_id"] = f"repeat-{repeat:02d}:{item['case_id']}"
            assignments.append(item)
        for item in rows:
            item["original_case_id"], item["repeat"] = item["case_id"], repeat
            item["case_id"] = f"repeat-{repeat:02d}:{item['case_id']}"
            if aborted:
                item["terminal_status"] = "NOT_RUN_CANCELLED"
                item["reason"] = "A prior repetition was interrupted; this planned task remains uncompleted."
            results.append(item)
        aborted = aborted or any("CANCELLED" in row["terminal_status"] for row in rows)
        write_json(output / "progress.json", {"completed_repetitions": repeat, "summary": summary})
    overall = summarize(assignments, results)
    per_case = {}
    for row in results:
        key = f"{row['condition']}:{row['original_case_id']}"
        item = per_case.setdefault(key, {"assigned": 0, "successful": 0, "statuses": [], "calls": 0})
        item["assigned"] += 1
        item["successful"] += row["terminal_status"] == "DONE" and row["independent"].get("success") is True
        item["statuses"].append(row["terminal_status"])
        item["calls"] += row.get("usage", {}).get("calls", 0)
    overall.update(repetitions=repetitions, provider=provider, budget_profile="repair-v2",
        scope="repeated_development_cases", unique_public_cases=len({r["original_case_id"] for r in results}),
        checker_scope="frozen_before_this_campaign", per_case=per_case, prepare_only=prepare_only,
        currency_cost=None, currency_cost_status="not_queried")
    write_json(output / "summary.json", overall)
    manifest.update(code_changes_during_campaign=False, freeze_status="verified_unchanged",
                    image_hash_available=frozen_image is not None)
    write_json(output / "campaign_manifest.json", manifest)
    (output / "case_results.jsonl").write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in results), encoding="utf-8")
    return overall


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--real", action="store_true")
    mode.add_argument("--prepare-only", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--repetitions", type=int, default=3)
    parser.add_argument("--provider", choices=("hkust-deepseek", "deepseek"), default="hkust-deepseek")
    parser.add_argument("--versions", default="v1,v2")
    parser.add_argument("--cases")
    parser.add_argument("--checker-revision", choices=("contract-v2", "contract-v3"), default="contract-v3")
    args = parser.parse_args()
    if not args.output.resolve().is_relative_to(ROOT.resolve()):
        parser.error("Outputs must remain in the external Linux report root.")
    result = campaign(args.output, repetitions=args.repetitions, provider=args.provider,
        versions=tuple(args.versions.split(",")), selected_cases=args.cases.split(",") if args.cases else None,
        prepare_only=args.prepare_only, checker_revision=args.checker_revision)
    print(json.dumps(result, ensure_ascii=False))
