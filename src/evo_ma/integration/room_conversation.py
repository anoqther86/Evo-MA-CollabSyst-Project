"""Public conversations use a separate lock so the leader can speak while work continues."""
import time
from uuid import uuid4

from evo_ma.runtime.store import atomic_json
from .native_team import read, text_schema
from .session import _locked


def history(team):
    path = team.directory / "group-chat" / "turns.json"
    return read(path) if path.is_file() else []


def ask(team, question):
    if not isinstance(question, str) or not question.strip() or len(question.encode()) > 8192:
        raise ValueError("Enter a group question of at most 8 KiB.")
    with _locked(team.directory / "group-chat", wait=True):
        state = read(team.path)
        run = state["runs"][-1] if state["runs"] else {}
        leader = team.actor(state, state["leader_id"])
        turns = history(team)
        context = {
            "group_question": question, "task": run.get("goal"), "status": run.get("status", "CREATED"),
            "requirements": run.get("requirements", []), "public_members": [a["name"] for a in state["actors"]],
            "work": [{k:o.get(k) for k in ("actor_id", "activity", "status", "outputs")} for o in run.get("orders", [])],
            "offered_files": [r["name"] for r in (run.get("delivery") or {}).get("files", [])],
            "recent_public_conversation": turns[-6:],
        }
        result = team.decision(state, {}, private=True)([
            {"role":"system", "content":leader["instructions"] +
             "\nAnswer the requester briefly in English in the public group room. Use the recorded status. "
             "This is a conversation, with no change to work or approvals. For an instruction to change the work, "
             "explain the /update command. Do not claim unrecorded results."},
            {"role":"user", "content":context}], text_schema("GroupAnswer", {"answer":{"type":"string"}}))
        if not isinstance(result.get("answer"),str) or not result["answer"].strip():
            raise ValueError("No group answer was received. Ask again.")
        turn = {"id":uuid4().hex, "time":time.time(), "actor_id":leader["actor_id"], "run_id":run.get("run_id"),
                "question":question, "answer":result["answer"].strip()}
        atomic_json(team.directory / "group-chat" / "turns.json", [*turns, turn])
        return turn
