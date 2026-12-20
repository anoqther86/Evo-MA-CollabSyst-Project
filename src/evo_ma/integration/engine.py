"""Connect the session CLI, bounded dispatcher, model and team-owned modules."""
from __future__ import annotations

import hashlib
import json
import re
import time
from copy import deepcopy
from dataclasses import replace
from difflib import SequenceMatcher
from pathlib import Path
from uuid import uuid4

from evo_ma.agents.requirements import apply_human_update, requirement_fingerprint
from evo_ma.agents.local_materials import validate_source_mode
from evo_ma.agents.reviewer.code_review import CODE_MEDIA, evidence as code_evidence
from evo_ma.contracts import AgentContext, ArtifactRef, ExperienceProposal, Message, TaskInput, TERMINAL_STATUSES, canonical_json
from evo_ma.providers import MockModelClient
from evo_ma.runtime.dispatcher import Dispatcher
from evo_ma.runtime.registry import default_registry
from evo_ma.runtime.store import StateStore
from .child_progress import add_child_progress
from . import checkpoint_export, completion_window
from .active_work import assignment_key as _assignment_key, coalesce, continue_wait, wait_for_prerequisites
from .acceptance_recovery import blocked_product_edits, dispatch_owner_edit, required_input_gaps
from .coordinator import ModelCoordinator
from .delivery_check import check_missing_file
from .output_receipts import (bind_review_materials, child_product_inventory, commissioned_writer, current_authored_files,
                              file_inventory, latest_writes, output_gap, reviewer_file_assignment, standalone_inline,
                              writer_repair_context)
from .gateway import PhaseToolGateway
from .group_updates import (apply_updates, bind_clarification, distribute_amendment, enqueue_answer, has_pending,
                            project_work_order_messages, reopen_answered_conflicts, update_lock)
from .shared_acceptance import repeated_declaration, required_for_run
from .model import TrustedModelClient
from .supplied import pinned_read, prior_sources, receipt_digest, research_deliveries, sources
from .planning_memory import LESSON_KEY, finish_lessons, pending_learning
from .role_process import FixedRoleBackend
from .review_ledger import missing_inspection, record_export_names, review_rows, unanchored_decision
from .team import TeamBackend, build_team_registry
from . import delivery_ruling, requester_rework, requirement_sheet, writer_checkpoint
from .work_orders import grantable, is_author, issue
from .material_assessment import assessment_order, dependency_findings, exhausted_advice, unavailable_assessments
from .revision_work import bind_continued_edits, outstanding_edits, recover_submissions, repair_receipt, select_working_drafts


def _identity(run_id, value):
    return hashlib.sha256(canonical_json([run_id, value]).encode()).hexdigest()


def _rejected_hashes(task):
    return {ref["sha256"] for row in task["observations"] if row["type"] == "review"
            and row["payload"].get("verdict") == "changes_requested"
            for ref in row["payload"].get("reviewed_artifacts", [])}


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


def _action(message):
    body = message.content
    if message.message_id.startswith("history-"):
        body = body.partition("] ")[2]
    try:
        action = json.loads(body)
    except ValueError:
        return {}
    return action if isinstance(action, dict) and isinstance(action.get("payload"), dict) else {}


def _group_messages(messages):
    """Keep prior dialogue as scoped background, never as a new human amendment."""
    current, history, run, assignments = [], [], [], []
    for m in messages:
        past = m.message_id.startswith("history-")
        if m.sender == "system" and m.message_id.startswith("history-outcome-"):
            history.append((run, m))
            run = []
        elif past:
            run.append(m)
        else:
            kind = _action(m).get("kind") if m.sender not in {"human", "system"} else None
            if m.sender == "coordinator" and kind in {"plan", "delegate"}:
                assignments.append(m.message_id)
            if kind not in {"accept", "tool", "ask_human"}:
                current.append(m)
    if run:
        history.append((run, None))
    background = []
    for group, outcome in history[-3:]:
        humans = [m for m in group if m.sender == "human"]
        replies = [m for m in group if m.sender == "coordinator" and _action(m).get("kind") == "submit"]
        selected = {x.message_id: x for x in humans[:1] + humans[-2:] + replies[-1:]}
        for row in selected.values():
            action = _action(row) if row.sender != "human" else {}
            value = str(action.get("payload", {}).get("summary") or row.content)
            background.append(row.model_copy(update={"sender": "system", "content":
                f"Earlier closed assignment ({row.sender}, background only): {value[:2500]}" }))
        if outcome:
            background.append(outcome)
    stale_plans = set(assignments[:-2])
    return background + [m for m in current if m.message_id not in stale_plans]


_UNSPACED_SCRIPT = re.compile(r"([\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U0002fa1f])")


def _goal_terms(goal):
    # CJK ideographs and kana do not require spaces between words. Keep
    # whitespace-delimited project identifiers/numbers intact for mixed goals.
    return _UNSPACED_SCRIPT.sub(r" \1 ", goal[:5000].casefold()).split()[:120]


class TeamDispatcher(Dispatcher):
    """Each team run retains the common workflow and its own accounting boundary."""
    team_session = True

    def _initial_inputs(self, scope):
        seed = self.seed
        self.state.update(scenario=seed["scenario"], imported_artifacts=seed["prior"],
                          team_options=seed["options"], creation_digest=seed["digest"],
                          message_provenance={}, model_mode=self.mode, customer_product_protocol=1, reviewed_delivery_protocol=1)
        if isinstance(self.sandbox, FixedRoleBackend):
            self.state["role_launcher_sha256"] = self.sandbox.deployment_id
        if getattr(self.tools, "publication_target", None) is not None:
            self.state["git_target_sha256"] = self.tools.publication_target.binding_hash()
        self.state["messages"] = [Message.model_validate(m).model_dump() for m in seed["messages"]]
        if any(m["scope_id"] != scope for m in self.state["messages"]):
            raise ValueError("Group history includes an unrelated scope")
        refs = []
        for previous in seed["prior"]:
            ref = ArtifactRef.model_validate(previous["ref"]).model_dump()
            if previous.get("unsigned_starting_point"):
                from .starting_point import manifest_for
                manifest = manifest_for(self.store, self.state["run_id"], previous, scope)
            elif previous.get("accepted_current"):
                from .assignment_sequence import accepted_interim_manifest
                manifest = accepted_interim_manifest(self.store, previous["source_run_id"], ref, scope,
                                                     previous["accepted_current"])
            else:
                manifest = _publication(self.store, previous["source_run_id"], ref, scope)
            self.tools.inspect(ref, scope)
            self.state["artifacts"][f"{ref['artifact_id']}:{ref['version']}"] = manifest
            refs.append(ref)
        opts = seed["options"]
        if opts.get("retry_candidate_runs") and not opts.get("requester_revision"):
            self.state["retry_candidates"] = recover_submissions(self.store, self.tools, self.state,
                                                                  opts["retry_candidate_runs"], seed["goal"])
            if request := opts.get("requester_replan"):
                from . import replan_materials
                packet = replan_materials.build(self.store, self.state, request, seed["goal"])
                self.state["missing_product_replan"] = packet
                refs.extend(item["ref"] for item in packet["files"] if item["ref"] not in refs)
                refs.extend(replan_materials.attach_advice(self, packet, scope))
        self.state["supplied_refs"] = []
        for name, text in opts.get("materials", {}).items():
            ref = self._register_input(scope, name, text, "source")
            self.state["supplied_refs"].append(ref)
        if opts.get("requester_revision"):
            requester_rework.initialize(self, scope, opts["requester_revision"])
            return list(self.state["revision_workflow"]["source_refs"])
        if "report" in opts:
            candidate = opts["report"]
            return [self._register_input(scope, candidate["name"], candidate["text"], "report")]
        if opts.get("author") == "researcher":
            return list(self.state["supplied_refs"])
        refs.extend(self.state["supplied_refs"])
        return refs

    def _register_input(self, scope, name, text, kind):
        ref = self.tools.supplied_file(self.state["run_id"], scope, name, text, kind)
        self.state["artifacts"][f"{ref['artifact_id']}:{ref['version']}"] = {
            "ref": ref, "scopes": [scope], "owner_agent": "human", "source_task_id": None,
            "mode": self.mode, "artifact_io": "requester", "filename": name}
        return ref

    def _register_source_events(self, task, rows):
        recorded = {event["event_id"] for event in self.state["events"]}
        for row in rows:
            for event in row["evidence_event_ids"]:
                if event not in recorded:
                    self._event("bound_input_receipt", task.task_id, task.scope_id,
                                request_id=row["request_id"], receipt_sha256=receipt_digest(row))
                    self.state["events"][-1]["event_id"] = event
                    recorded.add(event)

    def _assignment_inputs(self, role, scope, inputs):
        if self.state.get("revision_workflow"):
            return inputs
        if (role in {"researcher", "coder"} and self.state["team_options"].get("source_mode") == "local_only"
                and scope == self.state["scenario"]["scope_id"]):
            if role == "researcher" and any(ref in self.state["supplied_refs"] for ref in inputs):
                return [*inputs, *(ref for ref in self.state.get("update_sources", []) if ref not in inputs)]
            return [*inputs, *(ref for ref in self.state["supplied_refs"] if ref not in inputs)]
        return inputs

    def _new_task(self, role, goal, scope, parent, inputs, acceptance, kind="work", dependencies=None):
        opts = self.state["team_options"]
        root = not self.state.get("root_task_id") and parent is None and kind == "goal"
        if root:
            requirement_sheet.initialize(self, scope, goal, acceptance)
        acceptance = requirement_sheet.criteria(requirement_sheet.for_scope(self.state, scope),
                                                 acceptance, root=root)
        scoped = opts.get("source_mode") == "local_only" and scope == self.state["scenario"]["scope_id"]
        candidate = scoped and kind == "goal" and "report" in opts and not opts.get("requester_revision")
        inputs = self._assignment_inputs(role, scope, inputs)
        working = None
        if parent and kind == "work" and scope == self.state["scenario"]["scope_id"] and self.state.get("retry_candidates"):
            if self.state.get("missing_product_replan"):
                from . import replan_materials
                inputs = [*inputs, *replan_materials.matched_inputs(self.state, role, goal, acceptance, inputs)]
            working, references = select_working_drafts(self.state["retry_candidates"],role,goal,acceptance,inputs)
            preferred = [row["ref"] for row in working]
            inputs = [*preferred, *(r for r in inputs if r not in preferred),
                      *(r for r in references if r not in inputs and r not in preferred)]
        task = super()._new_task(role, goal, scope, parent, inputs, acceptance,
                                "review" if candidate else kind, dependencies)
        if root and (packet := self.state.get("missing_product_replan")):
            from . import replan_materials
            replan_materials.bind_products(task, packet, requirement_sheet.for_scope(self.state, scope))
        requirement_sheet.refresh_task(self, task)
        if working is not None:
            task["revision_working_files"] = working
        if not scoped:
            return task
        inp = TaskInput.model_validate(task["input"])
        if role == "researcher":
            original = (self.state["tasks"][self.state["root_task_id"]]["input"]["goal"]
                        if self.state.get("root_task_id") else goal)
            task["supplied_assignment"] = original
            reads = [pinned_read(self.tools, inp, ref).model_dump(mode="json")
                     for ref in inputs if ref in self.state["supplied_refs"]]
            task["observations"].extend(reads)
            self._register_source_events(inp, sources(inp, reads, original))
        if candidate:
            if opts.get("source_run_id"):
                packet = prior_sources(self.store, self.tools, opts["source_run_id"], scope, goal, opts)
            else:
                packet = self._requester_sources(inp, goal)
            self._prepare_review(task, goal, acceptance, packet)
        return task

    def _requester_sources(self, inp, goal):
        refs = self.state["supplied_refs"]
        source = TaskInput(run_id=inp.run_id, scope_id=inp.scope_id, task_id="requester-sources",
                           assigned_agent="researcher", goal=goal, inputs=refs)
        return sources(source, [pinned_read(self.tools, source, ref) for ref in refs], goal)

    def _prepare_review(self, task, goal, acceptance, packet):
        task["input"].update(goal=goal, acceptance=acceptance)
        requirement_sheet.refresh_task(self, task)
        inp = TaskInput.model_validate(task["input"])
        # Starting (or re-opening) a formal review always reads exactly the
        # candidate versions again; previous report text and verdict are stale.
        task["resume_state"] = {}
        task.pop("formal_review", None)
        task["observations"] = [row for row in task["observations"] if row["type"] == "human"]
        task["delivered_source_receipts"] = [receipt_digest(row) for row in packet]
        reads = [pinned_read(self.tools, inp, ref.model_dump()).model_dump(mode="json") for ref in inp.inputs]
        task["observations"].extend([*packet, *reads])
        self._register_source_events(inp, [*packet, *reads])

    def _submit(self, task, payload):
        requester_rework.verify_submission(self.state, task, payload)
        from .replan_materials import prior_reference_read, validate_unchanged
        historical = []
        for ref in payload.get("artifact_refs", []):
            manifest = self.state["artifacts"].get(f"{ref['artifact_id']}:{ref['version']}", {})
            if manifest.get("artifact_io") == "revision_input":
                if prior_reference_read(self.state, task, ref):
                    historical.append(ref)
                    continue
                raise ValueError("A prior draft must be imported, exported for this assignment and checked again.")
            validate_unchanged(self, task, ref, manifest)
        if historical:
            # The verdict can cite a read source. Only current submissions can be forwarded as customer files.
            payload = {**payload, "artifact_refs":[r for r in payload["artifact_refs"] if r not in historical]}
        if task["input"]["task_kind"] == "review" and payload.get("verdict") == "pass":
            for ref in payload.get("reviewed_artifacts", []):
                record = self.state["artifacts"].get(f"{ref['artifact_id']}:{ref['version']}", {})
                if record.get("owner_agent") == task["input"]["assigned_agent"]:
                    raise ValueError("Independent acceptance requires a different author and examiner")
        if (self.state["team_options"].get("author") == "researcher"
                and not self.state.get("revision_workflow")
                and task["input"]["task_id"] == self.state["root_task_id"]):
            outputs = payload["artifact_refs"]
            if payload.get("result_type") != "research" or not outputs:
                raise ValueError("A Researcher report requires its newly exported, versioned document.")
            if {ref["sha256"] for ref in outputs} <= _rejected_hashes(task):
                raise ValueError("The formal Reviewer requested changes to these exact report bytes.")
            for ref in outputs:
                manifest = self.state["artifacts"].get(f"{ref['artifact_id']}:{ref['version']}", {})
                if (manifest.get("ref") != ref or manifest.get("artifact_io") != "gateway"
                        or manifest.get("owner_agent") != "researcher"
                        or manifest.get("source_task_id") != task["input"]["task_id"]
                        or any(row["ref"] == ref for row in self.state["imported_artifacts"])
                        or ref["media_type"] not in {"text/plain", "text/markdown"}):
                    raise ValueError("A Researcher report must be exported by this author in this run.")
        if task["input"]["assigned_agent"] == "coder" and payload.get("artifact_refs"):
            if {ref["sha256"] for ref in payload["artifact_refs"]} <= _rejected_hashes(task):
                raise ValueError("The Reviewer requested changes to these exact code bytes.")
        if task["input"]["task_kind"] == "review" and payload.get("reviewed_artifacts") != task["input"]["inputs"]:
            raise ValueError("Formal review must name every exact assigned artifact version.")
        super()._submit(task, payload)
        from .source_dependencies import record_reply
        record_reply(task, payload)
        unresolved = task.get("resume_state", {}).get("unresolved_advice")
        if task.get("assessment_assignment") and unresolved and task["status"] == "DONE":
            root = self.state["tasks"][self.state["root_task_id"]]
            inp = task["input"]
            if root["input"]["scope_id"] == inp["scope_id"]:
                detail = {"assessment_task":inp["task_id"], "outstanding_checks":unresolved,
                          "artifact_refs":payload["artifact_refs"], "clearance":False,
                          "instruction":"Drafting may continue. Verify indispensable checks on the final product. "
                                        "Disclose any remaining limits in the delivery or failure report."}
                event = self._event("incomplete_advisory_handoff", inp["task_id"], inp["scope_id"], **detail)
                self._observation(root, event, "dependency", "pending", detail, [event])
        if (self.mode == "real" or task.get("revision_review")) and task["input"]["assigned_agent"] == "reviewer":
            items = review_rows(self.state, task, payload)
            if items:
                root = self.state["tasks"][self.state["root_task_id"]]
                self._event("artifact_review_recorded", task["input"]["task_id"], task["input"]["scope_id"],
                            items=items, requirement_version=task.get("requirement_version"),
                            root_acceptance=list(root["input"]["acceptance"]))
        if task["input"]["task_id"] == self.state["root_task_id"] and task["status"] == "DONE" and task["input"]["assigned_agent"] == "coordinator":
            from .review_ledger import latest_product_reviews
            scope = task["input"]["scope_id"]
            if flow := self.state.get("revision_workflow"):
                flow["stage"] = "delivered"
                rows = flow["latest_decisions"]
                if flow.get("retained_documents"):
                    task["retained_documents"] = deepcopy(flow["retained_documents"])
            else:
                rows = [row for _, row in latest_product_reviews(self.state, scope, task["artifact_refs"]).values()]
            if rows:
                task["accepted_review_record"] = deepcopy(rows)
                self._event("leader_delivery_confirmed", task["input"]["task_id"], scope,
                            documents=task["artifact_refs"], decisions=rows, reason=payload["summary"][:900])
        if task["input"]["task_kind"] == "review":
            task["formal_review"] = {field: deepcopy(payload[field]) for field in
                                     ("verdict", "summary", "reviewed_artifacts", "issues", "evidence_event_ids")}
        if (task["status"] == "WAITING_REVIEW" and task.get("review_task_id")
                and task["input"]["assigned_agent"] in {"researcher", "coder"}
                and task["input"]["scope_id"] == self.state["scenario"]["scope_id"]
                and self.state["team_options"].get("source_mode") == "local_only"):
            inp = TaskInput.model_validate(task["input"])
            original = task.get("supplied_assignment", inp.goal)
            goal, criteria = inp.goal, list(inp.acceptance)
            if inp.assigned_agent == "researcher":
                packet = sources(inp, task["observations"], original)
            else:
                root_goal = self.state["tasks"][self.state["root_task_id"]]["input"]["goal"]
                packet = self._requester_sources(inp, root_goal)
                if self.state["team_options"].get("code_acceptance"):
                    goal = "Independently assess this submitted executable version against the release requirements."
                    criteria = self.state["team_options"]["code_acceptance"]
            review = self.state["tasks"][task["review_task_id"]]
            self._prepare_review(review, goal, criteria, packet)

    def _save(self):
        from .team_clock import sync_clock
        sync_clock(self.state, self.store)
        # First snapshot must include the attribution of the initiating post.
        if self.state.get("messages") and self.state.get("revision") == 0:
            first = self.state["messages"][-1]
            self.state["message_provenance"][first["message_id"]] = self.state["team_options"]["provenance"]
        super()._save()
        if pending_learning(self.state):
            finish_lessons(self)
            super()._save()

    def _next_ready(self, ready):
        from .team_clock import requester_checkpoint_due
        if not self.state.get("completion_window") and not requester_checkpoint_due(self.state, self.store):
            return super()._next_ready(ready)
        preserved = checkpoint_export.preserve(self, ready)
        selected = None if preserved or self.state.get("checkpoint_export") else completion_window.choose(self, ready)
        if selected is not None:
            return selected
        reason = ("The initial work window ended. Inspect the available result; remaining task time is reserved "
                  "for requester feedback and re-review.")
        self._event("requester_feedback_checkpoint", self.state["root_task_id"], self.state["scenario"]["scope_id"],
                    reserve_s=self.state["team_options"]["clock_plan"]["requester_reserve_s"])
        for task in self.state["tasks"].values():
            if task["status"] not in TERMINAL_STATUSES:
                self._finish(task, "BLOCKED", reason)
        self.state["status"] = "BLOCKED"
        return None

    def _reconcile(self):
        with update_lock(self.store, self.state["run_id"]) as path:
            answered = self._receive_answers()
            if apply_updates(self, path) or answered:
                self._save()
                return True
        return self._reconcile_children()

    def _reconcile_children(self):
        from . import review_progress
        from .source_dependencies import prepare
        sources_changed = prepare(self)
        review_changed = review_progress.check(self)
        edits_bound = bind_continued_edits(self.state)
        waiting = [t for t in self.state["tasks"].values() if t["status"] == "WAITING_CHILD"
                   and t["input"]["assigned_agent"] == "coordinator"]
        checkpoint_changed = writer_checkpoint.reconcile(self)
        changed = super()._reconcile() or checkpoint_changed or edits_bound or review_changed or sources_changed
        for parent in waiting:
            if wait_for_prerequisites(self, parent, parent["wait_for"]):
                changed = True
        if requester_rework.reconcile(self):
            return True
        if self.state.get("retry_candidates"):
            from .input_staging import recovered_inputs
            for member in self.state["tasks"].values():
                pending = recovered_inputs(self.state, member)
                if pending:
                    ref = pending[0]
                    member.setdefault("revision_imports_requested", []).append(ref)
                    super()._apply(member, {"kind": "tool", "resume_state": member["resume_state"],
                        "payload": {"tool_name": "artifacts.import", "arguments": {"artifact_ref": ref, "destination": "."}}})
                    self._event("revision_input_staging_requested", member["input"]["task_id"],
                                member["input"]["scope_id"], request_id=member["pending_request_id"], artifact_ref=ref)
                    self._save()
                    return True
        if self.mode == "real":
            for member in self.state["tasks"].values():
                if not member.get("revision_review") and bind_review_materials(self.state, member):
                    changed = True
        if not self.state["team_options"].get("require_reviewed_code"):
            return changed
        tasks = self.state["tasks"]
        # Let an independently progressing author finish QA before scheduling it again after a sibling fails.
        for parent in waiting:
            if parent["status"] != "READY":
                continue
            active = [key for key in parent["wait_for"] if tasks[key]["status"] not in TERMINAL_STATUSES]
            if active and not any(tasks[key]["status"] == "OFFERED" and tasks[key]["offer_answered"] for key in active):
                parent.update(status="WAITING_CHILD", wait_for=active)
                changed = True
        scope = self.state["scenario"]["scope_id"]
        if not any(actor["slot"] == "researcher"
                   for actor in self.state["scenario"]["actors"]):
            return changed
        for author in tasks.values():
            brief = author["input"]
            if (brief["assigned_agent"] != "researcher" or brief["scope_id"] != scope or author["status"] != "DONE"
                    or not author["resume_state"].get("handoff")):
                continue
            approval = tasks.get(author.get("review_task_id"), {}).get("formal_review", {})
            passed = approval.get("verdict") == "pass" and approval.get("reviewed_artifacts") == author["artifact_refs"]
            internal = {((o["payload"].get("data") or {}).get("validated_proposal_audit") or {}).get("report_sha256")
                        for o in author["observations"] if o["type"] == "tool" and o["payload"].get("ok")
                        and (o["payload"].get("data") or {}).get("tool_name") == "files.write"}
            if not passed and not (self.state["team_options"].get("code_review_only") and not author.get("review_task_id")
                                   and all(r["sha256"] in internal for r in author["artifact_refs"])):
                continue
            for coder in tasks.values():
                target = coder["input"]
                if (target["assigned_agent"] != "coder" or target["scope_id"] != scope or coder["status"] != "READY"
                        or target["parent_task_id"] != brief["parent_task_id"]):
                    continue
                seen = {canonical_json((o["payload"].get("data") or {}).get("artifact_ref")) for o in coder["observations"]
                        if o["payload"].get("ok") and (o["payload"].get("data") or {}).get("tool_name") == "files.read"}
                for ref in author["artifact_refs"]:
                    if ref["media_type"] not in {"text/plain", "text/markdown"} or canonical_json(ref) in seen:
                        continue
                    self._check_refs([ref], scope)
                    if ref not in target["inputs"]:
                        target["inputs"].append(ref)
                    inp = TaskInput.model_validate(target)
                    row = pinned_read(self.tools, inp, ref).model_dump(mode="json")
                    coder["observations"].append(row)
                    self._register_source_events(inp, [row])
                    changed = True
        return changed

    def _work_order(self, parent, target, order):
        return issue(self.tools, self.state, parent, target, order)

    def _bind_leader_contributions(self, parent, plan):
        """Resolve an implicit self assignment before duplicate checks, planning and issuance."""
        inp = parent["input"]
        if (inp["assigned_agent"] != "coordinator" or inp.get("parent_task_id") is not None
                or inp["task_id"] != self.state["root_task_id"] or not inp["scope_id"].startswith("group:")
                or self.state["scenario"].get("private_agent") or inp["scope_id"] != self.state["scenario"]["scope_id"]):
            return
        sheet = requirement_sheet.for_scope(self.state, inp["scope_id"])
        for item in plan["items"]:
            if item["proposed_agent"] != "coordinator":
                continue
            order = item.get("work_order") or {}
            if order.get("capability", "primary") != "primary" or order.get("extra_tools"):
                continue
            declared = item["acceptance"]
            if not item["goal"].strip() or not declared or any(not label.strip() for label in declared):
                raise ValueError("Give the Leader's own plan item a concrete goal and at least one acceptance criterion.")
            current = requirement_sheet.criteria(sheet, declared)
            if any(label not in current for label in declared):
                raise ValueError("The Leader's proposed criteria include a withdrawn requirement. Replan from the current sheet.")
            # The normal work-order issuer still checks the base catalog and current requester restrictions.
            item["work_order"] = {"capability":"author", "extra_tools":[]}

    def _reoffer(self, child):
        requirement_sheet.refresh_task(self, child)
        super()._reoffer(child)

    def _check_plan_owner(self, parent, target, order):
        inp = parent["input"]
        if (target == inp["assigned_agent"] == "coordinator" and inp["task_id"] == self.state["root_task_id"]
                and inp["scope_id"].startswith("group:") and inp["scope_id"] == self.state["scenario"]["scope_id"]):
            if not is_author(order):
                raise ValueError("For the leader's own decision or document, use a plan item with "
                                 "work_order.capability=author. Give it inputs and concrete acceptance. "
                                 "Downstream consumers must depend on that item.")
            return
        super()._check_plan_owner(parent, target, order)

    def _context(self, task):
        requirement_sheet.refresh_task(self, task)
        ctx = super()._context(task)
        if window := self.state.get("completion_window"):
            ctx.remaining_budget.remaining_seconds = max(
                0., min(ctx.remaining_budget.remaining_seconds, window["expires"] - time.time()))
        inp = TaskInput.model_validate(task["input"])
        profile = {**self.state["scenario"], "actors": [{**a, "implementation": a["slot"]}
                   for a in self.state["scenario"]["actors"]]}
        actor = next(a for a in profile["actors"] if a["slot"] == inp.assigned_agent)
        # Private/shared scopes do not inherit the original group's transcript.
        ctx.scenario = {**profile, **actor, "formal_review_enabled": self.state["review"],
                        "require_reviewed_code": self.state["team_options"].get("require_reviewed_code", False)}
        from .customer_products import declarations
        if products := declarations(self.state, task):
            ctx.scenario["customer_products"] = products
        sheet = requirement_sheet.for_scope(self.state, inp.scope_id)
        restricted = requirement_sheet.denied_tools(sheet)
        if sheet:
            ctx.scenario["requirement_sheet"] = requirement_sheet.current(sheet)
            from .requester_answers import response_context
            if answers := response_context(self.state, inp.scope_id):
                ctx.scenario["requester_responses"] = answers
            ctx.scenario["requirement_denied_tools"] = sorted(restricted)
            if limitations := unavailable_assessments(self.state, inp.scope_id, sheet["version"]):
                ctx.scenario["unavailable_assessments"] = limitations
        if inp.scope_id == profile['scope_id'] and (shared_mode := required_for_run(self.state)):
            ctx.scenario['requires_shared_contention'] = shared_mode
        if (self.state["team_options"].get("code_acceptance") and inp.scope_id == profile["scope_id"]):
            ctx.scenario["code_acceptance"] = self.state["team_options"]["code_acceptance"]
        ctx.scenario["input_filenames"] = {ref.artifact_id: name for ref in inp.inputs
            if (name := self.state["artifacts"].get(f"{ref.artifact_id}:{ref.version}", {}).get("filename"))}
        if (packet := self.state.get("missing_product_replan")) and inp.scope_id == profile["scope_id"]:
            from .replan_materials import recovery_steps
            leader = not inp.parent_task_id
            allowed = task["input"]["inputs"]
            ctx.scenario["missing_product_replan"] = {
                "requester_feedback": packet["feedback"],
                "previous_products": packet["previous_products"] if leader else [
                    p for p in packet["previous_products"] if p["owner"] == inp.assigned_agent],
                "available_files": [f for f in packet["files"] if f["ref"] in allowed],
                "remaining_work": recovery_steps(packet, None if leader else inp.assigned_agent),
                "prior_findings": [f for f in packet["findings"] if all(r in allowed for r in f["refs"])],
                "instruction": "Use the available work against the latest requirement sheet. Prior findings apply "
                               "to the indicated versions only. Submit and independently review the current products."}
        if task.get("revision_working_files"):
            ctx.scenario["revision_working_files"] = task["revision_working_files"]
            ctx.scenario["revision_reference_only"] = [ref.model_dump() for ref in inp.inputs
                if self.state["artifacts"].get(f"{ref.artifact_id}:{ref.version}",{}).get("artifact_io")=="revision_input"
                and not any(row["ref"]==ref.model_dump() for row in task["revision_working_files"])]
        if inp.task_kind == "review":
            ctx.scenario["review_exports"] = [
                {"ref": ref.model_dump(mode="json"), "filename": row["filename"],
                 "producer": row["owner_agent"], "task_id": row["source_task_id"]}
                for ref in inp.inputs
                if (row := self.state["artifacts"].get(f"{ref.artifact_id}:{ref.version}", {})).get("ref") == ref.model_dump()
                and inp.scope_id in row.get("scopes", []) and row.get("artifact_io") == "gateway"
                and all(row.get(k) for k in ("filename", "owner_agent", "source_task_id"))]
        if task.get("exact_review_targets"):
            ctx.scenario["review_target_refs"] = [r["artifact_id"] for r in task["exact_review_targets"]]
        if task.get("tested_package_support"):
            ctx.scenario["tested_package_support"] = task["tested_package_support"]
        if task.get("review_support_refs"):
            ctx.scenario["review_support_refs"] = [r["artifact_id"] for r in task["review_support_refs"]]
            if ctx.scenario.get("customer_products"):
                from .acceptance_recovery import _decisions
                concerns = {}
                for _, row in _decisions(self.state, inp.scope_id):
                    if row["ref"] in task["review_support_refs"]:
                        concerns[row["ref"]["artifact_id"]] = {"source":row.get("path"), "verdict":row["verdict"],
                                                                "reason":row.get("reason", "")[:650]}
                ctx.scenario["support_findings"] = list(concerns.values())
        for key in ("supplied_assignment", "delivered_source_receipts"):
            if key in task:
                ctx.scenario[key] = task[key]
        ctx.scenario["source_mode"] = self.state["team_options"].get("source_mode", "web")
        if task.get("revision_review"):
            flow = self.state["revision_workflow"]
            ctx.scenario["revision_targets"] = task["exact_review_targets"]
            ctx.scenario["revision_baselines"] = [r for group in flow["owners"].values() for r in group]
            ctx.scenario["revision_coverage"] = flow["coverage"]
            ctx.scenario["revision_amendment"] = flow["feedback"]
            if flow.get("preserved_amendments"):
                ctx.scenario["preserved_amendments"] = flow["preserved_amendments"]
        if task.get("revision_author") and len(task["revision_base_refs"]) == 1:
            base, = task["revision_base_refs"]
            if base["media_type"] == "text/html":
                flow = self.state["revision_workflow"]
                ctx.scenario["html_edit_order"] = {"base":base, "amendment":flow["feedback"],
                    "retained":flow.get("preserved_amendments", {})}
        if (flow := self.state.get("revision_workflow")) and inp.task_id == self.state["root_task_id"]:
            ctx.scenario["revision_workflow"] = {k:flow[k] for k in ("stage","candidate_refs","latest_decisions","feedback")}
            if flow.get("retained_documents"):
                ctx.scenario["revision_workflow"]["retained_documents"] = flow["retained_documents"]
            if flow["stage"] == "adjudicating":
                ctx.scenario["revision_workflow"]["ruling_request"] = requester_rework.ruling_request(flow)
        if task.get("delivery_ruling_request") and inp.task_id == self.state["root_task_id"]:
            ctx.scenario["delivery_ruling_request"] = task["delivery_ruling_request"]
        if not (task.get("revision_review") or task.get("revision_author")) and assessment_order(self.state, task):
            task["assessment_assignment"] = True
            ctx.scenario["material_assessment"] = True
            role_names = {a["slot"]: a["name"] for a in profile["actors"]}
            ctx.scenario["assessment_consumers"] = [{"actor":role_names[peer["input"]["assigned_agent"]],
                "assignment":peer["input"]["goal"][:600]}
                for peer in self.state["tasks"].values() if inp.task_id in peer.get("dependencies", [])
                and peer["input"]["scope_id"] == inp.scope_id][:8]
        else:
            task.pop("assessment_assignment", None)
        ctx.observations.extend(dependency_findings(self.state, task))
        if task.get("work_order") and inp.task_kind == "work":
            ctx.scenario["work_order"] = task["work_order"]
        if profile.get("private_agent"):
            ctx.scenario["scope_id"] = inp.scope_id
            ctx.scenario["participants"] = list(self.state["scopes"][inp.scope_id])
            ctx.scenario["actors"] = [
                {key: value for key, value in member.items() if key != "instructions" or member["slot"] == inp.assigned_agent}
                for member in profile["actors"]
            ]
            ctx.scenario["instructions"] += (
                " This is a private conversation. Answer the requester directly within your expertise."
                " To involve someone outside this conversation, propose a delegate action with"
                " only the specific goal and inputs for human approval.")
        if inp.assigned_agent == "coordinator":
            if inp.task_id == self.state["root_task_id"] and self.state.get("reviewed_delivery_protocol"):
                from .reviewed_delivery import reviewed_documents
                if documents := reviewed_documents(self.state, inp.scope_id):
                    from .public_files import describe
                    ctx.scenario["reviewed_customer_files"] = [
                        {**item["file_review"], **{k:item[k] for k in ("submission_state",
                             "pending_owner_handoff") if k in item}} for item in describe(documents, self.state, inp.scope_id)]
            if self.state.get("retry_candidates"):
                ctx.scenario["prior_drafts"] = [{"member":c["slot"], "files":list(c["files"]),
                    "previous_review":c["last_result"]} for c in self.state["retry_candidates"]]
            if self.state["team_options"].get("continued_member_edits"):
                ctx.scenario["continued_member_edits"] = outstanding_edits(self.state)
            members = self.state["scopes"][inp.scope_id]
            ctx.scenario["team_tool_access"] = {row["slot"]: [t for t in self.tools.catalog(row["slot"]) if t not in restricted]
                                                for row in profile["actors"] if row["slot"] in members}
            ctx.scenario["grantable_work_tools"] = {row["slot"]: grantable(self.tools, row, ctx.scenario["source_mode"], restricted)
                for row in profile["actors"] if row["slot"] in members}
            ctx.scenario["open_children"] = self._open_children(task)
            if self.state["team_options"].get("learn_memory") is True:
                ctx.scenario["learn_memory"] = True
        ctx.messages = _group_messages(ctx.messages)
        ctx.messages = project_work_order_messages(self.state, inp, ctx.messages)
        posted = next((m for m in self.state["messages"] if m["sender"] == "human"
                       and not m["message_id"].startswith("history-")), {})
        if self.state["team_options"].get("source_mode") == "local_only" and inp.assigned_agent in {"researcher", "reviewer"}:
            # The current assignment is already in TaskInput. Include later
            # requester changes, without treating a previous run's verdict as input.
            ctx.messages = [m for m in ctx.messages if m.message_id != posted.get("message_id")
                            and not m.message_id.startswith("history-")]
            if inp.assigned_agent == "researcher":
                rejected = _rejected_hashes(task)
                for obs in ctx.observations:
                    data = obs.payload.get("data", {})
                    if data.get("tool_name") == "files.write" and data.get("sha256") in rejected:
                        # Preserve the original audit on disk. A returned version
                        # no longer authorizes automatic export of unchanged bytes.
                        obs.payload = {**obs.payload, "data": {k: v for k, v in data.items()
                                       if k != "validated_proposal_audit"}}
        if ctx.scenario["source_mode"] == "web" and inp.assigned_agent != "researcher":
            ctx.messages.extend(research_deliveries(self.state, inp, ctx))
        ctx.memories = self.tools.memory_for(inp.assigned_agent, inp.scope_id).retrieve(inp.goal, 3)
        return ctx

    def _say(self, task, content, provenance, message_id=None):
        inp = task["input"]
        message = Message(message_id=message_id or "msg-" + uuid4().hex, scope_id=inp["scope_id"],
                          sender=inp["assigned_agent"], content=content)
        self.state["messages"].append(message.model_dump())
        self.state["message_provenance"][message.message_id] = provenance

    def _unchanged_failed_assignments(self, parent, kind, payload):
        # Reoffers modify a still-open invitation. This guard concerns creation
        # of a new child after a previous direct assignment has actually failed.
        scope = parent["input"]["scope_id"]
        sheet = requirement_sheet.for_scope(self.state, scope)
        if kind == "delegate" and not payload.get("existing_child_task_id"):
            refs = self._assignment_inputs(payload["target_agent"], scope, payload["input_refs"])
            proposed = {_assignment_key(payload["target_agent"], payload["goal"], requirement_sheet.criteria(sheet, payload["acceptance"]),
                                        refs, [], payload.get("work_order"))}
        elif kind == "plan":
            proposed = {_assignment_key(item["proposed_agent"], item["goal"], requirement_sheet.criteria(sheet, item["acceptance"]),
                                        self._assignment_inputs(item["proposed_agent"], scope, item["input_refs"]),
                                        [dep["task_id"] for dep in item["depends_on"]], item.get("work_order"))
                        for item in payload["items"] if all(dep.get("task_id") for dep in item["depends_on"])}
            # Items awaiting a newly proposed local dependency have a new
            # prerequisite. Its own assignment is checked independently.
        else:
            return []
        matches = []
        repeated_failures = {}
        for obs in reversed(parent["observations"]):
            # An authenticated clarification lets the same role try again under
            # newly communicated conditions. The next failure starts a new check.
            if obs["type"] == "human" and obs["status"] == "success" and obs["payload"].get("answer"):
                break
            if obs["type"] != "child" or obs["status"] != "error":
                continue
            # Earlier runs also stored member amendment notices as child observations.
            # Only a return that identifies an actual child can establish a failed attempt.
            child_id = obs["payload"].get("task_id")
            if child_id not in parent["children"]:
                continue
            child = self.state["tasks"][child_id]
            inp = child["input"]
            if inp["scope_id"] != parent["input"]["scope_id"] or inp["task_kind"] != "work":
                continue
            key = _assignment_key(inp["assigned_agent"], inp["goal"], inp["acceptance"], inp["inputs"],
                                  child["dependencies"], child.get("work_order"))
            if child["status"] not in {"FAILED", "BLOCKED", "TIMED_OUT"}:
                continue
            if key in proposed:
                matches.append(child_id)
            # One changed brief can help. If that also failed for the same reason,
            # rewording the same assignment again is not a change to its inputs.
            code = (child.get("error") or "").partition(":")[0]
            if code not in {"INVALID_REPLY", "BUDGET_EXCEEDED", "TOOL_ERROR"}:
                continue
            for p in proposed:
                if (p[0], p[3:]) != (key[0], key[3:]):
                    continue
                old_words, new_words = _goal_terms(key[1]), _goal_terms(p[1])
                if SequenceMatcher(None, old_words, new_words, autojunk=False).ratio() >= 0.7:
                    repeated_failures.setdefault((p, code), set()).add(child_id)
        for failed_ids in repeated_failures.values():
            if len(failed_ids) >= 2:
                matches.extend(failed_ids)
        return sorted(set(matches))

    def _verified_release(self, scope, refs):
        delivered = {canonical_json(r) for r in refs}
        if len({r["artifact_id"] for r in refs}) != len(delivered):
            return False
        required = {canonical_json(r) for r in refs if r["media_type"] in CODE_MEDIA}
        if not required:
            return False
        approved = set()
        for review in self.state["tasks"].values():
            payload = review.get("formal_review") or {}
            if (review["status"] != "DONE" or not review.get("review_of") or payload.get("verdict") != "pass"
                    or review["input"]["scope_id"] != scope or review["input"]["assigned_agent"] != "reviewer"):
                continue
            author = self.state["tasks"][review["review_of"]]
            versions = review["input"]["inputs"]
            reviewed_code = {canonical_json(r) for r in versions if r["media_type"] in CODE_MEDIA}
            if (not reviewed_code or not all(canonical_json(r) in delivered for r in versions)
                    or author["input"]["assigned_agent"] != "coder" or author["input"]["scope_id"] != scope
                    or author["review_task_id"] != review["input"]["task_id"]
                    or author["status"] != "DONE" or author["artifact_refs"] != versions
                    or versions != payload["reviewed_artifacts"]):
                continue
            evidence = code_evidence(TaskInput.model_validate(review["input"]),
                                     AgentContext(observations=review["observations"]), snapshot_tests=True)
            if (evidence["passed"] == evidence["code_expected"] and not evidence["failed"]
                    and set(payload["evidence_event_ids"]).intersection(evidence["tests"])):
                approved.update(reviewed_code)
        return required == approved

    def _pending_answers(self):
        consumed = set(self.state["consumed_replies"])
        return any(path.stem not in consumed for path in self.store.inbox_dir(self.state["run_id"]).glob("*.json"))

    def _receive_answers(self):
        if not self._pending_answers():
            return []
        start = len(self.state["events"])
        self._consume_inbox()
        return [event for event in self.state["events"][start:] if event["type"] == "human_reply"]

    def _supersede_if_updated(self, task, path, kind, result=None):
        answered = self._receive_answers()
        start = len(self.state["events"])
        updated = apply_updates(self, path)
        if not updated and not answered:
            return False
        scope = task["input"]["scope_id"]
        clarifications = [e for e in answered if e["scope_id"] == scope and e["data"]["decision"] is None]
        relevant = [e for e in self.state["events"][start:] if e["scope_id"] == scope and (
            e["type"] == "human_update_applied" or (e["type"] == "member_change_decision"
            and (e["data"]["decision"] == "approve" or (e["data"]["decision"] == "direct"
            and task["input"]["task_id"] in {e["task_id"], self.state["root_task_id"]}))))]
        group_action = bool(clarifications or relevant)
        if group_action:
            if result:
                self._event("role_step", task["input"]["task_id"], task["input"]["scope_id"],
                            execution_id=result.execution_id, usage=result.usage.model_dump(),
                            elapsed_ms=result.elapsed_ms, superseded=True,
                            error_code=result.error.code if result.error else None)
            self._event("in_flight_action_superseded", task["input"]["task_id"], scope, kind=kind,
                        **({"update_id":self.state["applied_updates"][-1]} if updated else {}),
                        **({"reply_request_ids":[e["data"]["request_id"] for e in clarifications]} if clarifications else {}))
            task["status"] = "READY" if task["accepted"] else "OFFERED"
        self._save()
        return group_action

    def _supersedes_role_receipt(self, task, result):
        run_id = self.state["run_id"]
        if not has_pending(self.state, self.store.run_dir(run_id) / "updates.json") and not self._pending_answers():
            return False
        with update_lock(self.store, run_id) as path:
            return self._supersede_if_updated(task, path, result.reply.kind if result.ok else "failed_step", result)

    def _model_failure(self, task):
        failure = getattr(self.sandbox, "last_model_failure", None)
        if not failure or not self.state["events"]:
            return None
        step = self.state["events"][-1]
        if (step["type"] == "role_step" and step["task_id"] == task["input"]["task_id"]
                and step["data"]["execution_id"] == failure["execution_id"]):
            return failure
        return None

    def _schedule_model_retry(self, task, failure, feedback):
        if self.mode != "real" or not failure["recoverable"] or task.get("model_retry_used"):
            return False
        code = failure["error_code"]
        coordinator = task["input"]["assigned_agent"] == "coordinator"
        cause = feedback.get("cause")
        coordinator_retry = coordinator and (code, cause) in {
            ("TIMEOUT", "timeout"), ("BUDGET_EXCEEDED", "output_truncated")}
        if code != "MODEL_ERROR" and not coordinator_retry:
            return False
        if task["step_seq"] >= self.state["budget"]["max_steps"] or time.time() >= self.state["deadline_epoch"]:
            return False
        retry = {"code": code, "failure_context": feedback,
                 "message": "Retry the interrupted decision with one concise JSON action."}
        if cause == "timeout":
            retry.update(retry_cause="model_request_timeout",
                         message="The model request for this decision timed out. Check the remaining budget, "
                                 "assigned versions and receipts. Choose one small verifiable next action; "
                                 "reuse completed work and export a useful checkpoint before attempting "
                                 "a large revision. Preserve existing invitations and approvals.")
        elif coordinator and cause == "output_truncated":
            retry["retry_cause"] = "hkgai_output_truncated"

        task["model_retry_used"] = True
        task["status"] = "READY"
        event = self._event("model_retry_scheduled", task["input"]["task_id"],
                            task["input"]["scope_id"], reason=failure["message"], error_code=code,
                            failure_context=feedback)
        self._observation(task, event, "error", "error", retry, [event])
        return True

    def _finish(self, task, status, reason=None):
        if (status in TERMINAL_STATUSES and status != "DONE" and task["input"]["task_id"] == self.state.get("root_task_id")
                and (flow := self.state.get("revision_workflow")) and flow["stage"] != "blocked"):
            requester_rework.record_stop(self, flow, reason or status)
        if self.mode == "real" and status == "TIMED_OUT":
            # A worker finishing the final step may observe its lease expiring
            # before the scheduling loop gets to check the same absolute deadline.
            deadline = self.state.get("deadline_epoch")
            run_expired = reason == "Global deadline includes human waiting" or (
                deadline is not None and time.time() >= deadline)
            source = "run_deadline" if run_expired else "role_step_deadline"
            task["failure_context"] = {"source": source, "error_code": "TIMEOUT"}
        super()._finish(task, status, reason)
        if task.get("member_changes"):
            from .member_changes import report_member_change
            report_member_change(self, task)
        if task.get("work_order"):
            self.tools.unbind_task(TaskInput.model_validate(task["input"]))

    def _observation(self, task, request_id, typ, status, payload, evidence=None):
        if typ == "child" and status in {"error", "declined"}:
            child = self.state["tasks"].get(payload.get("task_id"))
            if child and child["input"]["scope_id"] == task["input"]["scope_id"]:
                key = "decline_model_failure" if status == "declined" else "failure_context"
                if child.get(key):
                    payload = {**payload, "failure_context": child[key]}
        from .delivery_progress import failed_child_inventory
        payload = failed_child_inventory(self.state, task, typ, status, payload)
        payload = add_child_progress(self.state, task, typ, status, payload)
        super()._observation(task, request_id, typ, status, payload, evidence)

    def _open_children(self, parent):
        opened = []
        for child_id in parent["children"]:
            child = self.state["tasks"][child_id]
            if child["status"] not in TERMINAL_STATUSES:
                opened.append({"task_id": child_id, "status": child["status"],
                               "declined": child["status"] == "OFFERED" and child["offer_answered"]})
        return opened

    def _request_delivery_repair(self, task, candidate, reason, last_decision, *, writer=False):
        key = repair_receipt(task["input"]["task_id"], candidate["artifact_refs"], reason, last_decision)
        if writer and candidate["artifact_refs"]:
            task["proposed_artifact_refs"] = list(candidate["artifact_refs"])
        previous = task.setdefault("rejected_delivery_receipts", [])
        if key in previous:
            task["summary"] = f"Incomplete delivery. {reason}"
            self._finish(task, "BLOCKED", "DEPENDENCY_FAILED: " + reason)
            return
        previous.append(key)
        event = self._event("delivery_revision_requested", task["input"]["task_id"],
                            task["input"]["scope_id"], missing=reason)
        feedback = {"code": "MISSING_DELIVERY", "message": reason}
        if writer:
            feedback.update(writer_repair_context(self.state, task))
        self._observation(task, event, "error", "error", feedback, [event])
        task["status"] = "READY"

    def _delivery_check(self, task, reply):
        """One separate decision on a proposed delivery with an unresolved handoff."""
        if task.get("revision_author") and reply["kind"] == "submit":
            try:
                requester_rework.coverage(self.state, task, reply["payload"]["artifact_refs"])
            except ValueError as exc:
                task["resume_state"] = reply["resume_state"]
                self._request_delivery_repair(task, reply["payload"], str(exc),
                                              self.state["revision_workflow"]["delivery_id"], writer=True)
                return True
        if task.get("revision_author") or task.get("revision_review"):
            return False
        flow = self.state.get("revision_workflow", {})
        if (reply["kind"] == "submit" and task["input"]["task_id"] == self.state["root_task_id"]
                and flow.get("stage") == "leader"):
            # The leader has opened the complete current package and received its
            # independent decisions. Prior rejected drafts must not re-enter the
            # generic inventory of outstanding child products.
            from .shared_acceptance import shared_delivery_gap
            try:
                requester_rework.verify_submission(self.state,task,reply["payload"])
                gap = None if flow.get("withdrawal_receipt") else shared_delivery_gap(self, task, reply["payload"])
            except ValueError as exc:
                gap = str(exc)
            if gap:
                task["resume_state"] = reply["resume_state"]
                self._request_delivery_repair(task, reply["payload"], gap, flow["delivery_id"])
                return True
            return False
        from .customer_products import declarations, inventory_gap
        scope = task["input"]["scope_id"]
        if (reply["kind"] == "submit" and task["input"]["task_id"] == self.state["root_task_id"]
                and task["input"]["assigned_agent"] == "coordinator" and scope.startswith("group:")
                and declarations(self.state, task) and not self._open_children(task)):
            from .customer_products import submission_choices
            proposed = reply["payload"]
            offered = proposed["artifact_refs"]
            self._check_refs(offered, scope)
            current, conflicts = submission_choices(self.state, scope, offered)
            if conflicts:
                detail = "; ".join(name + ": " + ", ".join(f"{r['artifact_id']}@{r['version']}" for r in refs)
                                   for name, refs in conflicts.items())
                decisions = requirement_sheet.requester_messages(self.state, scope)
                self._request_delivery_repair(task, proposed,
                    "Return the current formally submitted version for each commission. "
                    "Resolve competing submissions with their author. Current candidates: " + detail,
                    decisions[-1]["message_id"] if decisions else None)
                return True
            if current != offered:
                self._event("current_submission_selected", task["input"]["task_id"], scope,
                            offered=offered, selected=current)
                proposed["artifact_refs"] = current
        if (self.mode != "real" and task["input"]["task_id"] == self.state["root_task_id"]
                and reply["kind"] == "submit" and not self._open_children(task)):
            if gap := inventory_gap(self.state, task, reply["payload"]["artifact_refs"]):
                self._request_delivery_repair(task, reply["payload"], gap, task.get("requirement_version"))
                return True
        if self.mode != "real" or task["input"]["task_kind"] == "review":
            return False
        role = task["input"]["assigned_agent"]
        supports_check = role in {"coordinator", "coder"} or is_author(task.get("work_order"))
        rows = task["observations"]
        previous = rows[-1]["payload"] if rows and rows[-1]["type"] == "error" else {}
        if (previous.get("code") in {"CHECK_PROPOSED_DELIVERY", "CHECK_PLAN_HANDOFF"}
                and reply["kind"] == "fail" and reply["payload"]["error_code"] in {"INVALID_REPLY", "MODEL_ERROR"}):
            diagnostic = reply["payload"]["message"][:300]
            if previous.get("format_repair"):
                self._finish(task, "BLOCKED", reply["payload"]["error_code"] +
                             ": Cannot verify after one check retry. " + diagnostic)
            else:
                event = self._event("team_check_format_retry", task["input"]["task_id"], task["input"]["scope_id"],
                                    check=previous["code"], diagnostic=diagnostic)
                self._observation(task, event, "error", "error", {**previous, "format_repair":
                    "Previous response failed validation. " + diagnostic + ". Recheck the evidence and emit the exact JSON shape."},
                    [event])
                task["status"] = "READY"
            return True
        if previous.get("code") == "CHECK_PROPOSED_DELIVERY" and reply["kind"] == "fail":
            if reply["payload"]["error_code"] != "DEPENDENCY_FAILED":
                return False
            reason = reply["payload"]["message"]
            if previous.get("writer_stage"):
                self._request_delivery_repair(task, previous["candidate"], reason, previous["last_decision"], writer=True)
                return True
            if task.get("delivery_issues_reported"):
                task["summary"] = f"Incomplete delivery. {reason}"
                self._finish(task, "BLOCKED", "DEPENDENCY_FAILED: " + reason)
            else:
                task["delivery_issues_reported"] = True
                event = self._event("delivery_revision_requested", task["input"]["task_id"],
                                    task["input"]["scope_id"], missing=reason)
                self._observation(task, event, "error", "error", {"code": "MISSING_DELIVERY", "message":
                    f"Required result still missing: {reason}. Complete it using the available work, "
                    "or report the blocker and useful partial results."}, [event])
                task["status"] = "READY"
            return True
        if reply["kind"] != "submit" or self._open_children(task):
            return False
        proposed = reply["payload"]
        scope = task["input"]["scope_id"]
        decisions = requirement_sheet.requester_messages(self.state, scope)
        last_decision = decisions[-1]["message_id"] if decisions else None
        root_delivery = task["input"]["task_id"] == self.state["root_task_id"]
        self._check_refs(proposed["artifact_refs"], scope)
        files = []
        group_delivery = scope.startswith("group:")
        products = declarations(self.state, task) if root_delivery and group_delivery else []
        has_consumer = (role == "coder" or is_author(task.get("work_order"))) and any(
            task["input"]["task_id"] in child["dependencies"] and child["input"]["scope_id"] == scope
            and child["input"]["assigned_agent"] == "reviewer" for child in self.state["tasks"].values())
        from .review_ledger import reviewed_leader_handoff
        relay = reviewed_leader_handoff(self.state, task, proposed) if group_delivery else []
        if relay and (original_refs := [item["ref"] for item in relay]) != proposed["artifact_refs"]:
            self._event("reviewed_original_forwarded", task["input"]["task_id"], scope,
                        copies=proposed["artifact_refs"], originals=original_refs)
            proposed["artifact_refs"] = original_refs
        writer_stage = group_delivery and not relay and commissioned_writer(task, proposed, has_consumer=has_consumer)
        allow_inline = writer_stage and standalone_inline(task, has_consumer, [m["content"] for m in decisions])
        if group_delivery:
            files = file_inventory(self.state, scope, proposed["artifact_refs"], self.tools, excerpts=True, writer=bool(writer_stage or relay or products))
            if products:
                from .customer_products import file_purposes
                purposes = file_purposes(self.state, task, proposed["artifact_refs"])
                for file in files:
                    file["purpose"] = purposes.get((file["ref"], file["version"], file["sha256"]), "working_draft")
            authored = current_authored_files(task, files, [m["content"] for m in decisions]) if writer_stage else []
            input_names = set()
            for ref in task["input"]["inputs"]:
                record = self.state["artifacts"][f"{ref['artifact_id']}:{ref['version']}"]
                if name := record.get("filename"):
                    input_names.add(name)
                else:
                    input_names.update(row["name"] for row in file_inventory(self.state, scope, [ref], self.tools)
                                       if row["name"])
            from .output_receipts import input_only_products
            supporting_products = input_only_products(task, declarations(self.state, task), input_names) if writer_stage else set()
            gap = output_gap(task, proposed, files, root=bool(root_delivery or relay),
                             decisions=[m["content"] for m in decisions], input_names=input_names,
                             supporting_products=supporting_products)
            if gap and not root_delivery and not relay and (writer_stage or proposed["result_type"] == "research"):
                from .output_receipts import present_requested_filename
                if present_requested_filename(self, task, proposed, files, supporting_products=supporting_products):
                    files = file_inventory(self.state, scope, proposed["artifact_refs"], self.tools,
                                           excerpts=True, writer=bool(writer_stage))
                    authored = current_authored_files(task, files, [m["content"] for m in decisions]) if writer_stage else []
                    gap = output_gap(task, proposed, files, root=False,
                                     decisions=[m["content"] for m in decisions], input_names=input_names,
                                     supporting_products=supporting_products)
            if products:
                gap = inventory_gap(self.state, task, proposed["artifact_refs"]) or gap
            if not gap and writer_stage:
                from .requester_answers import author_reply_gap
                gap = author_reply_gap(self, task, proposed["artifact_refs"])
            if not gap and writer_stage and not allow_inline and not authored:
                gap = ("The Coordinator and downstream reviewer need your actual product. Write the full body of each assigned "
                       "deliverable, export it, and return its immutable reference. The input brief and a status "
                       "summary cannot be inspected as your draft. Assigned work: " + task["input"]["goal"][:900])
            if not gap and root_delivery and role == "coordinator":
                from .review_ledger import describe_review_gaps, dispatch_reread, pending_file_reviews
                from .shared_acceptance import shared_delivery_gap
                required_sources = required_input_gaps(self.state, task, proposed)
                pending = required_sources or pending_file_reviews(self.state, task, proposed)
                if delivery_ruling.consult(self, task, pending, last_decision):
                    return True
                if dispatch_owner_edit(self, task, pending, last_decision):
                    return True
                if dispatch_reread(self, task, [g for g in pending if g["status"] == "reread"], last_decision):
                    return True
                gap = describe_review_gaps(pending) or shared_delivery_gap(self, task, proposed)
            if gap:
                self._request_delivery_repair(task, proposed, gap, last_decision, writer=not root_delivery)
                return True
        reviewed_bodies = {}
        if products and role == "coordinator" and proposed["result_type"] == "answer":
            from .review_ledger import reviewed_product_bodies, complete_file_delivery
            reviewed_bodies = reviewed_product_bodies(self.state, task, proposed["artifact_refs"])
            if complete_file_delivery(self.state, task, products, reviewed_bodies, files, proposed["artifact_refs"]):
                notes = [f"{row['filename']}: {row['reservation']}" for row in reviewed_bodies.values()
                         if row.get("reservation") and row["reservation"] not in proposed["summary"]]
                if notes:
                    proposed["summary"] += "\n\nIndependent review notes\n" + "\n".join(notes)
                self._event("leader_delivery_verified", task["input"]["task_id"], scope,
                            documents=reviewed_bodies, requester_decision=last_decision)
                # This is the Leader's submit. The normal submit and user receipt still follow.
                return False
        if not supports_check:
            return False
        if (previous.get("code") == "CHECK_PROPOSED_DELIVERY" and previous["candidate"] == proposed
                and previous["last_decision"] == last_decision):
            if previous.get("writer_stage"):
                own = {(row["ref"], row["version"], row["sha256"]) for row in authored}
                task["accepted_writer_products"] = [r for r in proposed["artifact_refs"]
                                                     if (r["artifact_id"], r["version"], r["sha256"]) in own]
            return False
        children = [self.state["tasks"][cid] for cid in task["children"]]
        omitted_products = child_product_inventory(self.state, task, files) if root_delivery and group_delivery and not products else []
        missing_file = root_delivery and check_missing_file(scope, task["input"], proposed)
        unresolved = any(c["status"] != "DONE" for c in children) or not proposed["artifact_refs"]
        unreviewed_final = root_delivery and not self.state["review"]
        writer_export_missing = (group_delivery and not root_delivery and latest_writes(task)
                             and not any(f["producer_task"] == task["input"]["task_id"] for f in files))
        if not (relay or writer_stage or omitted_products or products or writer_export_missing or missing_file or children and (unresolved or unreviewed_final)):
            return False
        if not group_delivery:
            files = file_inventory(self.state, scope, proposed["artifact_refs"], self.tools, excerpts=True)
        outcomes = [{"status": c["status"], "role": c["input"]["assigned_agent"], "goal": c["input"]["goal"][:400],
                     "result": (c.get("summary") or c.get("error") or "")[:1200],
                     "refs": [r["artifact_id"] for r in c["artifact_refs"]]}
                    for c in children if c["input"]["scope_id"] == scope]
        check = {"code": "CHECK_PROPOSED_DELIVERY",
            "candidate": proposed, "files": authored if writer_stage else files, "missing_file": missing_file, "outcomes": outcomes,
            "writer_stage": writer_stage, "allow_inline": allow_inline,
            "reviewed_handoff": relay, "inputs": task["input"]["inputs"], "workspace_writes": latest_writes(task),
            "team_responsibilities": [a["instructions"] for a in self.state["scenario"]["actors"]
                                      if a.get("instructions")],
            "omitted_products": omitted_products,
            "customer_products": products,
            "last_decision": last_decision,
            "requester_decisions": [m["content"] for m in decisions if m["content"] != task["input"]["goal"]][-4:]}
        if products:
            check["reviewed_product_bodies"] = reviewed_bodies
        task["resume_state"] = reply["resume_state"]
        if writer_stage:
            if role == "coordinator":
                # The same Leader cannot independently accept their own work. Record the
                # readable authored versions so dependency delivery and final review can
                # use the same route as a commissioned writer's accepted handoff.
                verified = {(f["ref"], f["version"], f["sha256"]) for f in authored
                            if f.get("length", 0) > 0}
                task["accepted_writer_products"] = [r for r in proposed["artifact_refs"]
                    if (r["artifact_id"], r["version"], r["sha256"]) in verified]
                if not task["accepted_writer_products"] and not allow_inline:
                    self._request_delivery_repair(task, proposed, "The authored file has no readable body.",
                                                  last_decision, writer=True)
                    return True
                self._event("author_handoff", task["input"]["task_id"], scope,
                            refs=task["accepted_writer_products"], acceptance=task["input"]["acceptance"])
                return False
            writer_checkpoint.schedule(self, task, check)
            return True
        event = self._event("delivery_check_requested", task["input"]["task_id"], scope)
        self._observation(task, event, "error", "error", check, [event])
        task["status"] = "READY"
        return True

    def _check_parallel_plan(self, task, reply):
        items = reply["payload"]["items"]
        if self.mode != "real" or sum(not item["depends_on"] for item in items) < 2:
            return False
        rows = task["observations"]
        if rows and rows[-1]["type"] == "error" and rows[-1]["payload"].get("code") == "CHECK_PLAN_HANDOFF":
            # The interpreter for this step can only return the submitted items
            # with added dependency selectors; the normal scope and DAG checks still apply.
            return False
        event = self._event("parallel_plan_check_requested", task["input"]["task_id"], task["input"]["scope_id"])
        self._observation(task, event, "error", "error", {"code": "CHECK_PLAN_HANDOFF",
                          "candidate": reply["payload"]}, [event])
        task["resume_state"] = reply["resume_state"]
        task["status"] = "READY"
        return True

    def _defer_submission(self, task, reply, opened):
        # Discard the proposed delivery. Only a fresh decision can submit after
        # the children have actually closed and their observations are available.
        declined = [c["task_id"] for c in opened if c["declined"]]
        task["resume_state"] = reply["resume_state"]
        event = self._event("coordinator_submit_deferred", task["input"]["task_id"], task["input"]["scope_id"],
                            open_child_ids=[c["task_id"] for c in opened], declined_child_ids=declined)
        self._observation(task, event, "error", "error",
                          {"code": "DEPENDENCY_FAILED", "message": "The proposed answer was not delivered. "
                           "Check the final child receipts and report any unmet requirements."}, [event])
        if declined:
            # Finalizing instead of reoffering ends negotiation on declined
            # invitations only. Preserve accepted work and pending human replies.
            for child_id in declined:
                self._finish(self.state["tasks"][child_id], "BLOCKED",
                             "DEPENDENCY_FAILED: invitation declined and not reoffered before finalization")
            # Submission already owns the update lock. Only advance child dependencies here.
            while self._reconcile_children():
                pass
            opened = self._open_children(task)
        task["wait_for"] = [c["task_id"] for c in opened]
        if opened:
            task["status"] = "WAITING_CHILD"
        elif any(self.state["tasks"][c]["status"] == "DONE" for c in task["children"]):
            task["status"] = "READY"
        else:
            self._finish(task, "BLOCKED", "DEPENDENCY_FAILED: declined work has no completed child delivery")

    def _apply(self, task, reply):
        # Admission and committing a terminal decision share this short lock.
        # No model or execution-service call occurs while it is held.
        with update_lock(self.store, self.state["run_id"]) as path:
            if self._supersede_if_updated(task, path, reply["kind"]):
                return
            if not completion_window.allows_action(self.state, task, reply):
                self._finish(task, "BLOCKED", "Completion window ended or the action exceeds the selected work order.")
                return
            self._apply_team_action(task, reply)
            if task["input"]["task_id"] == self.state["root_task_id"] and task["finished_at"] is not None:
                self._save()

    def _apply_team_action(self, task, reply):
        sheet = requirement_sheet.for_scope(self.state, task["input"]["scope_id"])
        pending = (sheet or {}).get("pending_change")
        if pending and task["input"]["task_id"] == self.state["root_task_id"] and reply["kind"] in {"plan", "delegate", "submit"}:
            choices = {r["id"] for r in pending["candidates"]}
            options = [r["id"] + " — " + r["text"] for r in sheet["items"] if r["id"] in choices]
            self._ask(task, {"question_type": "clarification", "question":
                f'Which requirement does “{pending["request"]}” change? Reply with its ID.\n' + "\n".join(options),
                "options": [r["id"] for r in pending["candidates"]] + ["Cancel"]})
            if task.get("pending_request_id"):
                self.state["requests"][task["pending_request_id"]]["choose_requirement"] = pending
            return
        if task.get("delivery_ruling_request") and task["input"]["task_id"] == self.state["root_task_id"]:
            delivery_ruling.resolve(self, task, reply)
            return
        if (task["input"]["task_id"] == self.state["root_task_id"] and
                self.state.get("revision_workflow", {}).get("stage") == "adjudicating"):
            requester_rework.adjudicate(self, task, reply)
            return
        if task.get("writer_checkpoint"):
            writer_checkpoint.resolve(self, task, reply)
            return
        if task.get("revision_author") and reply["kind"] == "tool" and reply["payload"]["tool_name"] == "artifacts.export":
            paths = reply["payload"]["arguments"].get("paths")
            candidate, problem = requester_rework.repeated_target_export(self, task, paths)
            if problem:
                task["resume_state"] = reply["resume_state"]
                self._request_delivery_repair(task, {"artifact_refs": []}, problem,
                                              self.state["revision_workflow"]["delivery_id"])
                return
            if candidate:
                reply = {**reply, "kind": "submit", "payload": candidate}
        from .submission_evidence import reconcile
        if reconcile(self, task, reply):
            return
        kind, payload = reply["kind"], reply["payload"]
        opts = self.state["team_options"]
        if (kind in {"plan", "delegate", "submit"} and self.mode == "real" and self.state.get("customer_product_protocol")
                and task["input"]["task_id"] == self.state["root_task_id"] and task["input"]["scope_id"].startswith("group:")
                and not self.state.get("revision_workflow") and not task.get("customer_products")
                and not payload.get("customer_products")):
            from .customer_products import needs_product_list
            if needs_product_list(task, reply):
                if task.get("customer_declaration_requested"):
                    task["summary"] = "The Leader did not identify the requested files, owners and evidence after correction."
                    self._finish(task, "BLOCKED", task["summary"])
                    return
                task["customer_declaration_requested"] = True
                event = self._event("customer_manifest_needed", task["input"]["task_id"], task["input"]["scope_id"])
                self._observation(task, event, "error", "error", {"code":"DECLARE_CUSTOMER_PRODUCTS", "message":
                    "Issue a plan with customer_products before assigning or returning files. List all requester "
                    "products with requested_item, filename, owner and sources. Leave preparatory evidence and "
                    "working notes out of this list. A plan can have empty items, updates and wait_for if the "
                    "assigned work already exists."}, [event])
                task["status"] = "READY"
                return
        if kind in {"plan", "delegate"}:
            from .commission_delivery import align_work_orders
            mismatch = align_work_orders(self, task, kind, payload)
            if mismatch:
                scope, task_id = task["input"]["scope_id"], task["input"]["task_id"]
                event = self._event("conflicting_work_order", task_id, scope, message=mismatch)
                repeated = any(o["payload"].get("code") == "ALIGN_WORK_ORDER" and
                               o["payload"].get("message") == mismatch for o in task["observations"])
                self._observation(task, event, "error", "error", {"code":"ALIGN_WORK_ORDER","message":mismatch}, [event])
                task["resume_state"] = reply["resume_state"]
                if repeated:
                    self._finish(task, "BLOCKED", mismatch)
                else:
                    task["status"] = "READY"
                return
        if kind == "plan":
            from .replan_materials import bind_review_orders
            bind_review_orders(self.state, task, payload)
            self._bind_leader_contributions(task, payload)
            from .customer_products import bind_commissions, declarations
            bind_commissions(payload, payload.get("customer_products") or declarations(self.state, task))
        if kind in {"plan", "delegate"} and task["input"]["assigned_agent"] == "coordinator":
            if is_author(task.get("work_order")):
                raise ValueError("This is the leader's bounded contribution. Read the inputs, produce your own "
                                 "document, and submit it. New assignments belong to the group planning task.")
            from .delivery_progress import checkpoint
            if coalesce(self, task, kind, payload, reply["resume_state"]):
                return
            if checkpoint(self, task, kind, payload, reply["resume_state"]):
                return
            attempts = exhausted_advice(self.state, task, kind, payload)
            if attempts:
                if continue_wait(self, task, task["children"], "advice retry while another order is still open"):
                    task["resume_state"] = reply["resume_state"]
                    return
                message = ("The preparatory assessment has twice returned no valid conclusion on these criteria. "
                    "Decide now: if the confirmed requirements allow independent drafting, assign the writer to "
                    "use already available evidence, disclose the missing advice, and preserve independent review "
                    "of the finished version. Otherwise report the blocked prerequisite and available work to "
                    "the requester. This decision confers no review clearance.")
                earlier = any(o["payload"].get("exhausted_advisory_tasks") == attempts for o in task["observations"])
                event = self._event("advisory_retry_limit", task["input"]["task_id"], task["input"]["scope_id"],
                                    attempts=attempts, repeated=earlier)
                self._observation(task, event, "error", "error", {"code": "DECIDE_AFTER_ADVISORY_FAILURE",
                                  "exhausted_advisory_tasks": attempts, "requirement_version": task.get("requirement_version", 1),
                                  "message": message}, [event])
                task["resume_state"] = reply["resume_state"]
                if earlier:
                    task["summary"] = "Preparatory assessment produced no valid conclusion after two attempts. No release was approved."
                    self._finish(task, "BLOCKED", "DEPENDENCY_FAILED: " + task["summary"])
                else:
                    task["status"] = "READY"
                return
            edits = (payload["updates"] if kind == "plan" else
                     [{"task_id": payload["existing_child_task_id"]}] if payload.get("existing_child_task_id") else [])
            for edit in edits:
                child_id = edit["task_id"]
                if child_id in task["children"] and self.state["tasks"][child_id]["status"] in TERMINAL_STATUSES:
                    child = self.state["tasks"][child_id]
                    message = (f"{child_id} is closed ({child['status']}). Open a new work order with the "
                               "required change and its exact available inputs. The old record is immutable.")
                    if any(o["payload"].get("closed_assignment") == child_id for o in task["observations"]):
                        raise ValueError(message)
                    event = self._event("closed_assignment_referenced", task["input"]["task_id"],
                                        task["input"]["scope_id"], closed_assignment=child_id)
                    self._observation(task, event, "error", "error", {"code": "OPEN_NEW_ASSIGNMENT",
                                      "closed_assignment": child_id, "message": message}, [event])
                    task["resume_state"] = reply["resume_state"]
                    task["status"] = "READY"
                    return
        if kind == "tool" and payload["tool_name"] == "artifacts.export":
            from .export_recovery import prevent_unchanged_retry
            if prevent_unchanged_retry(self, task, payload["arguments"], reply["resume_state"]):
                return
        if kind == "tool" and payload["tool_name"] == "code.run" and self.tools.code_runner is not None:
            last_tool = next((o for o in reversed(task["observations"]) if o["type"] == "tool"), None)
            old = self.state["requests"].get(last_tool["request_id"], {}) if last_tool else {}
            data = (old.get("result") or {}).get("data", {})
            if (old.get("payload") == payload and data.get("argument_guidance")
                    and data.get("sandbox_verification_id") == self.tools.code_runner.verification_id):
                old_id = old["request_id"]
                if task.get("last_cli_usage_notice") == old_id:
                    self._finish(task, "BLOCKED", "The unchanged command still needs its required arguments. "
                                 + data["argument_guidance"])
                    return
                task["last_cli_usage_notice"] = old_id
                event = self._event("unchanged_cli_usage", task["input"]["task_id"], task["input"]["scope_id"],
                                    prior_request_id=old_id)
                self._observation(task, event, "error", "error", {"code":"CHANGE_CLI_ARGUMENTS",
                    "message":data["argument_guidance"], "prior_request_id":old_id}, [event])
                task["resume_state"] = reply["resume_state"]
                task["status"] = "READY"
                return
        if kind == "tool" and payload["tool_name"] == "code.test" and self.tools.code_runner is not None:
            scope = task["input"]["scope_id"]
            mode = required_for_run(self.state) if scope == self.state["scenario"]["scope_id"] else None
            if mode and task["input"]["assigned_agent"] == "coder":
                from .shared_acceptance import confirmed_failure, failure_message
                arguments = payload["arguments"]
                refs = [*arguments.get("artifact_refs", []), arguments.get("artifact_ref")]
                hashes = {r.get("sha256") for r in refs if isinstance(r, dict)}
                for obs in reversed(task["observations"]):
                    receipt = obs.get("payload", {})
                    data = receipt.get("data") or {}
                    if (obs["type"] != "tool" or obs["status"] != "success" or not receipt.get("ok")
                            or receipt.get("truncated") or receipt.get("request_id") != obs["request_id"]
                            or data.get("sandbox_verification_id") != self.tools.code_runner.verification_id):
                        continue
                    if not (finding := confirmed_failure(data, hashes, mode)):
                        continue
                    warned = task.setdefault("failed_shared_check_notices", [])
                    if obs["request_id"] in warned:
                        self._finish(task,"BLOCKED",failure_message(finding))
                        return
                    warned.append(obs["request_id"])
                    event = self._event("unchanged_failed_user_check", task["input"]["task_id"], scope,
                                        prior_request_id=obs["request_id"])
                    self._observation(task, event, "error", "error", {"code":"FIX_OBSERVED_USER_FAILURE",
                        "message":failure_message(finding), "user_check_repair":finding,
                        "previous_request":obs["request_id"]}, [event])
                    task["resume_state"] = reply["resume_state"]
                    task["status"] = "READY"
                    return
                from .repair_evidence import already_tested_source, staged_commission
                tested = already_tested_source(self, task, arguments, mode)
                if tested:
                    paths = staged_commission(self.state, task, refs)
                    if paths:
                        self._event("export_verified_recovery_inputs", task["input"]["task_id"], scope,
                                    prior_request_id=tested, paths=paths)
                        self._apply_team_action(task, {**reply, "payload":{"tool_name":"artifacts.export",
                                                                         "arguments":{"paths":paths}}})
                        return
                    names = [r["path"] for r in task["revision_working_files"] if r["ref"] in refs]
                    detail = ("The assigned source versions already passed the two-client check in " + tested
                              + ". Open and import the required source files, correct any actual content defects, "
                              + "then use artifacts.export for the commissioned filenames and submit the current "
                              + "export receipts. A new runtime version can be tested immediately. Sources: "
                              + ", ".join(names))
                    if task.get("passed_source_check_notice") == tested:
                        self._finish(task, "BLOCKED", detail)
                        return
                    task["passed_source_check_notice"] = tested
                    event = self._event("reuse_source_check", task["input"]["task_id"], scope, prior_request_id=tested)
                    self._observation(task, event, "error", "error", {"code":"EXPORT_CURRENT_WORK",
                                      "message":detail, "prior_request_id":tested}, [event])
                    task.update(status="READY", resume_state=reply["resume_state"])
                    return
            previous = repeated_declaration(task, payload["arguments"], mode or "declared",
                                            self.tools.code_runner.verification_id)
            if previous:
                request_id, reason, repair = previous
                notices = task.setdefault("static_declaration_notices", [])
                task["resume_state"] = reply["resume_state"]
                if request_id in notices:
                    self._finish(task, "BLOCKED", f"The interface declaration still needs a new export. {reason} "
                                 "Leader: reassign the declaration correction with its application.")
                    return
                notices.append(request_id)
                event = self._event("unchanged_declaration_retry", task["input"]["task_id"], scope,
                                    prior_request_id=request_id)
                self._observation(task, event, "error", "error", {"code": "FIX_DECLARATION_BEFORE_RETEST",
                    "message": reason, "repair": repair, "previous_request": request_id}, [event])
                task["status"] = "READY"
                return
        if kind == "submit" and task.get("member_changes"):
            from .member_changes import check_member_submission
            missing = check_member_submission(self, task, payload)
            if missing:
                self._request_delivery_repair(task, payload, missing, task["member_changes"][-1]["id"])
                return
        lesson = reply["resume_state"].pop(LESSON_KEY, None)
        if task["input"]["assigned_agent"] == "coordinator" and kind == "submit":
            opened = self._open_children(task)
            if opened:
                self._defer_submission(task, reply, opened)
                if opts.get("require_reviewed_code") and task["status"] == "WAITING_CHILD":
                    self._event("delivery_waits_for_children", task["input"]["task_id"], task["input"]["scope_id"],
                                active_children=task["wait_for"])
                return
            if task["input"]["task_id"] == self.state["root_task_id"] and (pending := outstanding_edits(self.state)):
                edit = pending[0]
                self._request_delivery_repair(task, payload, "A requester edit from the previous attempt still "
                    f"needs verification. Give {edit['slot']} the corresponding work and include this exact "
                    f"criterion: {edit['instruction']}", edit["id"])
                return
        if (kind == "submit" and self.mode == "real" and task["input"]["assigned_agent"] == "reviewer"
                and not is_author(task.get("work_order"))
                and task["input"]["task_kind"] == "work" and task["input"]["scope_id"].startswith("group:")
                and task["step_seq"] < self.state["budget"]["max_steps"]):
            missing = missing_inspection(task, reply["resume_state"])
            if missing:
                alias, ref = missing
                task.setdefault("requested_review_reads", []).append(ref)
                event = self._event("required_review_read", task["input"]["task_id"], task["input"]["scope_id"],
                                    ref=ref)
                self._observation(task, event, "error", "error", {"code":"INSPECT_EXACT_VERSION",
                    "message":f"The controller is reading {alias} for you. Inspect the returned text before issuing a "
                              "fresh decision. For pass or changes_requested include a short literal excerpt from the target in "
                              f"resume_state.file_verdicts.{alias}.excerpt."}, [event])
                # Discard the early verdict. Only a new model action after the real gateway receipt can clear it.
                state = {k:v for k,v in reply["resume_state"].items() if k != "file_verdicts"}
                super()._apply(task, {"kind":"tool","payload":{"tool_name":"files.read",
                    "arguments":{"artifact_ref":ref,"limit":262144}},"resume_state":state})
                return
            alias = unanchored_decision(task, reply["resume_state"])
            if alias and alias not in task.get("requested_review_excerpts", []):
                task.setdefault("requested_review_excerpts", []).append(alias)
                event = self._event("review_excerpt_required",task["input"]["task_id"],task["input"]["scope_id"],alias=alias)
                self._observation(task,event,"error","error",{"code":"REVIEW_EXCERPT_REQUIRED","message":
                    f"Use the actual file read. For pass or changes_requested, file_verdicts.{alias}.excerpt must quote a short literal "
                    "passage (8–300 characters, or the full text if shorter). Revise the verdict if necessary."},[event])
                task["status"] = "READY"
                return
        if kind in {"submit", "fail"} and self._delivery_check(task, reply):
            return
        if kind == "submit" and opts.get("require_reviewed_code") and task["input"]["assigned_agent"] == "coder":
            refs = [r for r in payload["artifact_refs"] if r["media_type"] in CODE_MEDIA]
            records = [self.state["artifacts"].get(f"{r['artifact_id']}:{r['version']}", {}) for r in refs]
            if any(row.get("artifact_io") != "gateway" or row.get("source_task_id") != task["input"]["task_id"]
                   for row in records):
                event = self._event("code_export_missing", task["input"]["task_id"], task["input"]["scope_id"])
                self._observation(task, event, "error", "error", {"code": "MISSING_CODE_EXPORT",
                    "message": "Stage the exact candidate bytes in your workspace using files.write, export the file, "
                               "and test the exported version before submitting it for formal QA."}, [event])
                task["status"] = "READY"
                return
            if refs and opts.get("run_entry"):
                attempts = [r for r in self.state["requests"].values() if r["type"] == "tool"
                            and r["task_id"] == task["input"]["task_id"] and r["payload"]["tool_name"] == "code.run"
                            and r["payload"]["arguments"].get("entry") == opts["run_entry"]
                            and (r.get("result") or {}).get("data", {}).get("artifact_refs") == payload["artifact_refs"]]
                if not attempts:
                    super()._apply(task, {"kind": "tool", "resume_state": reply["resume_state"],
                        "payload": {"tool_name": "code.run",
                                    "arguments": {"entry": opts["run_entry"], "artifact_refs": payload["artifact_refs"]}}})
                    self._event("release_entry_requested", task["input"]["task_id"], task["input"]["scope_id"],
                                request_id=task["pending_request_id"])
                    return
                result = attempts[-1]["result"]
                if not result.get("ok") or result.get("truncated") or result["data"].get("exit_code") != 0:
                    self._finish(task, "BLOCKED", "The requested entry point did not run successfully on this candidate.")
                    return
        if (kind == "submit" and self.state["review"] and task["input"]["assigned_agent"] == "coordinator"
                and task["input"]["task_id"] == self.state["root_task_id"]
                and (opts.get("require_reviewed_code") or (self.tools.code_runner is not None
                     and any(r["media_type"] in CODE_MEDIA for r in payload["artifact_refs"])))
                and not self._verified_release(task["input"]["scope_id"], payload["artifact_refs"])):
            event = self._event("release_evidence_missing", task["input"]["task_id"], task["input"]["scope_id"])
            self._observation(task, event, "error", "error", {"code": "MISSING_REVIEWED_CODE",
                "message": "Release incomplete. Assign the candidate to Coder for execution, tests and submission. "
                           "The framework routes that version to formal QA and returns issues to Coder. "
                           "Deliver the exact accepted Coder export after a passing independent test. "
                           "If the prerequisite is unavailable, report the task blocked."}, [event])
            task["status"] = "READY"
            return
        if task["input"]["assigned_agent"] == "coordinator" and kind in {"plan", "delegate"}:
            if "files.write" not in self.tools.catalog("reviewer"):
                impossible = reviewer_file_assignment(self.state, task, kind, payload)
                if impossible:
                    message = (f"Reviewer cannot author {impossible} on this work order. For an authored analysis "
                               "use a separate author work order granting files.write and artifacts.export if allowed. "
                               "For independent clearance ask Reviewer to inspect each "
                               "assigned file and return the per-file decision and correction in its reply. "
                               "If the requester needs a downloadable QA record, keep that deliverable and "
                               "assign Coder to package the recorded decisions after Reviewer completes.")
                    rows = task["observations"]
                    repeated = len(rows) >= 2 and all(o["payload"].get("code") == "REVIEWER_FILE_REQUIRES_WRITER"
                                                      for o in rows[-2:])
                    event = self._event("incompatible_review_assignment",task["input"]["task_id"],task["input"]["scope_id"])
                    self._observation(task,event,"error","error",{"code":"REVIEWER_FILE_REQUIRES_WRITER",
                                                                 "message":message},[event])
                    task["resume_state"] = reply["resume_state"]
                    task["status"] = "READY"
                    if repeated:
                        self._finish(task,"BLOCKED",message)
                    return
            if self.mode == "real" and task["input"]["task_id"] == self.state["root_task_id"]:
                stalled = blocked_product_edits(self.state, task)
                decisions = [m["message_id"] for m in self.state["messages"] if m["sender"] == "human"
                             and m["scope_id"] == task["input"]["scope_id"] and not m["message_id"].startswith("history-")]
                if dispatch_owner_edit(self, task, stalled, decisions[-1] if decisions else None):
                    return
            failed = self._unchanged_failed_assignments(task, kind, payload)
            if failed:
                if continue_wait(self, task, task["children"], "failed assignment retried before open work returned"):
                    task["resume_state"] = reply["resume_state"]
                    return
                again = any(o["type"] == "error" and o["payload"].get("unchanged_failed_children") == failed
                            for o in task["observations"])
                warning = {"code": "DEPENDENCY_FAILED", "unchanged_failed_children": failed,
                           "message": "These assignments already failed. No new children were created. Change the "
                           "scope, role, input version or prerequisite, obtain a relevant clarification, or report "
                           "what is blocked. A new local key alone does not change the work."}
                event = self._event("repeated_assignment_rejected", task["input"]["task_id"], task["input"]["scope_id"],
                                    proposed_kind=kind, failed_child_ids=failed)
                self._observation(task, event, "error", "error", warning, [event])
                task["resume_state"] = reply["resume_state"]
                task["status"] = "READY"
                if again:
                    reasons = [self.state["tasks"][key] for key in failed]
                    detail = " ".join(f"{row['input']['assigned_agent']}: {row.get('error') or row['status']}"
                                      for row in reasons)[:500]
                    if not self._ask_on_stall(task, detail):
                        self._finish(task, "BLOCKED", "DEPENDENCY_FAILED: coordinator repeated unchanged failed work")
                return
            if kind == "plan" and self._check_parallel_plan(task, reply):
                return
        if self.mode == "real" and kind == "decline":
            task.pop("decline_model_failure", None)
            decline_cause = self._model_failure(task)
            if decline_cause:
                task["decline_model_failure"] = decline_cause
        if self.mode == "real" and kind == "fail":
            transport = self._model_failure(task)
            code = payload["error_code"]
            feedback = {"source": "role_report", "error_code": code}
            if transport and code in {"MODEL_ERROR", transport["error_code"]}:
                feedback = transport
            if self._schedule_model_retry(task, payload, feedback):
                return
            task["failure_context"] = feedback
        if kind == "fail" and payload["error_code"] in {"DEPENDENCY_FAILED", "NOT_FOUND"}:
            if (task["input"]["task_id"] == self.state["root_task_id"] and task["input"]["scope_id"].startswith("group:")
                    and continue_wait(self, task, task["children"], "dependency reported missing during active work")):
                task["resume_state"] = reply["resume_state"]
                return
            if self._ask_on_stall(task, payload["message"]):
                return
        product_update = None
        if task["input"]["task_id"] == self.state["root_task_id"] and task["input"]["scope_id"].startswith("group:"):
            from .customer_products import bind_plan
            product_update = dict(task)
            bind_plan(self.state, product_update, reply, (sheet or {}).get("version", 1))
        super()._apply(task, reply)
        if product_update is not None and "customer_products" in product_update:
            task["customer_products"] = product_update["customer_products"]
            task["customer_product_version"] = product_update.get("customer_product_version", 1)
        if kind == "submit" and task["input"]["assigned_agent"] == "coordinator":
            task.pop("planning_lesson_candidate", None)
            if (lesson is not None and self.state["team_options"].get("learn_memory") is True
                    and task["status"] in {"DONE", "WAITING_REVIEW"}):
                task["planning_lesson_candidate"] = lesson
        # Public actions are part of the conversation; hidden step state is not.
        if kind == "tool":
            payload = {"tool_name": payload["tool_name"]}
        self._say(task, canonical_json({"kind": kind, "payload": payload}), "agent")

    def _ask(self, task, payload, continuation=None):
        from .question_dialogue import question_limit_reached, report_limit
        if payload["question_type"] == "clarification" and question_limit_reached(self, task):
            report_limit(self, task, payload["question"])
            return
        proposal = task["resume_state"].pop("requirement_proposal", None)
        bound = None
        if proposal and requirement_sheet.collecting_information(payload["question"], proposal):
            proposal = None
            if {str(s).lower() for s in payload["options"]} == {"yes", "no"}:
                payload = {**payload, "options": []}
        if proposal and payload["question_type"] == "clarification" and task["input"]["task_id"] == self.state["root_task_id"]:
            bound = requirement_sheet.proposal_for_question(requirement_sheet.for_scope(self.state, task["input"]["scope_id"]), proposal)
            payload = {**payload, "question": f"{payload['question']}\nProposed change: {bound['summary']}. Apply this change?",
                       "options": ["Yes", "No"]}
        super()._ask(task, payload, continuation)
        request = self.state["requests"][task["pending_request_id"]]
        if bound:
            request["requirement_proposal"] = bound
        bind_clarification(task, request, self.state["messages"])

    def _ask_on_stall(self, task, reason):
        if (self.state["team_options"].get("on_stall") != "ask" or task["input"]["assigned_agent"] != "coordinator"
                or task["input"]["task_id"] != self.state["root_task_id"] or task.get("stall_help_requested")
                or task["step_seq"] >= self.state["budget"]["max_steps"]):
            return False
        question = (f"Work on “{task['input']['goal'][:140]}” needs your input. The team reported: {reason[:500]}. "
                    "What additional information, corrected input, or change of scope should the team use?")
        self._ask(task, {"question_type": "clarification", "question": question, "options": []})
        task["stall_help_requested"] = True
        if task["pending_request_id"]:
            self._event("human_help_requested", task["input"]["task_id"], task["input"]["scope_id"],
                        request_id=task["pending_request_id"], reason=reason[:500])
        return True

    def _needs_review(self, task, payload):
        if self.state.get("revision_workflow"):
            if task["input"]["task_id"] == self.state["root_task_id"]:
                return False  # The dedicated reread already covers every candidate in the exact package.
            if task.get("revision_author") and not any(r["media_type"] in CODE_MEDIA for r in payload["artifact_refs"]):
                return False
        if task.get("assessment_assignment") and payload["result_type"] == "answer":
            return False  # Source references accompany the finding; a finished product needs its own review.
        if self.state["team_options"].get("code_review_only") and task["input"]["assigned_agent"] != "coder":
            return False
        refs = payload["artifact_refs"]
        if not refs or task["input"]["assigned_agent"] == "reviewer" or not super()._needs_review(task, payload):
            return False
        if (not task["children"] or task["review_task_id"]
                or self.state["team_options"].get("require_reviewed_code") and task["input"]["assigned_agent"] == "coder"):
            return True
        # A child completing text work cannot approve the parent's own files.
        # Reuse a completed formal verdict only on the same complete version set
        # and criteria, in this scope. Preserve the original review on rework.
        versions = {canonical_json(ref) for ref in refs}
        criteria = set(task["input"]["acceptance"])
        for review in self.state["tasks"].values():
            if not review["review_of"] or review["status"] != "DONE":
                continue
            checked = review["input"]
            verdict = review.get("formal_review") or {}
            if (verdict.get("verdict") == "pass" and verdict.get("reviewed_artifacts") == checked["inputs"]
                    and checked["scope_id"] == task["input"]["scope_id"]
                    and criteria.issubset(checked["acceptance"])
                    and {canonical_json(ref) for ref in checked["inputs"]} == versions):
                return False
        return True

    def _record_human_message(self, task, request, reply, event_id):
        ctx = self._context(task)
        inp = TaskInput.model_validate(task["input"])
        content = reply.answer or f"{reply.decision}: {request['payload']['question']}"
        sheet = requirement_sheet.for_scope(self.state, inp.scope_id)
        confirmed = requirement_sheet.confirmed_content(sheet, request, content) if reply.answer else None
        if request.get("requirement_proposal") or request.get("choose_requirement"):
            request["effective_requirement_text"] = confirmed
        # Project the authenticated answer to the group and into B's requirement
        # bridge. Keep it attached to the question and identify proxy rehearsals.
        annotated = f"[{reply.provenance}] {request['payload']['question']} — {content}"
        updated, amended = apply_human_update(
            inp, ctx, message_id=reply.reply_id, content=annotated,
            expected_fingerprint=requirement_fingerprint(inp, ctx),
            acceptance=[*inp.acceptance, content] if confirmed and not sheet else None)
        task["input"] = updated.model_dump()
        self.state["messages"].append(amended.messages[-1].model_dump())
        self.state["message_provenance"][reply.reply_id] = reply.provenance
        record = amended.observations[-1].model_dump()
        if reply.answer and request["payload"]["question_type"] == "clarification":
            record["payload"]["answered_clarification_ids"] = reopen_answered_conflicts(task, request)
            record["payload"]["answer_to_question"] = request["request_id"]
        record["evidence_event_ids"] = [event_id]
        task["observations"].append(record)
        if confirmed and inp.scope_id == self.state["scenario"]["scope_id"]:
            root = self.state["tasks"][self.state["root_task_id"]]
            distribute_amendment(self, root, inp.scope_id,
                {"update_id": reply.reply_id, "content": confirmed, "provenance": reply.provenance},
                amended.messages[-1], event_id, already_observed=task)
            record["payload"].update(requirements_applied=True, effective_acceptance=list(task["input"]["acceptance"]))
        if reply.answer and "learn_memory" not in self.state["team_options"]:
            bound = self.tools.memory_for(inp.assigned_agent, inp.scope_id, task_id=inp.task_id,
                                          evidence_event_ids=[event_id], read_only=False)
            entry = bound.add_verified(ExperienceProposal(trigger=inp.goal,
                lesson=f"Requester clarified '{request['payload']['question']}': {reply.answer}",
                evidence_event_ids=[event_id]))
            self._event("memory_formed", inp.task_id, inp.scope_id, memory_id=entry.memory_id,
                        source_event_id=event_id, provenance=reply.provenance)

    def _process_tool(self, request):
        task = self.state["tasks"][request["task_id"]]
        if (self.state.get("completion_window") and request["status"] == "PENDING"
                and not completion_window.allows_action(self.state, task, {"kind":"tool", "payload":request["payload"]})):
            request["status"] = "FAILED"
            task["pending_request_id"] = None
            self._finish(task, "BLOCKED", "Tool could not start within the selected completion window.")
            self._save()
            return
        self.tools.bind_task(TaskInput.model_validate(task["input"]), context=self._context(task))
        if request["payload"]["tool_name"] == "git.publish":
            self.tools.claim_publication = self._claim_publication
            if request["status"] == "RUNNING":
                for record in self.state["actions"].values():
                    if record.get("publish_request") == request["request_id"]:
                        record["status"] = "UNKNOWN"
        super()._process_tool(request)
        response = request.get("result") or {}
        record_export_names(self.state, response, task["input"]["scope_id"])
        agent = task["input"]["assigned_agent"]
        tool = request["payload"]["tool_name"]
        guarded_write = (self.state["team_options"].get("source_mode") == "local_only" and
                         agent == "researcher" and tool == "files.write")
        coder_binding = agent == "coder" and tool in {"artifacts.import", "files.read", "code.run", "code.test"}
        if response.get("ok") is not False or not (guarded_write or coder_binding):
            return
        completed = [self.state["requests"][ob["request_id"]] for ob in task["observations"]
                     if ob["type"] == "tool" and ob["request_id"] in self.state["requests"]]
        if len(completed) < 2:
            return
        previous = completed[-2]
        first = previous.get("result") or {}
        if (first.get("ok") is False and first.get("error") == response.get("error")
                and previous["payload"] == request["payload"]):
            reason = response["error"]["message"]
            if coder_binding:
                correction = ("Use the current available_refs alias or the complete exact ArtifactRef from this "
                              "task. Match filename, media type and version. For a fresh copy, import into '.' "
                              "or read and stage the exact bytes before exporting.")
                if not any(o["type"] == "error" and o["payload"].get("repeated_tool") == request["payload"]
                           for o in task["observations"]):
                    event = self._event("tool_recovery", task["input"]["task_id"], task["input"]["scope_id"])
                    self._observation(task, event, "error", "error", {"message": correction,
                                      "repeated_tool": request["payload"]}, [event])
                else:
                    self._finish(task, "BLOCKED", f"{tool} still failed after binding feedback. {reason}")
            else:
                self._finish(task, "BLOCKED", "Repeated identical report write failed twice. " + reason)
            self._save()

    def _claim_publication(self, request, action_ref):
        if action_ref is None:
            matches = [key for key, r in self.state["actions"].items() if r["status"] == "APPROVED"
                       and r["action"]["kind"] == "publish" and r["action"]["task_id"] == request.task_id
                       and r["action"]["scope_id"] == request.scope_id]
            if len(matches) != 1:
                raise PermissionError("Choose exactly one approved publication")
            action_ref = matches[0]
        record = self.state["actions"].get(action_ref)
        if not record or record["status"] != "APPROVED":
            raise PermissionError("Publication is not pending human-approved execution")
        action = record["action"]
        if (action["kind"] != "publish" or action["run_id"] != request.run_id
                or action["task_id"] != request.task_id or action["scope_id"] != request.scope_id):
            raise PermissionError("Publication belongs to another assignment")
        approval = self.state["requests"][record["approval_request"]]
        reply = approval.get("answer") or {}
        if (approval["status"] != "ANSWERED" or reply.get("decision") != "approve"
                or reply.get("provenance") != "human" or reply.get("action_hash") != action["action_hash"]):
            raise PermissionError("Publication lacks a matching human approval")
        record.update(status="PUBLISHING", publish_request=request.request_id)
        self._save()
        return action

    def _after_tool(self, task, request, result):
        name = request["payload"]["tool_name"]
        if name == "artifacts.import":
            from .input_staging import monitor_import
            monitor_import(self, task, request, result)
        if name == "git.prepare" and result.ok:
            action = self.tools.prepared_publications.pop(request["request_id"])
            self.state["actions"][action.action_ref] = {"action": action.model_dump(mode="json"), "status": "PREPARED"}
            self._ask(task, {"question_type": "approval", "question": "Publish the displayed diff to this Git target?",
                             "options": ["approve", "deny"], "action_ref": action.action_ref})
            self.state["actions"][action.action_ref]["approval_request"] = task["pending_request_id"]
        elif name == "git.publish":
            for record in self.state["actions"].values():
                if record.get("publish_request") == request["request_id"]:
                    record["status"] = "VERIFIED" if result.ok and result.data.get("status") == "VERIFIED" else "UNKNOWN"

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
    def __init__(self, settings, *, code_runner=None, publication_target=None):
        self.settings = settings
        self.code_runner = code_runner
        self.publication_target = publication_target
        self.store = StateStore(settings.data_dir)
        # Keep one usage history across data directories and team sessions.
        self.ledger = Path.home() / ".local/state/evo_ma/feng-phase2-model-calls.json"

    def _dispatcher(self, scenario, mode, options):
        if mode not in {"offline", "live"}:
            raise ValueError("Unknown team mode")
        real = mode == "live"
        source_mode = validate_source_mode(options.get("source_mode", "web"))
        registry = build_team_registry(ModelCoordinator(), actors=scenario["actors"], source_mode=source_mode)
        runner = self.code_runner if real else None
        if runner is None and self.settings.code_runner_socket is not None:
            from .code_runner import VerifiedCodeRunner
            runner = VerifiedCodeRunner.connect(self.settings.code_runner_socket)
        gateway = PhaseToolGateway(self.settings.data_dir, code_runner=runner,
            network=real and source_mode == "web" and options.get("web_search", True),
            publication_target=self.publication_target if real else None,
            local_policy_hash=getattr(registry.resolve("researcher"), "evidence_policy_hash", None)
            if source_mode == "local_only" else None)
        model = (TrustedModelClient(replace(self.settings, mode="real"), self.ledger)
                 if real else MockModelClient([]))
        if options.get("scripts"):
            if real:
                raise ValueError("Live sessions cannot inject scripted actors")
            fixed = default_registry(options["scripts"])
            for slot in options["scripts"]:
                registry.register(slot, fixed.resolve(slot), replace=True)
        transport = "real" if real else "mock"
        backend = (FixedRoleBackend(self.settings.team_role_launcher, model, gateway)
                   if real and self.settings.team_role_launcher is not None
                   else TeamBackend(registry, model, gateway, mode=transport))
        return TeamDispatcher(self.settings.data_dir, registry=registry, tools=gateway, sandbox=backend, mode=transport)

    def create(self, *, run_id, goal, scenario, messages, prior_artifacts, mode, options):
        if scenario.get("runtime") == "prompt-native" or any("slot" not in a for a in scenario["actors"]):
            raise ValueError("Use Sessions.create(scenario, mode), then Sessions.post(session_id, goal) "
                             "for an instructor-defined team")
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
        runtime.seed = {**seed, "goal":goal}
        case = {"goal": goal, "scope_id": scenario["scope_id"], "mode": runtime.mode,
                "assigned_agent": ("coordinator" if options.get("requester_revision") else
                                   "reviewer" if options.get("report") else options.get("author", "coordinator")),
                "acceptance": options.get("acceptance", []), "review": options.get("review",False),
                "budget": options.get("budget", {})}
        if "private_agent" in scenario:
            recipient = scenario["private_agent"]
            if scenario["scope_id"] != f"private:{recipient}:{scenario['session_id']}":
                raise ValueError("Private scope must match the selected role and session")
            case.update(assigned_agent=recipient, participants=["human", recipient])
        runtime.create_run(case, run_id)

    def snapshot(self, run_id):
        return self.store.load(run_id)

    def _for_run(self, run_id):
        state = self.snapshot(run_id)
        runtime = self._dispatcher(state["scenario"], "live" if state["mode"] == "real" else "offline",
                                   state["team_options"])
        if state.get("role_launcher_sha256") != getattr(runtime.sandbox, "deployment_id", None):
            raise ValueError("Resume requires the same role launcher used to start this run.")
        target = getattr(runtime.tools, "publication_target", None)
        if state.get("git_target_sha256") != (target.binding_hash() if target is not None else None):
            raise ValueError("Resume requires the original Git publication target")
        return runtime

    def advance(self, run_id):
        return self._for_run(run_id).advance(run_id)

    def finish_learning(self, run_id):
        with self.store.lock(run_id):
            state = self.store.load(run_id)
            if pending_learning(state):
                runtime = self._for_run(run_id)
                runtime.state = state
                runtime._save()

    def reply(self, run_id, *, request_id, answer=None, decision=None, action_hash=None, provenance="human"):
        state = self.snapshot(run_id)
        if not state.get("scenario"):
            raise ValueError("A team assignment is required.")
        return enqueue_answer(self.store, run_id, state["scenario"]["scope_id"], request_id, answer=answer,
                              decision=decision, action_hash=action_hash, provenance=provenance)

    def artifact(self, source_run_id, ref, scope_id):
        ref = ArtifactRef.model_validate(ref).model_dump()
        _publication(self.store, source_run_id, ref, scope_id)
        return PhaseToolGateway(self.settings.data_dir).inspect(ref, scope_id)
