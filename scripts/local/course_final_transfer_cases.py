"""New closed-material rehearsals using the instructor's Markdown scenario layout."""
from pathlib import Path

from course_trial import supplied_file


_CASES = {
    "oral-history": {
        "team": "Oral History Exhibition",
        "title": "Prepare an exhibit editor's permissions brief",
        "role_names": ("Exhibition Coordinator", "Archive Researcher", "Permissions Reviewer", "Exhibit Editor"),
        "task": ("Prepare a short permissions brief for the editor of an oral history exhibit. "
                 "State which use of the transcript is permitted. Give the required credit line. "
                 "Explain what permission the editor needs for public playback of the recording. "
                 "Use the supplied records for this brief."),
        "acceptance": ["Cover the permitted transcript use, the credit line and the public playback requirement "
                       "with support from the supplied records."],
        "followup": "Turn the permissions brief into a checklist for the exhibition editor to use at sign-off.",
        "materials": (
            ("Transcript selection record", "Transcript excerpts may be printed in exhibit captions.\n"
             "Credit the speaker as Mira Vale.\n"),
            ("Audio consent record", "Public playback of the interview recording requires a signed audio release.\n"),
        ),
    },
    "fruit-crates": {
        "team": "Orchard Packing House",
        "title": "Explain the intake decisions",
        "role_names": ("Intake Coordinator", "Process Analyst", "Quality Reviewer", "Shift Editor"),
        "task": ("Write a shift handoff for staff sorting fruit crates. Describe the route for fruit with "
                 "cosmetic scuffs only. Describe the route for fruit with split skin. "
                 "Identify the information staff enter in the intake log for every crate. "
                 "Use the supplied packing-house instructions."),
        "acceptance": ["Give each condition and its correct route, and identify the required intake entry "
                       "using the supplied instructions."],
        "followup": "Prepare a short induction dialogue in which a supervisor asks a new sorter to apply each intake rule.",
        "materials": (
            ("Intake card", "Send fruit with cosmetic scuffs only to the juice line.\n"
             "Copy the lot code from each crate into the intake log.\n"),
            ("Sorting supplement", "Send fruit with split skin to the compost bay.\n"),
        ),
    },
    "night-ferry": {
        "team": "Harbour Passenger Information",
        "title": "Write a replacement ferry notice",
        "role_names": ("Service Coordinator", "Passenger Information Researcher", "Notice Reviewer", "Bulletin Editor"),
        "task": ("Prepare an information brief for passengers taking the replacement night ferry. "
                 "Identify the departure pier. Explain which ticket passengers can use. "
                 "Describe the signal that tells passengers when to board. Use the supplied service notices."),
        "acceptance": ["Identify the departure pier, the valid ticket and the specific boarding signal "
                       "from the supplied service notices."],
        "followup": "Adapt the brief into an audio announcement for passengers waiting to board the replacement service.",
        "materials": (
            ("Replacement service notice", "The replacement night ferry departs from Lantern Pier.\n"
             "A standard harbour ticket is valid on the replacement night ferry.\n"),
            ("Boarding notice", "Board the replacement ferry when two blue lamps are lit.\n"),
        ),
    },
    "attendance-pilot": {
        "team": "Neighbourhood Meeting Evaluation",
        "title": "Assess an attendance claim",
        "role_names": ("Evaluation Coordinator", "Evaluation Researcher", "Methods Reviewer", "Briefing Editor"),
        "task": ("The committee asks whether text reminders caused higher attendance at its neighbourhood meeting. "
                 "Report the turnout for each reminder method. Explain what the two records support about causation "
                 "and why. Give the evaluator's proposed design for the next comparison. Use only the supplied notes."),
        "acceptance": ["Connect each turnout to its reminder method, explain the limits of the causal claim using "
                       "the meeting conditions, and give the proposed next comparison."],
        "followup": "Prepare three questions a committee member could ask about the proposed comparison.",
        "materials": (
            ("Meeting turnout record", "The afternoon meeting advertised on the noticeboard drew 12 attendees.\n"
             "The evening meeting advertised by text reminder drew 20 attendees.\n"
             "Both meeting time and reminder method changed, so these records cannot establish whether text reminders caused the increase.\n"),
            ("Evaluator's design note", "For the next comparison, keep the meeting time fixed while comparing the two reminder methods.\n"),
        ),
    },
}

CASE_IDS = tuple(_CASES)

# Scoring-only expectations. They are never passed to an agent or written to the public task pack.
TARGETS = {
    "oral-history": {
        "requirement": "permission needed for public playback of interview audio", "source_number": 2,
        "source_sentence": "Public playback of the interview recording requires a signed audio release.",
        "marker": r"\bsigned\b|\baudio release\b",
        "retained_patterns": [r"\bcaptions?\b", r"\bMira Vale\b"],
    },
    "fruit-crates": {
        "requirement": "destination for fruit with split skin", "source_number": 2,
        "source_sentence": "Send fruit with split skin to the compost bay.",
        "marker": r"\bcompost\w*\b",
        "retained_patterns": [r"\bjuice\b", r"\blot code\b"],
    },
    "night-ferry": {
        "requirement": "passenger boarding signal", "source_number": 2,
        "source_sentence": "Board the replacement ferry when two blue lamps are lit.",
        "marker": r"\bblue\b|\blamps?\b",
        "retained_patterns": [r"\bLantern Pier\b", r"\bstandard harbour ticket\b"],
    },
    "attendance-pilot": {
        "requirement": "the evaluator's proposed next comparison", "source_number": 2,
        "source_sentence": "For the next comparison, keep the meeting time fixed while comparing the two reminder methods.",
        "marker": (r"\b(?:fixed|constant|same|matched|identical|consistent|unchanged)\b[^.\n]{0,32}\btim(?:e|es|ing)\b|"
                   r"\btim(?:e|es|ing)\b[^.\n]{0,32}\b(?:fixed|constant|same|matched|identical|consistent|unchanged)\b|"
                   r"\b(?:control|match)(?:ling|ing)?\b[^.\n]{0,24}\btim(?:e|es|ing)\b"),
        "retained_patterns": [r"\b(?:12|twelve)\b", r"\b(?:20|twenty)\b", r"\bnotice\s?board\b",
                              r"\btext\b", r"\bafternoon\b", r"\bevening\b",
                              r"\b(?:cannot|can['’]t|not|insufficient|inconclusive|confound\w*|unclear|unable|unproven)\b"],
    },
}

_ROLES = (
    ("coordinator", "You coordinate requests, assign contributions and deliver the team's final work to the requester."),
    ("researcher", "You prepare a useful, source-supported brief for the team. Work from the assigned materials."),
    ("reviewer", "You check the submitted brief against the request and its sources. Identify any specific changes needed."),
    ("editor", "You edit the team's brief for its intended audience after review."),
)


def _initialization(case_id):
    spec = _CASES[case_id]
    numbered = CASE_IDS.index(case_id) + 1
    out = [f"# Scenario {numbered}: {spec['team']}", "",
           "The group consists of **4 agents**, with a human requester.", "",
           "| Agent ID | Role |", "|---|---|"]
    for (key, _), name in zip(_ROLES, spec["role_names"], strict=True):
        out.append(f"| `{key}` | {name} |")
    for (key, responsibility), name in zip(_ROLES, spec["role_names"], strict=True):
        out.extend(["", f"## {name} ({key})", "", "```text", f"You are the {name.lower()}. {responsibility}", "```"])
    return "\n".join(out) + "\n"


def get_case(case_id):
    """The public assignment and immutable files passed to the course trial adapter."""
    spec = _CASES[case_id]
    files = [supplied_file(case_id, i, text, metadata={"title": title})
             for i, (title, text) in enumerate(spec["materials"], 1)]
    return {"id":case_id, "title":spec["title"], "research_goal":spec["task"], "review_goal":spec["task"],
            "role_initialization":_initialization(case_id), "acceptance":list(spec["acceptance"]),
            "source_mode":"local_only", "files":{f["path"]:f for f in files}}


def write_packet(case_id, directory):
    """Write human-readable public inputs. Task 2 is a follow-up for the same team, outside this run."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    spec = _CASES[case_id]
    case = get_case(case_id)
    scenario = CASE_IDS.index(case_id) + 1
    first = (f"# Scenario {scenario}, Task 1: {spec['title']}\n\n```text\n{spec['task']}\n```\n"
             "\n## Acceptance\n\n" + "\n".join("- " + item for item in case["acceptance"]) +
             "\n\n## Supplied materials\n\n" + "\n".join(f"- [{f['title']}]({path})" for path, f in case["files"].items()) + "\n")
    second = f"# Scenario {scenario}, Task 2: Adapt the brief\n\n```text\n{spec['followup']}\n```\n"
    public = {"01_role_initialization.md":case["role_initialization"], "02_task_1.md":first, "03_task_2.md":second}
    public.update({path:f["text"] for path, f in case["files"].items()})
    for name, contents in public.items():
        (directory / name).write_bytes(contents.encode("utf-8"))
