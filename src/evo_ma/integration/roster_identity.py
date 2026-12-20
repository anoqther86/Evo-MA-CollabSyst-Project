"""Read instructor identities and resolve leadership before any assignment is opened."""
from __future__ import annotations

import json
import re
from pathlib import Path, PurePosixPath
from zipfile import ZipFile

from evo_ma.contracts import Budget
from evo_ma.runtime.store import safe_id
from .packet_layout import ROSTER as _ROSTER, check_location, ignored, is_roster


_LIMIT = 128 * 1024
_HEADING = re.compile(r"^##[ \t]+([^\r\n]+?)[ \t]+\(([^()\r\n ]+)\)[ \t]*\r?$", re.M)
_FENCE = re.compile(r"[ \t\r\n]*```text[ \t]*\r?\n(.*?)\r?\n```[ \t]*(?:\r?\n|$)", re.S)

# These hints seed planning. They confer neither authority nor exclusive access to a function.
_HINTS = {
    "research": r"\b(?:investigat\w*|research\w*|gather\w*|retriev\w*|search\w*|evidence|sources|records)\b",
    "author": r"\b(?:writ\w*|draft\w*|prepar\w*|refin\w*|creat\w*|edit\w*|explain\w*|communicat\w*|materials)\b",
    "implement": r"\b(?:implement\w*|develop\w*|programming|debug\w*|software|cod(?:e|ing)|HTML)\b",
    "review": r"\b(?:assess\w*|test\w*|inspect\w*|audit\w*|check\w*|review\w*|verif\w*|validat\w*|risk)\b",
    "publish": r"\b(?:publish\w*|releas\w*|distribut\w*|deliver\w*|handover|hand[ -]?off)\b",
}

# Match whole-team responsibility in the actor's own instructions, not their name or ID.
_AUTHORITY = re.compile(
    r"\b(?:lead(?:ing)?|manag(?:e|ing)|direct(?:ing)?|oversee(?:ing)?|coordinat(?:e|ing))\s+"
    r"(?:the |your |our |whole |entire |overall )*(?:team|group|project|operation|collaboration|mission)\b"
    r"(?:(?:['’]s)? (?:work|effort|response|workflow|activities)\b)?"
    r"(?=\s*(?:[.,;:!?]|$)|\s+(?:and|to|through|by|as|when|during)\b)"
    r"|\b(?:assign(?:ing)?|delegat(?:e|ing)|allocat(?:e|ing)|distribut(?:e|ing))\s+"
    r"(?:the |all |individual |their |team )*(?:tasks?|work(?: orders)?|duties|responsibilities)\s+"
    r"(?:across|among|to|between) (?:the |your |our |all |other |its |four |remaining )*"
    r"(?:team members?|group members?|team|group|members|others|agents)\b"
    r"|\b(?:set(?:ting)?|shap(?:e|ing)|determin(?:e|ing))\s+the\s+"
    r"(?:overall\s+[\w-]+\s+(?:approach|direction|strategy)|[\w-]+ objectives and [\w-]+ direction)\b"
    r"|\b(?:you are|you serve as|act as)\s+(?:the |our |this )?(?:designated |appointed )?"
    r"(?:(?:team |group |project |overall )leader\b|leader of (?:this |the |our )?(?:team|group|project)\b)"
    r"|\b(?:you have|you hold|you retain|you exercise|you own) (?:the )?(?:sole |final |overall )"
    r"(?:authority|say|responsibility|accountability) (?:for|over|on) (?:the )?(?:whole |entire |final |overall )?"
    r"(?:team|group|project|delivery|outcome|deliverables?)\b"
    r"|\b(?:make|making|take|taking) the final (?:decision|call) (?:on|for|about)\s+"
    r"(?:the |our |your )?(?:group|team|project|overall delivery|final deliverables?)\b", re.I)
_NEGATED = re.compile(r"\b(?:not|never|neither|cannot|can't|mustn't|without|no authority|no mandate|"
                      r"no responsibility|no say|no right|forbidden|prohibited|only if|if asked|if authorized)\b", re.I)
_AS_ASSISTANT = re.compile(r"\b(?:assist(?:ing)?|help(?:ing)?|support(?:ing)?|advise|advising|defer to|"
                           r"escalate to|report(?:ing)? to|ask(?:ing)?|allow(?:ing)?|await(?:ing)?)\b", re.I)
_THIRD_PERSON = re.compile(r"\b(?:who|whom|whose|someone else|another member|the person who)\b", re.I)
_LEAD_DENIAL = re.compile(r"\b(?:never|not|cannot|can't|mustn't) (?:authorized to |responsible for |"
                          r"the )?(?:(?:lead|leading|coordinate|coordinating) (?:this |our |the )?(?:whole |entire )?"
                          r"(?:team|group|project)\b|(?:team|group|project) leader\b)", re.I)
_DECISION_WITNESS = re.compile(r"\b(?:decid\w*|decision\w*|coordinat\w*|assign\w*|allocat\w*|"
                               r"delegat\w*|final (?:call|say|word|choice|approval)|last word|sign[ -]off|"
                               r"casting vote|break\w* (?:a |the )?tie|set\w* .*?priorities|accountable|authority)\b", re.I)


class LeaderClarificationRequired(ValueError):
    """A human choice is needed before any member receives leader privileges."""

    def __init__(self, candidates):
        self.candidates = tuple(candidates)
        message = ("Who is responsible for leading the whole team? Choose a teacher actor ID: "
                   + ", ".join(self.candidates)) if self.candidates else (
                       "Every instructor prompt excludes team leadership. Clarify the roster before starting.")
        super().__init__(message)


def _roster_bytes(source, scenario_directory=None):
    path = Path(source)
    check_location(path)
    # The classroom launcher passes the conventional name even on case-sensitive hosts.
    if path.is_dir() or (path.name == _ROSTER and path.parent.is_dir()):
        folder = path if path.is_dir() else path.parent
        choices = [p for p in folder.iterdir() if is_roster(p.name) and p.is_file()]
        if len(choices) != 1:
            raise ValueError("Select one scenario directory containing one instructor roster")
        path = choices[0]
    if path.suffix.lower() == ".zip":
        with ZipFile(path) as archive:
            choices = [entry for entry in archive.infolist()
                       if not entry.is_dir() and is_roster(PurePosixPath(entry.filename).name)
                       and not any(ignored(p) for p in PurePosixPath(entry.filename).parts)]
            if scenario_directory and len(choices) > 1:
                folder = re.compile(re.escape(scenario_directory) + r"(?: \d+)?")
                choices = [entry for entry in choices if any(
                    folder.fullmatch(part) for part in PurePosixPath(entry.filename).parent.parts)]
            if len(choices) != 1:
                raise ValueError("Select one scenario directory or ZIP containing one instructor roster")
            if choices[0].file_size > _LIMIT:
                raise ValueError("Roster exceeds 128 KiB")
            return archive.read(choices[0])
    if path.is_symlink() or not path.is_file() or path.stat().st_size > _LIMIT:
        raise ValueError("Select a UTF-8 instructor roster of at most 128 KiB")
    return path.read_bytes()


def _validate(actors):
    if len(actors) < 2 or any(not isinstance(a, dict) or not all(
            isinstance(a.get(field), str) and a[field].strip()
            for field in ("actor_id","name","instructions")) for a in actors):
        raise ValueError("Independent review requires at least two instructor roles with ID, name and instructions")
    ids = [safe_id(a["actor_id"]) for a in actors]
    if len(set(ids)) != len(ids) or any(ident.casefold() in {"human","system","requester"} for ident in ids):
        raise ValueError("Instructor role IDs must be unique and cannot use human, system or requester")


def read_roster(path, *, scenario_directory=None):
    """Read the instructor identities; a ZIP with several rosters needs a folder selection."""
    return parse_roster(_roster_bytes(path, scenario_directory).decode("utf-8-sig"))


def parse_roster(text):
    """Parse the role definitions supplied by one instructor scenario."""
    if not isinstance(text, str) or len(text.encode("utf-8")) > _LIMIT:
        raise ValueError("Expected a UTF-8 instructor roster of at most 128 KiB")
    actors = []
    offset = 0
    while match := _HEADING.search(text, offset):
        fence = _FENCE.match(text, match.end())
        if not fence:
            raise ValueError(f"Missing fenced text instructions for {match[2]}")
        actors.append({"actor_id":match[2], "name":match[1].strip(), "instructions":fence[1]})
        offset = fence.end()
    _validate(actors)
    return actors


def _statements(prompt):
    return [s.strip() for s in re.split(r"(?<=[.!?;])\s+|[\r\n]+", prompt) if s.strip()]


def _own_statement(sentence):
    sentence = sentence.replace("’", "'")
    if _NEGATED.search(sentence) or _AS_ASSISTANT.search(sentence) or _THIRD_PERSON.search(sentence):
        return False
    # Only direct instructions or an explicit description of the addressee should decide
    # authority offline. For other constructions consult the complete prompts together.
    return bool(re.match(r"(?:you\b|(?:lead|manage|direct|oversee|coordinate|assign|delegate|allocate|"
                         r"distribute|set|shape|determine|act)\b)", sentence, re.I))


def _semantic(actors, model, budget):
    """Resolve unfamiliar wording once with the configured provider and a literal witness."""
    ids = [a["actor_id"] for a in actors]
    schema = {"title":"RosterAuthority", "type":"object", "additionalProperties":False,
              "properties":{"leader_id":{"enum":["",*ids]}, "evidence":{"type":"string"}},
              "required":["leader_id","evidence"]}
    messages = [{"role":"system","content":
                 "Read all supplied instructor identities. Identify the one member entrusted with the "
                 "whole group's objectives, delegation or final decisions. Separate duties owned by "
                 "the member from duties that they merely support, report to or advise. A departmental "
                 "decision or senior-sounding title is insufficient. Return the leader's exact ID and "
                 "one complete verbatim sentence from their own instructions establishing that authority. "
                 "If ambiguous, shared or unspecified, return an empty ID and empty evidence."},
                {"role":"user","content":json.dumps(actors, ensure_ascii=False)}]
    result = model.generate_json(messages, schema, budget or Budget(steps_remaining=1,remaining_seconds=30))
    data = result.content if result.ok and isinstance(result.content,dict) else {}
    candidate = next((a for a in actors if a["actor_id"] == data.get("leader_id")), None)
    witness = data.get("evidence")
    if (candidate and isinstance(witness,str) and witness and witness in _statements(candidate["instructions"])
            and not _LEAD_DENIAL.search(candidate["instructions"].replace("’","'"))):
        if (_DECISION_WITNESS.search(witness) and not _NEGATED.search(witness.replace("’", "'"))
                and not _AS_ASSISTANT.search(witness) and not _THIRD_PERSON.search(witness)):
            return candidate["actor_id"], witness
    return None


def recognize_roster(actors, *, model=None, leader_id=None, budget=None):
    """Assign only leadership; every actor keeps its identity and may acquire shared capabilities."""
    _validate(actors)
    members = [{k:a[k] for k in ("actor_id","name","instructions")} for a in actors]
    evidence = {}
    eligible = []
    for actor in members:
        sentences = _statements(actor["instructions"])
        own = [s for s in sentences if _own_statement(s)]
        actor["capabilities"] = [cap for cap, regex in _HINTS.items()
                                 if any(re.search(regex,s,re.I) and not _NEGATED.search(s) for s in sentences)]
        if _LEAD_DENIAL.search(actor["instructions"].replace("’","'")):
            continue
        eligible.append(actor["actor_id"])
        witness = next((s for s in own if _AUTHORITY.search(s)), None)
        if witness:
            evidence[actor["actor_id"]] = witness
    if len(evidence) == 1:
        if leader_id is not None and leader_id not in evidence:
            raise ValueError("The instructor explicitly assigned leadership to another actor")
        leader_id, quote = next(iter(evidence.items()))
        method = "prompt"
    elif leader_id is not None:
        if leader_id not in (evidence or eligible):
            raise ValueError("Select one of the eligible instructor actors to clarify leadership")
        method, quote = "human", ""
    elif not evidence and model is not None and (selected := _semantic(members, model, budget)):
        leader_id, quote = selected
        method = "model"
    else:
        raise LeaderClarificationRequired(evidence or eligible)
    return {"actors":members, "leader_id":leader_id, "recognition":method, "leader_evidence":quote}
