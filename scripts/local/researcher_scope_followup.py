"""One ordinary final-source Researcher step under the existing ten-attempt ledger."""
import argparse
import math
import os
from pathlib import Path, PurePosixPath
import tempfile
import time
import json

import researcher_scope_campaign as study
from evo_ma.contracts import ModelResult

base, old = study.base, study.old
ROOT = study.ROOT / "final-source-followup"
PHASE = "final-source-followup"


def original_history():
    old_plan = base.load_object(study.ROOT / "manifest.json")
    binding = {"profile": old_plan["profile"], "topic": old_plan["topic"],
               "manifest_sha256": base.sha_file(study.ROOT / "manifest.json")}
    ledger = old.Ledger(study.ROOT / "topic-ledger.json", binding, PHASE)
    rows = ledger._read()["calls"]
    historical = [r for r in rows if r["metadata"]["trial"] != PHASE]
    if rows[:len(historical)] != historical:
        raise ValueError("Original and follow-up trial reservations interleave.")
    seen, artifacts = [], {}
    for name in study.PHASES:
        folder = study.ROOT / name
        summary = base.load_object(folder / "summary.json")
        receipts = []
        for path in sorted(folder.glob("call-*-result.json")):
            record = base.load_object(path)
            if record["request_id"] is None:
                continue
            receipts.append(record["request_id"])
            row = historical[len(seen)]
            if (row["request_id"] != record["request_id"] or row["metadata"]["trial"] != name
                    or row["model"] != base.MODEL or row["provider"] != "deepseek"
                    or record["result"]["ok"] and row["usage"] != record["result"]["usage"]):
                raise ValueError("Saved provider receipt and shared ledger disagree.")
            seen.append(record["request_id"])
        if receipts != summary["official_request_ids"]:
            raise ValueError("Phase summary and receipts disagree.")
        artifacts[name] = {p.name:base.sha_file(p) for p in (folder / "summary.json", folder / "final.json")}
        if summary["accepted"]:
            packet = base.load_object(folder / "public/input.json")
            version = folder / "version-1"
            archive = base.load_object(version / "lineage.json")
            ref = summary["artifact_ref"]
            snapshot = version / "research.md"
            relative = snapshot.relative_to(base.REPO).as_posix()
            stored = PurePosixPath(archive["path"].replace("\\", "/"))
            if (not stored.as_posix().endswith("/" + relative) or ".." in stored.parts
                    or ref != archive["artifact_ref"] or ref["version"] != 1 or archive["logical_path"] != "research.md"
                    or archive["validated_proposal_audit"]["report_sha256"] != ref["sha256"]):
                raise ValueError("Original accepted snapshot path or artifact binding changed.")
            # The same evidence directory is mounted under different roots on Windows, WSL and in the test image.
            old.read_delivery(folder, {**archive, "path":str(snapshot)}, packet)
    if len(seen) != len(historical):
        raise ValueError("Unattributed historical provider attempt.")
    return ledger, old_plan, {"historical_attempts": len(seen), "original_rows_sha256":study.digest(historical),
        "verified_history":artifacts, "original_binding":binding}


def resubmission_packet(packet, started_at, now):
    from copy import deepcopy
    value = deepcopy(packet)
    remaining = value["context"]["remaining_budget"]
    seconds = math.floor(remaining["remaining_seconds"] - max(0, now - started_at))
    if seconds <= 0 or remaining["steps_remaining"] < 2:
        raise ValueError("The original task deadline or step allowance has elapsed.")
    remaining["remaining_seconds"], remaining["steps_remaining"] = seconds, remaining["steps_remaining"] - 1
    return value


def authenticated_proposal(folder, ledger):
    author_path, audit_path = folder / "call-02-result.json", folder / "call-03-request.json"
    author = base.load_object(author_path)
    request = base.load_object(folder / "call-02-request.json")
    old_critic = base.load_object(audit_path)
    report = json.loads(old_critic["messages"][1]["content"])["proposed_report"]
    events = [r["data"] for r in base.load_object(folder / "final.json")["events"]
              if r["event"] == "researcher_proposal_audit"]
    action = author["result"]["content"]
    rows = [r for r in ledger._read()["calls"] if r["request_id"] == author["request_id"]]
    if (len(rows) != 1 or rows[0]["metadata"]["trial"] != "fresh" or rows[0]["status"] != "ok"
            or request["schema"]["title"] != "AgentReply" or rows[0]["metadata"]["schema_title"] != "AgentReply"
            or not author["result"]["ok"] or action["kind"] != "tool" or action["payload"]["tool_name"] != "files.write"
            or not events or any(e["verdict"] != "unavailable" or e["audit_input"]["proposed_report"] != report for e in events)
            or [(c["claim_id"],c["statement"]) for c in action["resume_state"]["claims"]]
            != [(c["claim_id"],c["statement"]) for c in report["claims"]]):
        raise ValueError("Archived author proposal or corresponding unavailable audit changed.")
    return action, {"archived_author_request_id":author["request_id"],"archived_proposal_sha256":study.digest(action),
                    "archived_report_sha256":old.delivery.digest(report["content"].encode()),
                    "original_author_result_sha256":base.sha_file(author_path),"original_critic_request_sha256":base.sha_file(audit_path)}


class ResubmitClient(study.Client):
    """Submit the single genuine proposal, then delegate every decision to production."""
    def __init__(self, key, ledger, action, *, expected_feedback=None, **kwargs):
        super().__init__(key, ledger, None, **kwargs)
        self.archived = action
        self.expected_feedback = expected_feedback

    def generate_json(self, messages, schema, budget):
        if not self.author_requests:
            if schema.get("title") != "AgentReply":
                raise ValueError("First production request is not author generation.")
            self.author_requests = 1
            self.ledger.last_request_id = None
            self.last_cache_usage = (None, {"status":"not_applicable"})
            return ModelResult(ok=True, content=self.archived)
        if self.author_requests == 1 and self.expected_feedback is not None:
            if schema.get("title") != "AgentReply" or messages[-1]["content"] != self.expected_feedback:
                raise ValueError("Frozen production repair request changed before the first paid call.")
        return super().generate_json(messages, schema, budget)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare", action="store_true")
    args = parser.parse_args()
    ledger, original, proven = original_history()
    plan, packet, _ = study.manifest()
    if ({k:v for k,v in plan.items() if k != "runtime"} != {k:v for k,v in original.items() if k != "runtime"}
            or {k:v for k,v in plan["runtime"].items() if k != "package"} !=
            {k:v for k,v in original["runtime"].items() if k != "package"}):
        raise ValueError("Original task, fixtures, controller or runtime image changed.")
    fresh = study.ROOT / "fresh"
    accepted = base.load_object(fresh / "summary.json")["accepted"]
    if accepted or packet != base.load_object(fresh / "public/input.json"):
        raise ValueError("Fresh historical packet differs from the shared public question.")
    action, identification = authenticated_proposal(fresh, ledger)
    method = "post-hoc resubmission of original author action to new production guard"
    next_packet = resubmission_packet(packet, (fresh / "public/input.json").stat().st_mtime, time.time())
    if len(ledger._read()["calls"]) + 2 > 10:
        raise ValueError("An author/critic pair cannot fit within the remaining historical allowance.")
    proven.update({**identification, "candidate_package":plan["runtime"]["package"], "controller_sha256":base.sha_file(Path(__file__)),
                   "method":method, "continuation_state_sha256":study.digest(next_packet["context"]["resume_state"]),
                   "remaining_http_allowance":10 - proven["historical_attempts"]})
    image = Path(plan["runtime"]["image"]["candidate_path"])
    manifest = ROOT / "manifest.json"
    if args.prepare:
        with tempfile.TemporaryDirectory() as tmp:
            client = ResubmitClient("offline-followup-placeholder", ledger, action, offline=True)
            final = study.worker(Path(tmp), next_packet, client, image)
            if client.offline_schemas != ["AgentReply"] or len(client.author_feedback) != 1:
                raise ValueError("Production did not request author repair before the critic.")
            diagnostics = study.summary(final)["validation_failures"]
            if not any("C3" in str(row) or 2 in row.get("claim_indices", []) for row in diagnostics) and "C3" not in client.author_feedback[0]:
                raise ValueError("The authentic repair message did not identify the third claim: " + str(diagnostics))
            proven["actual_preflight_repair_feedback"] = client.author_feedback[0]
        ROOT.mkdir(exist_ok=True)
        if not manifest.exists():
            base.save(manifest, proven)
        if base.load_object(manifest) != proven:
            raise ValueError("Stored final-source manifest differs.")
        print(method, proven["remaining_http_allowance"], "requests available; zero spent on preflight.")
        return
    prepared = base.load_object(manifest)
    if {k:v for k,v in prepared.items() if k != "actual_preflight_repair_feedback"} != proven:
        raise ValueError("Final-source preflight no longer matches history, branch or candidate.")
    key = base.bound_key(os.environ, "deepseek")
    target = ROOT / "live"
    target.mkdir(exist_ok=False)
    client = ResubmitClient(key, ledger, action, expected_feedback=prepared["actual_preflight_repair_feedback"])
    current = study.worker(target, next_packet, client, image)
    artifact = old.delivery.deliver(target, current, next_packet)
    if artifact:
        base.save(target / "readback.json", old.read_delivery(target, artifact, next_packet))
    rows = ledger._read()["calls"]
    result = {**study.summary(current), "accepted":bool(artifact), "method":method,
              "actual_author_feedback":client.author_feedback, "artifact_ref":artifact["artifact_ref"] if artifact else None,
              "official_request_ids":[r["request_id"] for r in rows if r["metadata"]["trial"] == PHASE],
              "shared_topic_http_attempts":len(rows)}
    base.save(target / "summary.json", result)
    print(method, "accepted", bool(artifact), "total official calls", len(rows), flush=True)


if __name__ == "__main__":
    main()
