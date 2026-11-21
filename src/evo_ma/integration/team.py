"""Run registered teammate implementations against one authenticated, bounded task."""

from copy import deepcopy
import re
import time

from pydantic import ValidationError

from evo_ma.agents.researcher import ResearcherAgentV4
from evo_ma.agents.researcher.local_release import team_report_paths
from evo_ma.agents.reviewer import ReviewerAgentV4
from evo_ma.agents.reviewer.code_review import code_task
from evo_ma.contracts import (
    ROLES, AgentReply, AgentServices, ErrorInfo, ModelUsage, RoleExecutionRequest, RoleExecutionResult,
    ToolResult, canonical_json, validate_reply,
)
from evo_ma.runtime.fakes import _RoleDeadline, _RoleStepTimeout, _TimerUnavailable
from evo_ma.runtime.registry import AgentRegistry
from .coder import CODE_EVIDENCE_ERROR, TeamCoder


_SCHEMA = AgentReply.model_json_schema()
_OFFER_SCHEMA = {"type": "object", "required": ["kind", "payload"], "additionalProperties": False,
                 "properties": {"kind": {"enum": ["accept", "decline"]}, "payload": {"type": "object",
                     "properties": {"reason": {"type": "string"}}, "required": ["reason"],
                     "additionalProperties": False}}}
_REPLY_FIELDS = set(_SCHEMA["properties"]).union(
    *(section.get("properties", {}) for section in _SCHEMA.get("$defs", {}).values()))
_KNOWN_REASONS = {
    "review submissions require a reviewer review task": "Use result_type=answer for ordinary work. "
        "Formal verdicts require task_kind=review and the reviewer slot.",
    "review fields are only allowed with result_type=review": "Omit verdict, issues and "
        "reviewed_artifacts on an ordinary answer.",
    "review requires verdict, reviewed_artifacts and issues": "A formal review requires verdict, "
        "reviewed_artifacts and issues.",
    "review tasks must submit a review result": "Formal review tasks require result_type=review.",
    "reply task_id does not match the bound task": "Copy task.task_id into task_id.",
    "offer phase only allows accept or decline": "An offer requires kind=accept or kind=decline.",
    "accept and decline are only allowed in offer phase": "Use a work action after accepting an offer.",
    "only coordinator can issue plan": "Only the coordinator may issue a plan.",
    "self delegation is forbidden": "Delegate to a different role.",
    CODE_EVIDENCE_ERROR: CODE_EVIDENCE_ERROR,
}
_ERROR_TYPES = {"missing", "extra_forbidden", "literal_error", "list_type", "string_type",
                "string_too_short", "string_too_long", "string_pattern_mismatch", "int_type",
                "int_parsing", "bool_type", "dict_type", "model_type", "too_short", "too_long"}


def _contract_feedback(error):
    if not isinstance(error, ValidationError):
        return _KNOWN_REASONS.get(str(error), "Invalid specialist action. Check the task phase and AgentReply contract.")
    feedback = []
    for issue in error.errors(include_input=False, include_context=False, include_url=False):
        reason = _KNOWN_REASONS.get(issue["msg"].removeprefix("Value error, "))
        if reason is None:
            # Unknown keys, custom validator messages and pydantic input/context
            # can contain model or user text. Project only public schema fields.
            path = ".".join(part for part in issue["loc"] if isinstance(part, str) and part in _REPLY_FIELDS)
            label = issue["type"] if issue["type"] in _ERROR_TYPES else "invalid_value"
            reason = f"{path or 'AgentReply'} ({label})"
        if reason not in feedback:
            feedback.append(reason)
        if len(feedback) == 4:
            break
    return "Check the AgentReply contract. " + "; ".join(feedback)


class _ScenarioReviewer(ReviewerAgentV4):
    """Formal version review uses B's reviewer; ordinary assignments use the actor's persona."""
    snapshot_tests = True

    def __init__(self, persona, *, source_mode):
        super().__init__(source_mode=source_mode, quote_preflight=True)
        self.persona = persona

    def step(self, task, context, services):
        if task.task_kind == "review":
            return super().step(task, context, services)
        return self.persona.step(task, context, services)


def build_team_registry(coordinator, persona, *, actors=None, source_mode="web"):
    """Only profile declarations selected during trusted startup choose implementations."""
    specialists = {
        "coordinator": coordinator,
        "researcher": ResearcherAgentV4(source_mode=source_mode, proposal_audit=source_mode == "local_only"),
        "coder": TeamCoder(),
        "reviewer": _ScenarioReviewer(persona, source_mode=source_mode),
    }
    selected = {row["slot"]: row["implementation"] for row in actors} if actors else {}
    if actors and (set(selected) != set(specialists) or len(actors) != len(specialists)):
        raise ValueError("A team requires exactly one assignment to each of the four slots.")
    registry = AgentRegistry()
    for slot, specialist in specialists.items():
        implementation = selected.get(slot, slot)
        if implementation == slot:
            registry.register(slot, specialist)
        elif implementation == "persona" and slot != "coordinator":
            registry.register(slot, persona)
        else:
            raise ValueError("A role implementation is not compatible with this protocol slot.")
    return registry


def model_transport_failure(model, result, execution_id):
    """Capture the controller transport marker while handling this exact call's response."""
    if result.ok or result.provider != "hkgai" or result.usage.calls < 1 or result.error is None:
        return None
    marker = getattr(model, "last_transport_error", None)
    if not isinstance(marker, str):
        return None
    expected = {"TIMEOUT"} if marker == "timeout" else {"MODEL_ERROR"}
    if marker == "output_truncated":
        expected.add("BUDGET_EXCEEDED")
    known = {"timeout", "output_truncated", "transport_error", "protocol_error", "invalid_json"}
    if result.error.code not in expected or (marker not in known and not re.fullmatch(r"http_[1-5][0-9]{2}", marker)):
        return None
    return {"source": "model_transport", "provider": result.provider, "error_code": result.error.code,
            "cause": marker, "execution_id": execution_id}


class _BoundModel:
    """Decorate specialist prompts with the selected scenario and meter this step only."""
    def __init__(self, model, request, tools):
        self.model = model
        self.request = request
        self.tools = tools
        self.usage = ModelUsage()
        self.material_specialist = False
        self.failure = None

    def generate_json(self, messages, schema, budget):
        # The author's critic and the reviewer's evidence checks have their own
        # schemas and bounded prompts. They do not speak or act as a team member.
        if schema.get("title") == _SCHEMA["title"]:
            task, context = self.request.task, self.request.context
            if context.phase == "offer" and task.assigned_agent in {"researcher", "reviewer"}:
                # Negotiate the assignment before sending work instructions, source
                # content, or a draft to critique. The agent still chooses its reply.
                schema = _OFFER_SCHEMA
                actor = next((row for row in context.scenario.get("actors", [])
                              if row["slot"] == task.assigned_agent), {})
                actor_id = context.scenario.get("actor_id", task.assigned_agent)
                if actor and actor.get("actor_id") != actor_id:
                    raise ValueError("Inconsistent scenario identity.")
                assignment = {"actor_id": actor_id,
                              "instructions": context.scenario.get("instructions", actor.get("instructions", ""))}
                messages = [{"role": "system", "content": "Decide whether to take this assignment. "
                             "Choose accept for work within your role or decline with a reason. "
                             "Return only kind and payload.reason. Work starts after acceptance. "
                             "Assigned classroom role: " + canonical_json(assignment)},
                            {"role": "user", "content": {"role": task.assigned_agent, "goal": task.goal,
                             "acceptance": task.acceptance, "assigned_file_count": len(task.inputs),
                             "task_kind": task.task_kind, "tools": self.tools}}]
            else:
                messages = self._actor_messages(messages)
        response = self.model.generate_json(messages, schema, budget)
        self.failure = model_transport_failure(self.model, response, self.request.execution_id)
        if (schema is _OFFER_SCHEMA and response.ok and isinstance(response.content, dict)
                and set(response.content) == {"kind", "payload"}):
            response = response.model_copy(update={"content": {**response.content,
                "task_id": self.request.task.task_id, "resume_state": deepcopy(self.request.context.resume_state)}})
        self.usage = ModelUsage(**{name: getattr(self.usage, name) + value
                                   for name, value in response.usage.model_dump().items()})
        return response

    def _actor_messages(self, messages):
        task, context = self.request.task, self.request.context
        scenario = getattr(context, "scenario", {})
        actor_id = scenario.get("actor_id", task.assigned_agent)
        actors = scenario.get("actors", [])
        actor = next((row for row in actors if row["slot"] == task.assigned_agent), {})
        if actor and actor.get("actor_id") != actor_id:
            raise ValueError("Inconsistent scenario identity.")
        if self.material_specialist:
            # The v5.1 role already specifies its allowed actions, source reads,
            # and vetted write/review sequence. Only add the active teacher role.
            instructions = scenario.get("instructions", actor.get("instructions", ""))
            first, *rest = messages
            content = first["content"]
            if instructions:
                content += "\nAssigned classroom role: " + canonical_json({"actor": actor_id, "instructions": instructions})
            if task.assigned_agent == "researcher":
                content += ("\nFor a new report use files.write with mode=create. Use the requested "
                            "output filename, or research.md when the task leaves it unspecified. "
                            "To revise an existing report, use mode=update and its last verified expected_sha256.")
                if task.parent_task_id:
                    content += (" Your bound task.goal and task.acceptance define this delegated report. "
                                "The original requester prompt is a source of facts and team context. "
                                "Leave implementation, execution and formal QA to the assigned specialists. "
                                "Provide the evidence, interpretation or documented examples your task requests.")
            return [{**first, "content": content}, *rest]
        roster = [{"actor_id": row["actor_id"], "slot": row["slot"], "name": row.get("name", "")} for row in actors]
        header = ("You are the assigned member of this group. Teacher role and team mapping: "
                  + canonical_json({"actor_id": actor_id, "slot": task.assigned_agent,
                      "instructions": scenario.get("instructions", actor.get("instructions", "")),
                      "actors": roster})
                  + ". Role IDs in v1 protocol target fields use the listed internal slot. "
                    "Act only on your task and authorized evidence. Available tools: "
                  + ", ".join(self.tools) + ". Read assigned artifacts with files.read({artifact_ref: <exact ref>}). "
                    "A successful export yields one immutable reference per file."
                    " Plain data deliverables can be inspected directly and submitted with their receipts.")
        if "artifacts.export" in self.tools:
            header += ' Export workspace files with artifacts.export({"paths":["relative/name.md"]}).'
        if task.assigned_agent in {"coder", "reviewer"}:
            header += (" Code execution applies only to authorized immutable snapshots." if "code.test" in self.tools
                       else " This actor has no execution receipt; label inspection-only findings accordingly.")
        if "git.prepare" in self.tools:
            header += (' Prepare a publication with git.prepare({"artifact_refs":[<exact ref>]}). The controller '
                       'will request human approval. Only after it is granted, call git.publish with its action_ref.')
        scoped = list(messages)
        if scoped and scoped[0].get("role") == "system" and isinstance(scoped[0].get("content"), str):
            scoped[0] = {**scoped[0], "content": header + "\n\n" + scoped[0]["content"]}
        else:
            scoped.insert(0, {"role": "system", "content": header})
        # C's prompt otherwise lacks the group messages and its private step observations
        # only cover this task. Leave the teammate's public v1 payload untouched.
        for index, msg in enumerate(scoped):
            if msg.get("role") == "user" and isinstance(msg.get("content"), dict) and "task" in msg["content"]:
                scoped[index] = {**msg, "content": {**msg["content"],
                    "group_messages": [m.model_dump(mode="json") for m in context.messages]}}
        return scoped


class TeamBackend:
    """Execute fixed team Python in the controller process; this grants no OS isolation."""
    isolation_verified = False

    def __init__(self, registry, model, gateway, *, mode, coordinator_catalogs=None):
        if mode not in {"mock", "real"}:
            raise ValueError("Unknown model transport mode.")
        self.registry, self.model, self.gateway, self.mode = registry, model, gateway, mode
        self.coordinator_catalogs = coordinator_catalogs
        self.cancelled = set()
        self.last_model_failure = None

    def run_role(self, request):
        self.last_model_failure = None
        started = time.monotonic()
        request = RoleExecutionRequest.model_validate(request)
        task, context = request.task, request.context
        catalog = self.gateway.catalog(task.assigned_agent)
        model = _BoundModel(self.model, request, catalog)
        def outcome(reply=None, code=None, message=None):
            return RoleExecutionResult(execution_id=request.execution_id, mode=self.mode,
                ok=code is None, reply=reply, error=ErrorInfo(code=code, message=message) if code else None,
                usage=model.usage, elapsed_ms=(time.monotonic()-started)*1000)
        if request.mode != self.mode:
            return outcome(code="PERMISSION_DENIED", message="Controller/worker transport modes differ.")
        if request.execution_id in self.cancelled:
            return outcome(code="TIMEOUT", message="Role step cancelled.")
        if any(msg.scope_id != task.scope_id for msg in context.messages) or any(
                entry.owner_agent != task.assigned_agent or entry.scope_id != task.scope_id for entry in context.memories):
            return outcome(code="PERMISSION_DENIED", message="Task context crossed an identity or scope.")
        remaining = min(120.0, context.remaining_budget.remaining_seconds)
        if remaining <= 0 or context.remaining_budget.steps_remaining <= 0:
            return outcome(code="BUDGET_EXCEEDED", message="Role step has exhausted its budget.")
        try:
            self.gateway.bind_task(task, context=context)
            with _RoleDeadline(remaining):
                agent = self.registry.resolve(task.assigned_agent)
                model.material_specialist = getattr(agent, "source_mode", None) == "local_only" and (
                    isinstance(agent, ResearcherAgentV4) or isinstance(agent, ReviewerAgentV4) and task.task_kind == "review")
                role_context = context
                if task.assigned_agent == "coordinator":
                    slots = context.scenario.get("participants", ROLES)
                    catalogs = self.coordinator_catalogs
                    if catalogs is None:
                        catalogs = {slot: self.gateway.catalog(slot) for slot in ROLES if slot in slots}
                    role_context = context.model_copy(update={"scenario": {**context.scenario,
                                                                           "team_tool_access": catalogs}})
                if model.material_specialist:
                    # Keep authenticated source bindings available to local_material_context.
                    # Other members' assignments and group routing do not belong in the
                    # specialist's cached decision packet or in independent critic calls.
                    bindings = {key: context.scenario[key] for key in
                                ("supplied_assignment", "delivered_source_receipts") if key in context.scenario}
                    if task.assigned_agent == "researcher":
                        bindings["team_report_paths"] = team_report_paths(task, context)
                    elif task.task_kind == "review" and code_task(task) and context.scenario.get("require_reviewed_code") is True:
                        bindings["require_reviewed_code"] = True
                    role_context = context.model_copy(update={"scenario": bindings})
                services = AgentServices(model=model, memories=deepcopy(context.memories), tool_catalog=catalog)
                reply = validate_reply(agent.step(task, role_context, services), task, context)
            if time.monotonic()-started > remaining:
                return outcome(code="TIMEOUT", message="Role step exceeded its deadline.")
            self.last_model_failure = model.failure
            return outcome(reply=reply)
        except (_RoleStepTimeout, TimeoutError):
            return outcome(code="TIMEOUT", message="Role step exceeded its deadline.")
        except _TimerUnavailable:
            return outcome(code="SANDBOX_UNAVAILABLE", message="Role deadline timer is unavailable.")
        except ValueError as error:
            return outcome(code="INVALID_REPLY", message=_contract_feedback(error))
        except Exception as error:
            return outcome(code="INVALID_REPLY", message=f"Invalid specialist step ({type(error).__name__}).")

    def run_code(self, request):
        return ToolResult(request_id=request.request_id, ok=False,
            error=ErrorInfo(code="SANDBOX_UNAVAILABLE", message="No verified code runner is configured."))

    def cancel(self, execution_id):
        self.cancelled.add(execution_id)
        return True
