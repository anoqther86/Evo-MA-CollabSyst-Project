"""Trusted session profiles. Only the instructor's role initialization is imported."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
from zipfile import ZipFile

from evo_ma.contracts import ROLES
from evo_ma.runtime.store import safe_id
from .work_orders import SUPPLEMENTAL_TOOLS

# Compatibility metadata for replaying historical, named mid-test fixtures.
# A live instructor team resolves its members solely from their identity prompts.
TEACHER = {
    "software": ("scenario_1_software_engineering", {
        "lead": "coordinator", "dev": "coder",
        "qa": "reviewer", "release": "researcher",
    }),
    "newsroom": ("scenario_2_newsroom", {
        "chief_editor": "coordinator", "reporter": "researcher",
        "fact_checker": "reviewer", "editor": "coder",
    }),
    "fund": ("scenario_3_securities_fund", {
        "fund_manager": "coordinator", "research": "researcher",
        "risk": "reviewer", "marketing": "coder",
    }),
}

EQUIPMENT = {
    "profile": "equipment",
    "actors": [
        {"slot": "coordinator", "actor_id": "desk_lead", "name": "Service desk lead",
         "instructions": "Coordinate the equipment desk's work. Clarify consequential policy choices with the requester; use the available specialists and deliver their checked work."},
        {"slot": "researcher", "actor_id": "records_analyst", "name": "Records analyst",
         "instructions": "Interpret the team's assigned records and handed-off files. Distinguish recorded facts, agreed policy, and assumptions; report evidence."},
        {"slot": "coder", "actor_id": "builder", "name": "Implementation specialist",
         "instructions": "Create and update working deliverables for the service desk. Read authorized prior files, verify the changes, and hand off the exact artifact versions."},
        {"slot": "reviewer", "actor_id": "auditor", "name": "Quality auditor",
         "instructions": "Check the supplied version against the desk's agreed acceptance criteria and recorded evidence. Explain any discrepancy or requested change."},
    ],
}


def _text_file(path: Path) -> bytes:
    if path.stat().st_size > 128 * 1024:
        raise ValueError("Roster source exceeds 128 KiB")
    return path.read_bytes()


def _teacher_definition(profile: str, source: Path) -> dict:
    folder, mapping = TEACHER[profile]
    if source.suffix.lower() == ".zip":
        with ZipFile(source) as archive:
            pattern = re.compile(re.escape(folder) + r"(?: [0-9]+)?/01_role_initialization\.md")
            entries = [e for e in archive.infolist() if pattern.fullmatch(e.filename)]
            if len(entries) != 1 or entries[0].file_size > 128 * 1024:
                raise ValueError("Expected one matching role initialization in the archive")
            raw = archive.read(entries[0])
    else:
        raw = _text_file(source)
    contents = raw.decode("utf-8-sig").replace("\r\n", "\n")
    prompts = re.findall(r"^##\s+([^\n]+?)\s+\(([a-z][a-z0-9_]*)\)\s*\n\s*```text\n(.+?)\n```[ \t]*$", contents, re.M | re.S)
    if {entry[1] for entry in prompts} != set(mapping) or len(prompts) != 4:
        raise ValueError("Archived fixture roles do not match the recorded instructor scenario")
    return {
        "profile": profile, "source_sha256": hashlib.sha256(raw).hexdigest(),
        "actors": [{"slot": mapping[actor],
                    "actor_id": actor, "name": name.strip(), "instructions": prompt}
                   for name, actor, prompt in prompts],
    }


def build_scenario(session_id: str, profile: str = "equipment", *,
                   roster: Path | None = None, profile_file: Path | None = None,
                   researcher_implementation: str | None = None) -> dict:
    """Import a teacher's four identities, before their group elects its leader."""
    if roster is None and profile_file is None and profile == "equipment":
        return build_archived_scenario(session_id, researcher_implementation=researcher_implementation)
    if researcher_implementation is not None:
        raise ValueError("A teacher roster selects its own members. Omit researcher_implementation.")
    safe_id(session_id)
    if len(session_id) > 64:
        raise ValueError("Session ID is limited to 64 characters")
    if profile_file is not None:
        if roster is not None or profile != "equipment":
            raise ValueError("Select one instructor JSON or a Markdown roster")
        from .roster_identity import _validate
        raw = _text_file(Path(profile_file))
        definition = json.loads(raw)
        if not isinstance(definition, dict) or set(definition) != {"profile", "actors"}:
            raise ValueError("Instructor JSON requires profile and actors")
        actors = definition["actors"]
        if not isinstance(actors,list):
            raise ValueError("Four instructor actors are required")
        _validate(actors)
        fields = {"actor_id","name","instructions"}
        if any(set(a) != fields for a in actors):
            raise ValueError("Instructor actors require only actor_id, name and instructions. "
                             "Use build_archived_scenario to read a historical fixed-slot fixture.")
        profile = safe_id(definition["profile"])
    elif roster is not None:
        from .roster_identity import read_roster
        folder = TEACHER[profile][0] if profile in TEACHER else None
        actors = read_roster(roster, scenario_directory=folder)
        profile = safe_id(profile if profile != "equipment" else "classroom")
    else:
        raise ValueError("Supply an instructor Markdown roster, scenario directory, ZIP, or actor JSON")
    return {"session_id":session_id, "scope_id":"group:" + session_id,
            "profile":profile, "runtime":"prompt-native", "actors":actors}


def build_archived_scenario(session_id: str, profile: str = "equipment", *,
                   roster: Path | None = None, profile_file: Path | None = None,
                   researcher_implementation: str | None = None) -> dict:
    """Read fixed-slot fixtures for replay, including the built-in equipment demo."""
    if researcher_implementation not in {None, "researcher"}:
        raise ValueError("The research slot always runs the fixed Researcher.")
    safe_id(session_id)
    if len(session_id) > 64:
        raise ValueError("Session ID is limited to 64 characters")
    if profile_file is not None:
        if roster is not None or profile != "equipment":
            raise ValueError("A custom profile cannot be combined with a named profile or roster")
        raw = _text_file(Path(profile_file))
        definition = json.loads(raw)
        if not isinstance(definition, dict) or set(definition) != {"profile", "actors"}:
            raise ValueError("Custom profile fields must be profile and actors")
        definition["source_sha256"] = hashlib.sha256(raw).hexdigest()
    elif profile in TEACHER:
        if roster is None:
            raise ValueError("Use --roster with the teacher ZIP or its role initialization Markdown")
        definition = _teacher_definition(profile, Path(roster))
    elif profile == "equipment" and roster is None:
        definition = EQUIPMENT
    else:
        raise ValueError("Unknown profile or unexpected teacher roster")

    name = safe_id(definition["profile"])
    actors = definition["actors"]
    if not isinstance(actors, list) or len(actors) != 4:
        raise ValueError("A team must have exactly four actors")
    resolved = []
    for actor in actors:
        if not isinstance(actor, dict) or not {"slot", "actor_id", "name", "instructions"} <= actor.keys():
            raise ValueError("Actor requires a slot, actor_id, name and instructions")
        if set(actor) - {"slot", "actor_id", "name", "instructions", "implementation", "grantable_tools"}:
            raise ValueError("Unknown actor profile field")
        if "grantable_tools" in actor:
            tools = actor["grantable_tools"]
            if (not isinstance(tools, list) or not all(isinstance(name, str) for name in tools)
                    or len(tools) != len(set(tools)) or not set(tools) <= SUPPLEMENTAL_TOOLS):
                raise ValueError("Invalid supplemental tool ceiling in actor profile")
        slot = actor["slot"]
        actor_id = safe_id(actor["actor_id"])
        if actor_id in {"human", "system"} or (actor_id in ROLES and actor_id != slot):
            raise ValueError("Ambiguous or reserved actor ID")
        impl = actor.get("implementation", slot)
        if slot not in ROLES or impl not in {slot, "persona"}:
            raise ValueError("Unsupported implementation for actor slot")
        if not all(isinstance(actor[key], str) and actor[key].strip() for key in ("name", "instructions")):
            raise ValueError("Actor name and instructions cannot be empty")
        resolved.append({**actor, "implementation": slot})
    if {a["slot"] for a in resolved} != set(ROLES) or len({a["actor_id"] for a in resolved}) != 4:
        raise ValueError("Each actor must have a distinct slot and identity")
    result = {"session_id":session_id, "scope_id":"group:" + session_id,
              "profile":name, "actors":resolved}
    if "source_sha256" in definition:
        result["source_sha256"] = definition["source_sha256"]
    return result
