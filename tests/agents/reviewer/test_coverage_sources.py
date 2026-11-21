import hashlib

import pytest

from evo_ma.agents.evidence import source_evidence
from evo_ma.agents.local_materials import local_material_context
from evo_ma.agents.reviewer.coverage_sources import extra_coverage_sources
from evo_ma.agents.temporal_evidence import TemporalPolicy
from evo_ma.contracts import AgentContext, ArtifactRef, Observation, TaskInput, ToolResult


def packet():
    texts = ["Borrowers visit the equipment desk.", "The spare key is held in the conservatory."]
    refs = [ArtifactRef(artifact_id=f"file-{i}", version=1, media_type="text/plain",
                        sha256=hashlib.sha256(text.encode()).hexdigest()) for i, text in enumerate(texts)]
    research = TaskInput(task_id="author", run_id="round", scope_id="team", assigned_agent="researcher",
                         goal="Identify the equipment desk and the spare key location.", inputs=refs)
    context = AgentContext()
    for i, (ref, text) in enumerate(zip(refs, texts)):
        read = ToolResult(request_id=f"read-{i}", ok=True, artifact_refs=[ref],
                          data={"tool_name":"files.read", "text":text, "artifact_ref":ref.model_dump(mode="json")})
        context.observations.append(Observation(request_id=read.request_id, type="tool", status="ok",
            evidence_event_ids=[f"event-{i}"], payload=read.model_dump(mode="json")))
    context = local_material_context(research, context)
    review = research.model_copy(update={"task_id":"review", "assigned_agent":"reviewer", "inputs":[]})
    context = local_material_context(review, context)
    return review, context, refs


def test_uncited_attachment_is_available_for_a_correction_in_stable_order():
    task, ctx, _ = packet()
    policy = TemporalPolicy("2026-11-21")
    sources = source_evidence(ctx)
    bound = {"C1": next(s for s in sources if s.request_id == "read-0")}
    index = extra_coverage_sources(task, ctx, sources, bound, policy)
    assert list(index) == ["material/1"]
    assert index["material/1"].evidence_event_ids == {"event-1"}
    assert "conservatory" in index["material/1"].text
    unbound = extra_coverage_sources(task, ctx, sources, {}, policy)
    assert len(unbound) == 2
    assert extra_coverage_sources(task, ctx, sources[::-1], {}, policy) == unbound


@pytest.mark.parametrize("fault", ["wrong scope", "wrong run", "current report", "duplicate", "same event",
                                   "partial", "changed bytes"])
def test_foreign_partial_or_ambiguous_material_never_becomes_a_source(fault):
    task, ctx, refs = packet()
    op = next(ob for ob in ctx.observations if ob.request_id == "read-1")
    data = op.payload["data"]
    if fault == "wrong scope":
        task.scope_id = "other"
    elif fault == "wrong run":
        task.run_id = "other"
    elif fault == "current report":
        task.inputs = [refs[1]]
    elif fault == "duplicate":
        ctx.observations.append(op.model_copy(deep=True))
    elif fault == "same event":
        op.evidence_event_ids = ["event-0"]
    elif fault == "partial":
        data["source_partial"] = True
    else:
        data["text"] += " altered"
    extras = extra_coverage_sources(task, ctx, source_evidence(ctx), {}, TemporalPolicy("2026-11-21"))
    assert all(s.request_id != "read-1" for s in extras.values())
