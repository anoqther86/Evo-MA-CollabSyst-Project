"""Offline checks of the new mid-test inputs, credential boundary and actual worker handoff."""
import json
from pathlib import Path
import sys

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts/local"))
sys.path.insert(0, str(REPO / "tests/agents/researcher"))

from mid_hkgai_runner import (command_for, control_artifact, deliver, packet_for, run_stage, tool_receipt)
import mid_hkgai_cases
from mid_hkgai_cases import load_cases
from evo_ma.contracts import AgentContext
from test_proposal_audit import judgment
from test_researcher_v2 import fetched, task, write
from test_researcher_v4 import CapturingModel


def test_real_worker_uses_public_packet_and_writes_critic_accepted_bytes(tmp_path, monkeypatch):
    # A credential in the host environment makes the credential-free worker abort if inherited.
    monkeypatch.setenv("EVO_LLM_API_KEY", "offline-canary")
    monkeypatch.setenv("EVO_LLM_CREDENTIAL_PROVIDER", "offline-canary")
    case = load_cases()[0]
    model = CapturingModel([write(), judgment()])
    model.model, model.fatal = "offline-only", False
    packet = {"phase": "generate", "task": task().model_dump(mode="json"),
              "context": AgentContext(observations=[fetched()]).model_dump(mode="json"), "as_of": "2026-11-21"}
    final, summary, used_packet = run_stage(packet, model, 4, tmp_path / "researcher", case)
    artifact = deliver(tmp_path, final, used_packet)
    assert artifact["accepted"] and summary["http_attempts"] == 2
    reviewed = packet_for(case, "review-generated", "2026-11-21", artifact)
    received = reviewed["context"]["observations"][0]["payload"]["data"]
    assert received["text"].encode() == Path(artifact["path"]).read_bytes()
    assert received["artifact_ref"]["sha256"] == artifact["artifact_ref"]["sha256"]


def test_each_control_uses_its_assigned_bytes_and_current_source_events(tmp_path, monkeypatch):
    def reject_external_read(*args):
        raise AssertionError("A packaged assessment tried to read the external instructor folder.")

    monkeypatch.setattr(mid_hkgai_cases, "teacher_records", reject_external_read)
    cases = load_cases()
    assert [case["id"] for case in cases] == ["s1t1", "s1t2", "s2t1", "s2t2", "s3t1", "s3t2"]
    for case in cases:
        directory = tmp_path / case["id"]
        directory.mkdir()
        artifact = control_artifact(directory, case)
        packet = packet_for(case, "review-control", "2026-11-21", artifact)
        archive = REPO / "docs/reports/mid_hkgai_v44/course-live" / case["id"]
        assert Path(artifact["path"]).read_bytes() == (archive / "control.md").read_bytes()
        for stage, prepared in (("review-control", packet), ("researcher", packet_for(case, "researcher", "2026-11-21"))):
            recorded = json.loads((archive / stage / "step-01/public/input.json").read_bytes())
            assert prepared["task"] == recorded["task"]
        assert case["teacher_goal"] in packet["task"]["goal"]
        assert case["evaluation_notes"] not in str(packet)
        assert packet["task"]["scope_id"] == "group:" + case["id"][:2]
        rows = packet["context"]["observations"]
        assert rows[0]["payload"]["data"]["text"] == case["draft"]
        assert len(rows) == 1 + len(case["sources"])
        for i, row in enumerate(rows[1:], 1):
            assert row["evidence_event_ids"] == [f'mid-{case["id"]}-source-{i}']
        result = tool_receipt({"tool_name": "files.read", "arguments": {"path": "research.md"}}, case, artifact, 1)
        assert result.payload["data"]["text"] == case["draft"]


def test_container_uses_no_network_and_only_public_bindings(monkeypatch, tmp_path):
    if sys.platform != "win32":
        return
    monkeypatch.setenv("MID_HKGAI_APPTAINER", "1")
    command = command_for(tmp_path / "public")
    assert command[command.index("--network") + 1] == "none"
    binds = [command[i + 1] for i, word in enumerate(command) if word == "--bind"]
    assert all(value.startswith("/mnt/") and value.endswith(":ro") for value in binds)
    assert len(binds) == 3 and any("/src/evo_ma:/candidate/evo_ma:ro" in b for b in binds)
