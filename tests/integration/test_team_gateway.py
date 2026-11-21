"""Evidence at the boundary between FENG's controller and the teammates' modules."""

import hashlib

import pytest

from evo_ma.agents.coder import CoderAgent
from evo_ma.agents.researcher import ResearcherAgentV4
from evo_ma.agents.reviewer import ReviewerAgentV4
from evo_ma.contracts import (
    AgentContext, BoundToolRequest, ExperienceProposal, Message, Observation, RoleExecutionRequest, TaskInput,
)
from evo_ma.integration.coordinator import ModelCoordinator, ModelPersona
from evo_ma.integration.gateway import PhaseToolGateway
from evo_ma.integration.team import TeamBackend, build_team_registry
from evo_ma.providers import MockModelClient


def task(role="coder", *, run="round1", scope="group:equipment", refs=()):
    return TaskInput(schema_version="1", run_id=run, task_id="task-" + role, assigned_agent=role,
                     scope_id=scope, goal="Prepare the team's equipment records.", inputs=list(refs))


def call(gateway, task_input, tool, args):
    return gateway.execute(BoundToolRequest(request_id="request", run_id=task_input.run_id,
        task_id=task_input.task_id, caller=task_input.assigned_agent, scope_id=task_input.scope_id,
        tool_name=tool, arguments=args))


def test_single_file_export_recovers_the_same_scoped_version(tmp_path):
    gateway = PhaseToolGateway(tmp_path)
    author = task()
    gateway.bind_task(author)
    name = "draft.md"
    assert call(gateway, author, "files.write", {"path": name, "content": "Draft"}).ok
    single = call(gateway, author, "artifacts.export", {"path": name, "media_type": "text/html"})
    canonical = call(gateway, author, "artifacts.export", {"paths": [name]})
    assert single.ok and canonical.ok
    assert single.data == canonical.data and single.artifact_refs == canonical.artifact_refs
    assert single.artifact_refs[0].media_type == "text/markdown"
    reviewer = task("reviewer")
    gateway.bind_task(reviewer)
    assert call(gateway, reviewer, "artifacts.export", {"path": name}).error.code == "PERMISSION_DENIED"
    assert not call(gateway, author, "artifacts.export", {"path": "../draft.md"}).ok
    malformed = call(gateway, author, "artifacts.export", {"paths": [name, {}]})
    assert not malformed.ok and malformed.error.recoverable and '"paths"' in malformed.error.message


def test_artifact_versions_survive_new_process_and_require_assignment(tmp_path):
    gateway = PhaseToolGateway(tmp_path)
    producer = task()
    gateway.bind_task(producer)
    name = "room/设备.txt"
    old, new = "借出\r\nreturned\n", "returned\n"
    first_write = call(gateway, producer, "files.write", {"path": name, "content": old, "mode": "create"})
    assert first_write.ok
    first = call(gateway, producer, "artifacts.export", {"paths": [name]}).artifact_refs[0]
    assert first.sha256 == hashlib.sha256(old.encode()).hexdigest()
    assert call(gateway, producer, "files.write", {"path": name, "content": new, "mode": "update",
        "expected_hash": first.sha256}).ok
    second_receipt = call(gateway, producer, "artifacts.export", {"paths": [name]})
    second = second_receipt.artifact_refs[0]
    assert second.artifact_id == first.artifact_id and second.version == first.version + 1
    assert second_receipt.data["file_sha256"][name] == second.sha256 != first.sha256

    gateway = PhaseToolGateway(tmp_path)
    consumer = task("reviewer", run="round2", refs=[first])
    gateway.bind_task(consumer)
    read = call(gateway, consumer, "files.read", {"artifact_ref": first.model_dump()})
    assert read.ok and read.data["text"] == old and read.data["sha256"] == first.sha256
    imported = call(gateway, consumer, "artifacts.import", {"ref": first.model_dump()})
    assert imported.ok and call(gateway, consumer, "files.read", {"path": imported.data["paths"][0]}).data["text"] == old
    assert call(gateway, consumer, "files.read", {"artifact_ref": second.model_dump()}).error.code == "PERMISSION_DENIED"
    assert call(gateway, consumer, "files.write", {"path": name, "content": "changed"}).error.code == "PERMISSION_DENIED"
    outsider = task("reviewer", run="round2", scope="group:newsroom", refs=[first])
    gateway.bind_task(outsider)
    assert call(gateway, outsider, "files.read", {"artifact_ref": first.model_dump()}).error.code == "PERMISSION_DENIED"
    gateway.authorize_scope(first, producer.scope_id, outsider.scope_id)
    assert call(gateway, outsider, "files.read", {"artifact_ref": first.model_dump()}).ok


def test_gateway_denies_code_and_unassigned_input_without_executing(tmp_path):
    gateway = PhaseToolGateway(tmp_path)
    t = task()
    gateway.bind_task(t)
    assert call(gateway, t, "code.test", {}).error.code == "SANDBOX_UNAVAILABLE"
    assert call(gateway, t, "files.write", {"path": ".env", "content": "data"}).ok is False
    assert call(gateway, t, "files.write", {"path": "../outside", "content": "data"}).ok is False
    assert not (tmp_path / "outside").exists()


def test_coder_can_stage_an_exact_baseline_by_its_original_filename(tmp_path):
    gateway = PhaseToolGateway(tmp_path)
    raw = "# 测试\r\nprint('unchanged')\n"
    name = "src/sample.py"
    ref = gateway.supplied_file("round1", "group:equipment", name, raw, "baseline")
    t = task(refs=[ref])
    gateway.bind_task(t)
    args = {"artifact_ref": ref, "destination": "."}
    for _ in range(2):
        receipt = call(gateway, t, "artifacts.import", args)
        assert receipt.ok and receipt.data["paths"] == [name]
    exported = call(gateway, t, "artifacts.export", {"paths": [name]}).artifact_refs[0]
    assert exported.sha256 == ref["sha256"] == hashlib.sha256(raw.encode()).hexdigest()
    assert call(gateway, t, "files.write", {"path": name, "content": "revision", "mode": "update",
                                            "expected_hash": exported.sha256}).ok
    assert call(gateway, t, "artifacts.import", args).error.code == "VERSION_CONFLICT"
    assert call(gateway, t, "files.read", {"path": name}).data["text"] == "revision"
    workspace = next((gateway.root / "workspaces").iterdir())
    sentinel = tmp_path / "sentinel"
    sentinel.write_bytes(b"untouched")
    (workspace / name).unlink()
    (workspace / name).symlink_to(sentinel)
    assert call(gateway, t, "artifacts.import", args).error.code == "PERMISSION_DENIED"
    assert sentinel.read_bytes() == b"untouched"
    for bad in ("./", ".internal", "manifest.json", "../escape"):
        assert not call(gateway, t, "artifacts.import", {**args, "destination": bad}).ok
    reviewer = task("reviewer", refs=[ref])
    gateway.bind_task(reviewer)
    assert not call(gateway, reviewer, "artifacts.import", args).ok
    assert call(gateway, reviewer, "artifacts.import", {"artifact_ref": ref}).ok


def test_memory_retrieval_after_restart_is_bound_to_role_and_group(tmp_path):
    gateway = PhaseToolGateway(tmp_path)
    mem = gateway.memory_for("coordinator", "group:equipment", task_id="one",
                             evidence_event_ids=["event-1"], read_only=False)
    proposal = ExperienceProposal(trigger="equipment booking", lesson="Preserve cancelled rows.",
                                  evidence_event_ids=["event-1"])
    mem.add_verified(proposal)
    restarted = PhaseToolGateway(tmp_path)
    assert len(restarted.memory_for("coordinator", "group:equipment").retrieve("equipment")) == 1
    assert not restarted.memory_for("coder", "group:equipment").retrieve("equipment")
    assert not restarted.memory_for("coordinator", "group:elsewhere").retrieve("equipment")


def test_real_teammate_workers_consume_the_bound_model_in_mock_transport(tmp_path):
    registry = build_team_registry(ModelCoordinator(), ModelPersona())
    assert isinstance(registry.resolve("researcher"), ResearcherAgentV4)
    assert isinstance(registry.resolve("reviewer"), ReviewerAgentV4)
    assert isinstance(registry.resolve("coder"), CoderAgent)
    class Recorder(MockModelClient):
        def __init__(self, replies):
            super().__init__(replies)
            self.prompts = []
        def generate_json(self, messages, schema, budget):
            self.prompts.append(messages)
            return super().generate_json(messages, schema, budget)
    for slot in ("researcher", "reviewer", "coder"):
        t = task(slot)
        if slot == "reviewer":
            t.task_kind = "review"
        work = slot == "coder"
        response = ({"task_id": t.task_id, "kind": "tool", "payload":{"tool_name":"files.write", "arguments":{
            "path":"output.md","content":"a handoff","mode":"create"}}} if work else
            {"task_id": t.task_id, "kind":"accept", "payload":{}})
        model = Recorder([response])
        backend = TeamBackend(registry, model, PhaseToolGateway(tmp_path), mode="mock")
        actor_id = "member_" + slot
        ctx = AgentContext(phase="work" if work else "offer", scenario={"actor_id":actor_id,"actors":[
            {"slot":slot,"actor_id":actor_id,"instructions":"Examine the equipment evidence."}]})
        if work:
            ctx.messages = [Message(message_id="m",scope_id=t.scope_id,sender="human", content="Use HK local time.")]
        result = backend.run_role(RoleExecutionRequest(execution_id="step",step_seq=1,revision=0,task=t,context=ctx))
        assert result.ok and result.reply.kind == response["kind"], result
        assert model.calls == result.usage.calls == 1
        assert actor_id in model.prompts[0][0]["content"]
        if work:
            assert model.prompts[0][1]["content"]["group_messages"][0]["content"] == "Use HK local time."
            assert "code.test" not in model.prompts[0][1]["content"]["tool_argument_contracts"]
            assert "data-only" in model.prompts[0][0]["content"]


def test_materials_only_registry_keeps_the_audited_author_and_formal_review():
    registry = build_team_registry(ModelCoordinator(), ModelPersona(), source_mode="local_only")
    author, reviewer = registry.resolve("researcher"), registry.resolve("reviewer")
    assert author.source_mode == reviewer.source_mode == "local_only"
    assert author.proposal_audit and reviewer.quote_preflight
    web_registry = build_team_registry(ModelCoordinator(), ModelPersona())
    assert web_registry.resolve("researcher").source_mode == "web"


def test_specialist_judgment_prompt_stays_separate_from_the_actor_and_is_metered():
    from evo_ma.contracts import Budget
    from evo_ma.integration.team import _BoundModel

    class Capture(MockModelClient):
        def generate_json(self, messages, schema, budget):
            self.messages = messages
            return super().generate_json(messages, schema, budget)

    source = Capture([{"verdict": "pass"}])
    request = RoleExecutionRequest(execution_id="critic", step_seq=1, revision=0,
                                   task=task("researcher"), context=AgentContext(phase="work"))
    model = _BoundModel(source, request, ["files.write"])
    messages = [{"role": "system", "content": "Judge the report against its supplied excerpts."}]
    result = model.generate_json(messages, {"title": "IndependentReportCheck"}, Budget())
    assert result.ok and model.usage.calls == 1 and source.messages == messages


def test_sandbox_injection_requires_verified_backend_and_exact_snapshot(tmp_path):
    from evo_ma.contracts import ToolResult
    from evo_ma.sandbox import LocalSandboxBackend

    class ReceiptFixture:
        isolation_verified = True
        verification_id = "test-snapshot-stub"
        def run_snapshot(self, request, files):
            assert dict(files) == {"sample.py": b"# fixed fixture"}
            return ToolResult(request_id=request.request_id, ok=True,
                              data={"exit_code": 0, "passed": True, "tests_run": 1})

    local = PhaseToolGateway(tmp_path, code_runner=LocalSandboxBackend(tmp_path / "local"))
    assert "code.test" not in local.catalog("coder")
    gateway = PhaseToolGateway(tmp_path, code_runner=ReceiptFixture())
    writer = task()
    gateway.bind_task(writer)
    assert call(gateway, writer, "files.write", {"path": "sample.py", "content": "# fixed fixture"}).ok
    ref = call(gateway, writer,"artifacts.export",{"paths":["sample.py"]}).artifact_refs[0]
    qa = task("reviewer", refs=[ref]); gateway.bind_task(qa)
    observed = call(gateway, qa, "code.test", {"artifact_ref": ref.model_dump(), "suite":"public"})
    assert observed.ok and observed.data["source_sha256"] == ref.sha256
    assert observed.data["sandbox_verification_id"] == "test-snapshot-stub"
    rejected = call(gateway, qa, "code.test", {"artifact_ref":ref.model_copy(update={"sha256":"0"*64}).model_dump()})
    assert rejected.error.code == "PERMISSION_DENIED"
    assert call(gateway, qa, "code.run", {"entry":"sample.py","artifact_ref":ref.model_dump()}).error.code == "PERMISSION_DENIED"


def test_only_completed_snapshot_assertions_reach_the_gateway_receipt(tmp_path):
    from evo_ma.contracts import ErrorInfo, ToolResult

    suite = "review/test_stock.py"
    row = {"test": suite + "::Stock.test_count", "assertion": "1 != 2", "check": "self.assertEqual(count(), 2)"}
    data = {"passed": False, "exit_code": 1, "tests_run": 3, "suite_hashes": {suite: "a"*64},
            "assertion_failures": [row]}

    class Runner:
        isolation_verified = True
        verification_id = "test-verified-snapshot"
        def run_snapshot(self, request, files):
            return self.receipt

    runner = Runner()
    gateway = PhaseToolGateway(tmp_path, code_runner=runner)
    ref = gateway.supplied_file("round1", "group:equipment", "stock.py", "count = 1", "candidate")
    qa = task("reviewer", refs=[ref])
    gateway.bind_task(qa)
    def observed(**kwargs):
        runner.receipt = ToolResult(request_id="request", **kwargs)
        return call(gateway, qa, "code.test", {"artifact_ref":ref}).data.get("assertion_failures")

    assert observed(ok=True, data=data) == [row]
    assert observed(ok=False, data=data, error=ErrorInfo(code="TIMEOUT", message="deadline")) is None
    assert observed(ok=True, data=data, truncated=True) is None
    for updates in ({"suite_hashes": {}}, {"tests_run": 0}, {"passed": True}, {"assertion_failures":[{"test": "text"}]}):
        assert observed(ok=True, data={**data, **updates}) is None


def test_child_delivery_grants_only_its_successfully_returned_version(tmp_path):
    gateway = PhaseToolGateway(tmp_path)
    author, parent = task(), task("coordinator")
    gateway.bind_task(author)
    for name in ["shared.txt", "draft.txt"]:
        assert call(gateway, author, "files.write", {"path": name, "content": name}).ok
    refs = call(gateway, author, "artifacts.export", {"paths": ["shared.txt", "draft.txt"]}).artifact_refs
    payload = {"task_id": author.task_id, "status": "DONE", "artifact_refs": [refs[0].model_dump()]}
    delivered = Observation(type="child", status="success", request_id="child-slot", payload=payload)
    gateway.bind_task(parent, context=AgentContext(observations=[delivered]))
    assert call(gateway, parent, "files.read", {"artifact_ref": refs[0].model_dump()}).data["text"] == "shared.txt"
    assert call(gateway, parent, "files.read", {"artifact_ref": refs[1].model_dump()}).error.code == "PERMISSION_DENIED"
    for miss in [delivered.model_copy(update={"status":"error"}), delivered.model_copy(update={"type":"human"})]:
        gateway.bind_task(parent, context=AgentContext(observations=[miss]))
        assert call(gateway, parent, "files.read", {"artifact_ref": refs[0].model_dump()}).error.code == "PERMISSION_DENIED"


def test_coder_cannot_submit_executable_versions_without_their_positive_test_receipt(tmp_path):
    gateway = PhaseToolGateway(tmp_path)
    author = task()
    gateway.bind_task(author)
    assert call(gateway, author, "files.write", {"path":"main.py", "content":"# fixture"}).ok
    ref = call(gateway, author, "artifacts.export", {"paths":["main.py"]}).artifact_refs[0].model_dump()
    submit = {"kind":"submit", "payload":{"result_type":"answer", "summary":"Delivered",
              "artifact_refs":[ref], "evidence_event_ids":["test-event"]}}
    model = MockModelClient([submit, submit, submit])
    backend = TeamBackend(build_team_registry(ModelCoordinator(), ModelPersona()), model, gateway, mode="mock")
    def run(observations):
        return backend.run_role(RoleExecutionRequest(execution_id="step", step_seq=1, revision=0,
                                task=author, context=AgentContext(phase="work", observations=observations)))
    assert "code.test" in run([]).error.message
    data = {"tool_name":"code.test", "passed":True, "tests_run":1, "exit_code":0,
            "sandbox_verification_id":"test-stub", "artifact_refs":[{**ref, "version":ref["version"] + 1}]}
    def observed(data):
        return Observation(type="tool", status="success", request_id="test-r", evidence_event_ids=["test-event"],
            payload={"ok":True, "request_id":"test-r", "data":data})
    assert "code.test" in run([observed(data)]).error.message
    assert run([observed({**data, "artifact_refs":[ref]})]).reply.kind == "submit"


def test_contract_diagnostic_excludes_model_payload_values_and_arbitrary_field_names(tmp_path):
    author = task()
    model = MockModelClient([{"kind":"tool","payload":{"secret-field":"private-model-content"}}])
    backend = TeamBackend(build_team_registry(ModelCoordinator(), ModelPersona()), model,
                          PhaseToolGateway(tmp_path), mode="mock")
    outcome = backend.run_role(RoleExecutionRequest(execution_id="step",step_seq=1,revision=0,
                               task=author,context=AgentContext(phase="work")))
    assert outcome.error.code == "INVALID_REPLY"
    assert "tool_name" in outcome.error.message
    assert "secret-field" not in outcome.error.message and "private-model-content" not in outcome.error.message


def test_short_read_ids_resolve_only_one_assigned_version_and_never_authorize_writes(tmp_path):
    gateway = PhaseToolGateway(tmp_path)
    author = task()
    gateway.bind_task(author)
    name = "sequence.md"
    assert call(gateway, author, "files.write", {"path": name, "content": "first"}).ok
    first = call(gateway, author, "artifacts.export", {"paths": [name]}).artifact_refs[0]
    assert call(gateway, author, "files.write", {"path": name, "content": "second", "mode": "update",
                                                "expected_hash": first.sha256}).ok
    second = call(gateway, author, "artifacts.export", {"paths": [name]}).artifact_refs[0]
    reader = task("coder", run="following", refs=[first])
    gateway.bind_task(reader)
    assert call(gateway, reader, "files.read", {"artifact_ref": first.artifact_id}).data["text"] == "first"
    assert not call(gateway, reader, "artifacts.import", {"artifact_ref": first.artifact_id}).ok
    assert call(gateway, reader, "files.read", {"artifact_ref": "not-assigned"}).error.code == "PERMISSION_DENIED"
    reader = task("coder", run="following", refs=[first, second])
    gateway.bind_task(reader)
    ambiguous = call(gateway, reader, "files.read", {"artifact_ref": second.artifact_id})
    assert not ambiguous.ok and ambiguous.error.code == "VERSION_CONFLICT" and ambiguous.error.recoverable
    assert call(gateway, reader, "files.read", {"artifact_ref": second.model_dump()}).data["text"] == "second"


def test_literal_changes_use_assigned_base_and_exact_workspace_version(tmp_path):
    gateway = PhaseToolGateway(tmp_path)
    author = task()
    gateway.bind_task(author)
    name = "release.txt"
    initial = "heading\r\nmode=alpha\r\nfooter\r\n"
    assert call(gateway, author, "files.write", {"path": name, "content": initial}).ok
    base = call(gateway, author, "artifacts.export", {"paths": [name]}).artifact_refs[0]
    editor = task("coder", run="edits", refs=[base])
    gateway.bind_task(editor)
    create = {"base_ref": base.model_dump(), "path": name, "edit": {"old": "alpha", "new": "beta"}}
    first = call(gateway, editor, "files.write", create)
    assert first.ok and not call(gateway, editor, "files.write", create).ok
    bad_hash = {"path": name, "mode": "update", "expected_hash": base.sha256,
                "edit": {"old": "heading", "new": "title"}}
    assert call(gateway, editor, "files.write", bad_hash).error.code == "VERSION_CONFLICT"
    pinned = {**bad_hash, "expected_hash": first.data["sha256"]}
    for bad_edit in ({"old": "", "new": "x"}, {"old": "\r\n", "new": "x"}, {"old": "missing", "new": "x"}):
        assert not call(gateway, editor, "files.write", {**pinned, "edit": bad_edit}).ok
    assert call(gateway, editor, "files.write", pinned).ok
    assert call(gateway, editor, "files.read", {"path": name}).data["text"] == initial.replace("alpha", "beta").replace("heading", "title")
    assert call(gateway, editor, "files.read", {"artifact_ref": base.model_dump()}).data["text"] == initial
    stranger = task("coder", run="other", scope="group:elsewhere")
    gateway.bind_task(stranger)
    assert call(gateway, stranger, "files.write", create).error.code == "PERMISSION_DENIED"
