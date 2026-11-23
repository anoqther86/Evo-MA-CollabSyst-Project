"""Instructor teams reached through the public Python session API."""
from dataclasses import replace
from pathlib import Path
import time

from .model import TrustedModelClient
from .native_team import NativeTeam, read
from .public_files import public_name
from .roster_identity import LeaderClarificationRequired, recognize_roster


class ClassroomSession:
    def __init__(self, sessions, session_id):
        settings = replace(sessions.engine.settings, data_dir=sessions.directory.parent, mode="real")
        self.team = NativeTeam(settings, session_id)
        default_legacy = Path.home() / ".local/state/evo_ma/feng-phase2-model-calls.json"
        selected = getattr(sessions.engine, "ledger", None)
        if selected is not None and Path(selected) != default_legacy:
            self.team.ledger_path = Path(selected)

    def create(self, scenario, mode, queue, count, seconds, source_mode, revisions, clarifications, leader_id):
        actors = scenario["actors"]
        try:
            roster = recognize_roster(actors, leader_id=leader_id)
        except LeaderClarificationRequired:
            if mode != "live" or not self.team.settings.api_key:
                raise
            # Refuse an invalid deployment before spending a call on interpretation.
            self.team.space({"actors":actors, "mode":mode, "source_mode":source_mode})
            ledger = getattr(self.team, "ledger_path", self.team.directory / "model-calls.json")
            roster = recognize_roster(actors, model=TrustedModelClient(self.team.settings, ledger))
        return self.team.create(roster, queue, count, seconds, mode, source_mode, revisions, clarifications)

    def status(self, history=False):
        state = read(self.team.path)
        view = self.team.view(state, history=history)
        deadline = (state["runs"][-1].get("deadline") if state["runs"] else None) or state["deadline"]
        if deadline is not None and time.time() >= deadline and view["status"] not in {
                "SIGNED", "REJECTED", "CONTINUED_UNSIGNED"}:
            view["status"] = "TIMED_OUT"
            view.pop("waiting_for", None)
        return view

    def start(self, *, options=None, goal=None, run_id=None):
        options = dict(options or {})
        materials = options.pop("materials", {})
        script = options.pop("decisions", None)
        learn = options.pop("learn_memory", True)
        budget = options.pop("budget", {})
        if not isinstance(learn, bool) or not isinstance(budget, dict) or set(budget) - {"timeout_s"}:
            raise ValueError("Supply a boolean learn_memory and a budget with timeout_s")
        timeout = budget.get("timeout_s")
        if timeout is not None and (type(timeout) not in (int, float) or timeout <= 0):
            raise ValueError("Provide a positive timeout_s")
        acceptance = options.pop("acceptance", [])
        if acceptance:
            if not goal or not isinstance(acceptance, (list, tuple)) or not all(
                    isinstance(item, str) and item.strip() for item in acceptance):
                raise ValueError("Include acceptance criteria in the queued task, or in Sessions.post.")
            goal += "\nRequester acceptance criteria:\n" + "\n".join(acceptance)
        defaults = {"on_stall":"ask", "review":True,
                    "web_search":read(self.team.path)["source_mode"] == "web"}
        for key, expected in defaults.items():
            if options.get(key) == expected:
                options.pop(key, None)
        if options:
            raise ValueError("Specify work orders, tools and acceptance in the task prompt. "
                             "Unsupported fixed-worker options: " + ", ".join(sorted(options)))
        return self.team.start(goal=goal, run_id=run_id, materials=materials, script=script,
                               learn_memory=learn, timeout_seconds=timeout)

    def artifact(self, artifact_id, version):
        state = read(self.team.path)
        ref = next((ref for run in state["runs"] for ref in run["staged_files"]
                    if (ref["artifact_id"], ref["version"]) == (artifact_id, version)), None)
        if ref is None:
            raise ValueError("This version has not been returned to the group")
        item = self.team.space(state).inspect(ref)
        name = ref["name"]
        return {"ref":ref, "files":{name:item["text"]},
                "download_names":{name:public_name(name, ref)["download_name"]}}
