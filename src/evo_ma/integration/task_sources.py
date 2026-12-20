"""Honor explicit requester limits on public lookup, within the group's permission."""
import re


# Match source instructions directed at the team. A property of the product
# ("the app must work offline") and optional lookup are different requests.
_SOURCE_INSTRUCTION = re.compile(
    r"(?:^|[\n.!?;:]\s*|,\s*please\s+)\s*(?:[-*]\s*)?(?:please\s+)?"
    r"(?:(?:(?:you(?:r team)?|the team|the agents?)\s+(?:must|should|may|can)\s+not|"
    r"do not|don't|never)\s+(?:"
    r"(?:use|consult|access)\s+(?:any\s+)?(?:the\s+)?(?:web\s+(?:search(?:es)?|browsing|sources?)\b|"
    r"(?:web|internet)\b(?=\s*(?:$|[.,!?;:]|for\b|to\b))|(?:external|online)\s+sources?\b)|"
    r"(?:browse|search)\s+(?:(?:the\s+)?(?:web|internet)|online)\b)|"
    r"(?:use|consult|rely on)\s+(?:only|solely|exclusively)\s+(?:the\s+)?"
    r"(?:supplied|attached|provided|given)\s+(?:materials?|sources?|data|documents?|files?|evidence|information)\b|"
    r"(?:web search(?:es)?|internet access|web browsing)\s+(?:is\s+)?(?:prohibited|forbidden|not allowed)\b|"
    r"no\s+(?:web search(?:es)?|internet access|web browsing)(?:\s+(?:is\s+)?(?:allowed|permitted))?\s*(?:$|[.!?;]))",
    re.I | re.M,
)


def restricted_sources(text):
    return bool(_SOURCE_INSTRUCTION.search(text.replace("’", "'")))


def effective_source_mode(group_mode, run):
    if group_mode == "local_only" or run.get("task_source_mode") == "local_only":
        return "local_only"
    return "local_only" if restricted_sources(run["goal"]) else "web"
