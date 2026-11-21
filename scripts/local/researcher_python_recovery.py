"""Recover the original second trial's two exact author responses, then audit the new rendering."""
import argparse
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import researcher_python_acceptance as campaign
from evo_ma.contracts import ErrorInfo, ModelResult, canonical_json

base = campaign.base
transport = campaign.transport
ORIGINAL = campaign.REPORT / "trial-2"
ROOT = campaign.REPORT / "trial-2-followup"
LEDGER = campaign.REPORT / "topic-ledger.json"
ORIGINAL_COUNT = 7
TAG = "trial-2-source-label-recovery"
CRITIC = "ResearchProposalAuditFactPacketV1"


def digest(value):
    return campaign.delivery.digest(canonical_json(value).encode())


def history(path=LEDGER):
    manifest = campaign.REPORT / "manifest.json"
    binding = {"manifest_sha256": base.sha_file(manifest), "profile": base.load_object(manifest)["profile"],
               "topic": campaign.TOPIC}
    ledger = RecoveryLedger(path, binding, 2)
    calls = ledger._read()["calls"]
    originals = calls[:ORIGINAL_COUNT]
    if len(originals) != ORIGINAL_COUNT or any(row["metadata"].get("continuation") != TAG for row in calls[ORIGINAL_COUNT:]):
        raise ValueError("Shared original seven-call history or continuation identity changed.")
    if base.load_object(ORIGINAL / "public/input.json") != campaign.public_packet(2):
        raise ValueError("Original public task or context changed.")
    if base.load_object(ORIGINAL / "summary.json")["accepted"]:
        raise ValueError("Expected the original failed, undelivered trial.")
    tracked = ["public/input.json", "final.json", "summary.json"]
    replay = []
    for n, row in enumerate(originals[-2:], 1):
        req, res = (f"call-{n:02d}-{suffix}.json" for suffix in ("request", "result"))
        request, result = base.load_object(ORIGINAL / req), base.load_object(ORIGINAL / res)
        if (row["metadata"]["trial"] != 2 or row["metadata"]["schema_title"] != "AgentReply"
                or row["metadata"]["generation_parameters"] != transport.parameters()
                or row["status"] != "ok" or row["reported_model"] != base.MODEL
                or row["request_id"] != result["request_id"] or row["usage"] != result["result"]["usage"]
                or not result["result"]["ok"] or result["result"]["model"] != base.MODEL):
            raise ValueError("Archived author result lacks matching original provider evidence.")
        tracked.extend((req, res))
        replay.append((request, result))
    files = {name: base.sha_file(ORIGINAL / name) for name in tracked}
    return ledger, replay, {"original_files_sha256": files, "original_binding": binding,
                            "first_seven_ledger_rows_sha256": digest(originals)}


class RecoveryLedger(campaign.Ledger):
    def reserve(self, reserved_tokens, provider, model, metadata=None):
        if self.schema_title != CRITIC or sum(row["metadata"].get("continuation") == TAG
                                             for row in self._read()["calls"]) >= 2:
            raise ValueError("Only two new internal critic attempts are available.")
        return super().reserve(reserved_tokens, provider, model, {**metadata, "continuation": TAG})


class ReadyForCritic(Exception):
    """The offline controller observed the real critic request after both replays."""


class ReplayClient(campaign.Client):
    def __init__(self, key, ledger, records, *, preflight, expected_critic=None, mock_transport=None):
        super().__init__(key, ledger, transport=mock_transport)
        self.records = records
        self.preflight = preflight
        self.expected_critic = expected_critic
        self.replayed = []
        self.critic_requests = []

    def generate_json(self, messages, schema, budget):
        self.ledger.last_request_id = None
        self.last_cache_usage = (None, {"status": "not_applicable"})
        wire = digest({"messages": messages, "schema": schema, "budget": budget.model_dump(mode="json")})
        if len(self.replayed) < len(self.records):
            old, result = self.records[len(self.replayed)]
            old_messages, old_schema, old_budget = transport.validate_request(old)
            if (messages, schema, budget) != (old_messages, old_schema, old_budget):
                raise ValueError("Current author messages, schema or effective transport budget changed.")
            self.replayed.append({"source_request_id": result["request_id"], "wire_sha256": wire,
                                  "stage": "exact_saved_author_response", "new_http_attempts": 0})
            return ModelResult.model_validate(result["result"])
        if schema.get("title") != CRITIC or len(self.critic_requests) == 2:
            return ModelResult(ok=False, error=ErrorInfo(code="MODEL_ERROR", message="Only the internal critic may use continuation credits."))
        if not self.critic_requests and self.expected_critic is not None and wire != self.expected_critic:
            raise ValueError("New critic input differs from the verified offline rendering.")
        self.critic_requests.append(wire)
        if self.preflight:
            raise ReadyForCritic()
        return super().generate_json(messages, schema, budget)


def bridge(target, packet, client, image):
    return transport.bridge(transport.worker_command(campaign.delivery.WORKER, ORIGINAL / "public", image),
                            packet, client, target, timeout=850)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare", action="store_true", help="Compare original requests and reach the new critic offline.")
    args = parser.parse_args()
    ledger, records, provenance = history()
    plan = campaign.freeze()
    original = base.load_object(campaign.REPORT / "manifest.json")
    if {k: v for k, v in plan.items() if k != "package"} != {k: v for k, v in original.items() if k != "package"}:
        raise ValueError("Original image, public input, limits or shared helpers changed.")
    packet = base.load_object(ORIGINAL / "public/input.json")
    image = Path(plan["image"]["candidate_path"])
    provenance.update({"candidate": plan["package"], "controller_sha256": base.sha_file(Path(__file__)),
                       "max_new_critic_attempts": 2, "scope": "post-hoc replay of both original author responses"})
    manifest_path = ROOT / "manifest.json"
    if args.prepare:
        with TemporaryDirectory() as temporary:
            preflight = ReplayClient("offline-placeholder-no-network", ledger, records, preflight=True)
            try:
                bridge(Path(temporary), packet, preflight, image)
            except ReadyForCritic:
                pass
            if len(preflight.replayed) != 2 or len(preflight.critic_requests) != 1:
                raise ValueError("Original authors did not reach the new independent internal critic.")
            provenance.update({"replays": preflight.replayed, "first_critic_wire_sha256": preflight.critic_requests[0]})
            ROOT.mkdir(exist_ok=True)
            if not manifest_path.exists():
                base.save(manifest_path, provenance)
            if base.load_object(manifest_path) != provenance:
                raise ValueError("Stored continuation manifest changed.")
            print("Two exact author replays and one real critic request verified offline; zero HTTP attempts.", flush=True)
        return
    verified = base.load_object(manifest_path)
    if {k: v for k, v in verified.items() if k not in ("replays", "first_critic_wire_sha256")} != provenance:
        raise ValueError("The offline-verified source, original calls or recovery controller changed.")
    target = ROOT / "live"
    key = base.bound_key(os.environ, "deepseek")
    target.mkdir(exist_ok=False)
    client = ReplayClient(key, ledger, records, preflight=False, expected_critic=verified["first_critic_wire_sha256"])
    result = bridge(target, packet, client, image)
    if client.replayed != verified["replays"]:
        raise ValueError("Replayed author identity differs from preflight.")
    final = result["worker_final"]
    artifact = campaign.delivery.deliver(target, final, packet)
    if artifact:
        base.save(target / "readback.json", campaign.read_delivery(target, artifact, packet))
    new_calls = [row for row in ledger._read()["calls"] if row["metadata"].get("continuation") == TAG]
    outcome = {"accepted": bool(artifact), "reply_kind": final["reply"]["kind"],
               "artifact_ref": artifact["artifact_ref"] if artifact else None, "author_replays": client.replayed,
               "new_critic_ids": [row["request_id"] for row in new_calls], "topic_http_attempts": len(ledger._read()["calls"])}
    base.save(target / "summary.json", outcome)
    print(outcome, flush=True)


if __name__ == "__main__":
    main()
