"""Frozen training memory provenance, scope and experimental record boundaries."""

from dataclasses import FrozenInstanceError
import hashlib
import json

import pytest

from evo_ma.contracts import AgentContext, ArtifactRef, ExperienceProposal, MemoryEntry, TaskInput
from evo_ma.memory import JsonlBoundMemoryStore
from evo_ma.memory.experiment import (
    TrainingTaskRecord, freeze_training_snapshot, load_frozen_snapshot, record_application,
)

SCOPE = "group:memory-experiment"
REF = ArtifactRef(artifact_id="training-report", version=2, sha256="a" * 64, media_type="text/markdown")


def training(**changes):
    fields = dict(task_id="train-review", family_id="retry-policy", owner_agent="reviewer", scope_id=SCOPE,
        evidence_event_ids=["train-read", "train-source"], source_artifacts=[REF], split="train",
        source_kind="agent_reflection", data_classification="public_training")
    return TrainingTaskRecord(**(fields | changes))


def memory(**changes):
    fields = dict(memory_id="memory-one", owner_agent="reviewer", scope_id=SCOPE, trigger="document source",
        lesson="Compare exact document statements with source scope and exceptions.", avoid="Do not invent quotations.",
        source_task_id="train-review", evidence_event_ids=["train-read", "train-source"], source_artifacts=[REF])
    return MemoryEntry(**(fields | changes))


def task(**changes):
    return TaskInput(**(dict(run_id="heldout-run", task_id="heldout-review", assigned_agent="reviewer", scope_id=SCOPE,
                           goal="Check document source evidence.") | changes))


def freeze(tmp_path, entries=None, sources=None, **options):
    return freeze_training_snapshot(tmp_path / "snapshot.json", entries if entries is not None else [memory()],
        training_tasks=sources if sources is not None else [training()], heldout_families=["document-parsing"], **options)


def project(snapshot, bound=None, **changes):
    return snapshot.project(bound or task(), **(dict(family_id="document-parsing", query="document source") | changes))


def test_actual_bound_store_reflection_entry_can_be_frozen_and_retrieved(tmp_path):
    store = JsonlBoundMemoryStore(tmp_path / "store", "reviewer", SCOPE, source_task_id="train-review",
        evidence_event_ids=["train-read", "train-source"], source_artifacts=[REF])
    entry = store.add_verified(ExperienceProposal(trigger="document source", lesson="Verify exact quotations.",
                                               evidence_event_ids=["train-read", "train-source"]))
    snapshot = freeze(tmp_path, entries=[entry])
    content = (tmp_path / "snapshot.json").read_bytes()
    assert snapshot.sha256 == hashlib.sha256(content).hexdigest()
    assert (tmp_path / "snapshot.json").stat().st_mode & 0o777 == 0o400
    loaded = load_frozen_snapshot(tmp_path / "snapshot.json", snapshot.sha256)
    projection = project(loaded)
    assert projection.memories == [entry]
    assert projection.retrieval.retrieved_memory_ids == (entry.memory_id,)
    assert projection.retrieval.to_dict()["retrieved_memory_ids"] == [entry.memory_id]


@pytest.mark.parametrize("field,value", [("split", "heldout"), ("source_kind", "evaluator"),
    ("data_classification", "private"), ("expected_verdict", "pass")])
def test_training_manifest_rejects_nontraining_or_private_fields(field, value):
    with pytest.raises(ValueError):
        training(**{field: value})


@pytest.mark.parametrize("family", ["document-parsing", "DOCUMENT-PARSING"])
def test_family_overlap_rejected_even_if_source_has_no_included_memory(tmp_path, family):
    with pytest.raises(ValueError, match="disjoint"):
        freeze(tmp_path, entries=[], sources=[training(family_id=family)])
    assert not (tmp_path / "snapshot.json").exists()


@pytest.mark.parametrize("changes", [
    {"source_task_id": "heldout-review"}, {"status": "disabled"}, {"owner_agent": "researcher"},
    {"scope_id": "other-scope"}, {"evidence_event_ids": []}, {"evidence_event_ids": ["invented"]},
    {"source_artifacts": [REF.model_copy(update={"version": 3})]},
])
def test_only_attested_verified_provenance_is_frozen(tmp_path, changes):
    with pytest.raises(PermissionError):
        freeze(tmp_path, entries=[memory(**changes)])


@pytest.mark.parametrize("lesson", ["privacy_canary=secret", "expected_verdict=pass", "load private/checks.json",
                                    "load private\\checks.json", "Use hidden_answer when stuck."])
def test_private_payload_markers_are_rejected(tmp_path, lesson):
    with pytest.raises(PermissionError, match="private"):
        freeze(tmp_path, entries=[memory(lesson=lesson)])


def test_controller_can_deny_exact_private_markers_without_saving_them(tmp_path):
    with pytest.raises(PermissionError):
        freeze(tmp_path, entries=[memory(lesson="Secret marker 7ga2 appears.")], forbidden_markers=["7ga2"])
    assert not (tmp_path / "snapshot.json").exists()


def test_existing_snapshot_never_overwritten_and_tampering_detected(tmp_path):
    snapshot = freeze(tmp_path)
    with pytest.raises(FileExistsError):
        freeze(tmp_path)
    path = tmp_path / "snapshot.json"
    path.chmod(0o600)
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(ValueError, match="hash"):
        load_frozen_snapshot(path, snapshot.sha256)
    assert project(snapshot).memories == [memory()]  # In-memory bytes stay frozen.


def test_wrong_hash_and_matching_hash_of_invalid_provenance_rejected(tmp_path):
    freeze(tmp_path)
    path = tmp_path / "snapshot.json"
    with pytest.raises(ValueError, match="hash"):
        load_frozen_snapshot(path, "0" * 64)
    data = json.loads(path.read_text())
    data["entries"][0]["source_task_id"] = "heldout-review"
    path.chmod(0o600)
    path.write_text(json.dumps(data))
    with pytest.raises(PermissionError):
        load_frozen_snapshot(path, hashlib.sha256(path.read_bytes()).hexdigest())


def test_snapshot_symlink_and_symlink_parent_rejected(tmp_path):
    target = tmp_path / "target"
    target.mkdir()
    link = tmp_path / "alias"
    link.symlink_to(target, target_is_directory=True)
    with pytest.raises(ValueError, match="symbolic"):
        freeze(link)
    snapshot = freeze(target)
    (tmp_path / "snapshot-link").symlink_to(target / "snapshot.json")
    with pytest.raises(ValueError, match="symbolic"):
        load_frozen_snapshot(tmp_path / "snapshot-link", snapshot.sha256)


def test_projection_never_rewrites_scope_or_role_and_none_condition_is_empty(tmp_path):
    snapshot = freeze(tmp_path)
    assert project(snapshot, task(scope_id="private-other")).memories == []
    assert project(snapshot, task(assigned_agent="researcher")).memories == []
    assert project(snapshot, condition="none").memories == []
    assert project(snapshot, query="unrelated").memories == []
    assert project(snapshot, query="").memories == []
    assert project(snapshot, limit=0).memories == []
    assert project(snapshot).memories[0].scope_id == SCOPE


def test_returned_memory_mutation_cannot_change_frozen_snapshot(tmp_path):
    snapshot = freeze(tmp_path)
    first = project(snapshot)
    first.memories[0].lesson = "Changed locally."
    first.memories.clear()
    assert project(snapshot).memories == [memory()]
    with pytest.raises(FrozenInstanceError):
        snapshot._content = b"changed"


@pytest.mark.parametrize("changes", [{"family_id": "retry-policy"}, {"family_id": "undeclared"},
                                       {"limit": True}, {"limit": 51}, {"condition": "learn"}])
def test_projection_rejects_undeclared_training_and_invalid_options(tmp_path, changes):
    with pytest.raises((ValueError, PermissionError)):
        project(freeze(tmp_path), **changes)


def test_training_task_cannot_masquerade_as_heldout_task(tmp_path):
    with pytest.raises(PermissionError):
        project(freeze(tmp_path), task(task_id="train-review"))


def test_context_projection_replaces_old_memory_and_preserves_other_context(tmp_path):
    snapshot = freeze(tmp_path)
    context = AgentContext(memories=[memory()], resume_state={"progress": "ready"})
    projected, retrieval = snapshot.project_context(task(), context, family_id="document-parsing",
                                                  query="document source", condition="none")
    assert projected.memories == [] and context.memories == [memory()]
    assert projected.resume_state == context.resume_state and retrieval.condition == "none"


def test_retrieval_and_application_are_distinct_noncausal_records(tmp_path):
    projection = project(freeze(tmp_path))
    record = record_application(projection.retrieval, ["memory-one"], evidence_event_ids=["new-read"],
                                visible_event_ids=["new-read"])
    assert "applied_memory_ids" not in projection.retrieval.to_dict()
    assert record["application_kind"] == "model_reported"
    assert record["causal_improvement_established"] is False
    assert record_application(projection.retrieval, [])["applied_memory_ids"] == []


def test_application_rejects_unretrieved_duplicate_and_invisible_evidence(tmp_path):
    retrieval = project(freeze(tmp_path)).retrieval
    for ids in (["unknown"], ["memory-one", "memory-one"]):
        with pytest.raises(PermissionError):
            record_application(retrieval, ids)
    with pytest.raises(PermissionError):
        record_application(retrieval, ["memory-one"], evidence_event_ids=["train-read"], visible_event_ids=["new-read"])


def test_none_condition_cannot_record_application(tmp_path):
    retrieval = project(freeze(tmp_path), condition="none").retrieval
    with pytest.raises(PermissionError):
        record_application(retrieval, ["memory-one"])
    assert record_application(retrieval, [])["condition"] == "none"
