"""One new internal opinion on the unchanged trial-2 draft, for actionable rework only."""
import argparse
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import researcher_python_recovery as replay
from evo_ma.contracts import ErrorInfo, ModelResult

base, campaign = replay.base, replay.campaign
PRIOR = replay.ROOT / "live"
ROOT = campaign.REPORT / "trial-2-final-diagnosis"
TAG = "unchanged-draft-final-diagnosis"
SAME_FIELDS = ("proposed_report", "task", "human_requirements", "claim_fragment_catalog",
               "source_receipt_index", "source_receipts_omitted_from_index", "step_catalog", "evidence_policy")


def stable_view(view):
    return {**{name: view[name] for name in SAME_FIELDS}, "binding": {
        k: v for k, v in view["audit_binding"].items() if k != "critic_version"}}


def adverse_excerpts(judgment, claims):
    found = {}
    for check in judgment["claim_checks"]:
        span = check.get("uncovered_excerpt")
        cid = check["claim_id"]
        if (check["assessment"] in {"revise", "insufficient"} and isinstance(span, str)
                and span.strip() and cid in claims and span in claims[cid]):
            found[cid] = span
    if not found:
        raise ValueError("Prior critic has no attributable adverse claim excerpt.")
    return found


def bind_history():
    ledger, authors, original = replay.history()
    rows = ledger._read()["calls"]
    summary = base.load_object(PRIOR / "summary.json")
    final = base.load_object(PRIOR / "final.json")
    prior_manifest = base.load_object(replay.ROOT / "manifest.json")
    params = base.load_object(campaign.REPORT / "manifest.json")["critic_parameters"]
    events = [event["data"] for event in final["events"] if event["event"] == "researcher_proposal_audit"]
    if (len(rows) not in (9, 10) or len(events) != 2 or summary["accepted"] or final["reply"]["kind"] != "fail"
            or summary["topic_http_attempts"] != 9 or prior_manifest["replays"] != summary["author_replays"]
            or any(original[k] != prior_manifest[k] for k in original)
            or summary["new_critic_ids"] != [r["request_id"] for r in rows[7:9]]
            or (len(rows) == 10 and rows[-1]["metadata"].get("diagnosis") != TAG)):
        raise ValueError("Prior nine-call campaign, unsuccessful recovery or replay identity changed.")
    files = {"summary.json", "final.json"}
    previous = []
    unchanged = None
    for n, (row, event) in enumerate(zip(rows[7:9], events), 3):
        req, res = (f"call-{n:02d}-{suffix}.json" for suffix in ("request", "result"))
        files.update((req, res))
        old = base.load_object(PRIOR / req)
        result = base.load_object(PRIOR / res)
        view = json.loads(old["messages"][1]["content"])
        fixed = stable_view(view)
        raw = result["result"]["content"]
        if (not result["result"]["ok"] or result["request_id"] != row["request_id"]
                or row["status"] != "ok" or row["reported_model"] != base.MODEL or row["metadata"]["trial"] != 2
                or row["metadata"]["generation_parameters"] != params
                or row["metadata"]["schema_title"] != replay.CRITIC or old["schema"]["title"] != replay.CRITIC
                or row["usage"] != result["result"]["usage"] or raw != event["raw_judgment"]
                or event["response_sha256"] != replay.digest(raw) or event["verdict"] != "unavailable"
                or raw["verdict"] not in ("revise", "insufficient")
                or event["validation_diagnostic"]["reason"] != "ISSUE_BINDING"
                or event["report_sha256"] != view["audit_binding"]["report_sha256"]
                or event["report_sha256"] != campaign.delivery.digest(view["proposed_report"]["content"].encode())
                or stable_view(event["audit_input"]) != fixed or (unchanged is not None and fixed != unchanged)):
            raise ValueError("Original failed audit or report/claim/source binding changed.")
        unchanged = fixed
        claims = {c["claim_id"]: c["statement"] for c in view["proposed_report"]["claims"]}
        previous.append({"request_id": result["request_id"], "original_adverse_claim_excerpts": adverse_excerpts(raw, claims),
                         "raw_sha256": replay.digest(raw), "validation_reason": "ISSUE_BINDING"})
    verified = {**original, "prior_recovery_manifest_sha256": base.sha_file(replay.ROOT / "manifest.json"),
                "prior_files_sha256": {name: base.sha_file(PRIOR / name) for name in sorted(files)},
                "first_nine_ledger_rows_sha256": replay.digest(rows[:9]), "prior_adverse_records": previous,
                "unchanged_report_and_evidence_sha256": replay.digest(unchanged)}
    return DiagnosticLedger(replay.LEDGER, ledger.binding, 2), authors, verified


class DiagnosticLedger(campaign.Ledger):
    def reserve(self, reserved_tokens, provider, model, metadata=None):
        if len(self._read()["calls"]) != 9 or not self.schema_title.startswith("ResearchProposalAuditFactPacket"):
            raise ValueError("Only the tenth shared credit is available for the internal critic.")
        return super().reserve(reserved_tokens, provider, model, {**metadata, "continuation": replay.TAG, "diagnosis": TAG})


def denied():
    return ModelResult(ok=False, error=ErrorInfo(code="MODEL_ERROR", message="Diagnostic only: unchanged adverse draft cannot be approved or rewritten."))


class DiagnosticClient(replay.ReplayClient):
    def __init__(self, *args, expected_draft, output, **kwargs):
        super().__init__(*args, **kwargs)
        self.expected_draft, self.output = expected_draft, output
        self.denied_pass = False

    def generate_json(self, messages, schema, budget):
        if len(self.replayed) < len(self.records):
            return super().generate_json(messages, schema, budget)
        self.ledger.last_request_id = None
        self.last_cache_usage = (None, {"status": "not_applicable"})
        if self.critic_requests or not schema.get("title", "").startswith("ResearchProposalAuditFactPacket"):
            return denied()
        if replay.digest(stable_view(json.loads(messages[1]["content"]))) != self.expected_draft:
            raise ValueError("Prior audit and current critic are bound to different report, facts, task or sources.")
        wire = replay.digest({"messages": messages, "schema": schema, "budget": budget.model_dump(mode="json")})
        if self.expected_critic is not None and wire != self.expected_critic:
            raise ValueError("Updated diagnostic input changed after its offline check.")
        self.critic_requests.append(wire)
        if self.preflight:
            raise replay.ReadyForCritic()
        result = campaign.Client.generate_json(self, messages, schema, budget)
        base.save(self.output / "one-provider-result.json", {"request_id": self.ledger.last_request_id,
                  "result": result.model_dump(mode="json")})
        if result.ok and result.content.get("verdict") not in ("revise", "insufficient"):
            self.denied_pass = True
            return denied()
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare", action="store_true")
    args = parser.parse_args()
    ledger, authors, proven = bind_history()
    package = campaign.freeze()
    original = base.load_object(campaign.REPORT / "manifest.json")
    if {k:v for k,v in package.items() if k != "package"} != {k:v for k,v in original.items() if k != "package"}:
        raise ValueError("Original image, task or shared transport changed.")
    proven.update({"current_package": package["package"], "controller_sha256": base.sha_file(Path(__file__)),
                   "replay_controller_sha256": base.sha_file(Path(replay.__file__)), "limit": 1,
                   "deliverable": "diagnosis only; all release/write routes disabled"})
    packet = base.load_object(replay.ORIGINAL / "public/input.json")
    image = Path(package["image"]["candidate_path"])
    manifest_path = ROOT / "manifest.json"
    if args.prepare:
        with TemporaryDirectory() as tmp:
            target = Path(tmp)
            client = DiagnosticClient("offline-only-no-network", ledger, authors, preflight=True, output=target,
                                      expected_draft=proven["unchanged_report_and_evidence_sha256"])
            try:
                replay.bridge(target, packet, client, image)
            except replay.ReadyForCritic:
                pass
            if len(client.replayed) != 2 or len(client.critic_requests) != 1:
                raise ValueError("Preflight did not reach the isolated critic.")
            request = base.load_object(target / "call-03-request.json")
            view = json.loads(request["messages"][1]["content"])
            adverse_ids = {cid for row in proven["prior_adverse_records"] for cid in row["original_adverse_claim_excerpts"]}
            if not adverse_ids <= set(view.get("issue_claim_ids", [])):
                raise ValueError("Updated critic did not receive exact anchors for the disputed claims.")
            proven.update({"author_replays": client.replayed, "diagnostic_wire_sha256": client.critic_requests[0],
                           "available_issue_claim_ids": view["issue_claim_ids"]})
            ROOT.mkdir(exist_ok=True)
            if not manifest_path.exists():
                base.save(manifest_path, proven)
            if proven != base.load_object(manifest_path):
                raise ValueError("Diagnostic manifest changed.")
            print("Both original authors and prior adverse judgments verified; identical draft reached critic offline.")
        return
    verified = base.load_object(manifest_path)
    if {k:v for k,v in verified.items() if k not in ("author_replays", "diagnostic_wire_sha256", "available_issue_claim_ids")} != proven:
        raise ValueError("Diagnostic source or bound history changed.")
    target = ROOT / "live"
    key = base.bound_key(os.environ, "deepseek")
    target.mkdir(exist_ok=False)
    client = DiagnosticClient(key, ledger, authors, preflight=False, output=target,
                  expected_draft=proven["unchanged_report_and_evidence_sha256"], expected_critic=verified["diagnostic_wire_sha256"])
    result = replay.bridge(target, packet, client, image)
    final = result["worker_final"]
    if client.replayed != verified["author_replays"]:
        raise ValueError("Author replay attribution changed.")
    audits = [e["data"] for e in final["events"] if e["event"] == "researcher_proposal_audit"]
    diagnosis = next((e["judgment"] for e in audits if e.get("verdict") in {"revise","insufficient"}), None)
    rows = ledger._read()["calls"]
    outcome = {"accepted": False, "written": False, "raw_pass_or_nonnegative_blocked": client.denied_pass,
               "validated_actionable_negative": bool(diagnosis), "verdict": diagnosis["verdict"] if diagnosis else None,
               "issues": diagnosis["issues"] if diagnosis else [], "new_critic_ids": [
                   row["request_id"] for row in rows if row["metadata"].get("diagnosis") == TAG],
               "shared_topic_http_attempts": len(rows), "artifact_ref": None}
    base.save(target / "summary.json", outcome)
    print(outcome, flush=True)


if __name__ == "__main__":
    main()
