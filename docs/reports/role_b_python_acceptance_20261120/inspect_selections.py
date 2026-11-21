"""Trace author choices and verify literal evidence against the public receipt. Offline."""
import hashlib
import json
from pathlib import Path


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def inspect(trial):
    packet = read(trial / "public/input.json")
    receipts = {}
    for observation in packet["context"]["observations"]:
        data = observation["payload"].get("data", {})
        if data.get("tool_name") == "search.fetch":
            for event in observation["evidence_event_ids"]:
                receipts[(data["url"], event)] = data["text"]
    proposals = []
    for file in sorted(trial.glob("call-*-request.json")):
        request = read(file)
        answer = read(file.with_name(file.name.replace("-request", "-result")))["result"]
        raw = answer.get("content") or {}
        claims = raw.get("resume_state", {}).get("claims", [])
        if (raw.get("payload") or {}).get("tool_name") != "files.write" or not claims:
            continue
        choices = {}
        for message in request["messages"]:
            if message["role"] != "user":
                continue
            try:
                data = json.loads(message["content"])
            except ValueError:
                continue
            if isinstance(data, dict):
                for row in data.get("evidence_choice_catalog", {}).get("choices", []):
                    choices[row["evidence_choice_id"]] = row
        traced = []
        for claim in claims:
            choice_id = claim.get("evidence_choice_id")
            selection = choices.get(choice_id, {}) if choice_id else claim
            quote = selection.get("quote") or ""
            event = selection.get("evidence_event_id")
            source = receipts.get((selection.get("source_url"), event), "")
            start = selection.get("receipt_start")
            if start is None and quote:
                start = source.find(quote)
            if not quote or start is None or start < 0 or source[start:start + len(quote)] != quote:
                start = None
            traced.append({"claim": claim.get("claim_id"), "statement": claim.get("statement"),
                "limits": claim.get("limitations"), "choice_id": choice_id, "quote": quote,
                "source_url": selection.get("source_url"), "evidence_event_id": event, "receipt_start": start})
        proposals.append({"request": file.name, "claims": traced})
    accepted = read(trial / "summary.json")["accepted"]
    digest = None
    if accepted:
        artifact = (trial / "version-1/research.md").read_bytes()
        digest = hashlib.sha256(artifact).hexdigest()
        assert digest == read(trial / "readback.json")["artifact_ref"]["sha256"]
    return {"trial": trial.name, "accepted": accepted, "reread_sha256": digest, "proposals": proposals}


if __name__ == "__main__":
    here = Path(__file__).resolve().parent
    trace = [inspect(trial) for trial in sorted(here.glob("trial-*"))
             if trial.name.removeprefix("trial-").isdigit() and (trial / "summary.json").exists()]
    print(json.dumps(trace, ensure_ascii=False, indent=2))
