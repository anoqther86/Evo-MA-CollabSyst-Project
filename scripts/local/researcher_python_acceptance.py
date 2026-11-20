"""Two independent, source-conditioned Python Researcher acceptance trials."""
import argparse
from dataclasses import replace
from pathlib import Path
import os

import v44_js_loop as delivery
import v44_loop_transport as transport
import v44_python_comparison as previous
from evo_ma.agents.reviewer.report_registry import report_registry
from evo_ma.contracts import AgentContext, Observation, TaskInput, ToolResult

base = transport.base
REPORT = base.REPO / "docs/reports/role_b_python_acceptance_20261120"
TOPIC = "python_named_temporary_file"
ORIGINAL = previous.INPUTS / "author.json"
ADDENDUM = "请比较关闭后按名称重新打开文件的相关做法，说明文档是否偏好其中一种以及理由，并为这项说明提供完整的连续原文。"
AUDIT_TOKENS = 32768
LIMITS = base.CallLimits(max_calls=10, max_reserved_tokens=10 * (base.INPUT_LIMIT + AUDIT_TOKENS + 512),
                         max_input_bytes=base.INPUT_LIMIT)


def public_packet(trial):
    packet = base.load_object(ORIGINAL)
    packet["task"]["run_id"] = f"python-researcher-acceptance-{trial}"
    packet["task"]["acceptance"].append(ADDENDUM)
    packet["context"]["remaining_budget"]["remaining_seconds"] = 1700
    return packet


class Ledger(base.TopicLedger):
    """Calls and failed reservations from both runs accumulate in one file."""
    def __init__(self, path, binding, trial):
        base.BudgetLedger.__init__(self, path, LIMITS, binding)
        self.arm = "candidate"
        self.trial = trial
        self.last_request_id = None
        self.schema_title = None

    def reserve(self, reserved_tokens, provider, model, metadata=None):
        # Each trial has exactly one worker/controller, acquired by exclusive mkdir.
        # The underlying ledger separately locks every global reservation.
        if self.trial == 1 and len(self._read()["calls"]) >= 5:
            raise ValueError("Remaining five attempts are reserved for independent trial 2.")
        request_id = base.BudgetLedger.reserve(self, reserved_tokens, provider, model,
            {**metadata, "trial": self.trial, "schema_title": self.schema_title})
        self.last_request_id = request_id
        return request_id


class Client(transport.Client):
    def __init__(self, key, ledger, *, transport=None):
        super().__init__(key, ledger, transport=transport)
        self.limits = LIMITS

    def generation_parameters(self):
        return {**transport.parameters(), "max_tokens": self.settings.max_output_tokens}

    def generate_json(self, messages, schema, budget):
        self.ledger.schema_title = schema.get("title", "")
        is_critic = self.ledger.schema_title.startswith("ResearchProposalAudit")
        self.settings = replace(self.settings, max_output_tokens=AUDIT_TOKENS if is_critic else transport.OUTPUT_TOKENS)
        print(f"trial={self.ledger.trial} schema={self.ledger.schema_title} max_tokens={self.settings.max_output_tokens}", flush=True)
        return super().generate_json(messages, schema, budget)


def freeze():
    image = base.load_object(previous.IMAGE_MANIFEST)
    if base.sha_file(Path(image["candidate_path"])) != image["candidate_sha256"]:
        raise ValueError("Frozen Python runtime image changed.")
    if base.sha_file(ORIGINAL) != base.load_object(previous.INPUTS / "manifest.json")["author.json"]:
        raise ValueError("The original public author packet changed.")
    helpers = [Path(__file__), delivery.WORKER, Path(delivery.__file__), Path(transport.__file__), Path(base.__file__)]
    return {"profile": "python-researcher-acceptance-20261120", "topic": TOPIC, "max_calls": 10,
            "first_trial_limit": 5, "image": image, "public_packet_sha256": base.sha_file(ORIGINAL),
            "extra_public_criterion": ADDENDUM, "normal_parameters": transport.parameters(),
            "critic_parameters": {**transport.parameters(), "max_tokens": AUDIT_TOKENS},
            "request_timeout_s": transport.TIMEOUT,
            "package": transport.package_hashes(),
            "helpers": {str(path.relative_to(base.REPO)): base.sha_file(path) for path in helpers}}


def read_delivery(directory, artifact, packet):
    """Read the file through the report registry, independent of its audit verdict."""
    path = Path(artifact["path"])
    reference = artifact["artifact_ref"]
    sha = reference["sha256"]
    raw = (directory / "workspace/research.md").read_bytes()
    if not artifact["accepted"] or path.read_bytes() != raw or delivery.digest(raw) != sha:
        raise ValueError("Current workspace and accepted snapshot must match.")
    context = AgentContext.model_validate(packet["context"])
    read = ToolResult(request_id="accepted-report-read", ok=True,
                      data={"tool_name": "files.read", "path": "research.md", "artifact_ref": reference,
                            "text": raw.decode("utf-8")})
    context.observations.insert(0, Observation(request_id=read.request_id, type="tool", status="ok",
        payload=read.model_dump(mode="json"), evidence_event_ids=["actual-report-read-event"]))
    task = TaskInput.model_validate({**packet["task"], "assigned_agent": "reviewer", "task_kind": "review",
                                     "inputs": [reference]})
    registry = report_registry(task, context)
    return {"artifact_ref": reference, "read_bytes": len(raw), "registry_status": registry["status"],
            "pairs": registry.get("pairs", []),
            "checks": "Byte and registry binding only; semantic grading recorded independently."}


def run_trial(trial, manifest, ledger_path):
    target = REPORT / f"trial-{trial}"
    summary = target / "summary.json"
    if summary.exists():
        completed = base.load_object(summary)
        if completed["accepted"]:
            read_delivery(target, base.load_object(target / "version-1/lineage.json"), public_packet(trial))
        return completed
    # If interrupted inside a trial, keep its files and reservations for diagnosis.
    target.mkdir(exist_ok=False)
    public = target / "public"
    public.mkdir()
    packet = public_packet(trial)
    base.save(public / "input.json", packet)
    ledger = Ledger(ledger_path, {"profile": manifest["profile"], "topic": TOPIC,
                                  "manifest_sha256": base.sha_file(REPORT / "manifest.json")}, trial)
    client = Client(base.bound_key(os.environ, "deepseek"), ledger)
    image = Path(manifest["image"]["candidate_path"])
    result = transport.bridge(transport.worker_command(delivery.WORKER, public, image), packet, client, target, timeout=1750)
    final = result["worker_final"]
    artifact = delivery.deliver(target, final, packet)
    if artifact:
        base.save(target / "readback.json", read_delivery(target, artifact, packet))
    else:
        audits = [row["data"] for row in final.get("events", []) if row["event"] == "researcher_proposal_audit"]
        if audits:
            text = audits[-1].get("audit_input", {}).get("proposed_report", {}).get("content")
            if isinstance(text, str):
                (target / "unaccepted-draft.md").write_bytes(text.encode())
    rows = [row for row in ledger._read()["calls"] if row["metadata"]["trial"] == trial]
    outcome = {"trial": trial, "accepted": bool(artifact), "reply_kind": final["reply"]["kind"],
               "artifact_ref": artifact["artifact_ref"] if artifact else None,
               "http_attempts": len(rows), "statuses": [row["status"] for row in rows]}
    base.save(summary, outcome)
    print(outcome, flush=True)
    previous.history.reject_provider_configuration_failure(target)
    return outcome


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare", action="store_true", help="Freeze inputs and code; no provider requests.")
    args = parser.parse_args()
    plan = freeze()
    REPORT.mkdir(parents=True, exist_ok=True)
    manifest_path = REPORT / "manifest.json"
    if not manifest_path.exists():
        if not args.prepare:
            parser.error("Run --prepare after source freeze first.")
        base.save(manifest_path, plan)
    if base.load_object(manifest_path) != plan:
        raise ValueError("Stored manifest does not match current code and source.")
    if args.prepare:
        print("Frozen, zero HTTP attempts.", flush=True)
        return
    ledger_path = REPORT / "topic-ledger.json"
    for trial in (1, 2):
        if transport.package_hashes() != plan["package"]:
            raise ValueError("Candidate changed during comparison.")
        run_trial(trial, plan, ledger_path)


if __name__ == "__main__":
    main()
