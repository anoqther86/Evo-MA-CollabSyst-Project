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
from . import native_file_actions, native_work, native_recovery
from . import native_version_dispute
from .native_io import WorkspaceFileMissing
from . import native_questions, native_evidence, native_review_packet, native_review_versions
from . import feedback_draft as drafts
from .model import TrustedModelClient
from .native_exports import exported_drafts, exported_output, feedback_base, ready_exports, retain_legacy_exports
from .native_space import NativeSpace, archived_handoff
from .native_signoff import assigned_reviews, current_submission, override_offer
from .public_files import public_name
from .session import _locked
from .task_sources import effective_source_mode, restricted_sources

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
    def __init__(self, settings, session_id):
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
            seconds = 13 * 60
        if seconds <= 0 or min(revisions, clarifications) < 0:
            raise ValueError("Invalid workflow limit")
        with _locked(self.directory):
            if self.path.exists():
                raise ValueError("A team with this session ID already exists")
            s = {"runtime":"prompt-native", "session_id":self.session_id, **roster, "mode":mode,
                 "screen_questions":mode == "live",
                 "source_mode":source_mode, "task_queue":queue, "task_count":count or len(queue) or None,
                 "seconds":seconds, "deadline":None, "max_revisions":revisions, "max_clarifications":clarifications,
                 "runs":[], "memories":{}, "receipts":{}}
            if mode == "live" and self.settings.provider:
                s["model_provider"] = self.settings.provider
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
        return now - drafts.paused_seconds(drafts.intervals(self.draft_folder(run)), now)

    def pending_instructions(self, run):
        folder = self.draft_folder(run)
        applied = set(run.get("update_ids", ()))
        return [r for r in drafts.updates(folder, drafts.intervals(folder)) if r["id"] not in applied]

    def _workspace_call(self, run, operation, *args, **kwargs):
        """Opening inputs or publishing a file can launch a slow member process."""
        gate = self._work_gate
        with gate.outside() if gate else nullcontext():
            result = operation(*args, **kwargs)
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
            if action == "begin" and (run["status"] in {"SIGNED","REJECTED","CONTINUED_UNSIGNED","TIMED_OUT"}
                    or now - drafts.paused_seconds(rows, now) >= (run.get("deadline") or state["deadline"])):
                raise ValueError("Feedback can be edited while the task is open and has working time remaining.")
            if base_ref and action != "begin":
                raise ValueError("Choose a base version when opening the feedback draft.")
            drafts.change(folder, rows, action, rid, draft_id, message, now, base=feedback_base(run, base_ref))
        from .native_cli import status
        return status(self)

    def decision(self, s, run, *, private=False):
        def generate(messages, schema):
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
                if gate:
                    gate.decision = {"key":key,"content":response}
                return response
            if self._client is None:
                from .native_provider import group_provider
                source = group_provider(s, self.ledger_path)
                if source == self.settings.provider:
                    self._client = TrustedModelClient(self.settings, self.ledger_path)
                elif source == "hkgai" and self.settings.provider == "deepseek":
                    self._client = TrustedModelClient(self.settings, self.ledger_path, continue_from_hkgai=True)
                else:
                    raise ValueError("The configured provider does not match the provider bound to this group.")
            deadline = run.get("deadline") or s["deadline"]
            left = 60 if private else min(deadline,s["deadline"]) - self.work_time(run)
            if left <= 0:
                raise TimeoutError("This task's working time has expired.")
            if not private and schema.get("title") in {"WorkPlan", "ClassroomWorkAction"}:
                # Keep the ticking clock outside the key for a decision deferred by the requester.
                packet = json.loads(messages[-1]["content"])
                current_files = {r["name"] for order in run["orders"] for r in order.get("files", [])}
                packet["work_progress"] = {
                    "task_allowance_s":round(deadline - run["started_at"]),
                    "task_remaining_s":max(0, int(left)),
                    "group_remaining_s":max(0, int(left + s["deadline"] - deadline)),
                    "later_tasks":s["task_count"] - run["task_number"] if s["task_count"] else None,
                    "orders_remaining":sum(o["status"] != "done" for o in run["orders"]),
                    "products_awaiting_submission":[n for n in run["deliverables"] if n not in current_files]}
                messages = [*messages[:-1], {**messages[-1], "content":canonical_json(packet)}]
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
                    correction = "No proposal was received. Return a minimal complete plan with independent checking now."
                else:
                    correction = ("Correct the previous decision format or work order. "
                                  "Keep the original requirement and permissions. Validation feedback: "+note[:800])
                messages = [*messages, {"role":"user", "content":correction}]
            producing = any(branch.get("title") == "Submit" for branch in schema.get("oneOf", []))
            window = min(left, 90 if producing else 75 if retrying_plan else 45)
            with gate.outside() if gate else nullcontext():
                result = self._client.generate_json(messages, schema, Budget(steps_remaining=1, remaining_seconds=window))
            if gate and drafts.active(drafts.intervals(gate.folder)):
                if result.ok and isinstance(result.content, dict):
                    run["deferred_decision"] = {"key":key,"content":result.content}
                raise drafts.ComposingFeedback
            if not result.ok or not isinstance(result.content, dict):
                failure = getattr(self._client, "last_transport_error", None)
                if failure == "output_truncated":
                    raise ModelDecisionError("Your previous JSON action reached the output-token limit. "
                        "Return a smaller complete action. For a large file, stage one section with files.write "
                        "and continue with append_after_sha256 before export and submission.")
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
        base["api_calls"] = len(read(self.ledger_path)["calls"]) if self.ledger_path.exists() else 0
        base["remaining_seconds"] = s["seconds"]
        base["group_limit_seconds"] = s["seconds"]
        base["group_remaining_seconds"] = s["seconds"]
        if history:
            base["runs"] = [self.public_run(r, group_deadline=s["deadline"], source_mode=s["source_mode"]) for r in s["runs"]]
        if s["runs"]:
            current=s["runs"][-1]
            base.update(self.public_run(current, group_deadline=s["deadline"], source_mode=s["source_mode"]))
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

    def public_run(self, run, *, group_deadline=None, source_mode="local_only"):
        result = {k:run[k] for k in ("run_id","task_number","goal","status","requirements","deliverables",
                                   "reviews","delivery","question","events","error","staged_files","closed_at","signed_at") if k in run}
        visible = {*native_work.Order.model_fields, "status", "files", "summary", "pending_outputs", "baseline"}
        result["orders"] = []
        for order in run["orders"]:
            public = {k:v for k,v in order.items() if k in visible}
            public["exports"] = [ref for observation in order.get("observations", ())
                                 if (ref := exported_output(order, observation))]
            result["orders"].append(public)
        result["exported_files"] = exported_drafts(run)
        if blocked_plan(run):
            result["plan_recovery"] = "used" if run.get("plan_recovery_used") else "available"
        if run["status"] in {"BLOCKED", "TIMED_OUT"} and run.get("internal_blocker"):
            result["internal_blocker"] = run["internal_blocker"]
        result["task_source_mode"] = effective_source_mode(source_mode, run)
        deadline = run.get("deadline") or group_deadline
        now = time.time()
        intervals = drafts.intervals(self.draft_folder(run))
        active = drafts.active(intervals)
        result["feedback_clock_revision"] = 2*len(intervals) - bool(active)
        if active:
            result.update(status="COMPOSING_FEEDBACK", resume_status=run["status"], feedback_draft=active)
            return result
        offer = self._signoff_offer(run, deadline, now - drafts.paused_seconds(intervals, now))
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
            elif runs:
                # Fold the completed task's frozen intervals into the next task's wall-clock deadline.
                s["deadline"] += drafts.paused_seconds(drafts.intervals(self.draft_folder(runs[-1])), now)
            if now >= s["deadline"]:
                raise ValueError("The group deadline has expired")
            space = self.space(s)
            refs = [space.supply(name, body) for name, body in (materials or {}).items()]
            previous = runs[-1].get("delivery") if runs and runs[-1]["status"] == "SIGNED" else None
            run = {"run_id":rid, "task_number":i+1, "goal":goal, "status":"PLANNING","requirements":[],
                   "materials":refs,"prior":previous["files"] if previous else [],"orders":[], "deliverables":[],
                   "reviews":[], "staged_files":[], "events":[], "revision_count":0, "clarification_count":0,
                   "script":list(script or []), "started_at":now}
            remaining_tasks = s["task_count"] - i if s["task_count"] else 1
            allowance = timeout_seconds if timeout_seconds is not None else (s["deadline"] - now) / remaining_tasks
            run["deadline"] = min(s["deadline"], now + allowance)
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
                o["baseline"] = o.get("files") or o.get("baseline", [])
                self._authorize_revision_input(run, o)
                requested = [name for name in o["outputs"] if name in names]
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
        changed = False
        replan = False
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
                native_review_versions.record_request(run, [base], message)
                detail["base"] = base
                message = f"Requester selected {base['name']} v{base['version']} by {base['owner']} as the base version: {message}"
            run["requirements"].append(message)
            log(run,"requester_update_received_by_leader", actor=s["leader_id"], message=message, **detail)
            replan = True
        if replan:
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
            run.pop("compact_plan_retry", None)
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
            if run["run_id"] != rid or run["status"] in {"SIGNED","CONTINUED_UNSIGNED","TIMED_OUT","REJECTED"}:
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
            elif explain:
                result=self.decision(s,run)([{"role":"system","content":self.actor(s,q["actor"])["instructions"]},
                    {"role":"user","content":{"request":explain, "question":q["text"],"goal":run["goal"],
                     "instruction":"Explain the choices plainly with an example. Leave the question open."}}],
                    text_schema("ExplainQuestion",{"explanation":{"type":"string"}}))
                log(run,"explanation",actor=q["actor"],text=result["explanation"])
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

    def _inputs(self, run, order=None):
        refs = list(run["materials"])
        pinned = run.get("feedback_bases", {})
        earlier = [r for r in run["prior"] if r["name"] not in pinned] + run.get("prior_work", [])
        if order is None:
            refs += earlier
        else:
            current = []
            source = order.get("public_evidence_order")
            if source and source != order["id"] and source not in order["depends_on"]:
                current.extend(by_id(run["orders"], source).get("files", []))
            for dep in order["depends_on"]:
                upstream = by_id(run["orders"], dep)
                current.extend(upstream.get("files", []))
                if upstream["capability"] == "review" and upstream["status"] == "done":
                    # The reviewer signs the author's bytes rather than publishing another copy.
                    current.extend(vote["ref"] for vote in run["reviews"]
                                   if vote["order_id"] == dep and vote["verdict"] == "pass")
            assigned_names = {r["name"] for r in current + order.get("baseline", [])}
            current.extend(r for r in order.get("internal_support", []) if r["name"] not in assigned_names)
            refs += [r for r in earlier if r["name"] not in
                     {x["name"] for x in current + order.get("baseline",[])}]
            refs += current + order.get("baseline",[])
        return list({(r["artifact_id"],r["version"]):r for r in refs}.values())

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
        if run.get("prior_signoff"):
            feedback += "\nPrior files were accepted directly by the requester. Preserve these limitations when reusing them: "+canonical_json(run["prior_signoff"])
        if run["status"] == "PLANNING":
            inputs = self._workspace_call(run, space.open_files, lead["actor_id"], self._inputs(run), grants=["files.read"])
            p = checked(native_work.plan,decide,actor=lead,roster=s["actors"],goal=run["goal"],tools=catalog,
                inputs=inputs,feedback=feedback,memories=s["memories"].get(lead["actor_id"],[]),
                unsigned=run.get("unsigned_inputs"), scope_updates=[v for v in run["requirements"] if v != DELEGATE_ROUTINE],
                compact_after_timeout=bool(run.get("compact_plan_retry")))
            if self._updates(s,run):
                return
            if p.get("question"):
                return self.question(s,run,lead["actor_id"],p["question"],"PLANNING")
            run["orders"]=[{**o,"status":"queued","files":[],"observations":[]} for o in p["orders"]]
            for scheduled in run["orders"]:
                if scheduled.get("prior_drafts"):
                    scheduled["internal_support"] = [r for r in run["unsigned_inputs"]["files"] if r["name"] in scheduled["prior_drafts"]]
                    scheduled["internal_guidance"] = "These earlier drafts were never signed. Verify any reused content and outstanding findings: " + canonical_json(run["unsigned_inputs"]["warnings"])
            run["deliverables"]=p["deliverables"]
            run["status"]="WORKING"
            log(run,"leader_issued_plan", actor=lead["actor_id"], orders=[o["id"] for o in p["orders"]],
                deliverables=p["deliverables"])
            return
        order=next((o for o in run["orders"] if o["status"]!="done"),None)
        if order is None:
            return self._release(s,run)
        if order.get("lookup_request"):
            if {"search.query", "search.fetch"}.issubset(catalog):
                return self._assign_lookup(s, run, order)
            return self.question(s, run, order["actor_id"], order.pop("lookup_request"), "WORKING")
        if any(by_id(run["orders"],dep)["status"]!="done" for dep in order["depends_on"]):
            raise ValueError("Order prerequisites have not been submitted")
        ident=order["actor_id"]
        refs=self._inputs(run,order)
        manifests = native_evidence.manifests(s, space, lookup_handoff)
        support, receipts = native_evidence.lineage(manifests, refs)
        direct_refs = list(refs)
        if order["capability"] == "review":
            refs += support
        elif receipts:
            attached = {native_evidence.key(r) for r in refs}
            refs += [r["file"] for r in receipts if native_evidence.key(r["file"]) not in attached]
        inputs=self._workspace_call(run, space.open_files, ident,refs,grants=order["tools"]) if refs else []
        if order["capability"] == "review":
            native_evidence.verify_opened(refs, inputs, ident)
        target_orders = [by_id(run["orders"], dep) for dep in order["depends_on"]] if order["capability"] == "review" else []
        target_orders = [producer for producer in target_orders if producer.get("lookup_for") != order["id"]]
        targets=[r for producer in target_orders for r in producer["files"] if r["name"] in run["deliverables"]]
        if order["capability"]=="review" and not targets:
            targets=[r for producer in target_orders for r in producer["files"]]
        if order["capability"] == "review" and receipts:
            supplementary = [r for r in direct_refs if r not in targets]
            receipts = native_evidence.target_receipts(manifests, targets, supplementary, receipts)
        if any(r["owner"] == ident for r in targets):
            raise ValueError("A producer cannot certify their own file")
        workspace = (native_review_packet.workspace_files(refs, direct_refs, targets)
                     if order["capability"] == "review" else {r["name"]:r for r in refs})
        memories=s["memories"].get(ident,[])
        assignment={field:order[field] for field in native_work.Order.model_fields if field in order}
        assignment["tools"] = [name for name in order["tools"] if name in catalog]
        if order.get("pending_outputs"):
            assignment["outputs"] = order["pending_outputs"]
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
        review_snapshot = digest([refs, run["requirements"], run["revision_count"]]) if order["capability"] == "review" else None
        ruling = order.get("version_ruling")
        ruling_note = ruling["guidance"] if ruling and ruling["snapshot"] == review_snapshot else ""
        version_context, previous_targets = [], {}
        if order["capability"] == "review":
            version_context, previous_targets = native_review_versions.context(run, order, targets, inputs, space)
            mismatched = native_version_dispute.disputed_findings({}, version_context)
            if mismatched:
                native_version_dispute.adjudicate(run, order, {}, version_context, mismatched,
                                                  review_snapshot, s["leader_id"], log)
        if order["capability"] == "review" and order_feedback.startswith("At reinspection, check the new versions against your last findings:"):
            order_feedback = "Reinspect the opened versions. Use only findings reproducible in their current text or execution receipts."
        action=checked(native_work.perform,decide,actor=self.actor(s,ident),order=assignment,goal=run["goal"],inputs=inputs,
            previous_targets=previous_targets, version_context=version_context,
            requester_answers=[text for event in run["events"] if
                               (text := event.get({"requester_answer":"text", "requester_update_received_by_leader":"message",
                                                   "requester_decision":"feedback"}.get(event["event"])))],
            source_receipts=receipts, execution_hashes={n:r["sha256"] for n,r in workspace.items()},
            feedback="\n".join((feedback,order_feedback,ruling_note,order.get("lookup_guidance",""),
                                order.get("internal_guidance",""))),memories=memories,
            observations=order["observations"],review_targets=targets,team_tools=catalog,
            require_ask_recipient=s["mode"]=="live",exhausted_handoff=exhausted_handoff,
            shared_check=order.get("shared_check"),shared_outputs=order.get("shared_outputs", ()),
            verify_findings=s["mode"] == "live" or bool(order.get("reinspection")))
        if self._updates(s,run):
            return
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
            memory_sources=[m["source"] for m in memories],opened=[r["sha256"] for r in refs],
            **review_read, **({"need":action["need"]} if action["kind"]=="ask" and action.get("need") else {}))
        if order["capability"] == "review" and (disputed := native_version_dispute.disputed_findings(action, version_context)):
            continuing = native_version_dispute.adjudicate(run, order, action, version_context, disputed,
                                                          review_snapshot, s["leader_id"], log)
            if not continuing:
                return
            action["items"] = [item for item in action["items"] if item not in disputed]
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
            tool, args = action["tool"], action["arguments"]
            try:
                timeout = max(1,min(30,(run.get("deadline") or s["deadline"])-self.work_time(run)))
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
            order["observations"].append(observation)
            if tool == "artifacts.export" and (ref := exported_output(order,observation)):
                log(run,"workspace_file_exported",actor=ident,order=order["id"],ref=ref)
            return
        if action["kind"]=="submit":
            by_name={r["name"]:r for r in order.get("baseline",[])}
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
            if (returned and all(by_name[n]["sha256"] == base.get(n) for n in returned)
                    and inputs_used == order.get("submitted_inputs")
                    and not sources.difference(order.get("submitted_sources", []))):
                names = ", ".join(f"{n} v{by_name[n]['version']}" for n in returned)
                reason = f"The returned files still have identical content and evidence: {names}."
                log(run,"unchanged_revision",actor=ident,order=order["id"],files=[by_name[n] for n in returned])
                if order.get("unchanged_revision"):
                    raise ValueError(reason + " The author repeated the same submission after correction.")
                order["unchanged_revision"] = True
                order["feedback"] = order.get("feedback","") + "\n" + reason + " Apply the outstanding repair to the actual files."
                return
            order.update(submitted_inputs=inputs_used,
                         submitted_sources=sorted(sources.union(order.get("submitted_sources", []))))
            submitted = [by_name[name] for name in assignment["outputs"]]
            receipt = native_evidence.record_lookup(space, order, submitted, lookup_handoff)
            native_evidence.attach(manifests, submitted, refs, receipt)
            order.update(files=files,status="done",summary=action["summary"])
            order.pop("pending_outputs",None)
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
            row={"actor_id":ident,"order_id":order["id"],"ref":r,**item}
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
            self._rework(s,run,names)
        else:
            order["status"]="done"

    def _rework(self,s,run,names,*,requester=False):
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
        run["revision_count"]+=1
        self._reset_orders(run,names)

    def _learn(self,s,run,receipt):
        """Only promote a procedure once a requester signs the exact chain that used it."""
        def keep(actor, capability, lesson, hashes):
            memory={"source":receipt,"capability":capability,"lesson":lesson,"evidence":hashes}
            entries=s["memories"].setdefault(actor,[])
            if memory not in entries:
                entries.append(memory)
                del entries[:-8]

        opened={h for ev in run["events"] if ev["event"]=="member_action" for h in ev["opened"]}
        for order in run["orders"]:
            proofs=[v["ref"]["sha256"] for v in run["reviews"]
                    if v["ref"] in order["files"] or v["order_id"]==order["id"]]
            if not proofs:
                proofs=[r["sha256"] for r in order["files"] if r["sha256"] in opened]
            if not proofs:
                continue
            keep(order["actor_id"],order["capability"],
                 "A confirmed workflow used these observable checks. Reassess relevance to the new task: "+
                 (order.get("activity") or order["goal"])[:150]+" — "+"; ".join(order["acceptance"])[:700],proofs)
            if order.get("feedback"):
                keep(order["actor_id"],order["capability"],
                     "A returned version needed this correction before the final package was signed: "+
                     order["feedback"][:500],proofs)
        keep(s["leader_id"],"planning","Check each commissioned output against its current independent verdict "
             "before accepting the package. In this signed task the handoffs were: "+
             ", ".join(o["capability"] for o in run["orders"]),[r["sha256"] for r in run["delivery"]["files"]])

    def _release(self,s,run):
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
        lead=self.actor(s,s["leader_id"])
        files=self._workspace_call(run, self.space(s).open_files, lead["actor_id"],refs,grants=["files.read"])
        editions = {r["name"]:public_name(r["name"],r)["target_selector"] for r in refs}
        disputes = [{"order_id":e["order_id"], "decision":e["decision"], "targets":e["targets"]}
                    for e in run["events"] if e["event"] == "leader_version_adjudication" and
                    any(t.get("current",{}).get("artifact_id") == r["artifact_id"]
                        and t["current"].get("version") == r["version"] for t in e["targets"] for r in refs)]
        decision_schema = text_schema("LeaderAcceptance",{"decision":{"enum":["deliver","revise"]},"name":{"type":"string"},
                                     "reason":{"type":"string"}})
        decision_schema["properties"]["target_ref"] = {"type":"string",
            "description":"For revise, copy the exact current edition selector for the affected customer file."}
        decision_schema["if"] = {"properties":{"decision":{"const":"revise"}}}
        decision_schema["then"] = {"required":["target_ref"]}
        result=checked(self.decision(s,run),[{"role":"system","content":lead["instructions"]},
            {"role":"user","content":{"duty":"Inspect the submitted bytes and the final independent judgment for every "
                "current customer edition. Return deliver if complete. For revise, supply its name, its target_ref "
                "from current_editions, the concrete remaining defect and the observable correction. Previously named "
                "versions in the request describe the base for editing. The attached receipts identify the actual submission.",
                "goal":run["goal"],"requirements":run["requirements"],"files":files,"reviews":reviews,
                "current_editions":editions,"version_disputes":disputes}}],
            decision_schema)
        if self._updates(s,run):
            return
        reason=result.get("reason")
        if not isinstance(reason,str) or not reason.strip():
            raise ModelDecisionError("Leader must explain the decision")
        if result.get("decision") == "revise":
            target, selector = result.get("name"), result.get("target_ref")
            if target not in editions or ((selector or s["mode"] == "live") and selector != editions[target]):
                raise ModelDecisionError("This return does not identify the submitted edition. Read current_editions and "
                                         "cite the matching name and target_ref for a remaining defect, or deliver.")
        log(run,"leader_final_check",actor=lead["actor_id"],reason=reason,
            decision=result.get("decision"),target=result.get("name"),files=refs)
        if result.get("decision")=="revise" and result.get("name") in run["deliverables"]:
            n=result["name"]
            next(o for o in run["orders"] if n in o["outputs"])["feedback"]=reason
            return self._rework(s,run,[n])
        if result.get("decision")!="deliver":
            raise ModelDecisionError("Identify the exact file and needed correction, or deliver the checked package")
        delivery_id=digest([run["run_id"],refs,run["requirements"],run["revision_count"]])
        run["delivery"]={"delivery_id":delivery_id,"files":refs,"documents":documents(refs),"reason":reason,
                         "status":"AWAITING_HUMAN"}
        run["status"]="AWAITING_HUMAN"
        s["receipts"][delivery_id]=dict(run["delivery"])

    def resume(self):
        with _locked(self.directory):
            s=read(self.path)
            if not s["runs"]:
                raise ValueError("Start a task first")
            run=s["runs"][-1]
            with drafts.WorkGate(self.draft_folder(run)) as gate:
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
                run.pop("compact_plan_retry",None)
                run.pop("rejected_plan",None)
            except drafts.ComposingFeedback:
                atomic_json(self.path,s)
                break
            except TimeoutError as exc:
                if drafts.active(drafts.intervals(gate.folder)):
                    break
                if self._updates(s,run):
                    continue
                run.update(status="TIMED_OUT",error=str(exc))
            except ModelDecisionError as exc:
                if run["status"] == "PLANNING" and exc.proposal is not None:
                    run.pop("compact_plan_retry", None)
                    run["rejected_plan"] = exc.proposal
                else:
                    run.pop("rejected_plan", None)
                time_left = self.work_time(run) < (run.get("deadline") or s["deadline"])
                if s["mode"] == "live" and time_left and not run.get("decision_retry"):
                    run["decision_retry"]=str(exc)
                    log(run,"decision_correction_requested",reason=str(exc))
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
            atomic_json(self.path,s)
            # Let queued requester commands acquire the gate between member actions.
            with gate.outside():
                pass
        return self.view(s)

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
                    # An open internal repair can still be necessary to deliver this package.
                    pending = producer.get("pending_outputs", [])
                    prior = producer.get("feedback") if pending else None
                    producer["feedback"]=f"{prior}\nAdditional requester instruction: {feedback}" if prior else feedback
                    native_review_versions.record_request(run, [original], feedback)
                    self._rework(s,run,[*pending, original["name"]],requester=True)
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
                atomic_json(self.path,s)
        result = self.view(s)
        result["signoff"] = {k:packet[k] for k in ("run_id","task_number","delivery_id","status","acceptance_mode","late")}
        return result
