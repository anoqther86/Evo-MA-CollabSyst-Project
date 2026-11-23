import pytest

from evo_ma.contracts import AgentContext, AgentServices, ModelResult, TaskInput
from evo_ma.integration.gateway import PhaseToolGateway
from evo_ma.integration.supplied import pinned_read
from evo_ma.integration.team import TeamReviewer
from evo_ma.providers import MockModelClient


INTRO = "Each issue of the archive notice describes access and handling arrangements for visiting readers. " * 6
ORIGINAL = INTRO + "A paper pickup receipt is required."
CURRENT = INTRO + "Use the blue accession sticker at pickup."
RATIONALE = ("The verified register and the revised handout agree on the handover process. " * 9
             + "The optional translation remains unavailable.")


def assess(tmp_path, replies):
    gateway = PhaseToolGateway(tmp_path)
    task = TaskInput(run_id="intake", task_id="revision-check", scope_id="group:archive",
                     assigned_agent="reviewer", goal="Compare the requested edits only. Check the new pickup instruction.")
    documents = [("register.md", "Use the blue accession sticker."), ("handout.md", ORIGINAL), ("handout.md", CURRENT)]
    refs = [gateway.supplied_file(task.run_id, task.scope_id, name, body, "material") for name, body in documents]
    task = TaskInput.model_validate({**task.model_dump(), "inputs":refs})
    context = AgentContext(scenario={"revision_targets":[refs[-1]], "revision_baselines":[refs[1]],
        "input_filenames":{ref["artifact_id"]:name for ref,(name,_) in zip(refs,documents)}},
        observations=[pinned_read(gateway,task,ref) for ref in refs])
    model = MockModelClient(replies)
    result = TeamReviewer(source_mode="local_only").step(task, context, AgentServices(model=model,tool_catalog=["files.read"]))
    return result, model.calls, refs[-1]


def decisions(verdict, excerpt, reason):
    return {"ref1":{"verdict":"reference","excerpt":"","reason":"Instruction for this change."},
            "ref2":{"verdict":"reference","excerpt":"","reason":"Earlier handout."},
            "ref3":{"verdict":verdict,"excerpt":excerpt,"reason":reason}}


def test_bounded_long_review_preserves_reservation_and_current_version(tmp_path):
    result, calls, current = assess(tmp_path, [decisions("pass_with_notes", CURRENT, RATIONALE)])
    assert result.kind == "submit" and calls == 1 and result.payload.artifact_refs[0].model_dump() == current
    row = result.resume_state["file_verdicts"]["ref3"]
    assert row["verdict"] == "pass" and row["reservation"] == RATIONALE and row["reason"] == RATIONALE
    assert row["excerpt"] in CURRENT and len(row["excerpt"]) <= 300
    assert "optional translation" in result.payload.summary


def test_contradictory_pass_after_long_prose_keeps_decisive_correction(tmp_path):
    reason = RATIONALE + " Approval is withheld. Changes are required. Add the blue accession sticker location."
    result, calls, _ = assess(tmp_path, [decisions("pass", CURRENT, reason)])
    row = result.resume_state["file_verdicts"]["ref3"]
    assert calls == 1 and row["verdict"] == "changes_requested" and row["reason"] == reason
    assert "blue accession sticker" in row["excerpt"]


@pytest.mark.parametrize("invented", [ORIGINAL, CURRENT + " The curator has cancelled the change."])
def test_valid_prefix_or_old_version_cannot_certify_a_long_quote(tmp_path, invented):
    votes = decisions("pass", invented, "The new instruction is clear.")
    result, calls, _ = assess(tmp_path, [votes,votes])
    assert calls == 2 and result.kind == "fail" and "ref3.excerpt" in result.payload.message
    assert "file_verdicts" not in result.resume_state


def test_length_repair_cannot_flip_a_veto_or_replace_its_reason(tmp_path):
    reason = "Change the accession sticker color to match the register."
    broken = decisions("changes_requested", ORIGINAL, reason)
    result, calls, _ = assess(tmp_path, [broken, decisions("pass", "blue accession sticker", "All clear.")])
    assert calls == 2 and result.kind == "fail" and "changed ref3.verdict" in result.payload.message
    result, calls, _ = assess(tmp_path, [broken, decisions("changes_requested", "blue accession sticker", "Correction.")])
    assert calls == 2 and result.kind == "submit" and result.resume_state["file_verdicts"]["ref3"]["reason"] == reason


def test_provider_token_limit_retries_once_and_never_approves_incomplete_output(tmp_path):
    clipped = ModelResult(ok=False, error={"code":"BUDGET_EXCEEDED","message":ModelResult.OUTPUT_LIMIT_MESSAGE,
                                           "recoverable":True})
    result, calls, _ = assess(tmp_path, [clipped, decisions("pass", "blue accession sticker", "No changes are required.")])
    assert calls == 2 and result.kind == "submit" and result.resume_state["file_verdicts"]["ref3"]["verdict"] == "pass"
    result, calls, _ = assess(tmp_path, [clipped, clipped])
    assert calls == 2 and result.kind == "fail" and not result.resume_state.get("file_verdicts")
