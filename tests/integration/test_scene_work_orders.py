import json

import pytest

from evo_ma.config import Settings
from evo_ma.contracts import AgentContext, RoleExecutionRequest
from evo_ma.integration.coordinator import ModelCoordinator
from evo_ma.integration.engine import TeamEngine
from evo_ma.integration.engine import _assignment_key
from evo_ma.integration.gateway import PhaseToolGateway
from evo_ma.integration.scenarios import EQUIPMENT, build_archived_scenario
from evo_ma.integration.session import Sessions
from evo_ma.integration.team import TeamBackend, build_team_registry
from evo_ma.integration.work_orders import assigned_catalog, issue
from evo_ma.providers import MockModelClient
from test_coordinator_recovery import FAIL, SUBMIT, plan
from test_team_gateway import call, task
from test_artifact_review_ledger import approved, assessment, candidate, fixture


AUTHOR = {"capability": "author", "extra_tools": ["files.write", "artifacts.export"]}


def roster(tmp_path):
    actors = [dict(row) for row in EQUIPMENT["actors"]]
    examiner = next(row for row in actors if row["slot"] == "reviewer")
    examiner.update(actor_id="collections_registrar", name="Collections registrar",
                    instructions="Validate accession records and maintain the exhibition register.",
                    grantable_tools=AUTHOR["extra_tools"])
    path = tmp_path / "custom.json"
    path.write_text(json.dumps({"profile": "exhibition", "actors": actors}))
    return build_archived_scenario("exhibition", profile_file=path)


def test_leader_commission_uses_exact_task_authority_and_next_task_loses_grants(tmp_path):
    scene = roster(tmp_path)
    sessions = Sessions(tmp_path, TeamEngine(Settings(tmp_path)))
    sessions.create(scene, "offline")
    first = plan("labels", role="reviewer", goal="Write a catalogue label to label.txt")
    first["payload"]["items"][0]["work_order"] = AUTHOR
    write = {"kind": "tool", "payload": {"tool_name": "files.write",
             "arguments": {"path": "label.txt", "content": "Carved wooden bird. Accession 124."}}}
    sessions.post("exhibition", "Produce an exhibition label.", run_id="grant-one",
        options={"scripts": {"coordinator": [first, SUBMIT], "reviewer": [write, SUBMIT]}})
    initial = sessions.engine.snapshot("grant-one")
    produced, = [row for row in initial["tasks"].values() if row["input"]["assigned_agent"] == "reviewer"]
    assert produced["work_order"] == AUTHOR
    assert any(row.get("result", {}).get("ok") for row in initial["requests"].values()
               if row.get("payload", {}).get("tool_name") == "files.write")
    sessions.post("exhibition", "Independently verify the accession number.", run_id="grant-two",
        options={"scripts": {"coordinator": [plan("verify", role="reviewer"), FAIL], "reviewer": [write, SUBMIT]}})
    second = sessions.engine.snapshot("grant-two")
    next_task, = [row for row in second["tasks"].values() if row["input"]["assigned_agent"] == "reviewer"]
    assert second["scenario"]["actors"] == initial["scenario"]["actors"] and "work_order" not in next_task
    denial, = [row["result"] for row in second["requests"].values()
               if row.get("payload", {}).get("tool_name") == "files.write"]
    assert denial["error"]["code"] == "PERMISSION_DENIED"


@pytest.mark.parametrize("role", ["researcher", "reviewer"])
def test_document_worker_executes_as_the_addressed_actor_without_material_critic(tmp_path, role):
    scene = roster(tmp_path)
    actor = next(row for row in scene["actors"] if row["slot"] == role)
    assigned = task(role, scope=scene["scope_id"]).model_copy(update={"parent_task_id": "parent"})
    context = AgentContext(scenario={**scene, **actor, "source_mode": "local_only", "work_order": AUTHOR})

    class Author(MockModelClient):
        def generate_json(self, messages, schema, budget):
            assert actor["actor_id"] in messages[0]["content"] and actor["instructions"] in messages[0]["content"]
            assert "leader commissioned you" in messages[0]["content"]
            assert messages[1]["content"]["task"]["assigned_agent"] == role
            return super().generate_json(messages, schema, budget)

    action = {"kind": "tool", "payload": {"tool_name": "files.write",
              "arguments": {"path": "notice.md", "content": "Pickup starts at noon."}}}
    gateway = PhaseToolGateway(tmp_path, local_policy_hash="test-only")
    registry = build_team_registry(ModelCoordinator(), actors=scene["actors"], source_mode="local_only")
    worker = TeamBackend(registry, Author([action]), gateway, mode="mock")
    actual = worker.run_role(RoleExecutionRequest(execution_id="act", step_seq=1, revision=0,
                                                   task=assigned, context=context))
    assert actual.ok and actual.reply.kind == "tool" and actual.implementation == "Team" + role.title()
    assert call(gateway, assigned, actual.reply.payload.tool_name, actual.reply.payload.arguments).ok
    gateway.unbind_task(assigned)
    assert call(gateway, assigned, "files.write", action["payload"]["arguments"]).error.code == "PERMISSION_DENIED"


def test_host_ceiling_authority_source_mode_and_private_payload(tmp_path):
    scene = roster(tmp_path)
    gateway = PhaseToolGateway(tmp_path, network=True)
    state = {"scenario": scene, "team_options": {"source_mode": "local_only"}}
    def parent(role="coordinator", scope=None):
        return {"input": {"assigned_agent": role, "scope_id": scope or scene["scope_id"]}}
    assert issue(gateway, state, parent(), "reviewer", AUTHOR) == AUTHOR
    for role, scope, tools in [("coder", None, []), ("coordinator", "private:coordinator:test", []),
                               ("coordinator", None, ["git.publish"]), ("coordinator", None, ["search.query"]),
                               ("coordinator", None, ["code.run"])]:
        with pytest.raises(ValueError):
            issue(gateway, state, parent(role, scope), "reviewer", {"extra_tools": tools})
    worker = task("reviewer", scope=scene["scope_id"]).model_copy(update={"parent_task_id": "parent"})
    context = AgentContext(scenario={"source_mode":"local_only"}, resume_state={"work_order": AUTHOR})
    gateway.bind_task(worker, context=context)
    names = assigned_catalog(gateway, worker, context)
    assert not {"files.write", "search.fetch", "search.query"}.intersection(names)
    assert call(gateway, worker, "files.write", {"path": "x", "content": "y"}).error.code == "PERMISSION_DENIED"


def test_acting_as_author_never_grants_self_clearance():
    ref, manifest, read = candidate("inventory", "register.txt", "Catalogued sketches.")
    manifest["owner_agent"] = "reviewer"
    state, _ = fixture((ref, manifest, read))
    rows = assessment(state, [ref], [read], approved(1), "Independently inspect the register.")
    assert rows[0]["verdict"] == "unread" and "different author" in rows[0]["reason"]


def test_retry_with_real_new_tools_is_different_from_merely_renaming_a_failed_order():
    args = ("reviewer", "Prepare label.txt", ["Deliver the label."], [], [])
    assert _assignment_key(*args) != _assignment_key(*args, AUTHOR)
    reordered = {**AUTHOR, "extra_tools": list(reversed(AUTHOR["extra_tools"]))}
    assert _assignment_key(*args, AUTHOR) == _assignment_key(*args, reordered)
