"""Discovery guidance for an explicitly open, time-sensitive event selection."""
import re
from urllib.parse import urlsplit


_YEAR = re.compile(r"(?<!\d)(?:19|20)\d{2}(?!\d)")
_DIRECTION = re.compile(
    r"\b(?:choose|select|pick|identify|find)(?:\s+and\s+\w+)?\s+(?:a|an|one|any)\b"
    r"[^.?!;\n]{0,75}?\b(?:recent|current|latest|timely|newest)\b"
    r"[^.?!;\n]{0,100}?\b(?:event|development|announcement|update|case|release|discovery|story|incident|example|initiative)\b"
    r"|(?:选择|挑选|选取|寻找|查找)(?:一个|一项|一则|一件)?[^。；\n]{0,12}(?:近期|最近|最新)[^。；\n]{0,22}(?:事件|活动|进展|案例|发布|发现|消息)",
    re.I)
_FIXED = re.compile(
    r"\b(?:as of|historical|retrospective|no web search|without web search|do not search|"
    r"instead cover|cover only|solely about)\b"
    r"|\b(?:use only|restrict(?:ed)? to)\s+(?:the\s+)?(?:attached|provided|given|supplied|following|(?:19|20)\d{2})\b"
    r"|仅使用(?:附件|给定|指定)|不得搜索|截至|回顾", re.I)
_RETRY_YEAR = re.compile(r"(?<![\w/])(?:19|20)\d{2}(?![\w/])")


def selection_date(task, human_control, as_of):
    """A delegated topic choice is required. Scope overrides and historic windows take precedence."""
    goal = task.goal
    requirements = [goal, *task.acceptance, *(str(r["content"]) for r in human_control.get("requests", []))]
    for text in requirements:
        if _FIXED.search(text):
            return None
        if any(m[2] < as_of[:4] for m in re.finditer(
                r"(?<!\d)((?:19|20)\d{2})\s*[-–—至]\s*((?:19|20)\d{2})(?!\d)", text)):
            return None
        for match in re.finditer(r"\b(?:in|before|during|through|until|between|from|by|for)\s+(?:the\s+year\s+)?"
                                 r"((?:19|20)\d{2}(?:\s*(?:[-–—]|and|to|through)\s*(?:19|20)\d{2})?)\b", text, re.I):
            if max(_YEAR.findall(match[1])) < as_of[:4]:
                return None
        if re.search(r"\b(?:from|use|about|cover|verify|investigate)\s+(?:this|the following)\s+"
                     r"(?:single\s+)?(?:article|event|release|announcement)\b", text, re.I):
            return None
    # A parent's open request in group chat does not reopen a child's named assignment.
    return as_of if _DIRECTION.search(goal) else None


def selected_years(claims):
    """Years in the actual excerpts, excluding retrieval dates, URLs and page furniture."""
    years = set()
    for claim in claims or []:
        for line in claim["quote"].splitlines():
            if "©" not in line and not re.search(r"\bcopyright\b", line, re.I):
                years.update(_YEAR.findall(re.sub(r"https?://\S+", "", line)))
    return years


def alternative_query(records, claims, as_of):
    year = as_of[:4]
    if any(year in _YEAR.findall(r["query"]) for r in records) or year in selected_years(claims):
        return None
    if records:
        # Reuse only previously issued public discovery terms and their domain constraints.
        latest = records[-1]
        original = latest["query"]
        if len(original) > 900:
            return None
        topic = _RETRY_YEAR.sub("", original)
        return {"query": " ".join(topic.split() + [year]), "max_results": 5, "domains": latest["domains"]}
    if claims:
        # A direct authorized fetch may precede any query. Do not send the assignment or private inputs.
        host = urlsplit(claims[0]["source_url"]).hostname
        if host:
            return {"query": f"site:{host} news {year}", "max_results": 5, "domains": [host]}
    return None


def comparison_fetch(receipts, as_of):
    """One result from the current-year query, only when no subsequent fetch has been attempted."""
    year = as_of[:4]
    for result, _ in reversed(list(receipts)):
        data = result.data
        if data["tool_name"] == "search.fetch":
            return None
        if year not in _YEAR.findall(str(data.get("query", ""))):
            continue
        if not result.ok or not isinstance(data.get("sources"), list):
            return None
        for candidate in data["sources"]:
            if not isinstance(candidate, dict) or not isinstance(candidate.get("url"), str):
                continue
            url = candidate["url"]
            try:
                parts = urlsplit(url)
            except ValueError:
                continue
            if parts.scheme not in {"http", "https"} or not parts.hostname:
                continue
            if (year in _YEAR.findall(str(candidate.get("title", ""))) or
                    re.search(r"(?<!\d)" + year + r"(?=[/-]|[01]\d[0-3]\d(?!\d))", parts.path)):
                return {"url":url}
        return None
    return None


def recency_note(claims, as_of):
    years = selected_years(claims)
    if as_of[:4] in years:
        return ""
    age = ("The selected passages mention " + ", ".join(sorted(years)) + ". " if years else
           "The selected passages do not give an explicit event year. ")
    return ("\n\n## Timing of the selected topic\n" + age +
            f"These dates alone do not establish a current follow-up as of {as_of}. "
            "Report the documented timing and distinguish an announcement or planned event from a completed one.")


def discovery_instructions(as_of):
    return (f"The research cutoff is {as_of}. You were asked to choose a recent topic. Search for candidates "
            f"through {as_of[:4]} and compare a dated, relevant source body before settling on an older example. "
            "A result title or a page retrieval, publication or update timestamp does not prove an event occurred. "
            "If the best supported selection is older or undated, state its verified timing and the limit on recency. "
            "A change of calendar year by itself does not disqualify a topic.")
