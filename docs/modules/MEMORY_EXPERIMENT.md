# Frozen training memory experiments

`evo_ma.memory.experiment` supplies controller-side helpers around the existing
`MemoryEntry` contract. It does not call a model, read an evaluator, update memory
during evaluation, or change any public agent schema. The memory package currently
requires Linux because its existing JSONL store imports `fcntl`.

First run designated training tasks with normal public observations. If learning
is enabled, call the existing `reflect(..., learn_memory=True)` once per intended
training role/task, then validate its proposal through a correctly bound
`JsonlBoundMemoryStore.add_verified`. Bind the source task, actual visible event
IDs and authorized artifact refs at the trusted controller. Do not synthesize
lessons from gold answers or held-out outcomes.

Create strict Pydantic `TrainingTaskRecord` attestations, then freeze eligible
entries before any held-out run:

```python
from evo_ma.memory.experiment import (
    TrainingTaskRecord, freeze_training_snapshot, load_frozen_snapshot,
    record_application,
)

record = TrainingTaskRecord(
    task_id=training_task.task_id,
    family_id="retry-policy",                 # controller-assigned family
    owner_agent=training_task.assigned_agent,
    scope_id=training_task.scope_id,
    evidence_event_ids=training_visible_events,
    source_artifacts=training_authorized_refs,
    split="train", source_kind="agent_reflection",
    data_classification="public_training",
)
snapshot = freeze_training_snapshot(
    new_snapshot_path, verified_training_entries,
    training_tasks=[record], heldout_families=["file-routing", "document-parsing"],
    forbidden_markers=private_marker_strings,
)
snapshot_hash = snapshot.sha256                # store in experiment manifest
snapshot = load_frozen_snapshot(new_snapshot_path, snapshot_hash)
```

The helper rejects overlapping train/held-out families (including case variants),
extra manifest fields, nontraining/nonreflection/private classifications,
unverified entries, wrong owners/scopes, unknown training tasks, invisible evidence,
unauthorized artifact versions and known evaluator/private markers. Optional
`forbidden_markers` are checked but never written to the snapshot. Arbitrary
private prose cannot be reliably identified from its words: the trusted controller
must supply honest provenance and exclude evaluator data before reflection. Family
labels likewise come from a reviewed dataset manifest, not the model.

The snapshot is canonical JSON, limited to 1 MiB, newly created without overwrite
or symbolic-link paths, fsynced and set read-only. Its SHA256 is the hash of the
actual file bytes. Loading requires the independently recorded hash and rechecks
provenance. Returned entries are copies of immutable in-memory bytes; mutating a
retrieved entry does not update the snapshot. These checks are not a replacement
for worker isolation or protection against a compromised host controller.

For each held-out task and condition, start with an independent context and use:

```python
context, retrieval = snapshot.project_context(
    task, fresh_context, family_id="document-parsing",
    query=task.goal, condition="frozen", limit=5,
)
# Use condition="none" for the paired control. Its memories list is empty.
# Pass context to the normal role worker; do not mount the snapshot/manifest there.
retrieval_record = retrieval.to_dict()

# After the normal role reply, record explicit reported usage separately.
application_record = record_application(
    retrieval, reply.resume_state.get("applied_memory_ids", []),
    evidence_event_ids=current_application_events,
    visible_event_ids=current_task_visible_events,
)
```

`snapshot.project(...)` is the lower-level equivalent, returning a
`MemoryProjection` dataclass with `memories` and `retrieval`. `MemoryRetrieval` is a
frozen dataclass with `to_dict()` for JSON logging. Projection requires a declared
held-out family and a task ID not in the training manifest. Deterministic keyword
ranking selects verified entries owned by the assigned role in the exact same
scope; scopes are never rewritten to fit a task. A legitimate shared experiment
scope may cover training and held-out work. Other roles/scopes receive no entries.
The context helper replaces existing memories instead of appending, including in
the no-memory condition. The controller must also keep prior observations, resume
state and service-side memory independent between conditions.

Retrieval records contain snapshot/task/scope/condition, a query hash and selected
memory IDs. Application records require unique IDs actually retrieved for that
task; optional current evidence IDs must be visible. They are explicitly
`model_reported`, never inferred from a textual mention, and always state
`causal_improvement_established: false`. A bad application claim should be logged
as such by the controller, not silently converted into successful usage. Neither
retrieval nor declared application proves a benefit: compare independent held-out
outcomes, call/time/cost and failures across conditions. A small pilot is not a
generalization or causal-effect estimate.

Offline verification:

```bash
python -m pytest -q tests/memory/test_experiment.py tests/memory/test_memory.py
```
