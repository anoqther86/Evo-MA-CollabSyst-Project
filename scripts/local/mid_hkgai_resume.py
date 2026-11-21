"""One separately scored continuation of the preserved recoverable s1t2 action."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time

import mid_hkgai_runner as run
from mid_hkgai_cases import load_cases, score_case
from mid_hkgai_client import Client
from evo_ma.agents.requirements import requirement_fingerprint
from evo_ma.contracts import AgentContext, AgentReply, ErrorInfo, ModelResult, TaskInput

ROOT = run.REPO / "docs/reports/mid_hkgai_v44"
PRIMARY = ROOT / "course-live/s1t2"
OUTPUT = ROOT / "s1t2-recovery"
PRIMARY_SHA = "21b34b2bbbc98aac9c7a3c4d3b222e642bfabc1c9652e482d378825e04983ab6"
TOTAL_CAP = 10


def read(path):
    return json.loads(path.read_bytes())


def verify_primary():
    files = {p.relative_to(PRIMARY).as_posix(): run.digest(p.read_bytes())
             for p in PRIMARY.rglob("*") if p.is_file()}
    digest = run.digest(json.dumps(files, sort_keys=True, separators=(",", ":")).encode())
    if digest != PRIMARY_SHA:
        raise ValueError("Original case evidence differs from the predeclared continuation.")
    attempts = sorted((PRIMARY / "provider").glob("attempt-*.json"))
    if (len(attempts) != 4 or any(read(p).get("requested") != "t2_hkgai-v3_fp8_1m_e7" for p in attempts)
            or [p.name for p in attempts] != [f"attempt-{i:02d}.json" for i in range(1, 5)]):
        raise ValueError("Attempt ledger no longer matches the four original reservations.")
    summary = read(PRIMARY / "summary.json")
    if summary["http_attempts"] != 4 or summary["attempt_cap"] != TOTAL_CAP or summary["case_id"] != "s1t2":
        raise ValueError("Original accounting changed.")
    return summary


def recovery_packet():
    summary = verify_primary()
    packet_path = PRIMARY / "researcher/step-01/public/input.json"
    packet = read(packet_path)
    final = read(PRIMARY / "researcher/final.json")
    task = TaskInput.model_validate(packet["task"])
    context = AgentContext.model_validate(packet["context"])
    reply = AgentReply.model_validate(final["reply"])
    if (reply.task_id != task.task_id or reply.kind != "fail" or not reply.payload.recoverable
            or reply.resume_state.get("action_validation_recovery", {}).get("rejected_action_executed") is not False
            or reply.resume_state.get("requirements_state", {}).get("fingerprint") != requirement_fingerprint(task, context)
            or summary["stages"]["researcher"]["accepted_write"] or len(summary["stages"]["researcher"]["steps"]) != 1):
        raise ValueError("Original role output is ineligible for this continuation.")
    context.resume_state = reply.resume_state
    context.remaining_budget.steps_remaining -= 1
    original_seconds = context.remaining_budget.remaining_seconds
    original_start = packet_path.stat().st_mtime
    elapsed = time.time() - original_start
    if elapsed < 0:
        raise ValueError("Original start timestamp is in the future.")
    expired = elapsed >= original_seconds
    # If already expired, make a separate timing interval explicit. Charge prior
    # active case time even in that interval; never silently reset the original clock.
    remaining = original_seconds - (summary["elapsed_seconds"] if expired else elapsed)
    context.remaining_budget.remaining_seconds = max(0, remaining)
    timing = {"mode": "separate_timed_continuation_after_deadline" if expired else "original_deadline",
              "original_start_utc": datetime.fromtimestamp(original_start, timezone.utc).isoformat(),
              "original_seconds": original_seconds, "wall_seconds_since_original_start": elapsed,
              "previous_active_case_seconds": summary["elapsed_seconds"], "remaining_seconds": max(0, remaining),
              "remaining_role_steps": context.remaining_budget.steps_remaining}
    return {**packet, "context": context.model_dump(mode="json")}, timing


class TimedClient:
    """Recheck the immutable prefix and shared elapsed-time bound before every attempt."""
    def __init__(self, client, seconds):
        self.client = client
        self.deadline = time.monotonic() + seconds
        self.model = client.model

    @property
    def calls(self):
        return self.client.calls

    @property
    def fatal(self):
        return self.client.fatal

    def generate_json(self, messages, schema, budget):
        previous = verify_primary()["http_attempts"]
        seconds = min(budget.remaining_seconds, self.deadline - time.monotonic())
        if seconds <= 0 or previous + self.calls >= TOTAL_CAP:
            return ModelResult(ok=False, provider="hkgai", model=self.model, error=ErrorInfo(
                code="BUDGET_EXCEEDED", message="Continuation time or original attempt allowance exhausted."))
        return self.client.generate_json(messages, schema, budget.model_copy(update={"remaining_seconds": seconds}))


def diagnostic(directory, packet, timing, client):
    role_case = next(case for case in load_cases() if case["id"] == "s1t2")
    context = AgentContext.model_validate(packet["context"])
    if run.source_context(role_case).observations != context.observations:
        raise ValueError("Current assessment sources differ from the original worker input.")
    original = verify_primary()
    client = TimedClient(client, timing["remaining_seconds"])
    run.save(directory / "plan.json", {"case_id": "s1t2", "primary_tree_sha256": PRIMARY_SHA,
        "previous_http_attempts": original["http_attempts"], "maximum_combined_attempts": TOTAL_CAP,
        "researcher_max": 3, "generated_reviewer_max": 3, "timing": timing,
        "separate_from_primary_score": True, "repeat_control": False,
        "original_final_sha256": run.digest((PRIMARY / "researcher/final.json").read_bytes())})
    final, author = run.execute(packet, client, 3, directory / "researcher")
    artifact = run.deliver(directory, final, packet)
    text = Path(artifact["path"]).read_bytes().decode() if artifact else ""
    author.update(accepted_write=bool(artifact), score=score_case(role_case, "researcher", text=text, delivered=bool(artifact)))
    review = {"skipped": "no_accepted_research_write"}
    if artifact:
        review_packet = run.packet_for(role_case, "review-generated", packet["as_of"], artifact, original["previous_task_context"])
        remaining = max(0, client.deadline - time.monotonic())
        review_packet["context"]["remaining_budget"] = {
            "remaining_seconds": remaining, "steps_remaining": context.remaining_budget.steps_remaining - 1}
        if remaining and not client.fatal:
            judged, review, _ = run.run_stage(review_packet, client, 3, directory / "review-generated", role_case, artifact)
            review["verdict"] = run.assess_review(judged, artifact)
            review["reviewed_artifact"] = artifact["artifact_ref"]
        else:
            review = {"skipped": "time_expired_or_fatal_provider_error"}
    result = {"case_id": "s1t2", "prior_http_attempts": verify_primary()["http_attempts"],
              "new_client_attempts": client.calls, "combined_attempts": original["http_attempts"] + client.calls,
              "researcher": author, "review-generated": review, "separate_from_primary_score": True}
    run.save(directory / "summary.json", result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--smoke", action="store_true", help="Use the real worker and an offline model double.")
    mode.add_argument("--run", action="store_true", help="Consume up to six remaining calls once.")
    args = parser.parse_args()
    packet, timing = recovery_packet()
    if args.smoke:
        from evo_ma.providers import MockModelClient
        with TemporaryDirectory() as root:
            client = MockModelClient([])
            client.model, client.fatal = "offline-only", False
            result = diagnostic(Path(root), packet, timing, client)
            assert not result["researcher"]["accepted_write"] and result["researcher"]["kind"] == "fail"
            assert result["review-generated"]["skipped"] == "no_accepted_research_write" and client.calls
            print(json.dumps({"offline_http_calls": 0, "timing": timing, "recoverable_state_verified": True}))
        return
    OUTPUT.mkdir(exist_ok=False)
    client = Client.from_env(OUTPUT, TOTAL_CAP - verify_primary()["http_attempts"])
    result = diagnostic(OUTPUT, packet, timing, client)
    print(json.dumps({k: result[k] for k in ("case_id", "combined_attempts", "new_client_attempts")}))


if __name__ == "__main__":
    main()
