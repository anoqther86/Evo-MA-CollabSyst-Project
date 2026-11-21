"""Offline by default. An approved three-attempt addendum for the last genuine author proposal."""
import argparse
from dataclasses import replace
import json
import os
from pathlib import Path
import tempfile

import researcher_scope_followup as prior
from evo_ma.contracts import ErrorInfo, ModelResult

study, base, old = prior.study, prior.base, prior.old
ROOT = study.ROOT / "scope-addendum"
LIMITS = replace(old.LIMITS, max_calls=3, max_reserved_tokens=3 * (base.INPUT_LIMIT + old.AUDIT_TOKENS + 512))


class AddendumLedger(old.Ledger):
    def __init__(self, path, binding):
        base.BudgetLedger.__init__(self, path, LIMITS, binding)
        self.trial = "three-attempt-addendum"
        self.arm, self.last_request_id, self.schema_title = "candidate", None, None

    def reserve(self, reserved_tokens, provider, model, metadata=None):
        index = len(self._read()["calls"])
        if not (index == 0 and self.schema_title == "AgentReply" or
                1 <= index <= 2 and self.schema_title.startswith("ResearchProposalAudit")):
            raise ValueError("Only one new author correction and two internal critic attempts are available.")
        return super().reserve(reserved_tokens, provider, model, metadata)


class AddendumClient(prior.ResubmitClient):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.first_critic = None

    def generate_json(self, messages, schema, budget):
        if schema.get("title", "").startswith("ResearchProposalAudit"):
            if self.first_critic is None:
                self.first_critic = study.digest([messages, schema])
            elif (not messages or self.first_critic != study.digest([messages[:-1], schema])
                    or messages[-1]["role"] != "user" or "corrected" not in messages[-1]["content"][:150].lower()):
                self.ledger.last_request_id = None
                self.last_cache_usage = (None, {"status":"not_applicable"})
                return ModelResult(ok=False, error=ErrorInfo(code="BUDGET_EXCEEDED",
                    message="The optional third slot is for formatting repair of the same critic response."))
        return super().generate_json(messages, schema, budget)


def authenticate():
    history, _, _ = prior.original_history()
    rows = history._read()["calls"]
    folder = prior.ROOT / "live"
    summary = base.load_object(folder / "summary.json")
    if (len(rows) != 10 or summary["accepted"] or summary["shared_topic_http_attempts"] != 10
            or [r["request_id"] for r in rows[-3:]] != summary["official_request_ids"]):
        raise ValueError("Expected the completed ten-attempt experiment and authentic unaccepted final proposal.")
    for n, row in enumerate(rows[-3:], 2):
        record = base.load_object(folder / f"call-{n:02d}-result.json")
        request = base.load_object(folder / f"call-{n:02d}-request.json")
        if (row["metadata"]["trial"] != prior.PHASE or record["request_id"] != row["request_id"]
                or not record["result"]["ok"] or row["status"] != "ok" or row["usage"] != record["result"]["usage"]
                or row["reported_model"] != base.MODEL or row["metadata"]["schema_title"] != request["schema"]["title"]):
            raise ValueError("Authenticated final-stage request or provider response changed.")
    raw = base.load_object(folder / "call-02-result.json")
    action = raw["result"]["content"]
    wire = base.load_object(folder / "call-03-request.json")
    view = json.loads(wire["messages"][1]["content"])
    report = view["proposed_report"]
    packet = base.load_object(folder / "public/input.json")
    known = old.public_packet(2)
    packet["context"]["remaining_budget"] = known["context"]["remaining_budget"]
    if (packet != known or view["task"] != packet["task"] or action["kind"] != "tool"
            or action["payload"]["tool_name"] != "files.write" or rows[-3]["metadata"]["schema_title"] != "AgentReply"
            or report["claims"] != action["resume_state"]["claims"]
            or view["audit_binding"]["report_sha256"] != old.delivery.digest(report["content"].encode())):
        raise ValueError("Authentic author, claims, earlier audited report, task or sources do not match.")
    events = [e["data"] for e in base.load_object(folder / "final.json")["events"] if e["event"] == "researcher_proposal_audit"]
    if len(events) != 2 or any(e["verdict"] != "unavailable" or e["audit_input"]["proposed_report"] != report for e in events):
        raise ValueError("The final recorded unavailable audits belong to a different report.")
    # A new, labeled time window and run ID; original user task, criteria, receipt and proposed author action stay intact.
    packet["task"]["run_id"] = "scope-coverage-addendum-resubmission"
    return action, packet, {"ten_call_ledger_sha256":base.sha_file(history.path), "ten_original_ids":[r["request_id"] for r in rows],
        "author_request_id":raw["request_id"], "raw_author_file_sha256":base.sha_file(folder / "call-02-result.json"),
        "proposal_sha256":study.digest(action), "prior_report_sha256":view["audit_binding"]["report_sha256"],
        "new_task_sha256":study.digest(packet), "time_basis":"new timed run resubmitting an authentic prior proposal"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--prepare", action="store_true", help="Offline, no reservations.")
    group.add_argument("--run-approved-addendum", action="store_true", help="Use only after the user grants a new three-call allowance.")
    args = parser.parse_args()
    action, packet, proof = authenticate()
    runtime = old.freeze()
    manifest = ROOT / "manifest.json"
    proof.update({"candidate_package":runtime["package"], "controller_sha256":base.sha_file(Path(__file__)),
                  "helpers":{str(Path(m.__file__).name):base.sha_file(Path(m.__file__)) for m in (prior, study)},
                  "max_new_calls":3, "image_sha256":runtime["image"]["candidate_sha256"]})
    image = Path(runtime["image"]["candidate_path"])
    if args.prepare:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            ledger = AddendumLedger(folder / "mock-ledger.json", {"offline":True})
            client = AddendumClient("mock-offline-placeholder", ledger, action, offline=True)
            study.worker(folder, packet, client, image)
            if client.offline_schemas != ["AgentReply"] or len(client.author_feedback) != 1:
                raise ValueError("Ordinary production did not ask the author to correct the archived proposal.")
            feedback = client.author_feedback[0]
            diagnostics, _ = json.JSONDecoder().raw_decode(feedback.partition("Diagnostic DATA: ")[2])
            if not any(d.get("claim_id") == "C2" and d.get("code") == "CASE_EXCLUSIVITY_UNSUPPORTED"
                       for d in diagnostics if isinstance(d, dict)):
                raise ValueError("Genuine repair prompt does not specifically identify C2 exclusivity: " + feedback[:1400])
            proof["actual_repair_feedback"] = feedback
        ROOT.mkdir(exist_ok=True)
        if not manifest.exists():
            base.save(manifest, proof)
        if proof != base.load_object(manifest):
            raise ValueError("Offline addendum snapshot changed.")
        print("C2 repair prompt reached, zero paid attempts. Separate new timed run; original 10 preserved.")
        return
    verified = base.load_object(manifest)
    if {k:v for k,v in verified.items() if k != "actual_repair_feedback"} != proof:
        raise ValueError("Earlier ten-call history, candidate or addendum input changed.")
    key = base.bound_key(os.environ, "deepseek")
    target = ROOT / "live"
    target.mkdir(exist_ok=False)
    ledger = AddendumLedger(ROOT / "three-attempt-ledger.json", {"original_ten_sha256":proof["ten_call_ledger_sha256"],
                            "addendum_manifest_sha256":base.sha_file(manifest), "topic":old.TOPIC})
    client = AddendumClient(key, ledger, action, expected_feedback=verified["actual_repair_feedback"])
    final = study.worker(target, packet, client, image)
    artifact = old.delivery.deliver(target, final, packet)
    if artifact:
        base.save(target / "readback.json", old.read_delivery(target, artifact, packet))
    if base.sha_file(study.ROOT / "topic-ledger.json") != proof["ten_call_ledger_sha256"]:
        raise ValueError("Original closed ledger changed during addendum.")
    live = ledger._read()["calls"]
    base.save(target / "summary.json", {**study.summary(final), "accepted":bool(artifact),
              "actual_author_feedback":client.author_feedback, "artifact_ref":artifact["artifact_ref"] if artifact else None,
              "source_author_request_id":proof["author_request_id"], "addendum_ids":[r["request_id"] for r in live],
              "original_attempts":10, "addendum_attempts":len(live), "time_basis":proof["time_basis"]})
    print("accepted", bool(artifact), "original calls", 10, "addendum calls", len(live), flush=True)


if __name__ == "__main__":
    main()
