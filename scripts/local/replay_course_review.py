"""Check which recorded live judgments reproduce with today's exact worker prompts, offline."""
import json
from pathlib import Path

import mid_hkgai_runner as run
import v44_js_worker as worker
from evo_ma.contracts import ModelResult


def replay(step):
    read = lambda p: json.loads(p.read_bytes())
    packet = read(step / "public/input.json")
    requests = sorted(step.glob("call-*-request.json"))
    matched = []

    class Replay:
        def generate_json(self, messages, schema, budget):
            request = requests[len(matched)]
            raw = read(request)
            matched.append(raw["schema"] == schema and raw["messages"] == messages)
            result = request.with_name(request.name.replace("-request", "-result"))
            return ModelResult.model_validate(read(result))

    latest = worker.run(packet, Replay())["reply"]
    saved = read(step / "final.json")["reply"]
    new, old = latest["payload"], saved["payload"]
    return {"same_prompts_and_call_count":len(requests) == len(matched) and all(matched),
            "same_action_and_payload":(latest["kind"], new) == (saved["kind"], old),
            "actual_live_verdict":old.get("verdict"), "offline_verdict":new.get("verdict"),
            "same_issues":old.get("issues") == new.get("issues"), "paid_calls":0}


if __name__ == "__main__":
    root = run.REPO / "docs/reports/course_final_hkgai"
    steps = [*sorted((root / "final").glob("s*t*/review-control/step-*")),
             *sorted((root / "targeted").glob("*/step")),
             *sorted((root / "targeted").glob("*/*/review-generated/step-*")),
             *sorted((root / "last-revision/s1t1/researcher").glob("step-*"))]
    results = {p.relative_to(root).as_posix():replay(p) for p in steps if (p / "final.json").exists()}
    (root / "final-review-replay.json").write_text(json.dumps(results, indent=2)+"\n", encoding="utf-8")
    print(json.dumps(results))
