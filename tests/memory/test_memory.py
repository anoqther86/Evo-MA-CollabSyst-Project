"""Bound memory provenance, persistence and explicitly opt-in reflection."""

from concurrent.futures import ThreadPoolExecutor

import pytest

from evo_ma.contracts import (
    AgentContext, AgentServices, ArtifactRef, Budget, ExperienceProposal, MemoryEntry,
    Observation, TaskInput,
)
from evo_ma.memory import JsonlBoundMemoryStore, reflect
from evo_ma.providers import MockModelClient


def proposal(lesson="Fetch original documentation before asserting a version."):
    return ExperienceProposal(trigger="Python documentation", lesson=lesson,
                              avoid="Do not treat a search snippet as fetched text.", evidence_event_ids=["event-r"])


def bound(root, *, owner="researcher", scope="group-dev", source="task-first", **options):
    return JsonlBoundMemoryStore(root, owner, scope, source_task_id=source, evidence_event_ids=["event-r"], **options)


def task(**changes):
    values = dict(run_id="memory-run", task_id="memory-task", assigned_agent="researcher", scope_id="group-dev",
                  goal="Check Python documentation.", inputs=[], acceptance=[])
    values.update(changes)
    return TaskInput(**values)


def context(**changes):
    values = {"observations": [Observation(request_id="r", type="tool", status="error", payload={"error": "body unavailable"},
                  evidence_event_ids=["event-r"])], "remaining_budget": Budget(steps_remaining=2, remaining_seconds=10.0)}
    values.update(changes)
    return AgentContext(**values)


def test_different_task_retrieves_same_owner_scope_with_provenance(tmp_path):
    artifact = ArtifactRef(artifact_id="report", version=2, sha256="a" * 64, media_type="text/markdown")
    first = bound(tmp_path, source_artifacts=[artifact]).add_verified(proposal())
    later = bound(tmp_path, source="task-later")
    memories = later.retrieve("documentation", 3)
    assert memories == [first]
    assert memories[0].source_task_id == "task-first"
    assert memories[0].source_artifacts == [artifact]
    assert memories[0].created_at
    assert later.path.stat().st_mode & 0o777 == 0o600


def test_role_and_scope_isolation_and_disabled_filtering(tmp_path):
    store = bound(tmp_path)
    original = store.add_verified(proposal())
    assert bound(tmp_path, owner="reviewer").retrieve("documentation") == []
    assert bound(tmp_path, scope="private-user").retrieve("documentation") == []
    # A corrupted/misrouted record is not visible even if copied into this file.
    foreign = original.model_copy(update={"memory_id": "foreign", "owner_agent": "reviewer"})
    disabled = original.model_copy(update={"status": "disabled"})
    store.path.write_text(disabled.model_dump_json() + "\n" + foreign.model_dump_json() + "\n")
    assert store.retrieve("documentation") == []


def test_dedupe_keeps_first_verified_provenance(tmp_path):
    first = bound(tmp_path).add_verified(proposal())
    duplicate = bound(tmp_path, source="task-second").add_verified(proposal())
    assert duplicate == first
    assert len(bound(tmp_path).path.read_text().splitlines()) == 1


def test_unverified_evidence_and_frozen_writes_rejected(tmp_path):
    bad = proposal().model_copy(update={"evidence_event_ids": ["event-invented"]})
    store = bound(tmp_path)
    with pytest.raises(PermissionError):
        store.add_verified(bad)
    entry = store.add_verified(proposal())
    frozen = bound(tmp_path, read_only=True)
    before = store.path.read_bytes()
    assert frozen.retrieve("documentation") == [entry]
    with pytest.raises(PermissionError):
        frozen.add_verified(proposal("Another lesson."))
    assert store.path.read_bytes() == before


def test_concurrent_writes_do_not_lose_entries(tmp_path):
    def write(index):
        return bound(tmp_path, source=f"task-{index}").add_verified(proposal(f"Documentation lesson {index}."))
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(write, range(12)))
    assert len({entry.memory_id for entry in results}) == 12
    assert len(bound(tmp_path).retrieve("documentation", 50)) == 12


def test_failed_atomic_replace_preserves_previous_store(tmp_path, monkeypatch):
    store = bound(tmp_path)
    entry = store.add_verified(proposal())
    def failed_replace(*args):
        raise OSError("Simulated write failure.")
    monkeypatch.setattr("evo_ma.memory.store.os.replace", failed_replace)
    with pytest.raises(OSError):
        store.add_verified(proposal("Documentation should preserve old evidence."))
    assert store.retrieve("documentation") == [entry]
    assert list(store.directory.glob(".memory-*")) == []


def test_incomplete_store_is_not_silently_overwritten(tmp_path):
    store = bound(tmp_path)
    store.add_verified(proposal())
    store.path.write_text('{"truncated":')
    with pytest.raises(ValueError, match="incomplete"):
        store.add_verified(proposal("New lesson."))
    assert store.path.read_text() == '{"truncated":'


def test_symbolic_memory_file_rejected(tmp_path):
    store = bound(tmp_path)
    store.directory.mkdir(parents=True)
    elsewhere = tmp_path / "elsewhere.jsonl"
    elsewhere.write_text("")
    store.path.symlink_to(elsewhere)
    with pytest.raises(ValueError, match="symbolic"):
        store.add_verified(proposal())
    assert elsewhere.read_text() == ""


def test_keyword_ranking_has_chinese_support_and_bounded_topk(tmp_path):
    store = bound(tmp_path)
    entry = store.add_verified(ExperienceProposal(trigger="官方文档", lesson="获取原始正文再确认版本。", evidence_event_ids=["event-r"]))
    assert store.retrieve("需要检查官方文档的正文", 1) == [entry]
    assert store.retrieve("unrelated") == []
    assert store.retrieve("", 5) == []
    with pytest.raises(ValueError):
        store.retrieve("文档", 51)


def test_reflection_is_opt_in_and_never_writes(tmp_path):
    model = MockModelClient([proposal().model_dump(mode="json")])
    services = AgentServices(model=model)
    assert reflect(task(), context(), services) is None
    assert model.calls == 0
    candidate = reflect(task(), context(), services, learn_memory=True)
    assert candidate == proposal() and model.calls == 1
    assert not list(tmp_path.iterdir())
    entry = bound(tmp_path).add_verified(candidate)
    assert entry.source_task_id == "task-first"


def test_reflection_rejects_spoofed_evidence_or_owner_fields():
    for output, exception in [(proposal().model_copy(update={"evidence_event_ids": ["invisible"]}).model_dump(mode="json"), PermissionError),
                              ({**proposal().model_dump(mode="json"), "owner_agent": "coder"}, ValueError)]:
        with pytest.raises(exception):
            reflect(task(), context(), AgentServices(model=MockModelClient([output])), learn_memory=True)


def test_reflection_context_and_budget_are_checked_before_model_call():
    client = MockModelClient([proposal().model_dump(mode="json")])
    assert reflect(task(), context(remaining_budget=Budget(steps_remaining=0)), AgentServices(model=client), learn_memory=True) is None
    assert reflect(task(), context(observations=[]), AgentServices(model=client), learn_memory=True) is None
    assert client.calls == 0
    foreign = MemoryEntry(memory_id="foreign", owner_agent="reviewer", scope_id="private", trigger="x", lesson="x",
                          source_task_id="previous", evidence_event_ids=[])
    with pytest.raises(ValueError):
        reflect(task(), context(memories=[foreign]), AgentServices(model=client), learn_memory=True)
    assert client.calls == 0
