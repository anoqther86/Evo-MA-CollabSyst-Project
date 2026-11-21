"""Summarize actual HTTP receipts separately from repeated use of saved drafts."""
from collections import Counter
import json
from pathlib import Path
from statistics import median


def read(path):
    return json.loads(path.read_bytes())


def usage(paths):
    records = [read(p) for p in paths]
    totals = Counter()
    for r in records:
        totals.update(r.get("usage", {}))
    cache = [(r["cache"]["cached_tokens"], r["cache"]["prompt_tokens"]) for r in records
             if r.get("cache", {}).get("status") in {"known", "partial"}
             and r["cache"].get("cached_tokens") is not None and r["cache"].get("prompt_tokens") is not None]
    cached = sum(hit for hit, _ in cache)
    measured = sum(prompt for _, prompt in cache)
    return {"attempts":len(records), **totals, "cache_calls_reported":len(cache),
            "cached_input_tokens":cached if cache else None, "measured_input_tokens":measured if cache else None,
            "cached_fraction":round(cached / measured, 4) if measured else None,
            "outcomes":dict(Counter(r["status"] for r in records)),
            "finish_reasons":dict(Counter(r.get("finish_reason","unknown") for r in records)),
            "reported_models":dict(Counter(r.get("reported","unknown") for r in records)),
            "median_seconds":median([r["elapsed_s"] for r in records if "elapsed_s" in r]) if records else None}


def main():
    root = Path(__file__).resolve().parents[2] / "docs/reports/course_final_hkgai"
    groups = {p.name:usage(sorted(p.rglob("attempt-*.json"))) for p in sorted(root.iterdir()) if p.is_dir()}
    primary = {}
    for p in sorted((root / "final").glob("*/summary.json")):
        row = read(p)
        stages = row["stages"]
        primary[row["case"]] = {"calls":row["calls"],"seconds":row["seconds"], "unchanged":row["source_unchanged"],
            "source_digest":row["source_digest"], "accepted_write":stages["researcher"]["accepted_write"],
            "researcher_action":stages["researcher"]["kind"],"review_generated":stages.get("review-generated",{}).get("verdict"),
            "review_control":stages.get("review-control",{}).get("verdict"),"used_web_tools":row["used_web_tools"]}
    result = {"all":usage(sorted(root.rglob("attempt-*.json"))),"by_run":groups,
              "frozen_teacher_usage":usage(sorted((root/"final").glob("s*t*/provider/attempt-*.json"))),
              "primary":primary,"recovery":{p.parent.name:read(p) for p in (root/"recovery").glob("*/continuation.json")},
              "last_revision":{p.parent.name:read(p) for p in (root/"last-revision").glob("*/continuation.json")},
              "targeted_reviews":{p.relative_to(root/"targeted").as_posix():read(p)["reply"]["payload"].get("verdict")
                                  for p in (root/"targeted").rglob("final.json")
                                  if p.parent.name in {"step","review-generated"}},
              "continuous":{p.parent.name:read(p)["stages"]["researcher"].get("submitted",False)
                            for p in (root/"continuous").glob("*/summary.json")}}
    (root/"metrics.json").write_text(json.dumps(result,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
    print(json.dumps(result["all"]))


if __name__ == "__main__":
    main()
