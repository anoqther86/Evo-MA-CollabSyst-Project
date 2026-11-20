"""Test recovery from the *actual incorrect* first readings on Python B and A.

Only the second reader is live. Both samples reuse the original topic ledger.
"""
import json
import os
from pathlib import Path

import v44_loop_transport as transport
import v44_python_comparison as comparison
from evo_ma.contracts import ModelResult, ModelUsage

base = transport.base
results = comparison.OUT / "results"


class FollowupLedger(base.TopicLedger):
    def __init__(self, path, binding, sample, package_sha):
        base.BudgetLedger.__init__(self, path, transport.LIMITS, binding)
        self.arm = "candidate"
        self.sample = sample
        self.package_sha = package_sha

    def reserve(self, reserved_tokens, provider, model, metadata=None):
        self.last_request_id = base.BudgetLedger.reserve(
            self, reserved_tokens, provider, model,
            {**metadata, "phase": self.sample + "-fresh-second-reading", "package_sha256": self.package_sha})
        return self.last_request_id


class ReinspectClient(transport.Client):
    """Inject one recorded judgment as data, then permit exactly one request."""
    def __init__(self, key, ledger, request, recorded):
        super().__init__(key, ledger)
        self.request = request
        self.recorded = ModelResult.model_validate(recorded)
        self.counter = 0

    def generate_json(self, messages, schema, budget):
        self.counter += 1
        if self.counter == 1:
            if (not self.recorded.ok or schema != self.request["schema"]
                    or json.loads(messages[-1]["content"]) != json.loads(self.request["messages"][-1]["content"])):
                raise ValueError("Saved first reading does not describe this exact fragment and quotation inventory.")
            self.ledger.last_request_id = None
            return self.recorded.model_copy(update={"usage": ModelUsage()})
        if self.counter != 2:
            raise ValueError("Only one new full-report reading is authorized per follow-up input.")
        return super().generate_json(messages, schema, budget)


def run():
    path = results / "topic-ledger.json"
    original = base.load_object(path)
    manifest = base.load_object(results / "manifest.json")
    if (original["binding"] != manifest["binding"] or original["binding"]["profile"] != "v44-python"
            or len(original["calls"]) > 10 or not (results / "author/final.json").is_file()):
        raise ValueError("The original ten-call comparison must have finished first.")
    if not all(row["metadata"]["phase"] in comparison.PHASES for row in original["calls"]):
        raise ValueError("The post-hoc comparison was already attempted.")
    remaining = 10 - len(original["calls"])
    if not remaining:
        raise ValueError("No Python calls remain.")
    directory = comparison.OUT / "reinspection"
    directory.mkdir(exist_ok=False)
    package = transport.package_hashes()
    fingerprint = comparison.history.digest(json.dumps(package, sort_keys=True).encode())
    image = base.load_object(comparison.IMAGE_MANIFEST)
    if base.sha_file(Path(image["candidate_path"])) != manifest["binding"]["image"]:
        raise ValueError("Runtime image changed.")
    base.save(directory / "manifest.json", {"ledger_before_sha256": base.sha_file(path),
        "original_attempts": len(original["calls"]), "frozen_candidate": package,
        "campaign": "post-hoc adverse-reading recovery", "live_stage": "second reader only",
        "order": ["sample-b", "sample-a"][:remaining]})
    for sample in ["sample-b", "sample-a"][:remaining]:
        if transport.package_hashes() != package:
            raise ValueError("Candidate changed after follow-up freeze.")
        prior = results / sample
        recorded = base.load_object(prior / "call-01-result.json")
        if not any(row["request_id"] == recorded["request_id"] and row["metadata"]["phase"] == sample
                   and row["status"] == "ok" for row in original["calls"]):
            raise ValueError("Missing authentic first reading.")
        public = prior / "public"
        packet = base.load_object(public / "input.json")
        if packet != base.load_object(comparison.INPUTS / (sample + ".json")):
            raise ValueError("The original report or review task changed.")
        folder = directory / sample
        folder.mkdir()
        current = base.load_object(path)
        ledger = FollowupLedger(path, original["binding"], sample, fingerprint)
        client = ReinspectClient(base.bound_key(os.environ, "deepseek"), ledger,
                                 base.load_object(prior / "call-01-request.json"), recorded["result"])
        summary = transport.bridge(transport.worker_command(comparison.history.WORKER, public, Path(image["candidate_path"])),
                                   packet, client, folder, timeout=680)
        after = base.load_object(path)
        if not (after["calls"][:len(current["calls"])] == current["calls"]
                and len(after["calls"]) <= min(10, len(current["calls"]) + 1)):
            raise ValueError("Python topic accounting changed unexpectedly.")
        base.save(folder / "provenance.json", {"recorded_first_reader_request_id": recorded["request_id"],
            "new_attempts": len(after["calls"]) - len(current["calls"]),
            "verdict": summary["worker_final"]["reply"]["payload"].get("verdict")})
        print(sample, summary["worker_final"]["reply"]["payload"].get("verdict"), flush=True)


if __name__ == "__main__":
    run()
