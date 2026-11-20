"""Connect the session CLI, bounded dispatcher, model and team-owned modules."""
from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

from evo_ma.agents.requirements import apply_human_update, requirement_fingerprint
from evo_ma.contracts import ArtifactRef, ExperienceProposal, Message, TaskInput, canonical_json
from evo_ma.providers import MockModelClient
from evo_ma.runtime.dispatcher import Dispatcher
from evo_ma.runtime.registry import default_registry
from evo_ma.runtime.store import StateStore
from .coordinator import ModelCoordinator, ModelPersona
from .gateway import PhaseToolGateway
from .model import TrustedModelClient
from .team import TeamBackend, build_team_registry


def _identity(run_id, value):
    return hashlib.sha256(canonical_json([run_id, value]).encode()).hexdigest()


def _publication(store, source_run_id, ref, scope):
    source = store.load(source_run_id)
    root = source["tasks"][source["root_task_id"]]
    key = f"{ref['artifact_id']}:{ref['version']}"
    manifest = source["artifacts"].get(key)
    if (source["status"] != "DONE" or root["input"]["scope_id"] != scope
            or ref not in root["artifact_refs"] or not manifest or manifest["ref"] != ref
            or scope not in manifest["scopes"] or manifest.get("artifact_io") != "gateway"):
        raise ValueError("Only the exact delivered artifact from this group may be opened")
    return deepcopy(manifest)


def _prompt_message(message):
    # Keep requester messages, free text and final findings. The full action
    # transcript remains available through team export and the source snapshot.
    if message.sender in {"human", "system"} or not message.message_id.startswith("history-"):
        return True
    _, _, body = message.content.partition("] ")
    try:
        past = json.loads(body)
    except ValueError:
        return True
    return not (isinstance(past, dict) and past.get("kind") in
                {"plan", "delegate", "accept", "tool", "ask_human"} and "payload" in past)


class TeamDispatcher(Dispatcher):
    """Each team run retains the common workflow and its own accounting boundary."""
    team_session = True

    def _initial_inputs(self, scope):
        seed = self.seed
        self.state.update(scenario=seed["scenario"], imported_artifacts=seed["prior"],
                          team_options=seed["options"], creation_digest=seed["digest"],
                          message_provenance={}, model_mode=self.mode)
        self.state["messages"] = [Message.model_validate(m).model_dump() for m in seed["messages"]]
        if any(m["scope_id"] != scope for m in self.state["messages"]):
            raise ValueError("Group history includes an unrelated scope")
        refs = []
        for previous in seed["prior"]:
            ref = ArtifactRef.model_validate(previous["ref"]).model_dump()
            manifest = _publication(self.store, previous["source_run_id"], ref, scope)
            self.tools.inspect(ref, scope)
            self.state["artifacts"][f"{ref['artifact_id']}:{ref['version']}"] = manifest
            refs.append(ref)
        return refs

    def _save(self):
        # First snapshot must include the attribution of the initiating post.
        if self.state.get("messages") and self.state.get("revision") == 0:
            first = self.state["messages"][-1]
            self.state["message_provenance"][first["message_id"]] = self.state["team_options"]["provenance"]
        super()._save()

    def _context(self, task):
        ctx = super()._context(task)
        inp = TaskInput.model_validate(task["input"])
        profile = self.state["scenario"]
        actor = next(a for a in profile["actors"] if a["slot"] == inp.assigned_agent)
        # Private/shared scopes do not inherit the original group's transcript.
        ctx.scenario = {**profile, **actor}
        ctx.messages = [m for m in ctx.messages if _prompt_message(m)]
        ctx.memories = self.tools.memory_for(inp.assigned_agent, inp.scope_id).retrieve(inp.goal, 3)
        return ctx

    def _say(self, task, content, provenance, message_id=None):
        inp = task["input"]
        message = Message(message_id=message_id or "msg-" + uuid4().hex, scope_id=inp["scope_id"],
                          sender=inp["assigned_agent"], content=content)
        self.state["messages"].append(message.model_dump())
        self.state["message_provenance"][message.message_id] = provenance

    def _apply(self, task, reply):
        kind, payload = reply["kind"], reply["payload"]
        if (self.mode == "real" and kind == "fail" and payload.get("error_code") == "MODEL_ERROR"
                and payload.get("recoverable") and not task.get("model_retry_used")):
            task["model_retry_used"] = True
            task["status"] = "READY"
            event = self._event("model_retry_scheduled", task["input"]["task_id"],
                                task["input"]["scope_id"], reason=payload["message"])
            self._observation(task, event, "error", "error", {"code": "MODEL_ERROR",
                "message": "Retry the interrupted decision with one concise JSON action."}, [event])
            return
        super()._apply(task, reply)
        # Public actions are part of the conversation; hidden step state is not.
        if kind == "tool":
            payload = {"tool_name": payload["tool_name"]}
        self._say(task, canonical_json({"kind": kind, "payload": payload}), "agent")

    def _needs_review(self, task, payload):
        # Team review checks versioned deliveries. Conversation-only submissions
        # and the final aggregation of previously reviewed children need no duplicate review.
        return (super()._needs_review(task, payload) and bool(payload["artifact_refs"])
                and task["input"]["assigned_agent"] != "reviewer" and not task["children"])

    def _record_human_message(self, task, request, reply, event_id):
        ctx = self._context(task)
        inp = TaskInput.model_validate(task["input"])
        content = reply.answer or f"{reply.decision}: {request['payload']['question']}"
        # Project the authenticated answer to the group and into B's requirement
        # bridge. Keep it attached to the question and identify proxy rehearsals.
        annotated = f"[{reply.provenance}] {request['payload']['question']} — {content}"
        updated, amended = apply_human_update(
            inp, ctx, message_id=reply.reply_id, content=annotated,
            expected_fingerprint=requirement_fingerprint(inp, ctx),
            acceptance=[*inp.acceptance, content] if reply.answer else None)
        task["input"] = updated.model_dump()
        self.state["messages"].append(amended.messages[-1].model_dump())
        self.state["message_provenance"][reply.reply_id] = reply.provenance
        record = amended.observations[-1].model_dump()
        record["evidence_event_ids"] = [event_id]
        task["observations"].append(record)
        if reply.answer:
            bound = self.tools.memory_for(inp.assigned_agent, inp.scope_id, task_id=inp.task_id,
                                          evidence_event_ids=[event_id], read_only=False)
            entry = bound.add_verified(ExperienceProposal(trigger=inp.goal,
                lesson=f"Requester clarified '{request['payload']['question']}': {reply.answer}",
                evidence_event_ids=[event_id]))
            self._event("memory_formed", inp.task_id, inp.scope_id, memory_id=entry.memory_id,
                        source_event_id=event_id, provenance=reply.provenance)

    def _process_tool(self, request):
        task = self.state["tasks"][request["task_id"]]
        self.tools.bind_task(TaskInput.model_validate(task["input"]), context=self._context(task))
        super()._process_tool(request)

    def _public(self, scope_id=None):
        view = super()._public(scope_id)
        actors = {a["slot"]: a["actor_id"] for a in self.state["scenario"]["actors"]}
        for task in view["tasks"]:
            task["canonical_agent"] = task["agent"]
            task["agent"] = actors[task["agent"]]
            task["inputs"] = self.state["tasks"][task["task_id"]]["input"]["inputs"]
        view["imported_artifacts"] = (self.state["imported_artifacts"]
                                      if view["scope_id"] == self.state["scenario"]["scope_id"] else [])
        return view


class TeamEngine:
    def __init__(self, settings):
        self.settings = settings
        self.store = StateStore(settings.data_dir)
        # One campaign allowance for this Linux account even if --data-dir or
        # session changes. The model client locks and reserves before network I/O.
        self.ledger = Path.home() / ".local/state/evo_ma/feng-phase2-model-calls.json"

    def _dispatcher(self, scenario, mode, options):
        if mode not in {"offline", "live"}:
            raise ValueError("Unknown team mode")
        real = mode == "live"
        gateway = PhaseToolGateway(self.settings.data_dir, network=real)
        model = (TrustedModelClient(replace(self.settings, mode="real"), self.ledger, max_calls=30)
                 if real else MockModelClient([]))
        registry = build_team_registry(ModelCoordinator(), ModelPersona(), actors=scenario["actors"])
        if options.get("scripts"):
            if real:
                raise ValueError("Live sessions cannot inject scripted actors")
            fixed = default_registry(options["scripts"])
            for slot in options["scripts"]:
                registry.register(slot, fixed.resolve(slot), replace=True)
        transport = "real" if real else "mock"
        return TeamDispatcher(self.settings.data_dir, registry=registry, tools=gateway,
                              sandbox=TeamBackend(registry, model, gateway, mode=transport), mode=transport)

    def create(self, *, run_id, goal, scenario, messages, prior_artifacts, mode, options):
        options = {"provenance": "human", **options}
        if options["provenance"] not in {"human", "proxy-rehearsal"}:
            raise ValueError("Unknown requester provenance")
        seed = dict(scenario=scenario, messages=messages, prior=prior_artifacts, options=options)
        seed["digest"] = _identity(run_id, [seed, goal, mode])
        try:
            existing = self.store.load(run_id)
        except FileNotFoundError:
            existing = None
        if existing is not None:
            if existing.get("creation_digest") != seed["digest"]:
                raise ValueError("Run ID already belongs to another post")
            return
        runtime = self._dispatcher(scenario, mode, options)
        runtime.seed = seed
        case = {"goal": goal, "scope_id": scenario["scope_id"], "mode": runtime.mode,
                "acceptance": options.get("acceptance", []), "review": options.get("review",False),
                "budget": options.get("budget", {})}
        runtime.create_run(case, run_id)

    def snapshot(self, run_id):
        return self.store.load(run_id)

    def _for_run(self, run_id):
        state = self.snapshot(run_id)
        return self._dispatcher(state["scenario"], "live" if state["mode"] == "real" else "offline",
                                state["team_options"])

    def advance(self, run_id):
        return self._for_run(run_id).advance(run_id)

    def reply(self, run_id, *, request_id, answer=None, decision=None, action_hash=None, provenance="human"):
        return self._for_run(run_id).enqueue_reply(run_id, request_id, answer=answer, decision=decision,
                                                   action_hash=action_hash, provenance=provenance)

    def artifact(self, source_run_id, ref, scope_id):
        ref = ArtifactRef.model_validate(ref).model_dump()
        _publication(self.store, source_run_id, ref, scope_id)
        return PhaseToolGateway(self.settings.data_dir).inspect(ref, scope_id)
