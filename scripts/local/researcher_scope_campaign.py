"""Source-conditioned production probes and one independent Researcher generation."""
import argparse
from copy import deepcopy
import os
from pathlib import Path
import tempfile

import researcher_python_acceptance as old
from evo_ma.contracts import ErrorInfo, ModelResult, canonical_json

base, transport = old.base, old.transport
ROOT = base.REPO / "docs/reports/role_b_scope_coverage_20261120"
ARCHIVE = old.REPORT / "trial-2"
OLD_VERDICT = old.REPORT / "trial-2-final-diagnosis/live/one-provider-result.json"
PHASES = ("archived", "sample-a", "sample-b", "fresh")


def digest(value):
    return old.delivery.digest(canonical_json(value).encode())


def actions():
    result = base.load_object(ARCHIVE / "call-02-result.json")
    judgment = base.load_object(OLD_VERDICT)
    calls = {r["request_id"]:r for r in base.load_object(old.REPORT / "topic-ledger.json")["calls"]}
    for receipt in (result, judgment):
        row = calls[receipt["request_id"]]
        if row["status"] != "ok" or row["usage"] != receipt["result"]["usage"]:
            raise ValueError("Historical provider receipt does not match the saved ledger.")
    if judgment["result"]["content"]["verdict"] != "pass":
        raise ValueError("Expected the historical raw positive opinion.")
    archived = result["result"]["content"]
    good = deepcopy(archived)
    good["payload"]["arguments"]["content"] = "{{research_report}}"
    c3, c4 = good["resume_state"]["claims"][2:]
    c3["statement"] = ("当 delete=True 且 delete_on_close=False 时，单独关闭文件不立即删除文件；文件仅在上下文管理器退出时删除，"
                       "否则在文件型对象最终化时删除。文档指出这种情况下删除并不总有保证。")
    c4["statement"] = c4["statement"].replace("正常退出上下文管理器时", "退出上下文管理器时")
    handoff = good["resume_state"]["handoff"]
    handoff["status"] = "partial"
    first = handoff["addressed_criteria"].pop(0)
    handoff["gaps"] = [{"criterion": first, "reason":
        "默认参数（delete=True 且 delete_on_close=True）：引文给出关闭时立即删除，未单独给出正常退出 with 或对象最终化时的独立保证。"
        "delete=False：引文给出关闭时保留文件及忽略 delete_on_close，未单独给出正常退出 with 或对象最终化时的删除保证。",
        "next_action": "如需对这些尚未覆盖的组合给出保证，应补查明确说明相应参数和时点的一手资料。"}]
    bad = deepcopy(good)
    bad["resume_state"]["claims"][2]["statement"] = c3["statement"].replace("上下文管理器退出时", "正常退出 with 上下文时")
    return {"archived": archived, "sample-a": bad, "sample-b": good}


class PhaseLedger(old.Ledger):
    def __init__(self, path, binding, phase):
        super().__init__(path, binding, phase)
        self.phase = phase

    def reserve(self, reserved_tokens, provider, model, metadata=None):
        count = sum(c["metadata"]["trial"] == self.phase for c in self._read()["calls"])
        if self.phase != "fresh" and count >= 2:
            raise ValueError("Fixed probe exhausted its two official attempts.")
        return super().reserve(reserved_tokens, provider, model, metadata)


class Client(old.Client):
    def __init__(self, key, ledger, proposal, *, offline=False, mock_transport=None):
        super().__init__(key, ledger, transport=mock_transport)
        self.proposal, self.offline = proposal, offline
        self.injections = 0
        self.offline_schemas = []
        self.author_feedback = []
        self.author_requests = 0

    def generate_json(self, messages, schema, budget):
        self.ledger.last_request_id = None
        self.last_cache_usage = (None, {"status":"not_applicable"})
        title = schema.get("title", "")
        if title == "AgentReply":
            if self.author_requests:
                self.author_feedback.append(messages[-1]["content"])
            self.author_requests += 1
        if self.proposal is not None and title == "AgentReply":
            if self.injections == 0:
                self.injections += 1
                return ModelResult(ok=True, content=deepcopy(self.proposal))
            return ModelResult(ok=False, error=ErrorInfo(code="MODEL_ERROR", message="Fixed specimen completed; retain its original rework request."))
        if self.offline:
            self.offline_schemas.append(title)
            return ModelResult(ok=False, error=ErrorInfo(code="MODEL_ERROR", message="Offline preflight reached a model request."))
        return super().generate_json(messages, schema, budget)


def summary(final):
    audits = [e["data"] for e in final["events"] if e["event"] == "researcher_proposal_audit"]
    return {"reply_kind": final["reply"]["kind"], "audit_verdicts": [a["verdict"] for a in audits],
            "raw_model_verdicts": [(a.get("raw_judgment") or {}).get("verdict") for a in audits],
            "controller_rework_bases": [a.get("controller_rework_basis") for a in audits],
            "audit_errors": [a.get("validation_diagnostic") or a.get("error") for a in audits],
            "issues": [issue for a in audits for issue in a.get("judgment", {}).get("issues", [])],
            "validation_failures": [e["data"] for e in final["events"] if e["event"] == "researcher_validation_failure"],
            "handoff_status": (final["reply"]["resume_state"].get("handoff") or {}).get("status")}


def manifest():
    packet = base.load_object(ARCHIVE / "public/input.json")
    if packet != old.public_packet(2):
        raise ValueError("This comparison requires the unchanged original task and source.")
    proposals = actions()
    agent = old.freeze()
    return {"profile":"researcher-scope-coverage-20261120", "topic":old.TOPIC, "max_calls":10,
            "per_fixed_phase":2, "phases":list(PHASES), "runtime":agent,
            "public_sha256":digest(packet), "proposals":{k:digest(v) for k,v in proposals.items()},
            "archived_report_sha256":"70d671952a0b54d2bff19c10eb9bafb9059509ae1e2e5d4d9b9cbb227730aaf5",
            "archived_author_sha256":base.sha_file(ARCHIVE / "call-02-result.json"),
            "archived_opinion_sha256":base.sha_file(OLD_VERDICT), "runner_sha256":base.sha_file(Path(__file__))}, packet, proposals


def worker(folder, packet, client, image):
    public = folder / "public"
    public.mkdir()
    base.save(public / "input.json", packet)
    result = transport.bridge(transport.worker_command(old.delivery.WORKER, public, image), packet, client, folder, timeout=1750)
    return result["worker_final"]


def prepare(plan, packet, proposals):
    image = Path(plan["runtime"]["image"]["candidate_path"])
    checks = {}
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        for phase in PHASES:
            path = root / phase
            path.mkdir()
            ledger = PhaseLedger(root / "offline.json", {"offline":True}, phase)
            client = Client("offline-no-key-placeholder", ledger, proposals.get(phase), offline=True)
            final = worker(path, packet, client, image)
            checks[phase] = {**summary(final), "model_requests_stopped_offline":client.offline_schemas,
                             "actual_author_feedback":client.author_feedback}
            if ledger._read()["calls"]:
                raise ValueError("Offline preflight made a reservation.")
            if phase == "archived":
                for event in final["events"]:
                    if event["event"] == "researcher_proposal_audit" and event["data"]["report_sha256"] != plan["archived_report_sha256"]:
                        raise ValueError("Archived false pass probe changed report bytes.")
                if not any(row.get("code") == "CASE_EVENT_COVERAGE_MISSING" for row in checks[phase]["validation_failures"]):
                    raise ValueError("Offline historical probe did not exercise its missing-coverage path.")
            if phase == "fresh" and client.offline_schemas != ["AgentReply"]:
                raise ValueError("Fresh author preflight did not reach normal generation.")
            if phase in {"sample-a", "sample-b"} and not any(s.startswith("ResearchProposalAudit") for s in client.offline_schemas):
                raise ValueError("Matched control never reached the critic: " + str(checks[phase]))
    ROOT.mkdir(parents=True, exist_ok=True)
    for name, value in (("manifest.json", plan), ("offline-preflight.json", checks)):
        path = ROOT / name
        if path.exists():
            if name == "manifest.json" and base.load_object(path) != value:
                raise ValueError("Frozen campaign changed.")
        else:
            base.save(path, value)
    print("Offline worker checks completed. Zero provider calls.", flush=True)


def run(phase, plan, packet, proposals, key):
    target = ROOT / phase
    done = target / "summary.json"
    if done.exists():
        result = base.load_object(done)
        if result["accepted"]:
            old.read_delivery(target, base.load_object(target / "version-1/lineage.json"), packet)
        return
    target.mkdir(exist_ok=False)
    ledger = PhaseLedger(ROOT / "topic-ledger.json", {"profile":plan["profile"], "topic":plan["topic"],
                         "manifest_sha256":base.sha_file(ROOT / "manifest.json")}, phase)
    proposal = proposals.get(phase)
    client = Client(key, ledger, proposal)
    if proposal is not None:
        base.save(target / "fixed-proposal.json", proposal)
    final = worker(target, packet, client, Path(plan["runtime"]["image"]["candidate_path"]))
    artifact = old.delivery.deliver(target, final, packet)
    if artifact:
        base.save(target / "readback.json", old.read_delivery(target, artifact, packet))
    records = [c for c in ledger._read()["calls"] if c["metadata"]["trial"] == phase]
    outcome = {**summary(final), "accepted":bool(artifact), "phase":phase, "fixed_author_injections":client.injections,
               "artifact_ref":artifact["artifact_ref"] if artifact else None, "official_attempts":len(records),
               "official_request_ids":[r["request_id"] for r in records], "actual_author_feedback":client.author_feedback}
    base.save(done, outcome)
    print(phase, "accepted", bool(artifact), "attempts", len(records), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare", action="store_true")
    parser.add_argument("--phase", choices=PHASES, help="Run a single independent stage or resume remaining stages.")
    args = parser.parse_args()
    plan, packet, proposals = manifest()
    if args.prepare:
        prepare(plan, packet, proposals)
        return
    if plan != base.load_object(ROOT / "manifest.json"):
        raise ValueError("Candidate or public controls changed after preflight.")
    key = base.bound_key(os.environ, "deepseek")
    for phase in (args.phase,) if args.phase else PHASES:
        if plan["runtime"]["package"] != transport.package_hashes():
            raise ValueError("Candidate package changed during campaign.")
        run(phase, plan, packet, proposals, key)


if __name__ == "__main__":
    main()
