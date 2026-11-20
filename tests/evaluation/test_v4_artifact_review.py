"""Actual artifact binding and no expectation leakage through the review runner."""
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts/local"))
import review_role_b_v4_artifact as audit


def test_review_uses_exact_export_and_real_receipt_not_host_expectation(tmp_path, monkeypatch):
    campaign = audit.campaign
    monkeypatch.setattr(campaign, "ROOT", tmp_path)
    monkeypatch.setattr(campaign, "LEDGER", tmp_path / "ledger.json")
    monkeypatch.setattr(campaign, "frozen_state", lambda: {"fixed": True})
    campaign.old.write_json(campaign.LEDGER, {"calls": []})
    source = tmp_path / "source"
    source.mkdir()
    text = "# Exact exported report\n\nSource: https://example.org/reference\n"
    ref = {"artifact_id": "actual-export", "version": 7, "sha256": campaign.old.digest(text.encode()), "media_type": "text/markdown"}
    campaign.old.write_json(source / "outcome.json", {"terminal_status": "DONE", "artifact_text": text, "artifact_ref": ref})
    campaign.old.write_json(source / "step-01-case.json", {"task": {"goal": "Explain the actual source.", "acceptance": ["Keep the source version explicit."]}})
    receipt = campaign.old.receipt("actual-fetch", {"tool_name": "search.fetch", "source_id": "actual-id",
        "url": "https://example.org/reference", "text": "Actual fetched body", "truncated": False,
        "source_origin": "public_web_fetch", "retrieved_at": "2026-11-15T00:00:00Z", "sha256": "a" * 64})
    campaign.old.write_json(source / "step-02-tool.json", receipt)
    seen = []
    def worker(path, **kwargs):
        value = json.loads(path.read_text())
        assert value["task"]["inputs"] == [ref]
        assert "Keep the source version explicit." in value["task"]["acceptance"]
        assert value["context"]["observations"][0]["payload"] == receipt
        assert value["context"]["observations"][0]["evidence_event_ids"] == ["event-2"]
        assert "host_only_expected" not in path.read_text()
        assert "expected_verdict" not in path.read_text()
        seen.append(value)
        reply = {"task_id": value["task"]["task_id"], "kind": "submit", "resume_state": {},
            "payload": {"result_type": "review", "verdict": "pass", "reviewed_artifacts": [ref], "issues": []}}
        return {"ok": True, "stdout": json.dumps({"ok": True, "reply": reply, "usage": {"calls": 0}})}
    monkeypatch.setattr(audit, "execute", worker)
    assert audit.main(["--research-run", str(source), "--expected", "pass", "--output", str(tmp_path / "review")]) == 0
    result = campaign.old.read_json(tmp_path / "review/result.json")
    assert len(seen) == 1 and result["independent"]["success"]
    assert result["reviewed_sha256"] == ref["sha256"]
    broken = campaign.old.read_json(source / "outcome.json")
    broken["artifact_text"] += "tampered"
    campaign.old.write_json(source / "outcome.json", broken)
    with pytest.raises(ValueError, match="matching hash"):
        audit.main(["--research-run", str(source), "--expected", "pass", "--output", str(tmp_path / "rejected")])
    assert len(seen) == 1
