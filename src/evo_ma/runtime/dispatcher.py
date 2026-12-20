"""Single-writer, bounded LangGraph steps over an authoritative JSON ledger.

The default entry uses mock backends. DONE is a workflow status,
never an independent evaluation score.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import time
from typing import TypedDict
from uuid import uuid4

from langgraph.graph import END, START, StateGraph
from langsmith import tracing_context

from evo_ma.contracts import (
    AgentContext, ArtifactRef, BoundToolRequest, Budget, HumanReply,
    PreparedAction, RoleExecutionRequest, TaskInput, canonical_json, validate_reply,
)
from evo_ma.runtime.store import StateStore, safe_id

ROLES = ("coordinator", "researcher", "coder", "reviewer")
TERMINAL = {"DONE", "FAILED", "TIMED_OUT", "CANCELLED", "BLOCKED"}


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


class StepState(TypedDict):
    task_id: str


class Dispatcher:
    team_session = False

    def __init__(self, data_dir, registry=None, sandbox=None, tools=None, memory=None, *, mode="mock"):
        if mode not in {"mock", "real"} or (mode == "real" and (not self.team_session or sandbox is None or tools is None)):
            raise ValueError("Real dispatch requires configured team backends")
        self.mode = mode
        self.store = StateStore(data_dir)
        self.registry = registry
        self.sandbox = sandbox
        self.tools = tools
        self.memory = memory
        self.state: dict = {}
        graph = StateGraph(StepState)
        graph.add_node("bounded_step", self._graph_step)
        graph.add_edge(START, "bounded_step")
        graph.add_edge("bounded_step", END)
        self.graph = graph.compile()  # no checkpointer or second persistence authority

    def _id(self, prefix: str) -> str:
        self.state["sequence"] += 1
        return f"{prefix}-{self.state['sequence']:06d}"

    def _event(self, event_type: str, task_id=None, scope_id=None, **data) -> str:
        event_id = self._id("evt")
        self.state["events"].append({"event_id": event_id, "seq": len(self.state["events"]) + 1,
                                      "timestamp": now(), "type": event_type, "task_id": task_id,
                                      "scope_id": scope_id, "mode": self.mode, "data": data})
        return event_id

    def _save(self):
        self.state["revision"] += 1
        self.store.save(self.state)

    def create_run(self, case: dict, run_id: str, scope_id=None, participants=None) -> dict:
        safe_id(run_id)
        if case.get("mode", "mock") != self.mode:
            raise ValueError("Task mode does not match the configured dispatcher")
        with self.store.lock(run_id):
            if (self.store.run_dir(run_id) / "state.json").exists():
                raise ValueError("Run already exists; use resume, not overwrite")
            scope = scope_id or case.get("scope_id", "group:default")
            members = participants or case.get("participants") or ["human", *ROLES]
            assigned = case.get("assigned_agent", "coordinator")
            if assigned not in ROLES or assigned not in members or "human" not in members:
                raise ValueError("Invalid scope participants or assigned role")
            if not set(members) <= {"human", *ROLES}:
                raise ValueError("Unknown participant")
            if scope.startswith("private:") and set(members) != {"human", assigned}:
                raise ValueError("Private scope contains only human and its selected role")
            defaults = {"max_steps": 20, "max_tasks": 30, "max_depth": 3,
                        "timeout_s": 1200, "max_revisions": 2}
            supplied = case.get("budget", {})
            if set(supplied) - set(defaults):
                raise ValueError("Unknown budget field")
            defaults.update(supplied)
            if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v <= 0 for v in defaults.values()):
                raise ValueError("Budgets must be positive finite numbers")
            if any(not isinstance(defaults[k], int) for k in ("max_steps", "max_tasks", "max_depth", "max_revisions")):
                raise ValueError("Count budgets must be integers")
            started = time.time()
            self.state = {"schema_version": "1", "run_id": run_id, "mode": self.mode, "status": "READY",
                          "sequence": 0, "revision": 0, "started_at": now(), "started_epoch": started,
                          "deadline_epoch": started + defaults["timeout_s"], "finished_at": None,
                          "execution_time_s": None, "budget": defaults, "tasks": {}, "requests": {},
                          "actions": {}, "artifacts": {}, "scopes": {scope: members}, "messages": [],
                          "events": [], "consumed_replies": [], "scripts": case.get("scripts", {}),
                          "review": bool(case.get("review", False)), "audit_gaps": 0,
                          "grading": "ungraded", "real_isolation_verified": False}
            inputs = self._initial_inputs(scope)
            task = self._new_task(assigned, case["goal"], scope, None, inputs, case.get("acceptance", []), "goal")
            self.state["root_task_id"] = task["input"]["task_id"]
            self.state["messages"].append({"message_id": self._id("msg"), "scope_id": scope,
                                            "sender": "human", "content": case["goal"]})
            self._event("run_created", task["input"]["task_id"], scope)
            self._save()
            return deepcopy(self.state)

    def _initial_inputs(self, scope):
        return []

    def _new_task(self, role, goal, scope, parent, inputs, acceptance, kind="work", dependencies=None):
        if len(self.state["tasks"]) >= self.state["budget"]["max_tasks"] + 1:
            raise ValueError("BUDGET_EXCEEDED: task count")
        task_id = self._id("task")
        task_input = TaskInput(schema_version="1", run_id=self.state["run_id"], task_id=task_id,
                               parent_task_id=parent, assigned_agent=role, scope_id=scope,
                               task_kind=kind, goal=goal, inputs=inputs, acceptance=acceptance)
        self._check_refs(task_input.model_dump(mode="json")["inputs"], scope)
        record = {"input": task_input.model_dump(mode="json"), "status": "OFFERED", "accepted": False,
                  "offer_answered": False, "invitation_round": 1, "step_seq": 0, "revision": 0,
                  "attempt": 1, "invalid_replies": 0, "resume_state": {}, "observations": [],
                  "children": [], "dependencies": dependencies or [], "wait_for": [],
                  "parent_request_id": None, "pending_request_id": None, "artifact_refs": [],
                  "summary": None, "assigned_at": now(), "finished_at": None, "notified": False,
                  "review_task_id": None, "review_of": None}
        self.state["tasks"][task_id] = record
        if parent:
            self.state["tasks"][parent]["children"].append(task_id)
        self._event("task_registered", task_id, scope, parent_task_id=parent, agent=role)
        return record

    def _check_refs(self, refs, scope):
        for ref in refs:
            ref = ArtifactRef.model_validate(ref).model_dump(mode="json")
            stored = self.state["artifacts"].get(f"{ref['artifact_id']}:{ref['version']}")
            if not stored or stored["ref"] != ref:
                raise ValueError("NOT_FOUND or VERSION_CONFLICT: artifact")
            if scope not in stored["scopes"]:
                raise ValueError("PERMISSION_DENIED: artifact scope")

    def _grant_ref(self, ref, source_scope, target_scope):
        """Mirror each authorized immutable version into the target scope."""
        self._check_refs([ref], source_scope)
        manifest = self.state["artifacts"][f"{ref['artifact_id']}:{ref['version']}"]
        if source_scope != target_scope and manifest.get("artifact_io") == "gateway":
            self._active_tools.authorize_scope(ref, source_scope, target_scope)
        if target_scope not in manifest["scopes"]:
            manifest["scopes"].append(target_scope)

    def _observation(self, task, request_id, typ, status, payload, evidence=None):
        task["observations"].append({"request_id": request_id, "type": typ, "status": status,
                                     "payload": payload, "evidence_event_ids": evidence or []})

    def _finish(self, task, status, reason=None):
        task["status"] = status
        task["finished_at"] = now()
        if reason:
            task["error"] = reason
        self._event("task_terminal", task["input"]["task_id"], task["input"]["scope_id"],
                    status=status, reason=reason)

    def _context(self, task):
        scope = task["input"]["scope_id"]
        memories = []
        if self.memory is not None:
            # A caller supplies an already bound store; check records again here.
            memories = [m for m in self.memory.retrieve(task["input"]["goal"], 3)
                        if m.owner_agent == task["input"]["assigned_agent"] and m.scope_id == scope]
        return AgentContext(phase="work" if task["accepted"] else "offer",
                            messages=[m for m in self.state["messages"] if m["scope_id"] == scope],
                            observations=task["observations"], memories=memories,
                            resume_state=task["resume_state"],
                            remaining_budget=Budget(steps_remaining=max(0, self.state["budget"]["max_steps"] - task["step_seq"]),
                                                    remaining_seconds=max(0., self.state["deadline_epoch"] - time.time())))

    def _supersedes_role_receipt(self, task, result):
        return False

    def _graph_step(self, graph_state: StepState):
        task = self.state["tasks"][graph_state["task_id"]]
        if task["step_seq"] >= self.state["budget"]["max_steps"]:
            self._finish(task, "FAILED", "BUDGET_EXCEEDED")
            self._save()
            return graph_state
        context = self._context(task)
        task_input = TaskInput.model_validate(task["input"])
        task["step_seq"] += 1
        task["status"] = "RUNNING"
        execution_id = self._id("exec")
        self._save()
        try:
            result = self._active_sandbox.run_role(RoleExecutionRequest(
                schema_version="1", execution_id=execution_id, task=task_input, context=context,
                step_seq=task["step_seq"], revision=task["revision"], mode=self.mode))
            if result.execution_id != execution_id:
                raise ValueError("Role response execution_id mismatch")
            if result.mode != self.mode:
                raise ValueError("Role receipt mode does not match the run")
            if self._supersedes_role_receipt(task, result):
                return graph_state
            if not result.ok:
                if result.error and result.error.code != "INVALID_REPLY":
                    self._finish(task, "TIMED_OUT" if result.error.code == "TIMEOUT" else "FAILED",
                                 f"{result.error.code}: {result.error.message}")
                    self._save()
                    return graph_state
                raise ValueError(result.error.message if result.error else "Role worker failed")
            reply = validate_reply(result.reply, task_input, context)
            self._event("role_step", task_input.task_id, task_input.scope_id,
                        execution_id=execution_id, usage=result.usage.model_dump(), elapsed_ms=result.elapsed_ms,
                        **({"implementation": result.implementation} if result.implementation else {}),
                        **({"model_memory_ids": sorted(self.sandbox.last_model_memory_ids)}
                           if getattr(self.sandbox, "last_model_memory_ids", None) else {}),
                        retrieved_memory_ids=[m.memory_id for m in context.memories])
            before = deepcopy(self.state)
            try:
                self._apply(task, reply.model_dump(mode="json"))
            except Exception:
                self.state = before
                task = self.state["tasks"][task_input.task_id]
                raise
        except Exception as exc:
            task["invalid_replies"] += 1
            event_id = self._event("invalid_reply", task_input.task_id, task_input.scope_id, message=str(exc))
            self._observation(task, execution_id, "error", "error", {"code": "INVALID_REPLY", "message": str(exc)}, [event_id])
            if task["invalid_replies"] > 1:
                self._finish(task, "FAILED", "INVALID_REPLY")
            else:
                task["status"] = "READY" if task["accepted"] else "OFFERED"
        self._save()
        return graph_state

    def _apply(self, task, reply):
        kind, payload = reply["kind"], reply["payload"]
        task_id, scope = task["input"]["task_id"], task["input"]["scope_id"]
        task["resume_state"] = reply["resume_state"]
        task["status"] = "READY"
        event_id = self._event("action", task_id, scope, kind=kind)
        if kind == "accept":
            task["accepted"] = True
            task["offer_answered"] = True
            task["status"] = "WAITING_DEPENDENCY" if task["dependencies"] else "READY"
        elif kind == "decline":
            task["offer_answered"] = True
            task["status"] = "OFFERED"
            parent_id = task["input"]["parent_task_id"]
            if parent_id:
                parent = self.state["tasks"][parent_id]
                request_id = task["parent_request_id"] or self._id("req")
                if request_id in self.state["requests"]:
                    self.state["requests"][request_id]["status"] = "DECLINED"
                    self.state["requests"][request_id]["result"] = payload
                self._observation(parent, request_id, "child", "declined", {"task_id": task_id, **payload}, [event_id])
                if parent["status"] == "WAITING_CHILD":
                    parent["status"] = "READY"
            else:
                self._finish(task, "FAILED", "Top-level invitation declined")
        elif kind == "plan":
            self._plan(task, payload)
        elif kind == "delegate":
            self._delegate(task, payload)
        elif kind == "tool":
            request_id = self._id("req")
            self.state["requests"][request_id] = {"request_id": request_id, "type": "tool", "task_id": task_id,
                "scope_id": scope, "status": "PENDING", "payload": payload, "result": None}
            task["pending_request_id"] = request_id
            task["status"] = "WAITING_TOOL"
        elif kind == "ask_human":
            self._ask(task, payload)
        elif kind == "submit":
            self._submit(task, payload)
        elif kind == "fail":
            # A0-A6 ends failed tasks explicitly; automatic real-model retry belongs to the next stage.
            self._finish(task, "FAILED", f"{payload['error_code']}: {payload['message']}")
        else:
            raise ValueError("Unknown action")

    def _work_order(self, parent, target, order):
        if order is not None:
            raise ValueError("This dispatcher does not support work-order grants")
        return None

    def _check_plan_owner(self, parent, target, order):
        if target == parent["input"]["assigned_agent"]:
            raise ValueError("Self-delegation is forbidden")

    def _plan(self, task, payload):
        task_id, scope = task["input"]["task_id"], task["input"]["scope_id"]
        local = {}
        for item in payload["items"]:
            order = self._work_order(task, item["proposed_agent"], item.get("work_order"))
            if item["local_key"] in local:
                raise ValueError("Duplicate local_key")
            if item["proposed_agent"] not in self.state["scopes"][scope]:
                raise ValueError("Private scope needs a share-approved delegate")
            self._check_plan_owner(task, item["proposed_agent"], order)
            child = self._new_task(item["proposed_agent"], item["goal"], scope, task_id,
                                   item["input_refs"], item["acceptance"])
            if order is not None:
                child["work_order"] = order
            local[item["local_key"]] = child["input"]["task_id"]
        def resolve(ref):
            target = local.get(ref.get("local_key")) if ref.get("local_key") else ref.get("task_id")
            if target not in self.state["tasks"] or self.state["tasks"][target]["input"]["scope_id"] != scope:
                raise ValueError("Unknown or invisible dependency")
            return target
        for item in payload["items"]:
            self.state["tasks"][local[item["local_key"]]]["dependencies"] = [resolve(x) for x in item["depends_on"]]
        for update in payload["updates"]:
            child = self._reoffer_target(task, update["task_id"])
            old_role = child["input"]["assigned_agent"]
            if update.get("work_order") is not None or update.get("proposed_agent") not in {None, old_role}:
                order = self._work_order(task, update.get("proposed_agent") or old_role, update.get("work_order"))
                child.pop("work_order", None)
                if order is not None:
                    child["work_order"] = order
            for field, target in (("proposed_agent", "assigned_agent"), ("goal", "goal"),
                                  ("input_refs", "inputs"), ("acceptance", "acceptance")):
                if update.get(field) is not None:
                    child["input"][target] = update[field]
            if update.get("depends_on") is not None:
                child["dependencies"] = [resolve(x) for x in update["depends_on"]]
            if child["input"]["assigned_agent"] not in self.state["scopes"][scope]:
                raise ValueError("Role is outside this scope")
            self._check_plan_owner(task, child["input"]["assigned_agent"], child.get("work_order"))
            self._check_refs(child["input"]["inputs"], scope)
            TaskInput.model_validate(child["input"])
            if old_role != child["input"]["assigned_agent"]:
                child["resume_state"] = {}
            self._reoffer(child)
        self._check_dag()
        waits = [resolve(x) for x in payload["wait_for"]]
        if any(x not in task["children"] for x in waits):
            raise ValueError("wait_for must reference direct children")
        if not waits and any(self.state["tasks"][x]["status"] not in TERMINAL for x in task["children"]):
            raise ValueError("Empty wait_for cannot hide unfinished children")
        task["wait_for"] = waits
        task["status"] = "WAITING_CHILD" if waits else "READY"

    def _check_dag(self):
        visiting, visited = set(), set()
        def visit(task_id):
            if task_id in visiting:
                raise ValueError("Dependency cycle")
            if task_id in visited:
                return
            visiting.add(task_id)
            task = self.state["tasks"][task_id]
            waits = task["dependencies"] + task["children"]
            if task["review_task_id"]:
                waits = waits + [task["review_task_id"]]
            for dependency in waits:
                if dependency not in self.state["tasks"]:
                    raise ValueError("Missing dependency")
                ancestor = task["input"]["parent_task_id"]
                while ancestor:
                    if ancestor == dependency:
                        raise ValueError("Cannot depend on a waiting ancestor")
                    ancestor = self.state["tasks"][ancestor]["input"]["parent_task_id"]
                visit(dependency)
            visiting.remove(task_id)
            visited.add(task_id)
        for task_id in self.state["tasks"]:
            visit(task_id)

    def _reoffer_target(self, parent, child_id):
        if child_id not in parent["children"]:
            raise ValueError("Cannot reoffer another task's child")
        child = self.state["tasks"][child_id]
        if child["accepted"] or child["status"] != "OFFERED":
            raise ValueError("Only unaccepted direct children may be adjusted")
        return child

    def _reoffer(self, child):
        child["offer_answered"] = False
        child["invitation_round"] += 1
        child["revision"] += 1
        self._event("task_reoffered", child["input"]["task_id"], child["input"]["scope_id"],
                    invitation_round=child["invitation_round"])

    def _delegate(self, parent, payload, approved_scope=None):
        role = payload["target_agent"]
        order = self._work_order(parent, role, payload.get("work_order"))
        parent_id = parent["input"]["task_id"]
        if role == parent["input"]["assigned_agent"]:
            raise ValueError("Self-delegation is forbidden")
        depth, ancestor = 0, parent_id
        while ancestor:
            depth += 1
            ancestor = self.state["tasks"][ancestor]["input"]["parent_task_id"]
        if depth > self.state["budget"]["max_depth"]:
            raise ValueError("BUDGET_EXCEEDED: delegation depth")
        original_scope = parent["input"]["scope_id"]
        self._check_refs(payload["input_refs"], original_scope)
        existing = payload.get("existing_child_task_id")
        if existing:
            self._reoffer_target(parent, existing)
        if not approved_scope and role not in self.state["scopes"][original_scope]:
            action = PreparedAction(action_ref=self._id("action"), kind="share", run_id=self.state["run_id"],
                 task_id=parent_id, scope_id=original_scope, recipient=role, message_excerpts=[],
                 artifact_refs=payload["input_refs"], purpose=payload["reason"], details={"delegate": payload})
            self.state["actions"][action.action_ref] = {"action": action.model_dump(mode="json"), "status": "PREPARED"}
            self._ask(parent, {"question_type": "approval", "question": "Share this specific delegated goal and inputs with the selected role?",
                                "options": ["approve", "deny"], "action_ref": action.action_ref}, continuation=payload)
            return
        scope = approved_scope or original_scope
        if existing:
            child = self._reoffer_target(parent, existing)
            if child["input"]["assigned_agent"] != role:
                child["resume_state"] = {}
            child["input"].update(assigned_agent=role, goal=payload["goal"], inputs=payload["input_refs"],
                                   acceptance=payload["acceptance"], scope_id=scope)
            self._reoffer(child)
        else:
            child = self._new_task(role, payload["goal"], scope, parent_id, payload["input_refs"], payload["acceptance"])
        child.pop("work_order", None)
        if order is not None:
            child["work_order"] = order
        request_id = self._id("req")
        child["parent_request_id"] = request_id
        self.state["requests"][request_id] = {"request_id": request_id, "type": "child", "task_id": parent_id,
             "scope_id": original_scope, "status": "PENDING", "child_task_id": child["input"]["task_id"]}
        parent["wait_for"] = [child["input"]["task_id"]]
        parent["status"] = "WAITING_CHILD"

    def _ask(self, task, payload, continuation=None):
        if payload["question_type"] == "approval":
            record = self.state["actions"].get(payload["action_ref"])
            if not record or record["action"]["task_id"] != task["input"]["task_id"] or record["status"] != "PREPARED":
                raise ValueError("Approval requires a prepared action owned by this task")
        request_id = self._id("req")
        self.state["requests"][request_id] = {"request_id": request_id, "type": "human",
            "task_id": task["input"]["task_id"], "scope_id": task["input"]["scope_id"],
            "status": "PENDING", "payload": payload, "continuation": continuation,
            "created_at": now(), "deadline_epoch": self.state["deadline_epoch"]}
        task["pending_request_id"] = request_id
        task["status"] = "WAITING_HUMAN"

    def _submit(self, task, payload):
        scope = task["input"]["scope_id"]
        self._check_refs(payload["artifact_refs"], scope)
        if any(self.state["tasks"][x]["status"] not in TERMINAL for x in task["children"]):
            raise ValueError("Cannot submit while registered children are unfinished")
        valid_events = {e["event_id"] for e in self.state["events"] if e["scope_id"] == scope}
        if set(payload["evidence_event_ids"]) - valid_events:
            raise ValueError("Unknown or invisible evidence")
        task["artifact_refs"] = payload["artifact_refs"]
        task["summary"] = payload["summary"]
        if task["review_of"]:
            reviewed = self.state["tasks"][task["review_of"]]
            if reviewed["status"] != "WAITING_REVIEW" or reviewed["review_task_id"] != task["input"]["task_id"]:
                raise ValueError("VERSION_CONFLICT: review no longer applies to a waiting task")
            if payload.get("reviewed_artifacts") != reviewed["artifact_refs"]:
                raise ValueError("VERSION_CONFLICT: stale review")
            verdict = payload["verdict"]
            if verdict == "pass":
                self._finish(task, "DONE")
                self._finish(reviewed, "DONE")
            elif verdict == "changes_requested":
                if reviewed["revision"] >= self.state["budget"]["max_revisions"]:
                    self._finish(task, "FAILED", "BUDGET_EXCEEDED: revisions")
                    self._finish(reviewed, "FAILED", "BUDGET_EXCEEDED: revisions")
                else:
                    reviewed["revision"] += 1
                    reviewed["status"] = "READY"
                    task["status"] = "WAITING_REVISION"
                    self._observation(reviewed, task["input"]["task_id"], "review", "error", payload)
            else:
                self._finish(task, "BLOCKED", "Reviewer blocked")
                self._finish(reviewed, "BLOCKED", "Reviewer blocked")
        elif self._needs_review(task, payload):
            if task["review_task_id"]:
                review = self.state["tasks"][task["review_task_id"]]
                review["input"]["inputs"] = payload["artifact_refs"]
                review["status"] = "READY"
            else:
                review = self._new_task("reviewer", "Review the specified artifact versions", scope, None,
                                        payload["artifact_refs"], task["input"]["acceptance"], "review")
                review["review_of"] = task["input"]["task_id"]
                task["review_task_id"] = review["input"]["task_id"]
            task["status"] = "WAITING_REVIEW"
        else:
            self._finish(task, "DONE")

    def _needs_review(self, task, payload):
        return (self.state["review"] and task["input"]["task_kind"] != "review"
                and task["input"]["scope_id"].startswith("group:"))

    def _process_tool(self, request):
        from evo_ma.contracts import ToolResult
        task = self.state["tasks"][request["task_id"]]
        if request["status"] == "RUNNING":
            # No receipt: never blindly replay even a mock side effect.
            request["status"] = "UNKNOWN"
            self._finish(task, "BLOCKED", "Uncertain tool outcome; inspect the request before retry")
            return
        request["status"] = "RUNNING"
        self._save()
        payload = request["payload"]
        try:
            gateway_export = (payload["tool_name"] == "artifacts.export"
                              and getattr(self._active_tools, "real_artifacts", False) is True)
            if self.team_session and payload["tool_name"].startswith("mock."):
                raise ValueError("Team sessions require a registered gateway tool")
            if payload["tool_name"] == "mock.artifact" or (payload["tool_name"] == "artifacts.export" and not gateway_export):
                args = payload["arguments"]
                content = args.get("text", "MOCK artifact: " + ",".join(args.get("paths", [])))
                if not isinstance(content, str) or len(content.encode()) > 65536:
                    raise ValueError("Mock artifact must be text <=64 KiB")
                ref = ArtifactRef(artifact_id=self._id("artifact"), version=1,
                                   sha256=hashlib.sha256(content.encode()).hexdigest(), media_type="text/markdown").model_dump(mode="json")
                self.state["artifacts"][f"{ref['artifact_id']}:{ref['version']}"] = {
                    "ref": ref, "scopes": [task["input"]["scope_id"]], "owner_agent": task["input"]["assigned_agent"],
                    "source_task_id": task["input"]["task_id"], "content": content, "mode": "mock"}
                result = ToolResult(request_id=request["request_id"], ok=True, data={"mode": "mock"},
                                    error=None, artifact_refs=[ref], elapsed_ms=0, truncated=False)
            else:
                result = self._active_tools.execute(BoundToolRequest(request_id=request["request_id"], run_id=self.state["run_id"],
                    task_id=request["task_id"], caller=task["input"]["assigned_agent"], scope_id=task["input"]["scope_id"], **payload))
            if result.request_id != request["request_id"]:
                raise ValueError("Tool request_id mismatch")
            if gateway_export and result.ok and not result.truncated:
                # Only the explicitly configured export gateway may introduce refs.
                # Validate the whole receipt before updating the authoritative ledger.
                additions = {}
                scope, owner = task["input"]["scope_id"], task["input"]["assigned_agent"]
                for artifact in result.artifact_refs:
                    ref = artifact.model_dump(mode="json")
                    key = f"{ref['artifact_id']}:{ref['version']}"
                    existing = additions.get(key, self.state["artifacts"].get(key))
                    if existing:
                        if existing["ref"] != ref:
                            raise ValueError("VERSION_CONFLICT: exported artifact")
                        if scope not in existing["scopes"] or existing["owner_agent"] != owner:
                            raise ValueError("PERMISSION_DENIED: exported artifact ownership")
                        continue
                    for stored in self.state["artifacts"].values():
                        if stored["ref"]["artifact_id"] == ref["artifact_id"] and (
                            stored["owner_agent"] != owner or scope not in stored["scopes"]
                        ):
                            raise ValueError("PERMISSION_DENIED: exported artifact ownership")
                    additions[key] = {"ref": ref, "scopes": [scope], "owner_agent": owner,
                                      "source_task_id": task["input"]["task_id"],
                                      "mode": self.mode, "artifact_io": "gateway"}
                self.state["artifacts"].update(additions)
            self._check_refs([r.model_dump(mode="json") for r in result.artifact_refs], task["input"]["scope_id"])
            request["result"] = result.model_dump(mode="json")
            request["status"] = "DONE"
            event = self._event("tool_receipt", request["task_id"], request["scope_id"], request_id=request["request_id"], ok=result.ok)
            self._observation(task, request["request_id"], "tool", "success" if result.ok else "error", request["result"], [event])
            task["pending_request_id"] = None
            task["status"] = "READY"
            self._after_tool(task, request, result)
        except Exception as exc:
            request["status"] = "FAILED"
            self._observation(task, request["request_id"], "tool", "error", {"code": "TOOL_ERROR", "message": str(exc)})
            task["pending_request_id"] = None
            task["status"] = "READY"
        self._save()

    def _after_tool(self, task, request, result):
        """Team tools can bind a prepared external action before the receipt is saved."""

    @staticmethod
    def _validate_human(reply, state):
        request = state["requests"].get(reply.request_id)
        if not request or request["type"] != "human" or request["status"] != "PENDING":
            raise ValueError("No pending human request with this ID")
        if reply.run_id != state["run_id"] or reply.scope_id != request["scope_id"]:
            raise ValueError("Human reply run/scope mismatch")
        if time.time() >= request["deadline_epoch"] or state["status"] in TERMINAL:
            raise ValueError("Human request expired")
        if request["payload"]["question_type"] == "approval":
            if reply.decision == "approve" and reply.provenance == "proxy-rehearsal":
                raise ValueError("Rehearsal proxy replies cannot authorize a prepared action")
            if reply.decision is None or reply.answer is not None:
                raise ValueError("Approval requires a decision")
            action = state["actions"][request["payload"]["action_ref"]]
            PreparedAction.model_validate(action["action"])
            if any(action["action"][key] != request[key] for key in ("task_id", "scope_id")) or action["action"]["run_id"] != state["run_id"]:
                raise ValueError("Prepared action ownership mismatch")
            if action["status"] != "PREPARED":
                raise ValueError("Prepared action is no longer pending")
            if reply.decision == "approve" and reply.action_hash != action["action"]["action_hash"]:
                raise ValueError("Approval hash mismatch")
        elif reply.answer is None or reply.decision is not None:
            raise ValueError("Clarification requires an answer")
        return request

    def enqueue_reply(self, run_id, request_id, answer=None, decision=None, action_hash=None, scope_id=None,
                      provenance="human"):
        state = self.store.load(run_id)  # human process never writes state.json
        self._check_entry(state)
        request = state["requests"].get(request_id)
        if not request:
            raise ValueError("Unknown request_id")
        reply = HumanReply(reply_id="human-" + uuid4().hex, run_id=run_id, request_id=request_id,
                           provenance=provenance, scope_id=scope_id or request["scope_id"], answer=answer, decision=decision, action_hash=action_hash)
        self._validate_human(reply, state)
        self.store.put_reply(reply.model_dump(mode="json"))
        return {"mode": state["mode"], "reply_id": reply.reply_id, "request_id": request_id, "status": "QUEUED"}

    def _consume_inbox(self):
        for path in sorted(self.store.inbox_dir(self.state["run_id"]).glob("*.json")):
            if path.stem in self.state["consumed_replies"]:
                continue
            before = deepcopy(self.state)
            try:
                reply = HumanReply.model_validate_json(path.read_text(encoding="utf-8"))
                if reply.reply_id != path.stem:
                    raise ValueError("Reply filename/ID mismatch")
                request = self._validate_human(reply, self.state)
                task = self.state["tasks"][request["task_id"]]
                task["status"] = "READY"
                request["status"] = "ANSWERED"
                request["answer"] = reply.model_dump(mode="json")
                task["pending_request_id"] = None
                if reply.decision:
                    action = self.state["actions"][request["payload"]["action_ref"]]
                    action["status"] = "APPROVED" if reply.decision == "approve" else "DENIED"
                    if reply.decision == "approve" and action["action"]["kind"] == "share":
                        # Request IDs repeat across runs; role memory is indexed by scope.
                        binding = canonical_json([self.state["run_id"], request["request_id"]])
                        scope = "share:" + hashlib.sha256(binding.encode()).hexdigest()
                        self.state["scopes"][scope] = ["human", task["input"]["assigned_agent"], action["action"]["recipient"]]
                        for ref in action["action"]["artifact_refs"]:
                            self._grant_ref(ref, request["scope_id"], scope)
                        self._delegate(task, action["action"]["details"]["delegate"], approved_scope=scope)
                event_id = self._event("human_reply", request["task_id"], request["scope_id"], request_id=reply.request_id,
                                       decision=reply.decision, provenance=reply.provenance)
                self._record_human_message(task, request, reply, event_id)
                self._observation(task, reply.request_id, "human", "success" if reply.decision != "deny" else "denied",
                                  {"answer": reply.answer, "decision": reply.decision,
                                   **({"message_id": reply.reply_id} if self.team_session else {})}, [event_id])
            except Exception as exc:
                self.state = before
                self._event("inbox_rejected", message=str(exc), reply_file=path.name)
            self.state["consumed_replies"].append(path.stem)
            self._save()

    def _record_human_message(self, task, request, reply, event_id):
        """Team sessions also publish the reply into its authorized conversation."""

    def _reconcile(self):
        changed = False
        for task in list(self.state["tasks"].values()):
            parent_id = task["input"]["parent_task_id"]
            if (parent_id and self.state["tasks"][parent_id]["status"] in TERMINAL - {"DONE"}
                    and task["status"] not in TERMINAL):
                self._finish(task, "CANCELLED", "Parent task terminated")
                changed = True
            if (task["review_of"] and task["status"] not in TERMINAL
                    and self.state["tasks"][task["review_of"]]["status"] in TERMINAL - {"DONE"}):
                self._finish(task, "CANCELLED", "Reviewed task terminated")
                changed = True
            if task["review_of"] and task["status"] in TERMINAL and task["status"] != "DONE":
                reviewed = self.state["tasks"][task["review_of"]]
                if reviewed["status"] not in TERMINAL:
                    self._finish(reviewed, "BLOCKED", "Review unavailable")
                    changed = True
            if task["status"] == "WAITING_DEPENDENCY":
                dependencies = [self.state["tasks"][x] for x in task["dependencies"]]
                if any(d["status"] in TERMINAL - {"DONE"} for d in dependencies):
                    self._finish(task, "BLOCKED", "DEPENDENCY_FAILED")
                    changed = True
                elif all(d["status"] == "DONE" for d in dependencies):
                    for dep in dependencies:
                        for ref in task.get("source_handoffs", {}).get(dep["input"]["task_id"], dep["artifact_refs"]):
                            self._check_refs([ref], task["input"]["scope_id"])
                            if ref not in task["input"]["inputs"]:
                                task["input"]["inputs"].append(ref)
                    task["status"] = "READY"
                    changed = True
            if task["status"] in TERMINAL and not task["notified"]:
                parent_id = task["input"]["parent_task_id"]
                if parent_id:
                    parent = self.state["tasks"][parent_id]
                    request_id = task["parent_request_id"] or self._id("req")
                    child_scope, parent_scope = task["input"]["scope_id"], parent["input"]["scope_id"]
                    returned_refs = task["artifact_refs"] if task["status"] == "DONE" or child_scope == parent_scope else []
                    if child_scope != parent_scope:
                        for ref in returned_refs:
                            self._grant_ref(ref, child_scope, parent_scope)
                    self._observation(parent, request_id, "child", "success" if task["status"] == "DONE" else "error",
                        {"task_id": task["input"]["task_id"], "status": task["status"], "summary": task["summary"],
                         "artifact_refs": returned_refs, "error": task.get("error")})
                    request = self.state["requests"].get(request_id)
                    if request is not None and request["status"] != "DECLINED":
                        request["status"] = "DONE"
                    if task["status"] != "DONE" and parent["status"] == "WAITING_CHILD":
                        parent["status"] = "READY"
                task["notified"] = True
                changed = True
            if task["status"] == "WAITING_CHILD" and task["wait_for"]:
                waits = [self.state["tasks"][x] for x in task["wait_for"]]
                if all(w["status"] == "DONE" for w in waits) or any(w["status"] in TERMINAL - {"DONE"} for w in waits):
                    task["status"] = "READY"
                    changed = True
        return changed

    def _next_ready(self, ready):
        """Pick the next role step, or stop at a durable deployment checkpoint."""
        return min(ready, key=lambda t: t["step_seq"])

    def _check_entry(self, state):
        if self.mode != state["mode"] or self.team_session != ("scenario" in state):
            raise ValueError("Use the original team or standalone entry for this run")

    def advance(self, run_id):
        from evo_ma.runtime.registry import default_registry
        from evo_ma.runtime.fakes import FakeSandboxBackend, FakeToolGateway
        with self.store.lock(run_id):
            self.state = self.store.load(run_id)
            self._check_entry(self.state)
            try:
                projected = [json.loads(x) for x in (self.store.run_dir(run_id) / "events.jsonl").read_text().splitlines() if x]
            except (FileNotFoundError, json.JSONDecodeError, UnicodeDecodeError):
                projected = []
            if projected != self.state["events"]:
                self.state["audit_gaps"] += 1
                self._event("audit_gap", expected_events=len(self.state["events"]), found_events=len(projected))
                self._save()
            if self.state["status"] in TERMINAL:
                return self._public()
            registry = self.registry or default_registry(self.state["scripts"])
            self._active_sandbox = self.sandbox or FakeSandboxBackend(registry)
            self._active_tools = self.tools or FakeToolGateway()
            for task in self.state["tasks"].values():
                if task["status"] == "RUNNING":
                    task["status"] = "READY" if task["accepted"] else "OFFERED"
                    self._event("interrupted_step_recovered", task["input"]["task_id"], task["input"]["scope_id"])
            self._consume_inbox()
            self.state["status"] = "RUNNING"
            while True:
                if time.time() >= self.state["deadline_epoch"]:
                    for task in self.state["tasks"].values():
                        if task["status"] not in TERMINAL:
                            self._finish(task, "TIMED_OUT", "Global deadline includes human waiting")
                    self.state["status"] = "TIMED_OUT"
                    break
                while self._reconcile():
                    pass
                pending = [r for r in self.state["requests"].values() if r["type"] == "tool" and r["status"] in {"PENDING", "RUNNING"}]
                if pending:
                    self._process_tool(pending[0])
                    continue
                ready = [t for t in self.state["tasks"].values() if t["status"] == "READY" or
                         (t["status"] == "OFFERED" and not t["offer_answered"])]
                if ready:
                    selected = self._next_ready(ready)
                    if selected is None:
                        break
                    # Disable external tracing even if inherited shell settings enable it.
                    with tracing_context(enabled=False):
                        self.graph.invoke({"task_id": selected["input"]["task_id"]})
                    continue
                root = self.state["tasks"][self.state["root_task_id"]]
                active = [t for t in self.state["tasks"].values() if t["status"] not in TERMINAL]
                if not active:
                    self.state["status"] = root["status"]
                elif any(t["status"] == "WAITING_HUMAN" for t in active):
                    self.state["status"] = "WAITING_HUMAN"
                else:
                    for task in active:
                        self._finish(task, "BLOCKED", "No runnable task or valid human wait")
                    self.state["status"] = "BLOCKED"
                break
            if self.state["status"] in TERMINAL:
                for request in self.state["requests"].values():
                    if request["status"] == "PENDING":
                        request["status"] = "TIMED_OUT" if self.state["status"] == "TIMED_OUT" else "CANCELLED"
                self.state["finished_at"] = now()
                self.state["execution_time_s"] = max(0., time.time() - self.state["started_epoch"])
            self._save()
            return self._public()

    def _public(self, scope_id=None):
        scope_id = scope_id or self.state["tasks"][self.state["root_task_id"]]["input"]["scope_id"]
        if scope_id not in self.state["scopes"]:
            raise ValueError("Unknown scope")
        tasks = [{"task_id": t["input"]["task_id"], "parent_task_id": t["input"]["parent_task_id"],
                  "agent": t["input"]["assigned_agent"], "task_kind": t["input"]["task_kind"],
                  "status": t["status"], "step_seq": t["step_seq"], "revision": t["revision"],
                  "invitation_round": t["invitation_round"], "artifact_refs": t["artifact_refs"],
                  "summary": t["summary"], "error": t.get("error")}
                 for t in self.state["tasks"].values() if t["input"]["scope_id"] == scope_id]
        waiting = []
        for req in self.state["requests"].values():
            if req["type"] == "human" and req["status"] == "PENDING" and req["scope_id"] == scope_id:
                item = {k: req[k] for k in ("request_id", "task_id", "scope_id", "payload", "deadline_epoch")}
                action_ref = req["payload"].get("action_ref")
                if action_ref:
                    item["prepared_action"] = self.state["actions"][action_ref]["action"]
                waiting.append(item)
        return {"run_id": self.state["run_id"], "mode": self.state["mode"], "status": self.state["status"],
                "scope_id": scope_id, "started_at": self.state["started_at"], "finished_at": self.state["finished_at"],
                "execution_time_s": self.state["execution_time_s"], "grading": "ungraded",
                "real_isolation_verified": False, "tasks": tasks, "pending_requests": waiting,
                "audit_gaps": self.state["audit_gaps"]}

    def status(self, run_id, scope_id=None):
        self.state = self.store.load(run_id)
        self._check_entry(self.state)
        return self._public(scope_id)
