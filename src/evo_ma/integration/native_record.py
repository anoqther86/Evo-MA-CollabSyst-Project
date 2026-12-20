"""Local requester evidence. No private rooms, model prompts, chain of thought or credential stores."""
from copy import deepcopy
from hashlib import sha256
import json
import re
import time

from .native_signoff import assigned_reviews
from .native_exports import exported_drafts
from .public_files import _archive, _save


def record(run, schema, messages, response):
    """Capture the exact structured contribution before validation or normalization."""
    if "decisions" not in run:
        return
    packet = messages[-1].get("content", {})
    if isinstance(packet, str):
        try:
            packet = json.loads(packet)
        except ValueError:
            packet = {}
    role = packet.get("your_teacher_role", {}) if isinstance(packet, dict) else {}
    actor = role.get("actor_id") if isinstance(role, dict) else None
    run["decisions"].append({"time":time.time(), "kind":schema.get("title"),
                             "actor_id":actor, "response":deepcopy(response)})


def _elapsed(run, at):
    return None if at is None else round(max(0, at - run["started_at"]), 3)


def metrics(run):
    """One subtask per distinct final output on the active commission, irrespective of rework count."""
    events = run["events"]
    offers = [e for e in events if e["event"] == "delivery_offered"]
    delivery = run.get("delivery") or {}
    signed = run["status"] == "SIGNED"
    exceptional = delivery.get("acceptance_mode") == "human_override"
    names = list(dict.fromkeys(run["deliverables"]))
    cleared = []
    for name in names:
        producer = next((o for o in run["orders"] if name in o["outputs"]), None)
        if not producer or producer["status"] != "done":
            continue
        ref = next((r for r in producer["files"] if r["name"] == name and r["owner"] == producer["actor_id"]), None)
        if ref is None or (delivery and ref not in delivery["files"]):
            continue
        expected, votes = assigned_reviews(run, producer, ref)
        if expected and all(votes.get(k, {}).get("verdict") == "pass" for k in expected):
            cleared.append(name)
    end = run.get("signed_at") or run.get("closed_at")
    delivered = next((e["time"] for e in reversed(offers) if e["delivery_id"] == delivery.get("delivery_id")), None)
    waiting, pause = 0, None
    for e in events:
        if e["event"] in {"ask_human", "delivery_offered"}:
            pause = e["time"]
        elif pause is not None and e["event"] in {"requester_answer","requester_decision","requester_update_received_by_leader"}:
            waiting += max(0,e["time"]-pause)
            pause = None
    return {"run_id":run["run_id"], "status":run["status"], "signed":signed, "human_override":exceptional,
            "target_names":names, "cleared_names":cleared, "subtasks":len(names), "cleared":len(cleared),
            "subtask_rate":len(cleared)/len(names) if names else None,
            "ordinary_completion":bool(signed and not exceptional and names and len(names) == len(cleared)),
            "external_quality":"unassessed", "first_offer_s":_elapsed(run, offers[0]["time"] if offers else None),
            "final_output_s":_elapsed(run, delivered), "closed_s":_elapsed(run, run.get("closed_at")),
            "signed_s":_elapsed(run, end) if signed else None,
            "last_event_s":_elapsed(run, events[-1]["time"]) if events else None,
            "completed_waits_s":round(waiting,3), "open_wait":pause is not None,
            "stop_reason":run.get("error"), "clarifications":run.get("clarification_count"),
            "revisions":run.get("revision_count"), "decision_capture":"structured" if "decisions" in run else "unavailable"}


_SECRET = re.compile(r"(?i)\b(?:sk-[\w-]{10,}|bearer[ \t]+\S+|(?:api[_-]?key|access[_-]?token|authorization|password)"
                     r"""["']?\s*[:=]\s*["']?[^\s"']+)""")


def _clean(value):
    if isinstance(value, dict):
        return {k:_clean(v) for k,v in value.items() if k.lower() not in
                {"api_key","access_token","authorization","password","headers","private_history","your_experience"}}
    if isinstance(value,list):
        return [_clean(v) for v in value]
    return _SECRET.sub("[redacted]",value) if isinstance(value,str) else value


def save(team, state, directory):
    """Write a non-overwriting evidence snapshot, separate from the customer-facing download."""
    view = team.view(state, history=True)
    ledger = json.loads(team.ledger_path.read_bytes()) if team.ledger_path.exists() else {}
    fields = {"provider","model","reported_model","request_id","reserved_at_utc","finished_at_utc",
              "status","usage","timeout_phase","cache_usage"}
    calls = [{k:v for k,v in row.items() if k in fields} for row in ledger.get("calls", [])]
    files = {}

    def put(name, value):
        files[name] = json.dumps(_clean(value), indent=2, ensure_ascii=False)

    runs = state["runs"]
    stats = []
    for run, public in zip(runs, view.get("runs", [])):
        folder = "task-" + str(run["task_number"]) + "/"
        stats.append(metrics({**run, "status":"TIMED_OUT"}) if run.get("wall_clock") and
                     public["status"] == "TIMED_OUT" else metrics(run))
        stats[-1]["deadline"] = run.get("deadline")
        stats[-1]["goal_sha256"] = sha256(run["goal"].encode()).hexdigest()
        stats[-1]["started_at"] = run["started_at"]
        put(folder+"timeline.json", public)
        put(folder+"contributions.json", run.get("decisions"))
        from .native_independent import transcript
        put(folder+"collaboration.json",transcript(run))
        put(folder+"execution.json", run.get("tool_receipts", []))
        if run.get("scenario_models"):
            put(folder+"scenario-models.json",run["scenario_models"])
        put(folder+"amendments.json", run.get("amendment_attempts", []))
        refs = [*exported_drafts(run), *run["staged_files"], *(run.get("delivery") or {}).get("files", [])]
        inventory = {}
        for ref in refs:
            text = team.archived_file(ref)["text"]
            if sha256(text.encode()).hexdigest() != ref["sha256"]:
                raise ValueError("An archived artifact differs from its recorded digest.")
            key = ref["artifact_id"] + "@" + str(ref["version"])
            path = folder + "artifacts/" + ref["sha256"] + ".txt"
            sanitized = _clean(text)
            files[path] = sanitized
            inventory[key] = {"ref":ref, "path":path, "redacted":text != sanitized,
                              "saved_sha256":sha256(sanitized.encode()).hexdigest()}
        put(folder+"versions.json", inventory)
    put("chat.json", view.get("chat", []))
    put("model-calls.json", calls)
    binding = ledger.get("binding", {})
    summary = {"group":state["session_id"], "mode":state["mode"], "source_mode":state["source_mode"],
               "group_limit_seconds":state["seconds"], "group_deadline":state.get("deadline"),
               "wall_clock":bool(state.get("wall_clock")),
               "model":binding.get("model", state.get("model_name")),
               "provider":binding.get("provider", state.get("model_provider")),
               "base_url":binding.get("base_url", state.get("model_base_url")),
               "created_at":state.get("created_at"), "roles":[
                   {"actor_id":a["actor_id"], "name":a["name"],
                    "instructions_sha256":sha256(a["instructions"].encode()).hexdigest()} for a in state["actors"]],
               "api_calls":len(calls), "runs":stats, "started":len(runs), "announced":state.get("task_count"),
               "ordinary_completion_rate":sum(row["ordinary_completion"] for row in stats)/len(stats) if stats else None,
               "method":"Subtasks count currently commissioned customer files with exact independent approval. "
                        "A completed task also requires ordinary sign-off. The denominator is started runs. "
                        "Timing is wall time since issue. Pending waits are not included in completed waits.",
               "coverage":"Requester events, public group chat and decoded team decisions. Private chats, "
                          "private lessons, hidden reasoning, raw HTTP and failed undecodable responses are excluded. "
                          "Older runs without decision capture remain marked unavailable."}
    put("metrics.json", summary)
    data = _archive(files)
    digest = sha256(data).hexdigest()
    return {"saved_to":_save(directory, "evidence-"+team.session_id+"-"+digest[:16]+".zip", data),
            "sha256":digest, "started":len(stats), "api_calls":len(calls)}
