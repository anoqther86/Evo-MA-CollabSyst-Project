#!/usr/bin/env python3
"""Post-hoc contract audit of saved results; no models, tools or original writes."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
from evo_ma.evaluation import evaluate, summarize


def read(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 2 * 1024 * 1024:
        raise ValueError("Expected bounded regular evidence files.")
    return path.read_bytes()


def audit(original: Path, output: Path, *, checker_revision="contract-v2"):
    original, output = original.resolve(), output.resolve()
    if output.is_relative_to(original) or original.is_relative_to(output):
        raise ValueError("Audit must be separate from original evidence.")
    manifest_path = original / "run_manifest.json"
    if not manifest_path.exists():
        manifest_path = original / "campaign_manifest.json"
    manifest_bytes = read(manifest_path)
    results_bytes = read(original / "case_results.jsonl")
    if checker_revision not in {"contract-v2", "contract-v3"}:
        raise ValueError("Unsupported audit revision.")
    private_root = REPO / "fixtures/dev_eval/role_b_v2/private"
    private_path = private_root / ("checks-v3.json" if checker_revision == "contract-v3" else "checks-v2.json")
    checker_bytes = read(private_path)
    manifest = json.loads(manifest_bytes)
    checks = json.loads(checker_bytes)["cases"]
    previous_hash = manifest.get("private_checker_sha256", manifest.get("checker_sha256"))
    previous = [json.loads(read(path)) for path in private_root.glob("checks*.json")
                if hashlib.sha256(read(path)).hexdigest() == previous_hash]
    if len(previous) != 1:
        raise ValueError("Cannot verify the original frozen checker configuration.")
    changed = sorted(key for key in set(checks) | set(previous[0]["cases"])
                     if checks.get(key) != previous[0]["cases"].get(key))
    plans = manifest.get("assignments")
    if plans is None:
        plans = []
        for directory in sorted(original.glob("repeat-*")):
            for assignment in json.loads(read(directory / "run_manifest.json"))["assignments"]:
                assignment["case_id"] = directory.name + ":" + assignment["case_id"]
                plans.append(assignment)
    results = [json.loads(line) for line in results_bytes.decode("utf-8").splitlines() if line]
    for result in results:
        rule = checks.get(result.get("original_case_id", result["case_id"]), {})
        result["original_independent"] = result["independent"]
        result["independent"] = evaluate(rule.get("checker_id"), rule.get("config", {}), result)
    summary = summarize(plans, results)
    summary.update(assessment_scope="posthoc_contract_audit", model_calls_added=0,
                   original_directory=str(original), original_evidence_modified=False)
    audit_manifest = {"assessment_scope": "posthoc_contract_audit",
        "reason": "Honor the public issue contract: observed reports the defect, expected states the source-supported correction.",
        "original_manifest_file": manifest_path.name,
        "original_manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
        "original_results_sha256": hashlib.sha256(results_bytes).hexdigest(),
        "private_checks_sha256": hashlib.sha256(checker_bytes).hexdigest(),
        "checker_source_sha256": hashlib.sha256(read(REPO / "src/evo_ma/evaluation/core.py")).hexdigest(),
        "changed_rule_ids": changed, "checker_revision": checker_revision,
        "only_rule_changed": changed[0] if len(changed) == 1 else None, "model_calls_added": 0}
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    for name, value in (("summary.json", summary), ("audit_manifest.json", audit_manifest)):
        (output / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (output / "case_results.jsonl").write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in results), encoding="utf-8")
    assert read(manifest_path) == manifest_bytes
    assert read(original / "case_results.jsonl") == results_bytes
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-directory", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--checker-revision", choices=("contract-v2", "contract-v3"), default="contract-v2")
    args = parser.parse_args()
    print(json.dumps(audit(args.run_directory, args.output, checker_revision=args.checker_revision), ensure_ascii=False))
