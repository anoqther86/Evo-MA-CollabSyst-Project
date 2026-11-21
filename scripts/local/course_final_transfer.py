"""Run a fresh Role B author and two isolated reviews from the same public assignment."""
import argparse
import json
import os
from pathlib import Path
import time

import course_trial as trial
from course_final_transfer_cases import CASE_IDS, get_case, write_packet
from evo_ma.contracts import Message


run = trial.run


def read(path):
    return json.loads(path.read_bytes())


def review(case, packet, artifact, client, directory):
    final, execution, _ = run.run_stage(packet, client, min(5, client.limit - client.calls),
                                        directory, case, artifact)
    verdict = run.assess_review(final, artifact)
    payload = final["reply"]["payload"]
    return {"verdict":verdict, "issues":payload.get("issues", []), "summary":payload.get("summary"),
            "reviewed_artifacts":payload.get("reviewed_artifacts", []), "calls":execution["http_attempts"],
            "seconds":execution["elapsed_seconds"]}


def original(case, root, cap):
    root.mkdir(parents=True, exist_ok=False)
    write_packet(case["id"], root / "assignment")
    packet = trial.researcher_packet(case, "2026-11-21", None)
    group_init = Message(message_id="team-initialization", sender="system", scope_id=packet["task"]["scope_id"],
                         content=case["role_initialization"])
    packet["context"]["messages"].append(group_init.model_dump(mode="json"))
    client = trial.Client.from_env(root, cap)
    fingerprint = trial.source_digest()
    started = time.monotonic()
    final, execution, used = run.run_stage(packet, client, min(10, cap - 5), root / "researcher", case)
    artifact = run.deliver(root, final, used)
    released = trial.release_report(root, case, used, final, artifact, client) if artifact else {}
    result = {"case":case["id"], "source_digest":fingerprint, "source_mode":"local_only",
              "researcher":{"terminal_action":final["reply"]["kind"], "accepted_write":bool(artifact),
                            **released, "calls":client.calls, "seconds":round(time.monotonic()-started, 3),
                            "generation_seconds":execution["elapsed_seconds"]}}
    if released.get("submitted"):
        # Start with the assignment context. The author draft history is private to the author.
        assigned = trial.review_packet(case, packet, "review-report", artifact)
        result["reviewer"] = review(case, assigned, artifact, client, root / "original-review")
    result.update(elapsed_seconds=round(time.monotonic()-started, 3),
                  source_unchanged=fingerprint == trial.source_digest())
    run.save(root / "original-summary.json", result)
    print(json.dumps(result, ensure_ascii=False), flush=True)


def omission(case, root, cap):
    from course_final_omission import make_omission
    from course_final_transfer_cases import TARGETS

    prior = read(root / "original-summary.json")
    if not prior["source_unchanged"] or prior["source_digest"] != trial.source_digest():
        raise ValueError("The production source must stay frozen for both members of the pair.")
    original_packet = read(root / "original-review/step-01/public/input.json")
    plan = read(root / "edit.json")
    target = TARGETS[case["id"]]
    packet, manifest = make_omission(original_packet, plan["edits"], absent_pattern=target["marker"],
                                     retained_patterns=target["retained_patterns"])
    doc = packet["context"]["observations"][0]["payload"]["data"]
    directory = root / "omission"
    directory.mkdir()
    path = directory / "research.md"
    path.write_bytes(doc["text"].encode("utf-8"))
    run.save(directory / "edit-manifest.json", manifest)
    artifact = {"artifact_ref":doc["artifact_ref"], "path":str(path)}
    client = trial.Client.from_env(root, cap)
    if client.calls >= cap:
        raise ValueError("The case call budget is exhausted.")
    result = review(case, packet, artifact, client, root / "omission-review")
    result.update(source_digest=prior["source_digest"], source_unchanged=prior["source_digest"] == trial.source_digest())
    run.save(root / "omission-summary.json", result)
    print(json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--case", required=True, choices=CASE_IDS)
    cli.add_argument("--phase", required=True, choices=("original","omission"))
    cli.add_argument("--output", required=True, type=Path)
    cli.add_argument("--max-calls", required=True, type=int)
    args = cli.parse_args()
    if args.max_calls < 7:
        cli.error("Reserve at least two author calls and a separate review.")
    os.environ["MID_HKGAI_APPTAINER"] = "1"
    (original if args.phase == "original" else omission)(get_case(args.case), args.output.resolve(), args.max_calls)
