from evo_ma.agents.base import ScriptedAgent
from evo_ma.contracts import AgentReply
from evo_ma.runtime.dispatcher import Dispatcher
from evo_ma.runtime.registry import default_registry


def item(key, role, dependencies=None):
    return {"local_key": key, "proposed_agent": role, "goal": key, "input_refs": [],
            "acceptance": [], "depends_on": dependencies or []}


def plan(items):
    return {"kind": "plan", "payload": {"items": items, "updates": [],
            "wait_for": [{"local_key": i["local_key"]} for i in items]}}


FAIL = {"kind": "fail", "payload": {"error_code": "DEPENDENCY_FAILED", "message": "Mock dependency failed", "recoverable": False}}


def test_indirect_wait_cycle_is_rejected_before_registering_child(tmp_path):
    class CoordinatorFixture:
        def step(self, task, context, services):
            if context.phase == "offer":
                raw = {"kind": "accept", "payload": {}}
            elif task.parent_task_id is None:
                raw = plan([item("first", "coder"), item("second", "researcher", [{"local_key": "first"}])]) if not context.resume_state else FAIL
            else:
                # Trusted test setup supplies a registered ID to exercise the
                # malicious-plan boundary; production roles cannot read this store.
                records = runtime.store.load("wait-cycle")["tasks"]
                blocked = next(key for key, value in records.items() if value["input"]["goal"] == "second")
                raw = plan([item("would-create-cycle", "researcher", [{"task_id": blocked}])])
            resume = context.resume_state if context.phase == "offer" else {"called": True}
            return AgentReply.model_validate({**raw, "task_id": task.task_id, "resume_state": resume})

    registry = default_registry()
    registry.register("coordinator", CoordinatorFixture(), replace=True)
    registry.register("coder", ScriptedAgent("coder", [
        {"kind": "delegate", "payload": {"target_agent": "coordinator", "goal": "nested planning",
            "input_refs": [], "acceptance": [], "reason": "fixture"}}, FAIL]), replace=True)
    runtime = Dispatcher(tmp_path, registry=registry)
    runtime.create_run({"goal": "Test implicit parent waits"}, "wait-cycle")
    assert runtime.advance("wait-cycle")["status"] == "FAILED"
    state = runtime.store.load("wait-cycle")
    assert len(state["tasks"]) == 4
    assert not any(t["input"]["goal"] == "would-create-cycle" for t in state["tasks"].values())
    assert any("cycle" in e["data"].get("message", "").lower() for e in state["events"])


def test_plan_cannot_delegate_to_itself(tmp_path):
    runtime = Dispatcher(tmp_path)
    runtime.create_run({"goal": "Reject self delegation", "scripts": {"coordinator": [plan([item("self", "coordinator")])]}}, "self-plan")
    assert runtime.advance("self-plan")["status"] == "FAILED"
    assert len(runtime.store.load("self-plan")["tasks"]) == 1
