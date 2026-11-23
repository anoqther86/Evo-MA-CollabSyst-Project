"""Bound explanations and explicit read-back of a reply to one open human question."""
from hashlib import sha256
import json
import re
import time

from evo_ma.contracts import TERMINAL_STATUSES, canonical_json
from evo_ma.runtime.store import atomic_json, safe_id
from .group_updates import _items, enqueue_answer, requester_is_in_share, update_lock
from .private_chat import _turn


_REPHRASE = re.compile(
    r"(?:i (?:do not|don't|did not|didn't) understand(?: (?:your|the|this) question)?|"
    r"(?:(?:could|can|would) you |please )(?:rephrase|clarify|explain|restate)(?: (?:it|that|this|your question|"
    r"the question|what you mean)(?: (?:more simply|in plain (?:english|language)))?)?|"
    r"what do you mean(?: by .{1,180})?|(?:我)?(?:没看懂|没听懂|没明白|不明白)(?:你的问题)?"
    r"(?:[，,。 ]*(?:能否|能不能|能|可以|请)?(?:解释|说明|重说|换个说法)(?:一下|一遍)?(?:吗)?)?|"
    r"(?:可以|能不能|能否|请你|请)?(?:解释一下|再解释一下|换个说法|重新表述|重述)(?:你的问题|这个问题)?(?:吗)?|"
    r"(?:你(?:刚才)?说的|这里的).{1,100}是什么意思)[?？。.!！\s]*", re.I)

_ASKING_FOR_MEANING = re.compile(
    r"(?:(?:could|can|would) you (?:explain|clarify|rephrase|restate)\b|"
    r"(?:what (?:is|are|does|did)|do you mean|what(?:'s| is) the difference)\b|"
    r"(?:你(?:的意思|是说|指的)|.{1,100}(?:指什么|什么意思|怎么理解|是什么区别|有什么区别))"
    r").{0,240}[?？]\s*", re.I)

_LIMIT_MESSAGE = ("The clarification limit was reached. Return the portion of the assignment supported by "
    "confirmed information, identifying any assumptions and the unresolved question. If the missing "
    "decision is essential, report the blocker and the available work. No new requirement or approval was given.")


def _directory(store, run, request_id):
    return store.run_dir(run) / "question-dialogues" / safe_id(request_id)


def _read(path):
    return json.loads(path.read_bytes()) if path.exists() else {"turns":[]}


def status_for(store, run, request_id):
    record = _read(_directory(store, run, request_id) / "record.json")
    if not record["turns"] and not record.get("stage"):
        return {}
    keys = ("stage", "original_question", "proposed_answer", "confirmation_id", "prompt", "explanation")
    return {"dialogue": {**{k:record[k] for k in keys if k in record}, "explanation_calls": len(record["turns"])}}


def check_confirmation(store, run, request_id, answer, provenance, token):
    record = _read(_directory(store,run,request_id) / "record.json")
    if not record["turns"] and not record.get("stage"):
        return
    if (not token or token != record.get("confirmation_id") or record.get("confirmed_by") != provenance
            or record.get("proposed_answer") != answer or record.get("stage") not in {"CONFIRM_ANSWER","CONFIRMED"}):
        raise ValueError("Confirm the proposed answer on the original question before it can be applied.")


def work_intervals(store, run_id, now):
    intervals = []
    for path in (store.run_dir(run_id) / "question-dialogues").glob("*/record.json"):
        for turn in _read(path)["turns"]:
            intervals.append((turn["started_epoch"], turn.get("finished_epoch", min(now, turn["lease_until"]))))
    return intervals


def _question_scope(snapshot, request_id, group_scope):
    request = snapshot["requests"].get(request_id)
    if (not request or request["type"] != "human" or
            (request["scope_id"] != group_scope and not requester_is_in_share(snapshot, request["scope_id"]))):
        raise ValueError("Question is not pending in this group.")
    return request


def _pending(store, snapshot, request):
    queued = store.inbox_dir(snapshot["run_id"]) / ("answer-" + request["request_id"] + ".json")
    if (queued.exists() or request["status"] != "PENDING" or snapshot["status"] in TERMINAL_STATUSES
            or snapshot["tasks"][request["task_id"]]["status"] in TERMINAL_STATUSES
            or time.time() >= request["deadline_epoch"]):
        raise ValueError("This question is no longer pending.")


def _explain(sessions, group, actor, scope, request, order, turns, text, seconds):
    options = request["payload"].get("options", [])
    question = request["payload"]["question"]
    if group["mode"] == "offline":
        choices = " / ".join(options)
        return {"answer":f"{actor['name']} (offline rehearsal): {question} "
                + (f"The available choices are {choices}. " if choices else "")
                + "Tell me which outcome you want; you will see your answer before confirming it.",
                "implementation":"offline-fixture", "usage":{"calls":0}}
    messages = [{"role":"system","content":(
        "You are the same team member who asked the original question. Explain it in plain English. "
        "Use plain words to explain what choice you need and why, give a short concrete example, then ask "
        "one clear question. Use only the bound assignment and question below. The answer is still unknown. "
        "You cannot make the decision, grant authorization, use tools, or change the assignment.")},
        {"role":"user","content":canonical_json({"actor_id":actor["actor_id"], "role":actor["instructions"][:3500],
            "assigned_goal":order["goal"][:3500],
            "original_question":question[:6000], "options":[opt[:400] for opt in options[:12]], "previous_explanations":[
                {"asked":t["text"][:600],"explanation":t["explanation"][:1000]} for t in turns if "explanation" in t][-2:],
            "please_explain":text})}]
    return _turn(sessions,group,actor,scope,messages,"answer",timeout_s=seconds)


def _assignment_runs(group, entry):
    by_id = {r["run_id"]:r for r in group["runs"]}
    runs = []
    while entry and entry["run_id"] not in runs:
        runs.append(entry["run_id"])
        entry = by_id.get(entry.get("revision_of"))
    return runs


def respond(sessions, group, entry, request_id, *, answer=None, explain=None, confirm_answer=None,
            decision=None, action_hash=None, provenance="human"):
    from .session import _locked
    if sum(x is not None for x in (answer,explain,confirm_answer,decision)) != 1:
        raise ValueError("Choose one answer, explanation request, confirmation or decision.")
    if action_hash is not None and decision is None:
        raise ValueError("An action hash belongs to an approval decision.")
    if explain is None and isinstance(answer, str) and (
            _REPHRASE.fullmatch(answer.strip()) or _ASKING_FOR_MEANING.fullmatch(answer.strip())):
        explain, answer = answer.strip(), None
    store, run = sessions.engine.store, entry["run_id"]
    scope = group["scenario"]["scope_id"]
    directory = _directory(store,run,request_id)
    path = directory / "record.json"
    snapshot = sessions._snapshot(group, entry)
    request = _question_scope(snapshot, request_id, scope)
    # A per-ticket lock does not delay other members or the dispatcher during the model call.
    with _locked(directory):
        record = _read(path)
        snapshot = sessions._snapshot(group, entry)
        request = _question_scope(snapshot, request_id, scope)
        ordinary = request["payload"]["question_type"] == "clarification"
        record["original_question"] = request["payload"]["question"]
        def deliver(**fields):
            return enqueue_answer(store,run,scope,request_id,answer=fields.get("answer"),decision=decision,
                                  action_hash=action_hash,provenance=provenance,dialogue_confirmation=confirm_answer)
        if confirm_answer is not None:
            if (not ordinary or not isinstance(confirm_answer,str) or record.get("confirmation_id") != confirm_answer
                    or record.get("confirmed_by") != provenance or record.get("stage") not in {"CONFIRM_ANSWER","CONFIRMED"}):
                raise ValueError("Use the confirmation_id of the current proposed answer.")
            receipt = deliver(answer=record["proposed_answer"])
            record["stage"] = "CONFIRMED"
            atomic_json(path,record)
            return receipt
        if decision is not None or (explain is None and not record["turns"] and "stage" not in record):
            return deliver(answer=answer)
        _pending(store,snapshot,request)
        actor = next(a for a in group["scenario"]["actors"]
                     if a["slot"] == snapshot["tasks"][request["task_id"]]["input"]["assigned_agent"])
        def view():
            return {"run_id":run,"request_id":request_id,"actor_id":actor["actor_id"],"status":record["stage"],
                    **status_for(store,run,request_id)["dialogue"]}
        if record.get("stage") == "DEFERRED":
            return view()
        if explain is None:
            if not ordinary:
                raise ValueError("Approval requires an explicit decision.")
            if not isinstance(answer,str) or not answer.strip() or len(answer.encode()) > 65536:
                raise ValueError("Supply a nonempty answer of at most 64 KiB.")
            token = sha256(canonical_json([run,request_id,len(record["turns"]),answer,provenance]).encode()).hexdigest()[:24]
            record.update(stage="CONFIRM_ANSWER", proposed_answer=answer, confirmation_id=token, confirmed_by=provenance,
                prompt="Confirm this exact answer to the original question, or send a corrected answer.")
            atomic_json(path,record)
            return view()
        if not isinstance(explain,str) or not explain.strip() or len(explain.encode()) > 4096:
            raise ValueError("Supply a question to explain of at most 4096 bytes.")
        explain = explain.strip()
        if record.get("stage") == "WAITING_ANSWER" and record["turns"][-1].get("text") == explain:
            return view()
        with update_lock(store,run) as updates:
            snapshot = store.load(run)
            request = _question_scope(snapshot,request_id,scope)
            _pending(store,snapshot,request)
            cap = group.get("workflow_policy",{}).get("max_clarifications",2)
            used = sum(len(_read(p)["turns"]) for rid in _assignment_runs(group,entry)
                       for p in (store.run_dir(rid)/"question-dialogues").glob("*/record.json"))
            if used >= cap:
                if ordinary:
                    items = _items(updates)
                    defer_id = "defer-" + request_id
                    row = {"kind":"question_deferred", "update_id":defer_id, "run_id":run,
                           "scope_id":scope, "request_id":request_id}
                    if row not in items:
                        atomic_json(updates,{"items":[*items,row]})
                    record.update(stage="DEFERRED",prompt=_LIMIT_MESSAGE)
                else:
                    record.update(stage="AWAITING_AUTHORIZATION",
                                  prompt="Explanation limit reached. Approve or deny the original action explicitly.")
                atomic_json(path,record)
                return view()
            started = time.time()
            from .team_clock import remaining_for_action
            seconds = min(remaining_for_action(snapshot,store,started),sessions.engine.settings.timeout_s)
            if seconds <= 0:
                raise ValueError("This assignment has no working time left for an explanation.")
            turn = {"text":explain,"started_epoch":started,"lease_until":started+seconds,
                    "provenance":provenance}
            record["turns"].append(turn)
            for key in ("proposed_answer","confirmation_id","confirmed_by","prompt"):
                record.pop(key,None)
            record["stage"] = "EXPLAINING"
            atomic_json(path,record)
        role_scope = "private:"+actor["slot"]+":"+sha256(canonical_json([scope,run,request_id]).encode()).hexdigest()
        try:
            sessions.check_deployment(group)
            result = _explain(sessions,group,actor,role_scope,request,snapshot["tasks"][request["task_id"]]["input"],
                              record["turns"][:-1],explain,seconds)
            turn.update(explanation=result["answer"], implementation=result["implementation"], usage=result["usage"])
            record.update(stage="WAITING_ANSWER", explanation=result["answer"])
        except Exception:
            record["stage"] = "EXPLANATION_FAILED"
            raise
        finally:
            turn["finished_epoch"] = time.time()
            atomic_json(path,record)
        return view()


def apply_deferral(dispatcher, row):
    state = dispatcher.state
    req = state["requests"].get(row["request_id"])
    if not req or req["payload"]["question_type"] != "clarification" or req["status"] != "PENDING":
        return
    task = state["tasks"][req["task_id"]]
    if task["pending_request_id"] != req["request_id"] or task["status"] != "WAITING_HUMAN":
        return
    req["status"] = "DEFERRED"
    task.update(status="READY", pending_request_id=None)
    report_limit(dispatcher,task,req["payload"]["question"])


def question_limit_reached(dispatcher, task):
    state = dispatcher.state
    opts = state["team_options"]
    if task["input"]["scope_id"] != state["scenario"]["scope_id"] or "max_clarifications" not in opts:
        return False
    scope = task["input"]["scope_id"]
    def count_questions(snapshot):
        return sum(r["type"]=="human" and r["scope_id"]==scope and r["payload"]["question_type"]=="clarification"
                   for r in snapshot["requests"].values())
    count = count_questions(state)
    for run in opts.get("retry_candidate_runs",[]):
        count += count_questions(dispatcher.store.load(run))
    return count >= opts["max_clarifications"]


def report_limit(dispatcher, task, question):
    event = dispatcher._event("clarification_limit", task["input"]["task_id"], task["input"]["scope_id"])
    if task.get("report_without_clarification"):
        dispatcher._finish(task,"BLOCKED","Unresolved clarification: "+question)
        return
    task["report_without_clarification"] = True
    dispatcher._observation(task,event,"error","error",{"code":"RETURN_AVAILABLE_WORK",
                            "message":_LIMIT_MESSAGE,"unresolved_question":question},[event])
    task["status"] = "READY"
