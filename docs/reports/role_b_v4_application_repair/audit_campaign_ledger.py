"""Offline final campaign audit; no network, credentials or ledger writes.

Use --summary-snapshot PATH for an explicitly non-final archived snapshot.
Use --final --output-dir FRESH_DIRECTORY only after the controller stops calls.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re


REPORT = Path(__file__).resolve().parent
SANDBOX = Path("/home/aurora/evocollab-sandbox")
LEDGER = SANDBOX / "role-b-application-repair-v4-control/application-repair-v4-pro.json"
PRIOR_HASHES = REPORT / "20261115-r1/prior-ledgers-sha256.json"
PRIOR_PATHS = {
    str(SANDBOX / path) for path in (
        "role-b-v2-repair-control/repair-v2-pro-0813.json",
        "role-b-v3-control/experiment-v3-pro-0813.json",
        "role-b-v4-reviewer-repair-control/reviewer-repair-v4-pro-0813.json",
        "role-b-application-v4-control/application-v4-pro.json",
        "role-b-v4-control/experiment-v4-pro-0813.json",
    )
}


def read_regular(path: Path) -> bytes:
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise ValueError("Audit input must not follow symlinks.")
    if not path.is_file() or path.stat().st_size > 16 * 1024 * 1024:
        raise ValueError("Audit input must be a bounded regular file.")
    return path.read_bytes()


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def count(value) -> bool:
    return type(value) is int and value >= 0


def summarize(data: bytes) -> dict:
    # Refuse accidental credential material without printing the matched value.
    patterns = (
        rb"(?i)\bsk-[A-Za-z0-9_-]{20,}",
        rb"(?i)Bearer\s+[A-Za-z0-9._~-]{25,}",
        rb'(?i)"(?:api_key|access_token|refresh_token|password)"\s*:\s*"[^"\r\n]{8,}"',
    )
    if any(re.search(pattern, data) for pattern in patterns):
        raise ValueError("Ledger has credential-like content; no snapshot was written.")
    ledger = json.loads(data)
    binding = ledger.get("binding", {})
    if (ledger.get("max_calls") != 150 or binding.get("profile") != "application-repair-v4"
            or binding.get("max_calls") != 150):
        raise ValueError("Unexpected campaign or call limit.")
    calls = ledger.get("calls")
    if not isinstance(calls, list) or any(not isinstance(call, dict) for call in calls):
        raise ValueError("Malformed call entries.")
    statuses = Counter()
    providers, models, reported_models = Counter(), Counter(), Counter()
    usage_sums = Counter()
    usage_coverage = Counter()
    cache_statuses = Counter()
    cache_sums, cache_field_coverage = Counter(), Counter()
    fully_observed_hit = fully_observed_miss = 0
    request_ids = []
    for call in calls:
        request_ids.append(call.get("request_id"))
        statuses[str(call.get("status", "missing"))] += 1
        providers[str(call.get("provider", "missing"))] += 1
        models[str(call.get("model", "missing"))] += 1
        if call.get("reported_model") is not None:
            reported_models[str(call["reported_model"])] += 1
        usage = call.get("usage") or {}
        for field in ("prompt_tokens", "completion_tokens", "total_tokens"):
            if count(usage.get(field)):
                usage_sums[field] += usage[field]
                usage_coverage[field] += 1
        cache = call.get("cache_usage") or {}
        status = cache.get("status", "unknown")
        status = status if status in {"known", "partial", "unknown", "invalid"} else "invalid"
        fields = ("hit_tokens", "miss_tokens", "cached_tokens", "prompt_tokens")
        if status in {"known", "partial"}:
            present = [value for key in fields if (value := cache.get(key)) is not None]
            prompt, hit, miss, cached = (cache.get(k) for k in ("prompt_tokens", "hit_tokens", "miss_tokens", "cached_tokens"))
            invalid = not count(prompt) or any(not count(value) or value > prompt for value in present)
            invalid = invalid or (count(hit) and count(miss) and hit + miss > prompt)
            invalid = invalid or (count(hit) and count(cached) and hit != cached)
            invalid = invalid or (status == "known" and not (count(hit) and count(miss) and hit + miss == prompt))
            if invalid:
                status = "invalid"
        cache_statuses[status] += 1
        if status in {"known", "partial"}:
            for field in fields:
                if count(cache.get(field)):
                    cache_sums[field] += cache[field]
                    cache_field_coverage[field] += 1
            if status == "known":
                fully_observed_hit += cache["hit_tokens"]
                fully_observed_miss += cache["miss_tokens"]
    denominator = fully_observed_hit + fully_observed_miss
    ids_valid = all(isinstance(value, str) and value for value in request_ids)
    return {
        "ledger_sha256": digest(data), "max_calls": 150,
        "reserved_http_attempts": len(calls), "remaining_attempts": max(0, 150 - len(calls)),
        "within_call_limit": len(calls) <= 150,
        "request_ids_unique": ids_valid and len(set(request_ids)) == len(request_ids),
        "call_status_counts": dict(statuses), "providers": dict(providers), "requested_models": dict(models),
        "reported_models": dict(reported_models),
        "usage_reporting": {"reported_token_sums": dict(usage_sums), "calls_reporting_each_field": dict(usage_coverage),
                            "total_attempts": len(calls), "missing_usage_is_not_zero": True},
        "cache_reporting": {
            "status_counts": {key: cache_statuses[key] for key in ("known", "partial", "unknown", "invalid")},
            "reported_sums": dict(cache_sums), "calls_reporting_each_field": dict(cache_field_coverage),
            "fully_observed_hit_tokens": fully_observed_hit, "fully_observed_miss_tokens": fully_observed_miss,
            "fully_observed_hit_ratio": fully_observed_hit / denominator if denominator else None,
            "ratio_coverage_calls": cache_statuses["known"], "total_attempts": len(calls),
            "missing_cache_fields_are_not_inferred": True,
        },
        "currency_cost": {"queried": False, "amount": None, "currency": None},
        "accounting_note": "All durable reservations, including failures and unknown charges, count toward the cap; token/cache sums cover only reported values.",
    }


def final_audit(output: Path) -> dict:
    if any(p.is_symlink() for p in (output, *output.parents)):
        raise ValueError("Output must not follow symlinks.")
    output = output.resolve()
    if output.exists() or not output.is_relative_to(REPORT) or output == REPORT:
        raise ValueError("Use a fresh output directory inside this report directory.")
    if any(p.is_symlink() for p in output.parents):
        raise ValueError("Output parents must not be symlinks.")
    data = read_regular(LEDGER)
    summary = summarize(data)
    prior_bytes = read_regular(PRIOR_HASHES)
    prior = json.loads(prior_bytes)
    if set(prior) != PRIOR_PATHS or any(not isinstance(h, str) or re.fullmatch(r"[0-9a-f]{64}", h) is None for h in prior.values()):
        raise ValueError("Unexpected historical ledger baseline.")
    comparisons = []
    for path, expected in sorted(prior.items()):
        actual = digest(read_regular(Path(path)))
        comparisons.append({"path": path, "expected_sha256": expected, "actual_sha256": actual, "unchanged": expected == actual})
    if read_regular(LEDGER) != data:
        raise ValueError("Campaign ledger changed during audit; wait until calls stop.")
    summary.update({"final_after_controller_stop": True, "audited_at": datetime.now(timezone.utc).isoformat(),
        "ledger_source": str(LEDGER), "historical_baseline_sha256": digest(prior_bytes),
        "historical_ledgers": comparisons, "all_five_historical_ledgers_unchanged": all(row["unchanged"] for row in comparisons)})
    output.mkdir(parents=True)
    with (output / "campaign-ledger.json").open("xb") as handle:
        handle.write(data)
    with (output / "ledger-audit.json").open("x", encoding="utf-8") as handle:
        json.dump(summary, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--summary-snapshot", type=Path)
    modes.add_argument("--final", action="store_true")
    parser.add_argument("--output-dir", type=Path)
    args = parser.parse_args()
    if args.final:
        if args.output_dir is None:
            parser.error("--final requires --output-dir")
        summary = final_audit(args.output_dir)
    else:
        if args.output_dir is not None:
            parser.error("Snapshot summary does not write an output directory.")
        summary = summarize(read_regular(args.summary_snapshot))
        summary["final_after_controller_stop"] = False
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
