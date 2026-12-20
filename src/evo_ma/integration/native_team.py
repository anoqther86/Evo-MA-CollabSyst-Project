"""Persistent instructor-defined teams. Actor IDs own their work, grants and experience."""
from __future__ import annotations
from contextlib import nullcontext

import hashlib
import json
import time
from pathlib import Path
from uuid import uuid4

from evo_ma.contracts import Budget, canonical_json
from evo_ma.runtime.store import atomic_json, safe_id
from . import native_amendment, native_file_actions, native_work, native_recovery, native_skills, native_workflow
from . import native_git, native_version_dispute, native_dependency_repair, native_criteria, native_handoff
from . import native_batch, native_response, native_revision, native_preflight, native_compact
from .native_io import WorkspaceFileMissing
from . import native_questions, native_evidence, native_review_packet, native_review_versions
from . import native_clarification
from . import native_memory, native_editions, native_record
from . import feedback_draft as drafts
from .model import TrustedModelClient
from . import native_action_repair
from .native_exports import exported_drafts, exported_output, feedback_base, ready_exports, retain_legacy_exports
from .native_space import NativeSpace, archived_handoff
from .native_signoff import assigned_reviews, current_submission, override_offer, reviewed_scope_files
from .public_files import public_name
from .session import _locked
from .task_sources import effective_source_mode, restricted_sources

MAX_GROUP_SECONDS = 600
DELEGATE_ROUTINE = ("The requester delegates routine choices to this team. Ask only when a material decision "
                    "requires their input. The requester retains final sign-off.")


def digest(value):
    return hashlib.sha256(canonical_json(value).encode()).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def log(run, event, **fields):
    run["events"].append({"event":event, "time":time.time(), **fields})


def by_id(orders, key):
    return next(x for x in orders if x["id"] == key)


def blocked_plan(run):
    if run["status"] != "BLOCKED" or run["orders"]:
        return False
    # Older groups retained the error but discarded the plan that failed validation.
    return run.get("rejected_plan") is not None or run.get("error", "").startswith(
        "Missing a producer and independent review for ")


def documents(refs):
    return [{"name":r["name"], "ref":r, **public_name(r["name"], r)} for r in refs]


def text_schema(title, fields):
    return {"title":title, "type":"object", "properties":fields, "required":list(fields),
            "additionalProperties":False}


def lookup_handoff(order, on_omitted=None):
    """Only page bodies actually opened by this member become source material."""
    pages = {}
    attempted = False
    for observation in order["observations"]:
        if observation["tool"] not in {"search.query", "search.fetch"}:
            continue
        attempted = True
        result = observation["result"]
        if (observation["tool"] == "search.fetch" and result.get("ok") and result.get("body_fetched")
                and result.get("url") and result.get("text", "").strip()):
            pages[(result["url"], result.get("offset", 0), result["text"])] = result
    if not pages:
        reason = "Lookup yielded no readable page." if attempted else "No page was looked up."
        return reason + " No public fact has been verified for this request."

    # Spend the shared text budget on complete short pages first. A single long
    # page can use the balance without crowding out the other sources.
    available = 48 * 1024
    lengths = {key:len(key[2].encode("utf-8")) for key in pages}
    budgets = {}
    for index, key in enumerate(sorted(pages, key=lengths.get)):
        budgets[key] = min(lengths[key], available // (len(pages) - index))
        available -= budgets[key]
    sections = ["Opened source material. Check which claims each passage supports."]
    for key, result in pages.items():
        url, start, body = key
        meta = f"{url}\nAccess time: {result.get('retrieved_at') or 'unrecorded'}; fetched text range [{start}, {start + len(body)})."
        if result.get("next_offset") is not None:
            meta += f" Next page-text offset: {result['next_offset']}."
        elif result.get("raw_truncated") or result.get("upstream_truncated") or result.get("truncated"):
            meta += " Upstream retrieval was limited."
        if budgets[key] < lengths[key]:
            data = body.encode("utf-8")
            half = budgets[key] // 2
            head = data[:half].decode("utf-8", errors="ignore")
            tail = data[len(data) - (budgets[key] - half):].decode("utf-8", errors="ignore")
            if on_omitted is not None:
                on_omitted(result, start + len(head), body[len(head):len(body)-len(tail)])
            body = f"{head}\n\n[Handoff omitted range [{start + len(head)}, {start + len(body) - len(tail)}).]\n\n{tail}"
        sections.append(meta + "\n" + body)
    return "\n\n".join(sections)


class ModelDecisionError(ValueError):
    """A decision failed validation before the host dispatched any action."""

    def __init__(self, message, *, proposal=None):
        super().__init__(message)
        self.proposal = proposal


def checked(operation, *args, **kwargs):
    try:
        return operation(*args, **kwargs)
    except native_work.InvalidWorkPlan as exc:
        raise ModelDecisionError(str(exc), proposal=exc.proposal) from exc
    except (ValueError, KeyError, TypeError) as exc:
        raise ModelDecisionError(str(exc)) from exc


class NativeTeam:
    def __init__(self, settings, session_id, *, publication_target=None):
        self.publication_target = publication_target
        self.settings = settings
        self.session_id = safe_id(session_id)
        self.directory = settings.data_dir / "sessions" / self.session_id
        if self.directory.is_symlink():
            raise ValueError("Invalid team directory")
        self.path = self.directory / "session.json"
        self._space = None
        self._client = None
        self._work_gate = None
        self.ledger_path = self.directory / "model-calls.json"

    def create(self, roster, queue, count, seconds, mode, source_mode, revisions, clarifications):
        if count is not None and (count < 1 or (queue and count != len(queue))):
            raise ValueError("The announced number of tasks must match the packet")
        if seconds is None:
            seconds = MAX_GROUP_SECONDS
        if type(seconds) is not int or seconds <= 0 or min(revisions, clarifications) < 0:
            raise ValueError("Invalid workflow limit")
        seconds = min(seconds, MAX_GROUP_SECONDS)
        with _locked(self.directory):
            if self.path.exists():
                raise ValueError("A team with this session ID already exists")
            s = {"runtime":"prompt-native", "session_id":self.session_id, **roster, "mode":mode,
                 "screen_questions":mode == "live",
                 "proactive_clarification":mode == "live",
                 "source_mode":source_mode, "task_queue":queue, "task_count":count or len(queue) or None,
                 "seconds":seconds, "deadline":None, "max_revisions":revisions, "max_clarifications":clarifications,
                 "wall_clock":True, "created_at":time.time(), "runs":[], "memories":{}, "receipts":{}}
            if mode == "live" and self.settings.provider:
                from .native_provider import checked_base_url
                s["model_provider"] = self.settings.provider
                s["model_name"] = self.settings.model
                s["model_base_url"] = checked_base_url(self.settings)
            space = self.space(s)
            if space.worker is not None:
                s["workspace_launcher"] = str(space.worker.resolve())
            atomic_json(self.path, s)
        return self.view(s)

    def space(self, s):
        if self._space is None:
            runner = None
            if self.settings.code_runner_socket:
                from .code_runner import VerifiedCodeRunner
                runner = VerifiedCodeRunner.connect(self.settings.code_runner_socket)
            self._space = NativeSpace(self.settings.data_dir, self.session_id,
                [a["actor_id"] for a in s["actors"]], launcher=self.settings.team_role_launcher,
                offline=s["mode"] == "offline", source_mode=s["source_mode"], code_runner=runner)
        if s.get("workspace_launcher") and (self._space.worker is None or
                str(self._space.worker.resolve()) != s["workspace_launcher"]):
            raise ValueError("Use the deployment that owns the private workspaces of this group")
        return self._space

    def actor(self, s, ident):
        actor = next((a for a in s["actors"] if a["actor_id"] == ident), None)
        if actor is None:
            raise ValueError("Unknown classroom actor")
        return actor

    def archived_file(self, ref):
        return archived_handoff(self.settings.data_dir, self.session_id, ref)

    def draft_folder(self, run):
        return self.directory / "updates" / safe_id(run["run_id"])

    def work_time(self, run, now=None):
        now = time.time() if now is None else now
        if run.get("wall_clock"):
            return now
        # Archived groups retain their original allocation and draft pause policy.
        return now - drafts.paused_seconds(drafts.intervals(self.draft_folder(run)), now)

    @staticmethod
    def _expired(run, now=None):
        return run.get("wall_clock") and (time.time() if now is None else now) >= run["deadline"]

    def _tool_timeout(self, state, run):
        left = (run.get("deadline") or state["deadline"]) - self.work_time(run)
        if run.get("wall_clock") and left < 1:
            raise TimeoutError("Less than one second remains for this tool.")
        return max(1, min(30, left))

    def pending_instructions(self, run):
        folder = self.draft_folder(run)
        applied = set(run.get("update_ids", ()))
        return [r for r in drafts.updates(folder, drafts.intervals(folder)) if r["id"] not in applied]

    def _workspace_call(self, run, operation, *args, **kwargs):
        """Opening inputs or publishing a file can launch a slow member process."""
        gate = self._work_gate
        if self._expired(run):
            raise TimeoutError("This task's working time has expired.")
        with gate.outside() if gate else nullcontext():
            result = operation(*args, **kwargs)
        if self._expired(run):
            raise TimeoutError("This task's working time expired during the workspace operation.")
        if gate and drafts.active(drafts.intervals(gate.folder)):
            if gate.decision:
                run["deferred_decision"] = gate.decision
            raise drafts.ComposingFeedback
        return result

    def compose(self, rid, action, draft_id=None, message="", *, base_ref=None):
        folder = self.directory / "updates" / safe_id(rid)
        with _locked(folder, wait=True):
            state = read(self.path)
            run = state["runs"][-1] if state["runs"] else None
            if not run or run["run_id"] != rid:
                raise ValueError("Choose the current task to edit feedback.")
            rows = drafts.intervals(folder)
            now = time.time()
            if action == "submit" and self._expired(run, now):
                raise ValueError("The deadline passed. Cancel this draft to inspect the existing results.")
            if action == "begin" and (run["status"] in {"SIGNED","REJECTED","CONTINUED_UNSIGNED","TIMED_OUT"}
                    or self.work_time(run, now) >= (run.get("deadline") or state["deadline"])):
                raise ValueError("Feedback can be edited while the task is open and has working time remaining.")
            if base_ref and action != "begin":
                raise ValueError("Choose a base version when opening the feedback draft.")
            drafts.change(folder, rows, action, rid, draft_id, message, now, base=feedback_base(run, base_ref))
        from .native_cli import status
        return status(self)

    def decision(self, s, run, *, private=False):
        def generate(messages, schema):
            request_messages = messages
            clock = s["runs"][-1] if private and s.get("runs") else run
            if private and clock.get("status") in {"SIGNED","REJECTED","CONTINUED_UNSIGNED"}:
                clock = {}
            if self._expired(clock):
                raise TimeoutError("This task's working time has expired.")
            gate = None if private else self._work_gate
            key = digest([messages, schema]) if gate else None
            cached = run.pop("deferred_decision", None) if gate else None
            if cached and cached["key"] == key:
                gate.decision = cached
                return cached["content"]
            if s["mode"] == "offline":
                scripted = run.get("script", [])
                if not scripted:
                    raise ValueError("Offline decision sequence exhausted")
                response = scripted.pop(0)
                if not private:
                    native_record.record(run, schema, messages, response)
                if gate:
                    gate.decision = {"key":key,"content":response}
                return response
            if self._client is None:
                from .native_provider import group_settings
                settings = group_settings(self.settings, s, self.ledger_path)
                self._client = TrustedModelClient(settings, self.ledger_path)
            deadline = run.get("deadline") or s["deadline"]
            left = 60 if private else min(deadline,s["deadline"]) - self.work_time(run)
            if left <= 0:
                raise TimeoutError("This task's working time has expired.")
            if not private and schema.get("title") in {"WorkPlan", "ClassroomWorkAction"}:
                # Keep the ticking clock outside the key for a decision deferred by the requester.
                packet = json.loads(messages[-1]["content"])
                current_files = {r["name"] for order in run["orders"]
                                 for r in [*order.get("files", []), *order.get("received_files", {}).values()]}
                packet["work_progress"] = {
                    "task_allowance_s":round(deadline - run["started_at"]),
                    "task_remaining_s":max(0, int(left)),
                    "group_remaining_s":max(0, int(left + s["deadline"] - deadline)),
                    "later_tasks":s["task_count"] - run["task_number"] if s["task_count"] else None,
                    "orders_remaining":sum(o["status"] != "done" for o in run["orders"]),
                    "products_awaiting_submission":[n for n in run["deliverables"] if n not in current_files]}
                if schema.get("title") == "ClassroomWorkAction":
                    from .native_review_packet import assignment_scope, clock_relations, identifier_risks
                    if risks := identifier_risks(run.get("goal","")):
                        packet["possible_identifier_joins"] = risks
                    if relations := clock_relations(run.get("goal","")):
                        packet["clock_comparison"] = relations
                    if scope := assignment_scope(run, packet, current_files):
                        packet["review_scope"] = scope
                    assigned = packet.get("leader_order", {}).get("outputs", [])
                    others = [n for n in packet["work_progress"]["products_awaiting_submission"]
                              if n not in assigned]
                    if others:
                        packet["work_progress"]["separately_commissioned"] = {
                            "names": others,
                            "scope": "These pending products are outside your current assignment. "
                            "Do not create them or reject current inputs solely because a later order is pending. "
                            "Report a genuinely missing prerequisite to the Leader. Check your own targets fully."}
                if schema.get("title") == "ClassroomWorkAction" and packet.get("leader_order", {}).get("outputs"):
                    packet["edition_limits"] = native_revision.limits(run)
                    if writing := native_revision.guidance(packet):
                        packet["length_guidance"] = writing
                schema = native_response.shape(packet, schema, retry=bool(run.get("split_response") or
                    (run.get("decision_retry") and packet.get("review_targets"))))
                if schema.get("title")=="ClassroomWorkAction" and packet.get("numeric_preview") and (
                        packet.get("leader_order",{}).get("capability")=="produce"
                        and not packet.get("tool_observations") and not run.get("decision_retry")):
                    packet["next_response"]=("If a private choice is missing ask now. For a calculation, select "
                        "one scenario, at most twelve operations. Output ONLY 1-3 names from first elements of "
                        "actual operations. pct(amount,rate) applies a percentage, mul is for unscaled values. "
                        "Compute signed changes and charge costs on each applicable transition. Before authoring numerical "
                        "results run one small numeric_preview for the hardest derived amount using literal_inputs. "
                        "Check changes from the original state, units and time order. Use code.run for a model script.")
                if schema.get("title")=="WorkPlan" and packet.get("planning_strategy"):
                    log(run,"planning_strategy_selected",methods=[h["method"] for h in
                        packet["planning_strategy"]["constraints"]])
                if schema.get("title") in ("ClassroomWorkAction","WorkPlan"):
                    packet,schema,savings=native_compact.compact(packet,schema,messages[0]["content"])
                    if savings:
                        log(run,"outbound_compacted",**savings)
                messages = [*messages[:-1], {**messages[-1], "content":canonical_json(packet)}]
            if not private and messages and isinstance(messages[-1].get("content"),str):
                from .native_message_budget import NUMERIC,compact_numeric
                if schema.get("title") in NUMERIC:
                    reduced,schema,savings=compact_numeric(json.loads(messages[-1]["content"]),schema,messages[0]["content"])
                    if savings:
                        log(run,"outbound_compacted",**savings)
                        messages=[*messages[:-1],{**messages[-1],"content":canonical_json(reduced)}]
            if not private and run.get("run_id"):
                from .room_conversation import history as room_history
                turns = [t for t in room_history(self) if t["run_id"] == run["run_id"]][-3:]
                if turns:
                    context = [{"speaker":t["actor_id"], "question":t["question"][:800],
                                "answer":t["answer"][:1000]} for t in turns]
                    messages = [*messages, {"role":"user","content":{"public_group_conversation":context,
                        "purpose":"Discussion context only. The current work order and confirmed requirements still govern the work."}}]
            retrying_plan = not private and schema.get("title") == "WorkPlan" and run.get("compact_plan_retry")
            if not private and (note := run.get("decision_retry")):
                if schema.get("title") == "WorkPlan" and run.get("rejected_plan") is not None:
                    correction = {"validation_feedback":note[:2000], "previous_order_structure":run["rejected_plan"],
                                  "instruction":"Repair the indicated assignments and return a complete valid plan. "
                                  "Preserve unaffected assignments and the requester's actual deliverables. "
                                  "The previous structure was rejected and no orders from it were dispatched."}
                elif retrying_plan:
                    correction = ("No complete proposal was received. Return a smaller complete action. "
                                  "Provide a minimal complete plan with independent checking now.")
                else:
                    correction = ("Correct the previous decision format or work order. "
                                  "Keep the original requirement and permissions. Validation feedback: "+note[:800])
                messages = [*messages, {"role":"user", "content":correction}]
            producing = any(branch.get("title") == "Submit" for branch in schema.get("oneOf", []))
            # A large structured review can need the same window as a plan retry.
            school = s.get("model_provider") == "hkgai"
            extended = school and schema.get("title") in {"WorkPlan", "ClassroomWorkAction"}
            window = min(left, 90 if producing or schema.get("title") in {"ScenarioModel","Equations"} else 75 if retrying_plan or extended else 45)
            if clock.get("wall_clock"):
                # Charge prompt construction, public/private discussion, explanations and retries.
                window = min(window, clock["deadline"] - time.time())
                if window <= 0:
                    raise TimeoutError("This task's working time has expired.")
            with gate.outside() if gate else nullcontext():
                result = self._client.generate_json(messages, schema, Budget(steps_remaining=1, remaining_seconds=window))
            if not private and result.ok and isinstance(result.content, dict):
                native_record.record(run, schema, request_messages, result.content)
            if self._expired(clock):
                raise TimeoutError("This task's working time expired during the model decision.")
            if gate and drafts.active(drafts.intervals(gate.folder)):
                if result.ok and isinstance(result.content, dict):
                    run["deferred_decision"] = {"key":key,"content":result.content}
                raise drafts.ComposingFeedback
            if not result.ok or not isinstance(result.content, dict):
                failure = getattr(self._client, "last_transport_error", None)
                if (not private and failure == "timeout" and run.get("validation_repair")
                        and getattr(self._client, "last_timeout_phase", None) == "ConnectTimeout"
                        and schema.get("title") in {"WorkPlan", "ClassroomWorkAction"}):
                    run["connect_retry_due"] = True
                if failure and failure.startswith("invalid_model_json:"):
                    message = f"Completed model decision was invalid ({failure}). Return one JSON object."
                    if producing and not private and schema.get("title")=="ClassroomWorkAction":
                        job = packet.get("leader_order", {})
                        files = packet.get("file_access", {})
                        outputs = job.get("outputs", [])
                        ready = files.get("ready_exports", [])
                        pending = [name for name in outputs if name not in ready]
                        if pending:
                            name = pending[0]
                            message += (f" Author {job.get('actor_id','')}: work on {name} only. Keep previous "
                                        "exports. Use one files.write action for one short section with properly "
                                        "escaped JSON text. For an existing draft continue with its exact "
                                        "draft_hashes entry as append_after_sha256, or export it if complete. "
                                        "Submit ready exports via use_exports.")
                        else:
                            message += " Submit your existing ready exports with use_exports."
                    raise ModelDecisionError(message)
                if failure == "output_truncated":
                    if not private and schema.get("title") == "WorkPlan" and not run.get("rejected_plan"):
                        run["compact_plan_retry"] = True
                        run["plan_truncated"] = True
                    if not private and schema.get("title") == "ClassroomWorkAction":
                        if run.get("decision_retry") and not run.get("split_response"):
                            run["size_retry_due"] = True
                        run["split_response"] = True
                    raise ModelDecisionError(native_response.correction(schema))
                if not private and schema.get("title") == "WorkPlan" and failure == "timeout":
                    if not run.get("decision_retry") and not run.get("rejected_plan"):
                        run["compact_plan_retry"] = True
                    raise ModelDecisionError("The provider timed out before returning the Leader's plan. "
                                             "No work orders were dispatched.")
                if failure in {"timeout", "transport_error", "http_502", "http_503", "http_504"}:
                    raise ModelDecisionError(f"The provider failed to return a response ({failure}). "
                        "Retry once within this task's working time. For large authored files, return a compact "
                        "implementation or stage a smaller complete section with files.write.")
                if (failure and failure.startswith("http_")) or getattr(result.error, "code", None) == "BUDGET_EXCEEDED":
                    raise RuntimeError("Model service unavailable: " + str(result.error))
                raise ValueError("Model did not return a valid decision: " + str(result.error))
            if not private and self.work_time(run) >= deadline:
                raise TimeoutError("This task's working time expired during the model decision.")
            if gate:
                gate.decision = {"key":key,"content":result.content}
            return result.content
        return generate

    def view(self, s, *, history=False):
        from .room_conversation import history as room_history
        base = {key:s[key] for key in ("runtime","session_id","mode","source_mode","leader_id","actors","task_count")}
        conversation = room_history(self)
        if conversation:
            base["chat"] = conversation if history else conversation[-12:]
        base.update(recognition=s["recognition"],leader_evidence=s["leader_evidence"])
        base["status"] = "CREATED"
        base["tasks_started"] = len(s["runs"])
        ledger = read(self.ledger_path) if self.ledger_path.exists() else {}
        base["api_calls"] = len(ledger.get("calls", []))
        if s["mode"] == "live":
            binding = ledger.get("binding", {})
            base["model_provider"] = binding.get("provider", s.get("model_provider", "hkgai"))
            base["model_name"] = binding.get("model", s.get("model_name"))
        base["remaining_seconds"] = s["seconds"]
        base["group_limit_seconds"] = s["seconds"]
        base["wall_clock"] = bool(s.get("wall_clock"))
        base["group_remaining_seconds"] = s["seconds"]
        if history:
            base["runs"] = [self.public_run(r, group_deadline=s["deadline"], source_mode=s["source_mode"],
                                previous=s["runs"][i-1] if i else None) for i,r in enumerate(s["runs"])]
        if s["runs"]:
            current=s["runs"][-1]
            base.update(self.public_run(current, group_deadline=s["deadline"], source_mode=s["source_mode"],
                                        previous=s["runs"][-2] if len(s["runs"])>1 else None))
            base["partial_id"]=digest([current["run_id"],current["staged_files"]])
            work_now = self.work_time(current)
            base["wall_elapsed_seconds"] = round((current.get("closed_at") or time.time()) - current["started_at"], 1)
            base["elapsed_seconds"]=round(self.work_time(current,current.get("closed_at"))-current["started_at"],1)
            base["group_remaining_seconds"] = max(0, round(s["deadline"] - work_now, 1))
            base["remaining_seconds"]=max(0,round(min(current.get("deadline") or s["deadline"],s["deadline"])-work_now,1))
            if base.get("feedback_draft"):
                base["waiting_for"]="requester"
            if base["status"] in {"WAITING_HUMAN","AWAITING_HUMAN"}:
                base["waiting_for"]="requester"
            elif base["status"] == "PLANNING":
                base["waiting_for"]=s["leader_id"]
            elif base["status"] == "WORKING":
                base["waiting_for"]=next((o["actor_id"] for o in current["orders"] if o["status"]!="done"),s["leader_id"])
        return base

    def public_run(self, run, *, group_deadline=None, source_mode="local_only",previous=None):
        result = {k:run[k] for k in ("run_id","task_number","goal","status","requirements","deliverables",
                                   "reviews","delivery","question","events","error","staged_files","closed_at","signed_at") if k in run}
        if publication := native_git.summary(run):
            result["git_release"] = publication
        if run.get("prior"):
            result["previous_task_files"] = run["prior"]
        if handoff:=native_handoff.public(previous,run):
            result["upstream_handoff"] = handoff
        visible = {*native_work.Order.model_fields, "status", "files", "summary", "pending_outputs", "baseline"}
        result["orders"] = []
        for order in run["orders"]:
            public = {k:v for k,v in order.items() if k in visible}
            public["exports"] = [ref for observation in order.get("observations", ())
                                 if (ref := exported_output(order, observation))]
            result["orders"].append(public)
        result["exported_files"] = exported_drafts(run)
        if blocked_plan(run) and not self._expired(run):
            result["plan_recovery"] = "used" if run.get("plan_recovery_used") else "available"
        if run["status"] in {"BLOCKED", "TIMED_OUT"} and run.get("internal_blocker"):
            result["internal_blocker"] = run["internal_blocker"]
        result["task_source_mode"] = effective_source_mode(source_mode, run)
        deadline = run.get("deadline") or group_deadline
        now = time.time()
        intervals = drafts.intervals(self.draft_folder(run))
        active = drafts.active(intervals)
        result["feedback_clock_revision"] = 2*len(intervals) - bool(active)
        if self._expired(run, now) and run["status"] not in {"SIGNED","REJECTED","CONTINUED_UNSIGNED"}:
            result["status"] = "TIMED_OUT"
            if active:
                result["feedback_draft"] = active
        elif active:
            result.update(status="COMPOSING_FEEDBACK", resume_status=run["status"], feedback_draft=active)
            return result
        offer = self._signoff_offer(run, deadline, self.work_time(run, now))
        if offer:
            result["human_override_offer"] = offer
        return result

    def _signoff_offer(self, run, deadline, now):
        # Only task updates explicitly shared with the team enter this queue.
        # Read them for disclosure; applying them here could reopen archived work.
        return override_offer(run, late=bool(deadline and now >= deadline),
                              pending_updates=self.pending_instructions(run))

    def start(self, *, goal=None, materials=None, script=None, run_id=None, timeout_seconds=None, learn_memory=True,
              delegate_routine=False, no_web_search=False):
        with _locked(self.directory):
            s = read(self.path)
            runs = s["runs"]
            if runs and runs[-1]["status"] not in {"SIGNED","CONTINUED_UNSIGNED"}:
                raise ValueError("The requester must sign or explicitly continue the previous assignment.")
            i = len(runs)
            if s["task_count"] and i >= s["task_count"]:
                raise ValueError("All announced assignments have been issued")
            if s["task_queue"]:
                if goal is not None:
                    raise ValueError("This group has queued assignments. Use team start.")
                goal = s["task_queue"][i]
            if not goal or not goal.strip():
                raise ValueError("Supply a task prompt")
            rid = safe_id(run_id or f"{self.session_id}-t{i+1}")
            if any(r["run_id"] == rid for r in runs):
                raise ValueError("Run ID already used")
            if script is not None and s["mode"] != "offline":
                raise ValueError("Scripted decisions are offline-only")
            now = time.time()
            if timeout_seconds is not None and timeout_seconds <= 0:
                raise ValueError("Assignment time must be positive")
            if s["deadline"] is None:
                s["deadline"] = now + s["seconds"]
            elif runs and not s.get("wall_clock"):
                # Fold the completed task's frozen intervals into the next task's wall-clock deadline.
                s["deadline"] += drafts.paused_seconds(drafts.intervals(self.draft_folder(runs[-1])), now)
            if now >= s["deadline"]:
                raise ValueError("The group deadline has expired")
            space = self.space(s)
            refs = [space.supply(name, body) for name, body in (materials or {}).items()]
            previous = runs[-1].get("delivery") if runs and runs[-1]["status"] == "SIGNED" else None
            run = {"run_id":rid, "task_number":i+1, "goal":goal, "decisions":[], "status":"PLANNING","requirements":[],
                   "materials":refs,"prior":previous["files"] if previous else [],"orders":[], "deliverables":[],
                   "reviews":[], "staged_files":[], "events":[], "revision_count":0, "clarification_count":0,
                   "script":list(script or []), "started_at":now}
            remaining_tasks = s["task_count"] - i if s["task_count"] else 1
            allowance = timeout_seconds if timeout_seconds is not None else (s["deadline"] - now) / remaining_tasks
            run["deadline"] = min(s["deadline"], now + allowance)
            run["wall_clock"] = bool(s.get("wall_clock"))
            run["learn_memory"] = learn_memory
            if no_web_search:
                run["task_source_mode"] = "local_only"
            if previous and previous.get("acceptance_mode") == "human_override":
                run["prior_signoff"] = {k:previous[k] for k in ("delivery_id","missing","warnings")}
            if runs and runs[-1]["status"] == "CONTINUED_UNSIGNED":
                earlier = runs[-1]
                offer = self._signoff_offer(earlier, earlier["deadline"], self.work_time(earlier)) or {}
                run["unsigned_inputs"] = {"task_number":earlier["task_number"], "files":offer.get("files", []),
                                          "warnings":offer.get("warnings", []), "accepted":False}
            if runs:
                native_git.expire(runs[-1], log)
                run["upstream_handoff"]=native_handoff.source_snapshot(runs[-1],run)
                log(run,"upstream_handoff_received",**run["upstream_handoff"])
            if delegate_routine:
                run["requirements"].append(DELEGATE_ROUTINE)
            runs.append(run)
            log(run,"assignment_received", actor=s["leader_id"])
            atomic_json(self.path, s)
        return self.resume()

    def _reset_orders(self, run, names):
        """Retain unaffected orders and invalidate dependent decisions on the old bytes."""
        retain_legacy_exports(run)
        dirty = {o["id"] for o in run["orders"] if set(o["outputs"]).intersection(names)}
        for o in run["orders"]:  # Plans are validated in topological order.
            if o["id"] in dirty or dirty.intersection(o["depends_on"]) or o.get("public_evidence_order") in dirty:
                dirty.add(o["id"])
                o.pop("received_files", None)
                o.pop("received_scope", None)
                o.pop("votes_due", None)
                if dirty.intersection(o["depends_on"]) and o.get("capability")=="produce":
                    # Rehearsals and advice about an earlier dependency no longer describe its replacement.
                    o.pop("guide_previews",None)
                    o["internal_guidance"]=("Your dependency has been reopened. On receipt of its new version, "
                        "retest it directly. Prior failures and advice to wait refer to superseded files. "
                        "Do not repeat an earlier diagnosis without reproducing it on the current input.")
                if o.get("capability") == "review":
                    o["prior_passes"] = [v for v in run["reviews"] if v["order_id"] == o["id"]
                                         and v["verdict"] == "pass" and v.get("clearance_key")]
                o["baseline"] = o.get("files") or o.get("baseline", [])
                self._authorize_revision_input(run, o)
                requested = [name for name in o["outputs"] if name in names]
                protected = run.get("named_amendment", {}).get("siblings", {})
                if o["outputs"] and any(name in protected for name in o["outputs"]):
                    baseline = {r["name"]:r for r in o["baseline"]}
                    baseline.update({name:protected[name] for name in o["outputs"] if name in protected})
                    o["baseline"] = list(baseline.values())
                    if not requested:
                        requested = [name for name in o["outputs"] if name not in protected]
                    if not requested:
                        o.update(status="done", files=[protected[name] for name in o["outputs"]])
                        o.pop("pending_outputs", None)
                        continue
                if requested and o["baseline"]:
                    o["pending_outputs"] = requested
                else:
                    o.pop("pending_outputs", None)
                o.pop("unchanged_revision", None)
                o.update(status="queued", files=[], observations=[])
        run["reviews"] = [r for r in run["reviews"] if r["order_id"] not in dirty]
        run.pop("delivery", None)
        run["status"] = "WORKING"

    @staticmethod
    def _authorize_revision_input(run, order):
        baseline = order.get("baseline", [])
        if not baseline or "files.read" in order["tools"] or not all(
                ref["owner"] == order["actor_id"] and ref["name"] in order["outputs"] for ref in baseline):
            return False
        order["tools"].append("files.read")
        log(run, "revision_input_granted", actor=order["actor_id"], order=order["id"],
            versions=[r["version"] for r in baseline])
        return True

    def _updates(self, s, run):
        if self._expired(run):
            return False
        changed = False
        replan = False
        amendments = []
        bases = dict(run.get("feedback_bases", {}))
        for row in self.pending_instructions(run):
            run.pop("deferred_decision", None)
            run.setdefault("update_ids", []).append(row["id"])
            changed = True
            if restricted_sources(row["message"]):
                run["task_source_mode"] = "local_only"
            if row.get("member_scope") and not replan:
                from .native_private import apply_local
                if apply_local(s,run,row, now=self.work_time(run)):
                    continue
            detail = {}
            message = row["message"]
            if base := row.get("base"):
                bases[base["name"]] = base
                native_amendment.begin(run, base, message)
                native_review_versions.record_request(run, [base], message)
                detail["base"] = base
                message = f"Requester selected {base['name']} v{base['version']} by {base['owner']} as the base version: {message}"
            else:
                run.pop("named_amendment", None)
            run["requirements"].append(message)
            amendments.append(message)
            log(run,"requester_update_received_by_leader", actor=s["leader_id"], message=message, **detail)
            replan = True
        if replan and ((run["status"] == "AWAITING_HUMAN" and run.get("delivery")) or run.get("public_scope_empty")):
            from .native_delivery_scope import release_manifest, routing_only
            names = [name for order in run["orders"] for name in order["outputs"]]
            if all(routing_only(text,names) for text in amendments):
                public, _ = release_manifest(run)
                reusable = reviewed_scope_files(run, public, bases)
                if reusable is not None:
                    run["deliverables"] = public
                    run.pop("delivery", None)
                    run["public_scope_empty"] = not public
                    if public:
                        run.pop("error",None)
                        run["status"] = "WORKING"
                    else:
                        run.update(status="BLOCKED", error="No files are currently authorized for delivery. Use /update to select a file when ready.")
                    log(run, "reviewed_delivery_scope_updated", files=reusable, actor=s["leader_id"])
                    replan = False
        if replan:
            run.pop("public_scope_empty", None)
            retain_legacy_exports(run)
            run.pop("pending_team_question", None)
            run.pop("planning_guidance", None)
            run.pop("internal_question_actions", None)
            run["feedback_bases"] = bases
            run["prior_work"] = [ref for ref in run["staged_files"] if ref["name"] not in bases] + list(bases.values())
            run["orders"],run["reviews"],run["deliverables"] = [],[],[]
            run.pop("delivery", None)
            run.pop("question", None)
            run.pop("error", None)
            run.pop("decision_retry", None)
            run.pop("validation_repair", None)
            run.pop("split_response", None)
            run.pop("compact_plan_retry", None)
            run.pop("plan_truncated", None)
            run.pop("rejected_plan", None)
            run["status"] = "PLANNING"
        if changed:
            atomic_json(self.path,s)
        return changed

    def update(self, rid, message, ident=None, *, member_scope=None, base_ref=None):
        s = read(self.path)
        if not s["runs"] or s["runs"][-1]["run_id"] != rid or not message.strip():
            raise ValueError("Choose the active run and a nonempty update")
        folder = self.directory / "updates" / safe_id(rid)
        default_key = digest([message, member_scope, base_ref]) if base_ref else (
            digest([message, member_scope]) if member_scope else digest(message))
        key = safe_id(ident or default_key)
        # Serialize with signing so an accepted update cannot arrive behind a signed receipt.
        with _locked(folder, wait=True):
            run = read(self.path)["runs"][-1]
            if run["run_id"] != rid or self._expired(run) or run["status"] in {"SIGNED","CONTINUED_UNSIGNED","TIMED_OUT","REJECTED"}:
                raise ValueError("Task is closed")
            path = folder / (key+".json")
            base = feedback_base(run, base_ref)
            if path.exists():
                existing=read(path)
                if existing["message"]!=message or existing.get("member_scope")!=member_scope or existing.get("base")!=base:
                    raise ValueError("Update ID already used for different instructions")
            if not path.exists():
                row = {"id":key,"message":message,"time":time.time(),"member_scope":member_scope}
                if base:
                    row["base"] = base
                atomic_json(path, row)
        return {"status":"QUEUED","run_id":rid,"update_id":key,"recipient":member_scope["actor_id"] if member_scope else s["leader_id"]}

    def question(self, s, run, actor, message, phase):
        if not isinstance(message,str) or not message.strip():
            raise ValueError("Clarification requires a question")
        # Historical offline scripts contain only worker decisions. New offline
        # scripts can include the same adjudication step as a live group.
        script = run.get("script", [])
        scripted_route = script and isinstance(script[0],dict) and "route" in script[0]
        if s.get("screen_questions", s["mode"] == "live") or scripted_route:
            order = next((o for o in run["orders"] if o["status"] != "done"), None) if phase == "WORKING" else None
            run["pending_team_question"] = {"actor":actor,"text":message,"phase":phase,
                                            "order":order["id"] if order else None}
            return
        return self._ask_requester(s,run,actor,message,phase)

    def _ask_requester(self, s, run, actor, message, phase):
        if run["clarification_count"] >= s["max_clarifications"]:
            raise ValueError("Clarification allowance exhausted: " + message)
        run["clarification_count"] += 1
        run["question"] = {"request_id":uuid4().hex, "actor":actor, "text":message,"phase":phase}
        run["status"] = "WAITING_HUMAN"
        log(run,"ask_human", actor=actor, text=message)

    def _resolve_team_question(self, s, run, catalog):
        candidate = run["pending_team_question"]
        order = by_id(run["orders"],candidate["order"]) if candidate["order"] else None
        decision = checked(native_questions.route_question, self.decision(s,run),
                           self.actor(s,s["leader_id"]), run, candidate, catalog)
        if self._updates(s,run):
            return
        run.pop("pending_team_question",None)
        route, advice = decision["route"], decision["guidance"].strip()
        if route in native_questions.REQUESTER_ROUTES:
            log(run,"requester_input_confirmed_by_leader",actor=s["leader_id"],owner=candidate["actor"],
                order=candidate["order"],reason=route)
            return self._ask_requester(s,run,candidate["actor"],advice,candidate["phase"])

        history = run.setdefault("internal_question_actions", [])
        progress = digest([[(r["artifact_id"],r["version"]) for r in run["staged_files"]],len(run["reviews"])])
        attempts = [row for row in history if row["order"] == candidate["order"] and row["progress"] == progress]
        if len(attempts) >= 2:
            raise ValueError(f"Internal work on {candidate['order'] or 'the plan'} made no delivery or review progress "
                             f"after two leader actions. Outstanding question: {candidate['text'][:400]}")
        action = {"order":candidate["order"], "owner":candidate["actor"], "progress":progress,
                  "route":route, "guidance":advice[:2000], "source_order":decision["source_order"]}
        history.append(action)
        log(run,"leader_resolved_team_question",actor=s["leader_id"],**action)
        if order is None:
            run["planning_guidance"] = advice
            return
        if name:=decision.get("repair_file"):
            target=native_questions.repairable_inputs(run,candidate).get(name)
            if not target:
                raise ValueError("The selected input is no longer current on this order.")
            producer=by_id(run["orders"],target["producer"])
            ref=target["ref"]
            self._rework(s,run,[name])
            producer["feedback"]=(f"The Leader returned {name} v{ref['version']} after an upstream "
                f"problem was reported by {order['id']}. Verify it on your current file, correct the "
                f"cause and retest. {advice}")
            order["internal_guidance"]=("Reopen the updated dependency after the original producer repairs it. "
                "Verify the new bytes before acting on old findings.")
            log(run,"input_repair_requested",actor=s["leader_id"],recipient=producer["actor_id"],
                order=producer["id"],consumer=order["id"],ref=ref,guidance=advice[:1500])
            return
        if decision["source_order"]:
            evidence = by_id(run["orders"], decision["source_order"])["files"]
            support = order.setdefault("internal_support", [])
            support.extend(r for r in evidence if r not in support)
            if "files.read" not in order["tools"]:
                order["tools"].append("files.read")
        order["internal_guidance"] = advice
        lookup = {"search.query", "search.fetch"}
        if route == "public_evidence" and lookup.issubset(catalog) and not order.get("lookup_for"):
            self._public_gap(run,order,advice,owns_lookup=lookup.issubset(order["tools"]))

    def reply(self, request, answer=None, explain=None):
        with _locked(self.directory):
            s=read(self.path)
            run=s["runs"][-1]
            q=run.get("question") or {}
            if run["status"]!="WAITING_HUMAN" or q.get("request_id")!=request:
                raise ValueError("No matching pending question")
            if drafts.active(drafts.intervals(self.draft_folder(run))):
                raise ValueError("Submit or cancel the open feedback draft before answering.")
            if self.work_time(run) >= (run.get("deadline") or s["deadline"]):
                run["status"]="TIMED_OUT"
                native_memory.stage_failure(s, run)
            elif explain:
                try:
                    result=self.decision(s,run)([{"role":"system","content":self.actor(s,q["actor"])["instructions"]},
                        {"role":"user","content":{"request":explain, "question":q["text"],"goal":run["goal"],
                         "instruction":"Explain the choices plainly with an example. Leave the question open."}}],
                        text_schema("ExplainQuestion",{"explanation":{"type":"string"}}))
                except TimeoutError as exc:
                    run.update(status="TIMED_OUT", error=str(exc))
                    native_memory.stage_failure(s, run)
                else:
                    log(run,"explanation",actor=q["actor"],request=explain,text=result["explanation"])
                    q["explanation"]=result["explanation"]
            elif answer and answer.strip():
                if restricted_sources(answer):
                    run["task_source_mode"] = "local_only"
                run["requirements"].append(f'Requester answered "{q["text"]}": {answer}')
                log(run,"requester_answer",actor=q["actor"],text=answer)
                run.pop("question")
                run["status"]=q["phase"]
            else:
                raise ValueError("Provide a substantive answer or ask for an explanation")
            atomic_json(self.path,s)
            return self.view(s)

    def _inputs(self, run, order=None, *, with_origins=False):
        refs = list(run["materials"])
        pinned = run.get("feedback_bases", {})
        upstream = [r for r in run["prior"] if r["name"] not in pinned]
        earlier = upstream + run.get("prior_work", [])
        if order is None:
            refs += earlier
        else:
            current = []
            source = order.get("public_evidence_order")
            if source and source != order["id"] and source not in order["depends_on"]:
                current.extend(by_id(run["orders"], source).get("files", []))
            for dep in order["depends_on"]:
                prior_order = by_id(run["orders"], dep)
                current.extend(prior_order.get("files", []))
                if prior_order["capability"] == "review" and prior_order["status"] == "done":
                    # The reviewer signs the author's bytes rather than publishing another copy.
                    current.extend(vote["ref"] for vote in run["reviews"]
                                   if vote["order_id"] == dep and vote["verdict"] == "pass")
            assigned_names = {r["name"] for r in current + order.get("baseline", [])}
            selected = [r for r in order.get("internal_support", []) if r["name"] not in assigned_names]
            current.extend(selected)
            local_names = assigned_names | {r["name"] for r in selected}
            refs += [r for r in earlier if r["name"] not in local_names]
            upstream = [r for r in upstream if r["name"] not in local_names]
            upstream.extend(selected)
            refs += current + order.get("baseline",[])
        inputs = list({(r["artifact_id"],r["version"]):r for r in refs}.values())
        if with_origins:
            # A resumed current-task draft may share an immutable ref with a previous
            # task. Attribute only inputs explicitly selected from the upstream package.
            local = {native_handoff.key(r) for r in run.get("prior_work", [])}
            admitted = {native_handoff.key(r) for r in native_handoff.authorized(run)}
            previous_only = admitted - local
            return inputs,[r for r in upstream if native_handoff.key(r) in previous_only]
        return inputs

    def _public_gap(self, run, order, question, *, owns_lookup):
        previous = [o for o in run["orders"] if o.get("lookup_for") == order["id"]]
        goal = "Find public evidence for this team question: "+question
        normalized = " ".join(goal.split()).casefold()
        duplicate = any(" ".join(o["goal"].split()).casefold() == normalized for o in previous)
        if not owns_lookup and len(previous) < 2 and not duplicate:
            order["lookup_request"] = question
            return None
        if not order.get("lookup_guidance"):
            next_step = ("Use your granted search and fetch tools to open the relevant pages. "
                         if owns_lookup else "Use the public evidence handoffs already supplied. ")
            order["lookup_guidance"] = (next_step + "Check the verified facts against the request. Remove or qualify "
                "unsupported claims in your work, or issue a specific review finding for an unmet requirement. "
                "The team owns public verification. Ask the requester only for a decision or private information.")
            log(run,"public_evidence_resolution_requested", actor=order["actor_id"], order=order["id"])
            return None
        if order.get("lookup_for"):
            return {"kind":"submit", "summary":"Public lookup results and limitations.",
                    "files":[{"name":order["outputs"][0], "text":lookup_handoff(order)}]}
        raise ValueError(f"{order['actor_id']} on {order['id']} could not resolve the evidence gap or finish "
                         "with supported claims. Retrieve available work and the outstanding findings.")

    def _assign_lookup(self, s, run, order):
        question = order["lookup_request"]
        actor = next((candidate["actor_id"] for candidate in run["orders"]
                      if candidate["actor_id"] != order["actor_id"] and candidate["capability"] != "review"
                      and {"search.query", "search.fetch"}.issubset(candidate["tools"])), None)
        if not actor:
            members = [row for row in s["actors"] if row["actor_id"] != order["actor_id"]]
            selected = self.decision(s, run)([
                {"role":"system", "content":self.actor(s, s["leader_id"])["instructions"]},
                {"role":"user", "content":{"duty":"Choose a member to gather public evidence before the waiting decision.",
                                          "question":question, "members":members, "task":run["goal"]}}],
                text_schema("AssignPublicLookup", {"actor_id":{"enum":[r["actor_id"] for r in members]}}))
            if self._updates(s,run):
                return
            actor = selected.get("actor_id")
            if actor not in {r["actor_id"] for r in members}:
                raise ModelDecisionError("Select a roster member for the public lookup order.")
        ident = "lookup-" + uuid4().hex
        name = ident + ".md"
        order.pop("lookup_request")
        order["public_evidence_order"] = ident
        order["depends_on"].append(ident)
        if "files.read" not in order["tools"]:
            order["tools"].append("files.read")
        prior_lookups = [o["id"] for o in run["orders"] if o.get("lookup_for") == order["id"]]
        helper = {"id":ident, "actor_id":actor, "capability":"produce", "activity":"Find public evidence",
                  "goal":"Find public evidence for this team question: "+question,
                  "acceptance":["Search and open relevant public pages. Submit the evidence file with source URLs "
                                "and relevant text, or report that no relevant source could be opened."],
                  "depends_on":prior_lookups, "tools":["files.read","files.write","artifacts.export","search.query","search.fetch"],
                  "outputs":[name], "public_evidence_order":ident, "lookup_for":order["id"], "files":[],
                  "observations":[], "status":"queued"}
        run["orders"].insert(run["orders"].index(order), helper)
        log(run, "public_lookup_assigned", actor=s["leader_id"], collector=actor, order=ident, consumer=order["id"])

    def _step(self, s, run):
        space = self._workspace_call(run, self.space, s)
        catalog = space.catalog()
        if effective_source_mode(s["source_mode"], run) == "local_only":
            catalog = [tool for tool in catalog if not tool.startswith("search.")]
        if run.get("pending_team_question"):
            return self._resolve_team_question(s,run,catalog)
        lead = self.actor(s,s["leader_id"])
        decide = self.decision(s,run)
        feedback = "\n".join(run["requirements"])
        if run["status"] == "PLANNING" and run.get("planning_guidance"):
            feedback += "\nLeader decision on the proposed clarification: " + run["planning_guidance"]
        if run["status"] == "PLANNING":
            refs, upstream = self._inputs(run,with_origins=True)
            inputs = self._workspace_call(run, space.open_files, lead["actor_id"], refs, grants=["files.read"])
            native_handoff.opened(run,lead["actor_id"],"planning",inputs,log,eligible=upstream)
            delegated = DELEGATE_ROUTINE in run["requirements"]
            if native_clarification.needed(s, run, (run.get("deadline") or s["deadline"]) - self.work_time(run)):
                try:
                    check = native_clarification.assess(decide, lead, run, inputs, delegated)
                except ValueError as exc:
                    if not isinstance(exc, ModelDecisionError) and not str(exc).startswith("Model did not return a valid decision:"):
                        raise
                    # A failed optional check must leave the normal planning and recovery paths available.
                    check = {"clarification":"unavailable"}
                if self._updates(s,run):
                    return
                route = run["clarification_check"] = check["clarification"]
                log(run, "planning_clarification_checked", actor=lead["actor_id"], **check)
                if route in native_questions.REQUESTER_ROUTES or route == "conflict":
                    log(run, "requester_input_confirmed_by_leader", actor=lead["actor_id"],
                        owner=lead["actor_id"], order=None, reason=route)
                    return self._ask_requester(s, run, lead["actor_id"], check["question"], "PLANNING")
                return
            advice = native_skills.retrieve(lead["actor_id"], run["goal"], s["memories"].get(lead["actor_id"], []),
                                             feedback=feedback, inputs=inputs, signed_receipts=s["receipts"])
            target = native_git.deployment(self, s)
            if target:
                catalog = [*catalog, *native_git.TOOLS]
            # Share routing information with the planner. Role text belongs to its own actor.
            roster = [{k:m[k] for k in ("actor_id","name","capabilities") if k in m} for m in s["actors"]]
            p = checked(native_work.plan,decide,actor=lead,roster=roster,goal=run["goal"],tools=catalog,
                git_files=sorted(target.destinations) if target else (),
                inputs=inputs,feedback=feedback,advice=advice,
                unsigned=run.get("unsigned_inputs"), current_work=run.get("prior_work", []), prior_signoff=run.get("prior_signoff"),
                handoff_context=native_handoff.brief(run.get("upstream_handoff")),
                signed=run["prior"], signed_instructions=native_criteria.requester_sources(run).values(),
                scope_updates=[v for v in run["requirements"] if v != DELEGATE_ROUTINE],
                 clarification_context={"remaining":max(0,s["max_clarifications"]-run["clarification_count"]),
                    "routine_choices_delegated":delegated, "initial_check":run.get("clarification_check")},
                split_handoffs=s["mode"]=="live",
                compact_after_timeout=bool(run.get("compact_plan_retry")),
                compact_after_truncation=bool(run.get("plan_truncated")))
            if self._updates(s,run):
                return
            if p.get("question"):
                return self.question(s,run,lead["actor_id"],p["question"],"PLANNING")
            if p.get("dispatch_repairs"):
                log(run,"dispatch_repaired",actor=lead["actor_id"],changes=p["dispatch_repairs"])
                run["numeric_review_routes"]={r["order_id"]:r["require_numeric_verification"]
                    for r in p["dispatch_repairs"] if "require_numeric_verification" in r}
            if p.get("internal_paths"):
                log(run,"internal_paths_separated",actor=lead["actor_id"],changes=p["internal_paths"])
            run["orders"]=[{**o,"status":"queued","files":[],"observations":[]} for o in p["orders"]]
            for scheduled in run["orders"]:
                if scheduled["capability"] == "publish":
                    scheduled["git_binding"] = target.binding_hash()
                if scheduled.get("prior_drafts"):
                    unsigned = run.get("unsigned_inputs") or {}
                    refs = [*unsigned.get("files", []),*run.get("prior_work", [])]
                    scheduled["internal_support"] = native_handoff.select_drafts(scheduled["prior_drafts"],refs)
                    scheduled["internal_guidance"] = "These are inputs, not a signature on the updated task. Check the current requirements and outstanding findings: " + canonical_json(unsigned.get("warnings", []))
            if "source_advisers" in p:
                run["source_advisers"]=p["source_advisers"]
            run["deliverables"]=p["deliverables"]
            run["status"]="WORKING"
            log(run,"leader_issued_plan", actor=lead["actor_id"], orders=[o["id"] for o in p["orders"]],
                deliverables=p["deliverables"], signed_edits=p.get("signed_edits", []), **advice.log_fields())
            return
        order=next((o for o in run["orders"] if o["status"]!="done"),None)
        if order is None:
            return self._release(s,run)
        from . import native_independent as independent
        quality=s["mode"]=="live" and "source_advisers" in run and not run.get("named_amendment")
        if quality and not run.get("staged_files") and not run.get("decision_retry"):
            if independent.consult(self,s,run,decide,log):
                return
        if order.get("lookup_request"):
            if {"search.query", "search.fetch"}.issubset(catalog):
                return self._assign_lookup(s, run, order)
            return self.question(s, run, order["actor_id"], order.pop("lookup_request"), "WORKING")
        if any(by_id(run["orders"],dep)["status"]!="done" for dep in order["depends_on"]):
            raise ValueError("Order prerequisites have not been submitted")
        if order["capability"] == "publish":
            return native_git.queue(self, s, run, order, space, decide, log, checked)
        ident=order["actor_id"]
        refs,upstream=self._inputs(run,order,with_origins=True)
        manifests = native_evidence.manifests(s, space, lookup_handoff)
        support, receipts = native_evidence.lineage(manifests, refs)
        direct_refs = list(refs)
        if order["capability"] == "review":
            refs += support
        elif receipts:
            attached = {native_evidence.key(r) for r in refs}
            refs += [r["file"] for r in receipts if native_evidence.key(r["file"]) not in attached]
        inputs=self._workspace_call(run, space.open_files, ident,refs,grants=order["tools"]) if refs else []
        native_handoff.opened(run,ident,order["id"],inputs,log,eligible=upstream)
        if order["capability"] == "review":
            native_evidence.verify_opened(refs, inputs, ident)
        target_orders = [by_id(run["orders"], dep) for dep in order["depends_on"]] if order["capability"] == "review" else []
        target_orders = [producer for producer in target_orders if producer.get("lookup_for") != order["id"]]
        targets=[r for producer in target_orders for r in producer["files"] if r["name"] in run["deliverables"]]
        if order["capability"]=="review" and not targets:
            targets=[r for producer in target_orders for r in producer["files"]]
        required_sources = {note[part]["name"] for note in order.get("dependency_rechecks", {}).values()
                            for part in ("source","target")}
        targets.extend(r for producer in target_orders for r in producer["files"]
                       if r["name"] in required_sources and r not in targets)
        if order["capability"] == "review" and receipts:
            supplementary = [r for r in direct_refs if r not in targets]
            receipts = native_evidence.target_receipts(manifests, targets, supplementary, receipts)
        if any(r["owner"] == ident for r in targets):
            raise ValueError("A producer cannot certify their own file")
        workspace = (native_review_packet.workspace_files(refs, direct_refs, targets)
                     if order["capability"] == "review" else {r["name"]:r for r in refs})
        workflow_packages = None
        requester_answers=[text for event in run["events"] if
            (text := event.get({"requester_answer":"text","requester_update_received_by_leader":"message",
                                "requester_decision":"feedback"}.get(event["event"])))]
        if run["task_number"]>1 and native_workflow.required(run["goal"],requester_answers):
            # Only user-visible earlier deliveries and explicitly assigned unsigned handoffs can
            # enter the earlier package. Preserve their editions even when an upgrade has the same name.
            workflow_packages=native_workflow.packages(run,order,target_orders,workspace,targets)
            # The inspector can compare earlier and updated interfaces even if their public
            # basename collides. The ordinary execution snapshot continues to use the current path.
            visible={native_evidence.key(r) for r in refs}
            missing=[r for r in workflow_packages[0] if native_evidence.key(r) not in visible]
            if missing and order["capability"]=="review":
                previous_inputs=self._workspace_call(run,space.open_files,ident,missing,grants=order["tools"])
                native_handoff.opened(run,ident,order["id"],previous_inputs,log,eligible=missing)
                inputs+=previous_inputs
                upstream.extend(missing)
        assignment={field:order[field] for field in native_work.Order.model_fields if field in order}
        assignment["tools"] = [name for name in order["tools"] if name in catalog]
        if order.get("pending_outputs"):
            assignment["outputs"] = order["pending_outputs"]
        required = assignment["outputs"]
        scope = native_batch.author_scope(run, order, refs)
        received = native_batch.received(order, scope, required, space)
        if received:
            assignment["outputs"] = [n for n in required if n not in received]
            workspace.update(received)
            if "files.read" in assignment["tools"]:
                inputs += self._workspace_call(run, space.open_files, ident, list(received.values()), grants=assignment["tools"])
        exhausted_handoff = None
        if (not native_work.tool_turns_remaining(order["observations"]) and len(assignment["outputs"]) == 1
                and order.get("public_evidence_order") == order["id"]
                and assignment["outputs"][0] not in run["deliverables"]
                and assignment["outputs"][0].lower().endswith((".md", ".txt", ".rst"))
                and any(obs["tool"] == "search.fetch" and obs["result"].get("body_fetched")
                        and obs["result"].get("ok") and obs["result"].get("url")
                        and obs["result"].get("text","").strip() for obs in order["observations"])):
            exhausted_handoff = ("Partial internal evidence handoff. The research tool allowance ended before "
                "the author finished the requested assessment. Check relevance, coverage and conclusions "
                "before using these passages in a customer product.\n\n" + lookup_handoff(order))
        order_feedback = order.get("feedback", "")
        failed_guides=[]
        if order.get("guide_previews"):
            from .native_document_checks import preview_feedback, repair_context
            if s["mode"]=="live" and not run.get("named_amendment") and "files.read" in assignment["tools"]:
                failed_guides=repair_context(order,scope,assignment["outputs"],space.inspect)
            order_feedback += "\n"+preview_feedback(order,scope,assignment["outputs"])
        review_snapshot = digest([refs, run["requirements"], run["revision_count"]]) if order["capability"] == "review" else None
        if review_snapshot and not order.get("pending_criterion"):
            updates = native_criteria.requester_sources(run)
            # Older deterministic replays provide the member's final actions only.
            scripted = run.get("script", [])
            run_update_check = (s["mode"] == "live" or order.get("basis_updates_key")
                                or (scripted and isinstance(scripted[0],dict) and "updates" in scripted[0]))
            if updates and run_update_check:
                key = digest([run["goal"], updates])
                if order.get("basis_updates_key") != key:
                    audit = checked(native_criteria.inspect_updates, decide, self.actor(s, ident), run["goal"],
                                    order["acceptance"], updates)
                    if self._updates(s,run):
                        return
                    order.update(basis_updates_key=key, basis_coverage=audit["updates"], basis_conflicts=audit["conflicts"])
                    log(run,"reviewer_checked_updates",actor=ident,order=order["id"],source_version=key,**audit)
                if order["basis_conflicts"]:
                    conflict = order["basis_conflicts"].pop(0)
                    question = (f"Criterion {conflict['criterion_index']} requires {conflict['opposed_order_quote']!r}. {conflict['discrepancy']} "
                                f"Controlling passage from {conflict['source_id']}: {conflict['quote']}")
                    order["pending_criterion"] = question
                    log(run,"review_criterion_disputed", order_id=order["id"],actor=ident,snapshot=review_snapshot,
                        question=question,origin="reviewer_checked_updates")
                    return
        if order.get("pending_criterion"):
            ruling = checked(native_criteria.adjudicate, decide, self.actor(s,s["leader_id"]),
                             self.actor(s,ident), run, order, inputs)
            if self._updates(s,run):
                return
            index = ruling.criterion_index
            original = order["acceptance"][index] if 0 <= index < len(order["acceptance"]) else ""
            log(run,"leader_criterion_adjudication", actor=s["leader_id"], reviewer=ident,
                order_id=order["id"], snapshot=review_snapshot, original_criterion=original,
                question=order.pop("pending_criterion"), **ruling.model_dump())
            if ruling.decision == "unresolved":
                raise ValueError("Acceptance dispute unresolved: " + ruling.reason)
            order["acceptance"][index] = ("Independently check the complete request using the following "
                "commissioning instruction or source input: " + ruling.quote)
            order["acceptance"].extend(part for part in ruling.retained_clauses if part not in order["acceptance"])
            order["criterion_ruling_snapshot"] = review_snapshot
            order.setdefault("criterion_history", []).append({"original":original,"controlling_passage":ruling.quote})
            order["criterion_guidance"] = ("Leader ruled on the disputed criterion: " + ruling.reason +
                " Independently verify the result. Read each original criterion below with its controlling "
                "passage. Replace only their incompatible obligation. Every unaffected clause still applies. " +
                canonical_json(order["criterion_history"]))
            return
        ruling = order.get("version_ruling")
        ruling_note = ruling["guidance"] if ruling and ruling["snapshot"] == review_snapshot else ""
        version_context, previous_targets = [], {}
        upstream_candidates = {}
        cleared = []
        if order["capability"] == "review":
            upstream_candidates = native_dependency_repair.candidates(run, targets, manifests, s["actors"], ident)
            version_context, previous_targets = native_review_versions.context(run, order, targets, inputs, space)
            keys = native_batch.review_scopes(run, order, targets, direct_refs, inputs, manifests)
            cleared = native_batch.reusable(run, order, targets, keys)
            if len(targets) > 1:
                order["votes_due"] = [r["name"] for r in targets if r["name"] not in cleared]
            mismatched = native_version_dispute.disputed_findings({}, version_context)
            if mismatched:
                native_version_dispute.adjudicate(run, order, {}, version_context, mismatched,
                                                  review_snapshot, s["leader_id"], log)
        if order["capability"] == "review" and order_feedback.startswith("At reinspection, check the new versions against your last findings:"):
            order_feedback = "Reinspect the opened versions. Use only findings reproducible in their current text or execution receipts."
        update_guidance = ("Independent review of current requester instructions: " +
                           canonical_json(order["basis_coverage"])) if order.get("basis_coverage") else ""
        work_feedback = "\n".join((feedback, order_feedback, ruling_note, order.get("lookup_guidance", ""),
                                   order.get("internal_guidance", ""), order.get("criterion_guidance", ""), update_guidance))
        amendment = run.get("named_amendment", {})
        if amendment:
            base = amendment["target"]
            work_feedback += (f"\nRequester selected {base['name']} v{base['version']}. Apply only this requested change: "
                              + amendment["message"] + " Preserve other content and submitted sibling editions. "
                              "Report any unrelated existing defect separately.")
        advice = native_skills.retrieve(ident, run["goal"], s["memories"].get(ident, []),
                                        order=assignment, feedback=work_feedback, inputs=inputs, signed_receipts=s["receipts"])
        guide_receipts = []
        if ("files.read" in assignment["tools"] and "code.run" in assignment["tools"]
                and (order["capability"]=="review" or (s["mode"]=="live" and not amendment))
                and getattr(space,"runner",None) and any(n.endswith(".py") for n in workspace)):
            from .native_document_checks import packages
            # A reviewer may inspect only the versions opened for this work order.
            package = packages(run, workspace.values())
            if all(workspace.get(n) == ref for n,ref in package.items()):
                for guide in (targets if order["capability"]=="review" else workspace.values()):
                    if guide["name"].lower().endswith((".md",".txt",".rst")):
                        proof = self._guide_evidence(run,s,space,ident,guide,workspace.values())
                        if proof:
                            guide_receipts.append(proof)
        second_read={}
        measured={}
        if quality and order["capability"]=="review":
            second_read=independent.check(self,s,run,assignment,inputs,targets,workspace,space,decide,log)
            if self._updates(s,run):
                return
            for ref in targets:
                edition=next((r for r in inputs if r["name"]==ref["name"] and r["sha256"]==ref["sha256"]),None)
                if edition and ref["name"].lower().endswith((".md",".txt",".rst",".markdown")):
                    measured[ref["name"]]=native_editions.inspect(run,ref["name"],edition["text"])
        work_args=dict(actor=self.actor(s,ident),order=assignment,goal=run["goal"],inputs=inputs,
            independent=independent.brief(run) if quality else (),second_read=second_read,measured=measured,
            enable_trials=s["mode"]=="live" and bool(getattr(space,"runner",None)) and not amendment,
            scenario_registry=run.setdefault("scenario_models",{}) if (
                s["mode"]=="live" and not amendment) else None,
            guide_receipts=guide_receipts, failed_guides=failed_guides, resolve_numeric_sources=s["mode"]=="live" and not run.get("decision_retry"),
            review_handoff=native_questions.review_handoff(run, assignment, workspace),
            prior_signoff=run.get("prior_signoff"),
            handoff_context=native_handoff.brief(run.get("upstream_handoff"),upstream),
            previous_targets=previous_targets, version_context=version_context,
            upstream_candidates=upstream_candidates, dependency_rechecks=order.get("dependency_rechecks"),
            customer_files=run["deliverables"], workflow_packages=workflow_packages, workflow_retests=order.get("workflow_retests"),
            requester_answers=requester_answers,
            source_receipts=receipts, execution_hashes={n:r["sha256"] for n,r in workspace.items()},
            feedback=work_feedback, advice=advice,
            observations=order["observations"],review_targets=targets,team_tools=catalog,
            allow_partial=True, received_files=list(received.values()), cleared_targets=cleared,
            require_ask_recipient=s["mode"]=="live",exhausted_handoff=exhausted_handoff,
            shared_check=order.get("shared_check"),shared_outputs=order.get("shared_outputs", ()),
            verify_findings=s["mode"] == "live" or bool(order.get("reinspection")))
        action = checked(native_work.perform, decide, **work_args)
        # A rendered report may only be changed by rebuilding it from its source model.
        work_args["scenario_registry"] = None
        if (s["mode"]=="live" and not amendment and s["max_revisions"]>0 and not order.get("lookup_for")
                and assignment["capability"]=="produce" and "files.write" in assignment["tools"]
                and action.get("tool")=="files.write" and not run.get("scenario_models")):
            edited=native_revision.prepare_write(action,native_revision.limits(run),
                actor=self.actor(s,ident),order=assignment,goal=run["goal"],inputs=inputs,
                feedback=work_feedback,decide=decide,
                remaining=lambda:min(s["deadline"],run.get("deadline") or s["deadline"])-self.work_time(run),
                record=lambda **data:log(run,"author_edit_measured",actor=ident,order=order["id"],
                                         before_export=True,**data))
            if edited is not action:
                action=checked(native_work.perform,lambda messages,schema:edited,**work_args)
        from .native_scenario import digest as report_hash
        if (s["mode"] == "live" and not amendment and action["kind"] == "submit"
                and not any(report_hash(f["text"]) in run.get("scenario_models",{}) for f in action["files"])
                and s["max_revisions"] > 0 and "files.write" in assignment["tools"]):
            def edit_left():
                return min(s["deadline"], run.get("deadline") or s["deadline"]) - self.work_time(run)
            def note(**data):
                log(run, "author_edit_measured", actor=ident, order=order["id"], **data)
            if self._updates(s,run):
                return
            rules=native_revision.limits(run)
            if quality and assignment["capability"]=="produce":
                edited=native_revision.check_links(action,rules,actor=self.actor(s,ident),order=assignment,
                    sources=independent.sources_for(run),decide=decide,remaining=edit_left,record=note)
            else:
                edited=action
            edited = native_revision.improve(edited, rules, actor=self.actor(s,ident),
                order=assignment, goal=run["goal"], inputs=inputs, feedback=work_feedback, decide=decide,
                remaining=edit_left, record=note)
            if "code.run" in assignment["tools"] and edit_left()>45:
                edited=native_revision.syntax_patch(edited,self.actor(s,ident),decide,note)
            if order.get("unchanged_revision") and edited is action:
                previous = {r["name"]:space.inspect(r)["text"] for r in order.get("baseline", [])
                            if r["name"] in order.get("pending_outputs", ()) and r["owner"] == ident
                            and "files.read" in assignment["tools"]}
                edited = native_revision.repair_repeat(action, previous=previous, actor=self.actor(s,ident),
                    order=assignment, goal=run["goal"], inputs=inputs, feedback=work_feedback,
                    decide=decide, remaining=edit_left,
                    record=lambda **data:log(run, "author_patch", actor=ident, order=order["id"], **data))
            if (quality and edit_left()>65 and any(n.endswith(".py") for n in workspace)
                    and "files.read" in assignment["tools"] and assignment["capability"]=="produce"):
                edited=native_revision.concise_guide(edited,self.actor(s,ident),decide,note,entries=workspace)
            edited=native_preflight.format_proposal(edited,assignment["outputs"],
                lambda **data:log(run,"csv_quoting_corrected",actor=ident,order=order["id"],**data))
            if edited is not action:
                # No authorization is derived from the author edit. Validate the whole
                # proposal again before normal publication, issue checks and independent review.
                action = checked(native_work.perform, lambda messages, schema: edited, **work_args)
        if self._updates(s,run):
            return
        if action["kind"]=="process_trial":
            from .native_process_trial import run as execute_trial
            proof=self._workspace_call(run,execute_trial,space,ident,assignment["tools"],workspace,action,
                                       self._tool_timeout(s,run))
            observation={"tool":"process.trial","result":proof}
            order["observations"].append(observation)
            run.setdefault("tool_receipts",[]).append({"time":time.time(),"actor":ident,"order":order["id"],**observation})
            log(run,"process_trial_checked",actor=ident,order=order["id"],result=proof)
            return
        if action["kind"]=="numeric_preview":
            proof = action["result"]
            observation = {"tool":"numeric.preview","result":proof}
            order["observations"].append(observation)
            run.setdefault("tool_receipts",[]).append({"time":time.time(),"actor":ident,"order":order["id"],**observation})
            log(run,"numeric_preview",actor=ident,order=order["id"],result=proof)
            return
        if action["kind"]=="workflow_trial":
            timeout=self._tool_timeout(s,run)
            proof=self._workspace_call(run,space.check_workflow,ident,assignment["tools"],
                *workflow_packages,action["trial"],timeout)
            if action.get("repair_of"):
                proof["repair_of"]=action["repair_of"]
            if action.get("retest_of"):
                proof["retest_of"]=action["retest_of"]
            recipes=order.setdefault("workflow_retests",{})
            target=action["trial"]["consumer"]
            if recipe:=native_workflow.retest_recipe(proof,run["goal"],requester_answers):
                recipes[target]=recipe
            else:
                recipes.pop(target,None)
            order["observations"].append({"tool":"workflow.check","result":proof})
            run.setdefault("tool_receipts", []).append({"time":time.time(), "actor":ident,
                "order":order["id"], "tool":"workflow.check", "result":proof})
            details=proof.get("proof",{})
            log(run,"cross_task_workflow_checked",actor=ident,order=order["id"],request_id=proof["request_id"],
                prior=proof["prior"],current=proof["current"],passed=proof["ok"],reason=proof.get("reason",""),
                verification_id=proof["verification_id"],failure_kind=details.get("failure_kind",""),
                retest_of=proof.get("retest_of"),
                phases=[{k:p[k] for k in ("action","package","entry","exit_code") if k in p}
                        for p in details.get("phases",[])])
            return
        if action["kind"]=="workflow_unverified":
            log(run,"cross_task_invocation_unverified",actor=ident,order=order["id"],target=action["target"],
                request_id=action["request_id"],reason=action["reason"])
            raise ValueError(action["reason"])
        review_read = {}
        if action["kind"] == "review":
            target_keys = {native_evidence.key(r) for r in targets}
            review_read["version_context"] = version_context
            review_read["read_versions"] = [
                {**{k:r[k] for k in ("name","artifact_id","version","sha256")},
                 "use":"target" if native_evidence.key(r) in target_keys else "support"}
                for r in inputs]
            if receipts:
                review_read["source_receipts"] = native_evidence.packet(receipts)["receipts"]
        log(run,"member_action",actor=ident,order=order["id"],capability=order["capability"],action=action["kind"],
            activity=order.get("activity") or order["goal"],
            opened=[r["sha256"] for r in refs], **advice.log_fields(),
            **review_read, **({"need":action["need"]} if action["kind"]=="ask" and action.get("need") else {}))
        if order["capability"] == "review" and (disputed := native_version_dispute.disputed_findings(action, version_context)):
            continuing = native_version_dispute.adjudicate(run, order, action, version_context, disputed,
                                                          review_snapshot, s["leader_id"], log)
            if not continuing:
                return
            action["items"] = [item for item in action["items"] if item not in disputed]
        if order["capability"] == "review":
            ruled = order.get("criterion_ruling_snapshot") == review_snapshot
            issue = native_criteria.dispute(action, run, order, check_reversal=not ruled)
            if issue:
                if ruled:
                    raise ValueError("The reviewer still disputes the acceptance basis after the Leader's "
                                     "ruling on these versions: " + issue)
                order["pending_criterion"] = issue
                log(run,"review_criterion_disputed", order_id=order["id"], actor=ident,
                    snapshot=review_snapshot, question=issue)
                return
        if action["kind"] == "use_opened_inputs":
            order["observations"].append({"tool":"files.read","result":{"ok":False,"code":"USE_OPENED_INPUTS",
                "available":action["available"],"error":"Requested path is outside the order. Use the inputs already opened."}})
            log(run, "author_redirected_to_opened_inputs", actor=ident, order=order["id"], available=action["available"])
            return
        if action["kind"]=="ask":
            lookup = {"search.query", "search.fetch"}
            if action.get("need") != "public_evidence" or not lookup.issubset(catalog):
                return self.question(s,run,ident,action["question"],"WORKING")
            action = self._public_gap(run,order,action["question"],owns_lookup=lookup.issubset(assignment["tools"]))
            if action is None:
                return
        if order.get("lookup_for") and (action["kind"] == "submit" or action.get("tool") in native_work.PUBLISH):
            if not order["observations"] and not (order.get("lookup_reminded") or order.get("lookup_guidance")):
                order["feedback"] = "Search for evidence and open a public page before returning the evidence handoff."
                order["lookup_reminded"] = True
                return
            body = lookup_handoff(order)
            if action["kind"] == "submit":
                action["files"] = [{"name":order["outputs"][0], "text":body}]
            elif action["tool"] == "files.write":
                action["arguments"]["text"] = body
        if action["kind"]=="tool":
            snapshot=workspace.copy()
            for obs in order["observations"]:
                r=obs["result"]
                if obs["tool"]=="artifacts.export" and r.get("ok") and r.get("owner")==ident:
                    snapshot[r["name"]]=r
            snapshot.update(received)
            tool, args = action["tool"], action["arguments"]
            if tool in {"files.write","artifacts.export","files.delete"} and args["path"] in amendment.get("siblings", {}):
                raise ModelDecisionError(f"{args['path']} is pinned during this named amendment. Edit only the selected file.")
            if amendment and tool in {"artifacts.export","code.run","code.test"}:
                target = amendment["target"]
                written = next((obs["result"] for obs in reversed(order["observations"])
                                if obs["tool"] == "files.write" and obs["result"].get("name") == target["name"]
                                and obs["result"].get("ok")), None)
                if written and (tool != "artifacts.export" or args["path"] == target["name"]):
                    original = space.inspect(target)["text"]
                    candidate = written["text"]
                    limited = checked(native_amendment.audit,run,amendment,target["name"],original,candidate)
                    if limited != candidate:
                        raise ModelDecisionError("This draft includes additional edits. Submit the named amendment directly or rewrite the draft using only the requested change.")
            try:
                timeout = self._tool_timeout(s,run)
                if tool in {"code.run","code.test"}:
                    pinned = self._workspace_call(run,native_file_actions.pin_drafts_for_execution,
                                                  space,assignment,snapshot,order["observations"],timeout)
                    for observation in pinned:
                        order["observations"].append(observation)
                        ref = exported_output(order,observation)
                        log(run,"workspace_file_exported",actor=ident,order=order["id"],ref=ref)
                with self._work_gate.outside() if self._work_gate else nullcontext():
                    result = native_file_actions.execute(space,ident,tool,args,assignment["tools"],snapshot,
                                                         order["observations"],timeout,
                                                         shared_check=order.get("shared_check"))
            except native_file_actions.StaleDraftBase as exc:
                prior = {"ok":False,"code":"STALE_DRAFT_BASE","path":exc.name,"current_sha256":exc.current,
                         "error":str(exc)}
                if any(obs["result"] == prior for obs in order["observations"]):
                    raise ValueError(f"{ident} repeated the same stale append. {exc}") from exc
                order["observations"].append({"tool":tool,"result":prior})
                log(run,"stale_append_rejected",actor=ident,order=order["id"],path=exc.name,current_sha256=exc.current)
                return
            except WorkspaceFileMissing as exc:
                if tool not in {"files.read","artifacts.export"}:
                    raise
                reason, repeated = native_file_actions.unavailable(order,tool,args["path"],exc)
                commissioned = args["path"] in order["outputs"] and order["capability"] != "review"
                outcome = "create_output" if repeated and commissioned else "stopped" if repeated else "retry"
                log(run,"workspace_file_unavailable",actor=ident,order=order["id"],tool=tool,path=args["path"],
                    outcome=outcome,reason=reason)
                if repeated:
                    if not commissioned:
                        raise ValueError(f"{ident} on {order['id']} repeated {tool} without a readable input. {reason}") from exc
                    order["observations"][-1]["result"]["create_output"] = args["path"]
                return
            observation = {"tool":tool,"result":result}
            if tool in {"code.test","code.run"}:
                observation["arguments"] = dict(args)
            order["observations"].append(observation)
            if tool == "files.delete":
                log(run, "draft_discarded", actor=ident, order=order["id"], name=result["name"], sha256=result["sha256"])
            if tool in {"files.delete","code.run","code.test","search.query","search.fetch"}:
                run.setdefault("tool_receipts", []).append({"time":time.time(), "actor":ident,
                    "order":order["id"], "inputs":[
                        {k:r[k] for k in ("artifact_id","name","version","owner","sha256") if k in r}
                        for r in (snapshot.values() if tool in {"code.run","code.test"} else refs)], **observation})
            if tool=="code.run" and received and not amendment and s["mode"]=="live":
                failed=native_batch.reopen_crashed_entry(order,scope,snapshot,args,result)
                if failed:
                    log(run,"failed_partial_reopened",actor=ident,order=order["id"],ref=failed,
                        request_id=result.get("request_id"))
            if tool == "artifacts.export" and (ref := exported_output(order,observation)):
                log(run,"workspace_file_exported",actor=ident,order=order["id"],ref=ref)
            return
        if action["kind"]=="submit":
            by_name={r["name"]:r for r in order.get("baseline",[])}
            by_name.update(received)
            changed = {f["name"] for f in action["files"]} | set(action.get("use_exports", []))
            if changed.intersection(amendment.get("siblings", {})):
                raise ModelDecisionError("The requested edit applies only to the named file; preserve the submitted sibling versions.")
            if amendment and amendment["target"]["name"] in changed:
                target = amendment["target"]
                original = space.inspect(target)["text"]
                for f in action["files"]:
                    if f["name"] == target["name"]:
                        limited = checked(native_amendment.audit,run,amendment,f["name"],original,f["text"])
                        if limited != f["text"]:
                            log(run,"amendment_limited_to_requested_edit",base=target)
                            f["text"] = limited
            if action.get("use_exports"):
                obs = order["observations"]
                exports = ready_exports(order, obs, native_file_actions.written_drafts(obs))
                for name in action["use_exports"]:
                    ref = exports[name]
                    if not space.inspect(ref)["text"].strip():
                        raise ModelDecisionError(f"The exported version of {name} is empty. Write the required content.")
                    by_name[name] = ref
            for f in action["files"]:
                by_name[f["name"]]=self._workspace_call(run, space.publish, ident,f["name"],f["text"],grants=order["tools"])
            if (s["mode"]=="live" and not amendment and getattr(space,"runner",None)
                    and s["max_revisions"]>0 and changed):
                from . import native_document_checks as checks

                def preview_guide(guide,package):
                    if min(s["deadline"],run.get("deadline") or s["deadline"])-self.work_time(run)<45:
                        return None
                    receipt=self._workspace_call(run,checks.inspect,space,ident,guide,package,[],
                                                 min(15,self._tool_timeout(s,run)))
                    if receipt and receipt["passed"]:
                        if issue:=native_preflight.example_issue(space.inspect(guide)["text"],receipt):
                            return {**receipt,"passed":False,"reason":issue,"failure_kind":"outcome_mismatch"}
                    return receipt

                def note_preview(receipt,reopened):
                    log(run,"author_guide_rehearsal",order=order["id"],reopened=reopened,**receipt)
                    run.setdefault("tool_receipts",[]).append({"time":time.time(),"actor":ident,
                        "order":order["id"],"automatic":True,"tool":"author_guide_rehearsal","result":receipt})

                reopened=checks.rehearse(order,assignment,scope,changed,by_name,workspace,
                                         inspect_guide=preview_guide,record=note_preview)
                changed.difference_update(reopened)
            pending = [n for n in assignment["outputs"] if n not in changed]
            if pending:
                for name in required:
                    if name in changed:
                        received[name] = by_name[name]
                        if name not in action.get("use_exports", ()):
                            log(run, "workspace_file_exported", actor=ident, order=order["id"], ref=by_name[name])
                order.update(received_files=received, received_scope=scope)
                log(run, "partial_submission", actor=ident, order=order["id"], files=list(received.values()), pending=pending)
                return
            files=[by_name[name] for name in order["outputs"]]
            # A correction may be satisfied by newly handed-in evidence. Rechecking the same
            # bytes against the same evidence, however, cannot advance a returned order.
            external_inputs = [r for r in direct_refs if r["name"] not in order["outputs"]]
            _, external_receipts = native_evidence.lineage(manifests, external_inputs)
            inputs_used = sorted({native_evidence.key(r) for r in external_inputs}
                                 | {native_evidence.key(row["file"]) for row in external_receipts})
            sources = {digest([obs["result"]["url"], obs["result"]["text"]]) for obs in order["observations"]
                       if obs["tool"] == "search.fetch" and obs["result"].get("ok")
                       and obs["result"].get("body_fetched") and obs["result"].get("url") and obs["result"].get("text")}
            base = {r["name"]:r["sha256"] for r in order.get("baseline",[])}
            returned = order.get("pending_outputs", [])
            unchanged_sources = [n for n, ref in order.get("dependency_bases", {}).items()
                                 if by_name[n]["sha256"] == ref["sha256"]]
            if unchanged_sources or (returned and all(by_name[n]["sha256"] == base.get(n) for n in returned)
                    and inputs_used == order.get("submitted_inputs")
                    and not sources.difference(order.get("submitted_sources", []))):
                names = ", ".join(f"{n} v{by_name[n]['version']}" for n in unchanged_sources or returned)
                reason = (f"The dependency repair requires changed content: {names}." if unchanged_sources
                          else f"The returned files still have identical content and evidence: {names}.")
                log(run,"unchanged_revision",actor=ident,order=order["id"],files=[by_name[n] for n in returned])
                order.pop("received_files", None)
                order.pop("received_scope", None)
                if order.get("unchanged_revision"):
                    raise ValueError(reason + " The author repeated the same submission after correction.")
                order["unchanged_revision"] = True
                order["feedback"] = order.get("feedback","") + "\n" + reason + " Apply the outstanding repair to the actual files."
                return
            order.update(submitted_inputs=inputs_used,
                         submitted_sources=sorted(sources.union(order.get("submitted_sources", []))))
            submitted = [by_name[name] for name in required]
            receipt = native_evidence.record_lookup(space, order, submitted, lookup_handoff)
            native_evidence.attach(manifests, submitted, refs, receipt)
            order.update(files=files,status="done",summary=action["summary"])
            order.pop("received_files", None)
            order.pop("received_scope", None)
            order.pop("pending_outputs",None)
            order.pop("dependency_bases",None)
            run["staged_files"].extend(r for r in files if r not in run["staged_files"])
            for ref in files:
                if ref["name"] in run.get("feedback_bases", {}):
                    run["feedback_bases"][ref["name"]] = ref
            log(run,"author_submitted",actor=ident,order=order["id"],files=files)
            return
        if action["kind"]!="review":
            raise ValueError("Unknown member action")
        opened={r["name"]:r for r in targets}
        failures=[]
        for item in action["items"]:
            r=opened[item["name"]]
            if item["sha256"]!=r["sha256"]:
                raise ValueError("Judgment identifies a different version")
            if (r["name"].lower().endswith((".md",".txt",".rst"))
                    and (s["mode"] == "live" or getattr(space,"runner",None))):
                guide = self._guide_evidence(run,s,space,ident,r,workspace.values())
                if guide:
                    item["document_examples"] = guide.get("request_id")
                    if not guide["passed"]:
                        from .native_document_checks import require_repair
                        require_repair(item, guide)
            if r["name"] in run["deliverables"]:
                current_text = next(f["text"] for f in inputs if f["name"] == r["name"] and f["sha256"] == r["sha256"])
                if run.get("numeric_review_routes",{}).get(order["id"])==r["name"]:
                    from .native_plan_repair import verify_numeric_review
                    verify_numeric_review(item,r,ident,[r["name"]],current_text)
                native_editions.check_vote(run, r, current_text, item)
                independent.apply(second_read,item,r,current_text)
                if s["mode"]=="live" and item["verdict"]=="pass":
                    issue=native_preflight.shape_issue(r["name"],current_text)
                    if issue:
                        item.update(verdict="revise",reason=issue,correction=issue,current_excerpt=current_text[:120])
                    elif r["name"].lower().endswith((".md",".txt",".rst",".markdown")):
                        cases=native_preflight.scope_checks(run["goal"],current_text)
                        if cases:
                            finding=checked(native_preflight.verify_scope,self.actor(s,ident),r,cases,decide)
                            if self._updates(s,run):
                                return
                            log(run,"joint_claim_checked",actor=ident,ref=r,count=len(cases),supported=not finding)
                            if finding:
                                quote,issue=finding
                                item.update(verdict="revise",reason=issue,correction=issue,current_excerpt=quote)
            row={"actor_id":ident,"order_id":order["id"],"ref":r,**item}
            row["clearance_key"] = keys[r["name"]]
            if r["name"] in cleared:
                run["reviews"] = [v for v in run["reviews"] if v["order_id"] != order["id"] or v["ref"] != r]
            run["reviews"].append(row)
            log(run,"independent_review",**row)
            if item["verdict"]!="pass":
                failures.append(row)
        if failures:
            order["reinspection"] = True
            order["feedback"] = ("Superseded decisions applied to " +
                ", ".join(f"{item['name']} v{item['ref']['version']}" for item in failures) +
                ". Inspect the newly opened files against the requirements and current evidence. "
                "A finding needs a passage or execution result still present in this snapshot.")
            corrections = {}
            for f in failures:
                author=next(o for o in run["orders"] if f["name"] in o["outputs"])
                basis = f.get("current_excerpt") or f.get("failed_request_id") or ""
                corrections.setdefault(author["id"], []).append(
                    f'{f["name"]} v{f["ref"]["version"]}: {f["reason"]}. Required correction: {f["correction"]}'
                    + (f" Current evidence: {basis}" if basis else ""))
            for ident, notes in corrections.items():
                by_id(run["orders"], ident)["feedback"] = "\n".join(notes)
            names = [f["name"] for f in failures]
            if (order.get("shared_check") and set(names).intersection(order.get("shared_outputs", ()))
                    and any("shared-check.json" in o["outputs"] for o in run["orders"])):
                names.append("shared-check.json")
            self._rework(s,run,names,dependency_review=(order, failures, upstream_candidates, inputs))
        else:
            votes = {v["name"]:v for v in run["reviews"] if v["order_id"] == order["id"] and v["verdict"] == "pass"}
            missing = [n for n in opened if n not in votes]
            if missing:
                order["votes_due"] = missing
                log(run, "partial_review", actor=ident, order=order["id"], pending=missing)
                return
            order.pop("votes_due", None)
            run["reviews"] = [v for v in run["reviews"] if v["order_id"] != order["id"]] + [votes[n] for n in opened]
            for note in order.get("dependency_rechecks", {}).values():
                log(run, "dependency_rechecked", reviewer=ident, order=order["id"],
                    previous_source=note["source"], previous_target=note["target"],
                    source=opened[note["source"]["name"]], target=opened[note["target"]["name"]])
            order["status"]="done"

    def _rework(self,s,run,names,*,requester=False,dependency_review=None):
        # Historical runs recorded one total. Recover the user-initiated portion from accepted decisions.
        if "requester_revision_count" not in run:
            run["requester_revision_count"] = sum(
                1 for e in run["events"] if e["event"] == "requester_decision"
                and e.get("decision") in {"revise","reject"} and e.get("feedback"))
        used = run["requester_revision_count"] if requester else run["revision_count"] - run["requester_revision_count"]
        if used >= s["max_revisions"]:
            kind = "Requester" if requester else "Internal"
            raise ValueError(f"{kind} revision limit reached. Retrieve the staged files and outstanding findings.")
        if requester:
            run["requester_revision_count"] += 1
        if dependency_review:
            names = [*names, *native_dependency_repair.commission(run, *dependency_review, log)]
        held = set(names).intersection(run.get("named_amendment", {}).get("siblings", {}))
        if held:
            raise ValueError("Independent review found an outstanding issue outside the named amendment in "
                             + ", ".join(sorted(held)) + ". Its submitted version is preserved. "
                             "See the review findings for the separate correction.")
        run["revision_count"]+=1
        self._reset_orders(run,names)

    def _learn(self,s,run,receipt):
        """Only promote a procedure once a requester signs the exact chain that used it."""
        def keep(actor, capability, lesson, hashes, kind="success"):
            native_memory.remember(s, actor, {
                "actor_id": actor, "source": receipt, "kind": kind, "capability": capability,
                "lesson": lesson, "evidence": hashes,
            })

        # Only follow the signed editions and their recorded production inputs.
        # A reviewer can open unrelated files in the same batch.
        signed = run["delivery"]["files"]
        support, _ = native_evidence.lineage(s.get("evidence_lineage", {}), signed)
        proofs_by_order = {}
        for producer in run["orders"]:
            for ref in producer["files"]:
                if (ref not in signed and ref not in support) or ref["owner"] != producer["actor_id"]:
                    continue
                proofs_by_order.setdefault(producer["id"], []).append(ref)
                _, votes = assigned_reviews(run, producer, ref)
                for reviewer, vote in votes.items():
                    if vote["verdict"] == "pass":
                        proofs_by_order.setdefault(reviewer, []).append(ref)
        handoffs = []
        for order in run["orders"]:
            if order["capability"] == "publish":
                # A signed package proves the pre-publication handoff only.
                requested = order.get("git_request", {}).get("files", [])
                if requested and all(r in run["delivery"]["files"] for r in requested):
                    handoffs.append("publish")
                    keep(order["actor_id"], "publish",
                         "Queue a Git preview using independently reviewed files. Require a separate "
                         "human decision on the exact diff before publishing.",
                         [r["sha256"] for r in requested])
                continue
            included = proofs_by_order.get(order["id"], [])
            if not included:
                continue
            handoffs.append(order["capability"])
            proofs = [ref["sha256"] for ref in included]
            scope = order["files"] or [v["ref"] for v in run["reviews"] if v["order_id"] == order["id"]]
            if any(ref not in included for ref in scope):
                # Free text about the original order might describe a withdrawn sibling.
                keep(order["actor_id"], order["capability"],
                     "Recheck the final delivery scope and exact versions before relying on earlier checks.", proofs)
                continue
            keep(order["actor_id"],order["capability"],
                 "A confirmed workflow used these observable checks. Reassess relevance to the new task: "+
                 (order.get("activity") or order["goal"])[:150]+" — "+"; ".join(order["acceptance"])[:700],proofs)
            if order.get("feedback"):
                keep(order["actor_id"],order["capability"],
                     "A returned version needed this correction before the final package was signed: "+
                     order["feedback"][:500],proofs,kind="correction")
        keep(s["leader_id"],"planning","Check each commissioned output against its current independent verdict "
             "before accepting the package. In this signed task the handoffs were: "+
             ", ".join(handoffs),[r["sha256"] for r in signed])

    def _guide_evidence(self,run,s,space,actor,guide,visible):
        from . import native_document_checks as checks
        package = checks.packages(run,visible)
        if not any(n.endswith(".py") for n in package):
            return None
        timeout = self._tool_timeout(s,run)
        record = self._workspace_call(run,checks.inspect,space,actor,guide,package,
                                      run["events"],timeout)
        if record and "event" not in record:
            log(run,"document_examples_checked",**record)
            run.setdefault("tool_receipts", []).append({"time":time.time(), "actor":actor, "automatic":True,
                "tool":"document_examples_checked", "result":record})
        if record and record["passed"] and s["mode"]=="live":
            issue=native_preflight.example_issue(space.inspect(guide)["text"],record)
            if issue:
                log(run,"document_outcome_mismatch",actor=actor,ref=guide,request_id=record.get("request_id"),reason=issue)
                # Preserve the process-level receipt, return the separate semantic finding.
                return {**record,"passed":False,"reason":issue,"failure_kind":"outcome_mismatch"}
        return record

    def _release(self,s,run):
        from . import native_release_purpose
        from .native_delivery_scope import release_manifest
        from .native_release_passages import ReleaseReading
        run["deliverables"], scope_changes = release_manifest(run)
        if scope_changes:
            log(run, "delivery_scope_reconciled", changes=scope_changes, deliverables=run["deliverables"])
        refs, reviews = [], []
        for name in run["deliverables"]:
            producer = next((o for o in run["orders"] if name in o["outputs"]), None)
            r = next((r for r in (producer["files"] if producer else ()) if r["name"] == name
                      and r["owner"] == producer["actor_id"]), None)
            if r is None:
                raise ValueError("Missing actual submission: "+name)
            expected, votes = assigned_reviews(run, producer, r)
            pending = [ident for ident in expected if votes.get(ident, {}).get("verdict") != "pass"]
            if not expected or pending:
                raise ValueError(f"No current independent clearance for {name} v{r['version']}: "
                                 + (", ".join(pending) or "missing assigned reviewer"))
            reviews.extend(votes.values())
            refs.append(r)
        if not refs:
            raise ValueError("No customer product was submitted")
        # A later application submission can invalidate a guide's older passing replay.
        release_inputs = [*run.get("prior",[]), *refs]
        if any(r["name"].endswith(".py") for r in release_inputs) and any(
                r["name"].lower().endswith((".md",".txt",".rst")) for r in refs):
            from .native_document_checks import correction
            check_space = self.space(s)
            for vote in reviews:
                if not (s["mode"]=="live" or getattr(check_space,"runner",None)) or not vote["ref"]["name"].lower().endswith((".md",".txt",".rst")):
                    continue
                guide = self._guide_evidence(run,s,check_space,vote["actor_id"],vote["ref"],release_inputs)
                if guide:
                    log(run, "release_guide_check", ref=vote["ref"], actor=vote["actor_id"],
                        request_id=guide.get("request_id"), assets=guide.get("asset_versions", []),
                        passed=guide["passed"])
                if guide and not guide["passed"]:
                    name = vote["ref"]["name"]
                    producer = next(o for o in run["orders"] if name in o["outputs"])
                    producer["feedback"] = correction(guide)
                    return self._rework(s,run,[name])
        lead=self.actor(s,s["leader_id"])
        files=self._workspace_call(run, self.space(s).open_files, lead["actor_id"],refs,grants=["files.read"])
        for file in files:
            if s["mode"]=="live" and (issue:=native_preflight.shape_issue(file["name"],file["text"])):
                name=file["name"]
                next(o for o in run["orders"] if name in o["outputs"])["feedback"]=issue
                log(run,"table_shape_held",name=name,sha256=file["sha256"],reason=issue)
                return self._rework(s,run,[name])
            check = native_editions.inspect(run, file["name"], file["text"])
            if check and check["issues"]:
                name = file["name"]
                producer = next(o for o in run["orders"] if name in o["outputs"])
                producer["feedback"] = " ".join(check["issues"])
                log(run, "edition_held", name=name, sha256=file["sha256"], check=check)
                return self._rework(s, run, [name])
        editions = {r["name"]:public_name(r["name"],r)["target_selector"] for r in refs}
        authority = native_release_purpose.sources(run)
        purposes = native_release_purpose.cases(files, editions)
        disputes = [{"order_id":e["order_id"], "decision":e["decision"], "targets":e["targets"]}
                    for e in run["events"] if e["event"] == "leader_version_adjudication" and
                    any(t.get("current",{}).get("artifact_id") == r["artifact_id"]
                        and t["current"].get("version") == r["version"] for t in e["targets"] for r in refs)]
        reading = ReleaseReading(authority,files,purposes)
        for attempt in range(3):
            library, choices = reading.view()
            can_read = attempt < 2 and any(doc["pages"] > 1 for doc in library.values())
            options = ["deliver","revise"] + (["read_page"] if can_read else [])
            decision_schema = text_schema("LeaderAcceptance",{"decision":{"enum":options},"name":{"type":"string"},
                                         "reason":{"type":"string"}})
            decision_schema["properties"]["target_ref"] = {"enum":list(editions.values())}
            decision_schema["allOf"] = [{"if":{"properties":{"decision":{"const":"revise"}}},
                                          "then":{"required":["target_ref"]}}]
            if purposes:
                decision_schema["properties"]["checks"] = reading.schema(choices)
                decision_schema["allOf"].append({"if":{"properties":{"decision":{"const":"deliver"}}},
                                                  "then":{"required":["checks"]}})
            if can_read:
                decision_schema["properties"].update(document={"enum":list(library)},page={"type":"integer","minimum":1})
                decision_schema["allOf"].append({"if":{"properties":{"decision":{"const":"read_page"}}},
                                                  "then":{"required":["document","page"]}})
            result=checked(self.decision(s,run),[{"role":"system","content":lead["instructions"]},
                {"role":"user","content":{"duty":native_release_purpose.INSTRUCTIONS+
                    " Cross-check summaries and tables against each source independently. Compare scope, "
                    "amounts, dates and unknowns across editions. Check that each documented command "
                    "actually demonstrates the claimed outcome. Return a specific contradiction for revision.",
                    "reading":library,"required_check_keys":list(reading.products),
                    "reviews":[{k:v for k,v in review.items() if k in {
                        "actor_id","order_id","ref","verdict","reason","correction"}} for review in reviews],
                    "edition_purposes":purposes,"current_editions":editions,"version_disputes":disputes,
                    "editions_already_signed_in_previous_task":[r["name"] for r in refs if r in run.get("prior", [])]}}],
                decision_schema)
            if self._updates(s,run):
                return
            if result.get("decision") != "read_page":
                break
            if not can_read:
                raise ModelDecisionError("The release reading budget is exhausted. Decide from the available material.")
            checked(reading.open_page,result.get("document"),result.get("page"))
        if s["mode"] == "live" or "checks" in result:
            result = checked(reading.bind,result,choices)
        unresolved = checked(native_release_purpose.verify,result,purposes,authority,files,
                             require_proofs=s["mode"]=="live")
        if unresolved:
            name, defect = unresolved
            log(run,"leader_purpose_unmet",actor=lead["actor_id"],target=editions[name],
                findings=purposes[name]["passages"],reason=defect)
            result = {"decision":"revise","name":name,"target_ref":editions[name],"reason":defect}
        reason=result.get("reason")
        if not isinstance(reason,str) or not reason.strip():
            raise ModelDecisionError("Leader must explain the decision")
        if result.get("decision") == "revise":
            target, selector = result.get("name"), result.get("target_ref")
            if target not in editions or ((selector or s["mode"] == "live") and selector != editions[target]):
                raise ModelDecisionError("This return does not identify the submitted edition. Read current_editions and "
                                         "cite the matching name and target_ref for a remaining defect, or deliver.")
        log(run,"leader_final_check",actor=lead["actor_id"],reason=reason,
            decision=result.get("decision"),target=result.get("name"),files=refs,
            purpose_proofs=result.get("purpose_proofs",[]))
        if result.get("decision")=="revise" and result.get("name") in run["deliverables"]:
            n=result["name"]
            next(o for o in run["orders"] if n in o["outputs"])["feedback"]=reason
            try:
                return self._rework(s,run,[n])
            except ValueError as exc:
                if unresolved and "revision limit reached" in str(exc):
                    raise ValueError(f"{exc} Unfulfilled customer outcome for {editions[n]}: {reason}") from exc
                raise
        if result.get("decision")!="deliver":
            raise ModelDecisionError("Identify the exact file and needed correction, or deliver the checked package")
        if self._expired(run):
            raise TimeoutError("This task's working time expired before the release decision.")
        delivery_id=digest([run["run_id"],refs,run["requirements"],run["revision_count"]])
        run["delivery"]={"delivery_id":delivery_id,"files":refs,"documents":documents(refs),"reason":reason,
                         "status":"AWAITING_HUMAN"}
        limitations = [f"{v['ref']['name']} v{v['ref']['version']}: input path inspected in source; "
                       "operation with external records has not been independently executed."
                       for v in reviews if v.get("external_input_check",{}).get("mode")=="inspected"]
        if limitations:
            run["delivery"]["warnings"] = list(dict.fromkeys(limitations))
        run["status"]="AWAITING_HUMAN"
        log(run, "delivery_offered", delivery_id=delivery_id, files=refs, reason=reason)
        s["receipts"][delivery_id]=dict(run["delivery"])

    def resume(self):
        with _locked(self.directory):
            s=read(self.path)
            if not s["runs"]:
                raise ValueError("Start a task first")
            run=s["runs"][-1]
            with drafts.WorkGate(self.draft_folder(run)) as gate:
                if self._expired(run):
                    if run["status"] in {"PLANNING", "WORKING", "WAITING_HUMAN"}:
                        run.update(status="TIMED_OUT", error="This task's working time has expired.")
                        native_memory.stage_failure(s, run)
                        atomic_json(self.path, s)
                    return self.view(s)
                if drafts.active(drafts.intervals(gate.folder)):
                    return self.view(s)
                self._work_gate = gate
                try:
                    return self._drive(s, run, gate)
                finally:
                    self._work_gate = None

    def _drive(self, s, run, gate):
        self._updates(s,run)
        if blocked_plan(run):
            if self.work_time(run) >= (run.get("deadline") or s["deadline"]):
                run["status"] = "TIMED_OUT"
                native_memory.stage_failure(s, run)
                atomic_json(self.path, s)
                return self.view(s)
            if not run.get("plan_recovery_used"):
                reason = run.pop("error")
                run.update(status="PLANNING", plan_recovery_used=True, decision_retry=reason)
                log(run, "leader_plan_recovery_requested", actor=s["leader_id"], reason=reason)
                atomic_json(self.path, s)
        if (run["status"] == "BLOCKED" and run.get("error") ==
                "No bounded regular file with this name exists in the actor workspace."):
            # Older workers recorded only 'tool', without its name, path, or receipt.
            previous = next((event for event in reversed(run["events"]) if event["event"] == "member_action"), {})
            current = next((o for o in run["orders"] if o["status"] != "done"), None)
            if (current and previous.get("order") == current["id"] and previous.get("action") == "tool"
                    and not current.get("legacy_file_retry")):
                current["legacy_file_retry"] = True
                current["feedback"] = (current.get("feedback","") +
                    "\nThe previous file action failed; its path was not recorded. Check opened_files and "
                    "file_access before proceeding. Create commissioned output with submit or write its contents first.")
                log(run,"legacy_file_action_retry",actor=current["actor_id"],order=current["id"])
                run.pop("error")
                run["status"] = "WORKING"
        if run["status"] == "BLOCKED" and run.get("error","").startswith("Tool files.read unavailable"):
            waiting = next((o for o in run["orders"] if o["status"]!="done"),None)
            if waiting and self._authorize_revision_input(run,waiting):
                run.pop("error",None)
                run["status"]="WORKING"
        while run["status"] in {"PLANNING","WORKING"}:
            run.pop("pending_failure_lessons", None)
            gate.decision = None
            if drafts.active(drafts.intervals(gate.folder)):
                break
            self._updates(s,run)
            try:
                if self.work_time(run)>=(run.get("deadline") or s["deadline"]):
                    raise TimeoutError("This task's working time has expired.")
                step_start = len(run["events"])
                self._step(s,run)
                if pending := run.pop("pending_recovery", None):
                    receipts = native_recovery.step_outcome(run, step_start)
                    log(run, "internal_recovery_result", **pending,
                        outcome="progress_verified" if receipts else "retry_completed", receipts=receipts)
                run.pop("decision_retry",None)
                run.pop("validation_repair", None)
                run.pop("split_response",None)
                run.pop("compact_plan_retry",None)
                run.pop("plan_truncated",None)
                run.pop("rejected_plan",None)
            except drafts.ComposingFeedback:
                atomic_json(self.path,s)
                break
            except TimeoutError as exc:
                if not self._expired(run) and drafts.active(drafts.intervals(gate.folder)):
                    break
                if self._updates(s,run):
                    continue
                run.update(status="TIMED_OUT",error=str(exc))
            except ModelDecisionError as exc:
                if run["status"] == "WORKING" and (pending := native_batch.still_due(run)):
                    exc = ModelDecisionError(str(exc) + pending, proposal=exc.proposal)
                reconnect = (run.pop("connect_retry_due", False) and run.get("decision_retry")
                    and (run.get("deadline") or s["deadline"]) - self.work_time(run) >= 30)
                run.pop("validation_repair", None)
                if run["status"] == "PLANNING" and exc.proposal is not None:
                    run.pop("compact_plan_retry", None)
                    run["rejected_plan"] = exc.proposal
                elif not reconnect:
                    run.pop("rejected_plan", None)
                time_left = self.work_time(run) < (run.get("deadline") or s["deadline"])
                # A correction for invalid evidence can itself be cut off. Permit
                # exactly one size recovery in that case, retaining the original defect.
                previous = run.get("decision_retry", "")
                cut_after_validation = (run.pop("size_retry_due", False) and previous
                    and (run.get("deadline") or s["deadline"]) - self.work_time(run) >= 20)
                # A connection failure before dispatch should not consume a semantic
                # correction. Keep its exact feedback and rejected plan, once only.
                if s["mode"] == "live" and time_left and reconnect:
                    log(run, "correction_connection_retry", reason="ConnectTimeout")
                elif s["mode"] == "live" and time_left and (not previous or cut_after_validation):
                    if not previous and not getattr(self._client, "last_transport_error", None):
                        run["validation_repair"] = True
                    run["decision_retry"]=str(exc) + (" Original defect: " + previous[:400] if previous else "")
                    log(run,"decision_correction_requested",reason=str(exc))
                elif s["mode"]=="live" and (repaired_order:=native_action_repair.recover(
                        run, str(exc), (run.get("deadline") or s["deadline"])-self.work_time(run),
                        getattr(self._client,"last_transport_error",None))):
                    log(run,"focused_correction_requested",order=repaired_order,reason=str(exc)[:500])
                elif (s["mode"] == "live" and time_left and exc.proposal is not None
                        and run["status"] == "PLANNING" and not run.get("plan_recovery_used")):
                    # Spend the existing final planning retry in the worker; this isn't a user decision.
                    run.update(plan_recovery_used=True, decision_retry=str(exc))
                    log(run,"leader_plan_recovery_requested",actor=s["leader_id"],reason=str(exc),automatic=True)
                else:
                    run.update(status="BLOCKED",error=str(exc))
                if run["status"] != "BLOCKED":
                    run["pending_recovery"] = {**native_recovery.checkpoint(s, run),
                                               "reason":str(exc)[:1500], "remedy":"correct the rejected decision in place"}
                    log(run, "internal_recovery_scheduled", **run["pending_recovery"])
            except (ValueError, RuntimeError, OSError) as exc:
                if drafts.active(drafts.intervals(gate.folder)):
                    break
                if self._updates(s,run):
                    continue
                # Keep the last submitted bytes recoverable if a procedure or service fails.
                run.pop("rejected_plan", None)
                run.update(status="BLOCKED",error=str(exc))
            if run["status"] in {"BLOCKED", "TIMED_OUT"}:
                pending = run.pop("pending_recovery", {})
                run["internal_blocker"] = {**native_recovery.checkpoint(s, run), "reason":run.get("error", ""),
                                           "last_remedy":pending.get("remedy")}
                log(run, "internal_recovery_result", **run["internal_blocker"], outcome=run["status"], receipts=[])
                native_memory.stage_failure(s, run)
            atomic_json(self.path,s)
            # Let queued requester commands acquire the gate between member actions.
            with gate.outside():
                pass
        return self.view(s)

    def git_release(self, rid, decision, action_hash=None):
        with _locked(self.directory):
            return native_git.release(self, read(self.path), rid, decision, action_hash, log)

    def review_delivery(self,rid,delivery_id,decision,feedback="",target=None):
        with _locked(self.directory):
            s=read(self.path)
            if decision == "accept-current":
                return self._accept_current(s, rid, delivery_id, feedback)
            run=s["runs"][-1]
            if run["run_id"]!=rid:
                raise ValueError("Stale assignment")
            with _locked(self.directory/"updates"/safe_id(rid),wait=True):
                if drafts.active(drafts.intervals(self.draft_folder(run))):
                    raise ValueError("Submit or cancel the feedback draft before a delivery decision.")
                if self._updates(s,run):
                    raise ValueError("New requester instructions were received. Resume the group before signing.")
                packet=run.get("delivery") or {}
                partial=digest([rid,run["staged_files"]])
                partial_action = delivery_id == partial and not packet and bool(run["staged_files"])
                late=self.work_time(run)>=(run.get("deadline") or s["deadline"])
                if run["status"] in {"SIGNED","CONTINUED_UNSIGNED"} or (run["status"]=="REJECTED" and decision!="continue-unsigned"):
                    raise ValueError("Task already closed")
                if decision=="continue-unsigned" and delivery_id in {partial,packet.get("delivery_id")}:
                    if late and run["status"] in {"PLANNING", "WORKING", "WAITING_HUMAN"}:
                        run["status"] = "TIMED_OUT"
                        native_memory.stage_failure(s, run)
                    if run["status"] in {"BLOCKED", "TIMED_OUT"}:
                        native_memory.close_failure(s, run)
                    run["status"]="CONTINUED_UNSIGNED"
                elif partial_action and decision=="acknowledge":
                    log(run,"requester_acknowledged_receipt",delivery_id=delivery_id)
                elif partial_action and decision in {"revise","reject"} and feedback and target:
                    if late:
                        raise ValueError("The group deadline elapsed. The staged files are still available.")
                    selected=[r for r in run["staged_files"] if target in
                              {public_name(r["name"],r)["target_selector"],public_name(r["name"],r)["download_name"]}]
                    if len(selected)!=1:
                        raise ValueError("Select one precise version of a displayed file")
                    original=selected[0]
                    producer=next((o for o in run["orders"] if original["name"] in o["outputs"]),None)
                    current = current_submission(producer,original["name"],run["staged_files"]) if producer else None
                    if not current:
                        raise ValueError("This submission belongs to an earlier plan. Choose a current submitted file from /files.")
                    if current != original:
                        raise ValueError(f"This file has been superseded. Select {current['name']} v{current['version']} "
                                         f"by {current['owner']} from /files.")
                    run["requirements"].append("Requester revision for "+original["name"]+": "+feedback)
                    native_amendment.begin(run, original, feedback)
                    producer["feedback"]=feedback
                    native_review_versions.record_request(run, [original], feedback)
                    self._rework(s,run,[original["name"]],requester=True)
                    run.pop("error",None)
                    run.pop("decision_retry",None)
                elif packet.get("delivery_id")!=delivery_id or run["status"]!="AWAITING_HUMAN":
                    raise ValueError("Choose the current version offered by the Leader")
                elif decision=="approve":
                    if late:
                        raise ValueError("The group deadline elapsed before signature")
                    run["status"]="SIGNED"
                    packet["status"]="SIGNED"
                    s["receipts"][delivery_id]=dict(packet)
                    if run.get("learn_memory",True):
                        self._learn(s,run,delivery_id)
                elif decision in {"revise","reject"} and feedback:
                    if late:
                        raise ValueError("The group deadline elapsed")
                    selected=[r for r in packet["files"] if not target or target in
                              {r["name"],public_name(r["name"],r)["target_selector"],public_name(r["name"],r)["download_name"]}]
                    if not selected:
                        raise ValueError("Target is not in this exact package")
                    names=[r["name"] for r in selected]
                    if target:
                        native_amendment.begin(run, selected[0], feedback)
                    else:
                        run.pop("named_amendment", None)
                    native_review_versions.record_request(run, selected, feedback)
                    run["requirements"].append("Requester revision for "+", ".join(names)+": "+feedback)
                    for o in run["orders"]:
                        if set(names).intersection(o["outputs"]):
                            o["feedback"]=feedback
                    self._rework(s,run,names,requester=True)
                elif decision=="reject":
                    run["status"]="REJECTED"
                elif decision=="acknowledge":
                    log(run,"requester_acknowledged_receipt",delivery_id=delivery_id)
                else:
                    raise ValueError("Use approve, revise with feedback, reject, acknowledge or continue-unsigned")
                log(run,"requester_decision",decision=decision,delivery_id=delivery_id,feedback=feedback)
                if run["status"] == "REJECTED":
                    native_memory.close_failure(s, run)
                if run["status"] in {"SIGNED","REJECTED","CONTINUED_UNSIGNED"}:
                    run["closed_at"]=time.time()
                atomic_json(self.path,s)
        return self.resume() if run["status"]=="WORKING" else self.view(s)

    def _accept_current(self, s, rid, delivery_id, feedback):
        run = next((r for r in s["runs"] if r["run_id"] == rid), None)
        if run is None:
            raise ValueError("Unknown assignment")
        packet = run.get("delivery") or {}
        already_signed = (run["status"] == "SIGNED" and packet.get("acceptance_mode") == "human_override"
                          and packet.get("delivery_id") == delivery_id)
        if not already_signed:
            if run is not s["runs"][-1] and run["status"] != "CONTINUED_UNSIGNED":
                raise ValueError("Only a previously continued unsigned assignment can be signed retrospectively")
            folder = self.directory / "updates" / safe_id(rid)
            with _locked(folder, wait=True):
                signed_at = time.time()
                if drafts.active(drafts.intervals(folder)):
                    raise ValueError("Submit or cancel the feedback draft before signing.")
                deadline = run.get("deadline") or s["deadline"]
                offer = self._signoff_offer(run, deadline, self.work_time(run, signed_at))
                if not offer or offer["delivery_id"] != delivery_id:
                    raise ValueError("Choose the exact current human sign-off offer with at least one submitted customer file.")
                for ref in offer["files"]:
                    self.archived_file(ref)
                packet = {**offer, "status":"SIGNED", "signed_at":signed_at, "reason":feedback}
                run["delivery"] = packet
                run["status"] = "SIGNED"
                run.setdefault("closed_at", signed_at)
                run["signed_at"] = signed_at
                s["receipts"][delivery_id] = dict(packet)
                log(run,"requester_decision",decision="accept-current",delivery_id=delivery_id,feedback=feedback,
                    acceptance_mode="human_override", source_status=offer["source_status"], late=offer["late"])
                native_memory.override(s, run)
                atomic_json(self.path,s)
        result = self.view(s)
        result["signoff"] = {k:packet[k] for k in ("run_id","task_number","delivery_id","status","acceptance_mode","late")}
        return result
