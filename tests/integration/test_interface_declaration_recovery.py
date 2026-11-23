from copy import deepcopy
import hashlib
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from evo_ma.integration.engine import TeamDispatcher
from evo_ma.contracts import AgentContext, ArtifactRef, TaskInput, ToolResult
from evo_ma.integration.gateway import PhaseToolGateway
from evo_ma.integration.shared_acceptance import DECLARATION_ERROR, declaration_repair, repeated_declaration
from evo_ma.integration.shared_probe import InvalidDeclaration, probe
from test_team_gateway import call


def test_live_records_are_diagnosed_by_fields_without_reading_values_or_launching_app(tmp_path):
    (tmp_path / "shared-check.json").write_text(json.dumps({"schema": 2, "parcels": ["private customer name"]}))
    (tmp_path / "kiosk.py").write_text("raise RuntimeError('Candidate must not start during validation')")
    with pytest.raises(InvalidDeclaration) as exc:
        probe(tmp_path, "independent_updates")
    message = str(exc.value)
    assert "missing fields entry, lookup, update" in message and '"parcels"' in message and '"schema"' in message
    assert "private customer name" not in message and "{store}" in message
    hints = declaration_repair({"kiosk.py": b"ops.add_parser('scan')\nops.add_parser('locate')"}, "independent_updates")
    assert hints["source_cli_name_hints"] == {"kiosk.py":["scan","locate"]}
    assert '"update"' in hints["interface_example"] and "Export" in hints["action"]


def test_existing_wrong_operation_identifies_its_name_and_missing_argument(tmp_path):
    (tmp_path/"inventory.py").write_text("raise RuntimeError('do not execute')")
    (tmp_path/"shared-check.json").write_text(json.dumps({"entry":"inventory.py", "update":["save","{key}"],
                                                        "lookup":["locate","{key}"]}))
    with pytest.raises(InvalidDeclaration, match=r"update must include \{owner\}"):
        probe(tmp_path, "independent_updates")


def test_gateway_recovers_correct_exported_inventory_interface_and_new_version_runs(tmp_path):
    class Runner:
        supports_shared_probe = isolation_verified = True
        verification_id = "verified-test-service"
        def run_snapshot(self, request, files, *, check_shared):
            spec = json.loads(files["shared-check.json"])
            proof = {"mode": check_shared, "file_hashes":{k:hashlib.sha256(v).hexdigest() for k,v in files.items()}}
            if "lookup" in spec:
                proof.update(status="passed", clients=2, rounds=3)
            else:
                proof.update(status="inconclusive", clients=0, rounds=0, error_code=DECLARATION_ERROR,
                             reason="missing fields entry, lookup, update")
            return ToolResult(request_id=request.request_id, ok=True, data={"exit_code":0, "tests_run":1,
                                                     "passed":True, "shared_contention":proof})
    gateway = PhaseToolGateway(tmp_path, code_runner=Runner())
    scope = "group:kiosk"
    def supplied(name, text):
        return ArtifactRef.model_validate(gateway.supplied_file("receive", scope, name, text, "material"))
    code = supplied("inventory.py","ops.add_parser('receive')\nops.add_parser('inspect')")
    broken = supplied("shared-check.json",'{"parcels":[]}')
    task = TaskInput(task_id="item", run_id="test", scope_id=scope, assigned_agent="coder", goal="Extend inventory.",
                     inputs=[code,broken])
    ctx = AgentContext(scenario={"requires_shared_contention":"independent_updates"})
    gateway.bind_task(task, context=ctx)
    def check(ref):
        return call(gateway,task,"code.test",{"artifact_refs":[code.model_dump(),ref.model_dump()]})
    original = check(broken)
    assert original.ok and not original.data["passed"]
    assert original.data["declaration_repair"]["source_cli_name_hints"] == {"inventory.py": ["receive","inspect"]}
    fixed = supplied("shared-check.json", json.dumps({"entry":"inventory.py","update":["receive","{key}","{owner}"],
                                                     "lookup":["inspect","{key}"]}))
    task.inputs = [code,fixed]
    gateway.bind_task(task, context=ctx)
    corrected = check(fixed)
    assert corrected.ok and corrected.data["passed"] and "declaration_repair" not in corrected.data


def receipt():
    refs = [{"artifact_id": stem, "version": 1, "sha256": letter * 64, "media_type": med}
            for stem,letter,med in [("kiosk","a","text/x-python"),("iface","b","application/json")]]
    data = {"tool_name":"code.test", "sandbox_verification_id":"fixture-runner-1", "artifact_refs": refs,
        "shared_contention":{"mode":"independent_updates", "error_code":DECLARATION_ERROR,
                            "status":"inconclusive", "reason":"shared-check.json: missing entry and update."},
        "declaration_repair":{"manifest":"shared-check.json", "action":"Export the corrected declaration."}}
    return refs, {"type":"tool", "status":"success", "request_id":"req", "evidence_event_ids":["evt"],
                  "payload":{"ok":True, "request_id":"req", "data":data}}


def test_same_task_static_rejection_skips_executor_and_offers_repair_before_returning_to_leader():
    refs, obs = receipt()
    parent = {"input":{"goal":"Build a shared service for multiple users to update inventory records."}}
    task = {"input":{"task_id":"kiosk","scope_id":"group:log","assigned_agent":"coder"},
            "observations":[obs], "status":"RUNNING"}
    engine = SimpleNamespace(tools=SimpleNamespace(code_runner=SimpleNamespace(verification_id="fixture-runner-1")),
        state={"root_task_id":"root","tasks":{"root":parent}, "scenario":{"scope_id":"group:log"},
               "messages":[], "team_options":{}}, _finish=Mock(), _observation=Mock(), _event=Mock(return_value="evt2"))
    action = {"kind":"tool","payload":{"tool_name":"code.test","arguments":{"artifact_refs":list(reversed(refs))}},
              "resume_state":{}}
    TeamDispatcher._apply_team_action(engine, task, action)
    assert task["status"] == "READY" and engine._observation.call_args.args[4]["repair"]["manifest"] == "shared-check.json"
    engine._finish.assert_not_called()
    TeamDispatcher._apply_team_action(engine, task, action)
    assert engine._finish.call_args.args[1] == "BLOCKED" and "Leader" in engine._finish.call_args.args[2]


@pytest.mark.parametrize("variant", ["new_version","other_task","different_mode","different_runner","ok",
                                     "transient","genuine_behavior_failure","unverified","different_suite"])
def test_independent_or_materially_changed_work_and_transient_failure_can_rerun(variant):
    refs, obs = receipt()
    args = {"artifact_refs":deepcopy(refs)}
    previous = obs["payload"]["data"]["shared_contention"]
    mode, runner = "independent_updates", "fixture-runner-1"
    task = {"observations":[obs]}
    if variant == "new_version": args["artifact_refs"][1].update(version=2, sha256="c"*64)
    elif variant == "other_task": task["observations"] = []
    elif variant == "different_mode": mode = "exclusive"
    elif variant == "different_runner": runner = "fixture-runner-2"
    elif variant == "ok": previous.update(status="passed")
    elif variant == "transient": previous.pop("error_code")
    elif variant == "genuine_behavior_failure": previous.update(status="failed")
    elif variant == "unverified": obs["evidence_event_ids"] = []
    elif variant == "different_suite": args["suite"] = "other"
    assert repeated_declaration(task,args,mode,runner) is None


def test_newer_successful_receipt_replaces_an_older_static_failure():
    refs, original = receipt()
    newer = deepcopy(original)
    newer["payload"]["data"]["shared_contention"] = {"mode":"independent_updates", "status":"passed"}
    task = {"observations":[original, newer]}
    assert repeated_declaration(task, {"artifact_refs": refs}, "independent_updates", "fixture-runner-1") is None
